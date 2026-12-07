#!/usr/bin/env python3
"""Compile the FUSE directory authorization helpers and check the actual export root."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'src/client/efs_fuse/support.c').read_text()
start = source.index('int check_dir_wx(const')
end = source.index('static uint64_t inode_allocated_bytes', start)
helpers = source[start:end]
program = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <sys/types.h>
#include <unistd.h>
#define EFS_ROOT_INO 1
struct efs_inode { uint64_t ino; uid_t uid; gid_t gid; unsigned mode; };
struct fuse_ctx { uid_t uid; gid_t gid; };
static struct fuse_ctx ctx = {10, 11};
static struct fuse_ctx *ll_ctx(void) { return &ctx; }
static int check_access(const struct efs_inode *row, uid_t uid, gid_t gid, int mask)
{
    if (!uid) return 0;
    unsigned bits = uid == row->uid ? row->mode >> 6 : gid == row->gid ? row->mode >> 3 : row->mode;
    return ((bits & mask) == (unsigned)mask) ? 0 : -EACCES;
}
'''
cases = r'''
int main(void)
{
    struct efs_inode root = {EFS_ROOT_INO, 0, 12, 0755};
    assert(check_dir_x(&root) == 0);
    assert(check_dir_wx(&root) == -EACCES);
    root.mode = 0700;
    assert(check_dir_x(&root) == -EACCES);
    assert(check_dir_wx(&root) == -EACCES);
    root.mode = 0770;
    ctx.gid = 12;
    assert(check_dir_x(&root) == 0);
    assert(check_dir_wx(&root) == 0);
    root.mode = 0600;
    ctx.uid = 0;
    assert(check_dir_x(&root) == 0);
    assert(check_dir_wx(&root) == 0);
    return 0;
}
'''


def run(body, directory):
    source_path = directory / 'check.c'
    binary = directory / 'check'
    source_path.write_text(program + body + cases)
    subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror', source_path, '-o', binary],
                   check=True, timeout=20)
    return subprocess.run([binary], cwd=directory, stderr=subprocess.DEVNULL, timeout=5).returncode


with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    assert run(helpers, directory) == 0
    for target in ('check_dir_wx', 'check_dir_x'):
        index = helpers.index('if (!dir)', helpers.index(f'int {target}('))
        bypass = helpers[:index] + helpers[index:].replace('if (!dir)', 'if (!dir || dir->ino == EFS_ROOT_INO)', 1)
        assert run(bypass, directory) != 0, target
print('PASS export root search and mutation authorization, both old bypasses rejected')
