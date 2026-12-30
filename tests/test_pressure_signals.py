#!/usr/bin/env python3
"""K153 follow-up: every event that can end a pressure wait wakes it; none spins.

Real bufpool, real fuse_write_admit (efs_fuse/write.c), real efs_rdcache_unpin
(read.c) and dcache_pin_release (write.c) on actual threads. Waits are counted
through a wrapped pthread_cond_timedwait, so no case depends on a poll interval;
a lost wake ends at the case's deadline (3 s or more) and fails its assertion.
Cases: (1) a pass with no new event blocks and does not spin; (2) a fenced
session ends the wait promptly with EIO; (3) the last read-cache unpin wakes;
(4) a dcache pin release wakes; (5) the production source keeps the commit and
fence signals (dcache_note_committed, both fence latches).
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
fuse = csrc.module("efs_fuse")
root = Path(__file__).resolve().parents[1]

def fn(name):
    m = re.search(r"^(?:static )?int " + name + r"\([^;]+?\)\n\{", fuse, re.M)
    assert m, name
    return fuse[m.start():fuse.index("\n}", m.end()) + 2]

def cfn(path, name):
    s = (root / path).read_text()
    m = re.search(r"^(?:static )?[^\n;]*\b" + name + r"\([^;]+?\)\n\{", s, re.M)
    assert m, name
    return s[m.start():s.index("\n}", m.end()) + 2]

code = r'''
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
static pthread_mutex_t test_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t test_cv=PTHREAD_COND_INITIALIZER;
static unsigned calls;
static int counted_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *ts){
 pthread_mutex_lock(&test_mu);calls++;pthread_cond_broadcast(&test_cv);pthread_mutex_unlock(&test_mu);
#ifdef __APPLE__
 return pthread_cond_timedwait_relative_np(cv,mu,ts);
#else
 return pthread_cond_timedwait(cv,mu,ts);
#endif
}
#ifdef __APPLE__
#define pthread_cond_timedwait_relative_np counted_wait
#else
#define pthread_cond_timedwait counted_wait
#endif
#include "src/client/progress.c"
#include "src/client/bufpool.c"
uint64_t efs_dcache_puts_done(void){return 0;}
#undef pthread_cond_timedwait_relative_np
#undef pthread_cond_timedwait
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static uint64_t ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
static void await_calls(unsigned n){
 pthread_mutex_lock(&test_mu);while(calls<n)pthread_cond_wait(&test_cv,&test_mu);pthread_mutex_unlock(&test_mu);
}
static int fenced;
int efs_client_session_fenced(void){return __atomic_load_n(&fenced,__ATOMIC_ACQUIRE);}
#define FUSE_PRESSURE_CONTENDED 1
int efs_client_rpc_past_deadline(void){return deadline&&ms()>=deadline;}
static uint64_t stats_now_ms(void){return ms();}
static uint64_t fuse_chunk_size(void){return EFS_CHUNK_SIZE;}
static struct efs_qlock stripe;
static struct efs_qlock *append_mu(efs_ino_t ino){(void)ino;return &stripe;}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ({struct efs_qlock *q_=append_mu(i);if(w)efs_buf_pressure_watch(q_,1);int r_=efs_qlock_trylock(q_,i,op);if(!r_&&(w))efs_buf_pressure_watch(q_,0);r_;})
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static int fuse_pressure_kick(void){return 1;}
static unsigned trims,trim_calls,unpin_on_call;
static int held_pins;
static void *pinned_body;
/* A trim that scans a pinned body skips it; the last unpin then signals right after the scan. */
void efs_rdcache_trim(void){
 trims++;
 if(held_pins){if(++trim_calls==unpin_on_call){held_pins=0;efs_buf_pressure_progress();}}
 else if(pinned_body){efs_buf_free(pinned_body,32u<<20);pinned_body=NULL;}
}
void efs_dcache_trim_metadata(void){}
static unsigned selections, inject_progress_at;
efs_ino_t efs_dcache_pressure_ino(efs_ino_t after){
 if(++selections==inject_progress_at)efs_buf_pressure_progress();
 return after<42?42:0;
}
efs_ino_t efs_dcache_pressure_scan(efs_ino_t after, int any)
{ (void)any; return efs_dcache_pressure_ino(after); }
static int pressure_flush_locked(efs_ino_t ino){(void)ino;return EFS_OK;}
'''+fn('fuse_pressure_flush')+'int efs_client_put_cluster_full(void){return 0;}uint64_t efs_client_put_refused(void){return 0;}int efs_client_put_full_since(uint64_t m){(void)m;return 0;}int efs_client_put_full_ask(int c){(void)c;return 0;}void efs_client_put_full_asked(void){} /* K176 */\n'+fn('fuse_write_admit_run')+fn('fuse_write_full')+fn('fuse_write_admit')+r'''
static int result;
static uint64_t elapsed_ms;
static void *admission(void *budget){
 uint64_t t0=ms();deadline=t0+(uint64_t)(uintptr_t)budget; /* one reading: elapsed_ms is from the same start */
 result=fuse_write_admit(262144,0);elapsed_ms=ms()-t0;
 if(!result)efs_buf_unreserve();
 return NULL;
}
/* read.c: the last unpin of a read-cache body. */
#define RDCACHE_WAYS 2
#define RDCACHE_STRIPES 1
struct rdcache_ent{efs_ino_t ino;uint32_t ci;uint8_t *data;uint32_t len,tick;uint64_t gen;int pending,pins;};
static struct{struct rdcache_ent e[1][RDCACHE_WAYS];}g_rdcache;
static pthread_mutex_t rd_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t *rdcache_mu(uint32_t s){(void)s;return &rd_mu;}
'''+cfn('src/client/read.c','efs_rdcache_unpin')+r'''
/* write.c: a pinned dcache entry released. */
struct dcache_ent{efs_ino_t ino;int pin_held,stalled,snapshots;};
static pthread_mutex_t g_dcache_pin_mu=PTHREAD_MUTEX_INITIALIZER;
static uint64_t pin_keys[8],pin_counts[8],g_dcache_pin_mask=7,g_dcache_pin_count;
static uint64_t *g_dcache_pin_keys=pin_keys,*g_dcache_pin_counts=pin_counts;
'''+cfn('src/client/write.c','dcache_pin_release')+r'''
static int wait_rc;
static uint64_t wait_ms,need_bytes,need_meta;
static void *waiter(void *budget){
 struct efs_buf_pressure_waiter w;efs_buf_pressure_begin(&w);
 pthread_cleanup_push(efs_buf_pressure_end,&w);
 if(need_bytes||need_meta)efs_buf_pressure_need(need_bytes,need_meta);
 efs_buf_pressure_reset();uint64_t t0=ms();
 wait_rc=efs_buf_pressure_wait(ms()+(uint64_t)(uintptr_t)budget);wait_ms=ms()-t0;
 pthread_cleanup_pop(1);return NULL;
}
/* Run a waiter, release it with `act` once it is asleep, return its verdict. */
static void woken_by(void (*act)(void)){
 pthread_t t;unsigned before;
 pthread_mutex_lock(&test_mu);before=calls;pthread_mutex_unlock(&test_mu);
 assert(!pthread_create(&t,NULL,waiter,(void*)(uintptr_t)3000));
 await_calls(before+1);act();assert(!pthread_join(t,NULL));
 assert(wait_rc==EFS_OK);assert(wait_ms<1500);assert(!g_pressure_waiters);
}
static void act_unreserve(void){efs_buf_unreserve();}
static void act_commit(void){efs_buf_pressure_progress();}
static struct rdcache_ent rd;
static void act_unpin(void){efs_rdcache_unpin(&rd);}
static struct dcache_ent dc;
static void act_dcache(void){pthread_mutex_lock(&rd_mu);pthread_mutex_unlock(&rd_mu);dcache_pin_release(&dc);}
static void *fence_and_free(void *b){
 __atomic_store_n(&fenced,1,__ATOMIC_RELEASE);efs_buf_free(b,32u<<20);efs_buf_pressure_progress();return NULL;
}
/* Lost-wake race, the store-buffer pattern: after a rendezvous the signaler publishes `flag` with a
 * RELEASE store (a plain MOV on x86-64, as efs_client_session_end's latch is) and signals, then sets
 * `done`; the waiter registers (begin), re-arms (reset), checks `flag`, and otherwise sleeps in short
 * slices. A slow signaler is not a miss: only once `done` shows the signal completed while the waiter was
 * registered, a waiter that is still not marked changed is a lost wake (the latched flag makes the check
 * immediate). Rounds: PRESSURE_RACE_ROUNDS. The gate's default (20000) is only a smoke check of the
 * harness and of the signal path: it is unlikely to kill the dropped-signaler-fence mutant, which
 * scripts/evidence/k153/pressure_mutants.py kills with 4M rounds on x86-64. */
static int flag,done,arrive,stress_miss,stress_quit,stress_rounds,race_rounds;
static void rendezvous(int k){
 __atomic_fetch_add(&arrive,1,__ATOMIC_SEQ_CST);
 for(unsigned spin=0;__atomic_load_n(&arrive,__ATOMIC_SEQ_CST)<2*(k+1);spin++)if(spin>2000)sched_yield();
}
static void *stress_waiter(void *unused){
 (void)unused;
 for(int k=0;k<race_rounds;k++){
  rendezvous(2*k);
  struct efs_buf_pressure_waiter w;efs_buf_pressure_begin(&w);efs_buf_pressure_reset();
  if(__atomic_load_n(&flag,__ATOMIC_ACQUIRE)!=k+1){
   int rc;
   do rc=efs_buf_pressure_wait(ms()+20);
   while(rc!=EFS_OK&&__atomic_load_n(&done,__ATOMIC_ACQUIRE)!=k+1);
   if(rc!=EFS_OK&&efs_buf_pressure_wait(ms()+1)!=EFS_OK&&++stress_miss>=3)
    __atomic_store_n(&stress_quit,1,__ATOMIC_SEQ_CST);
  }
  efs_buf_pressure_end(&w);
  rendezvous(2*k+1);
  stress_rounds=k+1;
  if(__atomic_load_n(&stress_quit,__ATOMIC_SEQ_CST))break;
 }
 return NULL;
}
static void *stress_signaler(void *unused){
 (void)unused;
 for(int k=0;k<race_rounds;k++){
  rendezvous(2*k);
  __atomic_store_n(&flag,k+1,__ATOMIC_RELEASE);efs_buf_pressure_progress();
  __atomic_store_n(&done,k+1,__ATOMIC_RELEASE);
  rendezvous(2*k+1);
  if(__atomic_load_n(&stress_quit,__ATOMIC_SEQ_CST))break;
 }
 return NULL;
}
static void *fencer(void *unused){
 (void)unused;__atomic_store_n(&fenced,1,__ATOMIC_RELEASE);efs_buf_pressure_progress();return NULL;
}
int main(void){
 assert(!setenv("EFS_DCACHE_HARD_BYTES","33554432",1));
 assert(!efs_qlock_init(&stripe));
 void *body=efs_buf_alloc(32u<<20);assert(body);pthread_t t;unsigned before;
 /* (1) One progress event during pass 1 buys exactly one more pass (trims: the
  * entry's own, then one per pass); a pass without a new event blocks to the deadline. A writer that never clears
  * its latch would spin here, trimming thousands of times. */
 assert(!efs_qlock_lock(&stripe,42,"test"));before=calls;inject_progress_at=1;
 assert(!pthread_create(&t,NULL,admission,(void*)(uintptr_t)80));assert(!pthread_join(t,NULL));
 assert(result==-EAGAIN);
 assert(trims==3);
 assert(calls==before+1);
 assert(elapsed_ms>=80);
 /* (2) A fence ends a blocked admission with EIO, long before its deadline. */
 selections=0;inject_progress_at=0;pthread_mutex_lock(&test_mu);before=calls;pthread_mutex_unlock(&test_mu);
 assert(!pthread_create(&t,NULL,admission,(void*)(uintptr_t)5000));await_calls(before+1);
 pthread_t f;assert(!pthread_create(&f,NULL,fencer,NULL));assert(!pthread_join(f,NULL));
 assert(!pthread_join(t,NULL));
 assert(result==-EIO&&elapsed_ms<1500&&!g_reserved&&!g_pressure_waiters);
 __atomic_store_n(&fenced,0,__ATOMIC_RELEASE);
 /* (2c) A fence and room arriving together: the wake must fail closed, not admit. */
 pthread_mutex_lock(&test_mu);before=calls;pthread_mutex_unlock(&test_mu);
 assert(!pthread_create(&t,NULL,admission,(void*)(uintptr_t)5000));await_calls(before+1);
 assert(!pthread_create(&f,NULL,fence_and_free,body));assert(!pthread_join(f,NULL));assert(!pthread_join(t,NULL));
 assert(result==-EIO&&!g_reserved&&!g_live);
 __atomic_store_n(&fenced,0,__ATOMIC_RELEASE);body=efs_buf_alloc(32u<<20);assert(body);
 /* (2b) A progress event between a trim's scan and the wait is not lost: the last unpin of
  * a read-cache body lands right after a trim skipped it (before the waiter registered, and
  * so signalled nobody); the waiter must trim again before it sleeps, with every stripe held. */
 pthread_mutex_lock(&test_mu);trim_calls=0;pthread_mutex_unlock(&test_mu);
 held_pins=1;unpin_on_call=1;pinned_body=body;
 assert(!pthread_create(&t,NULL,admission,(void*)(uintptr_t)5000));assert(!pthread_join(t,NULL));
 assert(result==0&&elapsed_ms<1500&&!pinned_body&&!g_pressure_waiters);
 body=NULL;
 efs_qlock_unlock(&stripe);if(body)efs_buf_free(body,32u<<20);
  /* (5) A capacity release wakes only a waiter the room can satisfy; progress wakes all. */
 {
  void *a=efs_buf_alloc(20u<<20),*b=efs_buf_alloc(12u<<20);assert(a&&b);need_bytes=16u<<20;
  pthread_t wt;unsigned c0;pthread_mutex_lock(&test_mu);c0=calls;pthread_mutex_unlock(&test_mu);
  assert(!pthread_create(&wt,NULL,waiter,(void*)(uintptr_t)3000));await_calls(c0+1);
  efs_buf_free(b,12u<<20);                      /* 12 MiB of room: not enough for 16 */
  pthread_mutex_lock(&g_bp_mu);assert(g_pressure_waiters&&!g_pressure_waiters->changed);pthread_mutex_unlock(&g_bp_mu);
  efs_buf_free(a,20u<<20);                      /* 32 MiB: enough */
  assert(!pthread_join(wt,NULL));assert(wait_rc==EFS_OK&&wait_ms<1500);
  need_bytes=0;
 }
 /* (5b) Releasing a held credit is judged after the decrement. */
 {
  assert(!efs_buf_reserve_request(30u<<20,0));need_bytes=16u<<20;
  woken_by(act_unreserve);need_bytes=0;
 }
 /* (5c) A commit makes an idle bodyless entry the waiter's own trim could free. The waiter is blocked
  * on body room with metadata room to spare; the commit signal must wake it anyway, because another
  * thread can take the metadata afterwards and no later event would be judged in its favour. */
 {
  assert(!efs_buf_reserve_request(30u<<20,0));need_bytes=16u<<20;need_meta=4096;
  woken_by(act_commit);
  efs_buf_unreserve();need_bytes=0;need_meta=0;
 }
 /* (6b) the same, from two threads: no round may end in a stall */
 {
  const char *rr=getenv("PRESSURE_RACE_ROUNDS");race_rounds=rr?atoi(rr):20000;
  pthread_t a,b;assert(!pthread_create(&a,NULL,stress_waiter,NULL));assert(!pthread_create(&b,NULL,stress_signaler,NULL));
  assert(!pthread_join(a,NULL));assert(!pthread_join(b,NULL));printf("race rounds=%d misses=%d\n",stress_rounds,stress_miss);assert(!stress_miss&&!g_pressure_nwaiters);
 }
 /* (6) A signaler that finds a registered waiter wakes it through the lock-free count. */
 {
  struct efs_buf_pressure_waiter w;efs_buf_pressure_begin(&w);efs_buf_pressure_reset();
  efs_buf_pressure_progress();assert(w.changed);efs_buf_pressure_end(&w);assert(!g_pressure_nwaiters);
  efs_buf_pressure_progress();                  /* nobody waits: no lock, no state */
 }
 /* (3) the last unpin of a read-cache body wakes a waiter */
 rd.pins=2;efs_rdcache_unpin(&rd);assert(rd.pins==1);
 rd.pins=1;woken_by(act_unpin);assert(rd.pins==0);
 /* (4) a dcache pin release wakes a waiter */
 dc.ino=42;dc.pin_held=1;g_dcache_pin_keys[42&7]=42;g_dcache_pin_counts[42&7]=1;g_dcache_pin_count=1;
 woken_by(act_dcache);assert(!dc.pin_held&&!g_dcache_pin_count);
 printf("signals PASS: no spin without a new event, fence ends the wait with EIO, read unpin and dcache pin release wake\n");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pressure-signals-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + shlex.split(os.environ.get('EXTRA_CFLAGS', '')) +
                   ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread',
                    '-I' + str(root), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=30)

# (5) Source order: the signals the behavioural cases cannot reach.
w = (root / 'src/client/write.c').read_text()
m = re.search(r"^static int dcache_note_committed\([^;]+?\)\n\{", w, re.M)
body = w[m.start():w.index("\n}\n", m.end())]
assert 'if (returned)\n        efs_buf_pressure_renew();\n    else if (hit)\n        efs_buf_pressure_progress();' in body, \
    'a commit must signal pressure waiters'
i = open(root / 'src/client/inode_rpc.c').read()
for latch in ('__atomic_exchange_n(&g_client.session_fenced,1,__ATOMIC_ACQ_REL);',
              '__atomic_store_n(&g_client.session_fenced,1,__ATOMIC_RELEASE);'):
    at = i.index(latch)
    assert 'efs_buf_pressure_progress();' in i[at:at + 700], 'fence latch must signal pressure waiters: ' + latch
print('signal sites PASS: dcache_note_committed, both fence latches')
