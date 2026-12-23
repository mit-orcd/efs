#!/usr/bin/env python3
"""K401: a random reader fetches the chunks its read() needs; a sequential reader keeps its fetch count and may
wait for at most one chunk more per stream (rows without read-ahead today may gain it). Compiles
the production read paths and prefetch functions of read.c against a model: one file, every chunk mapped, a read
cache that never evicts, fetches that finish at once. One chunk fetch is k fragment GETs (2 at 2+1); a demand
fetch is one a read() waits for. EFS_K401_SOURCE selects another read.c."""
import os
from pathlib import Path
import subprocess
import tempfile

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
state = read[read.index('static __thread efs_ino_t t_seq_ino;'):read.index('/* End of the mapping refresh')]
body = (ahead + fn('static void maybe_prefetch(') + state + fn('static uint32_t refresh_end(') +
        fn('static int read_round_check(') + refs + fn('static int client_read_run(') +
        read[read.index('static int shared_maps('):read.index('#define READ_SNAPSHOT_ROUNDS')] + wrap +
        fn('int efs_client_read_open('))

code = r'''
#include "efs/metrics.h"
#include "client_internal.h"
#include "efs/write_extent.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CS 131072u
struct efs_client g_client;
int efs_chunk_size_valid(uint32_t cs){return cs==CS;}
static uint32_t data_chunk_size(void){return CS;}
static uint64_t file_size;
static unsigned char cached[1u<<20];   /* by chunk */
static unsigned long fetched,demand;
static uint8_t zero[CS];
int efs_client_rpc_past_deadline(void){return 0;}
void efs_client_lock_dir(efs_ino_t i){(void)i;}
void efs_client_unlock_dir(efs_ino_t i){(void)i;}
void efs_client_stage_touch(efs_ino_t i){(void)i;}
int efs_client_stage_is_open(efs_ino_t i){(void)i;return 0;}
int efs_export_get_inode(struct efs_export*e,efs_ino_t i,struct efs_inode*r){(void)e;memset(r,0,sizeof(*r));r->ino=i;r->size=file_size;return EFS_OK;}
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
int efs_client_map_snapshot_same(efs_ino_t i,uint32_t a,uint32_t b,const uint64_t*k){(void)i;(void)a;(void)b;(void)k;return 1;}
int efs_export_get_chunk(struct efs_export*e,efs_ino_t i,uint32_t ci,struct efs_chunk_entry*r){(void)e;
 if(r){memset(r,0,sizeof(*r));r->ino=i;r->chunk_index=ci;r->generation=1;r->read_view.count=1;}return EFS_OK;}
int efs_client_pull_chunks_range(efs_ino_t i,uint32_t a,uint32_t b){(void)i;(void)a;(void)b;return EFS_OK;}
int efs_client_pull_layout_miss(efs_ino_t i,uint32_t a,uint32_t b){(void)i;(void)a;(void)b;return EFS_OK;}
int efs_client_ino_has_unpublished_data(efs_ino_t i){(void)i;return 0;}
int efs_dcache_has(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
int efs_dcache_copy(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;return -1;}
int efs_dcache_copy_unpub(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;return -1;}
int efs_dcache_copy_kept(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;return -1;}
int efs_dcache_put_win_wait(efs_ino_t i,uint32_t cs,uint64_t o,uint64_t n){(void)i;(void)cs;(void)o;(void)n;return 0;}
int efs_rdcache_copy(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)o;if(!cached[c])return -1;memset(p,0,n);return 0;}
static int rdcache_hit(efs_ino_t i,uint32_t c){(void)i;return cached[c];}
static int rdcache_ready(efs_ino_t i,uint32_t c,uint32_t n){(void)i;(void)n;return cached[c];}
void*efs_rdcache_pin(efs_ino_t i,uint32_t c,uint32_t n,const uint8_t**p){(void)i;(void)n;*p=zero;return cached[c]?zero:NULL;}
void efs_rdcache_unpin(void*p){(void)p;}
static uint8_t*rdcache_steal_body(uint32_t n){(void)n;return NULL;}
void*efs_buf_alloc_prefetch(uint32_t n){return malloc(n);}
static void*demand_read_alloc(uint32_t n){return malloc(n);}
void efs_buf_free(void*p,uint32_t n){(void)n;free(p);}
__thread efs_ino_t efs_client_strict_ino;
int efs_pack_ref_decode(const uint8_t *p,size_t n,struct efs_pack_ref *r){(void)p;(void)n;(void)r;abort();}
int efs_client_rpc_getchunks_fileid(efs_export_id_t e,efs_ino_t i,uint64_t g,uint32_t f,struct efs_chunk_rec*r,
                                    uint32_t*c,uint64_t*v){(void)e;(void)i;(void)g;(void)f;(void)r;(void)c;(void)v;abort();}
''' + job + r'''
static int fetch_mapping(efs_ino_t i,uint32_t c,uint8_t*p,uint32_t n,const struct efs_chunk_entry*m,int pub)
{(void)i;(void)c;(void)p;(void)n;(void)m;(void)pub;abort();}
static int take(uint32_t ci){if(cached[ci])return 0;cached[ci]=1;fetched++;return 1;}
static int get_pool_try_submit(struct chunk_get_job*j){take(j->ci);free(j->chunk);free(j);return 0;}
static void get_pool_run(struct chunk_get_job*j,uint32_t n){for(uint32_t i=0;i<n;i++){assert(!j[i].attr);demand+=take(j[i].ci);memset(j[i].chunk,0,CS);j[i].rc=EFS_OK;}}
''' + body + r'''
static char buf[4*CS];
struct one{uint64_t off;size_t len;};
/* What ll_read does: zero-copy first, the copying read when that answers 0. */
static void*one_read(void*p){
 struct one*r=p;struct efs_read_ref refs[8];size_t got=0;
 int n=efs_client_read_refs(100,r->off,r->len,refs,8);
 assert(n>=0);
 if(n){for(int i=0;i<n;i++)efs_rdcache_unpin(refs[i].pin);return NULL;}
 assert(!efs_client_read_open(100,r->off,r->len,buf,&got)&&got==r->len);
 return NULL;
}
static int roam; /* every read() on a new worker thread, so no thread-local state carries over */
static void do_read(uint64_t off,size_t len){
 struct one r={off,len};pthread_t t;
 if(!roam){one_read(&r);return;}
 assert(!pthread_create(&t,NULL,one_read,&r)&&!pthread_join(t,NULL));
}
static void fresh(uint32_t chunks){memset(cached,0,sizeof(cached));fetched=demand=0;file_size=(uint64_t)chunks*CS;}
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
static void random_reads(const char*name,uint32_t chunks,int aligned){
 static unsigned char seen[1u<<20];memset(seen,0,sizeof(seen));fresh(chunks);
 unsigned long need=0;
 for(int i=0;i<400;i++){
  uint64_t off=aligned?rnd(chunks-1)*CS:rnd((uint64_t)(chunks-2)*(CS/4096))*4096+512;
  need+=touched(off,CS,seen);do_read(off,CS);
 }
 char want[64];snprintf(want,sizeof(want),"needs %lu, at most %lu",need,need+need/4);
 verdict(name,400,fetched>=need&&fetched<=need+need/4,want);
}
/* Sequential streams, interleaved. mix: request i arrives as i^mix, as parallel FUSE requests may. t is today's
 * {chunk fetches, demand}. A stream may wait for at most one chunk more than today (its first mid-file read).
 * ahead: it has read-ahead today, so its total must not move; else it may gain up to one window per stream. */
static void sequential(const char*name,size_t len,unsigned streams,unsigned reads,uint64_t start,unsigned mix,
                       const unsigned long*t){
 fresh(1u<<20);
 for(unsigned i=0;i<reads;i++)
  for(unsigned s=0;s<streams;s++)
   do_read(start+(uint64_t)s*1024*CS+(uint64_t)(i^mix)*len,len);
 unsigned long need=(reads*len+CS-1)/CS*streams;
 int ahead=t[0]>need;
 char want[64];snprintf(want,sizeof(want),"today %lu, %lu demand",t[0],t[1]);
 verdict(name,reads*streams,demand<=t[1]+streams&&(ahead?fetched==t[0]:fetched>=need&&fetched<=need+16*streams),want);
}
int main(void){
 pthread_mutex_init(&g_client.idx_mu,NULL);
 random_reads("random 128 KiB, aligned, 1 GiB file",8192,1);
 random_reads("random 128 KiB, aligned, 128 GiB file",1u<<20,1);
 random_reads("random 128 KiB, unaligned, 128 GiB file",1u<<20,0);
 /* {total, demand} today, on one worker and on a new worker per read(). The 64 KiB and 4 KiB rows with a new
  * worker have no read-ahead today (the second half of K401); a change may give it to them. The 65 and 128
  * stream rows are there to catch a stream table that is too small. */
 static const unsigned long today[2][11][2]={
  {{272,1},{272,2},{272,8},{288,2},{272,1},{144,1},{128,128},{32,1},{1536,32},{3120,65},{6144,128}},
  {{272,1},{272,2},{272,8},{288,2},{272,1},{128,128},{128,128},{16,16},{1536,32},{3120,65},{6144,128}}};
 for(roam=0;roam<2;roam++){
  const unsigned long(*t)[2]=today[roam];
  printf("-- sequential, %s\n",roam?"each read() on a new worker":"all reads on one worker");
  sequential("128 KiB",CS,1,256,0,0,t[0]);
  sequential("128 KiB, pairs swapped",CS,1,256,0,1,t[1]);
  sequential("128 KiB, groups of 8 reversed",CS,1,256,0,7,t[2]);
  sequential("128 KiB, two streams",CS,2,128,0,0,t[3]);
  sequential("128 KiB from mid-file",CS,1,256,512*(uint64_t)CS,0,t[4]);
  sequential("64 KiB",CS/2,1,256,0,0,t[5]);
  sequential("64 KiB, two streams",CS/2,2,128,0,0,t[6]);
  sequential("4 KiB",4096,1,512,0,0,t[7]);
  sequential("128 KiB, 32 streams",CS,32,32,0,0,t[8]);
  sequential("128 KiB, 65 streams",CS,65,32,0,0,t[9]);
  sequential("128 KiB, 128 streams",CS,128,32,0,0,t[10]);
 }
 printf("K401 prefetch: %s\n",bad?"FAIL":"PASS");
 return bad;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k401-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wextra', '-Wno-unused-variable',
                    '-Wno-unused-function', '-Werror', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), str(root / 'src/common/metrics.c'), '-o', str(p.with_suffix(''))], check=True)
    raise SystemExit(subprocess.run([str(p.with_suffix(''))], timeout=60).returncode)
