#!/usr/bin/env python3
"""K546/K380: reclaim recovery does not drop what it could not decide, then report itself complete.

Compiles recover_walk, segment_acceptable and recover_segment (reclaim.c) over stubs: the proof fails for longer than
600 tries (90 s at 100 ms each, plus) and then succeeds with "dead". Both must reach the reclaim batch, with one line
each while they were undecided.
"""
import subprocess, tempfile
from pathlib import Path

import csrc

s = (csrc.root / 'src/server/reclaim.c').read_text()


def cut(head):
    a = s.index(head)
    return s[a:s.index('\n}\n', a) + 3]


fn = ''.join(cut(h) for h in ('static int decode_seg4(', 'static void recover_walk(', 'static int segment_acceptable(',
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
#define EFS_PACK_ACTIVE 1
#define EFS_RECLAIM_SEGMENT 2
#define EFS_RECLAIM_SEGMENT_EID(g) (0xffffff00u | (g))
struct efs_pack_object { struct { int phase; } ledger; };
struct efs_reclaim_item { uint32_t export_id; uint64_t ino, generation; int kind; };
static struct { int stop; } rj;
struct recover_seg { struct efs_reclaim_item *batch; uint32_t *nb; };
static int calls, lines;
static int server_raft_host_inode_reaped(efs_ino_t i, int *dead)
{ (void)i; if (++calls > 5000) rj.stop = 1; if (calls <= 700) return EFS_ERR_NOT_PRIMARY; *dead = 1; return EFS_OK; }
static int server_raft_host_pack_object(uint32_t g, uint64_t id, uint64_t gen, struct efs_pack_object *o)
{ (void)g; (void)id; (void)gen; (void)o; if (++calls > 5000) rj.stop = 1; return calls <= 700 ? EFS_ERR_BUSY : EFS_ERR_NOT_FOUND; }
static void recover_flush(struct efs_reclaim_item *b, uint32_t *n) { (void)b; *n = 0; }
static void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; lines++; }
static int no_sleep(const struct timespec *a, struct timespec *b) { (void)a; (void)b; return 0; }
#define nanosleep no_sleep
@FN@
int main(int argc, char **argv)
{
    struct efs_reclaim_item batch[4];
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
    recover_walk(argv[1], 0, 0, 1, batch, &nb);
    if (nb != 1) { printf("FAIL inode dropped undecided after %d tries\n", calls); bad = 1; }
    if (lines != 1) { printf("FAIL inode: %d lines while undecided\n", lines); bad = 1; }
    nb = 0; calls = 0; lines = 0; rj.stop = 0;
    struct recover_seg rs = {batch, &nb};
    recover_segment(&rs, 1, 7, 1);
    if (nb != 1) { printf("FAIL segment dropped undecided after %d tries\n", calls); bad = 1; }
    if (lines != 1) { printf("FAIL segment: %d lines while undecided\n", lines); bad = 1; }
    return bad;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', fn))
    subprocess.run(['cc', '-std=c11', '-D_GNU_SOURCE', '-w', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    Path(d, 'tree').mkdir()
    p = subprocess.run([d + '/t', d + '/tree'], timeout=60)
    print('PASS' if not p.returncode else 'FAIL', 'test_k546_undecided_waits')
    raise SystemExit(p.returncode)
