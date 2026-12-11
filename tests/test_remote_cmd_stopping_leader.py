#!/usr/bin/env python3
"""Run the real host_remote_cmd_impl against a stopping leader: the local view still names
the member that just answered NOT_PRIMARY without a hint (K156 round 4). The next round must
not ask it again until the view changes (it used to, every tick, until the election ended).
Mutant: forget the skip each round, as before."""
from pathlib import Path
import subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
start = s.index('static int host_remote_cmd_impl(')
impl = s[start:s.index('\n}', start) + 2]
code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#define HOST_TICK_US 5000
#define HOST_READ_TRIES 80
struct efs_raft_host { int raft_id; int gv; };
#define HOST_CUT_MARK 2
static struct { struct { int cut; } lw; } *host_submit_fwd; /* K205: not a re-sending forward */
static int host_submit_stopped; /* K268: this member is not stopping */
static void host_peers_get(const int *gv, uint32_t *missed, uint32_t *marked) { (void)gv; *missed = *marked = 0; }
static uint64_t now_us, elected_at_us;
static int stopping_calls, new_leader_calls, picks;
static int usleep(unsigned us) { now_us += us; return 0; }
static void host_deadline_us(struct timespec *ts, long us)
{ uint64_t t = now_us + (uint64_t)us; ts->tv_sec = (time_t)(t / 1000000); ts->tv_nsec = (long)(t % 1000000) * 1000; }
static int host_past_deadline(const struct timespec *e)
{ return now_us >= (uint64_t)e->tv_sec * 1000000 + (uint64_t)e->tv_nsec / 1000; }
static int host_submit_read_only(const uint8_t *c, uint32_t n) { (void)c; (void)n; return 0; }
static int efs_net_remaining_ms(int cap) { return cap; }
/* The local replica names member 0 (stopping) until the election ends, then member 2. */
static int host_local_leader(struct efs_raft_host *h, uint8_t g)
{ (void)h; (void)g; return now_us >= elected_at_us ? 2 : 0; }
static int host_local_view(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_pick_peer(struct efs_raft_host *h, const uint8_t *g, int ng, int skip)
{ (void)h; (void)g; (void)ng; (void)skip; picks++; return -1; }
static void host_fwd_leader_note(uint8_t g, int rid) { (void)g; (void)rid; }
static int host_rpc_submit(struct efs_raft_host *h, int rid, uint8_t g, const uint8_t *c,
                           uint32_t n, struct efs_msg_raft_mkfs_reply *rep, int io_ms)
{
    (void)h; (void)g; (void)c; (void)n; (void)io_ms;
    memset(rep, 0, sizeof(*rep));
    now_us += 200;
    if (rid == 0) { stopping_calls++; rep->rc = EFS_ERR_NOT_PRIMARY; rep->leader_hint = -1; return EFS_OK; }
    new_leader_calls++;
    rep->rc = EFS_OK; rep->leader_hint = rid; return EFS_OK;
}
''' + impl + r'''
int main(void)
{
    struct efs_raft_host h = { .raft_id = 1 };
    struct efs_msg_raft_mkfs_reply rep;
    uint8_t cmd[4] = { 1, 2, 3, 4 };
    elected_at_us = 300000; /* the group elects for 300 ms after the stop */
    int rc = host_remote_cmd_impl(&h, 2, cmd, sizeof(cmd), &rep, -1);
    fprintf(stderr, "rc=%d rep.rc=%d stopping_calls=%d new_leader_calls=%d picks=%d elapsed_ms=%llu\n", rc, rep.rc,
            stopping_calls, new_leader_calls, picks, (unsigned long long)(now_us / 1000));
    assert(rc == EFS_OK && rep.rc == EFS_OK && new_leader_calls == 1);
    assert(stopping_calls == 1); /* asked once, then skipped until the view moved */
    assert(now_us >= 300000 && now_us < 400000);
    return 0;
}
'''
def run(text):
    with tempfile.TemporaryDirectory(prefix='efs-stopping-leader-') as d:
        c = Path(d) / 't.c'; c.write_text(text)
        r = subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                            str(c), '-o', str(c.with_suffix(''))], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return subprocess.run([str(c.with_suffix(''))], capture_output=True, text=True).returncode
assert run(code) == 0
old = 'if (rid != skip)\n                skip = -1;'
assert old in code
assert run(code.replace(old, 'skip = -1;')) != 0, 'mutant survived: skip forgotten each round'
print('remote cmd: a stopping leader named by the local view is asked once and skipped until the view moves; forgetting the skip is refused PASS')
