#!/usr/bin/env python3
"""Exercise the actual FUSE sparse seek helper at and beyond EOF."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'src/client/efs_fuse/release.c').read_text()
start = source.index('static off_t inode_seek_data_hole(')
end = source.index('\noff_t efs_fuse_lseek_ino', start)
helper = source[start:end]
program = r'''
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <sys/types.h>
#define SEEK_DATA 3
#define SEEK_HOLE 4
struct efs_inode { uint64_t ino, size; };
static struct { pthread_mutex_t idx_mu; } g_client = {PTHREAD_MUTEX_INITIALIZER};
static int populated[3];
static uint32_t fuse_chunk_size(void) { return 4; }
static void efs_client_lock_dir(uint64_t ino) { (void)ino; }
static void efs_client_unlock_dir(uint64_t ino) { (void)ino; }
static int file_chunk_present(uint64_t ino, uint32_t chunk)
{ (void)ino; return populated[chunk]; }
'''
cases = r'''
int main(void)
{
    struct efs_inode row = {7, 0};
    for (int whence = SEEK_DATA; whence <= SEEK_HOLE; whence++) {
        assert(inode_seek_data_hole(&row, -1, whence) == -EINVAL);
        assert(inode_seek_data_hole(&row, 0, whence) == -ENXIO);
        row.size = 9;
        assert(inode_seek_data_hole(&row, 9, whence) == -ENXIO);
        assert(inode_seek_data_hole(&row, 10, whence) == -ENXIO);
        row.size = 0;
    }
    row.size = 9;
    populated[0] = populated[2] = 1;
    assert(inode_seek_data_hole(&row, 1, SEEK_DATA) == 1);
    assert(inode_seek_data_hole(&row, 1, SEEK_HOLE) == 4);
    assert(inode_seek_data_hole(&row, 5, SEEK_DATA) == 8);
    assert(inode_seek_data_hole(&row, 8, SEEK_HOLE) == 9);
    assert(row.size == 9);
    return 0;
}
'''


def run(body, directory):
    source_path = directory / 'check.c'
    binary = directory / 'check'
    source_path.write_text(program + body + cases)
    subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror', '-pthread',
                    source_path, '-o', binary], check=True, timeout=20)
    return subprocess.run([binary], cwd=directory, stderr=subprocess.DEVNULL, timeout=5).returncode


with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    assert run(helper, directory) == 0
    new = 'if ((uint64_t)off >= ino->size)\n        return -ENXIO;'
    old = 'if ((uint64_t)off >= ino->size)\n        return whence == SEEK_HOLE ? (off_t)ino->size : -ENXIO;'
    assert new in helper and run(helper.replace(new, old), directory) != 0
print('PASS sparse seek exact/beyond EOF, empty, dense and sparse; old EOF rule rejected')
