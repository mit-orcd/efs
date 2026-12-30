#!/usr/bin/env python3
"""K372 ruling (b): after a failed send, rpc_send_recv_owner's next attempt reaches another voter (the owner that died is
bypassed), and four counted failures take a dead member out of the picks for the down window.

Sliced from src/client/inode_rpc.c: raft_group_voters, rpc_leader_of, rpc_forget_leader, raft_voter_conn_skip and
rpc_retry_peer. The connection layer is stubbed. The silent-owner case pins the known gap (a failed reply that arrives
after the call's deadline is not counted, so the next call picks the silent member again); the assert there must flip
when that gap is closed.
"""
import os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "client", "inode_rpc.c")

PRELUDE = r"""
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stdlib.h>
struct efs_conn { int nid; };
static struct { int node_count; } g_client;
static efs_node_id_t g_group_leader[2];
static char g_read_routes;
static int count_failures = 1;          /* 0: the failure came after the call's deadline (not a peer-health verdict) */
static int down[EFS_RAFT_MAX_PEERS + 1], streak[EFS_RAFT_MAX_PEERS + 1];
static struct efs_conn conns[EFS_RAFT_MAX_PEERS + 1];
static void efs_meta_read_route_reset(void *r) { (void)r; }
static int efs_client_node_is_down(efs_node_id_t id) { return down[id]; }
#define efs_client_node_avoid efs_client_node_is_down
static struct efs_conn *efs_client_conn_get(efs_node_id_t id) { return &conns[id]; }
static void efs_client_node_note_fail(efs_node_id_t id) {
    if (!count_failures) return;
    if (streak[id] < 1000) streak[id]++;
    if (streak[id] >= 4) down[id] = 1; /* EFS_NODE_DOWN_FAILS, the window is not modelled */
}
/* the primary fallback runs only when every voter is down or skipped: not reached in these cases */
static struct efs_conn *rpc_primary_conn(efs_node_id_t *nid_out) { *nid_out = 0; return NULL; }
"""

# group 0 (shard 0) is the metadata group of nodes 1,2,3; the pick uses the same helpers as production.
MAIN = r"""
static efs_node_id_t pick(efs_node_id_t skip) {
    efs_node_id_t nid = 0;
    struct efs_conn *c = raft_voter_conn_skip(0, &nid, skip);
    assert(c && nid);
    return nid;
}
static void fail_send(efs_node_id_t nid, efs_node_id_t *target, efs_node_id_t *skip) {
    rpc_retry_peer(0, nid, target, skip, 1);
}
int main(void) {
    efs_node_id_t target = 0, skip = 0;
    g_client.node_count = 3;

    /* D: the owner (node 1, the noted leader) dies: every send to it fails */
    g_group_leader[0] = 1; count_failures = 1;
    efs_node_id_t a = pick(0);
    assert(a == 1);
    fail_send(a, &target, &skip);
    assert(target == 0 && skip == 1);
    efs_node_id_t b = pick(skip);
    assert(b == 2 && "after a failed send the next attempt reaches another voter");
    fail_send(b, &target, &skip);  /* node 2 is up in this run; it does not fail */
    /* the next call (skip 0, as a fresh rpc_send_recv_owner starts) reaches a live voter: node 1 is still noted as leader
     * only until the failure forgot it, and the 4 counted failures put it in the down window */
    for (int i = 0; i < 3; i++) { efs_node_id_t x = pick(0); assert(x != 0); fail_send(1, &target, &skip); (void)x; }
    assert(down[1] == 1);
    assert(pick(0) != 1 && "a dead member in its down window is not picked by a new call");
    /* the new leader (node 2) answers and seals: its note is the first pick, and the slot-owner call succeeds on it */
    g_group_leader[0] = 2;
    assert(pick(0) == 2);
    puts("K372 owner pick: a dead owner is bypassed after a failed send and out of the picks after four counted failures PASS");

    /* S: a silent owner (node 2) whose failures come after the call's deadline are not counted: the next call picks it
     * again. This is the known gap (inode_rpc.c rpc_retry_peer / node_cache.c efs_client_node_note_fail). The assert is the
     * current behaviour; it must flip when the gap is closed. */
    memset(down, 0, sizeof(down)); memset(streak, 0, sizeof(streak));
    g_group_leader[0] = 1; count_failures = 0; /* node 1 is the silent owner and the lowest-id voter */
    efs_node_id_t s1 = pick(0);
    fail_send(s1, &target, &skip);
    efs_node_id_t s2 = pick(0);
    assert(s1 == 1 && s2 == 1 && "KNOWN GAP: a silent owner after its deadline is not counted, so a new call picks it again");
    puts("K372 owner pick: KNOWN GAP still open (silent owner after its deadline is retried by a new call)");
    return 0;
}
"""


def slice_text(text, header):
    i = text.index(header)
    depth, seen = 0, False
    for j in range(i, len(text)):
        c = text[j]
        if c == "{":
            depth += 1
            seen = True
        elif c == "}":
            depth -= 1
            if seen and depth == 0:
                return text[i:j + 1]
    raise SystemExit("slice: unbalanced braces for " + header)


def main():
    with open(SRC, encoding="utf-8") as f:
        text = f.read()
    parts = [
        text[text.index('#define RPC_BUSY_MOVE_N'):text.index('\n}', text.index('static void rpc_note_ok('))+3],  # K395: what the picker and the loops read
        slice_text(text, "static uint32_t raft_group_voters(uint8_t group, int n)"),
        slice_text(text, "static efs_node_id_t rpc_leader_of(uint8_t group)"),
        slice_text(text, "static void rpc_forget_leader(uint8_t group, efs_node_id_t nid, efs_node_id_t hint)"),
        slice_text(text, "static struct efs_conn *raft_voter_conn_skip(uint32_t shard,"),
        slice_text(text, "static void rpc_retry_peer(uint32_t shard, efs_node_id_t nid,"),
    ]
    src = PRELUDE + "\n" + "\n".join(parts) + "\n" + MAIN
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "owner_pick.c")
        exe = os.path.join(d, "owner_pick")
        with open(c, "w") as f:
            f.write(src)
        subprocess.run(["cc", "-std=gnu11", "-D_GNU_SOURCE", "-Wall", "-Werror", "-Wno-unused-function",
                        "-I", os.path.join(ROOT, "include"), "-I", os.path.join(ROOT, "src", "common"),
                        "-o", exe, c], check=True)
        return subprocess.run([exe]).returncode


if __name__ == "__main__":
    sys.exit(main())
