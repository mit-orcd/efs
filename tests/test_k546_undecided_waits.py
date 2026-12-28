#!/usr/bin/env python3
"""K546/K380: reclaim recovery does not drop what it could not decide, and does not wait on it where it stands.

Compiles und_decide, walk_judge, recover_walk, segment_acceptable and recover_segment (reclaim.c) over stubs: a proof
that fails hands the entry to the undecided list after one asking; one that answers "dead" goes to the reclaim batch.
The walk asks about its files in batches: 1,000 of one group are one call.
"""
import subprocess, tempfile
from pathlib import Path

import csrc
from sanitize_env import cflags

s = (csrc.root / 'src/server/reclaim.c').read_text()


def cut(head):
    a = s.index(head)
    return s[a:s.index('\n}\n', a) + 3]


cands = s[s.index('static struct efs_reclaim_item cand['):s.index('/* What cannot be told is listed')]
fn = cands + ''.join(cut(h) for h in ('static int segment_acceptable(', 'static void und_decide(',
                                      'static int decode_seg4(', 'static void walk_judge(', 'static void recover_walk(',
                                      'static void recover_segment('))

C = r'''
#include <dirent.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include "efs/common.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#define EFS_PACK_ACTIVE 1
#define EFS_RECLAIM_SEGMENT 2
#define EFS_RECLAIM_SEGMENT_EID(g) (0xffffff00u | (g))
struct efs_pack_object { struct { int phase; } ledger; };
struct efs_reclaim_item { uint32_t export_id; uint64_t ino, generation; int kind; };
static struct { int stop; } rj;
struct recover_seg { struct efs_reclaim_item *batch; uint32_t *nb; };
static int calls, listed, hidden;
static uint64_t ndecided;
static int walk_cut;
static void und_add(const struct efs_reclaim_item *it) { (void)it; listed++; }
__attribute__((unused)) static int host_group_incompatible(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int server_raft_host_store_failed(void) { return 0; }
static void server_raft_host_inodes_reaped(const efs_ino_t *i, uint32_t n, int *rc, uint8_t *dead)
{ (void)i; calls++; for (uint32_t k = 0; k < n; k++) { rc[k] = hidden ? EFS_ERR_NOT_PRIMARY : EFS_OK; dead[k] = !hidden; } }
static int server_raft_host_pack_object(uint32_t g, uint64_t id, uint64_t gen, struct efs_pack_object *o)
{ (void)g; (void)id; (void)gen; (void)o; calls++; return hidden ? EFS_ERR_BUSY : EFS_ERR_NOT_FOUND; }
static void recover_flush(struct efs_reclaim_item *b, uint32_t *n) { (void)b; *n = 0; }
@FN@
int main(int argc, char **argv)
{
    static struct efs_reclaim_item batch[1024];
    uint32_t nb = 0;
    char path[4096];
    int bad = 0;
    (void)argc;
    snprintf(path, sizeof(path), "%s/0000/0000/0000/0000/1000", argv[1]);
    for (char *p = path + strlen(argv[1]) + 1; ; p++) {
        char c = *p;
        if (c == '/' || !c) { *p = 0; mkdir(path, 0700); *p = c; }
        if (!c) break;
    }
    struct recover_seg rs = {batch, &nb};
    const unsigned g = efs_raft_shard_group(efs_kv_inode_shard(1000)) == EFS_RAFT_GROUP_SHARD2;
    for (hidden = 1; hidden >= 0; hidden--) {
        nb = 0; calls = 0; listed = 0;
        recover_walk(argv[1], 0, 0, 1, batch, &nb);
        walk_judge(g, batch, &nb);
        if (nb != !hidden || listed != hidden || calls != 1) {
            printf("FAIL inode hidden=%d: batch=%u listed=%d asked=%d\n", hidden, nb, listed, calls); bad = 1; }
        nb = 0; calls = 0; listed = 0;
        recover_segment(&rs, 1, 7, 1);
        if (nb != !hidden || listed != hidden || calls != 1) {
            printf("FAIL segment hidden=%d: batch=%u listed=%d asked=%d\n", hidden, nb, listed, calls); bad = 1; }
    }
    /* 2,000 more files, both groups: each group's files are one call (1,024 fit). */
    for (int i = 0; i < 2000; i++) {
        char f[4200];
        snprintf(f, sizeof(f), "%s/0000/0000/0000/0000/%04d", argv[1], 2000 + i);
        mkdir(f, 0700);
    }
    nb = 0; calls = 0; listed = 0; hidden = 0;
    recover_walk(argv[1], 0, 0, 1, batch, &nb);
    walk_judge(0, batch, &nb);
    walk_judge(1, batch, &nb);
    if (calls > 3 || listed) { printf("FAIL batching: %d calls for 2001 files\n", calls); bad = 1; }
    return bad;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', fn))
    subprocess.run(['cc', *cflags(), '-std=c11', '-D_GNU_SOURCE', '-w', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    Path(d, 'tree').mkdir()
    p = subprocess.run([d + '/t', d + '/tree'], timeout=60)
    print('PASS' if not p.returncode else 'FAIL', 'test_k546_undecided_waits')
    raise SystemExit(p.returncode)
