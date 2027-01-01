#!/usr/bin/env python3
"""K517: what a program gets when the client's wait is used up (internal BUSY or NOT_PRIMARY), call by call.

fable's ruling: EIO for every call, unlink(), rmdir() and rename() included, also for a stopping client; only the .find
fetch limit keeps EBUSY. The mapping is ll_reply_err() (ll_run.c).

Runs the production text of the three errno mappers, of ll_run.c's reply wrapper, of main.c's stopping-client wrappers,
of delegation.c's parked-stat reply and of find_res.c's limit. Which mapper a call uses is this table's, taken from
docs/status/2026-12/k517-ebusy-inventory-20261223.md, not sliced from the call sites."""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
fuse = root / 'src/client/efs_fuse'
text = {n: (fuse / f'{n}.c').read_text() for n in ('support', 'namespace', 'll_run', 'main', 'delegation', 'find_res')}


def func(name, sig):
    s = text[name]
    a = s.index(sig)
    return s[a:s.index('\n}\n', a) + 3]


def between(name, a, b):
    s = text[name]
    i = s.index(a)
    return s[i:s.index(b, i) + len(b)]


mappers = func('support', 'int fuse_stat_errno(int rc)') + func('namespace', 'int efs_rc_to_errno(int rc)') \
    + func('namespace', 'static int fuse_unlink_errno(')
# main.c's wrappers that answer a stopping client with EBUSY on devel (the inventory's eight places and unlink, rmdir, rename)
stop = ['ll_' + n for n in ('mkdir', 'unlink', 'rmdir', 'symlink', 'rename', 'link', 'open', 'mknod', 'create', 'setxattr',
                            'removexattr')]
wrappers = ''.join(func('main', f'static void {n}(') for n in stop)
boundary = between('ll_run', 'static __thread uint64_t ll_t0;', '#define fuse_reply_err(req, err) ll_reply_err(req, err, __func__, stats_now_ms() - ll_t0)\n')
parked = between('delegation', 'int err = interrupted ? EINTR : -fuse_stat_errno(rc);', 'll_reply_err(p->req, err, "attr-resume", efs_wait_now_ms() - p->from);')
limit_value = ''.join(re.findall(r'^#define EFS_ERRNO_FIND_LIMIT .*\n', (fuse / 'fuse_internal.h').read_text(), re.M))
main_define = ''.join(re.findall(r'^#define fuse_reply_err.*\n', text['main'], re.M))
limit = re.search(r'^    if \(g_find_work>=2 && !close_only\).*\n', text['find_res'], re.M).group(0)

# handler, mapper: S fuse_stat_errno, R efs_rc_to_errno, U fuse_unlink_errno, L link()'s line 720
calls = [('open(), name exists', 'll_create_run', 'S'), ('open()', 'll_open_run', 'S'), ('mkdir()', 'll_mkdir_run', 'S'),
         ('symlink()', 'll_symlink_run', 'S'), ('link()', 'll_link_run', 'L'), ('readlink()', 'll_readlink', 'R'),
         ('readdir()', 'll_readdir', 'S'), ('chmod(), chown()', 'll_setattr_run', 'R'), ('utimensat()', 'll_setattr_run', 'R'),
         ('truncate()', 'll_setattr_run', 'R'), ('fallocate()', 'll_fallocate_run', 'R'), ('setxattr()', 'll_setxattr_run', 'R'),
         ('getxattr()', 'll_getxattr', 'R'), ('listxattr()', 'll_listxattr', 'R'), ('removexattr()', 'll_removexattr_run', 'R'),
         ('fcntl(F_GETLK)', 'll_getlk', 'R'), ('fcntl(F_UNLCK)', 'll_setlk', 'R'), ('.stats, .find', 'll_lookup', 'R'),
         ('unlink()', 'll_unlink_run', 'U'), ('rmdir()', 'll_rmdir_run', 'U'), ('rename(), name read', 'll_rename_run', 'S'),
         ('rename()', 'll_rename_run', 'R')]
rows = ''.join(f'    {{"{c}", "{h}", \'{m}\'}},\n' for c, h, m in calls)
stop_calls = []
for n in stop:
    params = func('main', f'static void {n}(').split('{', 1)[0].split('(', 1)[1].rsplit(')', 1)[0].split(',')
    args = ', '.join('NULL' if '*' in p else '0' for p in params)
    stop_calls.append(f'    got = 0; {n}({args}); check("{n[3:]}() of a stopping client", "-", got, EIO);\n')
stubs = ''.join(f'#define {n}_run(...) ((void)0)\n' for n in stop)

code = r"""
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include "efs/common.h"
typedef void *fuse_req_t; typedef uint64_t fuse_ino_t;
struct fuse_file_info { int flags; }; struct fuse_bufvec; struct stat;
static int got;
static void fuse_reply_err(fuse_req_t req, int err) { (void)req; got = err; }
static void fuse_reply_write(fuse_req_t req, size_t n) { (void)req; (void)n; }
static int efs_stop_mutation_enter(void) { return 0; }
static void efs_stop_mutation_leave(void) {}
static uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
static void efs_client_rpc_set_deadline_ms(uint64_t v) { (void)v; }
static uint64_t stats_now_ms(void) { return 0; }
static uint64_t efs_wait_now_ms(void) { return 0; }
""" + limit_value + r"""
static void efs_client_map_opened(efs_ino_t ino) { (void)ino; }
""" + stubs + mappers + boundary + "#undef fuse_reply_err\n" + main_define + wrappers + r"""
static int parked_reply(int rc, int interrupted)
{
    struct { fuse_req_t req; uint64_t from; } parked_call = {0}, *p = &parked_call;
#undef fuse_reply_err
    """ + parked + r"""
#undef fuse_reply_err
    return got;
}
static unsigned g_find_work = 2;
static pthread_mutex_t g_find_work_mu = PTHREAD_MUTEX_INITIALIZER;
static int find_limit(void)
{
    int close_only = 0;
    pthread_mutex_lock(&g_find_work_mu);
""" + limit + r"""
    return 0;
}
static int bad;
static void check(const char *call, const char *code, int have, int want)
{
    if (have == want) return;
    bad++;
    printf("FAIL %-36s %-11s errno %d (%s), want %d\n", call, code, have, have == EBUSY ? "EBUSY" : "other", want);
}
int main(void)
{
    static const struct { const char *call, *handler; char mapper; } rows[] = {
""" + rows + r"""    };
    static const struct { const char *name; int rc; } codes[] = {{"BUSY", EFS_ERR_BUSY}, {"NOT_PRIMARY", EFS_ERR_NOT_PRIMARY}};
    for (int c = 0; c < 2; c++) {
        int rc = codes[c].rc;
        for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
            int e = rows[i].mapper == 'S' ? fuse_stat_errno(rc) : rows[i].mapper == 'U' ? fuse_unlink_errno(rc) :
                    rows[i].mapper == 'L' && rc == EFS_ERR_NOT_PRIMARY ? -EBUSY : efs_rc_to_errno(rc);
            ll_reply_err(NULL, -e, rows[i].handler, 0);
            check(rows[i].call, codes[c].name, got, EIO);
        }
        check("stat(), parked behind a recall", codes[c].name, parked_reply(rc, 0), EIO);
    }
""" + ''.join(stop_calls) + r"""
    const int keep[] = {ENOSPC, EDQUOT, EROFS, ENOENT, EACCES, EINTR, EFBIG};
    for (size_t i = 0; i < sizeof(keep) / sizeof(keep[0]); i++) {
        ll_reply_err(NULL, keep[i], "ll_setattr_run", 0);
        check("other errno", "-", got, keep[i]);
    }
    check("interrupted parked stat", "-", parked_reply(EFS_ERR_BUSY, 1), EINTR);
    /* kept as they are */
    ll_reply_err(NULL, -find_limit(), "ll_lookup", 0); check(".find fetch limit", "limit", got, EBUSY);
    ll_reply_err(NULL, EAGAIN, "ll_flock", 0); check("flock(), held", "-", got, EAGAIN);
    ll_reply_err(NULL, ENOENT, "ll_lookup", 0); check("lookup of no name", "-", got, ENOENT);
    ll_reply_err(NULL, 0, "ll_unlink_run", 0); check("success", "-", got, 0);
    printf("%d wrong\n", bad);
    return bad != 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    p, exe = Path(d) / 'k517.c', Path(d) / 'k517'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Werror', '-Wno-unused-function',
                   '-Wno-unused-variable', '-pthread', '-I' + str(root / 'include'), str(p), '-o', str(exe)], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    print((r.stdout + r.stderr).strip())
    if not r.returncode and "was=EBUSY" not in r.stderr:
        sys.exit("missing conversion diagnostic")
    if r.returncode:
        sys.exit('test_k517_reply_errno FAILED')
print('test_k517_reply_errno ok')
