#!/usr/bin/env python3
"""K510 (1.0.1): a size truncate the server applied must not fail because the
attribute read after it fails.

The sliced fuse_setattr_held of efs_fuse/lookup.c runs the truncate
(fuse_setattr_apply) and then reads the reply attributes (efs_fuse_getattr_paused,
a GETATTR to a member). Before this change a failed read returned its errno
(EIO after 30 s in the mount reports), although the server had applied the cut:
the file read as emptied under an error. Stubs stand in for the FUSE and
delegation layers; the body is the product's text.

Arm a: the truncate is applied, the attribute read fails: rc 0, the reply is
  the row with the new size, one line on stderr.
Arm b: the truncate fails (BUSY): rc BUSY, no attribute read.
Arm c: the truncate is applied, the read answers: the read's attributes.
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('EFS_K510_LOOKUP_SOURCE', root / 'src/client/efs_fuse/lookup.c')).read_text()
a = src.find('static int size_applied_reply(')
helper = src[a:src.index('\n}\n', a) + 3] if a >= 0 else ''  # the base has no helper
b = src.index('static int fuse_setattr_held(')
body = src[b:src.index('\n}\n', b) + 3]
code = r'''
#include "efs/common.h"
#include "client_internal.h"
#include "progress.h"
#include "delegation.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
__thread uint64_t efs_client_metadata_seq;

typedef unsigned long fuse_ino_t;
/* The FUSE_SET_ATTR_* values of libfuse 3 (fuse_common.h). */
#define FUSE_SET_ATTR_MODE (1 << 0)
#define FUSE_SET_ATTR_UID (1 << 1)
#define FUSE_SET_ATTR_GID (1 << 2)
#define FUSE_SET_ATTR_SIZE (1 << 3)
#define FUSE_SET_ATTR_ATIME (1 << 4)
#define FUSE_SET_ATTR_MTIME (1 << 5)
#define FUSE_SET_ATTR_ATIME_NOW (1 << 7)
#define FUSE_SET_ATTR_MTIME_NOW (1 << 8)
struct fuse_file_info;

/* Stubs for the FUSE and delegation layers the body calls. */
static int apply_rc, begin_rc, getattr_rc, getattr_calls, local_rc, end_rc;
int virt_kind(fuse_ino_t ino) { (void)ino; return 0; }
int fuse_setattr_apply(fuse_ino_t ino, struct stat *attr, int to_set, struct fuse_file_info *fi)
{ (void)ino; (void)attr; (void)to_set; (void)fi; return apply_rc; }
void fuse_kill_watch(void) {}
int fuse_interrupt_end(int rc) { return rc; }
int setattr_gone_by_path(int rc, struct fuse_file_info *fi) { (void)fi; return rc; }
int check_utimens_perm(fuse_ino_t ino, int to_set) { (void)ino; (void)to_set; return 0; }
int efs_fuse_utimens_ino(fuse_ino_t ino, const struct timespec *tv) { (void)ino; (void)tv; abort(); }
int efs_fuse_getattr_ino(fuse_ino_t ino, struct stat *stbuf, struct fuse_file_info *fi)
{
    (void)ino; (void)fi;
    getattr_calls++;
    if (getattr_rc == 0)
        stbuf->st_size = 777;
    return getattr_rc;
}
int efs_client_stat_local(efs_ino_t ino, struct efs_inode *out)
{
    /* What resize_file keeps from the SETATTR answer: the row after the cut. */
    memset(out, 0, sizeof *out);
    out->ino = ino;
    out->mode = S_IFREG | 0644;
    out->size = 100;
    return local_rc;
}
int efs_fuse_getattr_paused(const struct efs_metadata_barrier *b, struct stat *stbuf)
{
    (void)b;
    getattr_calls++;
    if (getattr_rc == 0)
        stbuf->st_size = 777; /* what the member answered */
    return getattr_rc;
}
void fill_stat_from_inode(struct stat *stbuf, const struct efs_inode *ino)
{
    memset(stbuf, 0, sizeof *stbuf);
    stbuf->st_mode = ino->mode;
    stbuf->st_size = (off_t)ino->size;
}
int efs_client_stat_refresh(efs_ino_t ino, struct efs_inode *out)
{
    memset(out, 0, sizeof *out);
    out->ino = ino;
    out->mode = S_IFREG | 0644;
    out->size = 4096; /* the size before the cut */
    return EFS_OK;
}
int efs_metadata_begin(struct efs_metadata_barrier *b, const struct efs_inode *row, int reading)
{ (void)row; (void)reading; memset(b, 0, sizeof *b); return begin_rc; }
int efs_metadata_end(struct efs_metadata_barrier *b) { (void)b; return end_rc; }
int efs_rc_to_errno(int rc) { return rc ? -EIO : 0; }

''' + helper + body + r'''
int main(void)
{
    struct stat attr, reply;
    setvbuf(stdout, NULL, _IONBF, 0);
    /* Arm a: SIZE alone, applied, the cached row is the answer: no attribute read. */
    memset(&attr, 0, sizeof attr);
    attr.st_size = 100;
    apply_rc = 0; begin_rc = EFS_OK; getattr_rc = -EIO; getattr_calls = 0; local_rc = EFS_OK; end_rc = EFS_OK;
    int rc = fuse_setattr_held(1, &attr, FUSE_SET_ATTR_SIZE, NULL, &reply);
    printf("a SIZE, applied, cached row: rc=%d size=%lld reads=%d\n", rc, (long long)reply.st_size, getattr_calls);
    assert(rc == 0 && reply.st_size == 100 && getattr_calls == 0);
    /* Arm b: the truncate itself fails: its errno, and no attribute read. */
    apply_rc = -EBUSY; getattr_calls = 0;
    rc = fuse_setattr_held(1, &attr, FUSE_SET_ATTR_SIZE, NULL, &reply);
    printf("b not applied: rc=%d reads=%d\n", rc, getattr_calls);
    assert(rc == -EBUSY && getattr_calls == 0);
    /* Arm c: applied, no cached row: the attribute read answers. */
    apply_rc = 0; getattr_rc = 0; getattr_calls = 0; local_rc = EFS_ERR_NOT_FOUND;
    rc = fuse_setattr_held(1, &attr, FUSE_SET_ATTR_SIZE, NULL, &reply);
    printf("c applied, no cached row, read answers: rc=%d size=%lld reads=%d\n", rc, (long long)reply.st_size, getattr_calls);
    assert(rc == 0 && reply.st_size == 777 && getattr_calls == 1);
    /* Arm d: applied, no cached row, the read fails: its own errno (not a success with no attributes). */
    getattr_rc = -EIO; getattr_calls = 0;
    rc = fuse_setattr_held(1, &attr, FUSE_SET_ATTR_SIZE, NULL, &reply);
    printf("d applied, no cached row, read fails: rc=%d\n", rc);
    assert(rc == -EIO && getattr_calls == 1);
    /* Arm e: SIZE with MODE, applied, cached row: reply from the row. */
    local_rc = EFS_OK; getattr_rc = -EIO; getattr_calls = 0; end_rc = EFS_OK;
    rc = fuse_setattr_held(1, &attr, FUSE_SET_ATTR_SIZE | FUSE_SET_ATTR_MODE, NULL, &reply);
    printf("e SIZE+MODE, applied, cached row: rc=%d size=%lld reads=%d\n", rc, (long long)reply.st_size, getattr_calls);
    assert(rc == 0 && reply.st_size == 100 && getattr_calls == 0);
    /* Arm f: SIZE with MODE, applied, the barrier's end fails afterwards: the call stands. */
    end_rc = EFS_ERR_BUSY;
    rc = fuse_setattr_held(1, &attr, FUSE_SET_ATTR_SIZE | FUSE_SET_ATTR_MODE, NULL, &reply);
    printf("f SIZE+MODE, applied, barrier end fails: rc=%d\n", rc);
    assert(rc == 0);
    /* Arm g: no SIZE, the barrier's end fails: the failure stands (nothing was cut). */
    rc = fuse_setattr_held(1, &attr, FUSE_SET_ATTR_MODE, NULL, &reply);
    printf("g MODE only, barrier end fails: rc=%d\n", rc);
    assert(rc == -EIO);
    puts("K510 truncate attributes: an applied truncate is not failed by its reply read or its barrier end PASS");
    return 0;
}
'''
flags = ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
         '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
         '-I' + str(root / 'src/client/efs_fuse'), '-DEFS_WAIT_HOOKS',
         '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k510-attr-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'test')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags +
                   [str(p), str(root / 'src/client/progress.c'), gc, '-pthread', '-o', exe],
                   check=True)
    subprocess.run(wrap() + [exe], check=True, timeout=30)
