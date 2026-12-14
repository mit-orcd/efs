#!/usr/bin/env python3
"""Exercise the actual FUSE sparse seek helper at and beyond EOF."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'src/client/efs_fuse/release.c').read_text()
start = source.index('#define SEEK_LAYOUT_WINDOWS')
helper = source[start:]
ll = (Path(__file__).resolve().parents[1] / 'src/client/efs_fuse/ll_run.c').read_text()
deadline = ll[ll.index('#define LL_DATA_DEADLINE_MS'):ll.index('#define LL_READ_REFS_MAX')]
callback = ll[ll.index('void ll_lseek('):ll.index('static int xattr_user_name(')]
program = r'''
#define LL_REPLACED(req, ino) do { } while (0)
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
struct efs_inode { uint64_t ino, size, generation, revision, content_epoch; };
struct efs_chunk_rec { uint32_t chunk_index; };
static struct { int export_id; } g_client;
static int populated[16], pending, rpc_error, moving, views, windows;
static uint64_t now_ms, deadline, window_ms, length=9;
typedef uint64_t fuse_ino_t;
typedef uint64_t efs_ino_t;
typedef void *fuse_req_t;
struct fuse_file_info { fuse_ino_t held; };
struct efs_delegation_use { int held, reading; };
static int delegation_error, delegation_depth;
static int efs_delegation_enter(struct fuse_file_info *fi, struct efs_delegation_use *use)
{(void)fi;if(delegation_error)return delegation_error;use->held=1;delegation_depth++;return EFS_OK;}
static void efs_delegation_leave(struct efs_delegation_use *use)
{assert(use->held&&delegation_depth==1);delegation_depth--;}
static int efs_rc_to_errno(int rc){return rc ? -EIO : 0;}

static fuse_req_t t_req;static uint64_t ll_t0;
static int reply_errno;
static off_t reply_offset;

static fuse_ino_t efs_file_ino(struct fuse_file_info *fi, fuse_ino_t ino)
{ return fi ? fi->held : ino; }
static uint64_t stats_now_ms(void) { return now_ms; }
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
static void efs_client_rpc_set_deadline_ms(uint64_t value) { deadline=value; }
static void fuse_reply_err(fuse_req_t req,int code) { (void)req; reply_errno=code; }
static void fuse_reply_lseek(fuse_req_t req,off_t offset) { (void)req; reply_offset=offset; }
static int efs_client_data_view(fuse_ino_t ino, struct efs_inode *row)
{
    assert(ino == 7); /* an open descriptor keeps its original inode */
    *row=(struct efs_inode){.ino=ino,.size=length,.generation=42,.revision=1};
    ++views;
    if (moving)
        row->revision += views;
    return EFS_OK;
}

static uint32_t fuse_chunk_size(void) { return 4; }
static int efs_client_ino_has_unpublished_data(uint64_t ino) { (void)ino; return pending; }
static uint64_t efs_client_ino_written_end(uint64_t ino, uint64_t start, uint64_t end)
{ (void)ino; return start == 4 && end == 8 ? 6 : 0; }
static int efs_client_rpc_past_deadline(void) { return deadline && now_ms >= deadline; }
static int efs_client_rpc_getchunks_fileid(int eid, uint64_t ino, uint64_t generation,
    uint32_t ci, struct efs_chunk_rec *records, uint32_t *count, uint64_t *resolved)
{
    (void)eid; (void)ino; (void)resolved;
    assert(generation == 42);
    ++windows;
    now_ms+=window_ms;
    if (rpc_error)
        return rpc_error;
    *count = 0;
    uint32_t end=(ci|3u)+1;
    assert(end<=16);
    for (; ci < end; ++ci)
        if (populated[ci])
            records[(*count)++].chunk_index = ci;
    return EFS_OK;
}
'''
cases = r'''
int main(void)
{
    struct efs_inode row = {.ino=7,.generation=42};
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

    /* The FUSE callback scans remote windows even with no local rows and
     * checks the final revision. A held descriptor supplies identity. */
    struct fuse_file_info held={.held=7};
    rpc_error=pending=0;
    populated[0]=populated[2]=0;populated[11]=1;
    length=48;windows=views=0;reply_offset=-1;
    ll_lseek(NULL,99,0,SEEK_DATA,&held);
    assert(reply_offset==44&&!reply_errno&&windows==3&&views==2&&!deadline);
    moving=1;windows=views=0;reply_offset=-1;
    ll_lseek(NULL,99,0,SEEK_DATA,&held);
    assert(reply_offset==-1&&reply_errno==EIO&&windows==12&&views==8&&!deadline);
    moving=0;windows=views=0;now_ms=100;deadline=150;window_ms=30;
    ll_lseek(NULL,99,0,SEEK_DATA,&held);
    assert(reply_offset==-1&&reply_errno==EIO&&windows==2&&views==1&&deadline==150);
    assert(!delegation_depth);
    delegation_error=-1;windows=views=0;
    ll_lseek(NULL,99,0,SEEK_DATA,&held);
    assert(reply_errno==EIO&&!windows&&!views&&!delegation_depth&&deadline==150);


    return 0;
}
'''


def run(body, directory):
    source_path = directory / 'check.c'
    binary = directory / 'check'
    source_path.write_text(program + body + deadline + callback + cases)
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
