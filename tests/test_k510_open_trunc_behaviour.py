#!/usr/bin/env python3
"""K510 behaviour unit, site 2: open(O_TRUNC). Sliced C, no host.

Real: ll_open_run (the entry, under LL_REQUEST), efs_fuse_open_ino, the start of efs_fuse_open_ino_run (its text
from the function header down to the statement after the O_TRUNC block, closed there), efs_fuse_truncate_ino and
efs_fuse_truncate_run (namespace.c). The rest of efs_fuse_open_ino_run is not reached in these cases (the truncate
fails first), so it is not sliced in. Stubbed: the open-call parking, the .efs and virtual-file helpers, the access
helpers, and the RPC leaf efs_client_truncate, a send loop.

Cases (open(path, O_WRONLY | O_TRUNC) on a regular file):
  A  held: the holder answers BUSY every second and never releases. Expect EIO at 30 s, not at 8 s.
  B  silent: no answer. Expect EIO at 30 s.
  C  silent, killed 1 s in. Expect the call to end within 1 s of the kill.

Expected RED on e5eb20f081f8: efs_fuse_truncate_ino sets its own 8 s clock and busy end, and ll_open_run's scope does
not bind it. Expected PASS on the fixed tree.

Usage: python3 test_k510_open_trunc_behaviour.py [TREE]
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from sanitize_env import cflags, wrap
import k510_site as K

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
T = K.tree_text(root)
ll = T['ll']
PRE = K.COMMON_HEAD + K.request_end_c(T['progress']) + r'''
#include <fcntl.h>
#include <unistd.h>
struct fuse_ctx {uint32_t uid, gid; int pid;};
struct open_call {fuse_req_t req; int parked;};
#define FUSE_SET_ATTR_SIZE (1<<3)
int efs_fuse_truncate_ino(fuse_ino_t, off_t, struct fuse_file_info *);
static int truncate_same_size_own(fuse_ino_t, const struct efs_inode *, off_t, struct fuse_file_info *);
static int efs_fuse_truncate_run(fuse_ino_t, off_t, struct fuse_file_info *);
int efs_fuse_open_ino(fuse_ino_t ino, struct fuse_file_info *fi);
static int efs_fuse_open_ino_run(fuse_ino_t ino, struct fuse_file_info *fi);
static void efs_open_call_begin(struct open_call *c){(void)c;}
static int efs_open_call_parked(struct open_call *c, fuse_ino_t ino, void *a, struct fuse_file_info *fi, void *b){(void)c;(void)ino;(void)a;(void)fi;(void)b;return 0;}
static void efs_client_stage_pin(efs_ino_t ino){(void)ino;}
static void efs_client_stage_unpin(efs_ino_t ino){(void)ino;}
static int virt_kind(uint64_t ino){(void)ino;return 0;}
static int fuse_kill_privileges(uint64_t ino){(void)ino;return 0;}
static int efs_append_flush_report(const char *c,uint64_t ino){(void)c;(void)ino;return 0;}
static int efs_client_stat_refresh(uint64_t ino,struct efs_inode *row){row->ino=ino;row->mode=S_IFREG;row->size=100;return 0;}
static int efs_client_stat_ino(uint64_t ino,struct efs_inode *row){return efs_client_stat_refresh(ino,row);}
static int efs_client_stat_open(uint64_t ino,struct efs_inode *row){return efs_client_stat_refresh(ino,row);}
int efs_metadata_local(struct efs_metadata_barrier *b, const struct efs_inode *row){(void)b;(void)row;return EFS_ERR_IO;}
static int check_access(const struct efs_inode *row,uint32_t uid,uint32_t gid,int m){(void)row;(void)uid;(void)gid;(void)m;return 0;}
static const struct fuse_ctx *ll_ctx(void){return NULL;}
static int fuse_open_access_mask(int flags){return (flags & O_ACCMODE) == O_RDONLY ? R_OK : W_OK;}
static int open_gone_errno(int rc,efs_ino_t ino){(void)rc;(void)ino;return -ENOENT;}
static int efs_file_open(struct fuse_file_info *fi, efs_ino_t ino){(void)fi;(void)ino;return 0;}
static int vq_lookup(fuse_ino_t ino, efs_ino_t *dir, char *term, size_t n){(void)ino;(void)dir;(void)term;(void)n;return -1;}
static int command_script(const char *t){(void)t;return 0;}
static int virtual_access(efs_ino_t d){(void)d;return 0;}
static int virtual_file_open(struct fuse_file_info *fi, fuse_ino_t ino, const char *s, size_t n){(void)fi;(void)ino;(void)s;(void)n;return 0;}
static void fuse_fi_direct_io(struct fuse_file_info *fi){(void)fi;}
static int find_res_open(struct fuse_file_info *fi, fuse_ino_t ino, efs_ino_t d, const char *q, const char *t){(void)fi;(void)ino;(void)d;(void)q;(void)t;return 0;}
static void fuse_reply_err(fuse_req_t req,int err){(void)req;reply_err=err;reply_at=now;}
static void fuse_reply_entry(fuse_req_t req,const void *e){(void)req;(void)e;}
static void lookup_pin_open_done(fuse_req_t req,int rc){(void)req;(void)rc;}
int efs_fuse_release_ino(fuse_ino_t ino,struct fuse_file_info *fi){(void)ino;(void)fi;return 0;}
static int fuse_reply_open(fuse_req_t req,const struct fuse_file_info *fi){(void)req;(void)fi;return 0;}
int efs_metadata_end(struct efs_metadata_barrier *b);
/* The RPC leaf: one second per step. BUSY answers are not progress; the layer ends the call at its end. */
/* leaf_mode 0: a spent bound gives EIO (a member held or silent). 1: a spent bound gives BUSY (the connection pool's
 * checkout deadline, the case seen today). 2: a real refusal: BUSY at refuse_at, before any bound. */
static int leaf_mode;
static uint64_t refuse_at;
static int efs_client_truncate(efs_ino_t ino, uint64_t size){
    (void)ino;(void)size;
    for (;;) {
        if (leaf_mode == 2 && now >= refuse_at) return EFS_ERR_BUSY;
        if (efs_client_rpc_past_deadline()) return leaf_mode == 1 ? EFS_ERR_BUSY : EFS_ERR_IO;
        if (release_at && now >= release_at) return EFS_OK;
        now += 1000;
    }
}
'''
_open = ll.index('static int efs_fuse_open_ino_run(')   # the anchors below are searched from this header on
OPEN_RUN_BODY = ll[ll.index('    struct efs_inode row;\n    int lrc', _open):]
OPEN_RUN_BODY = OPEN_RUN_BODY[:OPEN_RUN_BODY.index('    if (fi && !efs_mode_is_dir(row.mode)) {\n        int frc')]
OPEN_RUN = ('static int efs_fuse_open_ino_run(fuse_ino_t ino, struct fuse_file_info *fi)\n{\n    int vk = virt_kind(ino);\n'
           '    if (vk == 2 || vk == 4)\n        return -EISDIR;\n' + OPEN_RUN_BODY + '    return 0;\n}\n')
FUNCS = (K.function(ll, 'fuse_stat_errno') + K.function(ll, 'efs_rc_to_errno') +
         K.function(ll, 'efs_fuse_open_ino') + OPEN_RUN + K.function(ll, 'll_finish_open') +
         K.function(ll, 'efs_fuse_truncate_ino') + K.function(ll, 'efs_fuse_truncate_run') +
         K.function(ll, 'truncate_same_size_own') + K.function(ll, 'll_open_run'))
CODE = PRE + K.ll_scope_c(ll) + FUNCS + r'''
static int fail;
static void run(const char *name, uint64_t held_until, uint64_t kill, int hold_silent,
                uint64_t lo, uint64_t hi, int want_err){
    now = 100; deadline = 0; reply_at = 0; reply_err = -999;
    kill_at = kill; release_at = held_until; silent = hold_silent;
    struct fuse_file_info fi = {0, O_WRONLY | O_TRUNC};
    ll_open_run((fuse_req_t)1, 42, &fi);
    uint64_t took = reply_at - 100;
    int ok = took >= lo && took <= hi && reply_err == want_err;
    printf("%s: ended at %llu ms, reply %d (expected %llu..%llu ms, reply %d): %s\n", name,
           (unsigned long long)took, reply_err, (unsigned long long)lo, (unsigned long long)hi, want_err,
           ok ? "PASS" : "RED");
    if (!ok) fail = 1;
}
int main(void){
    run("A open O_TRUNC, held with BUSY, never released", 0, 0, 0, 30000, 30000, EIO);
    run("B open O_TRUNC, silent", 0, 0, 1, 30000, 30000, EIO);
    run("C open O_TRUNC, killed 1 s in", 0, 100+1000, 1, 1000, 2000, EIO);
    leaf_mode = 1;
    run("D open O_TRUNC, bound spent, checkout BUSY (today's EBUSY)", 0, 0, 0, 30000, 30000, EIO);
    leaf_mode = 2; refuse_at = 1100;
    run("E open O_TRUNC, refused outright (BUSY at 1 s), answers EIO", 0, 0, 0, 1000, 2000, EIO);
    leaf_mode = 0;
    printf("K510 open(O_TRUNC) units %s\n", fail ? "RED" : "PASS");
    return fail;
}
'''


# ftruncate()/truncate() answer at the request; utimensat() alone keeps 1.0.1's answer (its EBUSY is K541's, 1.0.3).
LL = (root / 'src/client/efs_fuse/ll_run.c').read_text()
_a = LL.index('void ll_setattr_run(')
SETATTR_CODE = r'''
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <efs/write_extent.h>
static uint32_t fuse_chunk_size(void) { return EFS_DEFAULT_CHUNK_SIZE; }
int efs_chunk_size_valid(uint32_t cs) { return cs == EFS_DEFAULT_CHUNK_SIZE; }
typedef void *fuse_req_t; typedef uint64_t fuse_ino_t, efs_ino_t;
struct fuse_file_info { int flags; };
struct efs_inode { uint64_t size; };
enum { FUSE_SET_ATTR_MODE=1, FUSE_SET_ATTR_SIZE=8, FUSE_SET_ATTR_ATIME=16, FUSE_SET_ATTR_MTIME=32,
       FUSE_SET_ATTR_ATIME_NOW=128, FUSE_SET_ATTR_MTIME_NOW=256 };
#define LL_REPLACED(req, ino) (void)0
#define LL_REQUEST(q) int q = 0; (void)q
static fuse_req_t t_req; static uint64_t ll_t0; static int replied;
static uint64_t stats_now_ms(void) { return 0; }
static int efs_client_stat_ino(efs_ino_t i, struct efs_inode *r) { (void)i; r->size = 0; return EFS_OK; }
static int efs_fuse_setattr_ino(fuse_ino_t i, struct stat *a, int s, struct fuse_file_info *f, struct stat *o)
{ (void)i; (void)a; (void)s; (void)f; (void)o; return -EBUSY; }
static void fuse_reply_err(fuse_req_t r, int e) { (void)r; replied = e; }
static void fuse_reply_attr(fuse_req_t r, struct stat *s, double t) { (void)r; (void)s; (void)t; }
static void ll_inval_inode(fuse_ino_t i, off_t a, off_t b) { (void)i; (void)a; (void)b; }
''' + LL[_a:LL.index('\n}', _a) + 2] + r'''
int main(void) {
    struct stat attr; memset(&attr, 0, sizeof(attr));
    int fail = 0;
    struct { const char *name; int set, want; } c[] = {
        { "ftruncate()", FUSE_SET_ATTR_SIZE, EIO },
        { "truncate with mtime", FUSE_SET_ATTR_SIZE | FUSE_SET_ATTR_MTIME, EIO },
        { "utimensat() alone, as 1.0.1", FUSE_SET_ATTR_ATIME_NOW | FUSE_SET_ATTR_MTIME, EBUSY } };
    for (int i = 0; i < 3; i++) {
        replied = 0;
        ll_setattr_run((fuse_req_t)1, 42, &attr, c[i].set, NULL);
        printf("setattr %s: reply %d (want %d): %s\n", c[i].name, replied, c[i].want, replied == c[i].want ? "PASS" : "RED");
        fail |= replied != c[i].want;
    }
    return fail;
}
'''


def setattr_replies():
    with tempfile.TemporaryDirectory(prefix='efs-k510-setattr-') as d:
        p = Path(d) / 'test.c'
        p.write_text(SETATTR_CODE)
        exe = p.with_suffix('')
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wno-unused-function', '-I' + str(root / 'include'), str(p), '-o', str(exe)], check=True)
        return subprocess.run([str(exe)], timeout=20).returncode


def build_and_run():
    with tempfile.TemporaryDirectory(prefix='efs-k510-open-trunc-') as d:
        p = Path(d) / 'test.c'
        p.write_text(CODE)
        exe = p.with_suffix('')
        subprocess.run(['cc'] + cflags() + ['-O2', '-Wall', '-Wno-unused-function',
                        '-I' + str(root / 'tests'), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), '-I' + str(root / 'src/client/efs_fuse'),
                        str(p), '-o', str(exe)], check=True)
        return subprocess.run(wrap() + [str(exe)], timeout=20).returncode


if __name__ == '__main__':
    sys.exit(build_and_run() | setattr_replies())
