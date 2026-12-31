#!/usr/bin/env python3
"""K167 unit: the real efs_fuse_truncate_run answers ESTALE (not ENOENT) when a truncate by path meets a removed inode, so the
kernel's one retry (do_sys_truncate, LOOKUP_REVAL) lands on the file a rename put there; ftruncate (a handle) keeps ENOENT.
 - by path, stat_refresh NOT_FOUND or the server's truncate NOT_FOUND: -ESTALE;  - with a handle: -ENOENT;  - other errors unchanged.
Mutants (each must fail): ESTALE for a handle too; only the stat_refresh site; only the truncate site.
EFS_FUSE_SOURCE=<old files> is the negative control."""
from pathlib import Path
import shutil, subprocess, sys, tempfile
import csrc
s = csrc.module('efs_fuse')
i = s.index('static int efs_fuse_truncate_run(')
fn = s[i:s.index('\n}\n', i) + 3]
PRE = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <sys/types.h>
#include <unistd.h>
#define EFS_OK 0
#define EFS_ERR_NOT_FOUND (-3)
#define EFS_ERR_IO (-5)
#define EFS_ERR_BUSY (-13)
typedef uint64_t efs_ino_t; typedef uint64_t fuse_ino_t;
struct efs_inode { uint32_t mode; };
struct fuse_file_info { uint64_t fh; };
struct fuse_ctx { uint32_t uid, gid; };
static int stat_rc, trunc_rc;
static int virt_kind(fuse_ino_t i) { (void)i; return 0; }
static int efs_client_rpc_past_deadline(void) { return 0; }
static int efs_client_stat_refresh(efs_ino_t i, struct efs_inode *r) { (void)i; r->mode = 0100644; return stat_rc; }
static int efs_mode_is_dir(uint32_t m) { return (m & 0170000) == 040000; }
static const struct fuse_ctx *ll_ctx(void) { return 0; }
static int check_access(struct efs_inode *r, uint32_t u, uint32_t g, int w) { (void)r; (void)u; (void)g; (void)w; return 0; }
static int fuse_kill_privileges(fuse_ino_t i){(void)i;return 0;}
static int efs_append_flush_report(const char *c, efs_ino_t i) { (void)c; (void)i; return 0; }
static void efs_dcache_truncate_scope(int on) { (void)on; }
static void efs_dcache_truncate_unread(efs_ino_t i, uint64_t n) { (void)i; (void)n; }
static int efs_client_truncate(efs_ino_t i, uint64_t n) { (void)i; (void)n; return trunc_rc; }
static int efs_rc_to_errno(int rc) { return rc == 0 ? 0 : rc == EFS_ERR_NOT_FOUND ? -ENOENT : -EIO; }
'''
MAIN = r'''
int main(void)
{
    struct fuse_file_info h = {5};
    stat_rc = EFS_ERR_NOT_FOUND; trunc_rc = 0;  assert(efs_fuse_truncate_run(7, 0, 0) == -ESTALE);
    stat_rc = 0; trunc_rc = EFS_ERR_NOT_FOUND;  assert(efs_fuse_truncate_run(7, 0, 0) == -ESTALE);
    stat_rc = 0; trunc_rc = EFS_ERR_NOT_FOUND;  assert(efs_fuse_truncate_run(7, 0, &h) == -ENOENT);
    stat_rc = 0; trunc_rc = EFS_ERR_IO;         assert(efs_fuse_truncate_run(7, 0, 0) == -EIO);
    stat_rc = 0; trunc_rc = 0;                  assert(efs_fuse_truncate_run(7, 0, 0) == 0);
    return 0;
}
'''
def run(f):
    d = tempfile.mkdtemp(); c = Path(d) / 'a.c'; c.write_text(PRE + f + MAIN)
    try: return _run(d, c)
    finally: shutil.rmtree(d, ignore_errors=True)
def _run(d, c):
    r = subprocess.run(['cc', '-o', d + '/a', str(c)], capture_output=True, text=True)
    if r.returncode: print(r.stderr[-400:]); return -1
    return subprocess.run([d + '/a'], stderr=subprocess.DEVNULL).returncode
fails = []
if run(fn) != 0: fails.append('real code')
for n, m in (('handle too', fn.replace('&& by_path', '')),
             ('only stat site', fn.replace('if (rc == EFS_ERR_NOT_FOUND && by_path)', 'if (0)')),
             ('only truncate site', fn.replace('if (rc == EFS_ERR_NOT_FOUND)\n            return -ESTALE;', ''))):
    if m == fn: fails.append('mutant did not apply: ' + n)
    elif run(m) == 0: fails.append('mutant survived: ' + n)
if fails: print('FAIL', fails); sys.exit(1)
print('PASS k167 truncate: ESTALE by path (both sites), ENOENT with a handle, 3 mutants killed')
