#!/usr/bin/env python3
"""K545 x K546: a recovery walk cut short by a failed store is walked again, though the store works again by the check.

Compiles recover_walk, walk_judge, und_decide and recover_main (reclaim.c) over stubs. Two dead files. The store fails
while the walk is between them and works again at once, before recover_main's checks: both files must be reclaimed
before the recovering marker is cleared.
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
fn = ('static int walk_cut;\n' + cands
      + ''.join(cut(h) for h in ('static void und_decide(', 'static int decode_seg4(', 'static void walk_judge(',
                                 'static void recover_walk(', 'static void *recover_main(')))

C = r'''
#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include "efs/common.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#define EFS_RECLAIM_SEGMENT 2
#define RJ_UND_SETTLE 50
#define RJ_UND_RETRY_MS 1000
#define RJ_UNDECIDED_FILE "u"
#define RJ_RECOVERING_FILE "r"
struct efs_reclaim_item { uint32_t export_id; uint64_t ino, generation; int kind; };
struct efsd_server { uint32_t storage_path_count; char storage_paths[1][4096]; int reclaim_fail_closed; };
static struct efsd_server server = {.storage_path_count = 1, .reclaim_fail_closed = 1};
static struct { int stop, recovering; struct efsd_server *s; char root[8]; uint64_t recovered; pthread_mutex_t mu; }
    rj = {.recovering = 1, .s = &server, .mu = PTHREAD_MUTEX_INITIALIZER};
struct recover_seg { struct efs_reclaim_item *batch; uint32_t *nb; };
static uint64_t ndecided;
static uint32_t nund;
static int fail_next, failed_once, walking, reclaimed, at_clear = -1;
static int server_raft_host_active(void) { return 1; }
static int server_raft_host_store_failed(void) { int f = fail_next; fail_next = 0; return f; }
/* the first file the walk looks at: the store fails at the next question and works again after it */
static int reaped_ino(uint64_t ino) { if (walking && ino >= 1000 && !failed_once) failed_once = fail_next = 1; return 0; }
#define efs_ino_is_meta_table(i) reaped_ino(i)
static int server_raft_host_inode_reaped(efs_ino_t i, int *dead) { (void)i; *dead = 0; walking = 1; return EFS_OK; }
static void server_raft_host_inodes_reaped(const efs_ino_t *i, uint32_t n, int *rc, uint8_t *dead)
{ (void)i; for (uint32_t k = 0; k < n; k++) { rc[k] = EFS_OK; dead[k] = 1; } }
static int segment_acceptable(const struct efs_reclaim_item *it) { (void)it; return EFS_OK; }
static void und_add(const struct efs_reclaim_item *it) { (void)it; }
static void und_count_set(uint32_t n) { nund = n; }
static uint32_t und_round(void) { return 0; }
static void und_nap(int ms) { (void)ms; }
static int und_write(void) { return EFS_OK; }
static void recover_flush(struct efs_reclaim_item *b, uint32_t *n)
{ static uint64_t seen[8]; for (uint32_t i = 0; i < *n; i++) { int k = 0; while (k < reclaimed && seen[k] != b[i].ino) k++;
  if (k == reclaimed && reclaimed < 8) seen[reclaimed++] = b[i].ino; } *n = 0; }
static void recover_segment(void *a, uint32_t g, uint64_t id, uint64_t gen) { (void)a; (void)g; (void)id; (void)gen; }
static int server_segment_scan(struct efsd_server *sv, void (*f)(void *, uint32_t, uint64_t, uint64_t), void *a)
{ (void)sv; (void)f; (void)a; return 0; }
static int recovering_clear(void) { at_clear = reclaimed; return EFS_OK; }
static void server_inode_gc_epoch_bump(void) {}
#define efs_telemetry_log(...) ((void)0)
@FN@
int main(int argc, char **argv)
{
    (void)argc;
    const char *dirs[] = {"data", "data/exports", "data/exports/1", "data/exports/1/0000", "data/exports/1/0000/0000",
                          "data/exports/1/0000/0000/0000", "data/exports/1/0000/0000/0000/0000",
                          "data/exports/1/0000/0000/0000/0000/1000", "data/exports/1/0000/0000/0000/0000/1001"};
    char path[4096];
    snprintf(server.storage_paths[0], sizeof(server.storage_paths[0]), "%s", argv[1]);
    for (unsigned i = 0; i < sizeof(dirs) / sizeof(*dirs); i++) {
        snprintf(path, sizeof(path), "%s/%s", argv[1], dirs[i]);
        mkdir(path, 0700);
    }
    recover_main(NULL);
    if (!failed_once) { puts("FAIL: the store never failed during the walk"); return 1; }
    if (at_clear != 2) { printf("FAIL: recovery completed with %d of 2 dead files reclaimed\n", at_clear); return 1; }
    puts("K546 walk cut by a failed store is walked again PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    (t / 't.c').write_text(C.replace('@FN@', fn))
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wno-unused-function', '-Wno-unused-variable', *cflags(),
                    f'-I{csrc.root / "include"}', str(t / 't.c'), '-o', str(t / 't'), '-lpthread'], check=True)
    (t / 'store').mkdir()
    r = subprocess.run([str(t / 't'), str(t / 'store')], timeout=60)
    raise SystemExit(r.returncode)
