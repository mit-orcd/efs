#!/usr/bin/env python3
"""K398: an fsync() or close() that is running when the fence comes does not return 0.

The real ll_fsync_run, efs_fuse_fsync_ino, fuse_fsync_run, ll_flush_run and efs_fuse_flush_ino. The flush succeeds and
the fence arrives during the data commit (fsync) or during the report (close). The controls run with no fence.
K551: advance the fake clock during flush (including REPORT) and data commit separately.
"""
from pathlib import Path
import re, subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
ll = (root / 'src/client/efs_fuse/ll_run.c').read_text()
wr = (root / 'src/client/efs_fuse/write.c').read_text()


def cut(src, head):
    a = src.rindex(head)
    return src[a:src.index('\n}\n', a) + 3]


macro = re.search(r'(?m)^#define LL_REPLACED\(.*\\\n.*\n', ll).group(0)
code = r'''
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
typedef uint64_t fuse_ino_t, efs_ino_t;
typedef void *fuse_req_t;
struct fuse_file_info { int flags; };
struct efs_wait_scope { int x; };
enum { EFS_OK = 0, EFS_ERR_QUOTA = 99, EFS_ERR_FENCED, EFS_ERR_IO };
static int arrive_close;
static int arrive, gone, replied = -1;
static void *t_req;
static uint64_t ll_t0;
static int virt_kind(fuse_ino_t i){(void)i;return 0;}
int efs_client_other_cluster(void){return gone;}
int efs_client_session_fenced(void){return gone;}
static void fuse_reply_err(fuse_req_t r, int e){(void)r;replied=e;}
static uint64_t now, flush_cost, commit_cost;
static uint64_t stats_now_ms(void){return now;}
static efs_ino_t efs_file_ino(struct fuse_file_info *f, efs_ino_t i){(void)f;return i;}
static int efs_wb_inode_stalled(efs_ino_t i){(void)i;return 0;}
static int efs_append_flush_report(const char *c, efs_ino_t i){(void)c;(void)i;now+=flush_cost;if(arrive_close)gone=1;return EFS_OK;}
static int efs_delegation_shared_write_failed(struct fuse_file_info *f, struct efs_wait_scope *s){(void)f;(void)s;return 0;}
struct { efs_ino_t ino; } efs_last_unknown_report;
static int efs_file_sync_error_detail(struct fuse_file_info *f, efs_ino_t i, int s, int rc, int *w){(void)f;(void)i;(void)s;*w=0;return rc;}
static void efs_delegation_flush_unknown(struct fuse_file_info *f, uint64_t c){(void)f;(void)c;}
struct efs_file_handle { int read_only; };
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *f){(void)f;return 0;}
static int efs_fuse_plock_flush(fuse_ino_t i, struct fuse_file_info *f){(void)i;(void)f;return 0;}
static int efs_file_sync_error(struct fuse_file_info *f, efs_ino_t i, int s, int rc){(void)f;(void)i;(void)s;return rc;}
static uint64_t efs_client_rpc_deadline_ms(void){return 0;}
static void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t d){(void)s;(void)d;}
static void efs_wait_scope_leave(struct efs_wait_scope *s){(void)s;}
static int efs_client_data_commit(efs_ino_t i){(void)i;now+=commit_cost;gone=arrive;return EFS_OK;}
static void efs_fuse_log_err(const char *a,int b,fuse_ino_t c,int d,int e,const char *f){(void)a;(void)b;(void)c;(void)d;(void)e;(void)f;}
static void fuse_interrupt_watch(void){}
static int fuse_interrupt_end(int rc){return rc;}
static uint64_t efs_delegation_flush_begin(struct fuse_file_info *f){(void)f;return 0;}
static void lookup_memo_mutation_begin(void){}
static void lookup_memo_mutation_end(void){}
''' + macro + cut(wr, 'static int fuse_fsync_run(') + cut(wr, 'int efs_fuse_fsync_ino(') + cut(ll, 'void ll_fsync_run(') + cut(wr, 'int efs_fuse_flush_ino(') + cut(ll, 'void ll_flush_run(') + r'''
int main(void){
    struct fuse_file_info fi = {0};
    flush_cost = 37; commit_cost = 62; /* 99 ms stays quiet */
    ll_fsync_run(0, 2, 0, &fi);
    if (replied) return 2;
    commit_cost = 63; replied = -1; /* threshold, then a slow fenced call */
    ll_fsync_run(0, 2, 0, &fi);
    if (replied) { printf("control broke: %d\n", replied); return 2; }
    arrive = 1; replied = -1;
    ll_fsync_run(0, 2, 0, &fi);
    printf("%s fsync() running when the fence comes returns errno %d\n", replied == EIO ? "ok " : "RED", replied);
    int bad = replied != EIO;
    arrive = 0; gone = 0; replied = -1;
    ll_flush_run(0, 2, &fi);
    if (replied) { printf("close control broke: %d\n", replied); return 2; }
    arrive_close = 1; replied = -1;
    ll_flush_run(0, 2, &fi);
    printf("%s close() running when the fence comes returns errno %d\n", replied == EIO ? "ok " : "RED", replied);
    return bad || replied != EIO;
}
'''
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-Wall', str(p), '-o', d + '/t'], check=True)
    result = subprocess.run([d + '/t'], stderr=subprocess.PIPE, text=True)
    sys.stderr.write(result.stderr)
    if result.returncode:
        sys.exit(result.returncode)
    lines = [line for line in result.stderr.splitlines() if 'fsync-split ' in line]
    assert lines == ['fsync-split ino=2 flush_ms=37 commit_ms=63 rc=0'], lines
