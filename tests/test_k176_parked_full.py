#!/usr/bin/env python3
"""K176/K413/K429/K481 on a parked PUT (the pool path that admits a ticket off the worker).

Sliced from src/client/write.c: pool_upload, park_admit, park_finish, dcache_put_now_budgeted up to the
fragments' answer (the record keeping after it is cut), put_fragments_parallel_body, the reroute and the
full and away marks. Admission, the fragment run, the full-cluster verdict and the window calls are stubs.

Members 1..4 (or 1..3), the object is placed on 1,2,3. Cases: a member refuses as full on a parked job
(a spare: placed again without it; no spare: QUOTA), and admission ends BUSY on a full cluster, both when
it is not queued and when the resumed verdict says so (QUOTA, as the direct path answers).
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
s = Path(os.environ.get('EFS_WRITE_SOURCE', root / 'src/client/write.c')).read_text()


def fn(name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 3]


def block(name):
    a = s.index('struct ' + name + ' {')
    return s[a:s.index('\n};', a) + 4]


def macro(name):
    a = s.index('#define ' + name + ' ')
    return s[a:s.index('\n', a) + 1]


upload = fn('dcache_put_now_budgeted')
upload = upload[:upload.index('    uint64_t object_gen = ticket.object;')] + '    return EFS_OK;\n}\n'

code = r'''
#include "client_internal.h"
#include "efs/placement.h"
#include "efs/put_ticket.h"
#include "put_phase.h"
#include "put_window.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct efs_client g_client;
__thread uint64_t efs_put_snap_order;
static __thread uint64_t g_put_refusals;
static uint64_t report_clock_ms(void) { return 1000000; }
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { (void)d; }
int efs_client_rpc_past_deadline(void) { return 0; }
void efs_wait_begin(struct efs_wait *w) { (void)w; }
void efs_wait_end(struct efs_wait *w, const struct efs_progress *p) { (void)w; (void)p; }
struct efs_wait_scope *efs_wait_current(void) { return NULL; }
int efs_wait_cancelled(void) { return 0; }
static int own_wait_expired(struct efs_wait *w) { (void)w; return 0; }
void efs_client_op_silent_clear(void) {}
int efs_client_node_is_down(efs_node_id_t id) { (void)id; return 0; }
static int spare_reprobe(efs_node_id_t id) { (void)id; return 0; }
efs_node_id_t efs_place_spare(const efs_node_id_t *live, uint32_t count, efs_ino_t ino,
                              uint32_t ci, int slot, const efs_node_id_t in_stripe[EFS_NUM_FRAGMENTS])
{
    (void)ino; (void)ci; (void)slot;
    for (uint32_t k = 0; k < count; k++) {
        int used = 0;
        for (int j = 0; j < EFS_NUM_FRAGMENTS; j++) used |= in_stripe[j] == live[k];
        if (!used) return live[k];
    }
    return 0;
}
void efs_place_fragments(const struct efs_node *n, uint32_t count, efs_ino_t ino, uint32_t ci, efs_node_id_t out[EFS_NUM_FRAGMENTS])
{ (void)n; (void)count; (void)ino; (void)ci; for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) out[i] = (efs_node_id_t)(i + 1); }
static uint8_t parity_buf[64];
void *efs_buf_alloc_result(uint32_t n, int *rc) { (void)n; *rc = EFS_OK; return parity_buf; }
void efs_buf_free(void *p, uint32_t n) { (void)p; (void)n; }
static int drain;
void efs_buf_drain_enter(void) { assert(!drain); drain = 1; }
void efs_buf_drain_leave(void) { assert(drain); drain = 0; }
int efs_bytes_are_zero(const void *p, size_t n) { (void)p; (void)n; return 0; }
int efs_encode_chunk(const uint8_t *p, size_t n, size_t cs, uint8_t *out[EFS_NUM_FRAGMENTS])
{ (void)p; (void)n; (void)cs; (void)out; return EFS_OK; }
static void hash_write_fragments(const uint8_t **p, uint32_t f, uint32_t cs, int z, uint64_t st, uint64_t lo,
                                 uint64_t hi, uint8_t out[3][EFS_SUM_SIZE])
{ (void)p; (void)f; (void)cs; (void)z; (void)st; (void)lo; (void)hi; (void)out; }

int efs_client_put_fragments_parallel(efs_ino_t ino, uint32_t ci, efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                                      const uint8_t *f[EFS_NUM_FRAGMENTS], uint32_t len,
                                      const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE], uint32_t off,
                                      uint32_t span, struct efs_put_ticket *t)
{ (void)ino; (void)ci; (void)nodes; (void)f; (void)len; (void)sums; (void)off; (void)span; (void)t; abort(); }
/* The stubbed boundaries, set per case. */
static int queue_it, start_rc, verdict_rc, cluster_full;
static efs_node_id_t full_member, sent[EFS_NUM_FRAGMENTS];
static unsigned admits, runs, marks, kicks, quotas, releases;
static int put_full_cluster(int refused) { (void)refused; return cluster_full; }
static void put_full_stored(void) {}
int efs_client_put_async_start(struct efs_put_async *a, efs_ino_t ino, uint32_t ci,
                               const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                               const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                               uint32_t len, uint32_t off, uint32_t span, int *rc)
{
    (void)ino; (void)ci; (void)sums; (void)len; (void)off; (void)span;
    memset(&a->ticket, 0, sizeof(a->ticket));
    a->ticket.id.seq = 1;
    memcpy(sent, nodes, sizeof(sent));
    *rc = start_rc;
    return queue_it;
}
int efs_client_put_async_finish(struct efs_put_async *a, int batch) { (void)a; (void)batch; return verdict_rc; }
int efs_client_put_admit(efs_ino_t ino, uint32_t ci, const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                         const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                         uint32_t len, uint32_t off, uint32_t span, struct efs_put_ticket *t)
{
    (void)ino; (void)ci; (void)sums; (void)len; (void)off; (void)span;
    memset(t, 0, sizeof(*t));
    t->id.seq = 2;
    admits++;
    memcpy(sent, nodes, sizeof(sent));
    return EFS_OK;
}
static int put_fragments_parallel_run(const struct efs_put_ticket *t, const uint8_t *f[EFS_NUM_FRAGMENTS],
                                      uint32_t *quota, uint32_t *full, uint64_t *seq, uint64_t *epoch,
                                      uint64_t *pos, uint32_t *away, struct efs_wait *own)
{
    (void)t; (void)f; (void)seq; (void)epoch; (void)pos; (void)own;
    runs++;
    *quota = *full = *away = 0;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
        if (sent[i] == full_member) *quota = *full = 1u << i;
    if (!*full) return EFS_OK;
    g_put_refusals++;
    return EFS_ERR_QUOTA;
}
static int degraded_record(efs_ino_t ino, uint32_t ci, uint64_t obj, const efs_node_id_t *n, uint32_t m, int why)
{ (void)ino; (void)ci; (void)obj; (void)n; (void)m; (void)why; return EFS_OK; }
int efs_client_stripe_note(const struct efs_put_ticket *t, const uint64_t s[EFS_NUM_FRAGMENTS],
                           const uint64_t e[EFS_NUM_FRAGMENTS], const uint64_t p[EFS_NUM_FRAGMENTS])
{ (void)t; (void)s; (void)e; (void)p; return EFS_OK; }
void efs_client_degraded_drop(efs_ino_t ino, uint32_t ci, uint64_t obj) { (void)ino; (void)ci; (void)obj; }
void efs_client_put_release(uint64_t seq, int landed) { (void)seq; (void)landed; releases++; }
void put_win_marked(efs_ino_t ino, uint32_t ci, uint64_t seq) { (void)ino; (void)ci; (void)seq; assert(!drain); marks++; }
int put_win_quota(efs_ino_t ino, uint32_t ci, uint64_t seq, int final)
{ (void)ino; (void)ci; assert(seq == 9 && final && !drain); quotas++; return 0; }
static void reclaim_kick(int stored) { assert(stored && !drain); kicks++; }
''' + macro('PUT_FULL_MARK_MS') + macro('PUT_AWAY_MARK_MS') + \
    'static uint64_t g_node_full_until_ms[EFS_MAX_NODES + 1];\n' + \
    'static uint64_t g_node_away_until_ms[EFS_MAX_NODES + 1];\n' + \
    fn('node_note_full') + fn('node_is_full') + fn('node_note_away') + fn('node_is_away') + \
    fn('reroute_untried_fragments') + fn('put_fragments_parallel_body') + \
    block('chunk_put_job') + block('parked_put') + fn('park_admit') + fn('park_finish') + upload + r'''
static int dcache_put_now(efs_ino_t i, uint32_t c, const uint8_t *p, uint32_t n, uint64_t bg, uint64_t q,
                          uint32_t end, uint32_t off, uint32_t len, const struct efs_chunk_entry *obs)
{ (void)i; (void)c; (void)p; (void)n; (void)bg; (void)q; (void)end; (void)off; (void)len; (void)obs; abort(); }
''' + fn('pool_upload') + r'''
static int failed;
/* One pool job: the first pass, and the resumed one when it parked. */
static void run(const char *name, uint32_t members, int queued, int start, int verdict, int full,
                efs_node_id_t refuses, int want, unsigned want_admits)
{
    static uint8_t body[64];
    struct parked_put park = {0};
    struct chunk_put_job job = {.ino = 7, .flush_seq = 9, .flush_buf = body, .flush_len = sizeof(body),
                                .park = &park};
    park.job = &job;
    queue_it = queued; start_rc = start; verdict_rc = verdict; cluster_full = full; full_member = refuses;
    admits = runs = marks = kicks = quotas = releases = 0;
    memset(g_node_full_until_ms, 0, sizeof(g_node_full_until_ms));
    g_client.node_count = members;
    for (uint32_t i = 0; i < members; i++) g_client.nodes[i].id = (efs_node_id_t)(i + 1);
    int rc = pool_upload(&job);
    if (park.queued) {
        assert(rc == EFS_OK && !marks && !kicks && !quotas);
        rc = pool_upload(&job);
    }
    assert(!park.queued);
    int ok = rc == want && admits == want_admits && marks == (want == EFS_OK) && kicks == (want == EFS_OK) &&
             quotas == (want == EFS_ERR_QUOTA);
    if (refuses && want == EFS_OK) /* placed again, and not on the member that refused */
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) ok &= sent[i] != refuses && job.nodes[i] != refuses;
    printf("%s %s: rc=%d want=%d admits=%u marks=%u kicks=%u quota_verdicts=%u\n", ok ? "PASS" : "FAIL",
           name, rc, want, admits, marks, kicks, quotas);
    failed |= !ok;
}
int main(void)
{
    /* name, members, queued, start rc, verdict, cluster full, refusing member, want, later admissions */
    run("refused full, a spare", 4, 1, EFS_ERR_BUSY, EFS_OK, 0, 1, EFS_OK, 1);
    run("refused full, no spare", 3, 1, EFS_ERR_BUSY, EFS_OK, 0, 1, EFS_ERR_QUOTA, 0);
    run("not queued, BUSY, full cluster", 3, 0, EFS_ERR_BUSY, EFS_OK, 1, 0, EFS_ERR_QUOTA, 0);
    run("verdict BUSY, full cluster", 3, 1, EFS_ERR_BUSY, EFS_ERR_BUSY, 1, 0, EFS_ERR_QUOTA, 0);
    run("not queued, BUSY, room left", 3, 0, EFS_ERR_BUSY, EFS_OK, 0, 0, EFS_ERR_BUSY, 0);
    run("verdict BUSY, room left", 3, 1, EFS_ERR_BUSY, EFS_ERR_BUSY, 0, 0, EFS_ERR_BUSY, 0);
    return failed;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k176-parked-') as d:
    src = Path(d) / 'test.c'
    src.write_text(code)
    exe = Path(d) / 'test'
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-unused-parameter', '-pthread',
                    '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), '-I' + str(root / 'src/common'),
                    str(src), '-o', str(exe)], check=True)
    raise SystemExit(subprocess.run(wrap() + [str(exe)]).returncode)
