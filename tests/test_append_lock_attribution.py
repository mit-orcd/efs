#!/usr/bin/env python3
"""Distinguish writeback-spent budget from a real wait for the inode's append lock.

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
void efs_buf_pressure_unlock(struct efs_qlock *l){efs_qlock_unlock(l);}
void efs_buf_pressure_watch(struct efs_qlock *l,int on){(void)l;(void)on;}
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct fuse_file_info {int unused;};
static uint64_t now=100,deadline=110;
struct efs_qlock *append_mu(efs_ino_t ino);
static int spend_budget,expire_at_check;
static unsigned deadline_checks,spend_ms;
static unsigned waits,syncs,flushes,reports;
static uint64_t stats_now_ms(void){return now;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){if(expire_at_check && ++deadline_checks==2)now=deadline;return deadline && now>=deadline;}
/* progress.c's clock and sleep: a wait for the held stripe moves the clock. */
uint64_t efs_wait_now_ms(void){return now;}
int efs_wait_sleep(pthread_cond_t *c,pthread_mutex_t *m,uint64_t until){(void)c;(void)m;assert(until>now);waits++;now=until;return ETIMEDOUT;}
static int virt_kind(efs_ino_t ino){(void)ino;return 0;}
static int efs_ino_has_unpublished(efs_ino_t ino){(void)ino;return 1;}
static int efs_wb_sync_ino(efs_ino_t ino){(void)ino;syncs++;if(spend_ms)now+=spend_ms;else if(spend_budget)now=deadline;return EFS_OK;}
int efs_dcache_flush_ino(efs_ino_t ino){flushes++;/* the entry's operation holds the stripe: waiters follow it */
 assert(efs_wait_record() && append_mu(ino)->holder==efs_wait_record());return EFS_OK;}
int efs_client_report_dirty_ino(efs_ino_t ino,int sync){(void)ino;assert(sync);reports++;return EFS_OK;}
/* K176: nothing is refused as full here (test_k170_open_flush.py covers that). */
static uint64_t efs_client_put_refused(void) {return 0;}
static int efs_client_put_cluster_full(void) {return 0;}
static int efs_client_put_full_since(uint64_t mark) {(void)mark;return 0;}
int efs_client_session_fenced(void) {return 0;}
'''+s[a:b]+fn('static int efs_append_flush_report_run(')+r'''
void efs_buf_pressure_end(void *w){(void)w;}
static int put_win_own_scope(int on){(void)on;return 0;} static void put_win_own_restore(void *w){(void)w;} /* K171 rule B: test_k170_open_flush.py */
static int append_flush_room_run(const char *c,efs_ino_t ino,uint64_t prev,struct efs_buf_pressure_waiter *w) {(void)c;(void)w;return efs_append_flush_report_run(NULL,ino,prev,stats_now_ms());}
'''+fn('int efs_append_flush_report(')+r'''
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int held,release_owner;
static void *holder(void *arg){
 efs_ino_t ino=*(efs_ino_t *)arg;
 assert(!append_lock(ino,"holder"));
 pthread_mutex_lock(&gate);held=1;pthread_cond_signal(&cv);
 while(!release_owner)pthread_cond_wait(&cv,&gate);
 pthread_mutex_unlock(&gate);append_unlock(ino);return NULL;
}
int main(int argc,char **argv){
 assert(argc==2);efs_ino_t ino=41755,other=ino+1;
 int check_expiry=!strcmp(argv[1],"expires-at-lock-check");
 int no_parent=!strcmp(argv[1],"no-parent");
 if(no_parent)deadline=0;
 int expired=!strcmp(argv[1],"spent-before-lock")||check_expiry;
 /* clientflush piece 3: the lock is per inode. Only the same inode waits; another
  * inode of the bucket (equal efs_ino_lock_slot) is as free as one of another bucket. */
 int collide=!strcmp(argv[1],"same-inode");
 int neighbour=!strcmp(argv[1],"bucket-neighbour");
 int disjoint=!strcmp(argv[1],"disjoint")||neighbour;
 assert(expired||collide||disjoint||no_parent);
 pthread_t owner;
 if(collide)other=ino;
 else if(disjoint)while((efs_ino_lock_slot(other,APPEND_MU_N)==efs_ino_lock_slot(ino,APPEND_MU_N))!=neighbour)other++;
 if(collide||disjoint){
  assert(!pthread_create(&owner,NULL,holder,&other));
  pthread_mutex_lock(&gate);while(!held)pthread_cond_wait(&cv,&gate);pthread_mutex_unlock(&gate);
 }else if(check_expiry)expire_at_check=1;else spend_budget=1;
 /* K171: with no caller's deadline the flush has no total: the writeback's 100 s spend nothing. */
 if(no_parent)spend_ms=100000;
 int rc=efs_append_flush_report("test",ino);
 assert(syncs==1 && deadline==(no_parent?0u:110u) && !efs_wait_current());
 if(disjoint||no_parent){assert(rc==EFS_OK && !waits && flushes==1 && reports==1 && now==(no_parent?100100u:100u));}
 else{assert(rc==EFS_ERR_BUSY && !flushes && !reports && now==110);assert(waits==(expired?0u:1u));}
 if(!collide&&!disjoint){assert(!append_lock_try(ino,"test",0));append_unlock(ino);}
 else{
  pthread_mutex_lock(&gate);release_owner=1;pthread_cond_signal(&cv);pthread_mutex_unlock(&gate);
  assert(!pthread_join(owner,NULL));
 }
 assert(!append_lock_try(ino,"test",0));append_unlock(ino);
 assert(!append_lock_entries());
 printf("%s ino=%llu stripe=%u other=%llu other_stripe=%u rc=%d waits=%u flushes=%u reports=%u deadline=%llu\n",argv[1],(unsigned long long)ino,efs_ino_lock_slot(ino,APPEND_MU_N),(unsigned long long)other,efs_ino_lock_slot(other,APPEND_MU_N),rc,waits,flushes,reports,(unsigned long long)deadline);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-lock-attribution-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-DEFS_WAIT_HOOKS','-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(root/'src/client/progress.c'),str(p),'-o',str(p.with_suffix(''))],check=True)
    env=dict(os.environ);env.pop('EFS_RPC_PROF',None)
    runs={case:subprocess.run([str(p.with_suffix('')),case],env=env,check=False,timeout=5,capture_output=True,text=True) for case in ('spent-before-lock','same-inode','bucket-neighbour','disjoint','expires-at-lock-check','no-parent')}
    for case,r in runs.items():assert r.returncode==0,(case,r.returncode,r.stderr)
    prefix='flush-prepare-fail ino=41755 stage=append-lock rc=-13 '
    for case in ('spent-before-lock','same-inode','expires-at-lock-check'):
        lines=runs[case].stderr.splitlines(True)
        # Only a wait that ran reports the holder it gave up behind.
        if case=='same-inode':
            gave_up=lines.pop(0)
            assert gave_up.startswith('append-wait-timeout ino=41755 waited_ms=10 holder_ino=') and 'holder_op=holder' in gave_up,gave_up
        line=''.join(lines)
        assert line.startswith(prefix) and line.count('\n')==1,line
        fields=dict(item.split('=') for item in line.strip().split()[1:])
        expected=dict(start_ms='100',wb_return_ms='100' if case in ('same-inode','expires-at-lock-check') else '110',lock_entry_ms='100' if case in ('same-inode','expires-at-lock-check') else '110',lock_return_ms='110',inherited_deadline_ms='110',effective_deadline_ms='110',stripe='12',deadline_before_attempt='0' if case=='same-inode' else '1')
        assert all(fields[k]==v for k,v in expected.items()),(case,fields,expected)
    assert not runs['disjoint'].stderr and not runs['bucket-neighbour'].stderr and not runs['no-parent'].stderr
    for r in runs.values():print(r.stdout,end='')
print('append-lock attribution: free-but-expired, check-time expiry and the same inode held distinguished; another inode of the bucket, another bucket and a flush with no deadline succeed; deadline/ownership preserved, no entry left PASS')
