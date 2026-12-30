#!/usr/bin/env python3
"""K387: with a checkout that never waits for a member at its connection cap, the unchanged metadata voter walk goes to
another voter; with every voter at its cap it gives none, and the caller asks again."""
import pathlib, subprocess, tempfile

src = (pathlib.Path(__file__).resolve().parents[1] / 'src/client/inode_rpc.c').read_text()


def fn(start):
    i = src.index(start)
    return src[i:src.index('\n}\n', i) + 3]


walk = src[src.index('/* First live voter of the shard\'s group, not `skip`'):
           src.index('static struct efs_conn *rpc_owner_conn_shard(')]
code = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#define EFS_RAFT_MAX_PEERS 9
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
#define EFS_ROOT_INO 1
typedef uint32_t efs_node_id_t;
struct efs_conn { efs_node_id_t id; };
static struct { uint32_t node_count; } g_client = {3};
static struct efs_conn conns[10];
static unsigned full, down;
static efs_node_id_t noted;
static int efs_client_node_is_down(efs_node_id_t id) { return !!(down & (1u << id)); }
#define efs_client_node_avoid efs_client_node_is_down
static struct efs_conn *efs_client_conn_get(efs_node_id_t id) {
    if (full & (1u << id)) return NULL; /* the real checkout: test_node_waiter_cut.py dial_closed */
    conns[id].id = id; return &conns[id];
}
static uint8_t efs_raft_shard_group(uint32_t s) { (void)s; return 0; }
static efs_node_id_t rpc_leader_of(uint8_t g) { (void)g; return noted; }
static struct efs_conn *rpc_primary_conn(efs_node_id_t *n) { (void)n; return NULL; }
''' + fn('static uint32_t raft_group_voters(') + src[src.index('#define RPC_BUSY_MOVE_N'):src.index('\n}', src.index('static void rpc_note_ok('))+3] + walk + r'''
int main(void) {
    efs_node_id_t nid = 0;
    noted = 1;
    full = 1u << 1; /* the leader at its cap, two voters that are not */
    assert(raft_voter_conn(1, &nid) && nid == 2);
    assert(raft_voter_conn_avoid(1, &nid, 0, 0) && nid == 2);
    assert(raft_dual_voter_conn(&nid, 0) && nid == 2);
    assert(raft_voter_conn_skip(1, &nid, 2) && nid == 3);
    full = (1u << 1) | (1u << 2) | (1u << 3); /* every voter at its cap */
    assert(!raft_voter_conn(1, &nid) && !raft_dual_voter_conn(&nid, 0));
    puts("K387 voter walk: PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k387-walk-') as d:
    c = pathlib.Path(d) / 't.c'
    c.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', str(c), '-o', d + '/t'], check=True)
    subprocess.run([d + '/t'], check=True)
