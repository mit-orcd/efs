#!/usr/bin/env python3
"""Y1: the CREATE gate refuses an S_IFLNK create that carries no target, and
host_holds_chunks keeps symlinks out of the chunk-map paths (publish, GETCHUNKS)."""
import os, shlex, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('static void host_create_ex(')
b = s.index('    if ((mode & S_IFMT) == 0)', a)
c = s.index('static int host_holds_chunks(')
d = s.index('\n}', c) + 2
code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include "efs/opid.h"
#include <assert.h>
#include <string.h>
#include <sys/stat.h>
#define HOST_CMD_MAX 4096
struct efs_raft_host { int running; };
struct host_txn_read_context { struct efs_raft_host *host; uint8_t covered; };
static struct efs_raft_host fake = { 1 }, *g_host = &fake;
static int efs_opid_req_valid_stub(const struct efs_opid_req *q) { (void)q; return 1; }
#define efs_opid_req_valid efs_opid_req_valid_stub
static uint64_t now_ns(void) { return 1; }
''' + s[a:b] + r'''
    out->status = EFS_INODE_RPC_OK; /* gate passed */
}
''' + s[c:d] + r'''
static uint32_t gate(uint32_t mode, uint32_t flags, const uint8_t *t, uint32_t tl) {
    struct efs_msg_inode_reply out; struct efs_opid_req q; memset(&q, 0, sizeof q);
    q.id.session_epoch = 1; q.id.seq = 5; q.ack = 1;
    host_create_ex(5, "n", mode, 1, 1, flags, 0, &q, 0, 0, 0, &out, NULL, 0, t, tl);
    return out.status;
}
int main(void) {
    const uint8_t t[] = "tgt";
    assert(gate(S_IFLNK | 0777, 0, NULL, 0) == EFS_INODE_RPC_INVAL);
    assert(gate(S_IFLNK | 0777, EFS_CREATE_F_SYMLINK, NULL, 0) == EFS_INODE_RPC_INVAL);
    assert(gate(S_IFLNK | 0777, EFS_CREATE_F_SYMLINK, t, 3) == EFS_INODE_RPC_OK);
    assert(gate(S_IFREG | 0644, 0, NULL, 0) == EFS_INODE_RPC_OK);
    assert(gate(S_IFREG | 0644, 0, t, 3) == EFS_INODE_RPC_INVAL);
    assert(host_holds_chunks(S_IFREG | 0644) && !host_holds_chunks(S_IFLNK | 0777) && !host_holds_chunks(S_IFDIR | 0755));
    puts("symlink CREATE gate: targetless link refused, symlink holds no chunks PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-symgate-') as dd:
    p = Path(dd) / 't.c'; p.write_text(code); exe = p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-w', '-I' + str(root / 'include'), str(p), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
