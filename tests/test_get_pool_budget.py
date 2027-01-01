#!/usr/bin/env python3
"""Exercise production GET admission and worker lifetime with real tiny queues."""
from k559_stubs import STUB as K559
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/client/read.c').read_text()
def fn(p):
 a=s.index(p);return s[a:s.index('\n}',a)+2]
def block(n):
 a=s.index('struct '+n+' {');return s[a:s.index('\n};',a)+3]
a=s.index('#define GET_POOL_QDEPTH');b=s.index('static void *get_pool_thread(',a)
c=s.index('static int rdcache_acquire(',s.index('static int rdcache_acquire(')+1)
exact=fn('static int rdcache_exact(')+fn('static int rdcache_claim(')
cache_wait_prefix=s[c:s.index('        /* Victim:',c)]+"        pthread_mutex_unlock(mu); return 1;\n    }\n}\n"
# Record the actual worker used by each modeled fetch.
worker=fn('static void *get_pool_thread(').replace('int si = (int)(intptr_t)arg;', 'int si = worker_index = (int)(intptr_t)arg;')
assert 'si = worker_index' in worker
code=r'''
#include "client_internal.h"
#include <assert.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/wait.h>
static __thread uint64_t deadline;
static unsigned reads,frees;
static uint64_t now_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){return deadline&&now_ms()>=deadline;}
int efs_net_remaining_ms(int cap){if(!deadline)return cap;uint64_t now=now_ms();if(now>=deadline)return 0;return deadline-now<(uint64_t)cap?(int)(deadline-now):cap;}
static uint32_t data_chunk_size(void){return 131072;}
void efs_buf_free(void*p,uint32_t n){(void)n;__sync_fetch_and_add(&frees,1);free(p);}
'''+K559+block('get_batch')+block('chunk_get_job')+r'''
static __thread int worker_index = -1;
static int data_thread[4], map_thread[2];
static unsigned held_ms; /* how long a mapping job's answer takes (K263, K401) */
static int pull_rc; /* what that answer says */
static int silent; /* no answer: the call returns when the caller's deadline passes, as the socket does */
int efs_client_pull_chunks_range(efs_ino_t i,uint32_t a,uint32_t b){
 if(i==777){assert(a<2&&worker_index>=4);map_thread[a]=worker_index;return EFS_OK;}
 (void)b;if(silent){while(!efs_client_rpc_past_deadline())usleep(1000);return EFS_ERR_BUSY;}assert(held_ms);usleep(held_ms*1000);return pull_rc;}
static unsigned marks_done; /* K401: a mapping job ends its group's outstanding mark, however it ends */
#define map_asked_done slot_done /* the real slot functions, behind the counter */
'''+s[s.index('static uint64_t g_map_asked'):s.index('/* A pool batch owns its jobs', s.index('static uint64_t g_map_asked'))]+r'''
#undef map_asked_done
static void map_asked_done(efs_ino_t i,uint32_t c){slot_done(i,c);__sync_fetch_and_add(&marks_done,1);}
static void *chunk_get_worker(void*p){struct chunk_get_job*j=p;
 if(j->ino==777){assert(j->ci<4&&worker_index>=0&&worker_index<4);data_thread[j->ci]=worker_index;}
 assert(deadline&&!efs_client_rpc_past_deadline());__sync_fetch_and_add(&reads,1);usleep(1000);j->rc=EFS_OK;return NULL;}
'''+fn('static int read_retry_pause(')+fn('static uint64_t get_budget_deadline(')+fn('static int get_wait_budget(')+fn('static void *get_job_run(')+'\n'+s[a:b].replace('#define GET_POOL_QDEPTH 32','#define GET_POOL_QDEPTH 1').replace('#define GET_POOL_N 64','#define GET_POOL_N 6\n#define GET_MAP_WORKERS 2u')+worker+fn('static int get_pool_ensure(void)')+fn('void efs_client_read_pools_stop(void)')+fn('static int get_pool_shard(')+s[s.index('static int get_pool_try_submit('):s.index('\n}',s.index('static int get_pool_try_submit('))+2].replace('GET_POOL_QDEPTH / 2','GET_POOL_QDEPTH')+fn('static void read_ahead_group(')+fn('static int get_pool_run_budgeted(')+fn('static int get_pool_run(')+r'''
#define RDCACHE_STRIPES 1
#define RDCACHE_WAYS 2
struct rdcache_ent {efs_ino_t ino;uint32_t ci;int pending;uint64_t pending_key;uint8_t*data;uint64_t gen,tick;uint32_t len;int published;int pins,was_read;};
static struct {struct rdcache_ent e[1][2];pthread_mutex_t mu;pthread_cond_t cv[1];uint64_t tick;} g_rdcache={.mu=PTHREAD_MUTEX_INITIALIZER,.cv={PTHREAD_COND_INITIALIZER}};
static uint64_t rdcache_map_gen(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;return 1;}
static uint32_t rdcache_slot(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;return 0;}
static pthread_mutex_t*rdcache_mu(uint32_t slot){(void)slot;return &g_rdcache.mu;}
'''+exact+cache_wait_prefix+r'''
static void scenario(unsigned which){
 struct chunk_get_job jobs[4]={{0}};
 if(which==0){deadline=now_ms();uint64_t old=deadline;assert(!get_pool_run(jobs,1)&&jobs[0].rc==EFS_ERR_BUSY&&!reads&&deadline==old);return;}
 if(which==1||which==2){
  g_get_pool.ready=1;g_get_pool.nworkers=1;g_get_sh[0].count=1;
  pthread_mutex_init(&g_get_sh[0].mu,NULL);pthread_cond_init(&g_get_sh[0].cv,NULL);
  uint64_t start=now_ms();deadline=start+10;uint64_t old=deadline;
  if(which==2)g_get_pool.shutdown=1;
  assert(!get_pool_run(jobs,4)&&!reads&&g_get_sh[0].count==1&&deadline==old);
  for(unsigned i=0;i<4;i++)assert(jobs[i].rc==(which==2?EFS_ERR_IO:EFS_ERR_BUSY)&&!jobs[i].bp);
  assert(now_ms()-start<200);return;
 }
 if(which==3){
  assert(!get_pool_ensure());int actual=g_get_pool.nworkers;g_get_pool.nworkers=1;
  assert(!get_pool_run(jobs,4)&&reads==4&&!deadline);
  for(unsigned i=0;i<4;i++)assert(!jobs[i].rc&&!jobs[i].bp);
  g_get_pool.nworkers=actual;efs_client_read_pools_stop();return;
 }
 if(which==4){
  pthread_mutex_init(&g_get_sh[0].mu,NULL);pthread_cond_init(&g_get_sh[0].cv,NULL);
  struct chunk_get_job*j=calloc(1,sizeof(*j));j->owned=1;j->chunk=malloc(data_chunk_size());j->deadline=now_ms();
  g_get_sh[0].q[0]=j;g_get_sh[0].count=1;g_get_pool.shutdown=1;
  get_pool_thread(NULL);assert(frees==1&&!reads&&!deadline);return;
 }
 if(which==5){
  g_rdcache.e[0][0].ino=42;g_rdcache.e[0][0].ci=3;g_rdcache.e[0][0].pending=1;
  uint8_t dst[8];uint64_t start=now_ms(),published=0;deadline=start+10;
  assert(rdcache_acquire(42,3,dst,sizeof(dst),&published)==EFS_ERR_BUSY&&now_ms()-start<200);
  assert(g_rdcache.e[0][0].pending&&g_rdcache.e[0][0].ino==42);
  assert(!pthread_mutex_trylock(&g_rdcache.mu));pthread_mutex_unlock(&g_rdcache.mu);return;
 }
 if(which==7){ /* K212: a hit says whether its bytes are the published image of the key */
  static uint8_t body[8];uint8_t dst[8];
  g_rdcache.e[0][0]=(struct rdcache_ent){.ino=42,.ci=3,.data=body,.gen=1,.len=8,.published=1};
  uint64_t published=0;assert(!rdcache_acquire(42,3,dst,sizeof(dst),&published)&&published==1);
  /* K236: a shared read takes only the published image of exactly its key. */
  assert(rdcache_exact(42,3,1,dst,8)==1&&!memcmp(dst,body,8)&&!rdcache_exact(42,3,2,dst,8)&&!rdcache_exact(42,4,1,dst,8)&&!rdcache_exact(42,3,1,dst,9));
  g_rdcache.e[0][0].pending=1;deadline=now_ms()+10;assert(rdcache_exact(42,3,1,dst,8)==EFS_ERR_BUSY);deadline=0;g_rdcache.e[0][0].pending=0;
  g_rdcache.e[0][0].pending_key=2;g_rdcache.e[0][0].pending=1;deadline=now_ms()+50;assert(!rdcache_exact(42,3,1,dst,8));deadline=0; /* another version's fetch: no wait */
  g_rdcache.e[0][0].pending=0;g_rdcache.e[0][0].pending_key=0;
  /* read-ahead claim: not over an image of the key or a fetch in flight; the victim is free or least used, never pinned */
  assert(!rdcache_claim(42,3,1));
  g_rdcache.e[0][1]=(struct rdcache_ent){.ino=42,.ci=4,.pending=1};assert(!rdcache_claim(42,4,9));
  g_rdcache.e[0][1].pending=0;g_rdcache.e[0][1].pins=1;g_rdcache.e[0][0].tick=1;
  assert(rdcache_claim(42,3,2)&&g_rdcache.e[0][0].pending&&g_rdcache.e[0][0].pending_key==2&&!g_rdcache.e[0][0].gen&&g_rdcache.e[0][1].pins==1);
  assert(!rdcache_claim(42,5,1)); /* pending and pinned ways only: no claim */
  g_rdcache.e[0][0]=(struct rdcache_ent){.ino=42,.ci=3,.data=body,.gen=1,.len=8,.published=0};g_rdcache.e[0][1]=(struct rdcache_ent){0};
  assert(!rdcache_exact(42,3,1,dst,8));
  assert(!rdcache_acquire(42,3,dst,sizeof(dst),&published)&&!published);return;
 }
 if(which==9){ /* K401: a mapping job past its deadline asks nothing and still ends the mark */
  struct chunk_get_job m={0};m.map_end=64;m.deadline=1;get_job_run(&m);assert(m.rc==EFS_ERR_BUSY&&marks_done==1);
  struct chunk_get_job f={0};f.map_end=64;held_ms=1;pull_rc=EFS_ERR_NET;get_job_run(&f);assert(f.rc==EFS_ERR_NET&&marks_done==2); /* a failed pull too */
  uint64_t key,*slot=map_asked_slot(1,64,&key);__atomic_store_n(slot,key,__ATOMIC_RELAXED);
  struct chunk_get_job g={0};g.ino=1;g.ci=64;g.map_end=128;g.deadline=now_ms()+40;silent=1;
  uint64_t t0=now_ms();get_job_run(&g);
  /* never answered: the deadline ends the job and the slot is free for the next ask */
  assert(g.rc==EFS_ERR_BUSY&&now_ms()-t0>=30&&!*slot&&marks_done==3&&!deadline);return;
 }
 if(which==8){ /* K401: every worker that takes mapping jobs waits for an answer: fetches are still served */
  assert(!get_pool_ensure());g_get_pool.nworkers=2;held_ms=600;
  read_ahead_group(1,0,64);usleep(50000);          /* running */
  read_ahead_group(1,64,128);assert(!__atomic_load_n(&marks_done,__ATOMIC_RELAXED));  /* queued behind it */
  read_ahead_group(1,128,192);assert(__atomic_load_n(&marks_done,__ATOMIC_RELAXED)==1); /* no room: dropped, its mark ended */
  uint64_t t0=now_ms();assert(!get_pool_run(jobs,1)&&!jobs[0].rc);uint64_t one=now_ms()-t0;
  t0=now_ms();assert(!get_pool_run(jobs,2)&&!jobs[0].rc&&!jobs[1].rc);uint64_t two=now_ms()-t0;
  printf("with the mapping worker held %u ms: a 1-chunk read %llu ms, a 2-chunk read %llu ms\n",
         held_ms,(unsigned long long)one,(unsigned long long)two);
  fflush(stdout);assert(one<200&&two<200);g_get_pool.nworkers=GET_POOL_N;efs_client_read_pools_stop();assert(marks_done==3);return;
 }
 if(which==10){ /* K604: two consecutive batches must reach all four fetch workers. */
  assert(!get_pool_ensure()&&g_get_pool.nworkers==6);
  for(unsigned i=0;i<4;i++){jobs[i].ino=777;jobs[i].ci=i;}
  assert(!get_pool_run(jobs,2)&&!get_pool_run(jobs+2,2)&&reads==4);
  for(unsigned i=0;i<4;i++)
   for(unsigned k=0;k<i;k++)assert(data_thread[i]!=data_thread[k]);
  efs_client_read_pools_stop();return;
 }
 if(which==11){ /* One data job between mapping asks must not pin both to the same map worker. */
  assert(!get_pool_ensure()&&g_get_pool.nworkers==6);
  read_ahead_group(777,0,1);
  struct chunk_get_job *j=calloc(1,sizeof(*j));assert(j);j->owned=1;assert(!get_pool_try_submit(j));
  read_ahead_group(777,1,2);
  efs_client_read_pools_stop();assert(reads==1&&marks_done==2);
  assert(map_thread[0]>=4&&map_thread[1]>=4&&map_thread[0]!=map_thread[1]);return;
 }
 uint64_t start=now_ms();deadline=start+10;assert(read_retry_pause(100000)==EFS_ERR_BUSY&&now_ms()-start<200);
 assert(read_retry_pause(50000)==EFS_ERR_BUSY);deadline=0;assert(read_retry_pause(1000)==EFS_OK);
}
int main(void){for(unsigned i=0;i<12;i++){pid_t p=fork();assert(p>=0);if(!p){scenario(i);_exit(0);}int st;assert(waitpid(p,&st,0)==p&&WIFEXITED(st)&&!WEXITSTATUS(st));}return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-get-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('GET pool: expired inline, queue timeout, shutdown, immediate wakeup, prefetch cleanup, pending cache ownership, published hits, capped retry sleeps and data/map dispatch PASS')
