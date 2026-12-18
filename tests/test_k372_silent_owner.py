#!/usr/bin/env python3
"""K372 gap (fable, Dec 18): a powered-off or partitioned owner sends no reset, so every abandon attempt times out at its
deadline, the timeout is not counted (node_cache rule kept), and the next attempt's stateless owner send starts at the
same silent voter again. The drain never reaches the new leader.

Reds (each must fail at head 21918ede6):
 1. the owner's host is silent (timeouts, no reset), a new leader exists: the seal lands within two attempts
 2. two of three voters are silent: the seal lands within three attempts
 3. (guard, not a red) the answering voter replies NOT_PRIMARY with a hint: production follows it in the same call

Sliced from src/client/inode_rpc.c: efs_client_create_abandon and its helpers (pause, revocation, resume, reset).
The owner send is modelled: at head a stateless send reaches voter 1 every attempt. The fix carries the failed voters
across attempts (rpc_send_recv_owner_avoid); this stub models that send.
"""
import os, subprocess, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_k372_client_abandon as base

ROOT = base.ROOT
SRC = base.SRC

OWNER = r"""
/* owner model: voters 1..3; silent voters never answer (the call burns its deadline, no count); the leader seals;
 * a follower answers NOT_PRIMARY with a hint naming the leader, and the call follows the hint at once, as
 * rpc_send_recv_shard_once does (inode_rpc.c: hinted=1, target=primary_id, same call). The first send of each call
 * goes to the lowest voter the carried mask does not name (rpc_send_recv_owner_avoid, inode_rpc.c). */
static uint32_t silent_mask, leader_id;
static int owner_sends;
static uint64_t drain_bound_ms = 30000;
static int rpc_send_recv_owner_avoid(efs_ino_t ino, uint8_t type, const void *req, uint32_t req_len, uint8_t expect,
                                     void *reply, uint32_t reply_len, uint64_t *dead)
{
    (void)ino; (void)req; (void)req_len;
    if (type != EFS_MSG_RETAINED_ABANDON || expect != EFS_MSG_RETAINED_ABANDON_REPLY ||
        reply_len != sizeof(struct efs_msg_retained_abandon_reply))
        return EFS_ERR_PROTO;
    owner_sends++;
    struct efs_msg_retained_abandon_reply *r = reply;
    memset(r, 0, sizeof(*r));
    unsigned target = 1;
    while (target <= 3 && (*dead & (1ull << (target - 1)))) target++;
    if (target > 3) target = 1; /* every voter dead: the plain pick */
    for (int hops = 0; hops < 4; hops++) {
        if (silent_mask & (1u << (target - 1))) {
            now_ms = deadline_ms; /* no reset, no reply: the whole call deadline passes */
            *dead |= 1ull << (target - 1);
            return EFS_ERR_BUSY;
        }
        now_ms += 5;
        if (target == leader_id) {
            r->known = 1; r->sealed = 1; r->rpc.status = EFS_INODE_RPC_OK;
            return EFS_OK;
        }
        memset(r, 0, sizeof(*r));
        r->rpc.status = EFS_INODE_RPC_NOT_PRIMARY;
        r->rpc.primary_id = leader_id; /* a hint: followed in this call */
        target = leader_id;
    }
    return EFS_ERR_BUSY;
}
"""

def build_prelude():
    p = base.PRELUDE
    i = p.index("static int rpc_send_recv_owner_avoid(")
    j = p.index("/* the probe:")
    return p[:i] + OWNER + p[j:]


MAIN = r"""
static int fails;
#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "FAIL %s: %s\n", __func__, m); fails++; } } while (0)
static void fresh(struct efs_client_create_request *r)
{
    memset(r, 0, sizeof(*r));
    r->active = 1; r->attempted = 1; r->admitted = 1; r->slot = 3;
    r->wire.routed = 1; r->wire.shard = 7; r->wire.create.parent = 2;
}
/* one drain attempt: its own call deadline, as the drain sets it */
static int attempt(struct efs_client_create_request *r)
{
    return efs_client_create_abandon(r, now_ms + drain_bound_ms);
}
static void reset_owner(uint32_t silent, uint32_t leader)
{
    silent_mask = silent; leader_id = leader; owner_sends = 0; now_ms = 1000; deadline_ms = 0;
    g_fenced = 0; fence_calls = 0; opid_ends = 0;
}
/* 1: voter 1 silent, leader 2: sealed within two attempts */
static void test_1_silent_owner_new_leader(void)
{
    struct efs_client_create_request r;
    reset_owner(1u << 0, 2);
    fresh(&r);
    /* the seal is judged by the identity, not the return code: EFS_ERR_IO is both the unknown code and the seal code */
    for (int k = 0; k < 2 && !r.complete; k++) attempt(&r);
    CHECK(r.complete && r.revoked, "silent owner, new leader: the seal must land within two attempts");
}
/* 2: voters 1 and 2 silent, leader 3: sealed within three attempts */
static void test_2_two_silent_voters(void)
{
    struct efs_client_create_request r;
    reset_owner((1u << 0) | (1u << 1), 3);
    fresh(&r);
    for (int k = 0; k < 3 && !r.complete; k++) attempt(&r);
    CHECK(r.complete && r.revoked, "two silent voters: the seal must land within three attempts");
}
/* 3: voter 1 answers NOT_PRIMARY with a hint naming leader 2: sealed in the same attempt. A GUARD, not a red: production
 * already follows the hint inside the call (inode_rpc.c NOT_PRIMARY branch: target = primary_id), so this passes at head. */
static void test_3_hint_same_attempt(void)
{
    struct efs_client_create_request r;
    reset_owner(0, 2);
    fresh(&r);
    attempt(&r);
    CHECK(r.complete && r.revoked, "NOT_PRIMARY with a hint: the seal must land in the same attempt");
    CHECK(owner_sends == 1, "the hint is followed within the call: one send, not a full deadline then a resend");
}
int main(void)
{
    test_1_silent_owner_new_leader();
    test_2_two_silent_voters();
    test_3_hint_same_attempt();
    if (fails) { fprintf(stderr, "K372 silent owner: %d FAIL\n", fails); return 1; }
    puts("K372 silent owner: silent owner, two silent voters, hint in one attempt PASS");
    return 0;
}
"""

def main():
    with open(SRC, encoding="utf-8") as f:
        text = f.read()
    abandon = base.slice_text(text, "#define EFS_K372_SEALED_RC", "int efs_client_create_abandon(")
    reset = base.slice_text(text, None, "int efs_client_create_reset(")
    revocation = base.slice_text(text, None, "static int create_request_revocation(")
    resume = base.slice_text(text, None, "int efs_client_create_resume(")
    pause = base.slice_text(text, None, "static int rpc_writer_retry_pause(unsigned attempt)\n{")
    pause_ext = base.slice_text(text, None, "int efs_client_retry_pause(unsigned attempt)")
    src = build_prelude() + "\n" + pause + "\n" + pause_ext + "\n" + revocation + "\n" + resume + "\n" + reset + "\n" + abandon + "\n" + MAIN
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "silent_owner.c")
        exe = os.path.join(d, "silent_owner")
        with open(c, "w") as f:
            f.write(src)
        subprocess.run(["cc", "-std=c99", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
                        "-I", os.path.join(ROOT, "include"), "-I", os.path.join(ROOT, "src", "common"),
                        "-o", exe, c], check=True)
        return subprocess.run([exe]).returncode


if __name__ == "__main__":
    sys.exit(main())
