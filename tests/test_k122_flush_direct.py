#!/usr/bin/env python3
"""K122 reachability observation: partial dcache acceptance falls back whole.

Execute both production routing functions with a deterministic second-chunk
allocation failure after the production flush steal detached an older snapshot. This proves
the fallback range overlaps that snapshot; it does not claim daemon content
safety. See the K122 evidence page for the unfixed zero-order apply gap.
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
def fn(path,name):
    s=(root/path).read_text()
    m=re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,name
    return s[m.start():s.index('\n}',m.end())+2]
write=(root/'src/client/write.c').read_text()
a=write.index('struct dcache_ent {')
entry=write[a:write.index('\n};',a)+3]
code=r'''
#include "efs/protocol.h"
#include "efs/write_extent.h"
#include "efs/metadata.h"
#include "efs/writer_state.h"
#include "efs/wb_recovery.h"
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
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
static void dcache_set_dirty(struct dcache_ent *e,uint32_t s){(void)s;e->dirty=1;}
static void put_win_open(efs_ino_t i){assert(i==7);windows++;}
static void put_win_close(efs_ino_t i){assert(i==7);windows--;}
void *efs_buf_alloc(uint32_t n){return malloc(n);}
void efs_buf_free(void *p,uint32_t n){(void)n;free(p);}
static int dcache_fetch_merge_base(efs_ino_t i,uint32_t c,uint8_t *b,uint32_t n,struct efs_chunk_entry *o,int *h){(void)i;(void)c;(void)b;(void)n;(void)o;(void)h;assert(0);return EFS_ERR_IO;}
static void span_of(efs_ino_t i,uint32_t c,uint64_t g,uint8_t nr,const uint32_t *o,const uint32_t *n,uint32_t cs,uint32_t *off,uint32_t *len){(void)i;(void)c;(void)g;(void)nr;(void)o;(void)n;(void)cs;(void)off;(void)len;assert(0);}
''' + fn('src/client/write.c','dcache_full_overwrite') + '\n' + fn('src/client/write.c','dcache_steal_dirty_budgeted') + r'''
static unsigned char cached[CS];
static uint32_t data_chunk_size(void){return CS;}
static int dcache_store_full_chunk(efs_ino_t ino,uint32_t ci,const uint8_t *p,uint32_t n){
 assert(ino==7 && n==CS);patch_calls++;
 if(ci==1)return -1; /* the second chunk cannot allocate; first already accepted */
 assert(ci==0);memcpy(cached,p,n);return 0;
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
static int efs_wb_enqueue_owned(efs_ino_t i,uint64_t off,size_t n,char *p,char *base,size_t cap){
 assert(i==7 && off==0 && n==2*CS && cap==n && !base);
 assert(windows==1 && old_snapshot[0]=='A' && patch_calls==2); /* no wait/drain before overlapping fallback */
 assert(cached[0]=='B' && p[0]=='B' && p[CS]=='C');enqueues++;free(p);return 0;
}
''' + fn('src/client/efs_fuse/write.c','efs_fuse_write_store') + r'''
int main(void){char *p=malloc(2*CS);assert(p);memset(p,'B',CS);memset(p+CS,'C',CS);
 memset(cached,'A',CS);g_dcache.e[0]=(struct dcache_ent){.ino=7,.ci=0,.data=cached,.len=CS,.dirty=1,.have_base=1,.base_gen=EFS_CHUNK_BASE_UNCOND};
 uint32_t n,off,len;uint64_t bg,seq;struct efs_chunk_entry obs;int have;
 assert(dcache_steal_dirty_budgeted(7,0,&old_snapshot,&n,&bg,&seq,&off,&len,&obs,&have)==1);
 assert(n==CS && old_snapshot[0]=='A' && windows==1 && !g_dcache.e[0].dirty);
 assert(!pthread_mutex_trylock(&cache_mu));pthread_mutex_unlock(&cache_mu);
 assert(!pthread_mutex_trylock(&cache_io));pthread_mutex_unlock(&cache_io);
 assert(efs_fuse_write_store("/f",p,2*CS,0,7,0)==2*CS);
 assert(enqueues==1 && patch_calls==2 && windows==1 && old_snapshot[0]=='A');free(p);free(old_snapshot);put_win_close(7);assert(!windows);
 puts("K122 REACHABLE: partial cache acceptance sends whole range direct while old flush is in flight");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-k122-direct-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+['-std=gnu11','-Wall','-Wextra','-Werror',
        '-pthread','-I'+str(root/'include'),str(p),str(root/'src/common/common.c'),'-o',str(Path(d)/'test')],check=True)
    subprocess.run(wrap()+[str(Path(d)/'test')],check=True)
