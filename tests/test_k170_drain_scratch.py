#!/usr/bin/env python3
"""K170: a write meeting cache pressure waits for drain scratch; it does not fail with ENOMEM.

Real bufpool, real fuse_write_admit / fuse_write_admit_run (efs_fuse/write.c), real
fuse_pressure_flush and pressure_flush_locked (efs_fuse/append.c), on real threads. Only the
storage is a model of dcache_flush_pressure_ino: copies from the real pool as dcache_steal_dirty
takes them, a pool worker PUTs each under drain and takes its parity fragment, the flushing thread
frees the copies (not REPORT), a PUT window closing is a progress event; a PUT body is evicted by the
trim after REPORT.
Modes: (scenario) 16 writers, 16 dirty files of 32 chunks, drain headroom for 8 cohorts: every
writer is admitted, none gets ENOMEM (devel: the 9th drain's copy is refused and the write fails
at once); (wake) freed drain scratch wakes a waiter that asked for it and nobody else;
(malloc/mixed_malloc) a real malloc failure still ends in ENOMEM, including an unrelated thread budget refusal;
(report_malloc) a true REPORT allocation error wins a budget cut; (partial) a cohort cut by the budget publishes what it PUT, which returns the scratch;
(deadline) scratch that never returns ends
the write at its deadline with EAGAIN after one wait; (lonebusy, lonebusy2, K171) in a wait
scope a drain that answers BUSY and posts no event: a lone writer runs one more pass at once (admitted
when that one is clean), and a second BUSY in a row waits for an event.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile, sys
import csrc
from sanitize_env import cflags, wrap, timeout
fuse = csrc.module("efs_fuse")
clientw = (Path(__file__).resolve().parents[1] / "src/client/write.c").read_text()
root = Path(__file__).resolve().parents[1]

def fn(name):
    m = re.search(r"^(?:static )?int " + name + r"\([^;]+?\)\n\{", fuse, re.M)
    assert m, name
    return fuse[m.start():fuse.index("\n}", m.end()) + 2]

def cfn(src, signature):
    a = src.index(signature); b = src.index('{', a); depth = 1; i = b + 1
    while depth:
        depth += {'{': 1, '}': -1}.get(src[i], 0); i += 1
    return src[a:i] + '\n'

pipe_struct = re.search(r'struct flush_pipe \{.*?\n\};\n', clientw, re.S).group(0)
pipe_drain = 'static void flush_pipe_unsent(efs_ino_t i,uint32_t c,uint8_t *b,uint32_t l,uint64_t s){(void)i;(void)c;(void)b;(void)l;(void)s;abort();}\n' + cfn(clientw, 'static void flush_pipe_retire(struct flush_pipe *p, uint32_t i)') + \
    '/* the pipes here are never queued on a PUT pool */\nstatic void flush_pipe_reap(struct flush_pipe *p,int wait){(void)p;(void)wait;abort();}\nstatic void flush_pipe_start(struct flush_pipe *p){(void)p;abort();}\n' + \
    cfn(clientw, 'static int flush_pipe_drain(struct flush_pipe *p)')
complete = cfn(clientw, 'static int dcache_flush_complete(')
if not re.search(r'if \(rc == EFS_OK\)\s*__atomic_add_fetch\(&g_puts_done, 1', complete):
    import sys
    print("Assertion `a successful PUT counts in g_puts_done' failed", file=sys.stderr); sys.exit(1)

code = r'''
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
static int fail_puts,fail_malloc,inline_fail,inline_once,report_rc,noise,mixed_refusal,report_error,busy_passes,scoped;static unsigned puts_done;
static void *test_malloc(size_t n){return fail_malloc?NULL:malloc(n);}
static pthread_mutex_t test_mu=PTHREAD_MUTEX_INITIALIZER;
static unsigned calls;
static pthread_mutex_t ent_mu=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t ent_cv=PTHREAD_COND_INITIALIZER;static int entered;
static int counted_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *ts){
 __atomic_fetch_add(&calls,1,__ATOMIC_SEQ_CST);
 pthread_mutex_lock(&ent_mu);entered=1;pthread_cond_broadcast(&ent_cv);pthread_mutex_unlock(&ent_mu); /* ent_mu is never held across a pool call */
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
#define malloc test_malloc
#include "src/client/progress.c"
#include "src/client/bufpool.c"
#undef malloc
#undef pthread_cond_timedwait_relative_np
#undef pthread_cond_timedwait
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static uint64_t ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
int efs_client_session_fenced(void){return 0;}
#define FUSE_PRESSURE_CONTENDED 1
int efs_client_rpc_past_deadline(void){return deadline&&ms()>=deadline;}
static uint64_t stats_now_ms(void){return ms();}
static uint64_t fuse_chunk_size(void){return EFS_CHUNK_SIZE;}
static int fuse_pressure_kick(void){return 1;}

struct chunk_put_job{int rc;efs_ino_t ino;uint32_t ci;uint64_t flush_seq;};struct put_batch{pthread_mutex_t mu;pthread_cond_t cv;};
static int script[8],si;
static void put_pool_run(struct chunk_put_job *j,uint32_t n){(void)j;(void)n;}
static int dcache_flush_complete(struct chunk_put_job *j,uint8_t **c,uint32_t l){(void)j;(void)c;(void)l;return script[si++];}
/* The storage model. NINO files of PIPE dirty chunks each (EFS_WRITE_PIPELINE). */
#define NINO 16
#define PIPE 32
#define CH EFS_CHUNK_SIZE
static struct efs_qlock stripes[NINO+1];
static struct efs_qlock *append_mu(efs_ino_t ino){return &stripes[ino];}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ({struct efs_qlock *q_=append_mu(i);if(w)efs_buf_pressure_watch(q_,1);int r_=efs_qlock_trylock(q_,i,op);if(!r_&&(w))efs_buf_pressure_watch(q_,0);r_;})
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static void *bodies[NINO+1][PIPE];
static int ndirty[NINO+1], npend[NINO+1], nclean[NINO+1], nfreed[NINO+1];
static unsigned reports,flushes,reports_at_second;
/* efs_dcache_flush_pressure_ino as the product runs it: dcache_steal_dirty copies chunks until the
 * pool refuses one (with its exact allocation result), a pool worker PUTs each copy and takes its parity fragment
 * from the drain headroom (dcache_put_now_budgeted), and the flushing thread then frees every copy
 * (dcache_flush_complete); a PUT that succeeded keeps its body until REPORT, one that did not is
 * dirty again. Every closed PUT window is a progress event. */
struct model_job {int *ok; int pressure;};
static void *put_worker(void *arg){
 struct model_job *j=arg; int *ok=j->ok;
 int prev=efs_buf_pressure_alloc_scope(j->pressure);
 struct timespec put={0,3000000};nanosleep(&put,NULL);   /* one slow PUT round */
 if(fail_puts>0){
  int rc;fail_puts--;efs_buf_drain_enter();void *x=efs_buf_alloc_result(1u<<30,&rc);assert(!x);efs_buf_drain_leave();
  for(int i=0;i<PIPE&&ok[i]>=0;i++)ok[i]=rc;
  efs_buf_pressure_alloc_scope(prev);return NULL;
 }
 efs_buf_drain_enter();
 static void *hog[600];static int nh;
 if(!inline_fail)while(nh>0)efs_buf_free(hog[--nh],CH/2);
 if(inline_fail&&!nh)while(nh<600&&(hog[nh]=efs_buf_alloc(CH/2)))nh++;
 for(int i=0;i<PIPE&&ok[i]>=0;i++){int rc;void *par=efs_buf_alloc_result(CH/2,&rc);ok[i]=par?1:rc;if(par)efs_buf_free(par,CH/2);}
 efs_buf_drain_leave();
 efs_buf_pressure_alloc_scope(prev);
 return NULL;
}
static void *noise_thread(void *a){(void)a;return efs_buf_alloc(CH);}
static void *unrelated_refusal(void *p){(void)p;if(mixed_refusal==2)efs_buf_drain_enter();assert(!efs_buf_alloc(1u<<30));if(mixed_refusal==2)efs_buf_drain_leave();return NULL;}
int efs_dcache_flush_pressure_ino(efs_ino_t ino){
 int previous=efs_buf_pressure_alloc_scope(1);
 if(mixed_refusal){pthread_t other;assert(!pthread_create(&other,NULL,unrelated_refusal,NULL));assert(!pthread_join(other,NULL));}
 int rc=EFS_OK,n=0,ok[PIPE+1];void *cp[PIPE];
 if(noise){pthread_t t;void *r;assert(!pthread_create(&t,NULL,noise_thread,NULL));assert(!pthread_join(t,&r));assert(!r);}
 if(__atomic_fetch_add(&flushes,1,__ATOMIC_SEQ_CST)==1)reports_at_second=reports;
 assert(t_drain>0);
 if(busy_passes>0){busy_passes--;efs_buf_pressure_alloc_scope(previous);return EFS_ERR_BUSY;} /* publishes nothing, wakes nobody */
 pthread_mutex_lock(&test_mu);int want=ndirty[ino]<PIPE?ndirty[ino]:PIPE;pthread_mutex_unlock(&test_mu);
 while(n<want){
  int alloc_rc;void *c=efs_buf_alloc_result(CH,&alloc_rc);
  if(!c){rc=alloc_rc;break;}
  cp[n++]=c;
 }
 for(int i=0;i<=PIPE;i++)ok[i]=i<n?0:-1;
 struct model_job mj={ok,efs_buf_pressure_alloc_active()};
 pthread_t w;assert(!pthread_create(&w,NULL,put_worker,&mj));assert(!pthread_join(w,NULL));
 if(inline_once)inline_fail=0;
 for(int i=0;i<n;i++){
  efs_buf_free(cp[i],CH);
  pthread_mutex_lock(&test_mu);
  if(ok[i]==1){npend[ino]++;ndirty[ino]--;__atomic_fetch_add(&puts_done,1,__ATOMIC_SEQ_CST);}
  else if(rc==EFS_OK||(rc==EFS_ERR_DRAIN_BUDGET&&ok[i]!=EFS_ERR_DRAIN_BUDGET))rc=ok[i];
  pthread_mutex_unlock(&test_mu);
  efs_buf_pressure_progress();
 }
 efs_buf_pressure_alloc_scope(previous);
 return rc;
}
uint64_t efs_dcache_puts_done(void){return __atomic_load_n(&puts_done,__ATOMIC_SEQ_CST);}
int efs_client_report_pressure_ino(efs_ino_t ino){
 if(report_error)return report_error;
 struct timespec put={0,3000000};nanosleep(&put,NULL);   /* a slow REPORT */
 pthread_mutex_lock(&test_mu);reports++;int hit=npend[ino]>0;nclean[ino]+=npend[ino];npend[ino]=0;pthread_mutex_unlock(&test_mu);
 if(hit)efs_buf_pressure_progress();             /* dcache_note_committed on a hit: bodies become evictable */
 return report_rc;
}
efs_ino_t efs_dcache_pressure_ino(efs_ino_t after){
 efs_ino_t r=0;
 pthread_mutex_lock(&test_mu);
 for(efs_ino_t i=after+1;i<=NINO&&!r;i++)if(ndirty[i]>0)r=i;
 pthread_mutex_unlock(&test_mu);
 return r;
}
efs_ino_t efs_dcache_pressure_scan(efs_ino_t after, int any)
{ (void)any; return efs_dcache_pressure_ino(after); }
/* Eviction of committed bodies, which the writer's own trim does before every reserve. */
void efs_rdcache_trim(void){
 pthread_mutex_lock(&test_mu);
 for(int i=1;i<=NINO;i++)
  while(nclean[i]>0){nclean[i]--;efs_buf_free(bodies[i][nfreed[i]++],CH);}
 pthread_mutex_unlock(&test_mu);
}
void efs_dcache_trim_metadata(void){}
'''+pipe_struct+pipe_drain+fn('pressure_flush_locked')+fn('fuse_pressure_flush')+'int efs_client_put_cluster_full(void){return 0;}uint64_t efs_client_put_refused(void){return 0;}int efs_client_put_full_since(uint64_t m){(void)m;return 0;}int efs_client_put_full_ask(int c){(void)c;return 0;}void efs_client_put_full_asked(void){} /* K176 */\n'+fn('fuse_write_admit_run')+fn('fuse_write_full')+fn('fuse_write_admit')+r'''
static void prefill(void){
 for(int i=0;i<=NINO;i++)assert(!efs_qlock_init(&stripes[i]));
 for(int i=1;i<=NINO;i++)for(int k=0;k<PIPE;k++){bodies[i][k]=efs_buf_alloc(CH);assert(bodies[i][k]);}
 for(int i=1;i<=NINO;i++)ndirty[i]=PIPE;
 assert(g_live==(uint64_t)NINO*PIPE*CH);
}
static void *parity_one(void *arg){
 int *ok=arg;
 efs_buf_drain_enter();void *p=efs_buf_alloc(CH/2);efs_buf_drain_leave();
 *ok=p!=NULL;                                     /* hold it: all 32 are in flight together */
 return p;
}
struct rel_arg{void **h;int n;};
static void *release_later(void *p){
 struct rel_arg *a=p;
 pthread_mutex_lock(&ent_mu);while(!entered)pthread_cond_wait(&ent_cv,&ent_mu);pthread_mutex_unlock(&ent_mu); /* the writer is waiting: the other drains finish */
 for(int i=0;i<a->n;i++)efs_buf_free(a->h[i],CH);
 return NULL;
}
static int results[NINO];
static uint64_t waited[NINO];
static pthread_mutex_t start_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t start_cv=PTHREAD_COND_INITIALIZER;
static unsigned start_left;
static void start_gate(void){
 assert(!pthread_mutex_lock(&start_mu));assert(start_left);
 if(!--start_left)assert(!pthread_cond_broadcast(&start_cv));
 else while(start_left)assert(!pthread_cond_wait(&start_cv,&start_mu));
 assert(!pthread_mutex_unlock(&start_mu));
}
static void *writer(void *arg){
 int k=(int)(intptr_t)arg;
 uint64_t budget=getenv("K170_BUDGET_MS")?strtoull(getenv("K170_BUDGET_MS"),NULL,10):20000;
 start_gate();
 deadline=ms()+budget;uint64_t t0=ms();
 struct efs_wait_scope sc;if(scoped)efs_wait_scope_enter(&sc,deadline); /* as efs_fuse_write */
 results[k]=fuse_write_admit(CH,0);waited[k]=ms()-t0;
 if(!results[k])efs_buf_unreserve();
 if(scoped)efs_wait_scope_leave(&sc);
 return NULL;
}
static void run_writers(int n){
 pthread_t t[NINO];assert(n<=NINO);
 start_left=(unsigned)n;
 for(int k=0;k<n;k++)assert(!pthread_create(&t[k],NULL,writer,(void*)(intptr_t)k));
 for(int k=0;k<n;k++)assert(!pthread_join(t[k],NULL));
}
#ifdef WAKE_API
static void *freer(void *p){efs_buf_free(p,CH);return NULL;}
static void free_in_thread(void *p){pthread_t t;assert(!pthread_create(&t,NULL,freer,p));assert(!pthread_join(t,NULL));}
static void *progresser(void *p){(void)p;efs_buf_pressure_progress();return NULL;}
static void progress_in_thread(void){pthread_t t;assert(!pthread_create(&t,NULL,progresser,NULL));assert(!pthread_join(t,NULL));}
static void *unlocker(void *p){assert(!efs_qlock_lock(p,1,"test"));efs_buf_pressure_unlock(p);return NULL;}
static void unlock_in_thread(struct efs_qlock *m){pthread_t t;assert(!pthread_create(&t,NULL,unlocker,m));assert(!pthread_join(t,NULL));}
static int waiter_changed(struct efs_buf_pressure_waiter *w){
 pthread_mutex_lock(&g_bp_mu);int c=w->changed;pthread_mutex_unlock(&g_bp_mu);return c;
}
#endif
int main(int argc,char **argv){
 assert(argc==2);
 assert(!setenv("EFS_DCACHE_HARD_BYTES","67108864",1));   /* 512 chunks: NINO*PIPE dirty fills it */
 assert(!setenv("EFS_DCACHE_DRAIN_BYTES","33554432",1));  /* 256 chunks: eight of the sixteen cohorts */
 if(!strcmp(argv[1],"scenario")){
  prefill();run_writers(NINO);
  unsigned enomem=0,eagain=0;uint64_t slowest=0;
  for(int k=0;k<NINO;k++){enomem+=results[k]==-ENOMEM;eagain+=results[k]==-EAGAIN;if(waited[k]>slowest)slowest=waited[k];}
  printf("scenario writers=%d enomem=%u eagain=%u reports=%u slowest_ms=%llu\n",NINO,enomem,eagain,reports,(unsigned long long)slowest);
  for(int k=0;k<NINO;k++)assert(results[k]==0);
  assert(!g_pressure_waiters&&!g_pressure_nwaiters);
 }
 #ifdef WAKE_API
 else if(!strcmp(argv[1],"wake")){
  /* live at hard+drain: bodies up to hard, drain scratch up to the headroom. */
  enum{NS=256-(int)(BUF_PARITY_RESERVE/CH)};
  void *body[512],*scratch[NS];
  for(int i=0;i<512;i++){body[i]=efs_buf_alloc(CH);assert(body[i]);}
  efs_buf_drain_enter();
  for(int i=0;i<NS;i++){scratch[i]=efs_buf_alloc(CH);assert(scratch[i]);}
  efs_buf_drain_leave();
  assert(!scratch_room_locked());
  /* The same budget refusal retains its caller scope; no shared counter. */
  int rc;assert(!efs_buf_alloc_result(CH,&rc));assert(rc==EFS_ERR_NOMEM);
  int prev=efs_buf_pressure_alloc_scope(1);
  assert(!efs_buf_alloc_result(CH,&rc));assert(rc==EFS_ERR_DRAIN_BUDGET);
  efs_buf_pressure_alloc_scope(prev);
  struct efs_buf_pressure_waiter plain,asker;
  pthread_t t;
  /* A waiter that armed for scratch: one freed copy slot is room.
   * Frees come from another thread: a capacity event never wakes its own thread's waiter. */
  efs_buf_pressure_begin(&asker);efs_buf_pressure_need(16u<<20,0);efs_buf_pressure_reset();
  efs_buf_pressure_scratch_arm();
  assert(!waiter_changed(&asker));                /* none yet: the copy slots are all taken */
  /* A foreign event of a pass that published nothing counts, and the next pass starts clean. */
  progress_in_thread();assert(waiter_changed(&asker));
  efs_buf_pressure_reset();efs_buf_pressure_scratch_arm();efs_buf_pressure_scratch(0);assert(!waiter_changed(&asker));
  { struct efs_qlock m;assert(!efs_qlock_init(&m)); /* a stripe this waiter watches is unlocked by its holder */
    efs_buf_pressure_watch(&m,1);unlock_in_thread(&m);assert(waiter_changed(&asker));
    efs_buf_pressure_scratch(0);assert(waiter_changed(&asker));
    efs_buf_pressure_reset(); efs_buf_pressure_scratch_arm(); }
  free_in_thread(scratch[0]);
  assert(waiter_changed(&asker));
  /* The flag lasts one pass: the next arming clears it, and room freed after that wakes nobody. */
  efs_buf_pressure_reset();assert(!waiter_changed(&asker));
  free_in_thread(scratch[2]);
  assert(!waiter_changed(&asker));
  /* A pass that published nothing ignores its own events and keeps another thread's. */
  efs_buf_pressure_reset();efs_buf_pressure_scratch_arm();
  efs_buf_pressure_progress();                    /* its own closed PUT window */
  assert(waiter_changed(&asker));
  efs_buf_pressure_scratch(0);assert(waiter_changed(&asker));        /* room exists: the one retry of an idle pass */
  efs_buf_pressure_reset();efs_buf_pressure_scratch(0);assert(!waiter_changed(&asker));   /* the second waits */
  efs_buf_pressure_scratch_arm();                 /* reset cleared the armed flag */
  free_in_thread(scratch[3]);                     /* another thread gave scratch back */
  efs_buf_pressure_scratch(0);assert(waiter_changed(&asker));
  efs_buf_pressure_reset();
  efs_buf_pressure_scratch(1);assert(waiter_changed(&asker)); /* published: round again */
  efs_buf_pressure_end(&asker);
  /* A waiter that did not arm is not woken by scratch alone: its room is the body budget. */
  efs_buf_pressure_begin(&plain);efs_buf_pressure_need(16u<<20,0);efs_buf_pressure_reset();
  free_in_thread(scratch[1]);
  assert(!waiter_changed(&plain));
  efs_buf_pressure_end(&plain);
  (void)t;
  printf("wake PASS\n");
 }
 #endif
 else if(!strcmp(argv[1],"malloc")||!strcmp(argv[1],"mixed_malloc")||!strcmp(argv[1],"mixed_drain_malloc")){
  mixed_refusal=!strcmp(argv[1],"mixed_drain_malloc")?2:!strcmp(argv[1],"mixed_malloc");
  /* The drain's copy needs a slab and malloc refuses it: a real failure, still ENOMEM, at once. */
  /* A malloc failure on the heap path (a body above one chunk) is not a budget refusal either. */
  fail_malloc=1;{int rc;int prev=efs_buf_pressure_alloc_scope(1);assert(!efs_buf_alloc_result(2*CH,&rc));assert(rc==EFS_ERR_NOMEM);efs_buf_pressure_alloc_scope(prev);}
  fail_malloc=0;prefill();fail_malloc=1;
  run_writers(1);
  printf("malloc rc=%d waited_ms=%llu\n",results[0],(unsigned long long)waited[0]);
  assert(results[0]==-ENOMEM);assert(calls==0);   /* refused at once: no wait was entered */
 }else if(!strcmp(argv[1],"precedence")){
  /* flush_pipe_drain (client write.c, extracted): a typed scratch budget refusal of the steal must not
   * hide a storage error of a PUT in the same pass, and nothing else replaces the first error. */
  struct flush_pipe pp;
  memset(&pp,0,sizeof pp);pp.n=1;pp.rc=EFS_ERR_DRAIN_BUDGET;si=0;script[0]=EFS_ERR_IO;
  assert(flush_pipe_drain(&pp)==EFS_ERR_IO);
  memset(&pp,0,sizeof pp);pp.n=1;pp.rc=EFS_OK;si=0;script[0]=EFS_ERR_NOMEM;
  assert(flush_pipe_drain(&pp)==EFS_ERR_NOMEM);
  memset(&pp,0,sizeof pp);pp.n=2;pp.rc=EFS_ERR_DRAIN_BUDGET;si=0;script[0]=EFS_ERR_DRAIN_BUDGET;script[1]=EFS_ERR_IO;
  assert(flush_pipe_drain(&pp)==EFS_ERR_IO);
  memset(&pp,0,sizeof pp);pp.n=2;pp.rc=EFS_ERR_IO;si=0;script[0]=EFS_ERR_NOMEM;script[1]=EFS_ERR_BUSY;
  assert(flush_pipe_drain(&pp)==EFS_ERR_IO);
  memset(&pp,0,sizeof pp);pp.n=2;pp.rc=EFS_ERR_DRAIN_BUDGET;si=0;script[0]=EFS_ERR_NOMEM;script[1]=EFS_ERR_IO;
  assert(flush_pipe_drain(&pp)==EFS_ERR_NOMEM); /* genuine first error is retained */
  printf("precedence PASS\n");
 }else if(!strcmp(argv[1],"mask")){
  prefill();fail_malloc=1;noise=1;
  run_writers(1);
  printf("mask rc=%d\n",results[0]);
  assert(results[0]==-ENOMEM&&calls==0);
 }else if(!strcmp(argv[1],"partial")||!strcmp(argv[1],"report_malloc")){
  report_error=!strcmp(argv[1],"report_malloc")?EFS_ERR_NOMEM:0;
  /* 24 copies of room are left above the parity reserve: the cohort of 32 is cut after 24 copies,
   * which PUT (their parity fits the reserve). Nothing else will ever REPORT them, so the cut
   * cohort must publish what it PUT or their bodies stay. */
  prefill();
  enum{HELD=256-24-(int)(BUF_PARITY_RESERVE/CH)};
  void *held[HELD];
  efs_buf_drain_enter();
  for(int i=0;i<HELD;i++){held[i]=efs_buf_alloc(CH);assert(held[i]);}
  efs_buf_drain_leave();
  setenv("K170_BUDGET_MS","3000",1);
  run_writers(1);
  printf("partial rc=%d waited_ms=%llu reports=%u flushes=%u\n",results[0],(unsigned long long)waited[0],reports,flushes);
  if(report_error){assert(results[0]==-ENOMEM);assert(calls==0);}
  else {assert(results[0]==0&&reports>=1);assert(reports_at_second>=1);}          /* the cut cohort was REPORTed before the writer retried */
  for(int i=0;i<HELD;i++)efs_buf_free(held[i],CH);
 }else if(!strcmp(argv[1],"reserve")){
  /* Fill the headroom with copies until the pool refuses one, then every pool worker (32 of them)
   * takes its parity fragment at once: all succeed. Without the reserve the copies took it all. */
  prefill();
  efs_buf_drain_enter();
  int nc=0;void *cp[512];
  while((cp[nc]=efs_buf_alloc(CH)))nc++;
  efs_buf_drain_leave();
  pthread_t th[EFS_WRITE_PIPELINE];int ok[EFS_WRITE_PIPELINE];
  for(int i=0;i<EFS_WRITE_PIPELINE;i++){ok[i]=-1;assert(!pthread_create(&th[i],NULL,parity_one,&ok[i]));}
  void *par[EFS_WRITE_PIPELINE];
  for(int i=0;i<EFS_WRITE_PIPELINE;i++)assert(!pthread_join(th[i],&par[i]));
  int bad=0;for(int i=0;i<EFS_WRITE_PIPELINE;i++)bad+=ok[i]!=1;
  printf("reserve copies=%d parity_refused=%d of %d\n",nc,bad,EFS_WRITE_PIPELINE);
  assert(nc==256-(int)(BUF_PARITY_RESERVE/CH)&&!bad);
  for(int i=0;i<EFS_WRITE_PIPELINE;i++)if(par[i])efs_buf_free(par[i],CH/2);
  for(int i=0;i<nc;i++)efs_buf_free(cp[i],CH);
 }else if(!strcmp(argv[1],"late")){
  /* Every copy slot is held; another thread gives them back after the writer enters its wait. The writer must be woken by
   * that free alone (no timer, no event of its own): admitted before its 3 s deadline. */
  prefill();
  enum{HELD4=256-(int)(BUF_PARITY_RESERVE/CH)};
  void *held[HELD4];
  efs_buf_drain_enter();
  for(int i=0;i<HELD4;i++){held[i]=efs_buf_alloc(CH);assert(held[i]);}
  efs_buf_drain_leave();
  setenv("K170_BUDGET_MS","3000",1);
  pthread_t rel;struct rel_arg a={held,HELD4};
  assert(!pthread_create(&rel,NULL,release_later,&a));
  run_writers(1);
  assert(!pthread_join(rel,NULL));
  printf("late rc=%d waited_ms=%llu flushes=%u\n",results[0],(unsigned long long)waited[0],flushes);
  assert(results[0]==0&&flushes>=2);
 }else if(!strcmp(argv[1],"failput")){
  /* Copies fit, every PUT then fails on its parity (inline parity outside the headroom) and the
   * cohort publishes nothing. Each such pass closes n PUT windows and frees n copies on this thread:
   * none of that is a reason to run the pass again: one retry (room exists, nothing else will wake a
   * lone writer), then one wait to the deadline. */
  prefill();inline_fail=1;
  setenv("K170_BUDGET_MS","200",1);
  unsigned c0=calls;
  run_writers(1);
  printf("failput rc=%d flushes=%u cond_waits=%u puts=%u\n",results[0],flushes,calls-c0,puts_done);fflush(stdout);
  assert(results[0]==-EAGAIN&&flushes==1&&puts_done==0&&calls-c0<=1);   /* no room, no foreign event: one wait
  * to the deadline (the retry needs room: the transient and failput2 modes) */
 }else if(!strcmp(argv[1],"failput2")){
  /* Two passes in a row publish nothing with room available: one retry, then the wait. */
  prefill();fail_puts=3;
  setenv("K170_BUDGET_MS","200",1);
  run_writers(1);
  printf("failput2 rc=%d flushes=%u puts=%u\n",results[0],flushes,puts_done);fflush(stdout);
  assert(results[0]==-EAGAIN&&flushes==2&&puts_done==0);
 }else if(!strcmp(argv[1],"transient")){
  /* A lone writer, no other thread: its first pass fails on a refused parity (transient), the retry
   * is clean. Nothing else raises an event, so the one retry is what gets it admitted. */
  prefill();fail_puts=1;
  run_writers(1);
  printf("transient rc=%d flushes=%u puts=%u\n",results[0],flushes,puts_done);
  assert(results[0]==0&&flushes>=2&&puts_done>0);
 }else if(!strcmp(argv[1],"small2")||!strcmp(argv[1],"small4")){
  /* A small memory budget scales the headroom down (efs_buf_fit_memory): with 2 or 4 chunks it must
   * still publish. The reserve takes only what leaves a copy and its parity. */
  pthread_once(&g_bp_once,buf_init);
  g_drain=(uint64_t)(argv[1][5]-'0')*CH;
  prefill();
  run_writers(1);
  printf("%s rc=%d flushes=%u reports=%u\n",argv[1],results[0],flushes,reports);
  assert(results[0]==0&&reports>=1);
 }else if(!strcmp(argv[1],"reportbusy")||!strcmp(argv[1],"reporterr")){
  /* A cut cohort whose REPORT is BUSY is still a scratch pass (it goes round again before the
   * BUSY of the REPORT of the pass that completes ends the write); one whose REPORT has no known
   * outcome (K171) is not the write()'s error: it goes on and is admitted once there is room. */
  prefill();
  enum{HELD5=256-24-(int)(BUF_PARITY_RESERVE/CH)};
  void *held[HELD5];
  efs_buf_drain_enter();
  for(int i=0;i<HELD5;i++){held[i]=efs_buf_alloc(CH);assert(held[i]);}
  efs_buf_drain_leave();
  int busy=argv[1][6]=='b';
  report_rc=busy?EFS_ERR_BUSY:EFS_ERR_IO;
  setenv("K170_BUDGET_MS","1000",1);
  run_writers(1);
  printf("%s rc=%d flushes=%u\n",argv[1],results[0],flushes);
  if(busy)assert(flushes>=2);                     /* the cut was not turned into the REPORT's BUSY */
  else assert(results[0]==0&&flushes>=2);
  for(int i=0;i<HELD5;i++)efs_buf_free(held[i],CH);
 }else if(!strcmp(argv[1],"lonebusy")){
  /* K171: no other thread. Nothing but the writer's own one more pass can admit it. */
  prefill();scoped=1;busy_passes=1;
  setenv("K170_BUDGET_MS","3000",1);
  run_writers(1);
  printf("lonebusy rc=%d waited_ms=%llu flushes=%u\n",results[0],(unsigned long long)waited[0],flushes);fflush(stdout);
  assert(results[0]==0&&flushes>=2&&waited[0]<3000);
 }else if(!strcmp(argv[1],"lonebusy2")){
  /* BUSY on every pass: one more pass, then one wait to the deadline; no poll. */
  prefill();scoped=1;busy_passes=1000;
  setenv("K170_BUDGET_MS","200",1);
  unsigned c0=calls;
  run_writers(1);
  printf("lonebusy2 rc=%d waited_ms=%llu flushes=%u cond_waits=%u\n",results[0],(unsigned long long)waited[0],flushes,calls-c0);fflush(stdout);
  assert(results[0]==-EAGAIN&&waited[0]>=200&&flushes==2&&calls-c0<=2);
 }else if(!strcmp(argv[1],"deadline")){
  /* Scratch that never comes back: wait for it once, end at the deadline with EAGAIN, no polling. */
  prefill();
  enum{HELD3=256-(int)(BUF_PARITY_RESERVE/CH)};   /* every copy slot above the parity reserve */
  void *held[HELD3];
  efs_buf_drain_enter();
  for(int i=0;i<HELD3;i++){held[i]=efs_buf_alloc(CH);assert(held[i]);}
  efs_buf_drain_leave();
  setenv("K170_BUDGET_MS","200",1);
  unsigned c0=calls;
  run_writers(1);
  printf("deadline rc=%d waited_ms=%llu cond_waits=%u flushes=%u\n",results[0],(unsigned long long)waited[0],calls-c0,flushes);
  assert(results[0]==-EAGAIN&&waited[0]>=200);
  assert(calls-c0<=2&&flushes==1);        /* one refused pass, one wait: no retry without an event */
  for(int i=0;i<HELD3;i++)efs_buf_free(held[i],CH);
 }else assert(!"mode");
 return 0;
}
'''
modes = os.environ.get('K170_MODES', 'wake malloc mixed_malloc mixed_drain_malloc mask precedence partial report_malloc late reserve failput failput2 transient small2 small4 reportbusy reporterr lonebusy lonebusy2 deadline scenario').split()
with tempfile.TemporaryDirectory(prefix='efs-k170-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + shlex.split(os.environ.get('EXTRA_CFLAGS', '')) +
                   ['-std=gnu11'] + (['-DWAKE_API'] if 'wake' in modes else []) + ['-Wall', '-Wextra', '-Werror', '-Wno-unused-function'] + ([] if 'clang' in subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['--version'], capture_output=True, text=True).stdout else ['-Wno-tsan']) + [ '-pthread'] + cflags() + [
                    '-I' + str(root), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    for mode in modes:
        subprocess.run(wrap() + [str(p.with_suffix('')), mode], check=True, timeout=timeout(60))
print('K170 PASS: drain scratch refusal waits for its return, real malloc failure and the deadline keep their errors')
