#!/usr/bin/env python3
"""K546: a RESOLVE applying between a member's two reads of one file must not read as "the row is not there".

Compiles the asking end (server_raft_host_inode_reaped and what is under it) and the answering end
(server_raft_host_inode_rows_serve) of raft_host.c over a store whose create resolves right after the first read:
before it, no row, an intent, no version; after it, the row, no intent, a version. Red on 5bd01db70e, which reads the
row once, before the intent: absent, then no intent, and the live file's fragments may go.
"""
import subprocess, tempfile
from pathlib import Path

import csrc
from sanitize_env import cflags

s = csrc.module('raft_host')
a = s.find('static int host_inode_row_state(')  # not on 5bd01db70e, where the two ends read by themselves
state = s[a:s.index('\n}\n', a) + 3] if a >= 0 else ''
a = s.index('void server_raft_host_inode_rows_serve(')
serve = s[a:s.index('\n}\n', a) + 3]
a = s.index('static int host_inode_row_dead(')
asking = s[a:s.index('\n}\n', s.index('int server_raft_host_inode_reaped(')) + 3]

C = r'''
#include <stddef.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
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
static struct efs_raft_host host = { (struct efs_kv *)1, 0 }, *g_host = &host;
static uint64_t server_raft_host_read_stamp(void) { return 0; }
static int server_raft_host_read_stable(uint64_t s) { (void)s; return 1; } /* K664 */
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_group_incompatible(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
#define EFS_RAFT_MAX_PEERS 8
uint8_t efs_raft_shard_group(uint32_t sh) { (void)sh; return 0; }
static uint32_t host_route_voters(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 7u; }
static int hosts_group(int rid, uint32_t v) { return (v >> rid) & 1u; }
#define efs_telemetry_log(level, ...) printf(__VA_ARGS__)

/* The store being read: LOST never has the row; RACING resolves a create after its first read. */
enum { LOST, RACING };
static int store, resolved;
static void read_done(void) { if (store == RACING) resolved = 1; }
static int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t i, struct efs_meta_row *r)
{ (void)kv; (void)i; (void)r; int rc = resolved ? EFS_OK : EFS_ERR_NOT_FOUND; read_done(); return rc; }
static int efs_txn_key_busy(struct efs_kv *kv, const uint8_t *k, uint32_t n)
{ (void)kv; (void)k; (void)n; int rc = store == RACING && !resolved ? EFS_ERR_BUSY : EFS_OK; read_done(); return rc; }
static int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *k, uint32_t n, uint64_t *v)
{ (void)kv; (void)k; (void)n; *v = store == LOST || resolved; read_done(); return EFS_OK; }
int efs_kv_key_inode(uint32_t sh, efs_ino_t i, uint8_t *out, uint32_t *len) { (void)sh; (void)i; out[0] = 0; *len = 1; return EFS_OK; }

void server_raft_host_inode_rows_serve(const struct efs_msg_inode_rows_read *q, struct efs_msg_inode_rows_read_reply *r);
static int answer_end, served; /* 1: voter 1 is this code over the racing store, voter 2 is silent */
static int host_inode_rpc_peer(struct efs_raft_host *h, int rid, uint8_t t, const void *q, uint32_t qn,
                               uint8_t rt, void *out, uint32_t n)
{
    const struct efs_msg_inode_rows_read *in = q;
    struct efs_msg_inode_rows_read_reply *r = out;
    (void)h; (void)t; (void)qn; (void)rt; (void)n;
    if (!answer_end) { /* both other voters say absent: the worst a local "absent" can meet */
        r->rc = EFS_OK; r->group = in->group; r->count = in->count;
        memset(r->row, EFS_INODE_ROW_ABSENT, in->count);
        return 0;
    }
    if (rid != 1) return -1;
    int mine = store;
    store = RACING; resolved = 0;
    server_raft_host_inode_rows_serve(in, r);
    served = r->row[0];
    store = mine; resolved = 0;
    return 0;
}
@FN@
int main(void)
{
    int dead = 0, rc, bad = 0;

    store = RACING; resolved = 0;
    rc = server_raft_host_inode_reaped(1000, &dead);
    if (rc != EFS_OK || dead) { printf("FAIL asking end: rc=%d dead=%d (a live file may be reclaimed)\n", rc, dead); bad = 1; }

    answer_end = 1; store = LOST; resolved = 0; dead = 0;
    rc = server_raft_host_inode_reaped(1000, &dead);
    if (served != EFS_INODE_ROW_PRESENT || rc != EFS_OK || dead) {
        printf("FAIL answering end: answered %d (present is %d), rc=%d dead=%d\n", served, EFS_INODE_ROW_PRESENT, rc, dead);
        bad = 1;
    }
    return bad;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', state + serve + asking))
    subprocess.run(['cc', *cflags(), '-std=c99', '-D_GNU_SOURCE', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    p = subprocess.run([d + '/t'], timeout=10)
    print('PASS' if not p.returncode else 'FAIL', 'test_k546_resolve_between')
    raise SystemExit(p.returncode)
