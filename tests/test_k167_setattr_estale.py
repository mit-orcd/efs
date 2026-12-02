#!/usr/bin/env python3
"""K167 follow-up unit: the real efs_fuse_setattr_ino answers ESTALE (not ENOENT) for a chmod, chown or utimens without a handle of a
removed inode, so the kernel's one retry of a by-path call lands on the file a rename put there. Linux sends no handle for fchmod,
fchown or futimens either: the same call, ESTALE, no retry. A handle comes with an ftruncate, and there ENOENT stays; other errors
and success are unchanged. (The truncate's own ESTALE is tests/test_k167_truncate_estale.py.)
Mutants (each must fail): a handle gets ESTALE too; chmod, chown or utimens not mapped.
EFS_FUSE_SOURCE=<old files> is the negative control."""
from pathlib import Path
import shutil, subprocess, sys, tempfile
import csrc
s = csrc.module('efs_fuse')
assert 'static int setattr_gone_by_path(' in s, \
    'no setattr_gone_by_path: a chmod, chown or utimens by path of a removed inode answers ENOENT'
a = s.index('static int setattr_gone_by_path(')
b = s.index('int efs_fuse_setattr_ino(')
fn = s[a:s.index('\n}\n', b) + 3]
PRE = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include "efs_fuse/delegation.h"
#include <sys/stat.h>
#include <time.h>
#ifdef __APPLE__
#define st_mtim st_mtimespec
#define st_atim st_atimespec
#endif
typedef uint64_t fuse_ino_t;
struct fuse_file_info { uint64_t fh; };
struct fuse_ctx { uid_t uid; };
static struct fuse_ctx context={100};
static const struct fuse_ctx *ll_ctx(void){return &context;}
#define FUSE_SET_ATTR_MODE 1
#define FUSE_SET_ATTR_UID 2
#define FUSE_SET_ATTR_GID 4
#define FUSE_SET_ATTR_SIZE 8
#define FUSE_SET_ATTR_ATIME 16
#define FUSE_SET_ATTR_MTIME 32
#define FUSE_SET_ATTR_ATIME_NOW 64
#define FUSE_SET_ATTR_MTIME_NOW 128
static int virt_kind(fuse_ino_t i) { (void)i;return 0; }
static uint64_t efs_client_metadata_seq;
static int efs_client_stat_refresh(efs_ino_t i,struct efs_inode *row) {
    assert(i==7);*row=(struct efs_inode){.ino=i,.generation=1,.mode=S_IFREG|0644};return EFS_OK;
}
int efs_metadata_begin(struct efs_metadata_barrier *b,const struct efs_inode *row,int reading) {
    assert(row->ino==7 && !reading && !efs_client_metadata_seq);b->id.seq=1;return EFS_OK;
}
int efs_metadata_end(struct efs_metadata_barrier *b) {
    assert(b->id.seq==1 && !efs_client_metadata_seq);return EFS_OK;
}
static int efs_rc_to_errno(int rc) { assert(rc==EFS_OK);return 0; }
static int r_chmod, r_chown, r_trunc, r_utimens;
int efs_fuse_chmod_ino(fuse_ino_t i, mode_t m) { (void)i; (void)m; return r_chmod; }
int efs_fuse_chown_ino(fuse_ino_t i, uid_t u, gid_t g) { (void)i; (void)u; (void)g; return r_chown; }
int efs_fuse_truncate_ino(fuse_ino_t i, off_t n, struct fuse_file_info *f) { (void)i; (void)n; (void)f; return r_trunc; }
int efs_fuse_utimens_ino(fuse_ino_t i, const struct timespec tv[2]) { (void)i; (void)tv; return r_utimens; }
'''
MAIN = r'''
static int go(int set, int c, int o, int t, int u, int handle)
{
    struct stat st = {0}; struct fuse_file_info fi = {5};
    r_chmod = c; r_chown = o; r_trunc = t; r_utimens = u;
    return efs_fuse_setattr_ino(7, &st, set, handle ? &fi : 0);
}
int main(void)
{
    /* no handle: what Linux sends for a chmod, chown or utimens, by path or by descriptor */
    assert(go(FUSE_SET_ATTR_MODE, -ENOENT, 0, 0, 0, 0) == -ESTALE);
    assert(go(FUSE_SET_ATTR_UID, 0, -ENOENT, 0, 0, 0) == -ESTALE);
    assert(go(FUSE_SET_ATTR_MTIME, 0, 0, 0, -ENOENT, 0) == -ESTALE);
    /* a handle comes with an ftruncate; a mode beside its size (a set-id file, if the kernel keeps the bit killing) */
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_SIZE, -EPERM, 0, -ENOENT, 0, 1) == -ENOENT);
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_SIZE, -EPERM, 0, 0, 0, 1) == 0);
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_SIZE, -EPERM, 0, -EACCES, 0, 0) == -EACCES);
    context.uid=0;assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_SIZE, -EIO, 0, 0, 0, 1)==-EIO);context.uid=100;
    assert(go(FUSE_SET_ATTR_MODE, -ENOENT, 0, 0, 0, 1)==-ENOENT);
    assert(go(FUSE_SET_ATTR_MODE, -EPERM, 0, 0, 0, 0) == -EPERM);
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_MTIME, 0, 0, 0, 0, 0) == 0);
    assert(go(FUSE_SET_ATTR_SIZE, 0, 0, -ENOENT, 0, 0) == -ENOENT);   /* truncate maps its own, in namespace.c */
    return 0;
}
'''
def run(f):
    d = tempfile.mkdtemp()
    try:
        c = Path(d) / 'a.c'; c.write_text(PRE + f + MAIN)
        r = subprocess.run(['cc', '-I'+str(Path(__file__).resolve().parents[1]/'include'),
                            '-I'+str(Path(__file__).resolve().parents[1]/'src/client'), '-o', d + '/a', str(c)], capture_output=True, text=True)
        if r.returncode: raise RuntimeError(r.stderr)
        return subprocess.run([d + '/a'], stderr=subprocess.DEVNULL).returncode
    finally:
        shutil.rmtree(d, ignore_errors=True)
fails = []
if run(fn) != 0: fails.append('real code')
muts = (('combined kernel mode treated as chmod', fn.replace(' && mode_only', '')),
        ('handle too', fn.replace('&& !(fi && fi->fh)', '')),
        ('chmod unmapped', fn.replace('setattr_gone_by_path(efs_fuse_chmod_ino(ino, attr->st_mode), fi)', 'efs_fuse_chmod_ino(ino, attr->st_mode)')),
        ('chown unmapped', fn.replace('setattr_gone_by_path(efs_fuse_chown_ino(ino, uid, gid), fi)', 'efs_fuse_chown_ino(ino, uid, gid)')),
        ('utimens unmapped', fn.replace('setattr_gone_by_path(efs_fuse_utimens_ino(ino, tv), fi)', 'efs_fuse_utimens_ino(ino, tv)')))
for n, m in muts:
    if m == fn: fails.append('mutant did not apply: ' + n)
    elif run(m) == 0: fails.append('mutant survived: ' + n)
if fails: print('FAIL', fails); sys.exit(1)
print('PASS k167 setattr: ESTALE without a handle for chmod, chown, utimens; ENOENT beside an ftruncate; 5 mutants killed')
