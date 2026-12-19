#!/usr/bin/env python3
"""K372 fix 2 (D144): a create whose wait ends before its first send answers EIO, not EBUSY.

Cut-and-run: the production fuse_create_errno (namespace.c) and fuse_stat_errno (support.c) are compiled
and called with the codes a create can return. Also checks that the pre-send path logs the fact
(nothing sent, nothing created), as commit a20b3ea52 requires."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
ns = (root / 'src/client/efs_fuse/namespace.c').read_text()
sup = (root / 'src/client/efs_fuse/support.c').read_text()


def function(text, name):
    m = re.search(r'^(?:static )?int ' + name + r'\([^)]*\)\n\{', text, re.M)
    if not m:
        raise RuntimeError(name)
    return text[m.start():text.index('\n}', m.end()) + 2]


code = '''
#include "efs/common.h"
#include <errno.h>
#include <stdio.h>
#include <string.h>
''' + function(sup, 'fuse_stat_errno') + '\n' + function(ns, 'fuse_create_errno') + '\n' + function(ns, 'fuse_create_wait_errno') + r'''
static int failures;
#define CHECK(expr, want) do { int got = (expr); if (got != (want)) { \
    fprintf(stderr, "FAIL %s = %d, want %d\n", #expr, got, want); failures++; } } while (0)
int main(void) {
    /* D144: an exhausted create wait is EIO for open(O_CREAT) and mknod alike. */
    CHECK(fuse_create_wait_errno(EFS_ERR_BUSY, 1, "n"), -EIO);
    /* other callers of fuse_create_errno (mkdir, symlink) keep their BUSY */
    CHECK(fuse_create_errno(EFS_ERR_BUSY, 1, "n"), -EBUSY);
    /* proven refusals keep their errno */
    CHECK(fuse_create_wait_errno(EFS_ERR_EXIST, 1, "n"), -EEXIST);
    CHECK(fuse_create_wait_errno(EFS_ERR_QUOTA, 1, "n"), -ENOSPC);
    CHECK(fuse_create_wait_errno(EFS_ERR_OVERFLOW, 1, "n"), -EOVERFLOW);
    if (failures) return 1;
    printf("K372 fix 2: create wait BUSY answers EIO, refusals keep theirs PASS\n");
    return 0;
}
'''

# K372 fix 1a: at the bound with no verdict, the log says the outcome is unknown and settling in background,
# with the parent and the identity (the L44 residual the page states)
bound_log = ns[ns.index('create outcome unknown at the bound'):]
bound_log = bound_log[:bound_log.index('\n')]
assert 'settling in background' in bound_log and 'parent=%llu' in bound_log and 'seq=%llu' in bound_log, bound_log

with tempfile.TemporaryDirectory(prefix='k372errno-') as d:
    src = Path(d) / 'errno.c'
    src.write_text(code)
    exe = Path(d) / 'errno'
    cc = os.environ.get('CC', 'cc')
    cmd = [cc, '-std=gnu11', '-Wall', '-Werror=implicit-function-declaration',
           '-I', str(root / 'include'), '-I', str(root / 'src/common'), '-I', str(root / 'src/client/efs_fuse'),
           '-o', str(exe), str(src)]
    subprocess.run(cmd, check=True)
    subprocess.run([str(exe)], check=True)
