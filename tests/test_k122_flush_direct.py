#!/usr/bin/env python3
"""K122 post-fix: a whole-range fallback never publishes ahead of the old flush.

Execute production flush detachment, cache/FUSE routing and the chunk worker
with a deterministic second-chunk allocation refusal while an old snapshot and
its put window are still pending. The U1 fix removed the unordered direct
fragment bypass: the accepted chunk goes through the ordinary cache owner as a
new snapshot with a byte order above the old one, the refused chunk reports an
error through the writeback path, and nothing reaches fragment transport or
publication. Before the fix the worker PUT both replacement chunks directly with
byte order 0 while the old window was open (the K122 overlap). Mounted proof:
tests/test_u1_flush_direct_mounted.py; ownership details: test_u1_owned_write.py.
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
override=os.environ.get('K122_FLUSH_DIRECT_SOURCE')  # qualify_local substitutes src/client/write.c for mutants
def fn(path,name):
    s=(Path(override) if override and path=='src/client/write.c' else root/path).read_text()
    m=re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,name
    return s[m.start():s.index('\n}',m.end())+2]
write=(Path(override) if override else root/'src/client/write.c').read_text()
a=write.index('struct dcache_ent {')
entry=write[a:write.index('\n};',a)+3]
a=write.index('struct chunk_put_job {')
job=write[a:write.index('\n};',a)+3]
code=r'''
#include "efs/protocol.h"
#include "efs/write_extent.h"
#include "efs/metadata.h"
#include "efs/writer_state.h"
#include "efs/wb_recovery.h"
#include "efs/put_ticket.h"
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
void efs_buf_pressure_unlock(pthread_mutex_t *m){pthread_mutex_unlock(m);}
#include <stdio.h>
#define CS (128*1024)
#define DCACHE_NR 32
#define DTRACE(...) ((void)0)
''' + entry + r'''
static struct {struct dcache_ent e[1];} g_dcache;
static pthread_mutex_t cache_mu=PTHREAD_MUTEX_INITIALIZER, cache_io=PTHREAD_MUTEX_INITIALIZER;
static int patch_calls, enqueues, windows;
static uint8_t *old_snapshot;
static uint32_t dcache_slot(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
static pthread_mutex_t *dcache_mu(uint32_t s){(void)s;return &cache_mu;}
static pthread_mutex_t *dcache_io_mu(uint32_t s){(void)s;return &cache_io;}
static struct dcache_ent *dcache_find(uint32_t s,efs_ino_t i,uint32_t c){(void)s;(void)i;(void)c;return &g_dcache.e[0];}
static uint64_t dcache_seq_next(struct dcache_ent *e){return ++e->snap_seq;}
static void dcache_dirty_unlink(struct dcache_ent *e,uint32_t s){(void)s;e->on_dirty=0;}
static void dcache_note_dirty_bytes(int64_t n){(void)n;}
static void dcache_snapshot_done(efs_ino_t i,uint32_t c){(void)i;(void)c;}
static void dcache_set_dirty(struct dcache_ent *e,uint32_t s){(void)s;e->dirty=1;}
static int put_win_open(efs_ino_t i){assert(i==7);windows++;return 0;}
static void put_win_close(efs_ino_t i){assert(i==7);windows--;}
static void report_idle_ask(efs_ino_t i){(void)i;}
void *efs_buf_alloc(uint32_t n){return malloc(n);}
void *efs_buf_alloc_result(uint32_t n,int *rc){void *p=efs_buf_alloc(n);*rc=p?EFS_OK:EFS_ERR_NOMEM;return p;}
void efs_buf_free(void *p,uint32_t n){(void)n;free(p);}
static int dcache_fetch_merge_base(efs_ino_t i,uint32_t c,uint8_t *b,uint32_t n,struct efs_chunk_entry *o,int *h){(void)i;(void)c;(void)b;(void)n;(void)o;(void)h;assert(0);return EFS_ERR_IO;}
static int dcache_cut_at_lost(struct dcache_ent *e,uint32_t s){(void)e;(void)s;return 1;} /* no byte given up: test_put_window_callers.py */
static void span_of(efs_ino_t i,uint32_t c,uint64_t g,uint8_t nr,const uint32_t *o,const uint32_t *n,uint32_t cs,uint32_t *off,uint32_t *len){(void)i;(void)c;(void)g;(void)nr;(void)o;(void)n;(void)cs;(void)off;(void)len;assert(0);}
''' + fn('src/client/write.c','dcache_full_overwrite') + '\n' + fn('src/client/write.c','dcache_steal_dirty_budgeted') + r'''
static unsigned char cached[CS];
static uint32_t data_chunk_size(void){return CS;}
static int dcache_store_full_chunk(efs_ino_t ino,uint32_t ci,const uint8_t *p,uint32_t n){
 assert(ino==7 && n==CS);patch_calls++;
 if(ci==1)return -1; /* the second chunk cannot allocate; first already accepted */
 assert(ci==0);memcpy(cached,p,n);g_dcache.e[0].dirty=1;g_dcache.e[0].len=n;return 0;
}
static int dcache_patch(efs_ino_t i,uint32_t c,uint32_t o,const uint8_t *p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;assert(0);return -1;}
static int dcache_load_and_patch(efs_ino_t i,uint32_t c,uint32_t o,const uint8_t *p,uint32_t n,uint32_t cs){(void)i;(void)c;(void)o;(void)p;(void)n;(void)cs;assert(0);return -1;}
static void dcache_note_size(efs_ino_t i,uint64_t n){assert(i==7 && n==CS);}
''' + fn('src/client/write.c','dcache_try_patch_run') + r'''
static int efs_dcache_try_patch(efs_ino_t i,uint64_t o,uint32_t n,const uint8_t *p){return dcache_try_patch_run(i,o,n,p);}
static int efs_dcache_try_patch_sparse(efs_ino_t i,uint64_t o,uint32_t n,const uint8_t *p){(void)i;(void)o;(void)n;(void)p;assert(0);return -1;}
static void efs_dcache_maybe_reclaim(void){assert(0);}
static void efs_client_stage_unpin(efs_ino_t i){(void)i;assert(0);}
static pthread_mutex_t unused_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t *append_mu(efs_ino_t i){(void)i;assert(0);return &unused_mu;}
static char *bounce_alloc(size_t n,size_t *cap){*cap=n;return malloc(n);}
static int efs_wb_sync_ino(efs_ino_t i){(void)i;assert(0);return 0;}
static void efs_fuse_log_err(const char *a,int r,efs_ino_t i,uint64_t o,size_t n,const char *p){(void)a;(void)r;(void)i;(void)o;(void)n;(void)p;assert(0);}
static int fuse_stat_errno(int rc){return rc;}
static __attribute__((unused)) uint32_t data_frag_size(void){return CS/2;}
static __attribute__((unused)) int direct_puts;
static __attribute__((unused)) __thread uint64_t efs_put_snap_order;
static __attribute__((unused)) struct {struct efs_node nodes[3];uint32_t node_count;} g_client;
static __attribute__((unused)) int efs_bytes_are_zero(const void *p,size_t n){assert(p && n==CS);return 0;}
static __attribute__((unused)) void efs_hash_zero_fragment_len(size_t n,uint8_t *o){(void)n;(void)o;assert(0);}
static __attribute__((unused)) void efs_place_fragments(const struct efs_node *n,uint32_t count,efs_ino_t i,uint32_t ci,efs_node_id_t *out){(void)n;(void)count;(void)i;(void)ci;for(int k=0;k<3;k++)out[k]=k+1;}
static __attribute__((unused)) void hash_write_fragments(const uint8_t **p,uint32_t f,uint32_t cs,int z,uint64_t start,uint64_t lo,uint64_t hi,uint8_t out[3][EFS_HASH_SIZE]){(void)p;(void)f;(void)cs;(void)z;(void)start;(void)lo;(void)hi;memset(out,0,3*EFS_HASH_SIZE);}
static __attribute__((unused)) void efs_rdcache_invalidate(efs_ino_t i,uint32_t c){(void)i;(void)c;}
static __attribute__((unused)) int efs_client_put_admit(efs_ino_t i,uint32_t c,efs_node_id_t *n,const uint8_t ck[3][EFS_HASH_SIZE],uint32_t f,uint32_t o,uint32_t l,struct efs_put_ticket *t){(void)i;(void)c;(void)n;(void)ck;(void)f;(void)o;(void)l;(void)t;assert(0);return EFS_ERR_IO;}
static __attribute__((unused)) int efs_client_put_fragments_parallel(efs_ino_t i,uint32_t c,efs_node_id_t *n,const uint8_t **p,uint32_t f,uint8_t ck[3][EFS_HASH_SIZE],uint32_t o,uint32_t l,struct efs_put_ticket *t){
 (void)n;(void)ck;assert(i==7 && c<2 && f==CS/2 && !o && !l);
 assert(windows==1 && old_snapshot[0]=='A' && cached[0]=='B');
 assert(!"K122: direct PUT reached fragment transport beside an older flush");
 assert(p[0][0]==(c?'C':'B') && p[1][0]==(c?'C':'B'));direct_puts++;t->object=100+c;return EFS_OK;
}
static __attribute__((unused)) int dcache_store(efs_ino_t i,uint32_t c,const uint8_t *p,uint32_t n){(void)i;(void)c;(void)p;(void)n;assert(0);return -1;}
static __attribute__((unused)) void frag_ptrs(uint8_t *b,uint32_t n,uint8_t **p){(void)b;(void)n;(void)p;assert(0);}
static __attribute__((unused)) int assemble_write_chunk(efs_ino_t i,uint64_t old,uint64_t off,const char *p,uint64_t start,uint64_t lo,uint64_t hi,uint32_t n,uint8_t *out,int *z){(void)i;(void)old;(void)off;(void)p;(void)start;(void)lo;(void)hi;(void)n;(void)out;(void)z;assert(0);return EFS_ERR_IO;}

int efs_encode_chunk(const uint8_t *p,size_t n,size_t cs,uint8_t *out[EFS_NUM_FRAGMENTS]){assert(p && n==CS && cs==CS);memset(out[2],0,CS/2);return EFS_OK;}
static int puts_done;static uint64_t old_seq;
/* Only the wave 105 worker (baseline mutant, K122_FLUSH_DIRECT_SOURCE/U1_WORKER_SOURCE) calls this; the branch has no efs_dcache_drop. */
static __attribute__((unused)) void efs_dcache_drop(efs_ino_t i,uint32_t c){assert(i==7 && c<2 && windows==1 && old_snapshot[0]=='A');}
static int lost;static __attribute__((unused)) void wb_error_record_lost(efs_ino_t i){assert(i==7);lost++;}
static void efs_buf_drain_enter(void){}
static void efs_buf_drain_leave(void){}
''' + fn('src/client/write.c','dcache_steal_dirty') + r'''
static __attribute__((unused)) void keep_unused(void);
static int dcache_put_now(efs_ino_t i,uint32_t c,const uint8_t *p,uint32_t n,uint64_t bg,uint64_t seq,uint32_t end,uint32_t off,uint32_t len,const struct efs_chunk_entry *obs){
 (void)bg;(void)off;(void)len;(void)obs;assert(end==CS);
 /* the replacement chunk enters through the cache owner: a new snapshot with a byte order above the old one, old window still open */
 assert(i==7 && c==0 && n==CS && p[0]=='B' && windows==2 && old_snapshot[0]=='A' && seq>old_seq);
 puts_done++;return EFS_OK;
}
''' + job + '\n' + r'''
static int dcache_flush_complete(struct chunk_put_job *job,uint8_t **copy,uint32_t len){
 int rc=job->rc;efs_buf_free(*copy,len);*copy=NULL;put_win_close(job->ino);return rc;
}
''' + fn('src/client/write.c','chunk_put_worker') + r'''
static __attribute__((unused)) void keep_unused(void){(void)dcache_steal_dirty;(void)dcache_flush_complete;(void)dcache_snapshot_done;}
static int efs_wb_enqueue_owned(efs_ino_t i,uint64_t off,size_t n,char *p,char *base,size_t cap){
 assert(i==7 && off==0 && n==2*CS && cap==n && !base);
 assert(windows==1 && old_snapshot[0]=='A' && patch_calls==2); /* no wait/drain before overlapping fallback */
 assert(p[0]=='B' && p[CS]=='C');enqueues++;
 for(uint32_t ci=0;ci<2;ci++){struct chunk_put_job j={.ino=i,.ci=ci,.offset=off,.buf=p,.end=off+n};
  chunk_put_worker(&j);
  if(ci==0)assert(j.rc==EFS_OK && j.deferred && puts_done==1);
  else assert(j.rc==EFS_ERR_IO && puts_done==1 && windows==1 && lost==1);} /* refusal is an error, never a direct PUT */
 assert(patch_calls==4 && windows==1 && old_snapshot[0]=='A');free(p);return 0;
}
''' + fn('src/client/efs_fuse/write.c','efs_fuse_write_store') + r'''
int main(void){char *p=malloc(2*CS);assert(p);memset(p,'B',CS);memset(p+CS,'C',CS);
 memset(cached,'A',CS);g_dcache.e[0]=(struct dcache_ent){.ino=7,.ci=0,.data=cached,.len=CS,.dirty=1,.have_base=1,.base_gen=EFS_CHUNK_BASE_UNCOND,.wend=CS};
 uint32_t n,end,off,len;uint64_t bg,seq;struct efs_chunk_entry obs;int have;
 assert(dcache_steal_dirty_budgeted(7,0,&old_snapshot,&n,&bg,&seq,&end,&off,&len,&obs,&have)==1);
 old_seq=seq;
 assert(n==CS && old_snapshot[0]=='A' && windows==1 && !g_dcache.e[0].dirty);
 assert(!pthread_mutex_trylock(&cache_mu));pthread_mutex_unlock(&cache_mu);
 assert(!pthread_mutex_trylock(&cache_io));pthread_mutex_unlock(&cache_io);
 assert(efs_fuse_write_store("/f",p,2*CS,0,7,0)==2*CS);
 assert(enqueues==1 && puts_done==1 && patch_calls==4 && windows==1 && old_snapshot[0]=='A');free(p);free(old_snapshot);put_win_close(7);assert(!windows);
 puts("K122 FIXED: whole-range fallback enters through the cache owner above the old snapshot; no direct publication");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-k122-direct-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+['-std=gnu11','-Wall','-Wextra','-Werror',
        '-pthread','-I'+str(root/'include'),str(p),str(root/'src/common/common.c'),'-o',str(Path(d)/'test')],check=True)
    subprocess.run(wrap()+[str(Path(d)/'test')],check=True)
