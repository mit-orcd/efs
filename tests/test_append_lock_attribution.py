#!/usr/bin/env python3
"""Distinguish writeback-spent budget from a real append-stripe collision.

Production stripe hashing, budget lock and flush wrapper execute unchanged.
A separate pthread holds the stripe; writeback/storage and time are adapters.
Failure-only fields distinguish the refusal mechanisms without changing outcomes.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('efs_fuse')
def fn(prefix):
    a=s.index(prefix)
    return s[a:s.index('\n}',a)+2]
a=s.index('#define APPEND_MU_N 64')
b=s.index('/* Close:',a)
code=r'''
#include "client_internal.h"
void efs_buf_pressure_unlock(pthread_mutex_t *m){pthread_mutex_unlock(m);}
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct fuse_file_info {int unused;};
static uint64_t now=100,deadline=110;
static int spend_budget,expire_at_check;
static unsigned deadline_checks;
static unsigned waits,syncs,flushes,reports;
static uint64_t stats_now_ms(void){return now;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){if(expire_at_check && ++deadline_checks==2)now=deadline;return deadline && now>=deadline;}
static int test_usleep(unsigned us){assert(us==1000);waits++;now++;return 0;}
#define usleep test_usleep
static int virt_kind(efs_ino_t ino){(void)ino;return 0;}
static int efs_ino_has_unpublished(efs_ino_t ino){(void)ino;return 1;}
static int efs_wb_sync_ino(efs_ino_t ino){(void)ino;syncs++;if(spend_budget)now=deadline;return EFS_OK;}
int efs_dcache_flush_ino(efs_ino_t ino){(void)ino;flushes++;return EFS_OK;}
int efs_client_report_dirty_ino(efs_ino_t ino,int sync){(void)ino;assert(sync);reports++;return EFS_OK;}
'''+s[a:b]+fn('int wb_lock_budget_observed(')+fn('int wb_lock_budget(')+fn('static int efs_append_flush_report_run(')+r'''
void efs_buf_pressure_end(void *w){(void)w;}
static int append_flush_room_run(const char *c,efs_ino_t ino,uint64_t prev,struct efs_buf_pressure_waiter *w) {(void)c;(void)w;return efs_append_flush_report_run(NULL,ino,prev,stats_now_ms());}
'''+fn('int efs_append_flush_report(')+r'''
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int held,release_owner;
static void *holder(void *arg){
 efs_ino_t ino=*(efs_ino_t *)arg;
 pthread_mutex_lock(append_mu(ino));
 pthread_mutex_lock(&gate);held=1;pthread_cond_signal(&cv);
 while(!release_owner)pthread_cond_wait(&cv,&gate);
 pthread_mutex_unlock(&gate);pthread_mutex_unlock(append_mu(ino));return NULL;
}
int main(int argc,char **argv){
 assert(argc==2);efs_ino_t ino=41755,other=ino+1;
 int check_expiry=!strcmp(argv[1],"expires-at-lock-check");
 int no_parent=!strcmp(argv[1],"no-parent");
 if(no_parent)deadline=0;
 int expired=!strcmp(argv[1],"spent-before-lock")||check_expiry||no_parent;
 int collide=!strcmp(argv[1],"collision");
 int disjoint=!strcmp(argv[1],"disjoint");
 assert(expired||collide||disjoint);
 pthread_t owner;
 if(!expired){
  while((append_mu(other)==append_mu(ino))!=collide)other++;
  assert(!pthread_create(&owner,NULL,holder,&other));
  pthread_mutex_lock(&gate);while(!held)pthread_cond_wait(&cv,&gate);pthread_mutex_unlock(&gate);
 }else if(check_expiry)expire_at_check=1;else spend_budget=1;
 int rc=efs_append_flush_report(NULL,ino);
 assert(syncs==1 && deadline==(no_parent?0u:110u) && !efs_wait_current());
 if(disjoint){assert(rc==EFS_OK && !waits && flushes==1 && reports==1 && now==100);}
 else{assert(rc==EFS_ERR_BUSY && !flushes && !reports && now==(no_parent?30100u:110u));assert(waits==(expired?0u:10u));}
 if(expired){assert(!pthread_mutex_trylock(append_mu(ino)));pthread_mutex_unlock(append_mu(ino));}
 else{
  pthread_mutex_lock(&gate);release_owner=1;pthread_cond_signal(&cv);pthread_mutex_unlock(&gate);
  assert(!pthread_join(owner,NULL));
 }
 assert(!pthread_mutex_trylock(append_mu(ino)));pthread_mutex_unlock(append_mu(ino));
 printf("%s ino=%llu stripe=%u other=%llu other_stripe=%u rc=%d waits=%u flushes=%u reports=%u deadline=%llu\n",argv[1],(unsigned long long)ino,efs_ino_lock_slot(ino,APPEND_MU_N),(unsigned long long)other,efs_ino_lock_slot(other,APPEND_MU_N),rc,waits,flushes,reports,(unsigned long long)deadline);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-lock-attribution-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(root/'src/client/progress.c'),str(p),'-o',str(p.with_suffix(''))],check=True)
    env=dict(os.environ);env.pop('EFS_RPC_PROF',None)
    runs={case:subprocess.run([str(p.with_suffix('')),case],env=env,check=True,timeout=5,capture_output=True,text=True) for case in ('spent-before-lock','collision','disjoint','expires-at-lock-check','no-parent')}
    prefix='flush-prepare-fail ino=41755 stage=append-lock rc=-13 '
    for case in ('spent-before-lock','collision','expires-at-lock-check','no-parent'):
        line=runs[case].stderr
        assert line.startswith(prefix) and line.count('\n')==1,line
        fields=dict(item.split('=') for item in line.strip().split()[1:])
        expected=dict(start_ms='100',wb_return_ms='100' if case in ('collision','expires-at-lock-check') else '30100' if case=='no-parent' else '110',lock_entry_ms='100' if case in ('collision','expires-at-lock-check') else '30100' if case=='no-parent' else '110',lock_return_ms='30100' if case=='no-parent' else '110',inherited_deadline_ms='0' if case=='no-parent' else '110',effective_deadline_ms='30100' if case=='no-parent' else '110',stripe='12',deadline_before_attempt='0' if case=='collision' else '1')
        assert all(fields[k]==v for k,v in expected.items()),(case,fields,expected)
    assert not runs['disjoint'].stderr
    for r in runs.values():print(r.stdout,end='')
print('append-lock attribution: free-but-expired, check-time expiry and collision distinguished; disjoint stripe succeeds; deadline/ownership preserved PASS')
