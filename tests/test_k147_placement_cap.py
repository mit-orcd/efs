#!/usr/bin/env python3
"""K413: one PUT that refuses three placements as full, plus a last-reply check.

Sliced from src/client/write.c: put_fragments_parallel_body (the placement
loop, B5), reroute_untried_fragments and the full and away marks. The PUT,
its run and the wait helpers are stubs. Members 1..6, the object starts on
1,2,3. Each attempt refuses its slot-0 member as full (QUOTA, one bit). The
claim: when an untried member with room exists, a placement is tried after
the third refusal. The separate K585 fixture below exercises the real inner loop.

Modes (argv[1]): 0 full (the red), 1 away (rc OK, away mask on slot 0), 2 BUSY (rc BUSY, no mask).
Stubs and what each models (sliced source at devel a15da70ac; write.c unchanged on the head):
- put_fragments_parallel_run (real: write.c:6034-6248). Mode 0 returns QUOTA with quota bit 0; the real run
  returns QUOTA to its caller only with spares left (write.c:6126). Mode 1 returns OK with the away mask; the
  real away path is in the same run. Mode 2 returns BUSY (real BUSY returns at write.c:6146, 6181, 6247).
  Not modeled: the run's retry loop (128 counted attempts), its unanswered-member mapping into quota_mask
  (write.c:6119-6124), and the stripe waits.
- efs_client_put_admit (real: put_ticket_owner.c:565-632). Stub returns EFS_OK and records the nodes. Real can
  return NET, BUSY, UNREGISTERED and others; not modeled.
- efs_place_spare (real: src/common/placement.c:222). Stub picks the first live member not in the stripe. Real
  picks by hash; the cap result does not depend on the pick, but the member tried may differ.
- spare_reprobe (real: write.c probes a down member). Stub returns 0; the real probe runs only when a down
  member is a spare candidate (write.c:5929), never in this unit.
- efs_client_node_is_down (real: node_cache.c:594). Stub returns 0 (no member down); real is 1 for an unknown id.
- efs_client_rpc_deadline_ms, efs_client_rpc_set_deadline_ms, efs_client_rpc_past_deadline: plain value; no
  deadline is set here, so the real past-deadline check is false too.
- efs_wait_current, efs_wait_begin, efs_wait_end: wait_current returns 1 (real: progress.c:411 returns a scope
  pointer); begin and end are no-ops.
- efs_put_snap_order (real: client_internal.h:504, __thread): same type, zero.
- report_clock_ms: fixed clock, so the full and away marks never expire within the unit.
- degraded_record (real: write.c:5980-5996, EFS_OK on success, EFS_ERR_NOMEM on allocation): stub returns 0.
- efs_client_stripe_note (real: data_commit.c:217): stub returns 0.
- efs_client_put_release, efs_client_degraded_drop, put_full_stored: no-ops.
- put_full_cluster (real: write.c:4921, reads full-answer state): stub returns 0; real can return 1 after other
  PUTs answer full. Only the BUSY path (write.c:6383) reads it.
- NOT stubs: efs_put_phase_begin and efs_put_phase_end (real inline functions from put_phase.h).
- Sliced real code: reroute_untried_fragments, node_note_full, node_is_full, node_note_away, node_is_away,
  PUT_FULL_MARK_MS, PUT_AWAY_MARK_MS, the mark arrays, and put_fragments_parallel_body (write.c:6256-6391).
"""
from pathlib import Path
import subprocess, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/write.c').read_text()


def fn(name):
    a = s.index(name + '(')
    a = s.rfind('\n', 0, a) + 1
    return s[a:s.index('\n}', a) + 2]


def macro(name):
    a = s.index('#define ' + name + ' ')
    return s[a:s.index('\n', a) + 1]


code = r'''
#include "efs/placement.h"
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "put_phase.h"
#include "put_full.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
struct efs_wait { int unused; };
static struct { struct efs_node nodes[EFS_MAX_NODES]; uint32_t node_count; } g_client;
static uint64_t now_ms = 1000000;
static uint64_t report_clock_ms(void) { return now_ms; }
static uint64_t deadline_ms;
uint64_t efs_client_rpc_deadline_ms(void) { return deadline_ms; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline_ms = d; }
int efs_client_rpc_past_deadline(void) { return 0; }
int efs_wait_current(void) { return 1; }
static int own_wait_expired(struct efs_wait *w) { (void)w; return 0; }
void efs_wait_begin(struct efs_wait *w) { (void)w; }
void efs_wait_end(struct efs_wait *w, void *x) { (void)w; (void)x; }
__thread uint64_t efs_put_snap_order;
static uint64_t g_put_refusals;
int efs_client_node_is_down(efs_node_id_t id) { (void)id; return 0; }
static unsigned spare_calls;
efs_node_id_t efs_place_spare(const efs_node_id_t *live, uint32_t count, efs_ino_t ino,
                              uint32_t ci, int slot, const efs_node_id_t *in_stripe)
{
    (void)ino; (void)ci; (void)slot; spare_calls++;
    for (uint32_t k = 0; k < count; k++) {
        int used = 0;
        for (int j = 0; j < EFS_NUM_FRAGMENTS; j++) used |= in_stripe[j] == live[k];
        if (!used) return live[k];
    }
    return 0;
}
static int spare_reprobe(efs_node_id_t id) { (void)id; return 0; }
void efs_client_degraded_drop(efs_ino_t ino, uint32_t ci, uint64_t obj) { (void)ino; (void)ci; (void)obj; }
void efs_client_put_release(uint64_t seq, int x) { (void)seq; (void)x; }
int efs_client_stripe_note(struct efs_put_ticket *t, uint64_t *a, uint64_t *b, uint64_t *c) { (void)t; (void)a; (void)b; (void)c; return 0; }
int degraded_record(efs_ino_t ino, uint32_t ci, uint64_t obj, const efs_node_id_t *n, uint32_t am, int why) { (void)ino; (void)ci; (void)obj; (void)n; (void)am; (void)why; return 0; }
static unsigned admits;
static efs_node_id_t last_nodes[EFS_NUM_FRAGMENTS];
int efs_client_put_admit(efs_ino_t ino, uint32_t ci, efs_node_id_t *nodes,
                         const uint8_t (*cs)[EFS_SUM_SIZE], uint32_t fl, uint32_t doff,
                         uint32_t dlen, struct efs_put_ticket *t)
{
    (void)ino; (void)ci; (void)cs; (void)fl; (void)doff; (void)dlen;
    admits++;
    memcpy(last_nodes, nodes, sizeof last_nodes);
    memset(t, 0, sizeof *t);
    t->id.seq = admits;
    return EFS_OK;
}
/* mode 0: each PUT refuses its slot-0 member as full (QUOTA, quota bit 0).
 * mode 1: each PUT reports slot 0 unreachable (away mask, rc OK).
 * mode 2: each PUT answers BUSY (no quota bit). */
static int mode;
static unsigned runs;
int put_fragments_parallel_run(struct efs_put_ticket *t, const uint8_t *frag[EFS_NUM_FRAGMENTS],
                               uint32_t *quota_mask, uint32_t *full_mask, uint64_t *seq, uint64_t *ep, uint64_t *pos,
                               uint32_t *away_mask, struct efs_wait *own)
{
    (void)t; (void)frag; (void)seq; (void)ep; (void)pos; (void)own;
    runs++;
    *quota_mask = *full_mask = 0;
    *away_mask = 0;
    if (mode == 0) {
        if (last_nodes[0] == 6) return EFS_OK;
        *quota_mask = *full_mask = 1u;
        g_put_refusals++;
        return EFS_ERR_QUOTA;
    }
    if (mode == 1) {
        *away_mask = 1u;
        return EFS_OK;
    }
    return EFS_ERR_BUSY;
}
int put_full_cluster(int refused) { (void)refused; return 0; }
void put_full_stored(void) {}
int efs_client_stripe_note_probe(void) { return 0; }
''' + macro('PUT_FULL_MARK_MS') + macro('PUT_AWAY_MARK_MS') + \
    'static uint64_t g_node_full_until_ms[EFS_MAX_NODES + 1];\n' + \
    'static uint64_t g_node_away_until_ms[EFS_MAX_NODES + 1];\n' + \
    fn('static void node_note_full') + fn('static int node_is_full') + \
    fn('static void node_note_away') + fn('static int node_is_away') + \
    fn('static void reroute_untried_fragments') + \
    fn('static int put_fragments_parallel_body') + r'''
int main(int argc, char **argv)
{
    mode = argc > 1 ? atoi(argv[1]) : 0;
    g_client.node_count = 6;
    for (uint32_t i = 0; i < 6; i++) g_client.nodes[i].id = (efs_node_id_t)(i + 1);
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS] = {1, 2, 3};
    static const uint8_t frag0[1] = {0};
    const uint8_t *frags[EFS_NUM_FRAGMENTS] = {frag0, frag0, frag0};
    static const uint8_t cs[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    struct efs_put_ticket ticket;
    int rc = put_fragments_parallel_body(2, 0, nodes, frags, 1, cs, 0, 0, &ticket, NULL);
    printf("mode=%d runs=%u admits=%u refusals=%llu rc=%d last=%u,%u,%u\n", mode, runs, admits,
           (unsigned long long)g_put_refusals, rc, last_nodes[0], last_nodes[1], last_nodes[2]);
    if (mode == 0) {
        /* Members 1, 4 and 5 were refused as full; member 6 has room and is untried. */
        fflush(stdout);
        assert(admits == 4 && rc == EFS_OK && last_nodes[0] == 6);
    } else if (mode == 1) {
        assert(admits == 3 && rc == EFS_OK);
    } else {
        assert(admits == 1 && rc == EFS_ERR_BUSY);
    }
    return 0;
}
'''

with tempfile.TemporaryDirectory(dir=str(root)) as d:
    src = Path(d) / 'k147.c'
    src.write_text(code)
    exe = Path(d) / 'k147'
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wno-unused-function', '-Iinclude', '-Isrc/client',
                    '-Isrc/common', '-o', str(exe), str(src)], cwd=root, check=True)
    outs = {}
    for m in (0, 1, 2):
        r = subprocess.run([str(exe), str(m)], cwd=root, capture_output=True, text=True)
        outs[m] = (r.returncode, (r.stdout + r.stderr).strip().splitlines())
    for m in (0, 1, 2):
        rc_, lines = outs[m]
        for ln in lines:
            if not ln.startswith('put_fragments'):
                print(ln)
        print(f'  exit={rc_}')

# K413: use K585's production retry loop, including K176's unanswered
# path. Member 4 becomes available after the first attempt. In the first two arms
# there is exactly one full reply on this ticket, from member 1.
other = root / 'tests/test_k585_replace_below_quorum.py'
env = {'__file__': str(other)}
exec(compile(other.read_text().split('with tempfile.TemporaryDirectory(')[0], str(other), 'exec'), env)
probe = env['code'].split('int main(int argc')[0]
prefix, rest = probe.split('static int put_fragments_parallel_once(', 1)
sig, rest = rest.split('{ (void)f;', 1)
rest = rest.split('EFS_ERR_NET; }', 1)[1]
# Arm 2 starts with a full verdict from a previous ticket and no new reply.
prefix = prefix.replace('static int put_full_member(efs_node_id_t id) { (void)id; return 0; }',
                        'static int fresh; static int put_full_member(efs_node_id_t id) { return fresh == 2 && id == 1; }')
probe = prefix + 'static int put_fragments_parallel_once(' + sig + r'''
{
    (void)f; (void)pos;
    calls++;
    for (int i = 0; i < 3; ++i) {
        failed[i] = 0;
        if (t->nodes[i] != 1) {
            if (!acked[i]) { acked[i] = 1; seq[i] = 10+i; epoch[i] = 9; }
        } else if ((calls == 1 && !fresh) || (calls == 2 && fresh == 1)) {
            quota[i] = 1;
            g_put_refusals++;
        } else {
            failed[i] = fresh == 1 ? 3 : 2; /* BUSY before full, or silence after full */
        }
    }
    down = calls == 1 && fresh != 2 ? 1u << 4 : 0;
    return EFS_OK;
}
''' + rest + r'''
int main(int argc, char **argv)
{
    (void)argc;
    fresh = atoi(argv[1]);
    int rc = put(4, 0, 0, 0, 0);
    int marked = node_is_full(1);
    printf("K413 fresh=%d replies_full=%llu marked=%d rc=%d calls=%u held=%u\n",
           fresh, (unsigned long long)g_put_refusals, marked, rc, calls, held);
    assert(g_put_refusals == (fresh != 2) && calls >= 2);
    assert(rc == EFS_OK && held == 3 && IN_STRIPE(4) && !IN_STRIPE(1));
    return marked != (fresh == 1);
}
'''
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / 'reply.c'
    p.write_text(probe)
    subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-DEFS_WAIT_HOOKS',
                    '-Iinclude', '-Isrc/client', str(p), 'src/client/progress.c',
                    'src/common/placement.c', '-o', str(p.with_suffix(''))], cwd=root, check=True)
    for fresh in (0, 1, 2):
        r = subprocess.run([str(p.with_suffix('')), str(fresh)], timeout=10)
        outs[3 + fresh] = (r.returncode, [])
assert all(rc == 0 for rc, _ in outs.values()), {m: rc for m, (rc, _) in outs.items()}
print('K413 placement and fresh refusal checks PASS')
