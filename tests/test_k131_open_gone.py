#!/usr/bin/env python3
"""K131: OPEN answers ESTALE when the inode the kernel named is gone; a missing name stays ENOENT.

Compiles the production fuse_stat_errno and open_gone_errno and checks both call sites in
efs_fuse_open_ino_run (stat refresh, first-open fetch) use the helper, and LOOKUP of a
missing name still goes through fuse_stat_errno (ENOENT)."""
import re, subprocess, os, shlex, tempfile
from pathlib import Path
import csrc
s = csrc.module('efs_fuse')
def function(name):
    m = re.search(r'^(?:static )?int ' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2]
run = s[s.index('static int efs_fuse_open_ino_run('):]
run = run[:run.index('\n}\n')]
assert 'open_gone_errno(lrc, ' in run and 'open_gone_errno(hrc, ' in run, 'both OPEN NOT_FOUND sites'
assert 'return trc == -ENOENT ? -ESTALE : trc;' in run, 'O_TRUNC step: removed inode re-walks'
assert 'fuse_stat_errno(lrc)' not in run and 'fuse_stat_errno(hrc)' not in run
lk = s[s.index('int efs_fuse_lookup_at('):]
lk = lk[:lk.index('\n}\n')]
assert 'if (rc != EFS_OK)\n        return fuse_stat_errno_create(rc, "lookup", (efs_ino_t)parent, name);' in lk, 'LOOKUP maps NOT_FOUND via fuse_stat_errno'
assert 'int e = fuse_stat_errno(rc);' in function('fuse_stat_errno_create'), 'the create-eio wrapper keeps the fuse_stat_errno mapping'
src = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
typedef uint64_t efs_ino_t;
enum {EFS_OK=0,EFS_ERR_ACCES=1,EFS_ERR_BUSY=2,EFS_ERR_NOT_PRIMARY=3,EFS_ERR_NOT_FOUND=4,EFS_ERR_NOMEM=5,
      EFS_ERR_EXIST=6,EFS_ERR_NAMETOOLONG=7,EFS_ERR_IO=8,EFS_ERR_QUOTA=9};
''' + function('fuse_stat_errno') + '\n' + 'static void fuse_open_eio_note(uint64_t ino,int rc){(void)ino;(void)rc;}\n'+function('open_gone_errno') + r'''
int main(void) {
 assert(fuse_stat_errno(EFS_ERR_NOT_FOUND) == -ENOENT);   /* missing name: ENOENT */
 assert(open_gone_errno(EFS_ERR_NOT_FOUND, 42) == -ESTALE);   /* vanished inode: ESTALE */
 assert(open_gone_errno(EFS_ERR_ACCES, 42) == -EACCES && open_gone_errno(EFS_ERR_IO, 42) == -EIO);
 assert(open_gone_errno(EFS_ERR_BUSY, 42) == -EIO && open_gone_errno(EFS_OK, 42) == 0); /* K470: open() has no EBUSY */
 assert(open_gone_errno(EFS_ERR_NOT_PRIMARY, 42) == -EIO);
 assert(fuse_stat_errno(EFS_ERR_QUOTA) == -ENOSPC);        /* full store: ENOSPC, not EIO (K176) */
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k131-') as d:
    p = Path(d) / 't.c'; p.write_text(src)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
print('K131 open errno: vanished inode ESTALE, missing name ENOENT PASS')
