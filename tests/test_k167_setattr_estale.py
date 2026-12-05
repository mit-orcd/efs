#!/usr/bin/env python3
"""K167 follow-up unit: the real efs_fuse_setattr_ino answers ESTALE (not ENOENT) for a chmod, chown or utimens without a handle of a
removed inode, so the kernel's one retry of a by-path call lands on the file a rename put there. Linux sends no handle for fchmod,
fchown or futimens either: the same call, ESTALE, no retry. A handle comes with an ftruncate, and there ENOENT stays; other errors
and success are unchanged. (The truncate's own ESTALE is tests/test_k167_truncate_estale.py.)
Also utimensat(2)'s authorization (check_utimens_perm): explicit times, or one time with the other UTIME_OMIT, by a
non-owner: EPERM; both UTIME_NOW: owner or write permission, else EACCES; root passes; the times that come with a
truncate's SIZE are not checked again. The real check_access (support.c) checks the same DAC rules for the export
root as for other inodes. Supplementary group membership is stubbed by the harness.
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
c0 = s.index('\nint check_access(const struct efs_inode *ino, uid_t uid, gid_t gid,\n') + 1  # the definition, not the prototype
CA = s[c0:s.index('\n}\n', c0) + 3]
PRE = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#define st_mtim st_mtimespec
#define st_atim st_atimespec
#endif
typedef uint64_t fuse_ino_t;
struct fuse_file_info { uint64_t fh; };
struct fuse_ctx { uid_t uid; gid_t gid; };
static struct fuse_ctx context={100, 100};
static const struct fuse_ctx *ll_ctx(void){return &context;}
#define FUSE_SET_ATTR_MODE 1
#define FUSE_SET_ATTR_UID 2
#define FUSE_SET_ATTR_GID 4
#define FUSE_SET_ATTR_SIZE 8
#define FUSE_SET_ATTR_ATIME 16
#define FUSE_SET_ATTR_MTIME 32
#define FUSE_SET_ATTR_ATIME_NOW 64
#define FUSE_SET_ATTR_MTIME_NOW 128
static int r_chmod, r_chown, r_trunc, r_utimens;
static unsigned trunc_calls, timestamp_calls;
#define EFS_ROOT_INO 1
#define EFS_OK 0
#define EFS_ERR_NOT_FOUND (-2)
typedef uint64_t efs_ino_t;
struct efs_inode { efs_ino_t ino; uint32_t mode, uid, gid; };
static struct { int export_id; } g_client;
static struct efs_inode held = {7, 0100666, 100, 100};
static int r_getattr;
static int virt_kind(fuse_ino_t i) { (void)i; return 0; }
static int fuse_stat_errno(int rc) { return rc == EFS_ERR_NOT_FOUND ? -ENOENT : -EIO; }
static int efs_client_rpc_getattr_permissions(int e, efs_ino_t i, struct efs_inode *r) { (void)e; (void)i; *r = held; return r_getattr; }
static gid_t supp = (gid_t)-1; /* the caller's one supplementary group, (gid_t)-1 for none */
static int caller_in_group(gid_t g) { return g == supp; }
static int efs_mode_is_dir(uint32_t m) { return S_ISDIR(m); }
int efs_fuse_chmod_ino(fuse_ino_t i, mode_t m) { (void)i; (void)m; return r_chmod; }
int efs_fuse_chown_ino(fuse_ino_t i, uid_t u, gid_t g) { (void)i; (void)u; (void)g; return r_chown; }
int efs_fuse_truncate_ino(fuse_ino_t i, off_t n, struct fuse_file_info *f) { (void)i; (void)n; (void)f; ++trunc_calls; return r_trunc; }
int efs_fuse_utimens_ino(fuse_ino_t i, const struct timespec tv[2]) { (void)i; (void)tv; ++timestamp_calls; return r_utimens; }
'''
MAIN = r'''
static int go(int set, int c, int o, int t, int u, int handle)
{
    struct stat st = {0}; struct fuse_file_info fi = {5};
    trunc_calls = timestamp_calls = 0;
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
    /* utimensat(2) by a non-owner (file uid 200, caller 100, mode 0666 unless set) */
    const int A = FUSE_SET_ATTR_ATIME, M = FUSE_SET_ATTR_MTIME, AN = FUSE_SET_ATTR_ATIME_NOW, MN = FUSE_SET_ATTR_MTIME_NOW;
    held.uid = 200; held.gid = 200;
    assert(go(A | M, 0, 0, 0, 0, 0) == -EPERM);                 /* explicit times */
    assert(timestamp_calls == 0 && trunc_calls == 0);
    assert(go(A | M, 0, 0, 0, 0, 1) == -EPERM);                 /* futimens: same */
    assert(go(A | AN, 0, 0, 0, 0, 0) == -EPERM);                /* (UTIME_NOW, UTIME_OMIT) */
    assert(go(M | MN, 0, 0, 0, 0, 0) == -EPERM);                /* (UTIME_OMIT, UTIME_NOW) */
    assert(go(A | AN | M, 0, 0, 0, 0, 0) == -EPERM);            /* (UTIME_NOW, explicit) */
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == 0);            /* both UTIME_NOW, writable */
    held.mode = 0100644;
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == -EACCES);      /* both UTIME_NOW, not writable */
    assert(timestamp_calls == 0 && trunc_calls == 0);
    held.ino = EFS_ROOT_INO; held.uid = 0; held.mode = 0040755;
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == -EACCES);
    assert(timestamp_calls == 0);
    held.mode = 0040777;
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == 0);
    assert(timestamp_calls == 1);
    held.ino = 7; held.uid = 200; held.mode = 0100644;
    assert(go(FUSE_SET_ATTR_SIZE | M | MN, 0, 0, 0, 0, 1) == 0); /* the truncate's own times */
    assert(timestamp_calls == 1 && trunc_calls == 1);
    r_getattr = EFS_ERR_NOT_FOUND;
    assert(go(A | M, 0, 0, 0, 0, 0) == -ESTALE);                /* a removed inode by path */
    assert(timestamp_calls == 0);
    r_getattr = -99;
    assert(go(A | M, 0, 0, 0, 0, 0) == -EIO);
    assert(timestamp_calls == 0);
    r_getattr = EFS_OK;
    context.uid = 0;
    assert(go(A | M, 0, 0, 0, 0, 0) == 0);                      /* root: CAP_FOWNER */
    context.uid = 200;
    assert(go(A | M, 0, 0, 0, 0, 0) == 0);                      /* the owner, mode 0644 */
    held.mode = 0100400;
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == 0);            /* the owner needs no write bit */
    /* touch through the group class (caller 100, file uid 200 gid 300) */
    context.uid = 100; context.gid = 300; held.uid = 200; held.gid = 300;
    held.mode = 0100664;
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == 0);            /* primary group may write */
    held.mode = 0100646;
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == -EACCES);      /* group class wins over "other" */
    context.gid = 100; supp = 300; held.mode = 0100664;
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == 0);            /* supplementary group may write */
    supp = (gid_t)-1;
    assert(go(A | AN | M | MN, 0, 0, 0, 0, 0) == -EACCES);      /* no group: "other" has no write bit */
    assert(go(A | M, 0, 0, 0, 0, 0) == -EPERM);                 /* explicit times stay the owner's */
    return 0;
}
'''
def run(f, ca=CA):
    d = tempfile.mkdtemp()
    try:
        c = Path(d) / 'a.c'; c.write_text(PRE + ca + f + MAIN)
        r = subprocess.run(['cc', '-o', d + '/a', str(c)], capture_output=True, text=True)
        if r.returncode: print(r.stderr[-400:]); return -1
        return subprocess.run([d + '/a'], stderr=subprocess.DEVNULL).returncode
    finally:
        shutil.rmtree(d, ignore_errors=True)
fails = []
if run(fn) != 0: fails.append('real code')
check = s[s.index('static int check_utimens_perm('):b] if 'static int check_utimens_perm(' in s else ''
if not check or 'check_utimens_perm(ino, to_set)' not in fn: fails.append('no check_utimens_perm in the setattr path')
muts = (('combined kernel mode treated as chmod', fn.replace(' && mode_only', '')),
        ('handle too', fn.replace('&& !(fi && fi->fh)', '')),
        ('chmod unmapped', fn.replace('setattr_gone_by_path(efs_fuse_chmod_ino(ino, attr->st_mode), fi)', 'efs_fuse_chmod_ino(ino, attr->st_mode)')),
        ('chown unmapped', fn.replace('setattr_gone_by_path(efs_fuse_chown_ino(ino, uid, gid), fi)', 'efs_fuse_chown_ino(ino, uid, gid)')),
        ('utimens unmapped', fn.replace('setattr_gone_by_path(efs_fuse_utimens_ino(ino, tv), fi)', 'efs_fuse_utimens_ino(ino, tv)')),
        ('no utimens check', fn.replace('setattr_gone_by_path(check_utimens_perm(ino, to_set), fi)', '0')),
        ('one NOW is a touch', fn.replace('(to_set & FUSE_SET_ATTR_ATIME_NOW) && (to_set', '(to_set & FUSE_SET_ATTR_ATIME_NOW) || (to_set')),
        ('a touch needs the owner', fn.replace('touch ? check_access(&row, ctx->uid, ctx->gid, W_OK) : -EPERM', '-EPERM')),
        ('export root write check bypassed', fn.replace(
            'touch ? check_access(&row, ctx->uid, ctx->gid, W_OK) : -EPERM',
            'touch ? (row.ino == 1 ? 0 : check_access(&row, ctx->uid, ctx->gid, W_OK)) : -EPERM')),
        ('root checked', fn.replace('virt_kind(ino) || !ctx || ctx->uid == 0)\n        return 0;\n    struct efs_inode row;', 'virt_kind(ino) || !ctx)\n        return 0;\n    struct efs_inode row;')),
        ('truncate times checked', fn.replace('if (!(to_set & FUSE_SET_ATTR_SIZE)) {', 'if (1) {')))
muts += (("file group passed as the caller's", fn.replace(
    'check_access(&row, ctx->uid, ctx->gid, W_OK)', 'check_access(&row, ctx->uid, row.gid, W_OK)')),)
ca_muts = (('group compared the wrong way', CA.replace('gid == ino->gid ||', 'gid != ino->gid ||')),
           ('supplementary groups ignored', CA.replace(' || caller_in_group(ino->gid))', ')')))
for n, m in muts:
    if m == fn: fails.append('mutant did not apply: ' + n)
    elif run(m) == 0: fails.append('mutant survived: ' + n)
for n, m in ca_muts:
    if m == CA: fails.append('mutant did not apply: ' + n)
    elif run(fn, m) == 0: fails.append('mutant survived: ' + n)
if fails: print('FAIL', fails); sys.exit(1)
print('PASS k167 setattr: ESTALE without a handle for chmod, chown, utimens; ENOENT beside an ftruncate; utimensat '
      'authorization EPERM/EACCES/owner/root/truncate/group; %d mutants killed' % (len(muts) + len(ca_muts)))
