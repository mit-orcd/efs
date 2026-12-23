#!/usr/bin/env python3
"""K450: the production caller_capable()/access_capable() against a fake /proc: the request's ids, CapEff, the id
maps of the caller's user namespace, and the answers when /proc cannot show the caller."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
import csrc

root = Path(__file__).resolve().parents[1]
s = csrc.module('efs_fuse')


def fn(name):
    m = re.search(r'^(?:static )?int ' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, 'missing ' + name
    return s[m.start():s.index('\n}', m.end()) + 2]


with tempfile.TemporaryDirectory(prefix='efs-k450-') as d:
    proc = Path(d) / 'proc'
    identity = '0 0 4294967295\n'

    def fake(pid, fsuid, fsgid, caps, uid_map=identity, gid_map=identity):
        p = proc / str(pid)
        p.mkdir(parents=True)
        (p / 'status').write_text('Name:\tx\nUid:\t1\t1\t1\t%d\nGid:\t1\t1\t1\t%d\nCapEff:\t%016x\n' % (fsuid, fsgid, caps))
        (p / 'uid_map').write_text(uid_map)
        (p / 'gid_map').write_text(gid_map)

    fowner, dac_read, dac_over = 1 << 3, 1 << 2, 1 << 1
    fake(10, 1000, 1000, fowner)
    fake(11, 0, 0, 0)
    ns = '0 2000 1\n1 3000 1\n'
    fake(12, 2000, 2000, fowner, ns, ns)
    fake(13, 1000, 1000, dac_read)
    fake(14, 1000, 1000, dac_over)

    code = r'''
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#define CAP_DAC_OVERRIDE 1
#define CAP_DAC_READ_SEARCH 2
#define CAP_FOWNER 3
#define CAP_FSETID 4
struct fuse_ctx {uid_t uid; gid_t gid; pid_t pid;};
static struct fuse_ctx ctx;
static const struct fuse_ctx *ll_ctx(void) {return &ctx;}
struct efs_inode {uint32_t mode, uid, gid;};
static int efs_mode_is_dir(uint32_t m) {return S_ISDIR(m);}
''' + '\n'.join(fn(n) for n in ['proc_id_mapped', 'caller_capable', 'access_capable']).replace('"/proc/', '"' + str(proc) + '/').replace('char path[64]', 'char path[512]') + r'''
static void who(uid_t uid, gid_t gid, pid_t pid) {ctx = (struct fuse_ctx){uid, gid, pid};}
int main(void) {
    who(1000, 1000, 10);
    assert(caller_capable(CAP_FOWNER, 5, -1) && caller_capable(CAP_FOWNER, -1, -1));
    assert(!caller_capable(CAP_FSETID, 5, 5));
    who(1001, 1000, 10); assert(!caller_capable(CAP_FOWNER, 5, -1)); /* a thread acting for another user */
    who(1000, 1001, 10); assert(!caller_capable(CAP_FOWNER, 5, -1));
    who(0, 0, 11); assert(!caller_capable(CAP_FOWNER, 5, -1));         /* uid 0 without the capability */
    who(2000, 2000, 12);                                                /* a user namespace's root */
    assert(caller_capable(CAP_FOWNER, 3000, 3000));
    assert(!caller_capable(CAP_FOWNER, 4000, 3000));                    /* uid not mapped there */
    assert(caller_capable(CAP_FOWNER, 3000, -1));                       /* inode_owner_or_capable: uid only */
    assert(!caller_capable(CAP_FOWNER, 3000, 4000));                    /* capable_wrt_inode_uidgid: both */
    assert(!caller_capable(CAP_FOWNER, -1, -1));                        /* capable(): initial namespace only */
    /* /proc cannot show the caller: today's answer, uid 0 only */
    who(0, 0, 0); assert(caller_capable(CAP_FOWNER, 5, 5));
    who(0, 0, 99); assert(caller_capable(CAP_FOWNER, 5, 5));
    who(1000, 1000, 99); assert(!caller_capable(CAP_FOWNER, 5, 5));
    struct efs_inode file = {S_IFREG | 0600, 5, 5}, dir = {S_IFDIR, 5, 5};
    who(1000, 1000, 13);                                                /* CAP_DAC_READ_SEARCH */
    assert(access_capable(&file, R_OK) && !access_capable(&file, W_OK) && !access_capable(&file, R_OK | W_OK));
    assert(access_capable(&dir, R_OK | X_OK) && !access_capable(&dir, W_OK));
    who(1000, 1000, 14);                                                /* CAP_DAC_OVERRIDE */
    assert(access_capable(&file, R_OK | W_OK) && !access_capable(&file, X_OK) && access_capable(&dir, W_OK | X_OK));
    file.mode = S_IFREG | 0100; assert(access_capable(&file, X_OK));
    return 0;
}
'''
    def run(source):
        c = Path(d) / 't.c'
        c.write_text(source)
        subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', str(c), '-o', d + '/t'], check=True)
        return subprocess.run([d + '/t'], stderr=subprocess.DEVNULL).returncode

    assert run(code) == 0, 'the capability rule'
    check = 'return mapped < 0 ? ctx->uid == 0 : mapped;'
    assert code.count(check) == 1
    assert run(code.replace(check, '(void)mapped; return 1;')) != 0, 'mutant survived: no id-map check'
print('K450 capability rule: request ids, CapEff, uid and gid maps, unreadable /proc PASS')
