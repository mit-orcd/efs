#!/usr/bin/env python3
"""K467. Refuse SETATTR number two. No mode change can survive a failed chown."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = (root / 'src/client/efs_fuse/lookup.c').read_text()
apply = src[src.index('static int check_utimens_perm('):src.index('static int size_applied_reply(')]
apply = apply[apply.index('\n}', 0) + 2:]
apply = apply[:apply.index('\n}', apply.index('static int fuse_setattr_apply(')) + 2]
ops = (root / 'src/client/ops.c').read_text()
def function(signature):
    start = ops.index(signature)
    return ops[start:ops.index('\n}', start) + 2] + '\n'
apply = function('static int setattr_rpc_dual_apply(') + function('int efs_client_chmod_chown(') + apply
stub = r"""
#include <stdint.h>
#include <sys/stat.h>
#include <errno.h>
#include <stdio.h>
#include <time.h>
#include <pthread.h>
#include <assert.h>
#ifdef __APPLE__
#define st_atim st_atimespec
#define st_mtim st_mtimespec
#endif
typedef unsigned long long fuse_ino_t, efs_ino_t;
struct fuse_file_info { int fh; };
struct fuse_ctx { uid_t uid; } caller = {101};
struct efs_inode { mode_t mode; uid_t uid; gid_t gid; uint64_t size, content_epoch, mtime, atime; uint32_t mtime_nsec, atime_nsec; };
static struct efs_inode disk, cache;
static struct { int export_id, export, last_err; pthread_mutex_t idx_mu; }
    g_client = { .idx_mu = PTHREAD_MUTEX_INITIALIZER };
enum { FUSE_SET_ATTR_MODE=1, FUSE_SET_ATTR_UID=2, FUSE_SET_ATTR_GID=4,
       FUSE_SET_ATTR_SIZE=8, FUSE_SET_ATTR_ATIME=16, FUSE_SET_ATTR_MTIME=32,
       FUSE_SET_ATTR_ATIME_NOW=128, FUSE_SET_ATTR_MTIME_NOW=256,
       EFS_SETATTR_MODE=1, EFS_SETATTR_UID=2, EFS_SETATTR_GID=4, EFS_SETATTR_SIZE=8,
       EFS_SETATTR_MTIME=16, EFS_SETATTR_ATIME=32, EFS_OK=0 };
static int calls, refuse, denied;
static int send_attr(int mask, mode_t mode, uid_t uid, gid_t gid)
{
    if (++calls == refuse) return -EIO;
    if (mask & EFS_SETATTR_MODE) disk.mode = mode;
    if (mask & EFS_SETATTR_UID) disk.uid = uid;
    if (mask & EFS_SETATTR_GID) disk.gid = gid;
    return 0;
}
#define ll_ctx() (&caller)
#define virt_kind(i) 0
#define caller_capable(...) 0
#define caller_in_inode_group(group) ((group) == 102)
#define check_chown_perm(...) (denied ? -EPERM : 0)
#define efs_client_rpc_getattr_permissions(e,i,r) (*(r)=disk,0)
#define efs_client_stat_refresh(i,r) (*(r)=disk,0)
#define efs_client_stat_local(i,r) (*(r)=cache,0)
#define efs_export_get_inode(e,i,r) (*(r)=cache,0)
#define efs_export_set_mode(e,i,m) (cache.mode=(m))
#define efs_export_set_owner(e,i,u,g) do { if ((u)!=(uid_t)-1) cache.uid=(u); if ((g)!=(gid_t)-1) cache.gid=(g); } while(0)
#define efs_client_lock_dir(i) ((void)0)
#define efs_client_unlock_dir(i) ((void)0)
#define efs_client_report_dirty_ino(...) 0
#define efs_client_map_opened(...) ((void)0)
#define efs_export_upsert_inode(...) ((void)0)
#define efs_export_set_mtime_ns(...) ((void)0)
#define efs_export_set_atime(...) ((void)0)
#define efs_client_mtime_pin(...) ((void)0)
#define efs_client_stage_touch(i) ((void)0)
#define efs_rc_to_errno(r) (r)
#define fuse_stat_errno(r) (r)
#define setattr_gone_by_path(r,fi) (r)
#define efs_fuse_chmod_ino(i,m) send_attr(1,m,0,0)
#define efs_fuse_chown_ino(i,u,g) (denied ? -EPERM : send_attr(((u)!=(uid_t)-1?2:0)|((g)!=(gid_t)-1?4:0),0,u,g))
#define efs_client_rpc_setattr(e,i,mask,m,u,g,...) send_attr(mask,m,u,g)
#define efs_fuse_truncate_ino(...) (-EINVAL)
#define check_utimens_perm(...) (-EINVAL)
#define efs_fuse_utimens_ino(...) (-EINVAL)
"""
main = r"""
static int check(int mask, int fail, int deny)
{
    struct stat attr = {.st_mode=0755, .st_uid=201, .st_gid=202};
    cache = disk = (struct efs_inode){06755,101,102};
    calls = 0; refuse = fail; denied = deny;
    int rc = fuse_setattr_apply(9, &attr, mask, NULL);
    printf("mask=%d refuse=%d denied=%d calls=%d rc=%d mode=%04o uid=%u gid=%u\n",
           mask, fail, deny, calls, rc, disk.mode, disk.uid, disk.gid);
    int expect = deny ? -EPERM : fail == 1 ? -EIO : 0;
    int bad = calls != !deny || rc != expect ||
        disk.mode != (!expect && (mask&1) ? 0755 : 06755) ||
        disk.uid != (!expect && (mask&2) ? 201 : 101) ||
        disk.gid != (!expect && (mask&4) ? 202 : 102);
    if ((mask&1) && (mask&6))
        bad |= disk.mode != cache.mode || disk.uid != cache.uid || disk.gid != cache.gid;
    return bad;
}
int main(void)
{
    int bad = check(7,2,0);
    bad |= check(7,1,0);
    bad |= check(7,0,1);
    for (int m=1; m<7; ++m) bad |= check(m,0,0);
    struct stat attr = {.st_mode=02755, .st_gid=202};
    cache = disk = (struct efs_inode){06755,101,102};
    calls = 0;
    assert(!fuse_setattr_apply(9, &attr, 5, NULL));
    assert(calls == 1 && disk.mode == 0755 && disk.uid == 101 && disk.gid == 202);
    caller.uid = 77;
    assert(fuse_setattr_apply(9, &attr, 5, NULL) == -EPERM && calls == 1);
    return bad;
}
"""
with tempfile.TemporaryDirectory() as d:
    exe = str(Path(d) / 'unit')
    subprocess.run(shlex.split(os.getenv('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-pthread', '-x', 'c', '-', '-o', exe],
                   input=stub + apply + main, text=True, check=True)
    raise SystemExit(subprocess.run(wrap() + [exe]).returncode)
