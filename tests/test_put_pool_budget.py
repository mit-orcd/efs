#!/usr/bin/env python3
"""Production PUT pool: bounded queues, shutdown refusal and retryable startup."""
from pathlib import Path
import os,re,shlex,subprocess,tempfile
from sanitize_env import cflags,wrap,timeout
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
'''+block('put_batch')+block('chunk_put_job')+'\n'+s[a:b]+r'''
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
static uint64_t report_clock_ms(void) {struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
uint64_t efs_net_deadline_ms(void) {return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
int efs_client_rpc_past_deadline(void) {return deadline&&report_clock_ms()>=deadline;}
static unsigned cohort_in,cohort_out;
void efs_client_put_cohort_enter(struct efs_put_admit_cohort *c) {assert(c);__sync_fetch_and_add(&cohort_in,1);}
void efs_client_put_cohort_leave(void) {assert(!efs_buf_pressure_alloc_active());__sync_fetch_and_add(&cohort_out,1);}
static void *chunk_put_worker(void *p) {
 struct chunk_put_job *j=p;assert(deadline&&!efs_client_rpc_past_deadline());
 __sync_fetch_and_add(&writes,1);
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
'''+fn('put_pool_ensure')+fn('put_shard_has_room')+fn('put_pool_run')+block('flush_pipe')+r'''
static int dcache_flush_complete(struct chunk_put_job *j,uint8_t **p,uint32_t n){(void)p;(void)n;return j->rc;}
'''+fn('flush_pipe_drain')+r'''
static int dcache_flush_ino_pass(efs_ino_t ino,uint32_t limit){(void)ino;assert(limit==EFS_WRITE_PIPELINE);assert(efs_buf_pressure_alloc_active());return EFS_ERR_DRAIN_BUDGET;}
'''+fn('efs_dcache_flush_pressure_ino')+r'''
static void scenario(unsigned which) {
 struct chunk_put_job jobs[4]={{0}};
 if(which==4){
  assert(!efs_buf_pressure_alloc_active());
  assert(efs_dcache_flush_pressure_ino(1)==EFS_ERR_DRAIN_BUDGET);
  assert(!efs_buf_pressure_alloc_active());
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
  g_put_sh[0].room=(struct efs_line)EFS_LINE_INIT;
  uint64_t start=report_clock_ms();deadline=start+10;
  if(which==2)g_put_pool.shutdown=1;
  assert(!put_pool_run(jobs,4)&&!writes&&g_put_sh[0].count==1);
  for(unsigned i=0;i<4;i++)assert(jobs[i].rc==(which==2?EFS_ERR_IO:EFS_ERR_BUSY)&&!jobs[i].bp);
  assert(report_clock_ms()-start<200);return;
 }
 fail_create=1;assert(!put_pool_run(jobs,4)&&writes==4&&!g_put_pool.ready);
 assert(!put_pool_ensure());int actual=g_put_pool.nworkers;g_put_pool.nworkers=1;
 assert(!put_pool_run(jobs,4)&&writes==8&&g_put_pool.ready&&!deadline);
 g_put_pool.nworkers=actual;
 for(unsigned i=0;i<4;i++)assert(!jobs[i].rc);
shutdown:
 __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
 for(int i=0;i<g_put_pool.nworkers;i++) {pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
 for(int i=0;i<g_put_pool.nworkers;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
}
int main(void) {
 for(unsigned i=0;i<5;i++) {pid_t p=fork();assert(p>=0);if(!p){scenario(i);_exit(0);}int status;assert(waitpid(p,&status,0)==p&&WIFEXITED(status)&&!WEXITSTATUS(status));}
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
 subprocess.run(cc+san_flags+fence_warning+['-I'+str(root),'-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),str(root/'src/client/progress.c'),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run(wrap()+[str(p.with_suffix(''))],check=True,timeout=timeout(10))
print('PUT pool + pressure-origin (real allocator, queued/inline, mixed failure priority, scope restoration): expired inline, full queue timeout, shutdown refusal, worker wakeup and startup recovery PASS')
