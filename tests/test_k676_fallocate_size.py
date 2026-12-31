#!/usr/bin/env python3
"""K676: exercise the FUSE mode-zero growth limit and error precedence."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / "src/client/efs_fuse/ll_run.c").read_text()
start = source.index("void ll_fallocate_run(")
callback = source[start:source.index("\n}", start) + 2]
code = r"""
#define FUSE_USE_VERSION 312
#include <efs/write_extent.h>
#include <efs/metadata.h>
#include "delegation_fixture.h"
#include <errno.h>
#include <stdio.h>
#include <sys/stat.h>
#define LL_REPLACED(req, ino) ((void)0)
#define FALLOC_FL_KEEP_SIZE 1
typedef void *fuse_req_t;
typedef uint64_t fuse_ino_t;
struct fuse_file_info { uint64_t fh; };
static fuse_req_t t_req;
static uint64_t ll_t0, size, efs_client_metadata_seq;
static struct { uint64_t export_id; } g_client;
static uint32_t chunk;
static int replies, result, kills, grows, bad;
uint32_t fuse_chunk_size(void) { return chunk; }
int efs_chunk_size_valid(uint32_t c) { return c == 131072 || c == 262144; }
static int virt_kind(uint64_t i) { return 0; }
static uint64_t stats_now_ms(void) { return 123; }
/* K510 covers the real request deadline. Check that this scope ends before the reply. */
static int requests;
static void leave_request(int *q) { assert(*q == 1 && requests == 1); requests--; }
#define LL_REQUEST(q) int q __attribute__((cleanup(leave_request))) = ++requests
static int efs_append_flush_report(const char *op, uint64_t i) { return EFS_OK; }
static int efs_client_stat_refresh(uint64_t i, struct efs_inode *r)
{ *r = (struct efs_inode){.ino=i, .mode=S_IFREG, .size=size}; return EFS_OK; }
static int efs_client_rpc_getattr(uint64_t e, uint64_t i, struct efs_inode *r)
{ assert(fixture_barriers); return efs_client_stat_refresh(i, r); }
static int fuse_stat_errno(int rc) { return -EIO; }
static int efs_rc_to_errno(int rc) { return rc ? -EIO : 0; }
static int fuse_kill_privileges(uint64_t i) { kills++; return 0; }
static int efs_client_extend(uint64_t i, uint64_t end)
{ assert(efs_client_metadata_seq && requests == 1); grows++; size = end; return 0; }
static void fuse_reply_err(fuse_req_t req, int err)
{ assert(!t_req && !fixture_barriers && !efs_client_metadata_seq && !requests); replies++; result = err; }
""" + callback + r"""
static void check(int mode, off_t off, off_t len, int want)
{
    struct fuse_file_info fi = { .fh = 7 };
    size = 0;
    replies = grows = kills = 0;
    ll_fallocate_run((void *)1, 7, mode, off, len, &fi);
    if (replies != 1 || result != want || size != (want ? 0 : (uint64_t)off + len) ||
        grows != !want || kills != !want) {
        printf("FAIL chunk=%u off=%lld len=%lld errno=%d want=%d size=%llu kills=%d grows=%d\n",
               chunk, (long long)off, (long long)len, result, want, (unsigned long long)size, kills, grows);
        bad++;
    }
}
int main(void)
{
    off_t limit = (off_t)UINT32_MAX * EFS_MIN_CHUNK_SIZE;
    chunk = 131072;
    check(0, limit, 1, EFBIG);
    check(0, limit - 1, 1, 0);
    check(0, 0, limit + 1, EFBIG);
    check(0, INT64_MAX, 1, EFBIG);
    check(0, -1, 1, EINVAL);
    check(0, limit, 0, EINVAL);
    check(FALLOC_FL_KEEP_SIZE, limit, 1, EOPNOTSUPP);
    check(2, limit, 1, EOPNOTSUPP);
    chunk = 262144;
    check(0, limit, 1, 0);
    check(0, (1LL << 49) - 2, 1, 0);
    check(0, (1LL << 49) - 1, 1, EFBIG);
    if (!bad) puts("PASS K676: both end limits, error precedence, no privilege or size change on refusal");
    return bad != 0;
}
"""
with tempfile.TemporaryDirectory(prefix="efs-k676-") as directory:
    c = Path(directory) / "check.c"
    c.write_text(code)
    exe = c.with_suffix("")
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-I" + str(root / "include"),
                    "-I" + str(root / "tests"), str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
