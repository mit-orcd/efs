#!/usr/bin/env python3
"""Exercise the actual FUSE sparse seek helper at and beyond EOF."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'src/client/efs_fuse/release.c').read_text()
start = source.index('#define SEEK_LAYOUT_WINDOWS')
end = source.index('\noff_t efs_fuse_lseek_ino', start)
helper = source[start:end]
program = r'''
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
#define SEEK_DATA 3
#define SEEK_HOLE 4
#define EFS_CHUNK_GROUP_SIZE 4
#define EFS_GETCHUNKS_MAX 4
#define EFS_OK 0
struct efs_inode { uint64_t ino, size, generation; };
struct efs_chunk_rec { uint32_t chunk_index; };
static struct { int export_id; } g_client;
static int populated[4], pending, rpc_error;
static uint32_t fuse_chunk_size(void) { return 4; }
static int efs_client_ino_has_unpublished_data(uint64_t ino) { (void)ino; return pending; }
static uint64_t efs_client_ino_written_end(uint64_t ino, uint64_t start, uint64_t end)
{ (void)ino; return start == 4 && end == 8 ? 6 : 0; }
static int efs_client_rpc_past_deadline(void) { return 0; }
static int efs_client_rpc_getchunks_fileid(int eid, uint64_t ino, uint64_t generation,
    uint32_t ci, struct efs_chunk_rec *records, uint32_t *count, uint64_t *resolved)
{
    (void)eid; (void)ino; (void)resolved;
    assert(generation == 42);
    if (rpc_error)
        return rpc_error;
    *count = 0;
    for (; ci < 4; ++ci)
        if (populated[ci])
            records[(*count)++].chunk_index = ci;
    return EFS_OK;
}
'''
cases = r'''
int main(void)
{
    struct efs_inode row = {7, 0, 42};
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
    pending = 1;
    assert(inode_seek_data_hole(&row, 5, SEEK_DATA) == 5);
    assert(inode_seek_data_hole(&row, 1, SEEK_HOLE) == 9);
    rpc_error = -1;
    assert(inode_seek_data_hole(&row, 1, SEEK_HOLE) == -EIO);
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
    new = 'if ((uint64_t)off >= row->size)\n        return -ENXIO;'
    old = 'if ((uint64_t)off >= row->size)\n        return whence == SEEK_HOLE ? (off_t)row->size : -ENXIO;'
    assert new in helper and run(helper.replace(new, old), directory) != 0
print('PASS sparse seek exact/beyond EOF, empty, dense and sparse; old EOF rule rejected')
