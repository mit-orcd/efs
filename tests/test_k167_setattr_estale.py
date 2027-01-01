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
from csrc import root
s = csrc.module('efs_fuse')
assert 'static int setattr_gone_by_path(' in s, \
    'no setattr_gone_by_path: a chmod, chown or utimens by path of a removed inode answers ENOENT'
a = s.index('static int setattr_gone_by_path(')
b = s.index('int efs_fuse_setattr_ino(')
fn = s[a:s.index('\n}\n', b) + 3]
start = s.index('int efs_fuse_getattr_paused(')
paused = s[start:s.index('\n}\n', start) + 3]
c0 = s.index('\nint check_access(const struct efs_inode *ino, uid_t uid, gid_t gid,\n') + 1  # the definition, not the prototype
CA = s[s.index('\nint check_mode(const struct efs_inode') + 1:s.index('\n}\n', c0) + 3]
ac_at=s.index('static int access_capable(')
ac=s[ac_at:s.index('\n}\n',ac_at)+3]
CA = ac + CA
PRE = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include "efs_fuse/delegation.h"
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
#define CAP_CHOWN 0
#define CAP_DAC_OVERRIDE 1
#define CAP_DAC_READ_SEARCH 2
#define CAP_FOWNER 3
#define CAP_FSETID 4
/* K450: stands for /proc; here uid 0 has every capability (tests/test_k450_capable.py runs the real one). */
static int capable; /* a non-root caller holding the capability */
static int __attribute__((unused)) caller_capable(int c,long long u,long long g){(void)c;(void)u;(void)g;return context.uid==0||capable;}
#define FUSE_SET_ATTR_MODE 1
#define FUSE_SET_ATTR_UID 2
#define FUSE_SET_ATTR_GID 4
#define FUSE_SET_ATTR_SIZE 8
#define FUSE_SET_ATTR_ATIME 16
#define FUSE_SET_ATTR_MTIME 32
#define FUSE_SET_ATTR_ATIME_NOW 64
#define FUSE_SET_ATTR_MTIME_NOW 128
static unsigned trunc_calls, timestamp_calls, chown_calls;
static int cache_miss; /* the cached row after an applied cut is missing (the reply then reads) */
static int virt_kind(fuse_ino_t i) { (void)i;return 0; }
static uint64_t efs_client_metadata_seq;
static uint64_t now_ms=1000, deadline, expected_deadline;
static int deadline_checks, deadline_visits, refresh_error;
static uint64_t stats_now_ms(void) { return now_ms; }
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
static void efs_client_rpc_set_deadline_ms(uint64_t end) { deadline=end; }
static uint64_t busy_end,busy_seen;
static void efs_client_rpc_set_busy_end_ms(uint64_t e){busy_end=e;if(e)busy_seen=e;}
static void check_deadline(void) {
    if (deadline_checks) {
        assert(deadline==expected_deadline);
        ++deadline_visits;
        ++now_ms; /* later stages must keep the original absolute ceiling */
    }
}
static int holding, reply_error, end_error, reply_reads;
static struct { unsigned export_id; } g_client = { 19 };
static int wrong_file, wrong_gen;
static int efs_client_rpc_getattr(unsigned ex,efs_ino_t ino,struct efs_inode *row) {
    check_deadline();
    assert(holding && !efs_client_metadata_seq && ino==7 && ex==19);
    reply_reads++;
    *row=(struct efs_inode){.ino=wrong_file ? 8 : ino,.generation=wrong_gen ? 2 : 1,.size=7};
    return reply_error;
}
static int fuse_stat_errno(int rc) { assert(rc==EFS_ERR_IO || rc==EFS_ERR_NOT_FOUND || rc==-99);return rc == EFS_ERR_NOT_FOUND ? -ENOENT : -EIO; }
static struct efs_inode held = {.ino=7,.mode=0100666,.uid=100,.gid=100};
static int r_getattr;
static int efs_client_rpc_getattr_permissions(unsigned e, efs_ino_t i, struct efs_inode *r) { (void)e; (void)i; *r = held; return r_getattr; }
static gid_t supp = (gid_t)-1; /* the caller's one supplementary group, (gid_t)-1 for none */
static int caller_in_group(gid_t g) { return g == supp; }
#define caller_in_inode_group(g) caller_in_group(g)
#define check_chown_perm(row, uid, gid) 0
static int efs_client_chmod_chown(efs_ino_t i, uint32_t m, uid_t u, gid_t g) {
    assert(i==7 && holding && efs_client_metadata_seq);
    (void)m; (void)u; (void)g; return EFS_OK;
}
static void getattr_note_row(const struct efs_inode *r){assert(holding && r->ino==7 && r->generation==1);}
static void fill_stat_from_inode(struct stat *s,const struct efs_inode *r){s->st_size=r->size;}
static int efs_fuse_getattr_ino(fuse_ino_t ino,struct stat *reply,struct fuse_file_info *fi) {
    check_deadline();
    (void)fi;assert(ino==7 && !holding);reply->st_size=7;return reply_error;
}
static int efs_client_stat_refresh(efs_ino_t i,struct efs_inode *row) {
    check_deadline();
    assert(i==7);*row=(struct efs_inode){.ino=i,.generation=1,.mode=S_IFREG|0644};return refresh_error;
}
int efs_metadata_begin(struct efs_metadata_barrier *b,const struct efs_inode *row,int reading) {
    check_deadline();
    assert(row->ino==7 && !reading && !efs_client_metadata_seq);assert(!holding);holding=1;b->id.seq=1;b->ino=row->ino;b->generation=row->generation;return EFS_OK;
}
int efs_metadata_end(struct efs_metadata_barrier *b) {
    check_deadline();
    assert(holding && b->id.seq==1 && !efs_client_metadata_seq);holding=0;return end_error;
}
static int efs_rc_to_errno(int rc) { assert(rc==EFS_OK || rc==EFS_ERR_IO);return rc ? -EIO : 0; }
static int r_chmod, r_chown, r_trunc, r_utimens, compound_step;
static int applied_cut; /* this call's cut applied: its reply row is cached (resize_file upserts it, 111552d8e4) */
/* ops.c:1516-1525: EFS_OK with the cached row, else NOT_FOUND */
int efs_client_stat_local(efs_ino_t i, struct efs_inode *out)
{ if (!applied_cut || cache_miss) return EFS_ERR_NOT_FOUND; *out = (struct efs_inode){.ino=i,.generation=1,.mode=S_IFREG|0644}; return EFS_OK; }
int efs_fuse_chmod_ino(fuse_ino_t i, mode_t m) { check_deadline(); (void)i; (void)m; return r_chmod; }
int efs_fuse_chown_ino(fuse_ino_t i, uid_t u, gid_t g) {
    check_deadline(); ++chown_calls;
    if (compound_step) {
        assert(compound_step==1 && holding && efs_client_metadata_seq && i==7 && u==73 && g==81);
        ++compound_step;
    }
    return r_chown;
}
int efs_fuse_truncate_ino(fuse_ino_t i, off_t n, struct fuse_file_info *f) { check_deadline(); (void)i; (void)n; (void)f; ++trunc_calls; applied_cut = !r_trunc; return r_trunc; }
int efs_fuse_utimens_ino(fuse_ino_t i, const struct timespec tv[2]) {
    ++timestamp_calls;
    check_deadline();
    if (compound_step) {
        assert(compound_step==2 && holding && efs_client_metadata_seq && i==7);
        assert(tv[0].tv_sec==123 && tv[0].tv_nsec==456 && tv[1].tv_nsec==UTIME_NOW);
        ++compound_step;
    }
    return r_utimens;
}
'''
MAIN = r'''
static int go(int set, int c, int o, int t, int u, int handle)
{
    struct stat st = {0}; struct fuse_file_info fi = {5};
    trunc_calls = timestamp_calls = chown_calls = 0; applied_cut = 0;
    r_chmod = c; r_chown = o; r_trunc = t; r_utimens = u;
    struct stat reply={0};
    int rc=efs_fuse_setattr_ino(7, &st, set, handle ? &fi : 0, &reply);
    assert(!holding && (rc || reply.st_size==((set & FUSE_SET_ATTR_SIZE) && applied_cut ? st.st_size : 7) /* an applied SIZE answers from its cached row (lookup.c size_applied_reply) */));return rc;
}
int main(void)
{
    /* no handle: what Linux sends for a chmod, chown or utimens, by path or by descriptor */
    assert(go(FUSE_SET_ATTR_MODE, -ENOENT, 0, 0, 0, 0) == -ESTALE);
    assert(go(FUSE_SET_ATTR_UID, 0, -ENOENT, 0, 0, 0) == -ESTALE);
    assert(go(FUSE_SET_ATTR_MTIME, 0, 0, 0, -ENOENT, 0) == -ESTALE);
    /* a handle comes with an ftruncate; a mode beside its size (a set-id file, if the kernel keeps the bit killing) */
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_SIZE, -EPERM, 0, -ENOENT, 0, 1) == -ENOENT);
    /* K510 (D64): the SIZE path sets no busy end of its own; the request's end bounds it */
    assert(busy_seen==0 && !busy_end);
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_SIZE, -EPERM, 0, 0, 0, 1) == 0);
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_SIZE, -EPERM, 0, -EACCES, 0, 0) == -EACCES);
    context.uid=0;assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_SIZE, -EIO, 0, 0, 0, 1)==-EIO);context.uid=100;
    assert(go(FUSE_SET_ATTR_MODE, -ENOENT, 0, 0, 0, 1)==-ENOENT);
    assert(go(FUSE_SET_ATTR_MODE, -EPERM, 0, 0, 0, 0) == -EPERM);
    r_getattr=EFS_ERR_NOT_FOUND;
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_UID, 0, 0, 0, 0, 0)==-ESTALE);
    r_getattr=0;
    assert(go(FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_GID, 0, 0, 0, 0, 0)==0);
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
    context.uid = 300; capable = 1;
    assert(go(A | M, 0, 0, 0, 0, 0) == 0);                      /* CAP_FOWNER without uid 0 */
    capable = 0;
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
    held = (struct efs_inode){.ino=7,.mode=0100666,.uid=100,.gid=100}; context.uid = 100;
    int n=reply_reads;
    assert(go(FUSE_SET_ATTR_MTIME,0,0,0,0,0)==0 && reply_reads==n+1);
    end_error=EFS_ERR_IO;
    n=reply_reads;
    assert(go(FUSE_SET_ATTR_MODE,-EPERM,0,0,0,0)==-EPERM && !holding && reply_reads==n);
    end_error=0;
    struct stat attrs={0}, reply={0};
    attrs.st_uid=73;attrs.st_gid=81;attrs.st_atim=(struct timespec){123,456};
    compound_step=1;
    assert(efs_fuse_setattr_ino(7,&attrs,FUSE_SET_ATTR_UID|FUSE_SET_ATTR_GID|
                               FUSE_SET_ATTR_ATIME|FUSE_SET_ATTR_MTIME_NOW,NULL,&reply)==0);
    assert(compound_step==3 && !holding && reply_reads==n+1 && reply.st_size==7);
    compound_step=0;
    wrong_gen=1;end_error=EFS_ERR_IO;
    assert(go(FUSE_SET_ATTR_MTIME,0,0,0,0,0)==-ESTALE && !holding);
    wrong_gen=0;wrong_file=1;
    assert(go(FUSE_SET_ATTR_MTIME,0,0,0,0,0)==-ESTALE && !holding);
    wrong_file=0;reply_error=EFS_ERR_IO;
    assert(go(FUSE_SET_ATTR_MTIME,0,0,0,0,0)==-EIO && !holding);
    reply_error=0;
    assert(go(FUSE_SET_ATTR_MTIME,0,0,0,0,0)==-EIO && !holding);
    end_error=0;
    /* Pure and compound SIZE share the truncate budget, including reply
     * discovery and END. Other attributes preserve their caller's ceiling. */
    const int flags[]={FUSE_SET_ATTR_SIZE,FUSE_SET_ATTR_SIZE|FUSE_SET_ATTR_MTIME_NOW,
        FUSE_SET_ATTR_SIZE|FUSE_SET_ATTR_MODE,FUSE_SET_ATTR_SIZE|FUSE_SET_ATTR_UID|FUSE_SET_ATTR_ATIME,
        FUSE_SET_ATTR_MTIME};
    const uint64_t ceilings[]={0,1200,999,50000};
    deadline_checks=1;
    for (unsigned i=0;i<sizeof(flags)/sizeof(flags[0]);i++)
        for (unsigned j=0;j<sizeof(ceilings)/sizeof(ceilings[0]);j++) {
            now_ms=1000;deadline=ceilings[j];deadline_visits=0;
            expected_deadline=deadline; /* K510 (D64): no clock of the setattr path; the request's end is kept as it is */
            assert(go(flags[i],0,0,0,0,1)==0);
            /* an applied SIZE answers from its cached row: the cut is the only deadline visit (lookup.c size_applied_reply, 111552d8e4) */
            assert(deadline==ceilings[j] && deadline_visits>=((flags[i]&FUSE_SET_ATTR_SIZE) ? 1 : 2));
        }
    const int failure_flags=FUSE_SET_ATTR_SIZE|FUSE_SET_ATTR_UID|FUSE_SET_ATTR_MTIME;
    for (int phase=0;phase<5;phase++) {
        now_ms=1000;deadline=1200;expected_deadline=1200;deadline_visits=0;
        refresh_error=phase==0 ? EFS_ERR_IO : 0;
        reply_error=phase==3 ? EFS_ERR_IO : 0;
        end_error=phase==4 ? EFS_ERR_IO : 0;
        /* 111552d8e4: an applied cut is not failed by its reply read (phase 3) or its barrier end (phase 4) */
        assert(go(failure_flags,0,phase==1 ? -EIO : 0,phase==2 ? -EIO : 0,0,1)==((phase==3||phase==4) ? 0 : -EIO));
        assert(deadline==1200 && deadline_visits && !holding);
        /* the counters: in phases 3 and 4 the cut, UID and MTIME all returned 0 before the reply */
        if (phase==3||phase==4) assert(trunc_calls==1 && chown_calls==1 && timestamp_calls==1);
    }
    /* the cached row is missing and the reply read fails: the read's own error, as the base returned it (EFS_ERR_IO here) */
    cache_miss=1;reply_error=EFS_ERR_IO;
    assert(go(FUSE_SET_ATTR_SIZE,0,0,0,0,1)==EFS_ERR_IO && !holding);
    assert(go(failure_flags,0,0,0,0,1)==-EIO && !holding);
    cache_miss=0;reply_error=0;
    /* the barrier's end fails for a call without SIZE: EIO as before */
    end_error=EFS_ERR_IO;
    assert(go(FUSE_SET_ATTR_MTIME,0,0,0,0,0)==-EIO && !holding);
    end_error=0;
    return 0;
}
'''
# K410: the handler's kill watch, a no-op here (test_k410_setattr_busy.py runs the real one).
WATCH = r'''
struct efs_wait_scope { int follow_only; };
static void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t a) { (void)s; (void)a; }
static void efs_wait_scope_leave(struct efs_wait_scope *s) { (void)s; }
static void fuse_kill_watch(void) { }
static int fuse_interrupt_end(int rc) { return rc; }
'''
# K510: the real efs_client_rpc_past_deadline (inode_rpc.c) with its clock on the harness's virtual time.
# Its dependencies are stubbed: the request end and the cancel flag are 0 here (no request scope).
def _cfn(path, sig):
    t = (root / path).read_text()
    a = t.index(sig)
    return t[a:t.index('\n}\n', a) + 3]
RPC = ('#define clock_gettime(c, t) fake_clock_gettime(c, t)\n'
       'static int fake_clock_gettime(int c, struct timespec *ts) { (void)c; ts->tv_sec = now_ms / 1000; ts->tv_nsec = (now_ms % 1000) * 1000000L; return 0; }\n'
       'static uint64_t efs_net_deadline_ms(void) { return deadline; }\n'
       'static uint64_t efs_request_end_ms(void) { return 0; }\n'
       'static int efs_wait_cancelled(void) { return 0; }\n'
       + _cfn('src/client/inode_rpc.c', 'static int rpc_past_deadline(void)\n')
       + _cfn('src/client/inode_rpc.c', 'int efs_client_rpc_past_deadline(void)\n'))
def run(f, ca=CA):
    d = tempfile.mkdtemp()
    try:
        c = Path(d) / 'a.c'; c.write_text(PRE + WATCH + RPC + ca + paused + f + MAIN)
        r = subprocess.run(['cc', '-I'+str(Path(__file__).resolve().parents[1]/'include'),
                            '-I'+str(Path(__file__).resolve().parents[1]/'src/client'), '-o', d + '/a', str(c)], capture_output=True, text=True)
        if r.returncode: raise RuntimeError(r.stderr)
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
        ('SIZE path sets its own 8 s bound again', fn.replace('int rc = fuse_setattr_held(ino, attr, to_set, fi, reply);', 'efs_client_rpc_set_deadline_ms(stats_now_ms() + 8000);\n    int rc = fuse_setattr_held(ino, attr, to_set, fi, reply);')),
        ('setattr path extends the request end', fn.replace('int rc = fuse_setattr_held(ino, attr, to_set, fi, reply);', 'efs_client_rpc_set_deadline_ms(efs_client_rpc_deadline_ms() + 5000);\n    int rc = fuse_setattr_held(ino, attr, to_set, fi, reply);')),
        ('no utimens check', fn.replace('setattr_gone_by_path(check_utimens_perm(ino, to_set), fi)', '0')),
        ('one NOW is a touch', fn.replace('(to_set & FUSE_SET_ATTR_ATIME_NOW) && (to_set', '(to_set & FUSE_SET_ATTR_ATIME_NOW) || (to_set')),
        ('a touch needs the owner', fn.replace('touch ? check_access(&row, ctx->uid, ctx->gid, W_OK) : -EPERM', '-EPERM')),
        ('export root write check bypassed', fn.replace(
            'touch ? check_access(&row, ctx->uid, ctx->gid, W_OK) : -EPERM',
            'touch ? (row.ino == 1 ? 0 : check_access(&row, ctx->uid, ctx->gid, W_OK)) : -EPERM')),
        ('CAP_FOWNER not asked', fn.replace(' || caller_capable(CAP_FOWNER, row.uid, -1)', '')),
        ('truncate times checked', fn.replace('if (!(to_set & FUSE_SET_ATTR_SIZE)) {', 'if (1) {')))
muts += (("file group passed as the caller's", fn.replace(
    'check_access(&row, ctx->uid, ctx->gid, W_OK)', 'check_access(&row, ctx->uid, row.gid, W_OK)')),)
muts += (('applied never set', fn.replace('applied = 1;', '')),
         ('size_applied_reply always takes the read', fn.replace(
             'if (efs_client_stat_local((efs_ino_t)ino, &row) != EFS_OK)', 'if (efs_client_stat_local((efs_ino_t)ino, &row) != EFS_OK || 1)')))
ca_muts = (('group compared the wrong way', CA.replace('gid == ino->gid ||', 'gid != ino->gid ||')),
           ('supplementary groups ignored', CA.replace(' || caller_in_group(ino->gid))', ')')))
for n, m in muts:
    if m == fn: fails.append('mutant did not apply: ' + n)
    elif run(m) == 0: fails.append('mutant survived: ' + n)
for n, m in ca_muts:
    if m == CA: fails.append('mutant did not apply: ' + n)
    elif run(fn, m) == 0: fails.append('mutant survived: ' + n)
if fails: print('FAIL', fails); sys.exit(1)
print('PASS k167 setattr: ESTALE without a handle for chmod, chown, utimens; ENOENT beside an ftruncate; SIZE and compound '
      'deadlines; utimensat authorization EPERM/EACCES/owner/root/truncate/group; %d mutants killed' % (len(muts) + len(ca_muts)))
