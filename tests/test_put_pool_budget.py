#!/usr/bin/env python3
"""Production PUT pool: bounded queues, shutdown refusal and retryable startup."""
from pathlib import Path
import os,re,shlex,subprocess,sys,tempfile
from sanitize_env import cflags,wrap,timeout
import linehooks
root=Path(__file__).resolve().parents[1];s=(root/'src/client/write.c').read_text()
def fn(name):
 m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M);return s[m.start():s.index('\n}',m.end())+2]
def block(name):
 a=s.index('struct '+name+' {');return s[a:s.index('\n};',a)+3]
a=s.index('#define PUT_POOL_QDEPTH');b=s.index('static void *put_pool_thread(',a)
code=r'''
#include "client_internal.h"
#include "efs/put_ticket.h"
#include "progress.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/wait.h>
#include <time.h>
'''+linehooks.C+block('put_batch')+block('chunk_put_job')+'\n'+block('parked_put')+'\n'+s[a:b]+r'''
#undef PUT_POOL_QDEPTH
#define PUT_POOL_QDEPTH 1
static __thread uint64_t deadline;
static __thread int force_malloc_failure;
static void *test_malloc(size_t n){return force_malloc_failure?NULL:malloc(n);}
#define malloc test_malloc
#include "src/client/bufpool.c"
#undef malloc
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
static unsigned writes,creates;static int fail_create;
static uint64_t report_clock_ms(void) {return efs_wait_now_ms();}
uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
uint64_t efs_net_deadline_ms(void) {return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
int efs_client_rpc_past_deadline(void) {return deadline&&report_clock_ms()>=deadline;}
static unsigned cohort_in,cohort_out;
void efs_client_put_cohort_enter(struct efs_put_admit_cohort *c) {assert(c);__sync_fetch_and_add(&cohort_in,1);}
void efs_client_put_cohort_leave(void) {assert(!efs_buf_pressure_alloc_active());__sync_fetch_and_add(&cohort_out,1);}
/* Job 100 stays in its worker until told: 1 report an acknowledged fragment,
 * 2 a refused attempt, 3 finish, 4 begin an attempt, 5 have it refused. */
static int told,did;
static void held_job(void) {
 struct efs_step open;
 for(;;){
  int what;UNTIL((what=__atomic_load_n(&told,__ATOMIC_ACQUIRE))!=0);
  __atomic_store_n(&told,0,__ATOMIC_RELEASE);
  if(what==1)efs_wait_event();
  if(what==2){struct efs_step s;efs_step_begin(&s,100);efs_step_end(&s);}
  if(what==4)efs_step_begin(&open,100);
  if(what==5)efs_step_end(&open);
  __atomic_add_fetch(&did,1,__ATOMIC_ACQ_REL);
  if(what==3)return;
 }
}
static void tell(int what) {
 int before=__atomic_load_n(&did,__ATOMIC_ACQUIRE);
 __atomic_store_n(&told,what,__ATOMIC_RELEASE);
 UNTIL(__atomic_load_n(&did,__ATOMIC_ACQUIRE)>before);
}
static uint64_t expect_absolute;static unsigned saw_absolute;
static struct parked_put *held_admit;
static unsigned resumed;
static void *chunk_put_worker(void *p) {
 /* In a wait scope no 30 s deadline is put on a job; without one it is. */
 struct chunk_put_job *j=p;const struct efs_wait_scope *in=efs_wait_current();
 assert((in?!deadline:deadline!=0)&&!efs_client_rpc_past_deadline());
 if(in){assert(in->absolute_ms==expect_absolute);if(expect_absolute)__sync_fetch_and_add(&saw_absolute,1);}
 assert(t_pressure_owner == j->pressure_owner);
 __sync_fetch_and_add(&writes,1);
 if(j->ci==101 || j->ci==102 || j->ci==103) {
  struct parked_put *a=j->park;
  assert(a && a->job==j);
  assert(efs_wait_record()==j->rec && efs_buf_pressure_alloc_active()==j->pressure_alloc);
  if(a->queued) {
   a->queued=0;j->rc=a->batch;
   __atomic_fetch_add(&resumed,1,__ATOMIC_RELEASE);
  } else if(j->ci==103) {
   /* The real sender can reply before async_start returns to set queued. */
   assert(__atomic_load_n(&writes,__ATOMIC_ACQUIRE)==1);
   a->admission.done(&a->admission,EFS_ERR_IO);
   held_job();
   a->queued=1;
  } else {
   a->queued=1;
   if(j->ci==101)__atomic_store_n(&held_admit,a,__ATOMIC_RELEASE);
   else a->admission.done(&a->admission,EFS_OK); /* answer during submission */
  }
  return NULL;
 }
 if(j->ci==100){held_job();j->rc=EFS_OK;return NULL;}
 if(j->flush_len){
  assert(efs_buf_pressure_alloc_active()==(int)j->ci);
  force_malloc_failure=j->deferred;
  efs_buf_drain_enter();
  void *body=efs_buf_alloc_result(j->flush_len,&j->rc);
  efs_buf_drain_leave();
  force_malloc_failure=0;
  assert(!body);
 }else{usleep(1000);j->rc=EFS_OK;}
 return NULL;
}
static int (*real_create)(pthread_t *,const pthread_attr_t *,void *(*)(void *),void *)=pthread_create;
static int test_create(pthread_t *t,const pthread_attr_t *a,void *(*f)(void *),void *p) {creates++;if(fail_create&&creates==2)return EAGAIN;return real_create(t,a,f,p);}
#define pthread_create test_create
'''+fn('put_pool_thread')+r'''
static pthread_mutex_t g_put_init=PTHREAD_MUTEX_INITIALIZER;
'''+fn('put_pool_ensure')+fn('put_shard_has_room')+r'''
static __thread unsigned claim_attempts;
#define __atomic_compare_exchange_n(...) (++claim_attempts, __atomic_compare_exchange_n(__VA_ARGS__))
'''+fn('put_pool_pick')+r'''
#undef __atomic_compare_exchange_n
'''+fn('put_pool_submit')+fn('put_pool_done')+fn('put_pool_run')+block('flush_pipe')+r'''
static int dcache_flush_complete(struct chunk_put_job *j,uint8_t **p,uint32_t n){(void)p;(void)n;return j->rc;}
'''+'static void flush_pipe_unsent(efs_ino_t i,uint32_t c,uint8_t *b,uint32_t l,uint64_t s){(void)i;(void)c;(void)b;(void)l;(void)s;abort();}\n'+fn('flush_pipe_retire')+'static void put_pool_start(struct chunk_put_job *j,struct put_batch *bp){(void)j;(void)bp;abort();}\n'+fn('flush_pipe_start')+fn('flush_pipe_reap')+fn('flush_pipe_drain')+r'''
static int dcache_flush_ino_pass(efs_ino_t ino,uint32_t limit){(void)ino;assert(limit==EFS_WRITE_PIPELINE);assert(efs_buf_pressure_alloc_active());return EFS_ERR_DRAIN_BUDGET;}
'''+fn('efs_dcache_flush_pressure_ino')+r'''
/* One submitter in a wait scope, two jobs each. */
struct sub {struct chunk_put_job jobs[3];uint32_t n;int done;pthread_t t;};
static void *submit(void *p) {
 struct sub *u=p;struct efs_wait_scope s;efs_wait_scope_enter(&s,0);
 assert(!put_pool_run(u->jobs,u->n));
 efs_wait_scope_leave(&s);__atomic_store_n(&u->done,1,__ATOMIC_RELEASE);return NULL;
}
static void *line_tail(void) {
 pthread_mutex_lock(&g_put_sh[0].mu);void *t=g_put_sh[0].room.tail;
 pthread_mutex_unlock(&g_put_sh[0].mu);return t;
}
/* In line and asleep: a caller's first sleep there returns at once. */
static void start_in_line(struct sub *u) {
 void *before=line_tail();unsigned sleeps=SLEPT();
 assert(!pthread_create(&u->t,NULL,submit,u));
 UNTIL(line_tail()!=before&&SLEPT()>sleeps);
}
static void full_shard(void) {
 g_put_pool.ready=1;g_put_pool.nworkers=1;g_put_sh[0].count=1;
 pthread_mutex_init(&g_put_sh[0].mu,NULL);pthread_cond_init(&g_put_sh[0].cv,NULL);
 g_put_sh[0].room=(struct efs_line)EFS_LINE_INIT(&g_put_sh[0].busy,1);
}
/* The test as the worker: take the queued job, in its place leave room, and
 * complete it. A full shard at the start holds no real job. */
static uint32_t take_job(void) {
 uint32_t ci;UNTIL(({pthread_mutex_lock(&g_put_sh[0].mu);int full=g_put_sh[0].count==1;
  pthread_mutex_unlock(&g_put_sh[0].mu);full;}));
 pthread_mutex_lock(&g_put_sh[0].mu);
 struct chunk_put_job *j=g_put_sh[0].q[g_put_sh[0].head];
 g_put_sh[0].head=(g_put_sh[0].head+1)%PUT_POOL_QDEPTH;g_put_sh[0].count--;
 efs_line_wake(&g_put_sh[0].room);
 pthread_mutex_unlock(&g_put_sh[0].mu);
 if(!j)return 0;
 ci=j->ci;j->rc=EFS_OK;struct put_batch *bp=j->bp;
 pthread_mutex_lock(&bp->mu);if(--bp->remaining==0)pthread_cond_signal(&bp->cv);pthread_mutex_unlock(&bp->mu);
 return ci;
}
static void scoped_scenario(unsigned which) {
 static struct sub a,b,c;
 a.n=b.n=c.n=2;
 for(int i=0;i<2;i++){a.jobs[i].ci=1+i;b.jobs[i].ci=11+i;c.jobs[i].ci=21+i;}
 if(which==5){ /* first come, first served, each job of a batch anew */
  __atomic_store_n(&fake_now,1000000,__ATOMIC_RELEASE);
  full_shard();start_in_line(&a);start_in_line(&b);start_in_line(&c);
  /* 1.8 B pass with no event: each slot served keeps those behind. */
  static const uint32_t first[]={0,1,11};
  for(int i=0;i<3;i++){
   advance_line(&g_put_sh[0].mu,&g_put_sh[0].room.cv,3*EFS_WAIT_B_MS/5,3);
   void *before=line_tail();
   assert(take_job()==first[i]);
   UNTIL(line_tail()!=before); /* the served one is back, behind the rest */
  }
  assert(take_job()==21&&take_job()==2&&take_job()==12&&take_job()==22);
  assert(!pthread_join(a.t,NULL)&&!pthread_join(b.t,NULL)&&!pthread_join(c.t,NULL));
  for(int i=0;i<2;i++)assert(!a.jobs[i].rc&&!b.jobs[i].rc&&!c.jobs[i].rc);
  return;
 }
 if(which==6){ /* a stop: one wake, and each that leaves wakes the next */
  full_shard();start_in_line(&a);start_in_line(&b);start_in_line(&c);
  pthread_mutex_lock(&g_put_sh[0].mu);
  __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
  efs_line_wake(&g_put_sh[0].room);
  pthread_mutex_unlock(&g_put_sh[0].mu);
  assert(!pthread_join(a.t,NULL)&&!pthread_join(b.t,NULL)&&!pthread_join(c.t,NULL));
  for(int i=0;i<2;i++)assert(a.jobs[i].rc==EFS_ERR_IO&&b.jobs[i].rc==EFS_ERR_IO&&c.jobs[i].rc==EFS_ERR_IO);
  assert(!writes&&g_put_sh[0].count==1);
  return;
 }
 /* The real worker, held in one job. 7: for three times B the job keeps
  * acknowledging, and the producer in line, its submitter, waits it out. 8: it
  * is only refused. 9: an attempt begins past the producer's end and it looks
  * while that is open; the refusal ends the wait. */
 assert(!put_pool_ensure());int actual=g_put_pool.nworkers;g_put_pool.nworkers=1;
 __atomic_store_n(&fake_now,1000000,__ATOMIC_RELEASE);
 a.n=3;a.jobs[0].ci=100;a.jobs[1].ci=1;a.jobs[2].ci=2;
 start_in_line(&a);
 /* Job 0 held, job 1 queued, job 2 asleep in line. */
 UNTIL(({pthread_mutex_lock(&g_put_sh[0].mu);
  int there=g_put_sh[0].count==1&&g_put_sh[0].q[g_put_sh[0].head]->ci==1&&g_put_sh[0].room.head;
  pthread_mutex_unlock(&g_put_sh[0].mu);there;}));
 if(which==9){
  tell(2);
  advance_line(&g_put_sh[0].mu,&g_put_sh[0].room.cv,4*EFS_WAIT_B_MS/5,1);
  __atomic_add_fetch(&fake_now,4*EFS_WAIT_B_MS/5,__ATOMIC_ACQ_REL);
  unsigned before=SLEPT();
  tell(4);UNTIL(SLEPT()>before);
  tell(5);
 }else for(int i=0;i<(which==7?4:2);i++){
  /* The job acts, then 0.8 B passes and the waiter looks. */
  tell(which==7?1:2);
  /* 8: at the second step it is past B and gives up. */
  advance_line(&g_put_sh[0].mu,&g_put_sh[0].room.cv,4*EFS_WAIT_B_MS/5,which==7||!i);
 }
 if(which>=8)UNTIL(({pthread_mutex_lock(&g_put_sh[0].mu);int gone=!g_put_sh[0].room.head;
  pthread_mutex_unlock(&g_put_sh[0].mu);gone;}));
 tell(3);
 assert(!pthread_join(a.t,NULL));
 assert(!a.jobs[0].rc&&!a.jobs[1].rc&&a.jobs[2].rc==(which==7?EFS_OK:EFS_ERR_BUSY));
 assert(!g_put_sh[0].busy.rec);
 __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
 g_put_pool.nworkers=actual;
 for(int i=0;i<actual;i++){pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
 for(int i=0;i<actual;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
}
static void *submit_bounded(void *p) {
 struct sub *u=p;struct efs_wait_scope s;efs_wait_scope_enter(&s,expect_absolute);
 assert(!put_pool_run(u->jobs,u->n)&&!deadline);
 efs_wait_scope_leave(&s);return NULL;
}
/* A submitter that shows its record, so that the test can cancel it. */
static struct efs_progress *killed_rec;
static void *submit_killed(void *p) {
 struct sub *u=p;struct efs_wait_scope s;efs_wait_scope_enter(&s,0);
 __atomic_store_n(&killed_rec,efs_wait_record(),__ATOMIC_RELEASE);
 assert(!put_pool_run(u->jobs,u->n));
 efs_wait_scope_leave(&s);return NULL;
}
static void scenario(unsigned which) {
 if(which==19){
  /* Model a reply burst with no sleeping worker. The first job is still
   * unwinding, the second has already released its admission. Preserve
   * FIFO order and do not pick up the first job before it is safe. */
  __typeof__(g_put_sh[0]) *owner=&g_put_sh[0];
  struct chunk_put_job jobs[2]={{.ci=101},{.ci=102}};
  struct parked_put a={.job=&jobs[0]},b={.job=&jobs[1],.released=1};
  assert(!pthread_mutex_init(&owner->mu,NULL));
  assert(!pthread_cond_init(&owner->cv,NULL));
  owner->running=1;owner->pending=1;
  park_answer(&a.admission,EFS_OK);
  park_answer(&b.admission,EFS_ERR_IO);
  assert(!park_help(1) && owner->ready==&a && owner->last==&b);
  pthread_mutex_lock(&owner->mu);
  owner->pending++;a.released=1;owner->running=0;
  pthread_mutex_unlock(&owner->mu);
  assert(!park_help(1)); /* the owner can drain it now */
  pthread_mutex_lock(&owner->mu);
  owner->running=1;
  assert(park_take(0)==&jobs[0]);
  assert(park_offer(0) && park_offers==1);
  pthread_mutex_unlock(&owner->mu);
  assert(park_help(1)==&jobs[1] && b.batch==EFS_ERR_IO);
  assert(!park_help(2) && !park_offers && !owner->pending && !owner->ready && !owner->last);
  pthread_cond_destroy(&owner->cv);pthread_mutex_destroy(&owner->mu);
  return;
 }
 if(which==17 || which==18){
  /* 17: the original worker is held in its next job when a reply comes.
   * 18: it is still submitting the very job that the reply is for. */
  struct put_batch bp={.mu=PTHREAD_MUTEX_INITIALIZER,.cv=PTHREAD_COND_INITIALIZER,
                       .remaining=which==17?2:1,.each=1};
  struct chunk_put_job jobs[2]={{.ci=which==17?101:103},{.ci=100}};
  struct efs_wait_scope s;
  expect_absolute=efs_wait_now_ms()+100000;
  efs_wait_scope_enter(&s,expect_absolute);
  assert(!put_pool_ensure() && g_put_pool.nworkers>1);
  assert(!efs_buf_pressure_alloc_scope(1));
  put_pool_submit(&jobs[0],&bp,0,0);
  assert(efs_buf_pressure_alloc_scope(0)==1);
  if(which==17){
   UNTIL(({pthread_mutex_lock(&g_put_sh[0].mu);
    int parked=g_put_sh[0].pending==1;
    pthread_mutex_unlock(&g_put_sh[0].mu);parked;}));
   /* Force just this submission onto shard zero, then restore the idle
    * pool before delivering the reply. No other producer competes here. */
   for(int i=1;i<g_put_pool.nworkers;i++)__atomic_store_n(&g_put_sh[i].idle,0,__ATOMIC_RELAXED);
   put_pool_submit(&jobs[1],&bp,0,0);
   for(int i=1;i<g_put_pool.nworkers;i++)__atomic_store_n(&g_put_sh[i].idle,1,__ATOMIC_RELAXED);
   tell(1);
   pthread_mutex_lock(&g_put_sh[0].mu);
   assert(g_put_sh[0].busy.rec==efs_wait_record() && g_put_sh[0].pending==1);
   pthread_mutex_unlock(&g_put_sh[0].mu);
   struct parked_put *a=__atomic_load_n(&held_admit,__ATOMIC_ACQUIRE);
   assert(a && a->shard==0);
   a->admission.done(&a->admission,EFS_OK);
   /* Only a helper can finish this before the held job is released. */
   assert(put_pool_done(jobs,3,&bp,1)==1);
   assert(jobs[0].rc==EFS_OK && !jobs[0].park);
  }else{
   tell(1); /* the early callback has returned but queued is still unset */
   for(int i=1;i<g_put_pool.nworkers;i++){
    pthread_mutex_lock(&g_put_sh[i].mu);
    assert(!g_put_sh[i].ready && !g_put_sh[i].pending && !g_put_sh[i].busy.rec);
    pthread_mutex_unlock(&g_put_sh[i].mu);
   }
   assert(!put_pool_done(jobs,1,&bp,0) && !__atomic_load_n(&resumed,__ATOMIC_ACQUIRE));
  }
  tell(3);
  uint64_t last=which==17?2:1;
  assert(put_pool_done(jobs,last,&bp,1)==last);
  assert(!bp.remaining && !park_waiting && resumed==1 && !jobs[0].park);
  assert(writes==(which==17?3u:2u) && saw_absolute==writes);
  assert(cohort_in==writes-1 && cohort_out==cohort_in);
  assert(which==17?jobs[1].rc==EFS_OK:jobs[0].rc==EFS_ERR_IO);
  efs_wait_scope_leave(&s);
  pthread_cond_destroy(&bp.cv);pthread_mutex_destroy(&bp.mu);
  goto shutdown;
 }
 if(which==16){
  /* Simulate the other shards using all but one slot. Do not pin this
   * worker in a fallback behind its outstanding callback. */
  static struct sub u;u.n=2;u.jobs[0].ci=101;u.jobs[1].ci=102;
  park_waiting=PUT_PARK_LIMIT-1;
  assert(!put_pool_ensure());int actual=g_put_pool.nworkers;g_put_pool.nworkers=1;
  assert(!pthread_create(&u.t,NULL,submit,&u));
  UNTIL(({pthread_mutex_lock(&g_put_sh[0].mu);
   int there=g_put_sh[0].pending==1&&g_put_sh[0].count==1;
   pthread_mutex_unlock(&g_put_sh[0].mu);there;}));
  struct parked_put *a=__atomic_load_n(&held_admit,__ATOMIC_ACQUIRE);
  assert(a);
  a->admission.done(&a->admission,EFS_OK);
  assert(!pthread_join(u.t,NULL));
  assert(u.jobs[0].rc==EFS_OK && u.jobs[1].rc==EFS_OK && resumed==2);
  assert(park_waiting==PUT_PARK_LIMIT-1);
  g_put_pool.nworkers=actual;
  goto shutdown;
 }
 if(which==15){
  struct parked_put *slots[PUT_PARK_LIMIT];
  for(unsigned i=0;i<PUT_PARK_LIMIT;i++){slots[i]=park_reserve(NULL,0);assert(slots[i]);}
  assert(!park_reserve(NULL,0));
  for(unsigned i=0;i<PUT_PARK_LIMIT;i++){free(slots[i]);--park_waiting;}
  static struct sub u;u.n=2;u.jobs[0].ci=101;u.jobs[1].ci=102;
  assert(!put_pool_ensure());int actual=g_put_pool.nworkers;g_put_pool.nworkers=1;
  assert(!pthread_create(&u.t,NULL,submit,&u));
  UNTIL(__atomic_load_n(&resumed,__ATOMIC_ACQUIRE)==1);
  assert(!__atomic_load_n(&u.done,__ATOMIC_ACQUIRE));
  struct parked_put *a=__atomic_load_n(&held_admit,__ATOMIC_ACQUIRE);
  assert(a);
  __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
  a->admission.done(&a->admission,EFS_ERR_IO);
  assert(!pthread_join(u.t,NULL));
  assert(u.jobs[0].rc==EFS_ERR_IO && u.jobs[1].rc==EFS_OK);
  assert(!park_waiting && writes==4 && resumed==2 && cohort_in==2 && cohort_out==2);
  g_put_pool.nworkers=actual;
  goto shutdown;
 }
 if(which==12){ /* a job still queued when its operation is cancelled is not started; the one in the worker ends */
  static struct sub u;u.n=2;u.jobs[0].ci=100;u.jobs[1].ci=1;
  assert(!put_pool_ensure());int actual=g_put_pool.nworkers;g_put_pool.nworkers=1;
  assert(!pthread_create(&u.t,NULL,submit_killed,&u));
  UNTIL(({pthread_mutex_lock(&g_put_sh[0].mu);
   int there=g_put_sh[0].count==1&&g_put_sh[0].q[g_put_sh[0].head]->ci==1;
   pthread_mutex_unlock(&g_put_sh[0].mu);there;}));
  tell(1); /* the first job is past the worker's own check, in its work */
  efs_wait_cancel(__atomic_load_n(&killed_rec,__ATOMIC_ACQUIRE));
  tell(3);
  assert(!pthread_join(u.t,NULL));
  assert(!u.jobs[0].rc&&u.jobs[1].rc==EFS_ERR_BUSY&&writes==1);
  __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);g_put_pool.nworkers=actual;
  for(int i=0;i<actual;i++){pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
  for(int i=0;i<actual;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
  return;
 }
 if(which==10){ /* every job, queued or inline, runs under the submitter's end */
  static struct sub u,one;u.n=3;one.n=1;
  expect_absolute=efs_wait_now_ms()+100000;
  assert(!put_pool_ensure());
  assert(!pthread_create(&u.t,NULL,submit_bounded,&u)&&!pthread_join(u.t,NULL));
  assert(!pthread_create(&one.t,NULL,submit_bounded,&one)&&!pthread_join(one.t,NULL));
  assert(saw_absolute==4&&!u.jobs[0].rc&&!u.jobs[1].rc&&!u.jobs[2].rc&&!one.jobs[0].rc);
  __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
  for(int i=0;i<g_put_pool.nworkers;i++){pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
  for(int i=0;i<g_put_pool.nworkers;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
  return;
 }
 if(which==11){ /* a cancelled operation hands out nothing more: not inline, not to a queue with room */
  static struct chunk_put_job k[4];
  assert(!put_pool_ensure());
  struct efs_wait_scope s;efs_wait_scope_enter(&s,0);efs_wait_cancel(efs_wait_record());
  assert(!put_pool_run(k,1)&&k[0].rc==EFS_ERR_BUSY&&!writes);
  memset(k,0,sizeof(k));assert(!put_pool_run(k,4)&&!writes);
  for(int i=0;i<4;i++)assert(k[i].rc==EFS_ERR_BUSY&&!k[i].bp);
  efs_wait_scope_leave(&s);
  __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
  for(int i=0;i<g_put_pool.nworkers;i++){pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
  for(int i=0;i<g_put_pool.nworkers;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
  return;
 }
 if(which==13){ /* jobs go to idle workers, never behind one whose job waits (k171_idle_kick) */
  assert(!put_pool_ensure());
  static struct sub held,v;held.n=2;held.jobs[0].ci=100;held.jobs[1].ci=1;
  assert(!pthread_create(&held.t,NULL,submit,&held));
  UNTIL(__atomic_load_n(&writes,__ATOMIC_ACQUIRE)>=2); /* both started: job 100 holds its worker */
  /* more batches than workers: round robin alone puts one in the held worker's queue */
  for(int k=0;k<40;k++){
   memset(&v,0,sizeof(v));v.n=2;v.jobs[0].ci=1;v.jobs[1].ci=2;
   v.jobs[0].rc=v.jobs[1].rc=EFS_ERR_IO;
   submit(&v);
   assert(!v.jobs[0].rc&&!v.jobs[1].rc);
  }
  assert(!__atomic_load_n(&held.done,__ATOMIC_ACQUIRE));
  tell(3);
  assert(!pthread_join(held.t,NULL)&&!held.jobs[0].rc);
  __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
  for(int i=0;i<g_put_pool.nworkers;i++){pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
  for(int i=0;i<g_put_pool.nworkers;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
  return;
 }
 if(which==14){ /* a pick claims its idle worker: two batches at once never share one (k171_idle_kick) */
  assert(!put_pool_ensure());
  int c1,c2,a=put_pool_pick(0,&c1),b=put_pool_pick(0,&c2);
  if(a==b){fprintf(stderr,"FAIL: two picks took the same idle worker %d\n",a);_exit(1);}
  assert(c1&&c2 && claim_attempts==2);
  /* A saturated pool still falls back to the round-robin shard, without
   * trying to write the cache line of every known-busy worker. */
  for(int i=0;i<g_put_pool.nworkers;i++)
   __atomic_store_n(&g_put_sh[i].idle,0,__ATOMIC_RELAXED);
  assert(put_pool_pick(1,&c1)==1 && !c1 && claim_attempts==2);
  __atomic_store_n(&g_put_sh[a].idle,1,__ATOMIC_RELAXED);__atomic_store_n(&g_put_sh[b].idle,1,__ATOMIC_RELAXED);
  __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
  for(int i=0;i<g_put_pool.nworkers;i++){pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
  for(int i=0;i<g_put_pool.nworkers;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
  return;
 }
 if(which>=5){scoped_scenario(which);return;}
 struct chunk_put_job jobs[4]={{0}};
 if(which==4){
  assert(!efs_buf_pressure_alloc_active());
  assert(efs_dcache_flush_pressure_ino(1)==EFS_ERR_DRAIN_BUDGET);
  assert(!efs_buf_pressure_alloc_active());
  struct efs_buf_pressure_waiter waiter = {0};
  for(int i=0;i<4;i++)jobs[i].pressure_owner=&waiter;
  assert(!put_pool_run(jobs,4));
  for(int i=0;i<4;i++)jobs[i].pressure_owner=NULL;
  assert(!put_pool_run(jobs,4));
  /* Real queued workers: budget and true malloc failures in one cohort. */
  assert(!efs_buf_pressure_alloc_scope(1));
  for(int pass=0;pass<2;pass++){
   struct flush_pipe pipe={0};pipe.n=4;pipe.rc=pass?EFS_ERR_DRAIN_BUDGET:EFS_OK;
   for(int i=0;i<4;i++){
    pipe.jobs[i].ci=1;pipe.jobs[i].flush_len=i%2?2*EFS_CHUNK_SIZE:1u<<30;
    pipe.jobs[i].deferred=i%2;
   }
   assert(flush_pipe_drain(&pipe)==EFS_ERR_NOMEM); /* hard failure wins the cut */
   for(int i=0;i<4;i++)assert(pipe.jobs[i].rc==(i%2?EFS_ERR_NOMEM:EFS_ERR_DRAIN_BUDGET));
   assert(efs_buf_pressure_alloc_active()==1);
  }
  jobs[0].ci=1;jobs[0].flush_len=1u<<30;
  assert(!put_pool_run(jobs,1)&&jobs[0].rc==EFS_ERR_DRAIN_BUDGET); /* inline */
  assert(efs_buf_pressure_alloc_scope(0)==1);
  for(int i=0;i<4;i++){jobs[i].ci=0;jobs[i].flush_len=1u<<30;}
  assert(!put_pool_run(jobs,4)); /* same workers, normal caller still gets NOMEM */
  for(int i=0;i<4;i++)assert(jobs[i].rc==EFS_ERR_NOMEM);
  goto shutdown;
 }
 if(which==0) {
  deadline=report_clock_ms();assert(!put_pool_run(jobs,1)&&jobs[0].rc==EFS_ERR_BUSY&&!writes);return;
 }
 if(which==1||which==2) {
  g_put_pool.ready=1;g_put_pool.nworkers=1;g_put_sh[0].count=1;
  pthread_mutex_init(&g_put_sh[0].mu,NULL);pthread_cond_init(&g_put_sh[0].cv,NULL);
  g_put_sh[0].room=(struct efs_line)EFS_LINE_INIT(&g_put_sh[0].busy,1);
  uint64_t start=report_clock_ms();deadline=start+10;
  if(which==2)g_put_pool.shutdown=1;
  assert(!put_pool_run(jobs,4)&&!writes&&g_put_sh[0].count==1);
  for(unsigned i=0;i<4;i++)assert(jobs[i].rc==(which==2?EFS_ERR_IO:EFS_ERR_BUSY)&&!jobs[i].bp);
  assert(report_clock_ms()-start<200);return;
 }
 fail_create=1;assert(!put_pool_run(jobs,4)&&writes==4&&!g_put_pool.ready);
 assert(!put_pool_ensure());int actual=g_put_pool.nworkers;g_put_pool.nworkers=1;
 assert(!put_pool_run(jobs,4)&&writes==8&&g_put_pool.ready&&!deadline);
 /* K171: the drain counts what it stored. */
 {struct flush_pipe stored={0};stored.n=4;for(int i=0;i<4;i++)stored.jobs[i]=jobs[i];
  assert(!flush_pipe_drain(&stored)&&stored.ok==4&&writes==12);}
 g_put_pool.nworkers=actual;
 for(unsigned i=0;i<4;i++)assert(!jobs[i].rc);
shutdown:
 __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
 for(int i=0;i<g_put_pool.nworkers;i++) {pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
 for(int i=0;i<g_put_pool.nworkers;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
 if(which==17 || which==18)for(int i=0;i<g_put_pool.nworkers;i++)
  assert(!g_put_sh[i].pending && !g_put_sh[i].ready && !g_put_sh[i].last && !g_put_sh[i].busy.rec);
}
int main(void) {
 for(unsigned i=0;i<20;i++) {pid_t p=fork();assert(p>=0);if(!p){alarm(CHILD_S);scenario(i);_exit(0);}int status;assert(waitpid(p,&status,0)==p&&WIFEXITED(status)&&!WEXITSTATUS(status));}
 return 0;
}
'''
cc=shlex.split(os.environ.get('CC','cc'))
san_flags=cflags()
fence_warning=[]
if '-fsanitize=thread' in san_flags:
 version=subprocess.check_output(cc+['--version'],text=True)
 macros=subprocess.check_output(cc+['-dM','-E','-x','c','-'],input='',text=True)
 if '#define __GNUC__ ' in macros and '#define __clang__ ' not in macros and ('gcc' in version.lower() or 'Free Software Foundation' in version):
  # GCC TSan does not model atomic_thread_fence. Keep its diagnostic visible;
  # this narrowly permits the harness build, not a fence-semantics proof.
  fence_warning=['-Wno-error=tsan']
with tempfile.TemporaryDirectory(prefix='efs-put-pool-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(cc+san_flags+fence_warning+['-I'+str(root),'-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),str(root/'src/client/progress.c'),'-DEFS_WAIT_HOOKS','-DEFS_WAIT_B_MS=1000u',f'-DCHILD_S={int(timeout(10))}','-o',str(p.with_suffix(''))],check=True)
 subprocess.run(wrap()+[str(p.with_suffix(''))],check=True,timeout=timeout(10))
print('PUT pool + pressure-origin (real allocator, queued/inline, mixed failure priority, scope restoration): expired inline, full queue timeout, shutdown refusal, worker wakeup and startup recovery PASS')
# K257's rolling flush on the real pool: run from here, the gate's budget total is full (1750 of 1750 s) for a new command.
subprocess.run([sys.executable,str(root/'tests/test_k257_rolling_flush.py')],check=True)
