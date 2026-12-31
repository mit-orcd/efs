#!/usr/bin/env python3
"""K439 manual negative control: a blocking writer must not exhaust REPORTs
while an overlapping dead unit still has a PUT. No mount or wall-clock race.
The live rewrite case in test_k217_set_cells.py covers the end-to-end path.
"""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
client = (root / "src/client/write.c").read_text()
fuse = (root / "src/client/efs_fuse/write.c").read_text()


def function(source, signature):
    start = source.index(signature + "(")
    return source[start:source.index("\n}", start) + 2] + "\n"


code = r"""
#include <efs/protocol.h>
#include <errno.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <fcntl.h>
#include <limits.h>
#include <pthread.h>
#define FUSE_UNIT_GATED INT_MIN
struct efs_unit_writer {
    struct efs_unit_writer *next;
    efs_ino_t ino;
    uint64_t seq;
    void *rec;
};
struct fuse_file_info { int flags; };
static int reports, checks, held = 1;
static uint32_t data_chunk_size(void) { return EFS_CHUNK_SIZE; }
static void *efs_wait_record(void) { return NULL; }
static int efs_client_append_ahead(efs_ino_t i, uint64_t n) { return 0; }
static int unit_gated(efs_ino_t i, uint64_t off, uint64_t len) { return 0; }
static int fuse_stat_errno(int rc) { return -EIO; }
/* Model a PUT in chunk 3 of a discarded three-chunk publication unit.
 * Returning from a REPORT does not complete that PUT. */
static int unit_chunk_state(efs_ino_t i, uint32_t ci, uint64_t *obj)
{
    assert(i == 7 && ci >= 2 && ci <= 4);
    *obj = 0;
    if (ci == 3) { checks++; return !held; }
    return 1;
}
static int put_win_open_in(efs_ino_t i, uint32_t lo, uint32_t hi)
{
    uint64_t object;
    return lo <= 3 && hi >= 3 && !unit_chunk_state(i, 3, &object);
}
static int efs_append_flush_report(const char *op, efs_ino_t i)
{ assert(i == 7); reports++; return EFS_OK; }
"""
code += client[client.index("#define UNIT_BUCKETS "):client.index("static struct efs_cv g_unit_cv")]
code += client[client.index("static struct efs_unit_writer *g_unit_writers;"):
               client.index("/* Caller holds g_unit_mu. A unit write")]
code += function(client, "static int unit_empty")
code += function(client, "int efs_client_unit_begin")
code += function(fuse, "static int fuse_unit_begin")
code += function(fuse, "static int fuse_write_errno")
code += r"""
int main(void)
{
    struct efs_unit_writer wr = {0};
    struct fuse_file_info fi = {0};
    const uint64_t pos = 3 * EFS_CHUNK_SIZE;
    struct unit_ino *u = unit_find(7, 1);
    assert(u);
    u->span = calloc(1, sizeof(*u->span));
    assert(u->span);
    u->n = u->cap = g_unit_dead = 1;
    u->span[0] = (struct unit_span){.lo=2, .hi=4, .dead=1};
    /* An unrelated chunk remains writable. */
    assert(!fuse_unit_begin(7, 0, 1, &wr) && !reports && !checks);
    int rc = fuse_unit_begin(7, pos, EFS_CHUNK_SIZE, &wr);
    /* The sentinel is an internal handoff, with no errno to negate. */
    int err = rc == FUSE_UNIT_GATED ? 0 : fuse_write_errno(rc, &fi);
    assert(checks && held && u->n == 1 && g_unit_dead == 1);
    printf("K439 blocking rc=%d errno=%d held=%d checks=%d reports=%d\n",
           rc, -err, held, checks, reports);
    /* A premature success would also be a bug. After settlement, entry
     * must really succeed and retire the dead span. */
    held = 0;
    int after = fuse_unit_begin(7, pos, EFS_CHUNK_SIZE, &wr);
    assert(!after && !u->n && !g_unit_dead);
    printf("K439 settled rc=%d dead=%u\n", after, g_unit_dead);
    free(u->span);
    free(u);
    if (rc == FUSE_UNIT_GATED) return 0;
    fputs("FAIL: discard still pending, expected a wait handoff before reply\n", stderr);
    return 1;
}
"""
with tempfile.TemporaryDirectory(prefix="efs-k439-") as tmp:
    c = Path(tmp) / "check.c"
    c.write_text(code)
    subprocess.run(["cc", "-std=gnu11", "-pthread", "-Wall", "-Werror",
                    "-I" + str(root / "include"), str(c), "-o", str(c.with_suffix(""))],
                   check=True)
    subprocess.run([str(c.with_suffix(""))], check=True, timeout=10)
