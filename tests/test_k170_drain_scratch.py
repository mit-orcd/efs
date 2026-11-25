#!/usr/bin/env python3
"""K170: a write meeting cache pressure waits for drain scratch; it does not fail with ENOMEM.

Real bufpool, real fuse_write_admit / fuse_write_admit_run (efs_fuse/write.c), real
fuse_pressure_flush and pressure_flush_locked (efs_fuse/append.c), on real threads. Only the
storage is a model: a flush takes its copies from the real pool with efs_buf_alloc, as
dcache_steal_dirty does, and a REPORT frees them after a slow PUT; clean bodies are evicted by the
trim. REPORT sends no progress signal, so only the pool's own frees can wake a waiter.
Modes: (scenario) 16 writers, 16 dirty files of 32 chunks, drain headroom for 8 cohorts: every
writer is admitted, none gets ENOMEM (devel: the 9th drain's copy is refused and the write fails
at once); (wake) freed drain scratch wakes a waiter that asked for it and nobody else;
(malloc) a real malloc failure still ends in ENOMEM; (partial) a cohort cut by the budget publishes what it PUT, which returns the scratch;
(deadline) scratch that never returns ends
the write at its deadline with EAGAIN after one wait.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout
fuse = csrc.module("efs_fuse")
root = Path(__file__).resolve().parents[1]

def fn(name):
    m = re.search(r"^(?:static )?int " + name + r"\([^;]+?\)\n\{", fuse, re.M)
    assert m, name
    return fuse[m.start():fuse.index("\n}", m.end()) + 2]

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
static int fail_malloc;
static void *test_malloc(size_t n){return fail_malloc?NULL:malloc(n);}
static pthread_mutex_t test_mu=PTHREAD_MUTEX_INITIALIZER;
static unsigned calls;
static int counted_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *ts){
 __atomic_fetch_add(&calls,1,__ATOMIC_SEQ_CST);   /* the pool mutex is held here: no test lock */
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
#include "src/client/bufpool.c"
#undef malloc
#undef pthread_cond_timedwait_relative_np
#undef pthread_cond_timedwait
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static uint64_t ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
int efs_client_session_fenced(void){return 0;}
#define FUSE_PRESSURE_CONTENDED 1
int efs_client_rpc_past_deadline(void){return deadline&&ms()>=deadline;}
static uint64_t stats_now_ms(void){return ms();}
static uint64_t fuse_chunk_size(void){return EFS_CHUNK_SIZE;}
static int fuse_pressure_kick(void){return 1;}

/* The storage model. NINO files of PIPE dirty chunks each (EFS_WRITE_PIPELINE). */
#define NINO 16
#define PIPE 32
#define CH EFS_CHUNK_SIZE
static pthread_mutex_t stripes[NINO+1];
static pthread_mutex_t *append_mu(efs_ino_t ino){return &stripes[ino];}
static void *bodies[NINO+1][PIPE], *copies[NINO+1][PIPE];
static int ndirty[NINO+1], ncopy[NINO+1], nclean[NINO+1], nfreed[NINO+1];
static unsigned reports;
int efs_dcache_flush_pressure_ino(efs_ino_t ino){
 int rc=EFS_OK;
 assert(t_drain>0);
 while(ndirty[ino]>0){
  void *c=efs_buf_alloc(CH);                    /* dcache_steal_dirty: the snapshot copy */
  if(!c){rc=EFS_ERR_NOMEM;break;}
  copies[ino][ncopy[ino]++]=c;ndirty[ino]--;
 }
 return rc;
}
int efs_client_report_pressure_ino(efs_ino_t ino){
 struct timespec put={0,3000000};nanosleep(&put,NULL);   /* a slow PUT and REPORT: 3 ms */
 pthread_mutex_lock(&test_mu);reports++;
 while(ncopy[ino]>0){efs_buf_free(copies[ino][--ncopy[ino]],CH);nclean[ino]++;}
 pthread_mutex_unlock(&test_mu);
 return EFS_OK;                                  /* no efs_buf_pressure_progress(): frees only */
}
efs_ino_t efs_dcache_pressure_ino(efs_ino_t after){
 efs_ino_t r=0;
 pthread_mutex_lock(&test_mu);
 for(efs_ino_t i=after+1;i<=NINO&&!r;i++)if(ndirty[i]>0)r=i;
 pthread_mutex_unlock(&test_mu);
 return r;
}
/* Eviction of clean bodies, which the writer's own trim does before every reserve. */
void efs_rdcache_trim(void){
 pthread_mutex_lock(&test_mu);
 for(int i=1;i<=NINO;i++)
  while(nclean[i]>0){nclean[i]--;efs_buf_free(bodies[i][nfreed[i]++],CH);}
 pthread_mutex_unlock(&test_mu);
}
void efs_dcache_trim_metadata(void){}
'''+fn('pressure_flush_locked')+fn('fuse_pressure_flush')+fn('fuse_write_admit_run')+fn('fuse_write_admit')+r'''
static void prefill(void){
 for(int i=0;i<=NINO;i++)pthread_mutex_init(&stripes[i],NULL);
 for(int i=1;i<=NINO;i++)for(int k=0;k<PIPE;k++){bodies[i][k]=efs_buf_alloc(CH);assert(bodies[i][k]);}
 for(int i=1;i<=NINO;i++)ndirty[i]=PIPE;
 assert(g_live==(uint64_t)NINO*PIPE*CH);
}
static int results[NINO];
static uint64_t waited[NINO];
static pthread_barrier_t go;
static void *writer(void *arg){
 int k=(int)(intptr_t)arg;
 uint64_t budget=getenv("K170_BUDGET_MS")?strtoull(getenv("K170_BUDGET_MS"),NULL,10):20000;
 pthread_barrier_wait(&go);
 deadline=ms()+budget;uint64_t t0=ms();
 results[k]=fuse_write_admit(CH);waited[k]=ms()-t0;
 if(!results[k])efs_buf_unreserve();
 return NULL;
}
static void run_writers(int n){
 pthread_t t[NINO];assert(n<=NINO);
 assert(!pthread_barrier_init(&go,NULL,(unsigned)n));
 for(int k=0;k<n;k++)assert(!pthread_create(&t[k],NULL,writer,(void*)(intptr_t)k));
 for(int k=0;k<n;k++)assert(!pthread_join(t[k],NULL));
}
#ifdef WAKE_API
static void *freer(void *p){efs_buf_free(p,CH);return NULL;}
static void free_in_thread(void *p){pthread_t t;assert(!pthread_create(&t,NULL,freer,p));assert(!pthread_join(t,NULL));}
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
  void *body[512],*scratch[256];
  for(int i=0;i<512;i++){body[i]=efs_buf_alloc(CH);assert(body[i]);}
  efs_buf_drain_enter();
  for(int i=0;i<256;i++){scratch[i]=efs_buf_alloc(CH);assert(scratch[i]);}
  efs_buf_drain_leave();
  /* A budget refusal of a demand allocation is counted as one; a prefetch refusal is not. */
  uint64_t r0=efs_buf_alloc_refusals();
  assert(!efs_buf_alloc_prefetch(CH));assert(efs_buf_alloc_refusals()==r0);
  assert(!efs_buf_alloc(CH));assert(efs_buf_alloc_refusals()==r0+1);
  struct efs_buf_pressure_waiter plain,asker;
  pthread_t t;
  /* A waiter that asked for scratch: one freed scratch chunk is room for the next copy.
   * Frees come from another thread: a capacity event never wakes its own thread's waiter. */
  efs_buf_pressure_begin(&asker);efs_buf_pressure_need(16u<<20,0);efs_buf_pressure_reset();
  efs_buf_pressure_scratch();
  assert(!waiter_changed(&asker));                /* none yet: live is at the cap */
  free_in_thread(scratch[0]);
  assert(waiter_changed(&asker));
  efs_buf_pressure_end(&asker);
  /* A waiter that did not ask is not woken by scratch alone: its room is the body budget. */
  efs_buf_pressure_begin(&plain);efs_buf_pressure_need(16u<<20,0);efs_buf_pressure_reset();
  free_in_thread(scratch[1]);
  assert(!waiter_changed(&plain));
  efs_buf_pressure_end(&plain);
  /* Scratch freed before the registration: the registration finds the room, changed at once. */
  efs_buf_pressure_begin(&asker);efs_buf_pressure_need(16u<<20,0);efs_buf_pressure_reset();
  efs_buf_pressure_scratch();
  assert(waiter_changed(&asker));
  efs_buf_pressure_end(&asker);
  (void)t;
  printf("wake PASS\n");
 }
 #endif
 else if(!strcmp(argv[1],"malloc")){
  /* The drain's copy needs a slab and malloc refuses it: a real failure, still ENOMEM, at once. */
  prefill();fail_malloc=1;
  run_writers(1);
  printf("malloc rc=%d waited_ms=%llu\n",results[0],(unsigned long long)waited[0]);
  assert(results[0]==-ENOMEM);assert(waited[0]<2000);
 }else if(!strcmp(argv[1],"partial")){
  /* Only 16 scratch chunks are left: the cohort of 32 is cut after 16 PUTs. Nothing else will
   * ever REPORT them, so the cut cohort must publish what it PUT or the scratch never returns. */
  prefill();
  void *held[240];
  efs_buf_drain_enter();
  for(int i=0;i<240;i++){held[i]=efs_buf_alloc(CH);assert(held[i]);}
  efs_buf_drain_leave();
  setenv("K170_BUDGET_MS","3000",1);
  run_writers(1);
  printf("partial rc=%d waited_ms=%llu reports=%u\n",results[0],(unsigned long long)waited[0],reports);
  assert(results[0]==0&&waited[0]<1500);
  for(int i=0;i<240;i++)efs_buf_free(held[i],CH);
 }else if(!strcmp(argv[1],"deadline")){
  /* Scratch that never comes back: wait for it once, end at the deadline with EAGAIN, no polling. */
  prefill();
  void *held[256];
  efs_buf_drain_enter();
  for(int i=0;i<256;i++){held[i]=efs_buf_alloc(CH);assert(held[i]);}
  efs_buf_drain_leave();
  setenv("K170_BUDGET_MS","200",1);
  unsigned c0=calls;
  run_writers(1);
  printf("deadline rc=%d waited_ms=%llu cond_waits=%u\n",results[0],(unsigned long long)waited[0],calls-c0);
  assert(results[0]==-EAGAIN&&waited[0]>=200&&waited[0]<2000);
  assert(calls-c0<=2);
  for(int i=0;i<256;i++)efs_buf_free(held[i],CH);
 }else assert(!"mode");
 return 0;
}
'''
modes = os.environ.get('K170_MODES', 'wake malloc partial deadline scenario').split()
with tempfile.TemporaryDirectory(prefix='efs-k170-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + shlex.split(os.environ.get('EXTRA_CFLAGS', '')) +
                   ['-std=gnu11'] + (['-DWAKE_API'] if 'wake' in modes else []) + ['-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread'] + cflags() + [
                    '-I' + str(root), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    for mode in modes:
        subprocess.run(wrap() + [str(p.with_suffix('')), mode], check=True, timeout=timeout(60))
print('K170 PASS: drain scratch refusal waits for its return, real malloc failure and the deadline keep their errors')
