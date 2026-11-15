#!/usr/bin/env python3
"""K122 reachability observation: partial dcache acceptance falls back whole.

Execute both production routing functions with a deterministic second-chunk
allocation failure while an older flush snapshot is in flight. This proves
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
code=r'''
#include "efs/protocol.h"
#include "efs/write_extent.h"
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <stdio.h>
#define CS (128*1024)
static int patch_calls, enqueues, old_flush_inflight=1;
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
 assert(old_flush_inflight && patch_calls==2); /* no wait/drain before overlapping fallback */
 assert(cached[0]=='B' && p[0]=='B' && p[CS]=='C');enqueues++;free(p);return 0;
}
''' + fn('src/client/efs_fuse/write.c','efs_fuse_write_store') + r'''
int main(void){char *p=malloc(2*CS);assert(p);memset(p,'B',CS);memset(p+CS,'C',CS);
 assert(efs_fuse_write_store("/f",p,2*CS,0,7,0)==2*CS);
 assert(enqueues==1 && patch_calls==2 && old_flush_inflight);free(p);
 puts("K122 REACHABLE: partial cache acceptance sends whole range direct while old flush is in flight");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-k122-direct-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+['-std=gnu11','-Wall','-Wextra','-Werror',
        '-pthread','-I'+str(root/'include'),str(p),str(root/'src/common/common.c'),'-o',str(Path(d)/'test')],check=True)
    subprocess.run(wrap()+[str(Path(d)/'test')],check=True)
