#!/usr/bin/env python3
"""Real pool/condition/PUT completion: controlled interleavings, no timer polling.

No FUSE/server required. Clock/cond syscall wrappers count waits and let the
producer rendezvous before the atomic mutex release; no timing-based sleeps.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout
fuse=csrc.module("efs_fuse")
def fn(name):
    m=re.search(r"^(?:static )?int "+name+r"\([^;]+?\)\n\{",fuse,re.M)
    assert m,name
    return fuse[m.start():fuse.index("\n}",m.end())+2]
root = Path(__file__).resolve().parents[1]
code = r'''
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
static pthread_mutex_t test_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t test_cv=PTHREAD_COND_INITIALIZER;
static unsigned calls;
static int inject_error;
static int counted_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *ts){
 pthread_mutex_lock(&test_mu);calls++;pthread_cond_broadcast(&test_cv);pthread_mutex_unlock(&test_mu);
 if(inject_error)return EINVAL;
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
#include "src/client/put_window.c"
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static uint64_t ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
static struct efs_qlock stripe;
static void *body,*metadata;
static int woke;
static int action,compete,arrived,release_credit,winners;
static void *producer(void *unused){
 (void)unused;
 if(action==1)efs_buf_free(body,32u<<20);
 if(action==2)efs_buf_metadata_free(metadata,4096);
 if(action==3){assert(!efs_buf_reserve_request(4096,4096));efs_buf_unreserve();}
 if(action==4){assert(!efs_buf_reserve_request(4096,4096));} /* TLS destructor */
 if(action==5){assert(!efs_qlock_lock(&stripe,42,"test"));efs_buf_pressure_unlock(&stripe);}
 if(action==6){put_win_open(42, 0, 0);put_win_close(42, 0);}
 return NULL;
}
static void produce(void){pthread_t t;assert(!pthread_create(&t,NULL,producer,NULL));assert(!pthread_join(t,NULL));}
static void *waiter(void *unused){
 (void)unused;struct efs_buf_pressure_waiter w;efs_buf_pressure_begin(&w);
 pthread_cleanup_push(efs_buf_pressure_end,&w);
 uint64_t end=ms()+2000;int rc=efs_buf_pressure_wait(end);
 assert(rc==EFS_OK&&ms()<end); /* woken: at its end a latched notification answers OK too */
 __atomic_store_n(&woke,1,__ATOMIC_RELAXED);pthread_testcancel(); /* eight contenders store it */
 if(compete){
  int admitted=efs_buf_reserve_request(g_hard,4096)==EFS_OK;
  pthread_mutex_lock(&test_mu);winners+=admitted;arrived++;
  pthread_cond_broadcast(&test_cv);
  while(!release_credit)pthread_cond_wait(&test_cv,&test_mu);
  pthread_mutex_unlock(&test_mu);
  if(admitted)efs_buf_unreserve();
 }
 pthread_cleanup_pop(1);return NULL;
}
static void await_calls(unsigned n){
 pthread_mutex_lock(&test_mu);while(calls<n)pthread_cond_wait(&test_cv,&test_mu);pthread_mutex_unlock(&test_mu);
}
#define FUSE_PRESSURE_CONTENDED 1
int efs_client_session_fenced(void){return 0;}
int efs_client_rpc_past_deadline(void){return deadline&&ms()>=deadline;}
static uint64_t stats_now_ms(void){return ms();}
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
efs_ino_t efs_dcache_pressure_ino(efs_ino_t after){return after<42?42:0;}
efs_ino_t efs_dcache_pressure_scan(efs_ino_t after, int any)
{ (void)any; return efs_dcache_pressure_ino(after); }
static int pressure_flush_locked(efs_ino_t ino){
 assert(ino==42&&body);efs_buf_free(body,32u<<20);body=NULL;return EFS_OK;
}
'''+fn('fuse_pressure_flush')+'int efs_client_put_cluster_full(void){return 0;}uint64_t efs_client_put_refused(void){return 0;}int efs_client_put_full_since(uint64_t m){(void)m;return 0;}int efs_client_put_full_ask(int c){(void)c;return 0;}void efs_client_put_full_asked(void){} /* K176 */\n'+fn('fuse_write_admit_run')+fn('fuse_write_full')+fn('fuse_write_admit')+r'''
static int admission_result;
static unsigned admission_budget;
static void *admission(void *unused){
 (void)unused;deadline=ms()+admission_budget;
 admission_result=fuse_write_admit(262144,0);
 if(!admission_result){assert(t_credit_owner->body==2097152);efs_buf_unreserve();}
 else assert(!t_credit_owner->body && !t_credit_owner->metadata);
 return NULL;
}
int main(void){
 assert(!setenv("EFS_DCACHE_HARD_BYTES","33554432",1));
 assert(!efs_qlock_init(&stripe));
 struct efs_buf_pressure_waiter w;efs_buf_pressure_begin(&w);
 /* Every notification before wait must be latched, including credit exit. */
 for(action=1;action<=6;action++){
  efs_buf_pressure_reset();
  if(action==1){body=efs_buf_alloc(32u<<20);assert(body);}
  if(action==2){metadata=efs_buf_metadata_alloc(4096);assert(metadata);}
  if(action==5)efs_buf_pressure_watch(&stripe,1);
  unsigned before=calls;produce();assert(efs_buf_pressure_wait(ms()+200)==EFS_OK);assert(calls==before);
 }
 /* Own scratch and successful stripe probes do not wake the drainer. */
 efs_buf_pressure_reset();body=efs_buf_alloc(32u<<20);assert(body);efs_buf_free(body,32u<<20);
 efs_buf_pressure_watch(&stripe,1);assert(!efs_qlock_lock(&stripe,42,"test"));
 efs_buf_pressure_watch(&stripe,0);efs_buf_pressure_unlock(&stripe);assert(!w.changed);
 /* Own PUT completion DOES advance the bounded cohort walk. */
 put_win_open(42, 0, 0);put_win_close(42, 0);assert(w.changed);
 efs_buf_pressure_reset();
 /* Interest precedes trylock: unlock even before trylock is not missed. */
 efs_buf_pressure_watch(&stripe,1);action=5;produce();
 assert(!efs_qlock_trylock(&stripe,42,"test"));efs_buf_pressure_watch(&stripe,0);
 efs_buf_pressure_unlock(&stripe);assert(efs_buf_pressure_wait(ms()+200)==EFS_OK);
 /* Permanent pressure: one wait to the bound, without timer retries. */
 efs_buf_pressure_reset();unsigned before=calls;uint64_t start=ms();
 assert(efs_buf_pressure_wait(start+60)==EFS_ERR_BUSY);
 assert(ms()>=start+60 && calls==before+1);
 inject_error=1;assert(efs_buf_pressure_wait(ms()+200)==EFS_ERR_IO);inject_error=0;
 efs_buf_pressure_end(&w);assert(!g_pressure_waiters);
 /* All contenders wake on one real body release; credit remains atomic. */
 enum {N=8};pthread_t th[N];compete=1;body=efs_buf_alloc(32u<<20);assert(body);before=calls;
 for(int i=0;i<N;i++)assert(!pthread_create(&th[i],NULL,waiter,NULL));
 await_calls(before+N);action=1;produce();
 pthread_mutex_lock(&test_mu);
 while(arrived<N)pthread_cond_wait(&test_cv,&test_mu);
 assert(winners==1);release_credit=1;pthread_cond_broadcast(&test_cv);
 pthread_mutex_unlock(&test_mu);
 for(int i=0;i<N;i++)assert(!pthread_join(th[i],NULL));
 assert(!g_pressure_waiters);
 /* Spurious wake re-enters the same deadline. The wait is no cancellation
  * point: a cancel takes effect only after the notification has ended it, and
  * the caller's handler then removes the stack registration. */
 compete=0;woke=0;before=calls;assert(!pthread_create(&th[0],NULL,waiter,NULL));await_calls(before+1);
 efs_cv_broadcast(&g_pressure_cv);
 await_calls(before+2);assert(!pthread_cancel(th[0]));void *result;
 efs_buf_pressure_progress();
 assert(!pthread_join(th[0],&result)&&result==PTHREAD_CANCELED&&woke);assert(!g_pressure_waiters);
 assert(!g_live&&!g_reserved&&!g_metadata&&!g_meta_reserved);
 /* Integrated production admission: real contended stripe -> notification
  * -> drain -> reservation; then permanent pressure to its sole deadline. */
 body=efs_buf_alloc(32u<<20);assert(body);assert(!efs_qlock_lock(&stripe,42,"test"));
 before=calls;admission_budget=2000;
 assert(!pthread_create(&th[0],NULL,admission,NULL));await_calls(before+1);
 efs_buf_pressure_unlock(&stripe);assert(!pthread_join(th[0],NULL));
 assert(!admission_result&&!body&&!g_live&&!g_reserved&&!g_pressure_waiters);
 body=efs_buf_alloc(32u<<20);assert(body);assert(!efs_qlock_lock(&stripe,42,"test"));
 before=calls;admission_budget=60;
 assert(!pthread_create(&th[0],NULL,admission,NULL));assert(!pthread_join(th[0],NULL));
 assert(admission_result==-EAGAIN&&body&&calls==before+1&&!g_reserved&&!g_pressure_waiters);
 efs_buf_pressure_unlock(&stripe);efs_buf_free(body,32u<<20);
 printf("notifications PASS: six pre-wait owners, atomic sleep race, eight waiters, own-progress filtering, spurious wake, timeout, wait error, cancellation after the wait; timeout waits=1 duration>=60ms\n");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pressure-notify-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    cc=shlex.split(os.environ.get('CC','cc'))
    # gcc's TSan does not model bufpool.c's fences (they are K153's) and says so.
    gcc=[] if 'clang' in subprocess.run(cc+['--version'],capture_output=True,text=True).stdout else ['-Wno-tsan']
    subprocess.run(cc+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+gcc+cflags()+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root),'-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run(wrap()+[str(p.with_suffix(''))],check=True,timeout=timeout(15))
