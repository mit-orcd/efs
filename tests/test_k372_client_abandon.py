#!/usr/bin/env python3
"""K372 (b) client units: efs_client_create_abandon and efs_client_create_reset from src/client/inode_rpc.c.

Both functions are sliced out by name and compiled with a stubbed RPC layer and a fake clock, so the real
bodies run. Stubs, checked against their source:
  rpc_send_recv_owner_avoid  inode_rpc.c 'static int rpc_send_recv_owner_avoid(' (one exchange; the stub scripts the reply)
  create_request_rpc   inode_rpc.c 'static int create_request_rpc(' (the probe; the stub records its probe argument)
  opid_end             inode_rpc.c 'static void opid_end(int slot)' (counted)
  efs_client_rpc_identity_revoked  inode_rpc.c:2644 'int efs_client_rpc_identity_revoked(const struct efs_opid *id,int *revoked)'
  efs_client_session_admit         inode_rpc.c:1956 'int efs_client_session_admit(uint32_t shard,const struct efs_opid *identity)'
  opid_refresh_ack                 inode_rpc.c:710 'static void opid_refresh_ack(struct efs_opid_req *q)'
  efs_client_rpc_deadline_ms / _set_deadline_ms / _past_deadline  client_internal.h, the thread deadline
  usleep               unistd.h; the fake clock advances by the sleep
The clock is virtual (ms), so every case is deterministic. Not exercised: efs_client_create_begin (opid
admission) and the FUSE caller; the app's fresh create is shown by efs_client_create_reset returning OK.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "client", "inode_rpc.c")

PRELUDE = r"""
#include "efs/protocol.h"
#include "efs/busy_pace.h"
#include <stdio.h>
#define efs_wait_scope_end_ms() ((uint64_t)0) /* no wait scope here */
#include <string.h>
#include <stdint.h>
struct efs_client_create_request {
    struct efs_msg_create_retained wire;
    struct efs_inode inode;
    uint64_t generation;
    int slot,active,attempted,admitted,complete,result,revoked,abandon;
    uint64_t dead_voters;
};
#define usleep fake_usleep
static uint64_t now_ms, deadline_ms;
/* a pause that starts at or after pause_bound is a defect: counted, and the unit fails on it */
static uint64_t pause_bound;
static int pauses_after_bound;
/* K372 fix 5: the mount-wide fence latch; fence_on_pause sets it during the next pause (a FENCED reply arriving then) */
static int g_fenced, fence_calls, fence_on_pause;
static void fake_usleep(unsigned us) { if (pause_bound && now_ms >= pause_bound) pauses_after_bound++; now_ms += (us + 999) / 1000;
    if (fence_on_pause) { fence_on_pause = 0; g_fenced = 1; } }
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline_ms; }
static void efs_client_rpc_set_deadline_ms(uint64_t m) { deadline_ms = m; }
static int efs_client_rpc_past_deadline(void) { return now_ms >= deadline_ms; }
static uint64_t efs_wait_now_ms(void) { return now_ms; }
/* the verdict line: counted per call, and the production call site makes it only for a completed probe */
static int verdict_logs;
static void efs_k372_log_known(const struct efs_client_create_request *r, int rc) { (void)r; (void)rc; verdict_logs++; }
static int opid_ends;
static void opid_end(int slot) { (void)slot; opid_ends++; }
/* scripted abandon replies: step i answers with script[i] (the last step repeats); cost is the time it takes */
static struct { int known, sealed, fenced, status; uint64_t cost, ino, gen; } script[8];
static int nscript, rpc_calls;
static uint64_t rpc_start[64], last_start;
static int rpc_send_recv_owner_avoid(efs_ino_t ino, uint8_t type, const void *req, uint32_t req_len, uint8_t expect,
                                     void *reply, uint32_t reply_len, uint64_t *dead)
{
    (void)ino; (void)req; (void)req_len; (void)dead;
    if (type != EFS_MSG_RETAINED_ABANDON || expect != EFS_MSG_RETAINED_ABANDON_REPLY ||
        reply_len != sizeof(struct efs_msg_retained_abandon_reply))
        return EFS_ERR_PROTO;
    int i = rpc_calls < nscript ? rpc_calls : nscript - 1;
    last_start = now_ms;
    if (rpc_calls < 64) rpc_start[rpc_calls] = now_ms;
    rpc_calls++;
    struct efs_msg_retained_abandon_reply *r = reply;
    memset(r, 0, sizeof(*r));
    now_ms += script[i].cost;
    r->known = script[i].known;
    r->sealed = script[i].sealed;
    r->rpc.status = script[i].fenced ? EFS_INODE_RPC_FENCED : script[i].known ? EFS_INODE_RPC_OK : EFS_INODE_RPC_ERROR;
    if (script[i].status) r->rpc.status = script[i].status;
    r->rpc.inode.ino = script[i].ino;
    r->generation = script[i].gen;
    return EFS_OK;
}
/* the probe: probe_ok answers with the create's inode (complete); otherwise it is unresolved */
static int probe_ok, probe_calls, nonprobe_calls;
/* D152: the first probe_fail_left probes answer a transient error (BUSY) before probe_ok takes effect */
static int probe_fail_left;
/* stubs for the sliced efs_client_create_resume and its revocation check (inode_rpc.c, not stubbed in the harness) */
/* K372 claim 5: the mount-wide fence latch (inode_rpc.c efs_client_session_fence / _fenced) */
static void efs_client_session_fence(int rc) { (void)rc; g_fenced = 1; fence_calls++; }
static int efs_client_session_fenced(void) { return g_fenced; }
static int efs_client_rpc_identity_revoked(const struct efs_opid *id, int *out) { (void)id; *out = 0; return EFS_OK; }
static int efs_client_session_admit(uint32_t shard, const struct efs_opid *identity) { (void)shard; (void)identity; return EFS_OK; }
static void opid_refresh_ack(struct efs_opid_req *q) { (void)q; }
static int create_request_rpc(struct efs_client_create_request *r, int probe)
{
    if (probe) probe_calls++; else nonprobe_calls++;
    if (probe && probe_fail_left > 0) { probe_fail_left--; return EFS_ERR_BUSY; }
    if (probe && probe_ok) { r->complete = 1; r->result = EFS_OK; r->inode.ino = 5; r->generation = 1; return EFS_OK; }
    return EFS_ERR_BUSY;
}
"""

MAIN = r"""
static int fails;
#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "FAIL %s: %s\n", __func__, m); fails++; } } while (0)
static void reset_state(uint64_t start)
{
    now_ms = start; deadline_ms = 0; opid_ends = 0; rpc_calls = 0; probe_calls = 0; nonprobe_calls = 0;
    probe_ok = 0; probe_fail_left = 0; nscript = 0; memset(script, 0, sizeof(script));
    g_fenced = 0; fence_calls = 0;
}
static void fresh(struct efs_client_create_request *r)
{
    memset(r, 0, sizeof(*r));
    r->active = 1; r->attempted = 1; r->admitted = 1; r->slot = 3;
    r->wire.routed = 1; r->wire.shard = 7; r->wire.create.parent = 2;
}
/* (a) sealed: the errno is EFS_K372_SEALED_RC, the identity is complete and closed, its slot is freed, and the app's
 * next create (a fresh identity, after efs_client_create_reset) is accepted */
static void test_a_sealed(void)
{
    struct efs_client_create_request r;
    reset_state(30000); fresh(&r);
    script[0].known = 1; script[0].sealed = 1; nscript = 1;
    int rc = efs_client_create_abandon(&r, 60000);
    CHECK(rc == EFS_ERR_IO && EFS_K372_SEALED_RC == EFS_ERR_IO, "sealed errno is EIO");
    CHECK(r.complete == 1 && r.result == EFS_K372_SEALED_RC && r.revoked == 1, "identity marked complete");
    CHECK(r.slot == -1 && opid_ends == 1, "slot freed once");
    CHECK(probe_calls == 0 && nonprobe_calls == 0, "no probe, no create on a seal");
    CHECK(efs_client_create_reset(&r) == EFS_OK, "next create: the closed identity is reset");
    CHECK(r.active == 0, "slot free for a fresh identity");
    printf("test_a_sealed: %s\n", fails ? "FAIL" : "PASS");
}
/* (b) known, not sealed: one abandon, then the probe takes the receipt; the open succeeds with the inode; no create
 * is sent a second time */
static void test_b_known_not_sealed(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(30000); fresh(&r);
    script[0].known = 1; script[0].sealed = 0; nscript = 1; probe_ok = 1;
    int logs = verdict_logs;
    int rc = efs_client_create_abandon(&r, 60000);
    CHECK(verdict_logs == logs + 1, "a completed probe logs one verdict line");
    CHECK(rc == EFS_OK, "probe gives OK");
    CHECK(r.complete == 1 && r.result == EFS_OK && r.inode.ino == 5, "inode taken from the receipt");
    CHECK(rpc_calls == 1, "one abandon exchange");
    CHECK(probe_calls == 1 && nonprobe_calls == 0, "the probe only; no second create sent");
    printf("test_b_known_not_sealed: %s\n", fails == before ? "PASS" : "FAIL");
}
/* (i) K372 fix 1b: a seal that answers a receipt carries the receipt's inode and generation, so the client takes the
 * verdict from the seal and sends no probe: the probe here would fail for the whole bound. "exists" carries no inode. */
static void test_i_seal_reply_carries_the_verdict(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(30000); fresh(&r);
    script[0].known = 1; script[0].sealed = 0; script[0].status = EFS_INODE_RPC_OK; script[0].ino = 7; script[0].gen = 1; nscript = 1;
    probe_ok = 0; probe_fail_left = 1000000;
    int rc = efs_client_create_abandon(&r, 60000);
    CHECK(rc == EFS_OK, "created seal: the verdict is OK, not EIO at the bound");
    CHECK(r.complete == 1 && r.result == EFS_OK && r.inode.ino == 7 && r.generation == 1, "created seal: inode and generation from the seal");
    CHECK(probe_calls == 0 && nonprobe_calls == 0, "created seal: no probe, no create");
    CHECK(now_ms < 60000, "created seal: returns before the bound");
    fresh(&r);
    script[0].known = 1; script[0].sealed = 0; script[0].status = EFS_INODE_RPC_EXIST; script[0].ino = 0; script[0].gen = 0; nscript = 1;
    rc = efs_client_create_abandon(&r, 60000);
    CHECK(rc == EFS_ERR_EXIST && r.complete == 1 && r.result == EFS_ERR_EXIST, "exists seal: EXIST from the seal");
    CHECK(probe_calls == 0, "exists seal: no probe");
    printf("test_i_seal_reply_carries_the_verdict: %s\n", fails == before ? "PASS" : "FAIL");
}
/* (j) K372 fix 5: a fence that lands during a pause ends the probe loop before the next probe is sent */
static void test_j_fence_during_pause_stops_probe(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(30000); fresh(&r);
    g_fenced = 0; fence_on_pause = 1;
    script[0].known = 1; script[0].sealed = 0; nscript = 1; probe_ok = 0; probe_fail_left = 1000;
    int rc = efs_client_create_abandon(&r, 60000);
    CHECK(probe_calls == 1, "fence during the pause: no probe is sent after the latch is set");
    CHECK(rc == EFS_ERR_FENCED, "fence during the pause: the verdict is FENCED, not a probe result");
    printf("test_j_fence_during_pause_stops_probe: %s\n", fails == before ? "PASS" : "FAIL");
    g_fenced = 0;
}
/* (h) D152 (wait and know): a known, unsealed verdict keeps its probe repeating, paced as the abandon is, until the
 * probe resolves or the bound is reached. One transient probe failure then OK returns 0 with the descriptor.
 * A probe that never resolves returns EIO at the bound, within about 60 s, and the identity is left queued for the
 * background settle (D145); no verdict line is logged for it. */
static void test_h_probe_repeats_until_resolved(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(30000); fresh(&r);
    script[0].known = 1; script[0].sealed = 0; nscript = 1; probe_ok = 1; probe_fail_left = 1;
    int rc = efs_client_create_abandon(&r, 60000);
    CHECK(rc == EFS_OK && r.complete == 1 && r.result == EFS_OK, "D152: one transient probe failure then OK returns 0");
    CHECK(probe_calls == 2 && nonprobe_calls == 0, "D152: the probe repeats until resolved; no create is sent");
    CHECK(rpc_calls == 1, "one abandon exchange; the probe repeats");
    printf("test_h_probe_repeats_until_resolved: %s\n", fails == before ? "PASS" : "FAIL");

    before = fails;
    reset_state(30000); fresh(&r);
    script[0].known = 1; script[0].sealed = 0; nscript = 1; probe_ok = 0; probe_fail_left = 0;
    uint64_t t0 = now_ms;
    int logs = verdict_logs;
    rc = efs_client_create_abandon(&r, 90000);
    CHECK(rc == EFS_ERR_IO, "D152: never resolves: EIO at the bound");
    CHECK(now_ms - t0 <= 61000, "D152: never resolves: returns within about 60 s");
    CHECK(probe_calls > 1, "D152: the probe repeated, not one attempt");
    CHECK(r.complete == 0 && r.active == 1, "D152: identity left queued for the settle (D145)");
    CHECK(verdict_logs == logs, "no verdict line for an unresolved probe");
    printf("test_h_probe_repeats_until_resolved (unresolved): %s\n", fails == before ? "PASS" : "FAIL");
}
/* (c) BUSY until the bound: EIO, identity stays queued (active, not complete), no recreate, the bound is not passed */
static void test_c_busy_to_bound(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(30000); fresh(&r);
    pause_bound = 60000; pauses_after_bound = 0;
    script[0].known = 0; script[0].sealed = 0; nscript = 1;
    int rc = efs_client_create_abandon(&r, 60000);
    CHECK(rc == EFS_ERR_IO, "EIO at the bound");
    CHECK(r.complete == 0 && r.active == 1, "identity stays queued");
    CHECK(probe_calls == 0 && nonprobe_calls == 0, "no recreate");
    CHECK(opid_ends == 0, "slot kept while unresolved");
    CHECK(now_ms == 60000, "stops exactly at the bound: the last pause is cut to the time left");
    CHECK(pauses_after_bound == 0, "no pause starts at or after the bound");
    CHECK(rpc_calls > 1 && last_start < 60000, "no exchange starts at or after the bound");
    printf("test_c_busy_to_bound: %s\n", fails == before ? "PASS" : "FAIL");
}
/* (d) the bound is absolute: a slow first exchange (25 s, taken from a wait that began at 30 s) leaves 5 s, not a
 * fresh 30 s: the second exchange starts at 55.001 s (after a 1 ms backoff) and nothing starts after 60 s */
static void test_d_absolute_bound(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(30000); fresh(&r);
    script[0].known = 0; script[0].sealed = 0; script[0].cost = 25000;
    script[1].known = 0; script[1].sealed = 0; script[1].cost = 0;
    nscript = 2;
    int rc = efs_client_create_abandon(&r, 60000);
    CHECK(rc == EFS_ERR_IO, "EIO at the absolute bound");
    CHECK(rpc_start[0] == 30000, "first exchange starts when the wait ended");
    CHECK(rpc_start[1] == 55050, "second exchange starts after the standard 50 ms pause, with 5 s left");
    CHECK(now_ms <= 60000, "no fresh 30 s after a slow exchange");
    printf("test_d_absolute_bound: %s\n", fails == before ? "PASS" : "FAIL");
}
/* (e) an unknown outcome, then the drain: the drain never submits CREATE_RETAINED again; only abandons (and probes of
 * the receipt) run until a verdict, and a sealed verdict closes the identity */
static void test_e_drain_never_creates(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(30000); fresh(&r);
    script[0].known = 0; script[0].sealed = 0; nscript = 1;
    CHECK(efs_client_create_abandon(&r, 60000) == EFS_ERR_IO, "unknown outcome at the bound");
    CHECK(r.abandon == 1 && r.complete == 0 && r.active == 1, "identity queued, marked abandoned");
    int calls = rpc_calls;
    CHECK(efs_client_create_resume(&r, 0) == EFS_ERR_BUSY, "drain: resume refuses to submit");
    CHECK(nonprobe_calls == 0, "drain: no CREATE_RETAINED submission");
    CHECK(rpc_calls == calls, "drain: resume sends no abandon itself");
    script[0].known = 1; script[0].sealed = 1; nscript = 1;
    now_ms += 5;
    CHECK(efs_client_create_abandon(&r, now_ms + 1000) == EFS_K372_SEALED_RC, "drain: abandon gets the seal");
    CHECK(r.complete == 1 && nonprobe_calls == 0, "drain: sealed, closed, never created");
    printf("test_e_drain_never_creates: %s\n", fails == before ? "PASS" : "FAIL");
}
/* (f) the bound has passed on entry: nothing is sent, the reply is not read, the identity stays queued */
static void test_f_bound_on_entry(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(70000); fresh(&r);
    script[0].known = 1; script[0].sealed = 1; nscript = 1;
    CHECK(efs_client_create_abandon(&r, 60000) == EFS_ERR_IO, "EIO when the bound passed on entry");
    CHECK(rpc_calls == 0, "no exchange when the bound passed");
    CHECK(r.complete == 0 && r.abandon == 1 && r.active == 1, "identity stays queued");
    printf("test_f_bound_on_entry: %s\n", fails == before ? "PASS" : "FAIL");
}
/* (g) an ERROR-answering member (no verdict, status ERROR) is sent to again with a pause that starts at 1 ms, doubles
 * per non-verdict status and stops at 100 ms. The sends in 60 s are counted; the gaps are 1,2,4,8,16,32,64 ms, then 100 ms */
static void test_g_error_pacing(void)
{
    struct efs_client_create_request r;
    int before = fails;
    reset_state(0); fresh(&r);
    script[0].known = 0; script[0].sealed = 0; script[0].cost = 0; nscript = 1;
    CHECK(efs_client_create_abandon(&r, 60000) == EFS_ERR_IO, "no verdict in 60 s: EIO, identity stays queued");
    CHECK(r.abandon == 1 && r.complete == 0, "queued, not sealed");
    /* K372 ruling: the standard busy pace (EFS_BUSY_PACE_MS: 50 ms doubling to 800 ms), not a private curve */
    static const uint64_t gap[7] = {50, 100, 200, 400, 800, 800, 800};
    for (int i = 0; i < 7 && i + 1 < rpc_calls && i + 1 < 64; i++)
        CHECK(rpc_start[i + 1] - rpc_start[i] == gap[i], "standard pause from 50 ms");
    for (int i = 7; i + 1 < rpc_calls && i + 1 < 64; i++)
        CHECK(rpc_start[i + 1] - rpc_start[i] == 800, "pause capped at 800 ms");
    CHECK(rpc_calls >= 70 && rpc_calls <= 85, "sends in 60 s stay bounded");
    printf("test_g_error_pacing: sends in 60 s = %d (standard pause 50..800 ms)\n", rpc_calls);
    printf("test_g_error_pacing: %s\n", fails == before ? "PASS" : "FAIL");
}
static struct efs_client_create_request r_fence;
/* K372 claim 5: a fenced mount stops the abandon at once, with the fence's error; it does not spin to the bound */
static void test_i_fenced_stops(void)
{
    int before = fails;
    reset_state(30000); fresh(&r_fence);
    script[0].fenced = 1; nscript = 1;
    int rc = efs_client_create_abandon(&r_fence, 60000);
    CHECK(rc == EFS_ERR_FENCED, "fenced reply: the fence's error");
    CHECK(rpc_calls == 1 && fence_calls == 1, "fenced reply: one exchange, the latch set");
    CHECK(now_ms < 30000 + 1000, "fenced reply: returns at once, not at the bound");
    CHECK(r_fence.complete == 0, "fenced reply: no verdict, identity not complete");
    reset_state(30000); fresh(&r_fence); g_fenced = 1;
    rc = efs_client_create_abandon(&r_fence, 60000);
    CHECK(rc == EFS_ERR_FENCED && rpc_calls == 0, "latch already set: no exchange sent");
    printf("test_i_fenced_stops: %s\n", fails == before ? "PASS" : "FAIL");
}
int main(void)
{
    test_i_fenced_stops();
    test_g_error_pacing();
    test_e_drain_never_creates();
    test_f_bound_on_entry();
    test_a_sealed();
    test_b_known_not_sealed();
    test_i_seal_reply_carries_the_verdict();
    test_j_fence_during_pause_stops_probe();
    test_c_busy_to_bound();
    test_d_absolute_bound();
    test_h_probe_repeats_until_resolved();
    if (fails) { fprintf(stderr, "%d failure(s)\n", fails); return 1; }
    printf("test_k372_client_abandon: OK\n");
    return 0;
}
"""


def slice_text(text, start, header):
    """From the start marker (or the header line when start is None) to the matching close brace of the function."""
    i = text.index(header)
    if start is not None:
        i = text.index(start)
    depth, seen = 0, False
    for j in range(text.index(header), len(text)):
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
    abandon = slice_text(text, "#define EFS_K372_SEALED_RC", "int efs_client_create_abandon(")
    reset = slice_text(text, None, "int efs_client_create_reset(")
    revocation = slice_text(text, None, "static int create_request_revocation(")
    resume = slice_text(text, None, "int efs_client_create_resume(")
    pause = slice_text(text, None, "static int rpc_writer_retry_pause(unsigned attempt)\n{")
    pause_ext = slice_text(text, None, "int efs_client_retry_pause(unsigned attempt)")
    src = PRELUDE + "\n" + pause + "\n" + pause_ext + "\n" + revocation + "\n" + resume + "\n" + reset + "\n" + abandon + "\n" + MAIN
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "client_abandon.c")
        exe = os.path.join(d, "client_abandon")
        with open(c, "w") as f:
            f.write(src)
        subprocess.run(["cc", "-std=c99", "-Wall", "-Werror", "-Wno-unused-function",
                        "-I", os.path.join(ROOT, "include"), "-I", os.path.join(ROOT, "src", "common"),
                        "-o", exe, c], check=True)
        return subprocess.run([exe]).returncode


if __name__ == "__main__":
    sys.exit(main())
