#!/usr/bin/env python3
"""Production admission and pressure lock: skip a held stripe, preserve errors.

fuse_pressure_flush and admission are real production code on a deterministic
clock; the first stripe is held and the second inode has reclaimable bytes. The
lock, storage and credit are adapters, not a claim of reproducing the live
soak's natural cause. PRESSURE_CONTENTION_SOURCE selects other concatenated
FUSE source.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
s = csrc.module('efs_fuse', 'PRESSURE_CONTENTION_SOURCE')
def fn(name):
    m = re.search(r'^(?:static )?int '+name+r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end())+2]
code = r'''
#include <stdint.h>
#include <stddef.h>
#include <pthread.h>
#include <errno.h>
#include <stdio.h>
#include <assert.h>
#define EFS_ERR_DRAIN_BUDGET -1000
#define EFS_OK 0
#define EFS_ERR_BUSY -13
#define EFS_ERR_IO -1
#define EFS_ERR_NOMEM -4
#define EFS_ERR_QUOTA -5
#define EFS_ERR_NET -6
#define EFS_CHUNK_SIZE 131072
#define EFS_DCACHE_ENTRY_BUDGET 1024
#define FUSE_PRESSURE_CONTENDED 1
typedef uint64_t efs_ino_t;
struct efs_buf_pressure_waiter;
#define waiter ((struct efs_buf_pressure_waiter *)0)
static void efs_buf_pressure_begin(struct efs_buf_pressure_waiter *w){(void)w;}
static int mine; /* held through these: only a holder lets go, and before its scope ends */
/* K171: the entry installs a wait scope; here only whether one is installed. */
struct efs_wait_scope { struct efs_wait_scope *prev; int mine; };
static struct efs_wait_scope *scope_now;
static void efs_wait_scope_enter(struct efs_wait_scope *s,uint64_t end){assert(end);s->prev=scope_now;s->mine=mine;scope_now=s;}
static void efs_wait_scope_leave(struct efs_wait_scope *s){assert(scope_now==s&&mine==s->mine);scope_now=s->prev;}
static void *efs_wait_current(void){return scope_now;}
static void efs_buf_pressure_need(uint64_t b,uint64_t m){(void)b;(void)m;}
static void efs_buf_pressure_scratch(int published){(void)published;}
static void efs_buf_pressure_scratch_arm(void){}
static uint64_t efs_dcache_puts_done(void){return 0;}
static void efs_buf_pressure_reset(void){}
static int efs_buf_pressure_overdue(void){return 0;}
/* The append lock as a mutex; its queue is test_k171_progress.py's. */
struct efs_qlock {pthread_mutex_t m;};
static int efs_qlock_trylock(struct efs_qlock *l,uint64_t ino,const char *op){(void)ino;(void)op;if(pthread_mutex_trylock(&l->m))return EFS_ERR_BUSY;mine++;return EFS_OK;}
static void efs_buf_pressure_watch(struct efs_qlock *m,int w){(void)m;(void)w;}
static void efs_buf_pressure_unlock(struct efs_qlock *l){assert(mine>0);mine--;int rc=pthread_mutex_unlock(&l->m);assert(!rc);}
static struct efs_qlock first={PTHREAD_MUTEX_INITIALIZER}, second={PTHREAD_MUTEX_INITIALIZER};
static uint64_t now, deadline;
static int hint, kick_rc=1, cand_calls, one_cand, chain, credit, available, flushes, selected, waits, depth, result, owned;
static uint64_t stats_now_ms(void){return now;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
/* K171: the drain narrows no deadline; unused unless a mutant does. */
static __attribute__((unused)) void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int efs_client_session_fenced(void){return 0;}
static int efs_client_rpc_past_deadline(void){return deadline && now>=deadline;}
static int efs_buf_pressure_wait(uint64_t d){now=d;waits++;return EFS_ERR_BUSY;}
static struct efs_qlock *append_mu(efs_ino_t ino){assert(ino==42||ino==43);return ino==42?&first:&second;}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ({struct efs_qlock *q_=append_mu(i);if(w)efs_buf_pressure_watch(q_,1);int r_=efs_qlock_trylock(q_,i,op);if(!r_&&(w))efs_buf_pressure_watch(q_,0);r_;})
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static uint64_t fuse_chunk_size(void){return EFS_CHUNK_SIZE;}
static int efs_buf_reserve_request(uint64_t b,uint64_t m){assert(b&&m&&!credit);if(!available)return EFS_ERR_BUSY;credit=1;return 0;}
static void efs_buf_unreserve(void){assert(credit);credit=0;}
static int efs_buf_should_drain(void){return !available||hint;}
static int fuse_pressure_kick(void){return kick_rc;}
static void efs_buf_budget_stats(uint64_t*a,uint64_t*b,uint64_t*c,uint64_t*d){*a=*b=*c=*d=0;}
static void efs_buf_metadata_stats(uint64_t*a,uint64_t*b,uint64_t*c){*a=*b=*c=0;}
static void efs_rdcache_trim(void){}
static void efs_dcache_trim_metadata(void){}
static efs_ino_t efs_dcache_pressure_ino(efs_ino_t after){selected++;if(one_cand)return cand_calls++?0:42;return after<42?42:after<43?43:0;}
efs_ino_t efs_dcache_pressure_scan(efs_ino_t after, int any)
{ (void)any; return efs_dcache_pressure_ino(after); }
static void efs_buf_drain_enter(void){assert(!depth);depth++;}
static void efs_buf_drain_leave(void){assert(depth==1);depth--;}
static int lost42; /* the first file's REPORT has no known outcome */
static int pressure_flush_locked(efs_ino_t ino){
 assert((ino==43||((chain||lost42)&&ino==42)) && depth==1);flushes++;
 if(lost42&&ino==42)return EFS_ERR_IO;
 if(chain&&ino==43){pthread_mutex_unlock(&first.m);return 0;} /* 42's holder lets go; no room yet */
 if(chain&&ino==42){available=1;return 0;}
 if(!result){available=1;owned=0;}return result;
}
''' + fn('fuse_pressure_flush') + 'int efs_client_put_full_ask(int c){(void)c;return 0;}void efs_client_put_full_asked(void){} /* K176 */\n'+fn('fuse_write_admit_run').replace('fuse_write_admit_run(size_t size, struct efs_buf_pressure_waiter *waiter)', 'fuse_write_admit(size_t size)') + r'''
/* As efs_fuse_write: admission runs in the entry's scope. */
static int write_admit(size_t size){
 struct efs_wait_scope s;efs_wait_scope_enter(&s,deadline);
 int rc=fuse_write_admit(size);efs_wait_scope_leave(&s);assert(!scope_now);return rc;
}
static void reset(void){now=1;deadline=40;hint=one_cand=cand_calls=0;kick_rc=1;chain=credit=available=flushes=selected=waits=depth=result=0;owned=1;}
int main(void){
 pthread_mutex_lock(&first.m);
 reset();int rc=write_admit(262144);
 printf("held-first available-second: rc=%d flushes=%d waits=%d now=%llu credit=%d\n",rc,flushes,waits,(unsigned long long)now,credit);fflush(stdout);
 assert(!rc && credit && flushes==1 && !waits && now==1 && deadline==40 && !owned && !depth);
 efs_buf_unreserve();
 /* Progress clears the cycle mark: 42 held, 43 drains without making room and its flush lets 42 go;
  * the pass returns to 42 and must flush it, not stop as if every candidate were still held. */
 reset();chain=1;assert(!write_admit(4));
 assert(flushes==2 && credit && !waits && !depth);
 efs_buf_unreserve();chain=0;
 /* K171: 42's REPORT has no known outcome: 43 is tried and the write() is admitted. */
 reset();lost42=1;assert(!write_admit(4));assert(flushes==2&&credit&&!waits&&!depth);
 efs_buf_unreserve();lost42=0;pthread_mutex_lock(&first.m);
 /* Early drain: room exists at entry, a candidate exists at the check, another thread drains it, and
  * the pass finds none. The skipped reserve must be made, armed, before sleeping (not wait to the deadline). */
 reset();available=1;hint=1;kick_rc=0;one_cand=1;
 assert(!write_admit(4));assert(credit&&!waits&&!depth);
 efs_buf_unreserve();
 /* A real selected-inode refusal must not be relabelled contention. */
 const int errors[]={EFS_ERR_NET,EFS_ERR_QUOTA,EFS_ERR_NOMEM};
 const int expected[]={-EIO,-ENOSPC,-ENOMEM};
 for(unsigned i=0;i<3;i++){
  reset();result=errors[i];assert(write_admit(4)==expected[i]);
  assert(flushes==1 && !waits && owned && !credit && !depth && deadline==40);
 }
 /* No known outcome and no other room: the write() waits to its end, then EIO. */
 reset();result=EFS_ERR_IO;assert(write_admit(4)==-EIO);
 assert(flushes==1 && waits==1 && now==deadline && owned && !credit && !depth && deadline==40);
 /* In the scope a drain's BUSY is no verdict: the write waits, and is refused
  * only when its wait ends. */
 reset();result=EFS_ERR_BUSY;assert(write_admit(4)==-EAGAIN);
 assert(flushes==1 && waits==1 && now==deadline && owned && !credit && !depth && deadline==40);
 pthread_mutex_lock(&second.m);
 reset();assert(write_admit(4)==-EAGAIN);
 assert(!flushes && !credit && owned && !depth && now==deadline && selected<=24);
 pthread_mutex_unlock(&second.m);pthread_mutex_unlock(&first.m);
 reset();now=deadline;assert(write_admit(4)==-EAGAIN && !selected && !credit);
 puts("pressure contention: alternative reclaim, all-held bounded refusal, expired deadline, real errors and credit ownership PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pressure-contention-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=15)
