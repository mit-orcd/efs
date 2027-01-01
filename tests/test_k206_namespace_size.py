#!/usr/bin/env python3
"""K206: a rename() or link() the mount's table cannot replay must not put the server's older size over its own.

Production efs_client_rename_at, efs_client_link and create_stage_inode (ops.c) on the real local table (metadata.c),
sharded as efs-fuse sets it up; only the RPCs and locks are stubs. A file holds 135168 bytes of which the server knows
131072. Cells whose local replay fails (root, across directories, a stale target name) went through the fallback.
OPS_SOURCE and META_SOURCE name mutated copies."""
from pathlib import Path
import os, shlex, shutil, subprocess, tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
ops = Path(os.environ.get('OPS_SOURCE', root / 'src/client/ops.c')).read_text()
meta = Path(os.environ.get('META_SOURCE', root / 'src/meta/metadata.c'))


def function(name):
    a = ops.index(name + '(')
    a = ops.rfind('\n', 0, a) + 1
    return ops[a:ops.index('\n}', a) + 2]


code = r'''
#include "client_internal.h"
void efs_client_row_floor_raise(efs_ino_t i){(void)i;} /* K485 */
#include "efs/kv_key.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
struct efs_client g_client;
static struct efs_inode reply;
static uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t v){deadline=v;}
int efs_client_rpc_past_deadline(void){return 0;}
static uint64_t now(void){return 42;}
void efs_client_stage_pin(efs_ino_t i){(void)i;}
void efs_client_stage_unpin(efs_ino_t i){(void)i;}
void efs_client_stage_evict_ino(efs_ino_t i){(void)i;} /* K231 */
int efs_client_stage_drop_live(efs_ino_t i){(void)i;return 0;} /* K608: not dropped */
void efs_client_stage_touch(efs_ino_t i){(void)i;}
void efs_client_map_opened(efs_ino_t i){(void)i;}
void efs_client_lock_dir(efs_ino_t i){(void)i;}
void efs_client_unlock_dir(efs_ino_t i){(void)i;}
void efs_client_lock_dirs2(efs_ino_t a,efs_ino_t b){(void)a;(void)b;}
void efs_client_unlock_dirs2(efs_ino_t a,efs_ino_t b){(void)a;(void)b;}
void efs_client_mark_ino_dirty(efs_ino_t i){(void)i;}
int efs_client_stat_refresh(efs_ino_t i,struct efs_inode *o){(void)i;memset(o,0,sizeof(*o));return EFS_OK;}
static int victim_observe(efs_ino_t p,const char *n,int fresh,int same,struct efs_victim *v){(void)same;(void)p;(void)n;(void)fresh;memset(v,0,sizeof(*v));return 0;}
int efs_client_rpc_rename_at(efs_export_id_t ex,efs_ino_t p,const char *n,efs_ino_t d,const char *nn,const struct efs_victim *v,struct efs_inode *o){
 (void)ex;(void)p;(void)n;(void)d;(void)nn;(void)v;*o=reply;return EFS_OK;}
int efs_client_rpc_link(efs_export_id_t ex,efs_ino_t s,efs_ino_t d,const char *n,struct efs_inode *o){
 (void)ex;(void)s;(void)d;(void)n;*o=reply;return EFS_OK;}
''' + '\n'.join(function(n) for n in ('create_stage_inode', 'efs_client_rename_at', 'efs_client_link')) + r'''
/* inos congruent to their parent's shard stay on its table; files in the root get a shard of their own */
enum { D1 = 5, D2 = 6 };
static int bad;
static void make(efs_ino_t ino, efs_ino_t parent, uint32_t mode, const char *name)
{
    struct efs_inode in = {.ino = ino, .parent = parent, .mode = mode, .nlink = S_ISDIR(mode) ? 2 : 1, .mtime = 100};
    snprintf(in.name, sizeof(in.name), "%s", name);
    create_stage_inode(parent, name, mode, 0, 0, &in, 1);
}
static void written(efs_ino_t ino)
{
    struct efs_inode in;
    if (efs_export_get_inode(&g_client.export, ino, &in)) abort();
    in.size = 135168; in.mtime = 200; in.mtime_nsec = 7; in.content_epoch = 3;
    efs_export_upsert_inode(&g_client.export, &in);
}
/* what the server answers: the new binding, the published size and the time of the publication */
static void answer(efs_ino_t ino, efs_ino_t parent, uint32_t mode, const char *name, uint64_t epoch)
{
    memset(&reply, 0, sizeof(reply));
    reply.ino = ino; reply.parent = parent; reply.mode = mode; reply.nlink = 2; reply.size = 131072;
    reply.mtime = 150; reply.ctime = 300; reply.content_epoch = epoch;
    snprintf(reply.name, sizeof(reply.name), "%s", name);
}
static void expect(const char *cell, efs_ino_t ino, uint64_t size, uint64_t mtime, uint64_t epoch, efs_ino_t parent,
                   const char *name)
{
    struct efs_inode in = {0};
    int rc = efs_export_get_inode(&g_client.export, ino, &in);
    /* the held time carries nanoseconds 7, the reply's has none */
    int ok = !rc && in.size == size && in.mtime == mtime && in.mtime_nsec == (mtime == 200 ? 7 : 0) &&
             in.content_epoch == epoch && in.parent == parent && !strcmp(in.name, name);
    printf("%-28s %s rc=%d size=%llu mtime=%llu epoch=%llu parent=%llu name=%s\n", cell, ok ? "ok  " : "FAIL", rc,
           (unsigned long long)in.size, (unsigned long long)in.mtime, (unsigned long long)in.content_epoch,
           (unsigned long long)in.parent, in.name);
    bad += !ok;
}
static void fresh(void)
{
    efs_export_free(&g_client.export);
    efs_export_init(&g_client.export, 1, "x");
    g_client.export.root.shard_bits = EFS_KV_SHARD_BITS;
    g_client.export.root.shard_count = 1u << EFS_KV_SHARD_BITS;
    make(D1, 1, S_IFDIR | 0755, "d1");
    make(D2, 1, S_IFDIR | 0755, "d2");
}
#define INO(shard, n) ((efs_ino_t)((n) * (1u << EFS_KV_SHARD_BITS) + (shard)))
#define REG (S_IFREG | 0644)
static void rename_cell(const char *cell, efs_ino_t op, efs_ino_t np, unsigned shard, int stale_dir)
{
    efs_ino_t f = INO(shard, 1);
    fresh();
    make(f, op, REG, "f");
    if (stale_dir) make(INO(shard, 2), np, S_IFDIR | 0755, "g");
    written(f);
    answer(f, np, REG, "g", 3);
    if (efs_client_rename_at(f, op, "f", np, "g")) abort();
    /* a replayed call and the fallback must leave the same data attributes */
    expect(cell, f, 135168, 200, 3, np, "g");
}
int main(void)
{
    pthread_mutex_init(&g_client.idx_mu, NULL);
    efs_export_init(&g_client.export, 1, "x");
    rename_cell("rename root", 1, 1, 7, 0);
    rename_cell("rename dir-to-dir", D1, D2, D1, 0);
    rename_cell("rename root-to-dir", 1, D1, 7, 0);
    rename_cell("rename dir-to-root", D1, 1, D1, 0);
    rename_cell("rename same-dir (replayed)", D1, D1, D1, 0);
    rename_cell("rename onto stale dir", D1, D1, D1, 1);

    for (int in_dir = 0; in_dir < 2; ++in_dir)
        for (int stale = 0; stale < 2; ++stale) {
            efs_ino_t p = in_dir ? D1 : 1, f = INO(in_dir ? D1 : 7, 1);
            char cell[64];
            snprintf(cell, sizeof(cell), "link %s%s", in_dir ? "dir" : "root", stale ? " stale name" : "");
            fresh();
            make(f, p, REG, "f");
            if (stale) make(INO(in_dir ? D1 : 9, 2), p, REG, "g");
            written(f);
            answer(f, p, REG, "g", 3);
            if (efs_client_link(f, p, "g")) abort();
            struct efs_inode in;
            if (efs_export_get_inode(&g_client.export, f, &in) || in.nlink != 2) { puts("FAIL nlink"); bad++; }
            /* the replayed call keeps the old name on the row; the fallback takes the reply's binding */
            expect(cell, f, 135168, 200, 3, p, stale ? "g" : (efs_export_get_inode(&g_client.export, f, &in), in.name));
        }

    /* another client cut the file meanwhile: the held size keeps its older epoch, which the server refuses */
    fresh(); make(INO(7, 1), 1, REG, "f"); written(INO(7, 1)); answer(INO(7, 1), 1, REG, "g", 4);
    if (efs_client_rename_at(INO(7, 1), 1, "f", 1, "g")) abort();
    expect("rename, newer epoch", INO(7, 1), 135168, 200, 3, 1, "g");
    struct efs_inode in = {0};
    efs_export_get_inode(&g_client.export, INO(7, 1), &in);
    if (in.ctime != 300 || in.nlink != 2) { puts("FAIL reply's ctime/nlink not taken"); bad++; }

    /* nothing held for the file: the reply is all there is */
    fresh(); answer(INO(7, 1), 1, REG, "g", 4);
    if (efs_client_rename_at(INO(7, 1), 1, "f", 1, "g")) abort();
    expect("rename, row not held", INO(7, 1), 131072, 150, 4, 1, "g");

    /* K220: a set-ID bit this mount holds stays when an older reply lacks it */
    for (int link_ = 0; link_ < 2; ++link_) {
        fresh(); make(INO(7, 1), 1, REG, "f"); written(INO(7, 1));
        if (efs_export_set_mode(&g_client.export, INO(7, 1), 06755)) abort();
        answer(INO(7, 1), 1, REG, "g", 3);
        if (link_ ? efs_client_link(INO(7, 1), 1, "g") : efs_client_rename_at(INO(7, 1), 1, "f", 1, "g")) abort();
        efs_export_get_inode(&g_client.export, INO(7, 1), &in);
        /* the replayed call keeps the whole row; the fallback takes the reply's mode and keeps the bits */
        if ((in.mode & (S_ISUID | S_ISGID)) != (S_ISUID | S_ISGID)) { puts("FAIL held set-ID bit removed"); bad++; }
    }
    fresh(); make(INO(7, 1), 1, REG, "f"); written(INO(7, 1));
    if (efs_export_set_mode(&g_client.export, INO(7, 1), 06755)) abort();
    answer(INO(7, 1), 1, REG, "g", 3);
    if (efs_export_upsert_namespace(&g_client.export, &reply)) abort();
    efs_export_get_inode(&g_client.export, INO(7, 1), &in);
    if (in.mode != (S_IFREG | 06644)) { puts("FAIL upsert_namespace dropped a held set-ID bit"); bad++; }

    /* a directory's attributes are the server's */
    fresh(); written(D1); answer(D1, D2, S_IFDIR | 0755, "moved", 4);
    if (efs_client_rename_at(D1, 1, "d1", D2, "moved")) abort();
    expect("rename directory", D1, 131072, 150, 4, D2, "moved");

    printf("K206 namespace size: %s (%d failed)\n", bad ? "FAIL" : "PASS", bad);
    return bad != 0;
}
'''
stubs = r'''
void efs_setting_u64(const char *n, unsigned long long v){(void)n;(void)v;}
void efs_telemetry_log(int c, const char *f, ...){(void)c;(void)f;}
int efs_pack_ref_encode(const void *r, unsigned char *o){(void)r;(void)o;return -1;}
'''
d = Path(tempfile.mkdtemp(prefix='efs-k206-'))
try:
    (d / 'test.c').write_text(code)
    (d / 'stubs.c').write_text(stubs)
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE', '-g', '-pthread'] + cflags()
    inc = ['-I' + str(root / x) for x in ('include', 'src/client', 'src/common', 'src/meta', 'deps/blake3')]
    subprocess.run(cc + inc + [str(d / 'test.c'), str(meta), str(d / 'stubs.c'), '-o', str(d / 'test')], check=True)
    subprocess.run(wrap() + [str(d / 'test')], check=True)
except BaseException:
    print('FAILED k206 source/binary retained:', d, flush=True)
    raise
else:
    shutil.rmtree(d)
