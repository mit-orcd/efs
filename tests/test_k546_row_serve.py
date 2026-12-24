#!/usr/bin/env python3
"""K546: the two ends of EFS_MSG_INODE_ROW_READ (raft_host.c). The serving member answers only from its own store after
its own ReadIndex: absent is said only when the read succeeded, the row is not there and no intent covers the key. The
asking member counts a lost, refused or wrong-inode reply as no answer."""
import subprocess, tempfile
from pathlib import Path

import csrc

s = csrc.module('raft_host')
a = s.index('static int host_peer_inode_answer(')
b = s.index('\n}\n', s.index('void server_raft_host_inode_row_serve(')) + 3

C = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "efs/common.h"
#include "efs/kv_key.h"
#include "efs/protocol.h"
struct efs_kv;
struct efs_meta_row { int unused; };
struct efs_raft_host { struct efs_kv *kv; };
static struct efs_raft_host host = { (struct efs_kv *)1 }, *g_host = &host;
static int accepting = 1, hosted = 1, read_rc, get_rc, busy_rc, reads;
static int lost, echo_off; static struct efs_msg_inode_row_read_reply wire;
static int host_accepting(struct efs_raft_host *h) { (void)h; return accepting; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return hosted; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; reads++; return read_rc; }
static int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t i, struct efs_meta_row *r) { (void)kv; (void)i; (void)r; return get_rc; }
static int efs_txn_key_busy(struct efs_kv *kv, const uint8_t *k, uint32_t n) { (void)kv; (void)k; (void)n; return busy_rc; }
int efs_kv_key_inode(uint32_t sh, efs_ino_t i, uint8_t *out, uint32_t *len) { (void)sh; (void)i; out[0] = 0; *len = 1; return EFS_OK; }
uint8_t efs_raft_shard_group(uint32_t sh) { (void)sh; return 1; }
static int host_inode_rpc_peer(struct efs_raft_host *h, int rid, uint8_t t, const void *q, uint32_t qn,
                               uint8_t rt, void *out, uint32_t n)
{
    (void)h; (void)rid;
    assert(t == EFS_MSG_INODE_ROW_READ && rt == EFS_MSG_INODE_ROW_READ_REPLY);
    assert(qn == sizeof(struct efs_msg_inode_row_read) && n == sizeof(wire));
    if (lost) return -1;
    struct efs_msg_inode_row_read_reply r = wire;
    r.ino = ((const struct efs_msg_inode_row_read *)q)->ino + echo_off;
    memcpy(out, &r, sizeof(r));
    return 0;
}
@FN@
static int ask(void)
{
    struct efs_msg_inode_row_read q = { 1000 };
    struct efs_msg_inode_row_read_reply r = { 0 };
    reads = 0;
    server_raft_host_inode_row_serve(&q, &r);
    assert(r.ino == 1000);
    return r.rc;
}
int main(void)
{
    get_rc = EFS_OK;        assert(ask() == EFS_OK && reads == 1);
    get_rc = EFS_ERR_NOT_FOUND; assert(ask() == EFS_ERR_NOT_FOUND && reads == 1);
    busy_rc = EFS_ERR_BUSY; assert(ask() == EFS_ERR_BUSY); busy_rc = EFS_OK;
    read_rc = EFS_ERR_NOT_FOUND; assert(ask() != EFS_ERR_NOT_FOUND); /* a failed read proves nothing */
    read_rc = EFS_ERR_STALE; assert(ask() == EFS_ERR_STALE); read_rc = EFS_OK;
    hosted = 0;             assert(ask() == EFS_ERR_NOT_PRIMARY && !reads); hosted = 1;
    accepting = 0;          assert(ask() == EFS_ERR_NOT_PRIMARY && !reads); accepting = 1;
    wire.rc = EFS_OK;            assert(host_peer_inode_answer(&host, 1, 1000) == 1);
    wire.rc = EFS_ERR_NOT_FOUND; assert(host_peer_inode_answer(&host, 1, 1000) == 0);
    wire.rc = EFS_ERR_BUSY;      assert(host_peer_inode_answer(&host, 1, 1000) == -1);
    wire.rc = EFS_ERR_NOT_FOUND; echo_off = 1; assert(host_peer_inode_answer(&host, 1, 1000) == -1); echo_off = 0;
    lost = 1;                    assert(host_peer_inode_answer(&host, 1, 1000) == -1);
    return 0;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', s[a:b]))
    subprocess.run(['cc', '-std=c99', '-D_GNU_SOURCE', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    subprocess.run([d + '/t'], check=True, timeout=10)
print('PASS test_k546_row_serve')
