#!/usr/bin/env python3
"""K546: the two ends of EFS_MSG_INODE_ROWS_READ (raft_host.c). The serving member answers only from its own store after
its own ReadIndex: absent is said only when the read succeeded, the row is not there and no intent covers the key. The
asking member counts a lost, refused or wrong-inode reply as no answer."""
import subprocess, tempfile
from pathlib import Path

import csrc
from sanitize_env import cflags

s = csrc.module('raft_host')
a = s.index('static int host_inode_row_state(')
state = s[a:s.index('\n}\n', a) + 3]
a = s.index('void server_raft_host_inode_rows_serve(')
serve = s[a:s.index('\n}\n', a) + 3]
a = s.index('static void host_inode_rows_ask(')
ask = s[a:s.index('\n}\n', a) + 3]

C = r'''
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "efs/common.h"
#include "efs/kv_key.h"
#include "efs/protocol.h"
struct efs_kv;
struct efs_meta_row { int unused; };
struct efs_raft_host { struct efs_kv *kv; int raft_id; };
static struct efs_raft_host host = { (struct efs_kv *)1, 0 }, *g_host = &host;
static int accepting = 1, hosted = 1, read_rc, get_rc, busy_rc, reads;
static int lost, bad_echo; static struct efs_msg_inode_rows_read_reply wire;
static int host_accepting(struct efs_raft_host *h) { (void)h; return accepting; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return hosted; }
static int host_group_incompatible(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; reads++; return read_rc; }
static int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t i, struct efs_meta_row *r) { (void)kv; (void)i; (void)r; return get_rc; }
static int efs_txn_key_busy(struct efs_kv *kv, const uint8_t *k, uint32_t n) { (void)kv; (void)k; (void)n; return busy_rc; }
int efs_kv_key_inode(uint32_t sh, efs_ino_t i, uint8_t *out, uint32_t *len) { (void)sh; (void)i; out[0] = 0; *len = 1; return EFS_OK; }
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
#define EFS_RAFT_MAX_PEERS 8
uint8_t efs_raft_shard_group(uint32_t sh) { (void)sh; return 0; }
static uint32_t host_route_voters(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 7u; }
static int hosts_group(int rid, uint32_t v) { return (v >> rid) & 1u; }
#define efs_telemetry_log(level, ...) ((void)rid, (void)kept)
static int host_inode_rpc_peer(struct efs_raft_host *h, int rid, uint8_t t, const void *q, uint32_t qn,
                               uint8_t rt, void *out, uint32_t n)
{
    const struct efs_msg_inode_rows_read *in = q;
    (void)h; (void)rid; (void)qn;
    assert(t == EFS_MSG_INODE_ROWS_READ && rt == EFS_MSG_INODE_ROWS_READ_REPLY && n == sizeof(wire));
    if (lost) return -1;
    struct efs_msg_inode_rows_read_reply r = wire;
    r.group = in->group; r.count = in->count + bad_echo;
    memcpy(out, &r, sizeof(r));
    return 0;
}
@FN@
static int serve(void)
{
    static struct efs_msg_inode_rows_read q = { 0, 1, { 1000 } };
    static struct efs_msg_inode_rows_read_reply r;
    reads = 0;
    server_raft_host_inode_rows_serve(&q, &r);
    return r.rc == EFS_OK ? (int)r.row[0] : -100;
}
/* 1 dead, 0 kept, -1 unknown: both other voters give the wire answer */
static int ask(void)
{
    static struct efs_msg_inode_rows_read q = { 0, 1, { 1000 } };
    uint32_t at = 0;
    int rc = EFS_OK;
    uint8_t dead = 0;
    host_inode_rows_ask(&host, &q, &at, &rc, &dead);
    return rc != EFS_OK ? -1 : dead;
}
int main(void)
{
    get_rc = EFS_OK;            assert(serve() == EFS_INODE_ROW_PRESENT && reads == 1);
    get_rc = EFS_ERR_NOT_FOUND; assert(serve() == EFS_INODE_ROW_ABSENT && reads == 1);
    busy_rc = EFS_ERR_BUSY;     assert(serve() == EFS_INODE_ROW_UNKNOWN); busy_rc = EFS_OK;
    get_rc = EFS_ERR_PROTO;     assert(serve() == EFS_INODE_ROW_UNKNOWN); get_rc = EFS_ERR_NOT_FOUND;
    read_rc = EFS_ERR_NOT_FOUND; assert(serve() == -100); read_rc = EFS_OK; /* a failed read proves nothing */
    hosted = 0;                 assert(serve() == -100 && !reads); hosted = 1;
    accepting = 0;              assert(serve() == -100 && !reads); accepting = 1;
    wire.rc = EFS_OK; wire.row[0] = EFS_INODE_ROW_PRESENT; assert(ask() == 0);
    wire.row[0] = EFS_INODE_ROW_ABSENT;                    assert(ask() == 1);
    wire.row[0] = EFS_INODE_ROW_UNKNOWN;                   assert(ask() == -1);
    wire.row[0] = EFS_INODE_ROW_ABSENT; wire.rc = EFS_ERR_BUSY; assert(ask() == -1); wire.rc = EFS_OK;
    bad_echo = 1;               assert(ask() == -1); bad_echo = 0;
    lost = 1;                   assert(ask() == -1);
    return 0;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', state + serve + ask))
    subprocess.run(['cc', *cflags(), '-std=c99', '-D_GNU_SOURCE', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    subprocess.run([d + '/t'], check=True, timeout=10)
print('PASS test_k546_row_serve')
