#!/usr/bin/env python3
"""K401: the two things that keep a read-ahead's late image from a reader after another mount's change, each on its own.
Production functions sliced from read.c and ops.c. tests/test_k401_remote.py is the mounted case; it notices only
when both are lost (its inflight-* cells).

  key    every cache lookup of read.c refuses an image whose chunk mapping has moved on (nothing dropped it).
  drop   invalidate_file_layout (ops.c, run at open on a new inode authority) drops every chunk's image (the mapping
         has not moved, so the key would still match).

EFS_K401_SOURCE and EFS_K401_OPS name other copies of read.c and ops.c."""
import os
from pathlib import Path
import subprocess
import tempfile
from sanitize_env import cflags, wrap as run_under

root = Path(__file__).resolve().parents[1]
read = Path(os.environ.get('EFS_K401_SOURCE', root / 'src/client/read.c')).read_text()
ops = Path(os.environ.get('EFS_K401_OPS', root / 'src/client/ops.c')).read_text()


def fn(src, head):
    a = src.index('\n' + head) + 1
    while src.find(';', a) < src.find('{', a):  # a forward declaration
        a = src.index('\n' + head, a) + 1
    return src[a:src.index('\n}\n', a) + 3]


body = read[read.index('#define RDCACHE_SLOTS'):read.index('static void rdcache_ensure(void)')]
body += ''.join(fn(read, h) for h in (
    'static void rdcache_ensure(', 'static uint32_t rdcache_slot(', 'static pthread_mutex_t *rdcache_mu(',
    'static struct rdcache_ent *rdcache_find(', 'int efs_rdcache_get(', 'static uint64_t rdcache_reply_key(', 'int efs_rdcache_copy(', 'void *efs_rdcache_pin(',
    'void efs_rdcache_invalidate(', 'static int rdcache_exact(', 'static int rdcache_claim(',
    'static int rdcache_acquire('))
body += fn(ops, 'static void invalidate_file_layout(')

code = r'''
#include "client_internal.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#define CS 131072u
#define OLD 7u
#define NEW 8u
struct efs_client g_client;
static struct efs_chunk_entry row;
static int absent;
int efs_export_get_chunk(struct efs_export *e,efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *out){
 (void)e;(void)ino;(void)ci;*out=row;return absent?EFS_ERR_NOT_FOUND:EFS_OK;
}
static uint64_t key_now = OLD; /* the key of the chunk's mapping as this mount knows it */
static uint64_t rdcache_map_gen(efs_ino_t ino, uint32_t ci){(void)ino;(void)ci;return key_now;}
static uint32_t data_chunk_size(void){return CS;}
static int get_wait_budget(pthread_cond_t *cv, pthread_mutex_t *mu){(void)cv;(void)mu;assert(!"nothing is pending");return 0;}
void efs_buf_pressure_progress(void){}
int efs_dcache_get(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len){(void)ino;(void)ci;(void)dst;(void)len;return -1;} /* nothing dirty */
void efs_client_map_opened(efs_ino_t ino){(void)ino;}
void efs_dcache_drop_if_clean(efs_ino_t ino, uint32_t ci){(void)ino;(void)ci;}
''' + body + r'''
static uint8_t image[CS], dst[CS];
static int bad;
/* The old image of (ino, ci), alone in its bucket. */
static void put(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = rdcache_slot(ino, ci);
    rdcache_ensure();
    memset(g_rdcache.e[s], 0, sizeof(g_rdcache.e[s]));
    g_rdcache.e[s][0] = (struct rdcache_ent){.ino = ino, .ci = ci, .data = image, .len = CS, .gen = OLD, .published = 1};
}
static void want(const char *what, int ok)
{
    if (!ok) { printf("FAIL %s\n", what); bad = 1; }
}
int main(void)
{
    const efs_ino_t ino = 5;
    const uint8_t *data;
    uint64_t published;
    pthread_mutex_init(&g_client.idx_mu,NULL);
    row.ino=ino;row.chunk_index=1;row.generation=OLD;
    row.ndelta=1;row.deltas[0].len=12;
    put(ino,1);
    struct rdcache_ent *entry=&g_rdcache.e[rdcache_slot(ino,1)][0];
    entry->gen=efs_chunk_read_key(&row);
    for(int test=0;test<6;test++){
        entry->pending=test==5;entry->published=test!=1;entry->pins=0;
        row.pull_first=test==2;row.deltas[0].off=test==3;absent=test==4;
        want("published span copy",(!efs_rdcache_copy(ino,1,4,dst,16))==(test==0));
        want("multi-chunk span pin refused",!efs_rdcache_pin(ino,1,CS,0,&data));
        want("single span pin",(efs_rdcache_pin(ino,1,CS,1,&data)!=NULL)==(test==0));
    }
    row.ndelta=0;
    uint64_t old_image=efs_chunk_read_key(&row);
    /* key: under the old key each lookup finds the image (the control), under the new one none does */
    for (key_now = OLD; key_now <= NEW; key_now++) {
        int same = key_now == OLD;row.generation=key_now;
        put(ino, 1); want("key: efs_rdcache_get", (efs_rdcache_get(ino, 1, dst, CS) == 0) == same);
        put(ino, 1); entry->gen=old_image;
        want("key: efs_rdcache_copy", (efs_rdcache_copy(ino, 1, 0, dst, CS) == 0) == same);
        put(ino, 1); entry->gen=old_image;
        want("key: efs_rdcache_pin", (efs_rdcache_pin(ino, 1, CS, 0, &data) != NULL) == same);
        put(ino, 1); want("key: rdcache_exact", (rdcache_exact(ino, 1, key_now, dst, CS) == 1) == same);
        put(ino, 1); want("key: rdcache_claim", (rdcache_claim(ino, 1, key_now) == 0) == same);
        put(ino, 1); want("key: rdcache_acquire", (rdcache_acquire(ino, 1, dst, CS, &published) == 0) == same);
    }
    /* drop: the mapping has not moved; only the drop can turn these lookups away */
    key_now = OLD;
    struct efs_inode rpc = {.ino = ino, .size = 3 * (uint64_t)CS + 1};
    for (uint32_t ci = 0; ci < 4; ci++)
        put(ino, ci);
    invalidate_file_layout(&rpc, 0);
    for (uint32_t ci = 0; ci < 4; ci++)
        want("drop: an image outlived invalidate_file_layout", efs_rdcache_get(ino, ci, dst, CS) != 0);
    printf("K401 stale image: %s\n", bad ? "FAIL" : "PASS");
    return bad;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k401s-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wextra', '-Wno-unused-function',
                    '-Werror', *cflags(), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    raise SystemExit(subprocess.run(run_under() + [str(p.with_suffix(''))], timeout=60).returncode)
