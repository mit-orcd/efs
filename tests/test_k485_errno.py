#!/usr/bin/env python3
"""K485: a forced pull that fails (EFS_ERR_BUSY at a deadline, EFS_ERR_NET) never gives a program EBUSY.

The real efs_client_read_open() (read.c), efs_rc_to_errno() (namespace.c), fuse_write_errno() and fuse_fsync_run()
(efs_fuse/write.c) run with the step below them failing; the printed number is what the FUSE reply carries. close()
is a source check: efs_fuse_flush_ino() answers -EIO for every failure but the quota.
"""
from k559_stubs import STUB as K559
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from sanitize_env import cflags, wrap  # noqa: E402

read = (root / 'src/client/read.c').read_text()
ns = (root / 'src/client/efs_fuse/namespace.c').read_text()
write = (root / 'src/client/efs_fuse/write.c').read_text()


def line(s, head):
    a = s.index('\n' + head) + 1
    return s[a:s.index('\n', a) + 1]


def cut(s, head):
    a = s.index('\n' + head) + 1
    return s[a:s.index('\n}\n', a) + 3]


close = cut(write, 'int efs_fuse_flush_ino(')
assert 'if (rc != EFS_ERR_QUOTA)\n            return -EIO;' in close, 'close'

program = r'''
#include <errno.h>
#include <stdio.h>
#include <fcntl.h>
#include <string.h>
#include "efs/common.h"
#include "efs/metadata.h"
#define EFS_METRIC_SCOPE(x)
typedef uint64_t fuse_ino_t;
struct fuse_file_info { int flags; };
struct efs_wait_scope { int none; };
static efs_ino_t efs_client_strict_ino;
static int efs_client_read_right;
static uint64_t efs_client_read_began;
static void efs_client_map_opened(efs_ino_t ino) { (void)ino; }
static int fail, cancelled;
/* The clock read_timing_end() reads for its slow-read line, and the record's cancel (progress.c): no record here. */
static uint64_t efs_wait_now_ms(void) { return 0; }
static int efs_wait_cancelled(void) { return cancelled; }
static uint32_t data_chunk_size(void) { return 1 << 17; }
static int efs_client_other_cluster(void) { return 0; }
static int efs_write_extent_valid(uint64_t o, uint64_t s, uint32_t c) { (void)o; (void)s; (void)c; return EFS_OK; }
static int efs_client_read(efs_ino_t i, uint64_t o, size_t s, char *b, size_t *n) { (void)i; (void)o; (void)s; (void)b; (void)n; return EFS_ERR_NO_QUORUM; }
static int read_open_view(efs_ino_t i, uint64_t o, size_t s, struct efs_inode *r, int *l) { (void)i; (void)o; (void)s; (void)r; *l = 0; return EFS_OK; }
static int client_read_run(efs_ino_t i, uint64_t o, size_t s, char *b, size_t *n, int *m, const struct efs_inode *r) {
    (void)i; (void)o; (void)s; (void)b; (void)n; (void)m; (void)r; return fail;
}
static efs_ino_t efs_file_ino(struct fuse_file_info *fi, efs_ino_t i) { (void)fi; return i; }
static uint64_t stats_now_ms(void) { return 0; }
static int efs_wb_inode_stalled(efs_ino_t i) { (void)i; return 0; }
static int efs_append_flush_report(const char *w, efs_ino_t i) { (void)w; (void)i; return fail; }
static int efs_file_sync_error(struct fuse_file_info *f, efs_ino_t i, int s, int rc) { (void)f; (void)i; (void)s; return rc; }
static uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
static void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t d) { (void)s; (void)d; }
static void efs_wait_scope_leave(struct efs_wait_scope *s) { (void)s; }
static int efs_client_data_commit(efs_ino_t i) { (void)i; return EFS_OK; }
static void efs_fuse_log_err(const char *w, int rc, efs_ino_t i, uint64_t o, size_t s, const char *n) {
    (void)w; (void)rc; (void)i; (void)o; (void)s; (void)n;
}
''' + K559 + line(read, 'static __thread uint64_t t_lost_since;') \
    + read[read.index('\nstruct read_timing {') + 1:read.index('\n', read.index('efs_wait_now_ms(), 0}')) + 1] \
    + line(read, '#define READ_CHANGED ') + line(read, '#define READ_SNAPSHOT_ROUNDS ') \
    + cut(read, 'int efs_client_read_open(') + cut(ns, 'int efs_rc_to_errno(') + cut(write, 'static int fuse_write_errno(') \
    + cut(write, 'static int fuse_fsync_run(fuse_ino_t ino, int isdatasync,\n                          struct fuse_file_info *fi, const char *caller)\n{') + r'''
int main(void) {
    const int fails[] = { EFS_ERR_BUSY, EFS_ERR_NET };
    struct fuse_file_info fi = { 0 };
    int bad = 0;
    for (int k = 0; k < 2; k++) {
        char buf[16];
        size_t n;
        fail = fails[k];
        int r = efs_rc_to_errno(efs_client_read_open(7, 0, sizeof(buf), buf, &n));
        /* write(): the namespace mapper's answer goes through write()'s own */
        int w = fuse_write_errno(efs_rc_to_errno(fail), &fi);
        int s = fuse_fsync_run(7, 0, &fi, "fsync");
        printf("rc=%d read=%d write=%d fsync=%d\n", fail, r, w, s);
        bad |= r != -EIO || w != -EIO || s != -EIO;
    }
    char buf[16];
    size_t n;
    cancelled = 1;
    int c = efs_rc_to_errno(efs_client_read_open(7, 0, sizeof(buf), buf, &n));
    printf("cancelled read=%d\n", c);
    return bad || c != -EIO;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k485-errno-') as d:
    d = Path(d)
    (d / 'test.c').write_text(program)
    subprocess.run(['cc'] + cflags() + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wno-unused-function',
                                        '-I' + str(root / 'include'), str(d / 'test.c'), '-o', str(d / 'test')],
                   check=True)
    r = subprocess.run(wrap() + [str(d / 'test')], capture_output=True, text=True, timeout=60)
    print(r.stdout, end='')
    print('K485 errno: %s' % ('PASS' if r.returncode == 0 else 'FAIL (rc=%d)' % r.returncode))
    sys.exit(r.returncode != 0)
