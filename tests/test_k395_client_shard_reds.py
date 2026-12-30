#!/usr/bin/env python3
"""K395 client reds (shard loop): rpc_send_recv_shard_once and raft_voter_conn_skip, cut from src/client/inode_rpc.c,
run on the scripted network of test_k395_client_dual_reds.py. Shard 1 is group 0 (voters nodes 1, 2, 3). The
cached leader of the group is a scripted value (rpc_leader_of), as the real picker reads it. The LOOKUP (type 43)
is a read: the shard loop picks the cached leader first, and a BUSY does not move it off that member.

Reds (must fail on devel; they state the client rule the K395 fix will implement):
  S1 LOOKUP: the cached leader (member 2) answers hintless BUSY forever, member 3 answers OK. The rule moves on after
     N=2 hintless BUSYs: member 2 is asked at most 3 times, and the call completes at member 3.
  S2 K421 on the shard loop: member 2 hints 3 and member 3 hints 2 (NOT_PRIMARY). Each hint follow is paced.
Guards (must stay green):
  SG1 K209-shaped: the leader answers BUSY x5 then OK; members 1 and 3 answer hintless BUSY forever.
  SG2 a send failure to the cached leader moves the read to another group-0 voter (node 1 or 3), which answers OK.
Picks, no network:
  P1  with no cached leader, the last member that gave a terminal answer is picked first, unless skipped.
  V1  raft_voter_conn_avoid (K372 abandon) passes over the dead voters and the skipped one; all dead: the plain pick.
Run: python3 tests/test_k395_client_shard_reds.py"""
import os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_k395_client_dual_reds as D  # the scripted network, shared stubs and reset()

src = open(os.path.join(ROOT, "src", "client", "inode_rpc.c")).read()
ONCE = src[src.index("static int rpc_send_recv_shard_once(uint32_t shard, uint8_t type, const void *req,"):]
ONCE = ONCE[:ONCE.index("\n}\n") + 3]
PICK = src[src.index("static struct efs_conn *raft_voter_conn_skip(uint32_t shard,"):]
PICK = PICK[:PICK.index("\n}\n") + 3]
RETRY = src[src.index("static void rpc_retry_peer(uint32_t shard, efs_node_id_t nid,"):]
NOTE = src[src.index("#define RPC_BUSY_MOVE_N 3"):]
NOTE = NOTE[:NOTE.index("\n}\n", NOTE.index("static void rpc_note_ok(")) + 3]
RETRY = RETRY[:RETRY.index("\n}\n") + 3]
AVOID = src[src.index("static struct efs_conn *raft_voter_conn_avoid("):]
AVOID = AVOID[:AVOID.index("\n}\n") + 3]
UNBIND = src[src.index("static void rpc_unbind_request_end("):]
UNBIND = UNBIND[:UNBIND.index("\n}\n") + 3]

EXTRA = r'''#include "efs/metrics.h"
static efs_node_id_t cached_leader = 2;
static int g_read_routes;
static efs_node_id_t rpc_leader_of(uint8_t g) { (void)g; return cached_leader; }
static void rpc_forget_leader(uint8_t g, efs_node_id_t n, uint32_t p) { (void)g; (void)p; if (cached_leader == n) cached_leader = 0; }
static void rpc_learn_leader(void *r) { (void)r; }
static void rpc_busy_answered(uint8_t t, void *r) { (void)t; (void)r; }
static void efs_client_node_note_ok(efs_node_id_t n) { (void)n; }
static void efs_client_node_note_fail(efs_node_id_t n) { (void)n; }
static int rpc_fault_xattr_reply(uint8_t t, const void *q, uint32_t l, uint8_t *rt, void **p, uint32_t *pl) { (void)t;(void)q;(void)l;(void)rt;(void)p;(void)pl; return 0; }
static int rpc_fault_create_reply(uint8_t t, const void *q, uint32_t l, uint8_t *rt, void **p, uint32_t *pl) { (void)t;(void)q;(void)l;(void)rt;(void)p;(void)pl; return 0; }
static int rpc_fault_unlink_reply(uint8_t t, const void *q, uint32_t l, uint8_t *rt, void **p, uint32_t *pl) { (void)t;(void)q;(void)l;(void)rt;(void)p;(void)pl; return 0; }
static uint64_t efs_meta_read_route_key(uint8_t t, const void *q, uint32_t l) { (void)t;(void)q;(void)l; return 1; }
static efs_node_id_t efs_meta_read_route_get(void *tab, uint64_t k) { (void)tab;(void)k; return 0; }
static void efs_meta_read_route_note(void *tab, uint64_t k, efs_node_id_t n) { (void)tab;(void)k;(void)n; }
struct efs_metric_scope efs_metric_begin(enum efs_metric id) { struct efs_metric_scope s; memset(&s, 0, sizeof s); (void)id; return s; }
void efs_metric_end(struct efs_metric_scope *s) { (void)s; }
static void efs_client_conn_await_reply_dummy(void) {}
static int raft_group_voters_dummy(void) { return 0; }
static int efs_client_node_is_down_dummy(void) { return 0; }
static struct efs_conn *rpc_primary_conn(efs_node_id_t *nid) { (void)nid; return NULL; }
/* A read with no caller deadline takes its own wait scope; no clock runs here, so efs_wait_over() never ends it. */
struct efs_wait_scope { int x; };
#define EFS_WAIT_B_MS 30000
static void efs_wait_scope_enter(struct efs_wait_scope *sc, unsigned long long e) { (void)sc; (void)e; }
static void efs_wait_scope_leave(struct efs_wait_scope *sc) { (void)sc; }
static unsigned long long efs_request_end_ms(void) { return 0; }
static unsigned long long efs_wait_now_ms(void) { return 0; }
static void efs_client_rpc_set_deadline_ms(unsigned long long d) { (void)d; }
static __thread int rpc_tl_busy_to_caller; /* K410: 0, no SETATTR here */
static __thread __attribute__((unused)) int rpc_tl_expired;
'''
# the shared D.PRE defines raft_group_voters, efs_client_node_is_down, raft_voter_conn, and the stub set
SHARD_PRE = D.PRE.replace('#include "efs/common.h"\n', '#include "efs/common.h"\n#include <time.h>\n') + EXTRA
# A read with no caller deadline is now ended by its own wait scope, not by an attempt count: with no clock here, the
# scope ends after 64 pauses (30 s of the BUSY curve is more, so no case that must complete comes near it).
assert SHARD_PRE.count('(void)w; return 0; }') >= 1
SHARD_PRE = SHARD_PRE.replace('static int efs_wait_over(struct efs_wait *w) { (void)w; return 0; }',
                              'static int efs_wait_over(struct efs_wait *w) { (void)w; return pauses > 64; }')

POST = r'''
static int call_shard(uint8_t type, uint8_t *req, uint32_t req_len) {
    struct efs_msg_inode_reply reply; uint32_t copied = 0;
    memset(&reply, 0, sizeof reply);
    return rpc_send_recv_shard_once(1, type, req, req_len, 0x6F, &reply, sizeof reply, sizeof reply, &copied, NULL);
}
static int fails2;
int main(void) {
    uint8_t req[64]; memset(req, 0x5A, sizeof req);
    /* S1: LOOKUP, cached leader 2 answers hintless BUSY forever, member 3 OK */
    reset(); cached_leader = 2;
    reply_script(2, EFS_INODE_RPC_BUSY, 0);
    reply_script(3, EFS_INODE_RPC_OK, 0);
    int rc = call_shard(EFS_MSG_INODE_LOOKUP, req, sizeof req);
    check(rc == EFS_OK, "S1 LOOKUP: a cached leader that answers hintless BUSY does not hold the read; member 3 answers OK");
    check(sends_to(2) <= 3, "S1b LOOKUP: the cached leader is asked at most 3 times before the loop moves on");
    /* S2: K421 on the shard loop: hint ping-pong 2 -> 3 -> 2 is paced */
    reset(); cached_leader = 2;
    reply_script(2, EFS_INODE_RPC_NOT_PRIMARY, 3);
    reply_script(3, EFS_INODE_RPC_NOT_PRIMARY, 2);
    call_shard(EFS_MSG_INODE_LOOKUP, req, sizeof req);
    check(hint_follow_unpaused == 0, "S2 a NOT_PRIMARY hint is followed with a pause on the shard loop (K421)");
    /* SG1 (K209-shaped): the cached leader (member 2, the coordinator) answers BUSY five times then OK; members 1 and 3
     * answer hintless BUSY forever. With N=3 the read leaves the leader after three BUSYs, cycles the other voters,
     * and returns to the coordinator, which completes it. */
    reset(); cached_leader = 2;
    for (int i = 0; i < 5; i++) queue_reply(2, EFS_INODE_RPC_BUSY, 0);
    reply_script(2, EFS_INODE_RPC_OK, 0);
    reply_script(1, EFS_INODE_RPC_BUSY, 0);
    reply_script(3, EFS_INODE_RPC_BUSY, 0);
    rc = call_shard(EFS_MSG_INODE_LOOKUP, req, sizeof req);
    check(rc == EFS_OK && sends_to(2) >= 5, "SG1 K209-shaped: a coordinator BUSY x5 then OK completes the read at the coordinator after the others are tried");
    /* S3: the cached leader 3 is BUSY for a while and 1 and 2 know no leader: skipped, then asked again, not BUSY. */
    reset(); cached_leader = 3; g_last_ok[0] = 0;
    for (int i = 0; i < 4; i++) queue_reply(3, EFS_INODE_RPC_BUSY, 0);
    reply_script(3, EFS_INODE_RPC_OK, 0);
    reply_script(1, EFS_INODE_RPC_NOT_PRIMARY, 0);
    reply_script(2, EFS_INODE_RPC_NOT_PRIMARY, 0);
    rc = call_shard(EFS_MSG_INODE_LOOKUP, req, sizeof req);
    check(rc == EFS_OK, "S3 LOOKUP: a skipped BUSY leader is asked again once every other voter has refused with no hint");
    /* SG2: send to the cached leader fails; the read moves on to another group-0 voter and answers OK */
    reset(); cached_leader = 2;
    mem[2].fail_send = 1;
    reply_script(3, EFS_INODE_RPC_OK, 0);
    rc = call_shard(EFS_MSG_INODE_LOOKUP, req, sizeof req);
    check(rc == EFS_OK && sends_to(2) == 1, "SG2 a send failure to the cached leader is not retried there: the read moves on and completes");
    /* P1: no cached leader: the member that last gave a terminal answer is picked first, unless it is the skipped one */
    efs_node_id_t nid = 0;
    reset(); cached_leader = 0; g_last_ok[0] = 0;
    reply_script(1, EFS_INODE_RPC_NOT_PRIMARY, 3);
    reply_script(3, EFS_INODE_RPC_OK, 0);
    check(call_shard(EFS_MSG_INODE_LOOKUP, req, sizeof req) == EFS_OK, "P1 setup: member 3 answers the lookup");
    check(raft_voter_conn_skip(1, &nid, 0) && nid == 3, "P1 last-OK pick: member 3 answered last and is picked first");
    check(raft_voter_conn_skip(1, &nid, 3) && nid != 3, "P1b last-OK pick: not when it is the skipped member");
    /* V1: raft_voter_conn_avoid, the K372 abandon's picker: `dead` (bit n-1 = node n) is not picked while an untried
     * voter remains, or a silent owner takes every attempt and the create ends with its outcome unknown. */
    reset(); cached_leader = 2; g_last_ok[0] = 0;
    check(raft_voter_conn_avoid(1, &nid, 0, 0) && nid == 2, "V1 nothing dead: the cached leader");
    check(raft_voter_conn_avoid(1, &nid, 0, 1u << 1) && nid == 1, "V1b the cached leader is dead: the first untried voter");
    check(raft_voter_conn_avoid(1, &nid, 0, 1u << 0 | 1u << 1) && nid == 3, "V1c two voters dead: the third");
    check(raft_voter_conn_avoid(1, &nid, 1, 1u << 1) && nid == 3, "V1d the skipped voter is not picked either");
    check(raft_voter_conn_avoid(1, &nid, 0, 1u << 0 | 1u << 1 | 1u << 2) && nid == 2, "V1e every voter dead: the plain pick");
    printf("%s\n", fails ? "FAIL k395 client shard reds" : "PASS k395 client shard reds");
    return fails ? 1 : 0;
}
'''


def main():
    tmp = tempfile.mkdtemp(prefix="k395shard-")
    c = os.path.join(tmp, "shard.c"); exe = os.path.join(tmp, "shard")
    body = SHARD_PRE + NOTE + D.PRE_STATE + PICK + AVOID + RETRY + UNBIND + ONCE + POST
    # the dual PRE's own raft_dual_voter_conn is not needed here; it is unused, the shard picker is cut instead
    with open(c, "w") as f:
        f.write(body)
    cmd = ["cc", "-std=gnu11", "-w", f"-I{os.path.join(ROOT, 'include')}", "-o", exe, c]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[:3000]); print("FAIL build"); return 1
    r = subprocess.run([exe], capture_output=True, text=True)
    print(r.stdout, end="")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
