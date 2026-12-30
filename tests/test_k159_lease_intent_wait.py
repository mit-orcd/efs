#!/usr/bin/env python3
"""K159: a lease edge that meets a transaction's intent on the inode row waits for the group's next apply
(the event that resolves the transaction) and is proposed once more, instead of answering BUSY to a
client whose retry sleeps 50 ms.

Compiles the production host_lease_intent_wait around stubs and checks: no wait when the intent is
gone, one wait per apply while it stands, success as soon as it clears, BUSY after the bound, BUSY when
the apply wait expires, no wait for a CLOSE edge; and that the one call site re-proposes only for a
BUSY of a deferred lease edge."""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc
s = csrc.module('raft_host')
a = s.index('static int host_lease_intent_wait(')
fn = s[a:s.index('\n}\n', a) + 3]
lease_retry = s.index('host_lease_intent_wait(h, group, cmd, clen, &hint) == EFS_OK)')
proposal = 'rc = host_propose_wait_idx(h, group, cmd, clen, &hint, &idx);'
site = s[s.rindex(proposal, 0, lease_retry):]
site = site[:site.index('#if EFS_FAULTS')]
assert 'cmd[1] == EFS_MD_SESS_LEASE_EDGE_DEFERRED &&' in site and 'host_lease_intent_wait(h, group, cmd, clen, &hint) == EFS_OK)' in site
assert site.count('host_propose_wait_idx(') == 2, 'one re-proposal, not a loop'
src = r'''
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdint.h>
#include <string.h>
#define EFS_OK 0
#define EFS_ERR_BUSY 2
#define EFS_ERR_INVAL 3
#define HOST_READ_TRIES 80
#define HOST_TICK_US 5000
#define EFS_LEASE_EDGE_OPEN 1u
typedef uint64_t efs_ino_t;
struct efs_opid_req { int x; };
struct host_view { int has; uint64_t applied; };
struct efs_raft_host { int gv; void *kv; };
static uint64_t wait_us;
static int intent_polls, clear_after, waits, wait_rc, unpack_flags, first_idx;
static uint64_t applied_now;
static int host_unpack_lease_edge(const uint8_t *c, uint32_t n, struct efs_opid_req *q, efs_ino_t *ino, uint64_t *g, unsigned *f, uint64_t *t)
{ (void)c; (void)n; (void)q; *ino = 5; *g = 1; *f = (unsigned)unpack_flags; *t = 0; return EFS_OK; }
static uint64_t clock_us;
static uint64_t now_us_(void) { return clock_us; }
static int efs_lease_open_blocked(void *kv, efs_ino_t ino)
{ (void)kv; (void)ino; return intent_polls++ < clear_after ? EFS_ERR_BUSY : EFS_OK; }
static void host_view_get(int *gv, uint8_t g, struct host_view *v) { (void)gv; (void)g; v->has = 1; v->applied = applied_now; }
static int host_wait_applied(struct efs_raft_host *h, uint8_t g, uint64_t idx, int *hint)
{ (void)h; (void)g; (void)hint; if (!waits++) first_idx = (int)idx; applied_now = idx; clock_us += wait_us; return wait_rc; }
''' + fn + r'''
static int run(int clear, int flags, int rc_wait)
{
    struct efs_raft_host h = {0}; uint8_t cmd[66] = {0}; int hint = -1;
    intent_polls = 0; clear_after = clear; waits = 0; wait_rc = rc_wait; unpack_flags = flags; applied_now = 100; clock_us = 0;
    return host_lease_intent_wait(&h, 1, cmd, sizeof(cmd), &hint);
}
int main(void)
{
    wait_us = 1000;
    assert(run(0, EFS_LEASE_EDGE_OPEN, 0) == EFS_ERR_BUSY && waits == 0);          /* never blocked: BUSY was not this intent, no re-propose */
    assert(run(3, EFS_LEASE_EDGE_OPEN, 0) == EFS_OK && waits == 3 && first_idx == 101); /* one wait per poll, past the published apply */
    wait_us = 100000;                                                              /* 4 waits reach the 400 ms grant */
    assert(run(1000, EFS_LEASE_EDGE_OPEN, 0) == EFS_ERR_BUSY && waits == 4);       /* bounded by time, no new number */
    assert(run(4, EFS_LEASE_EDGE_OPEN, 0) == EFS_OK && waits == 4);                /* cleared by the last wait: rechecked before giving up */
    wait_us = 1000;
    assert(run(3, EFS_LEASE_EDGE_OPEN, EFS_ERR_BUSY) == EFS_ERR_BUSY && waits == 1); /* the apply wait expired */
    assert(run(3, 2u, 0) == EFS_ERR_BUSY && waits == 0);                           /* CLOSE edge: not this path */
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k159l-') as d:
    p = Path(d) / 't.c'; p.write_text(src)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
print('K159 lease edge intent wait: event-driven, bounded, OPEN edge only PASS')
