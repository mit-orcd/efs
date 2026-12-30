#!/usr/bin/env python3
"""K21: a flock release that keeps failing must not starve the retry worker's other rows.

The retry worker takes one retained row per iteration (efs_open_drain_pending). A row that owes a flock release gets the
first visit; if the resend fails again, the row waits its fair turn. Row A (ino 7) owes a release (efs_open_flock_release_locked
marks it; the barrier is stubbed: every resend fails with BUSY). Row B (ino 9) has a retained CLOSE. Ten worker iterations:
B must be visited at least four times (fair share) and A must not be visited twice in a row after its first visit.
The first visit itself is tested too (the token puts A before B's older CLOSE once), and a release the barrier proves at
once earns none. On the round-2 code the row stayed first for good: B was never visited.
Usage: test_k21_retry_fairness.py   (make test)"""
from pathlib import Path
import re, shlex, os, subprocess, tempfile
import csrc
s = csrc.module('efs_fuse')
root = Path(__file__).resolve().parents[1]

def function(name):
    m = re.search(r'^(?:static )?(?:int|void|uint64_t) ' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2]

a = s.index('struct efs_open_wait {')
b = s.index('/* Returns 1 when this is the first open', a)
src = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <pthread.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include "client_internal.h"
struct efs_client g_client;
void efs_client_opid_notify(void){}
int efs_client_rpc_past_deadline(void){return 0;}
uint64_t efs_client_rpc_deadline_ms(void){return 0;}
static __attribute__((unused)) uint64_t stats_now_ms(void){return 1;}
static __attribute__((unused)) int efs_pending_create_drain(void){return EFS_OK;}
static __attribute__((unused)) int (*g_owed_hook)(void);
static __attribute__((unused)) int append_abandon_owed(efs_ino_t ino){(void)ino;return 0;}
'''
src += s[a:b]
src += r'''
static uint64_t efs_open_retry_order(struct efs_open_ref *r);
static int barrier_rc=EFS_ERR_BUSY;
static int open_wait_barrier(struct efs_open_ref *r,uint64_t o,uint32_t p,uint64_t x,uint64_t y,int all){(void)r;(void)o;(void)p;(void)x;(void)y;(void)all;return barrier_rc;}
static int visits[16];
static void efs_open_give_back_try(efs_ino_t i){(void)i;}
static void efs_open_give_back_done(void){}
static int efs_open_release_pending(efs_ino_t ino){
 visits[ino]++;
 pthread_mutex_lock(&g_open_mu);struct efs_open_ref *r=open_ref_find(ino);
 if(r&&r->waits)r->retry_order=efs_open_retry_order(r); /* B keeps the identity of its CLOSE edge */
 pthread_mutex_unlock(&g_open_mu);
 return EFS_ERR_BUSY;
}
'''
for name in ('wb_lock_budget', 'efs_open_retry_order', 'open_wait_schedule') + (('open_release_owed', 'open_release_arm') if 'open_release_arm' in s else ()) + ('efs_open_flock_release_locked', 'open_retry_better', 'efs_open_drain_pending'):
    src += '\n' + function(name)
src += r'''
int main(void){
 struct efs_open_ref A={.ino=7,.n=1,.leased=1,.close_pending=0,.retry_order=UINT64_MAX},B={.ino=9,.n=1,.leased=1,.close_pending=1,.retry_order=3};
 struct efs_open_wait w={.release_after=0,.held=1,.pending=1,.sequence=5};
 w.request.owner=11;w.request.op=EFS_FLOCK_EX;
 A.waits=&w;A.wait_count=1;g_open_wait_nodes=1;
 open_ref_link(&A);open_ref_link(&B);
 efs_open_flock_release_locked(7,11); /* A owes a release the barrier could not prove: first in line once */
 assert(A.wait_pending==1 && A.urgent);
 efs_open_drain_pending();
 assert(visits[7]==1 && visits[9]==0); /* B's CLOSE has the older identity: only the token puts A first */
 int last=0,run=0,maxrun=0;
 for(int i=0;i<9;i++){
  int before7=visits[7],before9=visits[9];
  efs_open_drain_pending();
  assert(visits[7]+visits[9]==before7+before9+1);
  int cur=visits[7]>before7?7:9;
  if(cur==last)run++;else run=1;
  last=cur;if(cur==7&&run>maxrun)maxrun=run;
 }
 /* a release the barrier proves at once earns no first visit */
 struct efs_open_ref C={.ino=5,.n=1,.leased=1,.retry_order=UINT64_MAX};
 struct efs_open_wait wc={.held=1,.pending=1,.sequence=6};wc.request.owner=12;wc.request.op=EFS_FLOCK_EX;
 C.waits=&wc;C.wait_count=1;g_open_wait_nodes++;open_ref_link(&C);
 barrier_rc=EFS_OK;efs_open_flock_release_locked(5,12);
 assert(wc.release_after && !C.urgent);
 /* a row whose resends all ended holds no token: urgent is cleared when wait_pending reaches 0 */
 struct efs_open_ref D={.ino=3,.n=1,.leased=1,.retry_order=UINT64_MAX};
 struct efs_open_wait wd={.held=1,.pending=1,.sequence=7};wd.request.owner=13;wd.request.op=EFS_FLOCK_EX;
 D.waits=&wd;D.wait_count=1;g_open_wait_nodes++;open_ref_link(&D);
 barrier_rc=EFS_ERR_BUSY;efs_open_flock_release_locked(3,13);
 assert(D.urgent && D.wait_pending==1);
 open_wait_schedule(&D,&wd,0); /* the release is proven elsewhere: nothing scheduled any more */
 assert(D.wait_pending==0 && !D.urgent);
 printf("visits A=%d B=%d, longest run of A=%d\n",visits[7],visits[9],maxrun);
 assert(visits[9]>=4);assert(maxrun<=1);
 puts("K21 retry fairness: a failing flock release gets one first visit, then its turn PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k21-fair-') as d:
    p = Path(d) / 't.c'
    p.write_text(src)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=15)
