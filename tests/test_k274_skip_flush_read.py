#!/usr/bin/env python3
"""K274: a flush whose captured range covers the whole chunk pulls the row but reads no old data.

Runs both production flush sites (dcache_steal_dirty_budgeted, the PUT left to the caller, and
dcache_flush_slot_inner_budgeted, the PUT inside) with the real dcache_fetch_merge_base, dcache_cut_at_lost and span_of
over a counted data read. Covered chunk: no read; the PUT names the pulled row's generation and the row as its
observation, whatever older generation the entry held, and sends the entry's bytes. Absent row: an empty observation,
as before. Controls that must keep reading: one byte short at either end, two ranges, a range cut at a lost byte
(K217). Each mutant below must turn the test red. Without the change the covered cases count one read.

Compare-and-swap: the row's generation changes after the pull, before the REPORT (a stub that accepts a REPORT only for
the current generation). The covered flush's REPORT must be refused, the production replay
(dcache_replay_stale_ex_budgeted) must read the data and its REPORT, on the new generation, store the writer's bytes.
"""
import dcache_own
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
write = (root / 'src/client/write.c').read_text()


def fn(s, name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2]


def program(s):
    a = s.index('struct dcache_ent {')
    entry = s[a:s.index('\n};', a) + 3]
    return r'''
#include "efs/protocol.h"
#include "efs/metadata.h"
#include "efs/pack_mapping.h"
#include "efs/write_extent.h"
#include "efs/writer_state.h"
#include "efs/wb_recovery.h"
#include "efs/put_ticket.h"
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CS (128*1024)
#define DCACHE_NR 32
#define DTRACE(...) ((void)0)
#define BASE_STEP(rc, call) do { (rc) = (call); } while (0)
''' + entry + dcache_own.block(s) + r'''
struct put_id { uint64_t gen; };
static struct { struct dcache_ent e[1]; } g_dcache;
static struct { int meta_flush_started; } g_client;
static pthread_mutex_t cache_mu = PTHREAD_MUTEX_INITIALIZER, cache_io = PTHREAD_MUTEX_INITIALIZER;
static int reads, pulls, no_row, no_local, puts_done;
static uint64_t lost = UINT64_MAX;
static uint32_t dcache_slot(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &cache_mu; }
static pthread_mutex_t *dcache_io_mu(uint32_t s) { (void)s; return &cache_io; }
static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t i, uint32_t c) { (void)s; (void)i; (void)c; return &g_dcache.e[0]; }
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t i, uint32_t c) { return dcache_find(s, i, c); }
static uint32_t data_chunk_size(void) { return CS; }
uint64_t efs_client_lost_byte(efs_ino_t i) { (void)i; return lost; }
__attribute__((unused)) static void wb_error_record_lost(efs_ino_t i) { (void)i; }
__attribute__((unused)) static int k508_noted;
int efs_client_lost_note(efs_ino_t i, uint64_t a, uint64_t e) { (void)i; (void)a; (void)e; return ++k508_noted; }
int efs_client_any_lost(void) { return lost != UINT64_MAX; }
static int efs_client_rpc_getattr(efs_export_id_t x, efs_ino_t i, struct efs_inode *o) { (void)x; (void)i; (void)o; return EFS_ERR_NET; }
static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }
static uint64_t dcache_seq_now(void) { return 1; }
static void dcache_set_dirty(struct dcache_ent *e, uint32_t s) { (void)s; e->dirty = 1; }
static void dcache_dirty_unlink(struct dcache_ent *e, uint32_t s) { (void)s; e->on_dirty = 0; }
static void dcache_note_dirty_bytes(int64_t n) { (void)n; }
static void dcache_pin_add(struct dcache_ent *e) { (void)e; }
static void dcache_pin_release(struct dcache_ent *e) { (void)e; }
static int dcache_trace_on(void) { return 0; }
static void dcache_snapshot_done(efs_ino_t i, uint32_t c) { (void)i; (void)c; g_dcache.e[0].snapshots--; }
static int dcache_snapshot_done_locked(struct dcache_ent *e) { e->snapshots--; return 0; }
static int dcache_snapshot_committed_after(efs_ino_t i, uint32_t c, uint64_t q) { (void)i; (void)c; (void)q; return 0; }
static void dcache_install_image(struct dcache_ent *e, uint8_t *b, uint32_t n, uint64_t q) { (void)q; memcpy(e->data, b, n); }
static void dcache_given_up_drop(efs_ino_t i, uint32_t c, uint64_t g, uint64_t q) { (void)i; (void)c; (void)g; (void)q; assert(0); }
static int dcache_retire_gone(efs_ino_t i, uint32_t c, int rc) { (void)i; (void)c; (void)rc; return 0; }
static int shared_take_back_chunk(efs_ino_t i, uint32_t c) { (void)i; (void)c; assert(0); return 0; }
static int put_win_open(efs_ino_t i, uint32_t c, uint64_t q) { (void)i; (void)c; (void)q; return 0; }
static void put_win_close(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
static void put_win_failed(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
static int put_win_busy(efs_ino_t i) { (void)i; return 0; }
static void meta_flush_queue(efs_ino_t i, unsigned d) { (void)i; (void)d; }
static void report_idle_ask(efs_ino_t i) { (void)i; }
void *efs_buf_alloc(uint32_t n) { return malloc(n); }
void *efs_buf_alloc_result(uint32_t n, int *rc) { *rc = EFS_OK; return malloc(n); }
void efs_buf_free(void *p, uint32_t n) { (void)n; free(p); }
static uint64_t cbase_hint(efs_ino_t i, uint32_t c, uint64_t d) { (void)i; (void)c; (void)d; return 0; }
static int putid_fill(efs_ino_t i, uint32_t c, struct efs_chunk_rec *r, struct put_id *p) { (void)i; (void)c; (void)r; (void)p; return 0; }
/* The row: generation 7, one live span, as the pull leaves it in the table. */
static uint64_t server_gen = 7;
static int cas;
static uint64_t sent_bg;
static uint8_t sent[CS];
static void row(struct efs_chunk_entry *o) {
    memset(o, 0, sizeof(*o)); o->generation = server_gen; o->delta_seq = 11; o->ndelta = 1;
    o->deltas[0].generation = 8; o->deltas[0].off = 4096; o->deltas[0].len = 4096;
}
int efs_client_pull_chunks_range_absent(efs_ino_t i, uint32_t a, uint32_t b, uint8_t *absent) {
    (void)i; (void)a; (void)b; pulls++; *absent = (uint8_t)no_row; return EFS_OK;
}
static int export_chunk_copy(efs_ino_t i, uint32_t c, struct efs_chunk_entry *o) {
    (void)i; (void)c; assert(pulls); if (no_local) return -1; row(o);
    if (cas) server_gen = 9; /* a peer's commit lands after the row was observed */
    return 0;
}
static int efs_client_fetch_published_chunk_obs(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n,
                                                struct efs_chunk_entry *o, int *h) {
    (void)i; (void)c; reads++; memset(b, 'B', n); row(o); *h = 1; return EFS_OK;
}
static uint8_t want[CS];
static uint64_t want_bg;
static int want_obs_gen;
static void check_put(const uint8_t *p, uint64_t bg, uint32_t off, uint32_t len, const struct efs_chunk_entry *o) {
    assert(bg == want_bg);
    assert(o && o->generation == (uint64_t)want_obs_gen);
    if (want_obs_gen)
        assert(o->ndelta == 1 && o->delta_seq == 11 && o->deltas[0].generation == 8);
    else
        assert(!o->ndelta && !o->delta_seq);
    (void)off; (void)len;
    assert(!memcmp(p, want, CS));
    puts_done++;
}
static int dcache_put_now(efs_ino_t i, uint32_t c, const uint8_t *p, uint32_t n, uint64_t bg, uint64_t seq, uint32_t end,
                          uint32_t off, uint32_t len, const struct efs_chunk_entry *obs) {
    (void)i; (void)c; (void)n; (void)seq; (void)end;
    if (cas) { assert(!off && !len); sent_bg = bg; memcpy(sent, p, CS); return EFS_OK; }
    if (reads == 0) assert(!off && !len); /* a covered chunk is a whole image, never a span */
    check_put(p, bg, off, len, obs); return EFS_OK;
}
''' + ''.join(fn(s, n) + '\n' for n in ('dcache_full_overwrite', 'dcache_fetch_merge_base', 'span_of',
                                         'dcache_cut_at_lost', 'dcache_steal_dirty_budgeted',
                                         'dcache_flush_slot_inner_budgeted')) + r'''
static void dcache_ensure(void) {}
static void export_forget_unreported(efs_ino_t i, uint32_t c) { (void)i; (void)c; assert(0); }
static int replay_span_without_body(efs_ino_t i, uint32_t c, int a) { (void)i; (void)c; (void)a; assert(0); return 0; }
static int replay_unheard(efs_ino_t i, uint32_t c, uint64_t o, uint64_t q, uint64_t pq, uint64_t t, uint64_t b,
                          int *stored, int *left) { (void)i; (void)c; (void)o; (void)q; (void)pq; (void)t; (void)b;
                          (void)stored; (void)left; assert(0); return 0; }
static uint64_t dcache_cycle_epoch(efs_ino_t i, uint64_t seen) { (void)i; return seen; }
uint64_t efs_client_epoch_get(efs_ino_t i) { (void)i; return 0; }
''' + ''.join(fn(s, n) + '\n' for n in ('chunk_obs_has_live_spans', 'chunk_obs_masked', 'replay_busy_step',
                                          'replay_seq_undo', 'dcache_replay_stale_ex_budgeted')) + r'''
/* The members' check of a REPORT: unconditional, or on the current generation. */
static int report(void) { return sent_bg == EFS_CHUNK_BASE_UNCOND || sent_bg == server_gen ? EFS_OK : EFS_ERR_STALE; }
struct shape { const char *name; uint8_t n; uint32_t off[2], len[2]; uint64_t lost; int absent, local, reads; };
static const struct shape shapes[] = {
    {"covered", 1, {0}, {CS}, UINT64_MAX, 0, 1, 0},
    {"covered, row absent", 1, {0}, {CS}, UINT64_MAX, 1, 1, 0},
    {"covered, row not in the table", 1, {0}, {CS}, UINT64_MAX, 0, 0, 0},
    {"one byte short at the start", 1, {1}, {CS - 1}, UINT64_MAX, 0, 1, 1},
    {"one byte short at the end", 1, {0}, {CS - 1}, UINT64_MAX, 0, 1, 1},
    {"two ranges", 2, {0, CS / 2 + 1}, {CS / 2, CS / 2 - 1}, UINT64_MAX, 0, 1, 1},
    {"cut at a lost byte", 1, {0}, {CS}, CS - 1, 0, 1, 1},
};
static void run(const struct shape *h, int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    own_zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .dirty = 1, .have_base = 1, .base_gen = 3,
                              .wend = CS };
    own_zap(e); for (int k = 0; k < h->n; k++) own_add(e, h->off[k], h->len[k]);
    for (uint32_t k = 0; k < CS; k++) e->data[k] = (uint8_t)(k * 31 + 5);
    reads = pulls = puts_done = 0;
    lost = h->lost; no_row = h->absent; no_local = !h->local;
    /* what today's overlay of the ranges over the read data gives; a covered chunk is the entry's own bytes */
    memset(want, h->absent ? 0 : 'B', CS);
    if (!h->reads)
        memcpy(want, e->data, CS);
    for (int k = 0; k < h->n; k++) {
        uint32_t end = h->off[k] + h->len[k];
        if (h->lost < end) end = (uint32_t)h->lost;
        memcpy(want + h->off[k], e->data + h->off[k], end - h->off[k]);
    }
    want_obs_gen = h->absent || !h->local ? 0 : 7;
    want_bg = (uint64_t)want_obs_gen;
    if (slot) {
        assert(dcache_flush_slot_inner_budgeted(0, 7, 1) == EFS_OK);
    } else {
        uint8_t *copy;
        uint32_t len, end, off, n;
        uint64_t bg, seq;
        struct efs_chunk_entry obs;
        int have = 0;
        assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) == 1);
        if (!h->reads) assert(!off && !n);
        check_put(copy, bg, off, n, have ? &obs : NULL);
        free(copy);
    }
    if (puts_done != 1 || pulls != 1 || reads != h->reads) {
        fprintf(stderr, "%s, %s: %d PUTs, %d row pulls, %d data reads, want %d\n", h->name,
                slot ? "slot flush" : "steal", puts_done, pulls, reads, h->reads);
        abort();
    }
    assert(e->base_gen == want_bg); /* not turned unconditional */
}
static void changed_under(int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    own_zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .dirty = 1, .have_base = 1, .base_gen = 3,
                              .wend = CS };
    own_add(e, 0, CS);
    for (uint32_t k = 0; k < CS; k++) e->data[k] = (uint8_t)(k * 31 + 5);
    memcpy(want, e->data, CS);
    reads = pulls = no_row = no_local = 0;
    lost = UINT64_MAX;
    server_gen = 7;
    cas = 1;
    if (slot) {
        assert(dcache_flush_slot_inner_budgeted(0, 7, 1) == EFS_OK);
    } else {
        uint8_t *copy;
        uint32_t len, end, off, n;
        uint64_t bg, seq;
        struct efs_chunk_entry obs;
        int have = 0;
        assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) == 1);
        assert(dcache_put_now(7, 0, copy, len, bg, seq, end, off, n, &obs) == EFS_OK);
        free(copy);
    }
    assert(reads == 0 && server_gen == 9);
    if (report() != EFS_ERR_STALE) {
        fprintf(stderr, "the REPORT of a skipped flush was accepted over a peer's commit (base %llx)\n",
                (unsigned long long)sent_bg);
        abort();
    }
    memset(sent, 0, CS);
    assert(dcache_replay_stale_ex_budgeted(7, 0, 0) == EFS_OK);
    assert(reads == 1 && sent_bg == 9 && report() == EFS_OK); /* the replay reads, and names the new row */
    assert(!memcmp(sent, want, CS)); /* every byte of the chunk is this mount's own */
    cas = 0;
    server_gen = 7;
}
int main(void) {
    changed_under(0);
    changed_under(1);
    for (unsigned k = 0; k < sizeof(shapes) / sizeof(shapes[0]); k++)
        for (int slot = 0; slot < 2; slot++)
            run(&shapes[k], slot);
    free(g_dcache.e[0].data);
    return 0;
}
'''


def run(source, directory, name, quiet=False):
    c = directory / (name + '.c')
    c.write_text(program(source))
    exe = directory / name
    subprocess.run(shlex.split('cc') + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                   '-pthread', '-I' + str(root / 'include'), str(c), str(root / 'src/common/common.c'),
                   '-o', str(exe)], check=True)
    return subprocess.run(wrap() + [str(exe)], capture_output=quiet).returncode


MUTANTS = [
    ('REPORT sent unconditionally', '*have_obs = export_chunk_copy(ino, ci, obs) == 0;',
     '*have_obs = export_chunk_copy(ino, ci, obs) == 0; obs->generation = EFS_CHUNK_BASE_UNCOND;', 1),
    ('condition one byte loose', 'n == len; /* K274 */', 'n >= len - 1; /* K274 */', 2),
    ('observation not taken from the row', '*have_obs = export_chunk_copy(ino, ci, obs) == 0;', '*have_obs = 0;', 1),
    ('steal site always reads', 'uint8_t *base = covered ? NULL : efs_buf_alloc_result(len, &alloc_rc);',
     'uint8_t *base = efs_buf_alloc_result(len, &alloc_rc);', 1),
    ('slot site always reads', 'uint8_t *base = covered ? NULL : efs_buf_alloc(len);',
     'uint8_t *base = efs_buf_alloc(len);', 1),
]
with tempfile.TemporaryDirectory(prefix='efs-k274-') as d:
    if run(write, Path(d), 'test'):
        sys.exit('K274 skip flush read: FAIL')
    for k, (name, old, new, count) in enumerate(MUTANTS):
        assert write.count(old) == count, name
        assert run(write.replace(old, new), Path(d), 'mutant%d' % k, quiet=True), 'mutant not caught: ' + name
print('K274 skip flush read PASS: a covered chunk pulls the row and reads no data at both flush sites; a changed row '
      'refuses its REPORT and the replay reads; '
      '%d mutants red' % len(MUTANTS))
