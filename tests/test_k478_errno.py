#!/usr/bin/env python3
"""K478: utimensat() and the xattr calls return EIO, not EBUSY, when a flush or the members answer BUSY.

Real (sliced from the efs_fuse module): efs_fuse_utimens_ino (namespace.c), ll_setxattr_run, ll_getxattr, ll_listxattr and
ll_removexattr_run (ll_run.c), with fuse_stat_errno and efs_rc_to_errno. Stubbed: the flush, the metadata RPC leaves and the
reply functions. efs_rc_to_errno is not changed: a BUSY from another caller keeps its EBUSY (K126, D144).
Red on 1849b0aa4: utimensat's flush BUSY and the three xattr calls' BUSY answer come back as -EBUSY.
"""
import re
import subprocess
import tempfile
from pathlib import Path

import csrc

root = Path(__file__).resolve().parents[1]
s = csrc.module('efs_fuse')


def function(name):
    m = re.search(r'^(?:static )?(?:int|void) ' + name + r'\([^;]+?\)\n\{', s, re.M)
    if not m and name in ('xattr_rc_to_errno', 'utimens_rc_to_errno'):
        return ''  # Also exercise the original callbacks before the helpers exist.
    return s[m.start():s.index('\n}', m.end()) + 2]


code = r'''
#define _GNU_SOURCE
#include <efs/common.h>
#include <efs/meta_cmd.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
typedef uint64_t fuse_ino_t;
typedef uint64_t efs_ino_t;
typedef void *fuse_req_t;
struct fuse_file_info {uint64_t fh;};
struct efs_inode {uint64_t ino; uint32_t mode;};
static int flush_rc, xattr_rc, utimens_rc, xattr_calls;
static int reply_err = -1, reply_count;
static struct {efs_export_id_t export_id;} g_client;
static fuse_req_t t_req;
static uint64_t ll_t0;
static uint64_t stats_now_ms(void) { return 100; }
#define LL_REPLACED(req, ino) do{}while(0)
#define LL_REQUEST(q) do{}while(0)
static int virt_kind(uint64_t ino) { (void)ino; return 0; }
static int efs_dcache_trace_on(void) { return 0; }
static int efs_utimens_flush_dirty(efs_ino_t ino) { (void)ino; return flush_rc; }
static int efs_client_utimens_both(efs_ino_t i, uint64_t m, uint32_t mn, uint64_t a, uint32_t an) { (void)i; (void)m; (void)mn; (void)a; (void)an; return utimens_rc; }
static int efs_client_set_atime(efs_ino_t i, uint64_t a, uint32_t an) { (void)i; (void)a; (void)an; return utimens_rc; }
static int efs_client_utimens(efs_ino_t i, uint64_t m, uint32_t mn) { (void)i; (void)m; (void)mn; return utimens_rc; }
static int efs_client_rpc_xattr(efs_export_id_t x, efs_ino_t ino, uint8_t op, uint32_t flags, const void *name,
                                uint16_t nlen, const void *val, uint32_t vlen, void *out, uint32_t *out_len)
{ (void)x; (void)ino; (void)op; (void)flags; (void)name; (void)nlen; (void)val; (void)vlen; (void)out; (void)out_len;
  xattr_calls++; return xattr_rc; }
static void fuse_reply_err(fuse_req_t req, int err) { (void)req; reply_err = err; reply_count++; }
static void fuse_reply_xattr(fuse_req_t req, size_t n) { (void)req; (void)n; reply_err = 0; reply_count++; }
static void fuse_reply_buf(fuse_req_t req, const char *b, size_t n) { (void)req; (void)b; (void)n; reply_err = 0; reply_count++; }
'''
code += function('fuse_stat_errno') + function('efs_rc_to_errno') + function('xattr_user_name') + function('xattr_rc_to_errno')
code += function('utimens_rc_to_errno') + function('efs_fuse_utimens_ino') + function('ll_setxattr_run') + function('ll_getxattr') + function('ll_listxattr') + function('ll_removexattr_run')
code += r'''
#define REQ ((fuse_req_t)(uintptr_t)1)
static void expect(const char *what, int got, int want) {
    if (got != want) { printf("RED %s: returned/replied %d, want %d\n", what, got, want); exit(1); }
}
int main(void) {
    struct timespec tv[2] = {{0, UTIME_OMIT}, {5, 0}};
    /* utimensat: a flush BUSY is EIO; EFS errors other than BUSY keep their errno. */
    flush_rc = EFS_ERR_BUSY;  expect("utimensat flush BUSY", efs_fuse_utimens_ino(42, tv), -EIO);
    flush_rc = EFS_ERR_QUOTA; expect("utimensat flush QUOTA", efs_fuse_utimens_ino(42, tv), -ENOSPC);
    flush_rc = EFS_OK; utimens_rc = EFS_ERR_IO; expect("utimensat setattr IO", efs_fuse_utimens_ino(42, tv), -EIO);
    utimens_rc = EFS_ERR_BUSY; expect("utimensat setattr BUSY", efs_fuse_utimens_ino(42, tv), -EIO);
    { struct timespec both[2] = {{1, 0}, {5, 0}};
      utimens_rc = EFS_ERR_BUSY; expect("utimensat both-times BUSY", efs_fuse_utimens_ino(42, both), -EIO); }
    { struct timespec at[2] = {{1, 0}, {0, UTIME_OMIT}};
      utimens_rc = EFS_ERR_BUSY; expect("utimensat atime-only BUSY", efs_fuse_utimens_ino(42, at), -EIO); }
    utimens_rc = EFS_OK;
    expect("utimensat success", efs_fuse_utimens_ino(42, tv), 0);
    /* setxattr, getxattr, listxattr: a members' BUSY answer is EIO. */
    xattr_rc = EFS_ERR_BUSY;
    reply_err = -1; ll_setxattr_run(REQ, 42, "user.k478", "v", 1, 0); expect("setxattr BUSY", reply_err, EIO);
    reply_err = -1; ll_getxattr(REQ, 42, "user.k478", 0);            expect("getxattr BUSY", reply_err, EIO);
    reply_err = -1; ll_listxattr(REQ, 42, 0);                         expect("listxattr BUSY", reply_err, EIO);
    reply_err = -1; ll_removexattr_run(REQ, 42, "user.k478");        expect("removexattr BUSY", reply_err, EIO);
    xattr_rc = EFS_ERR_NOT_FOUND; reply_err = -1; ll_getxattr(REQ, 42, "user.k478", 0);
    expect("getxattr NOT_FOUND keeps its errno", reply_err, ENOENT);
    xattr_rc = EFS_OK; ll_listxattr(REQ, 42, 0); expect("listxattr success", reply_err, 0);
    printf("K478: utimensat's flush BUSY and the xattr BUSY answers are EIO; other errors unchanged PASS\n");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k478-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=10)
