#!/usr/bin/env python3
"""K401: a random reader fetches the chunks its read() needs; a sequential reader keeps its read-ahead. Compiles the
production read paths and prefetch functions of read.c against a model: one file, every chunk mapped, a read cache
that never evicts, fetches that finish at once. One chunk fetch is k fragment GETs (2 at 2+1); a demand fetch is one
a read() waits for. A source with seq_note() keeps the sequential state per open file: each model descriptor then
gets its own. EFS_K401_SOURCE selects another read.c."""
from k559_stubs import STUB, NOW
K559 = STUB + NOW
import os
from pathlib import Path
import subprocess
import tempfile
from sanitize_env import cflags, wrap as run_under

root = Path(__file__).resolve().parents[1]
read = Path(os.environ.get('EFS_K401_SOURCE', root / 'src/client/read.c')).read_text()


def fn(head):
    a = read.index(head)
    return read[a:read.index('\n}\n', a) + 3]


job = read[read.index('struct chunk_get_job {'):]
job = job[:job.index('\n};') + 4]
refs = read[read.index('int efs_client_read_refs('):]
refs = refs[:refs.index('\n}\n') + 3]
wrap = read[read.index('#define READ_SNAPSHOT_ROUNDS'):]
wrap = wrap[:wrap.index('\n}\n') + 3]
ahead = read[read.index('#define EFS_READ_PREFETCH_DEPTH'):read.index('/* A read-only open starts its first chunks')]
per_open = 'static int seq_note(' in read
marker = 'static __thread struct efs_read_seq t_seq_local' if per_open else 'static __thread efs_ino_t t_seq_ino;'
state = read[read.index(marker):read.index('/* End of the mapping refresh')]
body = ('#define calloc job_calloc\n' + read[read.index('static uint64_t g_map_asked'):read.index('static void map_asked_done(')] + fn('static void map_asked_done(') + fn('static void read_ahead_group(') + ahead + fn('static void maybe_prefetch(') + state + fn('static uint32_t refresh_end(') +
        fn('static int read_round_check(') + refs + fn('static int client_read_run(') +
        read[read.index('static int shared_maps('):read.index('#define READ_SNAPSHOT_ROUNDS')] + wrap +
        fn('int efs_client_read_open(') +
        read[read.index('#define READ_KNOWN_SLOTS'):read.index('} read_known[READ_KNOWN_SLOTS];')] + '} read_known[READ_KNOWN_SLOTS];\n' +
        'static pthread_mutex_t read_known_mu = PTHREAD_MUTEX_INITIALIZER;\n' + fn('static struct read_known *read_known_slot(') +
        'static int read_held(efs_ino_t i,uint32_t a,uint32_t b,uint64_t e,const struct read_known*k){(void)i;(void)a;(void)b;(void)e;(void)k;return 0;}\n' +
        fn('static void read_ahead_map('))

code = r'''
#include "efs/metrics.h"
#include "client_internal.h"
#include "efs/write_extent.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define CS 131072u
''' + ('#define PER_OPEN\n' if per_open else '') + r'''
struct efs_client g_client;
int efs_chunk_size_valid(uint32_t cs){return cs==CS;}
static uint32_t data_chunk_size(void){return CS;}
static uint64_t file_size;
static unsigned char cached[1u<<20];   /* by chunk */
static unsigned long fetched,demand;
static unsigned allocations, copies;
static int dirty, putting, spans, pull_first, published;
static uint8_t zero[CS];
static int expired;
int efs_client_rpc_past_deadline(void){return expired;}
void efs_client_lock_dir(efs_ino_t i){(void)i;}
void efs_client_unlock_dir(efs_ino_t i){(void)i;}
void efs_client_stage_touch(efs_ino_t i){(void)i;}
int efs_client_stage_is_open(efs_ino_t i){(void)i;return 0;}
int efs_export_get_inode(struct efs_export*e,efs_ino_t i,struct efs_inode*r){(void)e;memset(r,0,sizeof(*r));r->ino=i;r->size=file_size;return EFS_OK;}
static int read_size_rc(int rc){return rc;} /* K684: no RPC here ends by time */
__thread uint64_t efs_client_read_began;
int efs_client_rpc_getattr(efs_export_id_t e,efs_ino_t i,struct efs_inode*r){(void)e;memset(r,0,sizeof(*r));r->ino=i;r->size=file_size;return EFS_OK;}
int efs_client_stat_local(efs_ino_t i,struct efs_inode*r){memset(r,0,sizeof(*r));r->ino=i;r->size=file_size;return EFS_OK;}
int efs_client_data_view(efs_ino_t i,struct efs_inode*r){return efs_client_stat_local(i,r);}
int efs_client_stat_ino(efs_ino_t i,struct efs_inode*r){return efs_client_stat_local(i,r);}
int efs_client_stat_refresh(efs_ino_t i,struct efs_inode*r){return efs_client_stat_local(i,r);}
int efs_client_size_catch_up(efs_ino_t i,uint64_t at,int*grew){(void)i;(void)at;*grew=0;return EFS_OK;}
static int read_open_view(efs_ino_t i,uint64_t o,size_t n,struct efs_inode*r,int*leased){(void)o;(void)n;*leased=0;return efs_client_data_view(i,r);}
int efs_client_size_unpublished(efs_ino_t i,struct efs_inode*r){(void)i;(void)r;return EFS_OK;}
int efs_client_epoch_seen(efs_ino_t i,uint64_t*e){(void)i;*e=0;return EFS_OK;}
void efs_client_epoch_note(efs_ino_t i,uint64_t e){(void)i;(void)e;}
void efs_client_map_opened(efs_ino_t i){(void)i;}
uint64_t efs_client_map_open_stamp(efs_ino_t i){(void)i;return 0;}
uint64_t efs_client_map_clock(void){return 0;}
void efs_client_map_held(efs_ino_t i,uint32_t a,uint32_t b,uint64_t u){(void)i;(void)a;(void)b;(void)u;}
int efs_client_map_fresh(efs_ino_t i,uint32_t a,uint32_t b){(void)i;(void)a;(void)b;return 1;}
int efs_client_map_snapshot(efs_ino_t i,uint32_t a,uint32_t b,uint64_t*k){(void)i;memset(k,0,(b-a)*sizeof(*k));return EFS_OK;}
static int flap;     /* the map moves once: the read path repeats the request */
int efs_client_map_snapshot_same(efs_ino_t i,uint32_t a,uint32_t b,const uint64_t*k){(void)i;(void)a;(void)b;(void)k;
 if(flap){flap=0;return 0;}return 1;}
static int unmapped;   /* a mapping is local only once pulled */
static unsigned char known[1u<<20];
static unsigned long map_jobs,sync_pulls;
static int late;                  /* mapping jobs stay unanswered */
static unsigned waiting[4096],most_waiting; /* unanswered jobs per group */
static int slow_leader; /* a pull that the read path makes waits 20 ms */
static void pulled(void){sync_pulls++;if(slow_leader){struct timespec w={0,20000000};nanosleep(&w,NULL);}}
int efs_export_get_chunk(struct efs_export*e,efs_ino_t i,uint32_t ci,struct efs_chunk_entry*r){(void)e;
 if(unmapped&&!known[ci])return EFS_ERR_NOT_FOUND;
 if(r){memset(r,0,sizeof(*r));r->ino=i;r->chunk_index=ci;r->generation=1;r->read_view.count=1;if(ci==1){r->ndelta=spans;r->pull_first=pull_first;}}return EFS_OK;}
int efs_client_pull_chunks_range(efs_ino_t i,uint32_t a,uint32_t b){(void)i;(void)a;(void)b;return EFS_OK;}
int efs_client_pull_chunks_range_mine(efs_ino_t i,uint32_t a,uint32_t b,uint32_t base,uint32_t n,struct efs_chunk_entry*m,uint64_t*hits){(void)base;(void)n;(void)m;*hits=0;return efs_client_pull_chunks_range(i,a,b);} /* K485 */
int efs_dcache_own_aside(efs_ino_t i,uint32_t c,uint32_t n,uint8_t**a){(void)i;(void)c;(void)n;*a=NULL;return EFS_OK;} /* K485 */
int efs_client_pull_layout_miss(efs_ino_t i,uint32_t a,uint32_t b){(void)i;(void)b;pulled();
 for(uint32_t c=a;c<a+16&&c<(1u<<20);c++)known[c]=1;
 return EFS_OK;}
int efs_client_ino_has_unpublished_data(efs_ino_t i){(void)i;return 0;}
int efs_dcache_has(efs_ino_t i,uint32_t c){(void)i;return c==1&&dirty;}
int efs_dcache_copy(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;return -1;}
int efs_dcache_copy_unpub(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;return -1;}
int efs_dcache_copy_kept(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;return -1;}
int efs_dcache_put_win_wait(efs_ino_t i,uint32_t cs,uint64_t o,uint64_t n){(void)i;(void)cs;(void)o;(void)n;return 0;}
int efs_rdcache_copy(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;if(!cached[c]||(c==1&&(pull_first||(spans&&!published))))return -1;
 copies++;for(uint32_t k=0;k<n;k++)p[k]=(uint8_t)(c+o+k);return 0;}
static int rdcache_hit(efs_ino_t i,uint32_t c){(void)i;return cached[c];}
static int rdcache_ready(efs_ino_t i,uint32_t c,uint32_t n){(void)i;(void)n;return cached[c];}
void*efs_rdcache_pin(efs_ino_t i,uint32_t c,uint32_t n,int single,const uint8_t**p){
 (void)i;(void)n;if(c==1&&spans&&(!single||!published))return NULL;*p=zero;return cached[c]?zero:NULL;}
void efs_rdcache_unpin(void*p){(void)p;}
static uint8_t*rdcache_steal_body(uint32_t n){(void)n;return NULL;}
static int no_body;
static unsigned bodies;
void*efs_buf_alloc_prefetch(uint32_t n){bodies++;return no_body?NULL:malloc(n);}
static void*demand_read_alloc(uint32_t n){allocations++;return malloc(n);}
/* K473: simulate a window on the second slice for the straddle test. */
#define put_win_open_in(i,a,b) (putting&&(a)<=1&&(b)>=1)
static int read_wait_misses(efs_ino_t i,uint64_t o,size_t n){(void)i;(void)o;(void)n;return 0;}
static __attribute__((unused)) int read_lost_fetch(efs_ino_t i,uint32_t c,int rc,uint64_t k,uint64_t m){(void)i;(void)c;(void)rc;(void)k;(void)m;return 0;}
static __attribute__((unused)) uint64_t put_win_mark(void){return 0;}
static uint64_t rdcache_map_gen(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
#define READ_CHANGED 2
#define READ_TIMED(i) struct {unsigned rounds;} timing={0};(void)timing
#define efs_wait_cancelled() 0
static __thread uint64_t t_lost_since;
void efs_buf_free(void*p,uint32_t n){(void)n;free(p);}
__thread efs_ino_t efs_client_strict_ino;
__thread int efs_client_read_right;
int efs_pack_ref_decode(const uint8_t *p,size_t n,struct efs_pack_ref *r){(void)p;(void)n;(void)r;abort();}
int efs_client_rpc_getchunks_fileid(efs_export_id_t e,efs_ino_t i,uint64_t g,uint32_t f,struct efs_chunk_rec*r,
                                    uint32_t*c,uint64_t*v){(void)e;(void)i;(void)g;(void)v;
 for(uint32_t j=0;j<*c;j++){memset(&r[j],0,sizeof(r[j]));r[j].chunk_index=f+j;r[j].chunk_generation=1;}return EFS_OK;}
''' + K559 + job + r'''
static int fetch_mapping(efs_ino_t i,uint32_t c,uint8_t*p,uint32_t n,const struct efs_chunk_entry*m,int pub)
{(void)i;(void)c;(void)p;(void)n;(void)m;(void)pub;return EFS_OK;}
static int take(uint32_t ci){if(cached[ci])return 0;cached[ci]=1;fetched++;return 1;}
/* A mapping-only job runs off the read path: its mappings are there afterwards, and nobody waited for it. */
static int no_job; /* no memory for a job */
static void*job_calloc(size_t n,size_t m){return no_job?NULL:calloc(n,m);}
static void map_asked_done(efs_ino_t,uint32_t);
/* The production job runner, so that a job's end is the real one. */
uint64_t efs_client_rpc_deadline_ms(void){return 0;}
void efs_client_rpc_set_deadline_ms(uint64_t d){(void)d;}
static uint64_t get_budget_deadline(void){return 1;}
static void chunk_get_worker(struct chunk_get_job*j){take(j->ci);j->rc=EFS_OK;}
''' + fn('static void *get_job_run(') + r'''
static int defer_data,refuse_data;
static struct chunk_get_job *held_data;
static int get_pool_try_submit(struct chunk_get_job*j){
 if(j->map_end){uint32_t g=j->ci/EFS_CHUNK_GROUP_SIZE;map_jobs++;
  if(late){if(g<4096&&++waiting[g]>most_waiting)most_waiting=waiting[g];}
  else{for(uint32_t c=j->ci;c<j->map_end&&c<(1u<<20);c++)known[c]=1;get_job_run(j);}}
 else if(refuse_data)return -1;
 else if(defer_data&&!held_data){held_data=j;return 0;}
 else get_job_run(j);
 free(j->chunk);free(j);return 0;}
static void get_pool_run(struct chunk_get_job*j,uint32_t n){for(uint32_t i=0;i<n;i++){
 if(j[i].attr){j[i].rc=efs_client_rpc_getattr(0,j[i].ino,j[i].attr);continue;}
 demand+=take(j[i].ci);memset(j[i].chunk,0,CS);j[i].rc=EFS_OK;}}
''' + body + r'''
static char buf[8*CS];
static int shared;   /* the file is read through the shared (K236) path */
static int roam;     /* every read() on a new worker thread, so no thread-local state carries over */
#ifdef PER_OPEN
static struct efs_read_seq fds[256];
#endif
struct one{uint64_t off;size_t len;unsigned fd;};
/* What ll_read does: zero-copy first, the copying read when that answers 0. */
static void*one_read(void*p){
 struct one*r=p;struct efs_read_ref refs[8];size_t got=0;int n=0;
#ifdef PER_OPEN
 efs_read_seq_request(&fds[r->fd]);
#endif
 efs_client_strict_ino=shared?100:0;
 if(!shared)n=efs_client_read_refs(100,r->off,r->len,refs,8);
 assert(n>=0);
 if(n){for(int i=0;i<n;i++)efs_rdcache_unpin(refs[i].pin);return NULL;}
 assert(!efs_client_read_open(100,r->off,r->len,buf,&got)&&got==r->len);
 return NULL;
}
static void do_read(unsigned fd,uint64_t off,size_t len){
 struct one r={off,len,fd};pthread_t t;
 if(!roam){one_read(&r);return;}
 assert(!pthread_create(&t,NULL,one_read,&r)&&!pthread_join(t,NULL));
}
static void fresh(uint32_t chunks){memset(cached,0,sizeof(cached));fetched=demand=0;file_size=(uint64_t)chunks*CS;
#ifdef PER_OPEN
 for(int i=0;i<256;i++){memset(&fds[i],0,sizeof(fds[i]));pthread_mutex_init(&fds[i].mu,NULL);}
 memset(&t_seq_local,0,sizeof(t_seq_local));pthread_mutex_init(&t_seq_local.mu,NULL);
#endif
}
static int bad;
static void verdict(const char*name,unsigned reads,int ok,const char*want){
 printf("%-4s %-42s %3u reads: %5lu chunk fetches, %3lu demand (%5.2f GETs per read); %s\n",
        ok?"ok":"FAIL",name,reads,fetched,demand,2.0*fetched/reads,want);
 if(!ok)bad=1;
}
static uint64_t rng=401;
static uint64_t rnd(uint64_t n){rng=rng*6364136223846793005ULL+1442695040888963407ULL;return (rng>>20)%n;}
static unsigned long touched(uint64_t off,size_t len,unsigned char*seen){
 unsigned long n=0;for(uint64_t c=off/CS;c<=(off+len-1)/CS;c++)if(!seen[c]){seen[c]=1;n++;}return n;
}
static int flapping;
static void random_reads(const char*name,uint32_t chunks,size_t len,int aligned,int split){
 static unsigned char seen[1u<<20];memset(seen,0,sizeof(seen));fresh(chunks);
 unsigned long need=0;
 for(int i=0;i<400;i++){
  uint64_t off=aligned?rnd(chunks-len/CS)*CS:rnd((uint64_t)(chunks-2)*(CS/4096))*4096+512;
  need+=touched(off,len,seen);
  /* K401 trace: a 1 MiB read() into a malloc() buffer arrives as two READs, the second 16 bytes. */
  if(flapping)flap=1;
  if(split){do_read(0,off,len-16);do_read(0,off+len-16,16);}else do_read(0,off,len);
 }
 char want[64];snprintf(want,sizeof(want),"needs %lu, at most %lu",need,need+need/4);
 verdict(name,400,fetched>=need&&fetched<=need+need/4,want);
}
#ifdef PER_OPEN
/* One open file, four threads, as the pread()s of one descriptor: for the thread sanitizer. */
static void*hammer(void*p){
 for(unsigned i=0;i<20000;i++){efs_read_seq_request(&fds[0]);(void)seq_note(100,((uintptr_t)p*1000000+i*((uintptr_t)p&1?12u:1u))*(uint64_t)CS,CS);}
 return NULL;
}
static void one_open_four_threads(void){
 pthread_t t[4];fresh(1u<<20);
 for(uintptr_t i=0;i<4;i++)assert(!pthread_create(&t[i],NULL,hammer,(void*)i));
 for(int i=0;i<4;i++)assert(!pthread_join(t[i],NULL));
 int ok=fds[0].tick==80000;
 printf("%-4s %-42s %lu reads noted of 80000\n",ok?"ok":"FAIL","4 threads on one open file",(unsigned long)fds[0].tick);
 if(!ok)bad=1;
}
#endif
/* Request i of a stream arrives as order[i]: in order, or shuffled within each 8, as the pread()s of several threads
 * on one descriptor can (one read() program has one READ in flight and arrives in order). */
static unsigned order[8192];
static void set_order(int shuffled){
 for(unsigned i=0;i<8192;i++)order[i]=i;
 if(shuffled)for(unsigned b=0;b<8192;b+=8)for(unsigned i=7;i;i--){
  unsigned j=rnd(i+1),x=order[b+i];order[b+i]=order[b+j];order[b+j]=x;}
}
/* Streams read interleaved, stream s from start+s*1024 chunks. t is today's {chunk fetches, demand}.
 * SAME: fetch total as today (a row without read-ahead today may gain it) and at most one more demand fetch per
 *       stream. SHUFFLED: no more fetches than today, at most 8 more demand fetches. ONCE: today's count plus a
 *       one-time excess. 4 and 5 streams on one descriptor, equally spaced, look like a stride until each comes back:
 *       16 and 31 chunks fetched and 2 and 3 more waits, the same after 64 reads and after 512. The price of
 *       recognising strides (fable's choice, Dec 24); without it 5 streams waited for 304 of 320 reads. */
enum { SAME, SHUFFLED, ONCE4, ONCE5 };
static void sequential(const char*name,size_t len,unsigned streams,unsigned reads,uint64_t start,int one_fd,
                       int kind,const unsigned long*t){
 rng=8;set_order(kind==SHUFFLED);fresh(1u<<20);
 for(unsigned i=0;i<reads;i++)
  for(unsigned s=0;s<streams;s++)
   do_read(one_fd?0:s,start+(uint64_t)s*1024*CS+(uint64_t)order[i]*len,len);
 unsigned long need=(reads*len+CS-1)/CS*streams;
 int ahead=t[0]>need,ok;
 if(kind==SHUFFLED)ok=fetched>=need&&fetched<=t[0]&&demand<=t[1]+8;
 else if(kind==ONCE4)ok=fetched==t[0]+16&&demand<=t[1]+streams+2;
 else if(kind==ONCE5)ok=fetched==t[0]+31&&demand<=t[1]+streams+3;
 else ok=demand<=t[1]+streams&&(ahead?fetched==t[0]:fetched>=need&&fetched<=need+16*streams);
 char want[64];snprintf(want,sizeof(want),"today %lu, %lu demand%s",t[0],t[1],kind==ONCE4||kind==ONCE5?", plus the one-time excess":"");
 verdict(name,reads*streams,ok,want);
}
/* One descriptor: a stream reads twice, then has four random reads between its reads. It may wait for 4 chunks. */
static void mixed(void){
 fresh(1u<<20);unsigned long waited=0;
 for(unsigned i=0;i<256;i++){unsigned long before=demand;do_read(0,(uint64_t)i*CS,CS);waited+=demand-before;
  if(i)for(int k=0;k<4;k++)do_read(0,(4096+rnd((1u<<20)-8192))*CS,CS);}
 char want[64];snprintf(want,sizeof(want),"stream waited %lu times",waited);
 verdict("stream beside random reads, 1 descriptor",1276,waited<=4,want);
}
/* One descriptor: four streams run and stop; then two new streams in turn. They may wait for 8 chunks. */
static void after_finished(void){
 fresh(1u<<20);
 for(unsigned i=0;i<16;i++)for(unsigned s=0;s<4;s++)do_read(0,(s*1024+i)*(uint64_t)CS,CS);
 unsigned long before=demand;
 for(unsigned i=0;i<64;i++)for(unsigned s=4;s<6;s++)do_read(0,(s*1024+i)*(uint64_t)CS,CS);
 char want[64];snprintf(want,sizeof(want),"new streams waited %lu times",demand-before);
 verdict("2 new streams after 4 finished, 1 descriptor",192,demand-before<=8,want);
}
/* One descriptor, more streams than the 8 above the line or random reads before them: what the form buys and what
 * it does not, each with a row that turns red if it is lost. */
static void streams_row(const char*name,unsigned n,unsigned reads,unsigned long most_fetched,unsigned long most_waited){
 fresh(1u<<20);
 for(unsigned r=0;r<reads;r++)for(unsigned s=0;s<n;s++)do_read(0,(s*1024+r)*(uint64_t)CS,CS);
 char want[64];snprintf(want,sizeof(want),"at most %lu, %lu demand",most_fetched,most_waited);
 verdict(name,n*reads,fetched>=(unsigned long)n*reads&&fetched<=most_fetched&&demand<=most_waited,want);
}
/* Sixteen random reads leave every cursor never continued; then two streams in turn must both be recognised. */
static void nine_uneven(void){
 fresh(1u<<20);
 for(unsigned r=0;r<64;r++)for(unsigned s=0;s<9;s++)do_read(0,(s*1024+s*s*7+r)*(uint64_t)CS,CS);
 /* LOSS: with the oldest replaced instead of the newest never-continued, 560 of these wait. */
 verdict("9 unequally spaced streams, 1 descriptor (LOSS)",576,fetched>=576&&fetched<=672&&demand<=187,"at most 672, 187 demand");
}
static void after_random(void){
 fresh(1u<<20);
 for(unsigned r=0;r<16;r++)do_read(0,(400000+r*r*1009)*(uint64_t)CS,CS);
 unsigned long before=demand;
 for(unsigned r=0;r<64;r++)for(unsigned s=0;s<2;s++)do_read(0,(s*1024+1+r)*(uint64_t)CS,CS);
 char want[64];snprintf(want,sizeof(want),"new streams waited %lu times",demand-before);
 verdict("2 new streams after 16 random reads, 1 descriptor",144,demand-before<=8,want);
}
/* A stride's mappings are asked off the read path: a leader slow to answer costs the reads nothing. */
static void stride_slow_leader(void){
 fresh(1u<<20);unmapped=1;memset(known,0,sizeof(known));sync_pulls=map_jobs=0;slow_leader=1;
 struct timespec a,b;
 for(unsigned i=0;i<8;i++)do_read(0,(uint64_t)i*40*CS,CS); /* the stride is recognised */
 sync_pulls=0;clock_gettime(CLOCK_MONOTONIC,&a);
 for(unsigned i=8;i<256;i++)do_read(0,(uint64_t)i*40*CS,CS);
 clock_gettime(CLOCK_MONOTONIC,&b);
 long ms=(b.tv_sec-a.tv_sec)*1000+(b.tv_nsec-a.tv_nsec)/1000000;
 slow_leader=unmapped=0;
 char want[80];snprintf(want,sizeof(want),"%lu pulls by reads, %ld ms, %lu jobs off the path",sync_pulls,ms,map_jobs);
 verdict("stride of 40, a leader 20 ms slow",256,sync_pulls<=8&&ms<1000&&demand<=8,want);
}
/* A leader that does not answer: one job for a group, not one per strided read. */
static void stride_unanswered(void){
 fresh(1u<<20);unmapped=1;late=1;memset(known,0,sizeof(known));memset(waiting,0,sizeof(waiting));most_waiting=0;map_jobs=0;
 for(unsigned i=0;i<256;i++)do_read(0,(uint64_t)i*40*CS,CS);
 late=unmapped=0;
 char want[80];snprintf(want,sizeof(want),"%lu jobs, at most %u unanswered for one group",map_jobs,most_waiting);
 verdict("stride of 40, a leader that does not answer",256,most_waiting<=1,want);
}
/* Eight readers of one file, each asking the group after its own: one job for a group until that job ends. */
static void ahead_asks(uint32_t apart){
 struct read_known k={.ino=100,.size=(uint64_t)(8*apart+2)*EFS_CHUNK_GROUP_SIZE*CS};
 memset(read_known,0,sizeof(read_known));memset(g_map_asked,0,sizeof(g_map_asked));read_known_slot(100)->ino=100;
 late=1;map_jobs=0;
 for(unsigned r=0;r<2;r++)for(uint32_t i=0;i<8;i++)read_ahead_map(100,i*apart*EFS_CHUNK_GROUP_SIZE,&k,CS);
 late=0;
 char name[48],want[64];snprintf(name,sizeof(name),"8 readers %u groups apart, jobs unanswered",apart);
 snprintf(want,sizeof(want),"%lu jobs for 8 groups",map_jobs);
 verdict(name,16,map_jobs==8,want);
}
/* Eight readers in one group ask once in all. `ahead` cannot do it: it is cleared before each, as another group or a
 * changed view does. */
static void ahead_one_group(void){
 struct read_known k={.ino=100,.size=(uint64_t)16*EFS_CHUNK_GROUP_SIZE*CS};
 memset(read_known,0,sizeof(read_known));memset(g_map_asked,0,sizeof(g_map_asked));read_known_slot(100)->ino=100;
 late=1;map_jobs=0;
 for(uint32_t i=0;i<8;i++){read_known_slot(100)->ahead=0;read_ahead_map(100,i*8,&k,CS);}
 late=0;
 char want[64];snprintf(want,sizeof(want),"%lu jobs for 1 group",map_jobs);
 verdict("8 readers in one group, job unanswered",8,map_jobs==1,want);
}
/* The group's slot is held by an older job: no ask, and `ahead` must not say there was one. */
static void ahead_busy(void){
 struct read_known k={.ino=100,.size=(uint64_t)16*EFS_CHUNK_GROUP_SIZE*CS};
 memset(read_known,0,sizeof(read_known));memset(g_map_asked,0,sizeof(g_map_asked));read_known_slot(100)->ino=100;
 uint64_t key,*s=map_asked_slot(100,EFS_CHUNK_GROUP_SIZE,&key);*s=key;
 late=1;map_jobs=0;
 read_ahead_map(100,0,&k,CS);unsigned long busy=map_jobs;
 map_asked_done(100,EFS_CHUNK_GROUP_SIZE);read_ahead_map(100,0,&k,CS);
 late=0;
 char want[64];snprintf(want,sizeof(want),"%lu jobs while busy, %lu after it ended",busy,map_jobs-busy);
 verdict("a group busy with an older job",2,busy==0&&map_jobs==1,want);
}
/* A job made by read_ahead_map() runs to its end and leaves its slot free. */
static void ahead_done(void){
 struct read_known k={.ino=100,.size=(uint64_t)16*EFS_CHUNK_GROUP_SIZE*CS};
 memset(read_known,0,sizeof(read_known));memset(g_map_asked,0,sizeof(g_map_asked));read_known_slot(100)->ino=100;
 map_jobs=0;read_ahead_map(100,0,&k,CS);
 uint64_t key,*s=map_asked_slot(100,EFS_CHUNK_GROUP_SIZE,&key);
 char want[64];snprintf(want,sizeof(want),"%lu job, slot %s",map_jobs,*s?"still held":"free");
 verdict("a finished mapping job frees its group",1,map_jobs==1&&!*s,want);
}
/* A job that could not be made leaves the group free: the next ask of it gets one. */
static void ahead_dropped(void){
 struct read_known k={.ino=100,.size=(uint64_t)16*EFS_CHUNK_GROUP_SIZE*CS};
 memset(read_known,0,sizeof(read_known));memset(g_map_asked,0,sizeof(g_map_asked));read_known_slot(100)->ino=100;
 late=1;map_jobs=0;
 no_job=1;read_ahead_map(100,0,&k,CS);no_job=0;
 read_ahead_map(100,EFS_CHUNK_GROUP_SIZE,&k,CS);read_ahead_map(100,0,&k,CS);
 late=0;
 char want[64];snprintf(want,sizeof(want),"%lu jobs, the second group and the first again",map_jobs);
 verdict("a dropped mapping job frees its group",3,map_jobs==2,want);
}
/* No memory for the mapping job: the group is asked for again once there is. */
static void stride_no_job(void){
 fresh(1u<<20);unmapped=1;memset(known,0,sizeof(known));map_jobs=0;no_job=1;
 memset(g_map_asked,0,sizeof(g_map_asked)); /* the case above left its jobs unanswered */
 for(unsigned i=0;i<8;i++)do_read(0,(uint64_t)i*40*CS,CS);
 no_job=0;unsigned long before=demand;
 for(unsigned i=8;i<10;i++)do_read(0,(uint64_t)i*40*CS,CS);
 before=demand;
 for(unsigned i=10;i<64;i++)do_read(0,(uint64_t)i*40*CS,CS);
 unmapped=0;
 char want[64];snprintf(want,sizeof(want),"%lu jobs, %lu waits after memory returned",map_jobs,demand-before);
 verdict("stride of 40, no job to be had at first",64,map_jobs>0&&demand-before<=4,want);
}
/* The next read of a stride lies past the end of the file: nothing is asked for there, and it ends. */
static void stride_past_end(void){
 fresh(1000);
 for(unsigned i=0;i<4;i++)do_read(0,(uint64_t)i*300*CS,CS);
 verdict("stride whose next read is past the end",4,fetched<=20&&demand<=4,"at most the 4 read and 16 ahead of the first");
}
/* A stride must not carry into the next request of the thread: another open file read in order. */
static void stride_then_other_file(void){
 fresh(1u<<20);
 for(unsigned i=0;i<16;i++)do_read(0,(uint64_t)i*40*CS,CS);
 unsigned long before=fetched;
 for(unsigned i=0;i<32;i++)do_read(1,(500000+i)*(uint64_t)CS,CS);
 char want[64];snprintf(want,sizeof(want),"the second file fetched %lu, at most 48",fetched-before);
 verdict("a stride, then another file in order",48,fetched-before>=31&&fetched-before<=48,want);
}
/* What the stride test does not take, 64 reads each, beside devel's waits for the same reads. LOSS: devel did
 * better, by reading ahead on every read; the figure is K401's window of 8 requests, with or without the stride test. */
static void limit_row(const char*name,size_t len,int64_t step,uint64_t start,int is_shared,unsigned long most,unsigned long devel_waits){
 fresh(1u<<20);shared=is_shared;
 for(int i=0;i<64;i++)do_read(0,(uint64_t)((int64_t)start+step*i),len);
 shared=0;
 char want[64];snprintf(want,sizeof(want),"devel: %lu demand",devel_waits);
 printf("%-4s %-41s  64 reads: %5lu chunk fetches, %3lu demand; %s\n",most>devel_waits?"LOSS":"ok",name,fetched,demand,want);
 if(demand>most)bad=1;
}
/* A stream read once every 21 reads of its descriptor, random reads between: the ageing rule may forget it. */
static void slow_stream(unsigned long most,unsigned long devel_waits){
 fresh(1u<<20);unsigned long waited=0;
 for(unsigned i=0;i<64;i++){unsigned long before=demand;do_read(0,(uint64_t)i*CS,CS);waited+=demand-before;
  for(int k=0;k<20;k++)do_read(0,(4096+rnd((1u<<20)-8192))*CS,CS);}
 printf("LOSS %-41s  64 reads of the stream waited %lu times, %lu chunk fetches in all; devel: %lu\n","a stream 21 reads apart",waited,fetched,devel_waits);
 if(waited>most)bad=1;
}
/* 256 reads of 128 KiB, every k-th chunk. t is today's {chunk fetches, demand}. Within the window (k <= 9) the
 * reader waits for at most one chunk more than today; past it the repeated gap is fetched ahead, the chunks it will
 * ask for and not the ones between: at most 4 waits and 32 chunks too many. */
static void strided(unsigned k,const unsigned long*t){
 fresh(1u<<20);
 for(unsigned i=0;i<256;i++)do_read(0,(uint64_t)i*k*CS,CS);
 int ok=k<=9?demand<=t[1]+1&&fetched>=256&&fetched<=t[0]:demand<=4&&fetched>=256&&fetched<=288;
 char name[64],want[64];snprintf(name,sizeof(name),"strided 128 KiB, every %u chunks",k);
 snprintf(want,sizeof(want),"today %lu, %lu demand",t[0],t[1]);
 verdict(name,256,ok,want);
}
/* Two readers striding through one descriptor in turn: each meets its own gap. */
static void two_strided(void){
 fresh(1u<<20);
 for(unsigned i=0;i<256;i++)for(unsigned s=0;s<2;s++)do_read(0,(s*65536+(uint64_t)i*12)*CS,CS);
 verdict("2 strided readers in turn, 1 descriptor",512,demand<=8&&fetched<=576,"today 6154, 2 demand");
}
/* A step that is not a whole number of chunks: the chunk or two each predicted read covers. */
static void byte_stride(const char*name,size_t len,uint64_t step,unsigned reads,unsigned long waits,unsigned long most){
 fresh(1u<<20);
 for(unsigned i=0;i<reads;i++)do_read(0,i*step,len);
 char want[64];snprintf(want,sizeof(want),"at most %lu demand, %lu chunk fetches",waits,most);
 verdict(name,reads,demand<=waits&&fetched<=most,want);
}
/* A stride's chunks have no mapping until it is pulled: the read-ahead pulls it. */
static void strided_unmapped(void){
 fresh(1u<<20);unmapped=1;memset(known,0,sizeof(known));
 for(unsigned i=0;i<256;i++)do_read(0,(uint64_t)i*40*CS,CS);
 unmapped=0;
 verdict("stride of 40 chunks, mappings not local",256,demand<=5&&fetched<=288,"at most 5 demand: the first positions are not mapped yet");
}
/* The same split in a sequential 1 MiB reader must keep its read-ahead. */
static void split_stream(void){
 fresh(1u<<20);
 for(unsigned i=0;i<64;i++){uint64_t o=(uint64_t)i*8*CS;do_read(0,o,8*CS-16);do_read(0,o+8*CS-16,16);}
 verdict("sequential 1 MiB as two READs",128,fetched>=512&&fetched<=528&&demand<=136,"at most 136 demand");
}
/* EFS_K401_TABLE: one line of counts per pattern, for comparing forms (scripts/evidence/k401/forms.py); no verdict. */
static void row(const char*name){printf("%s %lu %lu\n",name,fetched,demand);}
static void table(void){
 static const unsigned k[3]={9,12,20},n[5]={4,5,6,8,9};char name[32];
 for(int i=0;i<3;i++){fresh(1u<<20);for(unsigned r=0;r<256;r++)do_read(0,(uint64_t)r*k[i]*CS,CS);
  snprintf(name,sizeof(name),"stride-%u",k[i]);row(name);}
 for(int i=0;i<5;i++){fresh(1u<<20);for(unsigned r=0;r<64;r++)for(unsigned s=0;s<n[i];s++)do_read(0,(s*1024+r)*(uint64_t)CS,CS);
  snprintf(name,sizeof(name),"streams-%u",n[i]);row(name);}
 fresh(1u<<20);for(unsigned r=0;r<64;r++)for(unsigned s=0;s<9;s++)do_read(0,(s*1024+s*s*7+r)*(uint64_t)CS,CS);
 row("streams-9-uneven");
 fresh(1u<<20);for(unsigned r=0;r<256;r++)for(unsigned s=0;s<2;s++)do_read(0,(s*65536+(uint64_t)r*12)*CS,CS);
 row("two-stride-12");
 fresh(1u<<20);for(unsigned r=0;r<4;r++)do_read(0,(500000+r*10007)*(uint64_t)CS,CS);
 for(unsigned r=0;r<64;r++)for(unsigned s=0;s<2;s++)do_read(0,(s*1024+1+r)*(uint64_t)CS,CS);
 row("2-streams-after-4-random");
 fresh(1u<<20);for(unsigned r=0;r<16;r++)do_read(0,(400000+r*r*1009)*(uint64_t)CS,CS);
 for(unsigned r=0;r<64;r++)for(unsigned s=0;s<2;s++)do_read(0,(s*1024+1+r)*(uint64_t)CS,CS);
 row("2-streams-after-16-random");
 rng=401;random_reads("#",8192,CS,1,0);row("random-128k");
 rng=401;random_reads("#",8192,8*CS,1,0);row("random-1m");
}
/* An earlier window has queued its fetch but the worker has yet to start.
 * Refusal, allocation failure, expiry and completion must all allow retry. */
static void queued_data(void){
 fresh(1);bodies=0;
 no_job=1;prefetch_ahead(100,0,CS,0,0);no_job=0;
 no_body=1;prefetch_ahead(100,0,CS,0,0);no_body=0;
 refuse_data=1;prefetch_ahead(100,0,CS,0,0);refuse_data=0;
 defer_data=1;prefetch_ahead(100,0,CS,0,0);defer_data=0;
 assert(held_data && bodies==3);
 prefetch_ahead(100,0,CS,0,0);
 assert(!fetched && bodies==3);
 /* Inode 3169 hashes to the same slot. Its fetch must not clear 100's mark. */
 prefetch_ahead(3169,0,CS,0,0);assert(fetched==1 && bodies==4);
 cached[0]=0;prefetch_ahead(100,0,CS,0,0);assert(fetched==1 && bodies==4);
 expired=1;get_job_run(held_data);expired=0;
 assert(held_data->rc==EFS_ERR_BUSY);
 free(held_data->chunk);free(held_data);held_data=NULL;
 prefetch_ahead(100,0,CS,0,0);
 cached[0]=0;prefetch_ahead(100,0,CS,0,0);
 assert(fetched==3 && bodies==6);
}
/* A short straddle takes both slices under the snapshot, or restarts
 * the whole batch. The model worker supplies zeros on the slow path. */
static void straddle(void){
 const uint32_t off=2*47008, len=47008;
 fresh(2);cached[0]=cached[1]=1;copies=allocations=0;flap=1;
 do_read(0,off,len);
 assert(!flap&&copies==4&&!allocations);
 for(uint32_t k=0;k<len;k++)
  assert((uint8_t)buf[k]==(uint8_t)((off+k)/CS+(off+k)%CS));
 int *guards[]={&dirty,&putting,&spans,&pull_first};
 for(unsigned n=0;n<sizeof(guards)/sizeof(*guards);n++){
  *guards[n]=1;copies=allocations=0;do_read(0,off,len);
  assert(copies==(unsigned)(spans||pull_first)&&allocations==2);*guards[n]=0;
 }
 spans=published=1;copies=allocations=0;do_read(0,off,len);
 assert(copies==2&&!allocations);spans=published=0;
 cached[1]=0;copies=allocations=0;
 do_read(0,off,len);
 assert(copies==1&&allocations==2);
 for(uint32_t k=0;k<len;k++)assert(!buf[k]);
}
int main(void){
 pthread_mutex_init(&g_client.idx_mu,NULL);
 if(getenv("EFS_K401_TABLE")){table();return 0;}
 queued_data();
 straddle();
 random_reads("random 128 KiB, aligned, 1 GiB file",8192,CS,1,0);
 random_reads("random 128 KiB, aligned, 128 GiB file",1u<<20,CS,1,0);
 random_reads("random 128 KiB, unaligned, 128 GiB file",1u<<20,CS,0,0);
 random_reads("random 1 MiB, aligned, 1 GiB file",8192,8*CS,1,0);
 random_reads("random 1 MiB as two READs, 1 GiB file",8192,8*CS,1,1);
 flapping=1;random_reads("random 1 MiB, the map moves once a read",8192,8*CS,1,0);flapping=0;
 shared=1;
 random_reads("shared file, random 128 KiB, 128 GiB file",1u<<20,CS,1,0);
 {static const unsigned long t[2]={256,4};sequential("shared file, sequential 128 KiB",CS,1,256,0,0,SAME,t);}
 {static const unsigned long t[2]={128,128};sequential("shared file, sequential 64 KiB",CS/2,1,256,0,0,SAME,t);}
 shared=0;
 mixed();after_finished();split_stream();
 {static const unsigned long t[4][2]={{527,1},{1037,1},{2057,1},{3077,1}};static const unsigned k[4]={2,4,8,12};
  for(int i=0;i<4;i++)strided(k[i],t[i]);
  {static const unsigned long t20[2]={4352,256};strided(20,t20);}}
 two_strided();strided_unmapped();after_random();nine_uneven();
 stride_slow_leader();stride_unanswered();stride_no_job();ahead_asks(1);ahead_asks(64);ahead_asks(128);ahead_asks(256);ahead_asks(1024);ahead_asks(2048);ahead_asks(4096);
 ahead_one_group();ahead_busy();ahead_done();ahead_dropped();
 stride_past_end();stride_then_other_file();
 limit_row("256 KiB every 24 chunks",2*CS,24*CS,0,0,128,128);
 byte_stride("128 KiB every 12 chunks and a half",CS,12*CS+CS/2,256,8,448);
 byte_stride("64 KiB every 96 KiB, under one chunk",CS/2,3*CS/4,256,8,256);
 limit_row("backwards, every 12 chunks",CS,-12*(int64_t)CS,800*(uint64_t)CS,0,64,64);
 limit_row("shared file, every 12 chunks",CS,12*CS,0,1,64,64);
 slow_stream(48,1);
 /* devel: 640 and 8. The one-time excess of 70 is the price of the stride test (as for 4 and 5 streams). */
 streams_row("128 KiB, 8 streams, 1 descriptor",8,64,640+70,22);
 streams_row("128 KiB, 8 streams, 1 descriptor, long",8,512,4224+70,22);
 /* LOSS, not paid once: with more streams than cursors a fifth of the reads wait; devel (4752 and 9) reads ahead on
  * every read, which costs random reads 4,798 chunks where 392 are needed. */
 streams_row("128 KiB, 9 streams, 1 descriptor (LOSS)",9,512,4801,1032);
 /* {total, demand} today, on one worker and on a new worker per read(). The 64 KiB and 4 KiB rows with a new
  * worker have no read-ahead today (the second half of K401); a change may give it to them. */
 static const unsigned long today[2][14][2]={
  {{272,1},{272,3},{528,128},{272,1},{144,1},{32,1},{288,2},{128,128},{1536,32},{3120,65},{6144,128},{288,2},{320,4},{400,5}},
  {{272,1},{272,3},{528,128},{272,1},{128,128},{16,16},{288,2},{128,128},{1536,32},{3120,65},{6144,128},{288,2},{320,4},{400,5}}};
 for(roam=0;roam<2;roam++){
  printf("-- sequential, %s\n",roam?"each read() on a new worker":"all reads on one worker");
  sequential("128 KiB",CS,1,256,0,0,SAME,today[roam][0]);
  sequential("128 KiB, shuffled within 8",CS,1,256,0,0,SHUFFLED,today[roam][1]);
  sequential("1 MiB, shuffled within 8",8*CS,1,64,0,0,SHUFFLED,today[roam][2]);
  sequential("128 KiB from mid-file",CS,1,256,512*(uint64_t)CS,0,SAME,today[roam][3]);
  sequential("64 KiB",CS/2,1,256,0,0,SAME,today[roam][4]);
  sequential("4 KiB",4096,1,512,0,0,SAME,today[roam][5]);
  sequential("128 KiB, 2 streams, 2 descriptors",CS,2,128,0,0,SAME,today[roam][6]);
  sequential("64 KiB, 2 streams, 2 descriptors",CS/2,2,128,0,0,SAME,today[roam][7]);
  sequential("128 KiB, 32 streams, 32 descriptors",CS,32,32,0,0,SAME,today[roam][8]);
  sequential("128 KiB, 65 streams, 65 descriptors",CS,65,32,0,0,SAME,today[roam][9]);
  sequential("128 KiB, 128 streams, 128 descriptors",CS,128,32,0,0,SAME,today[roam][10]);
  sequential("128 KiB, 2 streams, 1 descriptor",CS,2,128,0,1,SAME,today[roam][11]);
  sequential("128 KiB, 4 streams, 1 descriptor",CS,4,64,0,1,ONCE4,today[roam][12]);
  sequential("128 KiB, 5 streams, 1 descriptor",CS,5,64,0,1,ONCE5,today[roam][13]);
  {static const unsigned long t[2]={2640,5};sequential("128 KiB, 5 streams, 1 descriptor, long",CS,5,512,0,1,ONCE5,t);}
 }
#ifdef PER_OPEN
 one_open_four_threads();
#endif
 printf("K401 prefetch: %s\n",bad?"FAIL":"PASS");
 return bad;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k401-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wextra', '-Wno-unused-variable',
                    '-Wno-unused-function', '-Werror', *cflags(), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), str(root / 'src/common/metrics.c'), '-o', str(p.with_suffix(''))], check=True)
    raise SystemExit(subprocess.run(run_under() + [str(p.with_suffix(''))], timeout=60).returncode)
