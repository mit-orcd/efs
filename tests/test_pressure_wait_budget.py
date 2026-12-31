#!/usr/bin/env python3
"""Actual admission/pressure mutex and bufpool wake after >800 ms reclaim.

Clock, inode enumeration and storage completion are deterministic adapters.
The actual pool owns a 32 MiB allocation; refusal cannot fabricate capacity,
leak a reservation, discard it, or accept capacity released at the deadline.
PRESSURE_WAIT_SOURCE accepts concatenated alternate append.c and write.c.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('efs_fuse','PRESSURE_WAIT_SOURCE')
def fn(name):
    m=re.search(r'^(?:static )?int '+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,name
    return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define efs_buf_pressure_wait native_pressure_wait
/* This harness's deadlines are on its own clock, not progress.c's (test_k171_buffer_admission.py runs the real one). */
#define efs_buf_pressure_overdue native_pressure_overdue
#include "src/client/progress.c"
#include "src/client/bufpool.c"
uint64_t efs_dcache_puts_done(void){return 0;}
#undef efs_buf_pressure_wait
#undef efs_buf_pressure_overdue
static int real_wait; /* K396: the pool's own wait and clock, not the stubs */
static int overdue,overdue_after_drain; /* the writer's own wait is over; becomes so in the next drain */
static int efs_buf_pressure_overdue(void){return real_wait?native_pressure_overdue():overdue;}
#define FUSE_PRESSURE_CONTENDED 1
#define HELD_BYTES (32u << 20)
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
static struct efs_qlock stripe;
static uint64_t now,deadline,ready_at;
static unsigned waits,flushes,selected;
static int locked,inflight,storage_rc,heal,unknown_once;
static unsigned char *owned;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_session_fenced(void){return 0;}
int efs_client_rpc_past_deadline(void){return deadline && now>=deadline;}
static uint64_t stats_now_ms(void){return now;}
static uint64_t fuse_chunk_size(void){return EFS_CHUNK_SIZE;}
static struct efs_qlock *append_mu(efs_ino_t ino){assert(ino==42);return &stripe;}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ({struct efs_qlock *q_=append_mu(i);if(w)efs_buf_pressure_watch(q_,1);int r_=efs_qlock_trylock(q_,i,op);if(!r_&&(w))efs_buf_pressure_watch(q_,0);r_;})
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static int fuse_pressure_kick(void){return 1;}
void efs_rdcache_trim(void){}
void efs_dcache_trim_metadata(void){}
efs_ino_t efs_dcache_pressure_ino(efs_ino_t after){selected++;return !inflight && after<42?42:0;}
efs_ino_t efs_dcache_pressure_scan(efs_ino_t after, int any)
{ (void)any; return efs_dcache_pressure_ino(after); }
static void release_body(void){
 assert(owned && owned[0]==0xa5 && owned[HELD_BYTES-1]==0x5a);
 efs_buf_free(owned,HELD_BYTES);owned=NULL;
}
static int pressure_flush_locked(efs_ino_t ino){
 assert(ino==42 && t_drain==1);flushes++;
 if(overdue_after_drain)overdue=1;
 if(unknown_once){unknown_once=0;inflight=1;return EFS_ERR_IO;} /* another call publishes it in the next wait */
 if(!storage_rc)release_body();
 return storage_rc;
}
static int efs_test_pressure_wait(uint64_t end){
 waits++;
 assert(t_pressure_waiter);
 if(real_wait)return native_pressure_wait(end);
 now=ready_at && (!end || ready_at<end)?ready_at:end;
 if(ready_at && now>=ready_at){
  if(heal)storage_rc=0;
  if(locked){efs_buf_pressure_unlock(&stripe);locked=0;}
  if(inflight && owned)release_body();
 }
 return end && now>=end?EFS_ERR_BUSY:EFS_OK;
}
#define efs_buf_pressure_wait efs_test_pressure_wait
'''+fn('fuse_pressure_flush')+'int efs_client_put_cluster_full(void){return 0;}uint64_t efs_client_put_refused(void){return 0;}int efs_client_put_full_since(uint64_t m){(void)m;return 0;}int efs_client_put_full_ask(int c){(void)c;return 0;}void efs_client_put_full_asked(void){} /* K176 */\n'+fn('fuse_write_admit_run')+fn('fuse_write_full')+fn('fuse_write_admit')+r'''
static void reset(uint64_t end,uint64_t ready,int pending){
 assert(!owned && !g_live && !g_reserved && !g_meta_reserved && !t_drain);
 now=1;deadline=end;ready_at=ready;waits=flushes=selected=0;storage_rc=heal=0;
 inflight=pending;owned=efs_buf_alloc(HELD_BYTES);assert(owned);
 owned[0]=0xa5;owned[HELD_BYTES-1]=0x5a;
 if(!inflight){assert(!efs_qlock_lock(&stripe,42,"test"));locked=1;}
}
static void cleanup(int admitted){
 assert(!t_drain);
 if(admitted){
  assert(g_reserved==2u*1024*1024 && g_meta_reserved==4*EFS_DCACHE_ENTRY_BUDGET);
  assert(!owned && !g_live);efs_buf_unreserve();
 }else{
  assert(!g_reserved && !g_meta_reserved);
  if(owned)release_body();
 }
 if(locked){efs_qlock_unlock(&stripe);locked=0;}
 assert(!g_live && !g_reserved && !g_meta_reserved);
}
int main(void){
 assert(!setenv("EFS_DCACHE_HARD_BYTES","33554432",1));
 assert(!efs_qlock_init(&stripe));
 /* A transient stripe held beyond the former 800 ms cutoff is retried. */
 reset(30001,901,0);int rc=fuse_write_admit(262144,0);
 printf("late stripe: rc=%d waits=%u flushes=%u elapsed=%llu reserved=%llu\n",rc,waits,flushes,(unsigned long long)(now-1),(unsigned long long)g_reserved);fflush(stdout);
 assert(!rc && waits==1 && flushes==1 && now==901 && deadline==30001);cleanup(1);
 /* No selectable inode: an in-flight owner releases the real body later. */
 reset(30001,1201,1);assert(!fuse_write_admit(262144,0));
 assert(waits==1 && !flushes && now==1201 && deadline==30001);cleanup(1);
 /* Permanent pressure fails at the inherited bound, never renews it. */
 reset(1001,0,0);assert(fuse_write_admit(262144,0)==-EAGAIN);
 assert(now==1001 && waits==1 && !flushes && selected<=32 && owned);cleanup(0);
 /* Capacity freed exactly at the deadline is not accepted. */
 reset(901,901,1);assert(fuse_write_admit(262144,0)==-EAGAIN);
 assert(now==901 && !owned && waits==1);cleanup(0);
 /* Storage refusal is not a contended stripe and is never hidden/retried. */
 const int errors[]={EFS_ERR_BUSY,EFS_ERR_NET,EFS_ERR_QUOTA,EFS_ERR_NOMEM};
 const int expected[]={-EAGAIN,-EIO,-ENOSPC,-ENOMEM};
 for(unsigned i=0;i<4;i++){
  reset(30001,901,0);storage_rc=errors[i];
  assert(fuse_write_admit(262144,0)==expected[i]);
  assert(now==901 && flushes==1 && owned && deadline==30001);cleanup(0);
 }
 /* K171: a drain's exchange that ran out of the writer's own wait is no storage error: O_NONBLOCK keeps EAGAIN. */
 reset(30001,901,0);efs_qlock_unlock(&stripe);locked=0;storage_rc=EFS_ERR_NET;overdue_after_drain=1;
 assert(fuse_write_admit(262144,0)==-EAGAIN);
 assert(flushes==1 && !waits && owned);cleanup(0);overdue=overdue_after_drain=0;
 /* K171: a drain with no known outcome is not the write()'s error: it waits and is admitted when another call's
  * publication makes room. */
 reset(30001,901,0);unknown_once=1;
 assert(!fuse_write_admit(262144,0));
 assert(waits==2 && flushes==1 && now==901);cleanup(1);
 /* Never a known outcome and no other room: EIO, at the call's end. */
 reset(1001,0,0);efs_qlock_unlock(&stripe);locked=0;storage_rc=EFS_ERR_IO;
 assert(fuse_write_admit(262144,0)==-EIO);
 assert(waits==1 && flushes==2 && now==1001 && owned);cleanup(0);
 /* K171: in a wait scope a drain's BUSY keeps the writer waiting, and with no
  * caller deadline there is no 800 ms bound. */
 for(int bounded=1;bounded>=0;bounded--){
  struct efs_wait_scope scope;
  reset(bounded?30001:0,901,0);efs_qlock_unlock(&stripe);locked=0;
  storage_rc=EFS_ERR_BUSY;heal=1;
  efs_wait_scope_enter(&scope,0);rc=fuse_write_admit(262144,0);efs_wait_scope_leave(&scope);
  assert(!rc && flushes==2 && waits==1 && now==901);cleanup(1);
 }
 /* K396: a drain that only ever answers BUSY commits nothing, so nothing renews the wait: one B, then the refusal. */
 {
  struct efs_wait_scope scope;
  reset(0,0,0);efs_qlock_unlock(&stripe);locked=0;storage_rc=EFS_ERR_BUSY;real_wait=1;
  uint64_t t0=efs_wait_now_ms();
  efs_wait_scope_enter(&scope,0);rc=fuse_write_admit(262144,0);efs_wait_scope_leave(&scope);
  uint64_t took=efs_wait_now_ms()-t0;
  assert(rc==-EAGAIN && owned && flushes<=4 && took>=EFS_WAIT_B_MS && took<2*EFS_WAIT_B_MS);
  cleanup(0);real_wait=0;
 }
 /* Internal callers without a deadline still have a finite fallback. */
 reset(0,0,1);assert(fuse_write_admit(262144,0)==-EAGAIN);
 assert(now==801 && waits==1 && owned && !deadline);cleanup(0);
 reset(1,0,1);assert(fuse_write_admit(262144,0)==-EAGAIN);
 assert(!selected && !waits && owned);cleanup(0);
 puts("pressure wait: late reclaim, real pool credit/ownership, exact deadline, permanent refusal, storage errors and finite fallback PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pressure-wait-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-DEFS_WAIT_B_MS=500u','-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root),'-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=15)
