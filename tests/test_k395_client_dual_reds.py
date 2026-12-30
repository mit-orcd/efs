#!/usr/bin/env python3
"""K395 client reds (dual loop): rpc_send_recv_dual_once and raft_dual_voter_conn, cut from src/client/inode_rpc.c,
run against a scripted three-member network (dual voters are nodes 2 and 3; node 1 is a voter of group 0 only).
Each member answers from a script: BUSY (hintless or pointing at a leader), NOT_PRIMARY with a hint, OK, or a send
failure. Retry pauses are counted, not slept. The member picker is the real one (no memory of the last OK member).

Reds (must fail on devel; they state the client rule the K395 fix will implement):
  R1 REPORT: member 2 answers hintless BUSY forever, member 3 names member 2 (NOT_PRIMARY hint 2). Ruling (i): a hint
     back to the BUSY member is followed, paced and bounded by the attempt cap (16), so the call terminates.
  R2 a NOT_PRIMARY hint is followed with a pause (K421): no hint follow may come straight after its reply.
  R3 REPORT: after member 2's hintless BUSYs the call completes at member 3 (OK) instead of stopping BUSY.
  R4 the picker remembers the last member that answered OK: the next call's first pick is that member.
Guards (must stay green under the rule):
  G1 K209-shaped: the coordinator answers BUSY x5 then OK; member 3 answers hintless BUSY forever. The call completes at the coordinator.
  G2 a REPORT whose send to member 2 fails is resent with the same request (guard, green).
Run: python3 tests/test_k395_client_dual_reds.py"""
import os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src = open(os.path.join(ROOT, "src", "client", "inode_rpc.c")).read()


def cut(text, head, must_have_brace=True):
    a = text.rindex(head)
    b = text.index("\n}\n", a) + 3
    return text[a:b]


ONCE = cut(src, "static int rpc_send_recv_dual_once(uint8_t type, const void *req, uint32_t req_len,\n                                   uint8_t expect")
PICK = cut(src, "static struct efs_conn *raft_dual_voter_conn(efs_node_id_t *nid_out,")
NOTE = src[src.index("#define RPC_BUSY_MOVE_N 3"):]
NOTE = NOTE[:NOTE.index("\n}\n", NOTE.index("static void rpc_note_ok(")) + 3]

PRE = r'''#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
#include "efs/protocol.h"
#include "efs/raft.h"
#include "efs/common.h"
struct efs_conn { efs_node_id_t nid; };
struct efs_wait { int x; };
static struct { int node_count; } g_client;
static __thread efs_node_id_t rpc_tl_avoid;
static unsigned long long rpc_tl_sent; static int rpc_tl_lost; static __thread __attribute__((unused)) unsigned rpc_tl_cut; /* K589 */
static efs_node_id_t rpc_tl_answer_nid; static unsigned rpc_tl_answer_status;
static struct efs_conn conns[8];
/* ---- scripted network ---- */
#define MAXQ 32
struct member { int connected; int fail_send; int nq; uint8_t st[MAXQ]; uint32_t primary[MAXQ]; int dflt; uint8_t dst; uint32_t dprimary; };
static struct member mem[8];
static int pauses;
static int last_send_nid;
static efs_node_id_t sends_nid[256]; static int nsends;
static int hint_follow_unpaused;     /* a NOT_PRIMARY hint followed with no pause since its reply */
static int last_hint_np; static int pauses_at_reply;
static int replies_to[8];
static efs_node_id_t next_skipless;  /* unused */
static uint32_t g2_voters = 0xEu;
static uint32_t group_voters_of(uint8_t g) { return g == EFS_RAFT_GROUP_SHARD ? 0x7u : g2_voters; }
static uint32_t raft_group_voters(uint8_t g, int n) { (void)n; return group_voters_of(g); }
static int efs_client_node_is_down(efs_node_id_t id) { (void)id; return 0; }
#define efs_client_node_avoid efs_client_node_is_down
static struct efs_conn *efs_client_conn_get(efs_node_id_t id) {
    if (id < 1 || id > 7 || !mem[id].connected) return NULL;
    conns[id].nid = id; return &conns[id];
}
static struct efs_conn *raft_voter_conn(uint64_t ino, efs_node_id_t *nid) { (void)ino; (void)nid; return NULL; }
static int rpc_writer_retry_pause(unsigned attempt) { (void)attempt; pauses++; return 0; }
static void rpc_prof_add(uint8_t t, unsigned long long a, unsigned long long b, unsigned long long c, unsigned long long d) { (void)t;(void)a;(void)b;(void)c;(void)d; }
static unsigned long long rpc_prof_now_us(void) { return 0; }
static int rpc_prof_enabled(void) { return 0; }
static const char *rpc_req_ident(uint8_t t, const void *r, uint32_t l, char *b, size_t n) { (void)t;(void)r;(void)l; snprintf(b, n, "x"); return b; }
static int rpc_past_deadline(void) { return 0; }
static int efs_client_rpc_past_deadline(void) { return 0; }
static int efs_wait_over(struct efs_wait *w) { (void)w; return 0; }
static int efs_wait_current(void) { return 0; }
static void efs_wait_begin(struct efs_wait *w) { (void)w; }
static void efs_wait_done(struct efs_wait *w) { (void)w; }
static void efs_conn_set_recv_timeout(struct efs_conn *c, int ms) { (void)c; (void)ms; }
static void efs_client_conn_drop(efs_node_id_t nid, struct efs_conn *c) { (void)nid; (void)c; }
static void efs_client_conn_release(efs_node_id_t nid, struct efs_conn *c) { (void)nid; (void)c; }
static void efs_client_conn_await_reply(efs_node_id_t nid, struct efs_conn *c) { (void)nid; (void)c; }
static int efs_client_conn_was_cut(efs_node_id_t nid, struct efs_conn *c) { (void)nid; (void)c; return 0; } /* no member wait here */
static void efs_request_end_renew(void) {} /* no request end here */
static int stale_to_caller(uint8_t t) { (void)t; return 0; }
static int stale_retryable(uint8_t t) { (void)t; return 0; }
static int stale_names_other(uint32_t p, efs_node_id_t n) { (void)p; (void)n; return 0; }
static int rpc_type_mutates(uint8_t t, const void *r, uint32_t l) { (void)t;(void)r;(void)l; return 0; }
static int rpc_reply_wait_cut(uint8_t t, const void *r, uint32_t l) { (void)t;(void)r;(void)l; return 0; }
static void rpc_note_slow_ok(uint8_t t, int a, int b, uint8_t s, unsigned long long t0) { (void)t;(void)a;(void)b;(void)s;(void)t0; }
static void opid_retry_ack(void *r, uint32_t l) { (void)r; (void)l; }
static int efs_client_session_check(void) { return 0; }
static unsigned long long efs_client_rpc_deadline_ms(void) { return 0; }
static int efs_client_rpc_bounded(void) { return 0; }
int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *p, uint32_t len) {
    (void)type; (void)p; (void)len;
    last_send_nid = c->nid;
    if (nsends < 256) sends_nid[nsends++] = c->nid;
    if (last_hint_np && pauses == pauses_at_reply) hint_follow_unpaused++;
    last_hint_np = 0;
    return mem[c->nid].fail_send ? -1 : 0;
}
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *rtype, void **payload, uint32_t *plen) {
    struct member *m = &mem[c->nid];
    struct efs_msg_inode_reply *r = calloc(1, sizeof *r);
    if (m->nq > 0) { r->status = m->st[0]; r->primary_id = m->primary[0];
        memmove(m->st, m->st + 1, m->nq - 1); memmove(m->primary, m->primary + 1, sizeof(uint32_t) * (m->nq - 1)); m->nq--; }
    else { r->status = m->dst; r->primary_id = m->dprimary; }
    replies_to[c->nid]++;
    last_hint_np = r->status == EFS_INODE_RPC_NOT_PRIMARY && r->primary_id != 0;
    pauses_at_reply = pauses;
    *rtype = (uint8_t)0x6F; *payload = r; *plen = sizeof *r;
    return 0;
}
'''
PRE += "static uint8_t dummy_expect;\n"
PRE += "#define EFS_ROOT_INO 1ull\n"
PRE += "static const char *dummy_s;\n"
PRE += "static struct efs_conn *raft_dual_voter_conn_dummy(void) { return NULL; }\n"
PRE += "unsigned long long rpc_prof_dummy(void) { return 0; }\n"

PRE_STATE = r'''
static void reset(void) {
    memset(mem, 0, sizeof mem); pauses = 0; nsends = 0; hint_follow_unpaused = 0; last_hint_np = 0;
    memset(replies_to, 0, sizeof replies_to); g_client.node_count = 3;
    mem[1].connected = 1; mem[2].connected = 1; mem[3].connected = 1;
    mem[1].dst = EFS_INODE_RPC_OK;
}
static void reply_script(efs_node_id_t n, uint8_t st, uint32_t primary) { mem[n].dflt = 1; mem[n].dst = st; mem[n].dprimary = primary; }
static void queue_reply(efs_node_id_t n, uint8_t st, uint32_t primary) { int q = mem[n].nq++; mem[n].st[q] = st; mem[n].primary[q] = primary; }
static int fails;
static void check(int c, const char *m) { printf("%s %s\n", c ? "ok  " : "FAIL", m); if (!c) fails++; }
static int sends_to(efs_node_id_t n) { int c = 0; for (int i = 0; i < nsends; i++) c += sends_nid[i] == n; return c; }
'''

POST = r'''
static int call(uint8_t type, uint8_t *req, uint32_t req_len) {
    struct efs_msg_inode_reply reply;
    memset(&reply, 0, sizeof reply);
    return rpc_send_recv_dual_once(type, req, req_len, 0x6F, &reply, sizeof reply, 0);
}

int main(void) {
    uint8_t req[64]; memset(req, 0x5A, sizeof req);
    /* R1: REPORT, member 2 hintless BUSY forever, member 3 hints 2 */
    reset();
    reply_script(2, EFS_INODE_RPC_BUSY, 0);
    reply_script(3, EFS_INODE_RPC_NOT_PRIMARY, 2);
    int rc = call(EFS_MSG_REPORT_CHUNKS, req, sizeof req);
    check(sends_to(2) + sends_to(3) <= 16, "R1 REPORT: a hint back to the BUSY member is bounded by the attempt cap (16 sends)");
    /* R2: a hinted NOT_PRIMARY is followed only after a pause (K421) */
    reset();
    reply_script(2, EFS_INODE_RPC_BUSY, 0);
    reply_script(3, EFS_INODE_RPC_NOT_PRIMARY, 2);
    call(EFS_MSG_INODE_UNLINK, req, sizeof req);
    check(hint_follow_unpaused == 0, "R2 a NOT_PRIMARY hint is followed with a pause, not at network speed");
    /* R3: REPORT, member 2 hintless BUSY forever, member 3 OK -> the call completes at 3 */
    reset();
    reply_script(2, EFS_INODE_RPC_BUSY, 0);
    reply_script(3, EFS_INODE_RPC_OK, 0);
    rc = call(EFS_MSG_REPORT_CHUNKS, req, sizeof req);
    check(rc == EFS_OK, "R3 REPORT: a hintless BUSY member does not hold the call; member 3 answers OK");
    /* R4: remember the last OK member: the next call's first pick is member 3 */
    reset();
    reply_script(2, EFS_INODE_RPC_BUSY, 0);
    reply_script(3, EFS_INODE_RPC_OK, 0);
    call(EFS_MSG_REPORT_CHUNKS, req, sizeof req);
    int before = nsends;
    call(EFS_MSG_INODE_UNLINK, req, sizeof req);
    check(nsends > before && sends_nid[before] == 3, "R4 the next call's first pick is the member that last answered OK");
    /* G1 (K209-shaped): the coordinator (member 2) answers BUSY five times (a publish wait, contention, a stamp not yet
     * there) and then OK; member 3 is a non-coordinator that answers hintless BUSY forever. With N=3 the loop moves to
     * member 3 after three BUSYs, then back to member 2 once member 3 has used its three. The call completes at the
     * coordinator, within the attempt cap. */
    reset();
    for (int i = 0; i < 5; i++) queue_reply(2, EFS_INODE_RPC_BUSY, 0);
    reply_script(2, EFS_INODE_RPC_OK, 0);
    reply_script(3, EFS_INODE_RPC_BUSY, 0);
    rc = call(EFS_MSG_REPORT_CHUNKS, req, sizeof req);
    check(rc == EFS_OK && sends_to(2) >= 5, "G1 K209-shaped: a coordinator BUSY x5 then OK still completes at the coordinator after a move to member 3");
    /* G2: a REPORT whose send to member 2 fails is resent (same request, same identity; the loop keeps its
     * member for a replay of the same-host receipt). Source: the send-failure branch of rpc_send_recv_dual_once. */
    reset();
    mem[2].fail_send = 1;
    reply_script(3, EFS_INODE_RPC_OK, 0);
    rc = call(EFS_MSG_REPORT_CHUNKS, req, sizeof req);
    check(sends_to(2) >= 2, "G2 a REPORT whose send fails is resent (the same request again) rather than dropped");
    /* G3: three dual voters. 1 names coordinator 3, which is BUSY for a while; after that 1 and 2 know no leader. Once
     * both have refused, the skipped 3 is asked again and the call completes there, not stops BUSY. */
    reset(); g2_voters = 0x7u; g_last_ok[0] = 0;
    queue_reply(1, EFS_INODE_RPC_NOT_PRIMARY, 3);
    reply_script(1, EFS_INODE_RPC_NOT_PRIMARY, 0);
    reply_script(2, EFS_INODE_RPC_NOT_PRIMARY, 0);
    for (int i = 0; i < 4; i++) queue_reply(3, EFS_INODE_RPC_BUSY, 0);
    reply_script(3, EFS_INODE_RPC_OK, 0);
    rc = call(EFS_MSG_REPORT_CHUNKS, req, sizeof req);
    check(rc == EFS_OK, "G3 REPORT: a skipped BUSY member is asked again once every other voter has refused with no hint");
    printf("%s\n", fails ? "FAIL k395 client dual reds" : "PASS k395 client dual reds");
    return fails ? 1 : 0;
}
'''


def main():
    tmp = tempfile.mkdtemp(prefix="k395dual-")
    c = os.path.join(tmp, "dual.c"); exe = os.path.join(tmp, "dual")
    with open(c, "w") as f:
        f.write(PRE + NOTE + PRE_STATE + PICK + ONCE + POST)
    cmd = ["cc", "-std=gnu11", "-w", f"-I{os.path.join(ROOT, 'include')}", "-o", exe, c]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[:3000]); print("FAIL build"); return 1
    r = subprocess.run([exe], capture_output=True, text=True)
    print(r.stdout, end="")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
