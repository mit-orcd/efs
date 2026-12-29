#!/usr/bin/env python3
"""K526: drive the actual SIZE callback before any metadata access, including compound SETATTR."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
ll = (root / "src/client/efs_fuse/ll_run.c").read_text()
start = ll.index("void ll_setattr_run(")
callback = ll[start:ll.index("\n}", start) + 2]
code = r"""
#include <efs/write_extent.h>
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <sys/stat.h>
#include <sys/types.h>

typedef void *fuse_req_t;
typedef uint64_t fuse_ino_t;
struct fuse_file_info { uint64_t fh; };
struct efs_inode { uint64_t size; };
enum { FUSE_SET_ATTR_SIZE = 8, FUSE_SET_ATTR_MTIME = 32 };
#define LL_REPLACED(req, ino) ((void)0)
#define LL_REQUEST(q) ((void)0)
static fuse_req_t t_req;
static uint64_t ll_t0;
static uint32_t chunk;
static int replies, result, reads, changes, bad;
static uint64_t stats_now_ms(void) { return 100; }
static uint32_t fuse_chunk_size(void) { return chunk; }
int efs_chunk_size_valid(uint32_t cs) { return cs == 131072 || cs == 262144; }
static int efs_client_stat_ino(efs_ino_t i, struct efs_inode *r)
{ (void)i; reads++; r->size = 0; return EFS_OK; }
static int efs_fuse_setattr_ino(fuse_ino_t i, struct stat *a, int s,
                                 struct fuse_file_info *f, struct stat *o)
{
    (void)i; (void)s; (void)f; (void)o;
    changes++;
    if (a->st_size < 0) return -EINVAL;
    /* apply_truncate_lazy_cmd refuses this range. The old caller sees EIO. */
    return (uint64_t)a->st_size >= (1ULL << 49) ? -EIO : 0;
}
static void fuse_reply_err(fuse_req_t r, int e)
{ (void)r; assert(!t_req); result = e; replies++; }
static void fuse_reply_attr(fuse_req_t r, struct stat *s, double t)
{ (void)s; (void)t; fuse_reply_err(r, 0); }
static void ll_inval_inode(fuse_ino_t i, off_t a, off_t b)
{ (void)i; (void)a; (void)b; }
""" + callback + r"""
static void check(struct fuse_file_info *fi, off_t n, int want, int extra)
{
    struct stat a = {.st_size = n};
    result = -1; replies = reads = changes = 0;
    ll_setattr_run((fuse_req_t)1, 7, &a, FUSE_SET_ATTR_SIZE | extra, fi);
    if (result != want || replies != 1 || (want == EFBIG && (reads || changes)) ||
        (!want && changes != 1)) {
        printf("FAIL %s size=%lld chunk=%u errno=%d want=%d reads=%d changes=%d\n",
               fi ? "ftruncate" : "truncate", (long long)n, chunk, result, want, reads, changes);
        bad++;
    }
}
int main(void)
{
    struct fuse_file_info handle = {.fh = 7};
    for (int fd = 0; fd <= 1; ++fd) {
        struct fuse_file_info *fi = fd ? &handle : NULL;
        chunk = 131072;
        check(fi, 1LL << 50, EFBIG, 0);
        check(fi, INT64_MAX, EFBIG, FUSE_SET_ATTR_MTIME);
        check(fi, 1LL << 40, 0, 0);
        check(fi, 0, 0, 0);
        check(fi, -1, EINVAL, 0);
        off_t limit = (1LL << 49) - 131072;
        check(fi, limit, 0, 0);
        check(fi, limit + 1, EFBIG, 0);
        chunk = 262144;
        check(fi, (1LL << 49) - 1, 0, 0);
        check(fi, 1LL << 49, EFBIG, 0);
    }
    if (!bad) puts("PASS K526: path and fd, inclusive extent and member ceilings, no metadata on EFBIG");
    return bad != 0;
}
"""
with tempfile.TemporaryDirectory(prefix="efs-k526-") as directory:
    source = Path(directory) / "check.c"
    source.write_text(code)
    exe = source.with_suffix("")
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function",
                    "-I" + str(root / "include"), str(source), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
