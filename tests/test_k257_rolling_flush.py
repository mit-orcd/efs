#!/usr/bin/env python3
"""K257: a dirty flush refills each upload slot as its PUT completes.

Runs the production flush passes (the owned one of close()/fsync() and the other), flush_pipe, snapshot retirement and
the PUT pool on real threads, with latched uploads. Dirty discovery, snapshots and storage are stubs. Progress is proved
by latches; the deadlines are failure backstops. K257_WRITE_SOURCE selects a baseline or mutant write.c.
Adapted from Codex's candidate 5441cb68c (branch codex/k257-rolling-flush).
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap, timeout
root = Path(__file__).resolve().parents[1]
s = Path(os.environ.get('K257_WRITE_SOURCE', root / 'src/client/write.c')).read_text()

def fn(name):
    m = re.search(r'^(?:static )?[^\n;]*\b' + name + r'\([^;{]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2] + '\n'

def block(name):
    a = s.index('struct ' + name + ' {')
    return s[a:s.index('\n};', a) + 3] + '\n'

pool = s[s.index('#define PUT_POOL_QDEPTH'):s.index('static void *put_pool_thread(')]
pipe = s[s.index('static int dcache_flush_complete('):s.index('/* Stop diagnostics:')]
# mode 14 counts the jobs each flush_pipe_start() queues (the baseline has no such function)
pipe, found = re.subn(r'if \(p->ready & (\(1u(?:ll)? << i\))\)(?=\n            put_pool_start\()', r'if (p->ready & \1 && ++queued)', pipe)
assert found == ('flush_pipe_start(' in pipe), 'mode 14 would count nothing'
pipe = pipe.replace('    p->ready = 0;\n}', '    if (queued) { /* judged once a later group follows: the last one is what is left */\n        if (last_group && last_group < smallest_group)\n            smallest_group = last_group;\n        last_group = queued;\n    }\n    queued = 0;\n    p->ready = 0;\n}')
pool_fns = ['put_pool_thread', 'put_pool_ensure', 'put_shard_has_room', 'put_pool_pick',
            'put_pool_submit', 'put_pool_start', 'put_pool_done', 'put_pool_run']
code = r'''
#include "client_internal.h"
#include "efs/put_ticket.h"
#include "progress.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
static __thread uint64_t deadline;
static __thread int pressure;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){return deadline&&efs_wait_now_ms()>=deadline;}
static uint64_t report_clock_ms(void){return efs_wait_now_ms();}
int efs_buf_pressure_alloc_scope(int p){int old=pressure;pressure=p;return old;}
int efs_buf_pressure_alloc_active(void){return pressure;}
struct efs_buf_pressure_waiter *efs_buf_pressure_behalf(struct efs_buf_pressure_waiter *w){(void)w;abort();}
void efs_client_put_cohort_enter(struct efs_put_admit_cohort *c){assert(c);}
void efs_client_put_cohort_leave(void){}
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
#define N (3u*EFS_WRITE_PIPELINE+1u)
/* a chunk part way into the first refill group */
#define MID (EFS_WRITE_PIPELINE+EFS_WRITE_PIPELINE/4u)
/* under mu */
static unsigned completions,made,freed,live,peak,started,finished,returned,owner_live[2],owner_peak[2];
static unsigned retired[2][N],snapped[2][N],closed[2][N],clean[2][N],sent[N];
static int release_first,release_batch,later,waited;
/* set before the threads start */
static unsigned count=N,mode,owned;
static uint64_t g_puts_done;
static void dcache_ensure(void){}
static unsigned who(efs_ino_t ino){assert(ino==42||ino==43);return (unsigned)(ino-42);}
static int keys(uint32_t **out){*out=malloc(count*sizeof(**out));assert(*out);for(unsigned i=0;i<count;i++)(*out)[i]=i;return (int)count;}
#define dcache_prepare_pressure(...) 0 /* foreground flush only */
__attribute__((unused)) static int dcache_dirty_cis_of(efs_ino_t ino,uint32_t **out){(void)ino;return keys(out);}
struct put_win_flush {efs_ino_t ino;};
__attribute__((unused)) static int put_win_flush_keys(struct put_win_flush *r,uint32_t **out){(void)r;return keys(out);}
__attribute__((unused)) static void put_win_flush_again(struct put_win_flush *r,uint32_t ci){(void)r;(void)ci;assert(0);}
__attribute__((unused)) static int cmp_u32(const void *a,const void *b){return (int)*(const uint32_t*)a-(int)*(const uint32_t*)b;}
/* mode 9: chunk MID is in another flusher's upload: the owned pass waits for it holding no copy of its own */
__attribute__((unused)) static int dcache_own_look(efs_ino_t ino,uint32_t ci,uint64_t seq0,uint64_t need,int force,uint64_t *w){
 (void)ino;(void)seq0;(void)need;if(mode==9&&ci==MID&&!force){*w=7;return 2;}return 1;}
__attribute__((unused)) static uint64_t dcache_newest_stored(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;return 0;}
__attribute__((unused)) static int put_win_wait_marked(efs_ino_t ino,uint32_t ci,uint64_t seq){
 (void)ino;assert(mode==9&&ci==MID&&seq==7);pthread_mutex_lock(&mu);assert(!live&&finished==MID);waited=1;pthread_mutex_unlock(&mu);return 0;}
static int dcache_retire_gone(efs_ino_t ino,uint32_t ci,int rc){(void)ino;(void)ci;(void)rc;return 0;}
static int dcache_snapshot_committed_after(efs_ino_t ino,uint32_t ci,uint64_t seq){(void)ino;(void)seq;return mode==7&&ci==1;}
static int dcache_flush_keep(efs_ino_t ino,uint32_t ci,uint8_t *copy,uint32_t len,int ok,uint64_t seq){
 (void)copy;(void)len;(void)seq;pthread_mutex_lock(&mu);assert(!retired[who(ino)][ci]++);clean[who(ino)][ci]=(unsigned)ok;pthread_mutex_unlock(&mu);return 0;}
void efs_buf_free(void *p,uint32_t n){(void)n;assert(p);unsigned o=*(unsigned*)p;free(p);
 pthread_mutex_lock(&mu);assert(owner_live[o]);owner_live[o]--;freed++;live--;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&mu);}
static void dcache_snapshot_done(efs_ino_t ino,uint32_t ci){pthread_mutex_lock(&mu);assert(!snapped[who(ino)][ci]++);pthread_mutex_unlock(&mu);}
static void put_win_close(efs_ino_t ino,uint32_t ci){pthread_mutex_lock(&mu);assert(snapped[who(ino)][ci]==1&&!closed[who(ino)][ci]++);pthread_mutex_unlock(&mu);}
static void report_idle_ask(efs_ino_t ino){(void)ino;}
static int dcache_steal_dirty(efs_ino_t ino,uint32_t ci,uint8_t **copy,uint32_t *len,uint64_t *bg,uint64_t *seq,uint32_t *end,uint32_t *off,uint32_t *dl,struct efs_chunk_entry *obs,int *have){
 (void)obs;if(mode==5&&ci==3)return EFS_ERR_NOMEM;
 if(mode==10&&ci==MID){pthread_mutex_lock(&mu);release_first=1;pthread_cond_broadcast(&cv);while(completions<EFS_WRITE_PIPELINE)pthread_cond_wait(&cv,&mu);pthread_mutex_unlock(&mu);}
 unsigned o=who(ino);*have=0;*copy=malloc(8);assert(*copy);*(unsigned*)*copy=o;*len=8;*bg=0;*seq=ci+1;*end=8;*off=0;*dl=0;
 pthread_mutex_lock(&mu);made++;live++;if(live>peak)peak=live;if(++owner_live[o]>owner_peak[o])owner_peak[o]=owner_live[o];pthread_mutex_unlock(&mu);
 if(mode==3&&ci==3)deadline=1;
 return 1;}
''' + block('put_batch') + block('chunk_put_job')+'\n'+block('parked_put') + r'''
static unsigned wakes;
/* A job marked complete: what the flush acts on. The worker's return (finished) comes before it. */
__attribute__((unused)) static void k257_completed(void){pthread_mutex_lock(&mu);completions++;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&mu);}
/* the one flusher of mode 14 (and, unread, those of the others) */
__attribute__((unused)) static __thread unsigned queued,last_group,smallest_group=~0u;
__attribute__((unused)) static void k257_wake(pthread_cond_t *c){__atomic_add_fetch(&wakes,1,__ATOMIC_RELAXED);pthread_cond_signal(c);}
''' + pool.replace('pthread_cond_signal(&bp->cv)', 'k257_wake(&bp->cv)').replace('job->completed = 1;', 'job->completed = 1; k257_completed();') + r'''
static void *chunk_put_worker(void *arg){
 struct chunk_put_job *j=arg;pthread_mutex_lock(&mu);started++;sent[j->ci]=1;
 /* jobs start in groups (one ADMIT_BATCH, K32): the first pipe together, then half a pipe of refills at once */
 if(mode==0){assert(made>=EFS_WRITE_PIPELINE);if(j->ci==EFS_WRITE_PIPELINE)assert(made>=EFS_WRITE_PIPELINE*3/2);}
 if(j->ci>=EFS_WRITE_PIPELINE)later=1;
 pthread_cond_broadcast(&cv);
 while((mode==0||mode==6)&&((j->ci==0&&!release_first)||(j->ci<EFS_WRITE_PIPELINE&&!release_batch)))pthread_cond_wait(&cv,&mu);
 while(mode==10&&j->ci==EFS_WRITE_PIPELINE-1&&!release_first)pthread_cond_wait(&cv,&mu);
 while(mode==4&&started<3)pthread_cond_wait(&cv,&mu);
 /* 1: no refill ends before chunk 1's failure is retired, or all of them can be queued before the flush sees it.
  * Chunk 1 is queued ahead of every refill and waits for nothing. */
 while(mode==1&&j->ci>=EFS_WRITE_PIPELINE&&!retired[0][1])pthread_cond_wait(&cv,&mu);
 /* 12: the job added second of the two fails last. 13: chunk 0 fails once a refill is queued; the refills end after it */
 /* 14: one completion at a time, each after the one before it is retired */
 while(mode==14&&j->ci&&!retired[0][j->ci-1])pthread_cond_wait(&cv,&mu);
 while(mode==12&&j->ci==1&&!retired[0][3])pthread_cond_wait(&cv,&mu);
 while(mode==13&&((j->ci==0&&!later)||(j->ci>=EFS_WRITE_PIPELINE&&!retired[0][0])))pthread_cond_wait(&cv,&mu);
 j->rc=(mode==7&&j->ci==1)?EFS_ERR_STALE:(mode==1&&j->ci==1)?EFS_ERR_IO:(mode==4&&j->ci==1)?EFS_ERR_DRAIN_BUDGET:(mode==4&&j->ci==2)?EFS_ERR_NOMEM:(mode==10&&j->ci==EFS_WRITE_PIPELINE-1)?EFS_ERR_IO:(mode==12&&j->ci==1)?EFS_ERR_NOMEM:(mode==12&&j->ci==3)?EFS_ERR_IO:(mode==13&&j->ci==0)?EFS_ERR_IO:EFS_OK;
 finished++;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&mu);return NULL;
}
static int put_pool_run(struct chunk_put_job *,uint32_t);
''' + pipe + ''.join(('static pthread_mutex_t g_put_init=PTHREAD_MUTEX_INITIALIZER;\n' if f == 'put_pool_ensure' else '')
                     + (fn(f) if re.search(r'\b' + f + r'\([^;{]+?\)\n\{', s) else '') for f in pool_fns) \
     + 'static int dcache_truncate_skips(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; } /* K490: not a truncate */\n' + fn('dcache_flush_ino_pass') + fn('dcache_flush_owned_pass') + r'''
static int result[2];
static void *flush(void *arg){
 unsigned o=arg!=NULL;efs_ino_t ino=42+o;struct put_win_flush r={ino};
 int rc=owned?dcache_flush_owned_pass(ino,&r,0):dcache_flush_ino_pass(ino,0);
 /* refills queue half a pipe at a time, so they share one ADMIT_BATCH (K32) */
 if(mode==14&&smallest_group<EFS_WRITE_PIPELINE/2){fprintf(stderr,"K257 FAIL: a refill group of %u uploads\n",smallest_group);exit(1);}
 pthread_mutex_lock(&mu);result[o]=rc;returned++;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&mu);return NULL;}
int main(int argc,char **argv){
 assert(argc==3);mode=(unsigned)atoi(argv[1]);owned=(unsigned)atoi(argv[2]);if(mode==2)count=1;if(mode==11)count=EFS_WRITE_PIPELINE;if(mode==12)count=EFS_WRITE_PIPELINE+8;if(mode==14)count=EFS_WRITE_PIPELINE*5/2;
 alarm(8);pthread_t t,peer;assert(!pthread_create(&t,NULL,flush,NULL));if(mode==8)assert(!pthread_create(&peer,NULL,flush,(void*)1));
 if(mode==0||mode==6){
  struct timespec end;clock_gettime(CLOCK_REALTIME,&end);end.tv_sec+=3;
  pthread_mutex_lock(&mu);int timed=0;while(started<EFS_WRITE_PIPELINE&&!timed)timed=pthread_cond_timedwait(&cv,&mu,&end);
  assert(started==EFS_WRITE_PIPELINE);
  if(mode==6){__atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);release_first=1;}
  release_batch=1;pthread_cond_broadcast(&cv);
  /* chunk 0 stays held: every other chunk must be uploaded and retired */
  while(mode==0&&!(later&&freed==count-1)&&!timed)timed=pthread_cond_timedwait(&cv,&mu,&end);
  int progress=later&&freed==count-1,early=returned;release_first=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&mu);
  assert(!pthread_join(t,NULL));
  if(mode==0&&!progress){fprintf(stderr,"K257 FAIL: later uploads did not start or retire while the first PUT was held\n");return 1;}
  if(mode==0)assert(!early&&result[0]==EFS_OK&&started==count&&finished==count);
  else assert(result[0]==EFS_ERR_IO&&finished==started);
 }else{
  assert(!pthread_join(t,NULL));
  assert(result[0]==(mode==1||mode==10||mode==13?EFS_ERR_IO:mode==3?EFS_ERR_BUSY:(mode==4||mode==5||mode==12)?EFS_ERR_NOMEM:EFS_OK));
 }
 /* the first error stops new submissions: only the first group and refills of its other slots were ever queued */
 if(mode==1)assert(started<2*EFS_WRITE_PIPELINE&&count>2*EFS_WRITE_PIPELINE);
 /* mode 10: the first group's last chunk fails while the refills before MID wait for their group: none is uploaded */
 if(mode==10)assert(started==EFS_WRITE_PIPELINE&&made>EFS_WRITE_PIPELINE);
 if(mode==8){assert(!pthread_join(peer,NULL));assert(result[1]==EFS_OK&&made==2*count);}
 if(mode==9&&owned)assert(waited&&made==count);
 assert(made==freed&&!live);
 unsigned total=0;for(unsigned o=0;o<2;o++)for(unsigned i=0;i<N;i++){assert(retired[o][i]<=1&&snapped[o][i]==retired[o][i]&&closed[o][i]==retired[o][i]);total+=retired[o][i];}
 assert(total==made);
 /* the pipe plus the one snapshot in hand */
 assert(owner_peak[0]<=EFS_WRITE_PIPELINE+1&&owner_peak[1]<=EFS_WRITE_PIPELINE+1);
 /* an upload that succeeded beside the failure ends clean; one never queued stays dirty */
 if(mode==13){assert(later);for(unsigned i=0;i<N;i++)if(retired[0][i])assert(clean[0][i]==(i&&sent[i]));}
 if(mode==11)assert(wakes==1&&started==count);   /* a flush the pipe holds is base's one batch: one wake-up */
 if(mode==2)assert(!g_put_pool.ready);   /* one chunk is sent by the caller, no pool */
 if(g_put_pool.ready){__atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
  for(int i=0;i<g_put_pool.nworkers;i++){pthread_mutex_lock(&g_put_sh[i].mu);pthread_cond_broadcast(&g_put_sh[i].cv);pthread_mutex_unlock(&g_put_sh[i].mu);}
  for(int i=0;i<g_put_pool.nworkers;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));}
 printf("K257 mode=%u owned=%u made=%u peak=%u PASS\n",mode,owned,made,peak);return 0;
}
'''
if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='efs-k257-') as d:
        p = Path(d) / 't.c'
        p.write_text(code)
        exe = p.with_suffix('')
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                       ['-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                        '-I' + str(root / 'src/client'), str(p), str(root / 'src/client/progress.c'), '-o', str(exe)],
                       check=True)
        for owned in ('1', '0'):
            for mode in range(15):
                mode = str(mode)
                if mode == '9' and owned == '0':
                    continue
                subprocess.run(wrap() + [str(exe), mode, owned], check=True, timeout=timeout(10))
