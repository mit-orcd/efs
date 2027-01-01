#!/usr/bin/env python3
"""K585: a PUT whose first members leave it under two acknowledgements is placed again while others are left.

Five members, two of the three planned refuse the connection and the client has marked neither: write() returned
EIO after about 0.8 s although three members could store the chunk. The real upload loop, placement retry, reroute
and away/full marks of src/client/write.c (and efs_place_spare) run; only one attempt (put_fragments_parallel_once),
the ticket host and the clock are stubs. A refused member fails hard and acknowledges nothing.
"""
from pathlib import Path
import os, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sanitize_env
root = Path(__file__).resolve().parents[1]
s = Path(os.environ.get('PUT_RETRY_SOURCE', root / 'src/client/write.c')).read_text()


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
#include "progress.h"
#include "put_full.h"
#include "degraded_reason.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
static struct { struct efs_node nodes[EFS_MAX_NODES]; uint32_t node_count; } g_client;
static uint64_t stepped = 1000000, deadline;
uint64_t efs_wait_now_ms(void) { return stepped; }
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until) { (void)cv; (void)mu; (void)until; abort(); }
uint64_t efs_net_deadline_ms(void) { return deadline; }
static int test_usleep(unsigned us) { stepped += us / 1000; return 0; }
#define usleep test_usleep
static uint64_t report_clock_ms(void) { return stepped; }
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
static void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
static int efs_client_rpc_past_deadline(void) { return deadline && stepped >= deadline; }
__thread uint64_t efs_put_snap_order;
static __thread uint64_t g_put_refusals;
/* The members: refused ones give no connection; with marks_arrive the client marks them down during attempt 1. */
static unsigned refused, silent, down, attempt_ms; /* silent: no acknowledgement and no hard failure */
static int marks_arrive;
static unsigned reprobes;
static int efs_client_node_is_down(efs_node_id_t n) { return !!(down & (1u << n)); }
static int efs_client_node_reprobe(efs_node_id_t n) { (void)n; reprobes++; return 0; }
static int efs_client_node_full_unheld(efs_node_id_t n) { (void)n; return 0; }
static int efs_client_op_silent(efs_node_id_t n) { (void)n; return 0; }
static void efs_client_op_silent_clear(void) {}
static int efs_client_nodes_wait_answer(const efs_node_id_t *n, int c, struct efs_wait *w) { (void)n; (void)c; (void)w; return 0; }
static void efs_client_nodes_force_reprobe(void) { reprobes++; }
static void efs_client_conn_invalidate_node(efs_node_id_t n) { (void)n; }
static unsigned calls, admits, releases, notes, stripes, held;
static efs_node_id_t stored[3];
static int efs_client_put_admit(efs_ino_t ino, uint32_t ci, const efs_node_id_t nodes[3],
    const uint8_t sums[3][EFS_SUM_SIZE], uint32_t len, uint32_t off, uint32_t dlen, struct efs_put_ticket *t)
{ (void)sums; (void)len; (void)off; (void)dlen; admits++; memset(t, 0, sizeof(*t)); t->ino = ino; t->ci = ci;
  t->object = 100 + admits; t->id.seq = admits; memcpy(t->nodes, nodes, sizeof(t->nodes)); return EFS_OK; }
static void efs_client_put_release(uint64_t seq, int landed) { assert(seq == admits && !landed); releases++; }
static int efs_client_stripe_note(const struct efs_put_ticket *t, const uint64_t *seq, const uint64_t *epoch, const uint64_t *pos)
{ (void)epoch; (void)pos; stripes++; held = !!seq[0] + !!seq[1] + !!seq[2]; memcpy(stored, t->nodes, sizeof(stored)); return EFS_OK; }
static void efs_client_degraded_drop(efs_ino_t i, uint32_t c, uint64_t g) { (void)i; (void)c; (void)g; }
static int dgobj_note(efs_ino_t i, uint32_t c, uint64_t g, uint32_t m) { (void)i; (void)c; (void)g; (void)m; notes++; return EFS_OK; }
static void degraded_ack_log(efs_ino_t i, uint32_t c, uint64_t g, const efs_node_id_t *n, int f, const char *w)
{ (void)i; (void)c; (void)g; (void)n; (void)f; (void)w; }
static void degraded_why(int f, char *b, size_t cap) { snprintf(b, cap, "why=%d", f); }
void efs_degraded_count(int f) { (void)f; }
static int put_full_member(efs_node_id_t id) { (void)id; return 0; }
/* No open flush windows in this placement/transport fixture. */
static int put_win_quota(efs_ino_t ino, uint32_t ci, uint64_t seq, int final) { (void)ino; (void)ci; (void)seq; (void)final; return 0; }
static int put_full_slots_final(const efs_node_id_t *n, uint32_t m) { (void)n; (void)m; return 0; }
static int put_full_cluster(int refusals) { (void)refusals; return 0; }
static void put_full_stored(void) {}
const char *efs_strerror(int rc) { (void)rc; return "injected"; }
static int put_fragments_parallel_once(const struct efs_put_ticket *t, const uint8_t **f, int *failed, int *acked,
    int *quota, uint64_t *seq, uint64_t *epoch, uint64_t *pos)
{ (void)f; (void)quota; (void)pos; calls++; stepped += attempt_ms; int acks = 0, reachable = 0;
  for (int i = 0; i < 3; i++) {
      failed[i] = 0;
      if (!acked[i] && (refused & (1u << t->nodes[i]))) { failed[i] = 1; continue; }
      if (!acked[i] && (silent & (1u << t->nodes[i]))) { reachable++; continue; }
      if (!acked[i]) { reachable++; acked[i] = 1; seq[i] = calls * 3 + i + 1; epoch[i] = 9; }
      acks++;
  }
  if (marks_arrive) down = refused;
  return acks >= 2 ? EFS_OK : reachable ? EFS_ERR_NO_QUORUM : EFS_ERR_NET; }
''' + macro('PUT_FULL_MARK_MS') + macro('PUT_AWAY_MARK_MS') + macro('PUT_SPARE_PROBE_MS') + \
    'static uint64_t g_node_full_until_ms[EFS_MAX_NODES + 1], g_node_away_until_ms[EFS_MAX_NODES + 1];\n' + \
    'static uint64_t g_node_spare_probe_ms[EFS_MAX_NODES + 1];\n' + \
    fn('static void node_note_full') + fn('static int node_is_full') + fn('static void node_note_away') + \
    fn('static void node_note_back') + fn('static int node_is_away') + fn('static int spare_reprobe') + \
    fn('static void reroute_untried_fragments') + fn('report_retry_pause') + fn('static int degraded_record') + \
    fn('put_quota_has_spares') + fn('own_wait_expired') + fn('put_fragments_parallel_run') + \
    fn('put_fragments_parallel_body') + fn('efs_client_put_fragments_parallel') + r'''
static int put(uint32_t members, unsigned bad, int marks, unsigned slow, int scoped)
{
    efs_node_id_t nodes[3] = {1, 2, 3};
    const uint8_t *fragments[3] = {0};
    const uint8_t sums[3][EFS_SUM_SIZE] = {{0}};
    struct efs_put_ticket t;
    struct efs_wait_scope scope;
    g_client.node_count = members;
    for (uint32_t i = 0; i < members; i++)
        g_client.nodes[i].id = (efs_node_id_t)(i + 1);
    stepped += 1000000;
    memset(g_node_away_until_ms, 0, sizeof(g_node_away_until_ms));
    refused = bad; down = 0; marks_arrive = marks; attempt_ms = slow;
    reprobes = calls = admits = releases = notes = stripes = held = 0;
    memset(stored, 0, sizeof(stored));
    deadline = scoped ? 0 : stepped + EFS_WAIT_B_MS;
    if (scoped) efs_wait_scope_enter(&scope, 0);
    uint64_t from = stepped;
    int rc = efs_client_put_fragments_parallel(1, 0, nodes, fragments, 1, sums, 0, 0, &t);
    if (scoped) efs_wait_scope_leave(&scope);
    printf("K585 unit: scoped=%d marks=%d reprobes=%u members=%u refused=%#x rc=%d calls=%u admits=%u releases=%u degraded=%u held=%u "
           "on %u,%u,%u after %llu ms\n", scoped, marks, reprobes, members, bad, rc, calls, admits, releases, notes, held,
           (unsigned)stored[0], (unsigned)stored[1], (unsigned)stored[2], (unsigned long long)(stepped - from));
    fflush(stdout);
    if (rc == EFS_OK)
        assert(t.nodes[0] == stored[0] && t.nodes[1] == stored[1] && t.nodes[2] == stored[2] && stripes == 1);
    return rc;
}
#define IN_STRIPE(n) (stored[0] == (n) || stored[1] == (n) || stored[2] == (n))
#define GONE(rc) ((rc) == EFS_ERR_NO_QUORUM || (rc) == EFS_ERR_NET)
int main(int argc, char **argv)
{
    const unsigned two = 1u << 2 | 1u << 3, three = two | 1u << 4;
    const char *arm = argc > 1 ? argv[1] : "";
    for (int scoped = 0; scoped < 2; scoped++) {
        if (!strcmp(arm, "four_tries") || !strcmp(arm, "fail_fast")) {
            /* no mark at any time (four tries), or marks during the first attempt (fail fast) */
            int rc = put(5, two, !strcmp(arm, "fail_fast"), 0, scoped);
            assert(rc == EFS_OK && "five members, two refused: the write is stored");
            assert(held == 3 && !IN_STRIPE(2) && !IN_STRIPE(3) && admits == 2 && releases == 1 && !notes);
        } else if (!strcmp(arm, "four_members")) {
            /* one spare: two acknowledgements and a degraded record */
            int rc = put(4, two, 0, 0, scoped);
            assert(rc == EFS_OK && held == 2 && notes == 1 && releases == admits - 1 && "four members, two refused");
        } else if (!strcmp(arm, "one_left")) {
            /* four members, three refused: the unmarked spare is tried once, then only marked members are left */
            int rc = put(4, three, 0, 0, scoped);
            assert(GONE(rc) && admits == 2 && releases == 2 && !stripes && "no move onto a member marked away");
        } else if (!strcmp(arm, "three") || !strcmp(arm, "three_marks")) {
            /* nothing to move to: the same end as before */
            const int marks = !strcmp(arm, "three_marks");
            int rc = put(3, two, marks, 0, scoped);
            assert(GONE(rc) && admits == 1 && releases == 1 && !stripes && calls == (marks ? 2 : 4));
        } else if (!strcmp(arm, "one_hard_three")) {
            /* three members, one failed hard and one only missing: the same three again is no new placement */
            silent = 1u << 3;
            int rc = put(3, 1u << 2, 0, 0, scoped);
            silent = 0;
            assert(GONE(rc) && admits == 1 && releases == 1 && !stripes && "the same placement is not run again");
        } else if (!strcmp(arm, "one_hard_five")) {
            /* five members: the failed slot moves, the missing one then has no acknowledgement to lose */
            silent = 1u << 3;
            int rc = put(5, 1u << 2, 0, 0, scoped);
            silent = 0;
            assert(rc == EFS_OK && admits == 2 && held == 2 && !IN_STRIPE(2) && notes == 1 && "a changed placement still moves");
        } else if (!strcmp(arm, "spent") && scoped) {
            /* slow attempts (the first one's acknowledgement renews the wait once): no late second placement */
            int rc = put(5, two, 0, EFS_WAIT_B_MS, scoped);
            assert(GONE(rc) && calls == 2 && admits == 1 && "a spent wait is not placed again");
        }
    }
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k585-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', *sanitize_env.cflags(), '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wextra',
                    '-Werror', '-Wno-unused-function', '-DEFS_WAIT_HOOKS', '-I' + str(root / 'include'),
                    '-I' + str(root / 'src/client'), str(p), str(root / 'src/client/progress.c'),
                    str(root / 'src/common/placement.c'), '-o', str(p.with_suffix(''))], check=True)
    arms = sys.argv[1:] or ['four_tries', 'fail_fast', 'four_members', 'one_left', 'three', 'three_marks', 'one_hard_three', 'one_hard_five', 'spent']
    for arm in arms:
        subprocess.run(sanitize_env.wrap() + [str(p.with_suffix('')), arm], check=True,
                       timeout=sanitize_env.timeout(5))
print('K585', *arms, 'PASS')
