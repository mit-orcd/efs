#!/usr/bin/env python3
"""K546: a member whose own store lacks a live file's inode row must not call the file deleted.

Compiles server_raft_host_inode_reaped and what is under it (raft_host.c) over stubs of one member's store. A file whose row was ever
written by a transaction has a version key; with the row hidden on this member, its store looks exactly like that of
a deleted file, while the group's other voters still hold the row. Red on devel: the function asks nobody else.
The rule under test: every voter of the group is asked; "present" from any one wins; dead needs every answer that
arrives to say absent and a majority of the group (this member counted) to have answered. peer[] is what the two other
voters (raft ids 1 and 2) would answer EFS_MSG_INODE_ROWS_READ.
Red on devel: a live file judged deleted, and a verdict with no majority. Controls: the last two cases.
"""
import subprocess, tempfile
from pathlib import Path

import csrc
from sanitize_env import cflags

s = csrc.module('raft_host')
a = s.index('static int host_inode_row_state(')
state = s[a:s.index('\n}\n', a) + 3]
a = s.index('static int host_inode_row_dead(')
fn = s[a:s.index('\n}\n', s.index('int server_raft_host_inode_reaped(')) + 3]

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
#include "efs/protocol.h"
#include "efs/kv_key.h"
struct efs_kv;
struct efs_meta_row { int unused; };
struct efs_raft_host { struct efs_kv *kv; int raft_id; };
static struct efs_raft_host host = { (struct efs_kv *)1 }, *g_host = &host;
static uint64_t server_raft_host_read_stamp(void) { return 0; }
static int server_raft_host_read_stable(uint64_t s) { (void)s; return 1; } /* K664 */
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_group_incompatible(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
/* this member's store: the inode row is not there, the version key is, no intent */
__attribute__((unused)) static uint32_t host_route_voters(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 7u; }
__attribute__((unused)) static int hosts_group(int rid, uint32_t v) { return (v >> rid) & 1u; }
/* 1 present, 0 absent, -1 no answer */
static int peer[2], asked;
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
static int host_inode_rpc_peer(struct efs_raft_host *h, int rid, uint8_t t, const void *req, uint32_t qn,
                               uint8_t rt, void *out, uint32_t n)
{
    const struct efs_msg_inode_rows_read *q = req;
    struct efs_msg_inode_rows_read_reply *r = out;
    (void)h;
    assert(t == EFS_MSG_INODE_ROWS_READ && rt == EFS_MSG_INODE_ROWS_READ_REPLY && n == sizeof(*r));
    assert(qn == offsetof(struct efs_msg_inode_rows_read, ino) + q->count * sizeof(q->ino[0]));
    asked++;
    if (peer[rid - 1] < 0) return -1;
    r->rc = EFS_OK; r->group = q->group; r->count = q->count;
    memset(r->row, peer[rid - 1] ? EFS_INODE_ROW_PRESENT : EFS_INODE_ROW_ABSENT, q->count);
    return 0;
}
#define EFS_RAFT_MAX_PEERS 32
#define efs_telemetry_log(level, ...) printf(__VA_ARGS__)
static int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t i, struct efs_meta_row *r)
{ (void)kv; (void)i; (void)r; return EFS_ERR_NOT_FOUND; }
static int efs_txn_key_busy(struct efs_kv *kv, const uint8_t *k, uint32_t n) { (void)kv; (void)k; (void)n; return EFS_OK; }
static int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *k, uint32_t n, uint64_t *v)
{ (void)kv; (void)k; (void)n; *v = 1; return EFS_OK; }
int efs_kv_key_inode(uint32_t sh, efs_ino_t i, uint8_t *out, uint32_t *len) { (void)sh; (void)i; out[0] = 0; *len = 1; return EFS_OK; }
uint8_t efs_raft_shard_group(uint32_t sh) { (void)sh; return 0; }
@FN@
int main(void)
{
    static const struct { int a, b, dead; const char *what; } c[] = {
        { 0,  1, 0, "live file: one voter absent, the other present" },
        {-1, -1, 0, "no other voter answers: no majority" },
        { 0,  0, 1, "absent on every voter" },
        { 0, -1, 1, "absent on the one voter that answers: a majority" },
    };
    int bad = 0;
    for (unsigned i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        int dead = 0, rc;
        peer[0] = c[i].a;
        peer[1] = c[i].b;
        rc = server_raft_host_inode_reaped(1000, &dead);
        if ((rc == EFS_OK && dead) != c[i].dead) { printf("FAIL %s: dead=%d rc=%d\n", c[i].what, dead, rc); bad = 1; }
    }
    /* 1,024 dead files of both groups: one request per group and voter, not one per file. */
    static efs_ino_t ino[EFS_INODE_ROWS_MAX];
    static int rc[EFS_INODE_ROWS_MAX];
    static uint8_t dead[EFS_INODE_ROWS_MAX];
    for (unsigned i = 0; i < EFS_INODE_ROWS_MAX; i++) ino[i] = 1000 + i;
    peer[0] = peer[1] = 0;
    asked = 0;
    server_raft_host_inodes_reaped(ino, EFS_INODE_ROWS_MAX, rc, dead);
    for (unsigned i = 0; i < EFS_INODE_ROWS_MAX; i++)
        if (rc[i] != EFS_OK || !dead[i]) { printf("FAIL batch: file %u rc=%d\n", i, rc[i]); return 1; }
    if (asked > 4) { printf("FAIL batch: %d requests for 1024 files\n", asked); bad = 1; }
    return bad;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', state + fn))
    subprocess.run(['cc', *cflags(), '-std=c99', '-D_GNU_SOURCE', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    p = subprocess.run([d + '/t'])
    print('PASS' if not p.returncode else 'FAIL', 'test_k546_hidden_row')
    raise SystemExit(p.returncode)
