#!/usr/bin/env python3
"""K274: a chunk the mount writes completely in pieces is stored without reading its old data inside write().

Runs the production write-side functions (dcache_load_and_patch, dcache_patch, dcache_merge_owned, dcache_take,
dcache_apply_init, dcache_add_range, the lazy helpers, dcache_install_image) and both flush sites (the real
dcache_steal_dirty_budgeted, dcache_fetch_merge_base) over a counted data read at each place the members are read:
`load` is efs_client_fetch_published_chunk (inside write()), `flush` is efs_client_fetch_published_chunk_obs (at flush).
Today two 64 KiB halves of a rewritten chunk cost 1 load + 1 flush read; wanted 0 + 0.

Cases that must read stay reading: a gap never filled (the flush reads), a piece that is under half a chunk or touches
no end of it (the load reads), a flush between the pieces (it reads, the second piece is then patched into the image),
a disjoint second piece (the base is read and folded in under the first range: a 33rd disjoint range would otherwise
collapse to UNCOND and publish the zeros of the gaps), a range cut at a lost byte (K217), a failed load. Every case
compares the image the PUT receives with the bytes the members held overlaid with the writes, in order.
Each mutant below must turn the test red.
"""
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
# argv[1]: another write.c (the red-before run on devel's source)
write = (Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'src/client/write.c').read_text()


def fn(s, name):
    m = re.search(r'^(?:static )?[^\n;]*\b' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2]


OWN = ('dcache_run', 'dcache_own_mark', 'dcache_one_run', 'dcache_overlay_own', 'dcache_own_new', 'dcache_own_unused',
       'dcache_own_drop', 'dcache_own_give')


def program(s):
    a = s.index('struct dcache_ent {')
    entry = s[a:s.index('\n};', a) + 3]
    b = s.index('struct dcache_init {')
    init = s[b:s.index('\n};', b) + 3]
    return r'''
#include "efs/protocol.h"
#include "efs/metadata.h"
#include "efs/pack_mapping.h"
#include "efs/write_extent.h"
#include "efs/writer_state.h"
#include "efs/wb_recovery.h"
#include "efs/put_ticket.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CS (128*1024)
#define DCACHE_NR 32
#define DTRACE(...) ((void)0)
''' + ''.join(l + '\n' for l in s.split('\n') if l.startswith('#define DCACHE_OWN_')) + ('#define HAVE_OWN 1\n' if 'dcache_run(' in s else '') + ('#define HAVE_LAZY 1\n#define IS_LAZY(e) ((e)->lazy)\n' if 'dcache_lazy_open' in s else '#define IS_LAZY(e) 0\n') + r'''
#define BASE_STEP(rc, call) do { (rc) = (call); } while (0)
''' + entry + '\n' + init + r'''
struct put_id { uint64_t gen; };
static struct { struct dcache_ent e[1]; void *chain_slots; } g_dcache;
static pthread_mutex_t cache_mu = PTHREAD_MUTEX_INITIALIZER, cache_io = PTHREAD_MUTEX_INITIALIZER;
static int loads, reads, pulls, no_row, no_local, rd_hit, load_fails;
static uint64_t lost = UINT64_MAX;
__attribute__((unused)) static int wb_lost, noted;
__attribute__((unused)) static void wb_error_record_lost(efs_ino_t i) { (void)i; wb_lost++; }
int efs_client_lost_note(efs_ino_t i, uint64_t a, uint64_t e) { (void)i; (void)a; (void)e; return ++noted; }
static uint32_t dcache_slot(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &cache_mu; }
static pthread_mutex_t *dcache_io_mu(uint32_t s) { (void)s; return &cache_io; }
static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t i, uint32_t c) {
    (void)s; (void)i; (void)c; return g_dcache.e[0].data || g_dcache.e[0].ino ? &g_dcache.e[0] : NULL; }
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t i, uint32_t c) { return dcache_find(s, i, c); }
static uint32_t data_chunk_size(void) { return CS; }
uint64_t efs_client_lost_byte(efs_ino_t i) { (void)i; return lost; }
int efs_client_any_lost(void) { return lost != UINT64_MAX; }
static uint64_t seqn;
static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }
static uint64_t dcache_seq_now(void) { return ++seqn; }
static void dcache_set_dirty(struct dcache_ent *e, uint32_t s) { (void)s; e->dirty = 1; }
static void dcache_dirty_unlink(struct dcache_ent *e, uint32_t s) { (void)s; (void)e; }
static void dcache_note_dirty_bytes(int64_t n) { (void)n; }
static int own_refused;
void *efs_buf_record_alloc(uint32_t n) { return own_refused ? NULL : calloc(1, n); }
void efs_buf_record_free(void *p, uint32_t n) { (void)n; free(p); }
''' + ''.join(fn(s, n) + '\n' for n in OWN if 'dcache_run(' in s) + r'''
#ifdef HAVE_OWN
/* The record seen as ranges: how many runs, and the first one's length. */
static uint32_t nruns(const struct dcache_ent *e) {
    uint32_t a, n, k = 0; for (uint32_t pos = 0; dcache_run(e->own, e->len, pos, &a, &n); pos = a + n) k++; return k; }
static uint32_t run0(const struct dcache_ent *e) { uint32_t a, n; return dcache_run(e->own, e->len, 0, &a, &n) ? n : 0; }
#else
static uint32_t nruns(const struct dcache_ent *e) { return e->nrange; }
static uint32_t run0(const struct dcache_ent *e) { return e->rlen[0]; }
#endif
static void dcache_pin_add(struct dcache_ent *e) { e->pin_held = 1; }
static void dcache_pin_release(struct dcache_ent *e) { e->pin_held = 0; }
static int dcache_trace_on(void) { return 0; }
static void dcache_snapshot_done(efs_ino_t i, uint32_t c) { (void)i; (void)c; g_dcache.e[0].snapshots--; }
static int dcache_snapshot_done_locked(struct dcache_ent *e) { e->snapshots--; return 0; }
static void dcache_given_up_drop(efs_ino_t i, uint32_t c, uint64_t g, uint64_t q) { (void)i; (void)c; (void)g; (void)q; assert(0); }
static int dcache_retire_gone(efs_ino_t i, uint32_t c, int rc) { (void)i; (void)c; (void)rc; return 0; }
static int put_win_open(efs_ino_t i, uint32_t c, uint64_t q) { (void)i; (void)c; (void)q; return 0; }
static uint64_t put_win_mark(void) { return 42; }
static void put_win_close(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
int efs_client_put_stream_crowded(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;} /* K531: a small stream */
static void put_win_failed(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
static void report_idle_ask(efs_ino_t i) { (void)i; }
void *efs_buf_alloc(uint32_t n) { return malloc(n); }
void *efs_buf_alloc_result(uint32_t n, int *rc) { *rc = EFS_OK; return malloc(n); }
void efs_buf_free(void *p, uint32_t n) { (void)n; free(p); }
static void *efs_buf_metadata_alloc(size_t n) { return calloc(1, n); }
static void efs_buf_metadata_free(void *p, size_t n) { (void)n; free(p); }
static struct dcache_ent *dcache_chain_reuse(uint32_t s) { (void)s; return NULL; }
static void dcache_index_set(void *x, uint32_t s) { (void)x; (void)s; }
static void dcache_account_extra(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
static void efs_rdcache_invalidate(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
static uint64_t cbase_hint(efs_ino_t i, uint32_t c, uint64_t d) { (void)i; (void)c; (void)d; return 0; }
static int putid_fill(efs_ino_t i, uint32_t c, struct efs_chunk_rec *r, struct put_id *p) { (void)i; (void)c; (void)r; (void)p; return 0; }
static uint64_t efs_client_epoch_get(efs_ino_t i) { (void)i; return 0; }
int efs_writer_state_free(struct efs_writer_state *w) { (void)w; return 0; }
/* The row: generation 7, one live span. The members hold 'B' in every byte of the chunk. */
static uint64_t server_gen = 7;
static void row(struct efs_chunk_entry *o) {
    memset(o, 0, sizeof(*o)); o->generation = server_gen; o->delta_seq = 11; o->ndelta = 1;
    o->deltas[0].generation = 8; o->deltas[0].off = 4096; o->deltas[0].len = 4096;
}
int efs_client_pull_chunks_range_absent(efs_ino_t i, uint32_t a, uint32_t b, uint8_t *absent) {
    (void)i; (void)a; (void)b; pulls++; *absent = (uint8_t)no_row; return EFS_OK;
}
static int export_chunk_copy(efs_ino_t i, uint32_t c, struct efs_chunk_entry *o) {
    (void)i; (void)c; if (no_local) return -1; row(o); return 0;
}
static uint64_t export_chunk_gen_of(efs_ino_t i, uint32_t c) { (void)i; (void)c; return no_local ? 0 : server_gen; }
static int efs_rdcache_get(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n) {
    (void)i; (void)c; if (!rd_hit) return -1; memset(b, 'B', n); return 0;
}
static int efs_client_fetch_published_chunk(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n) {
    (void)i; (void)c; loads++; if (load_fails) return EFS_ERR_IO; memset(b, 'B', n); return EFS_OK;
}
static int efs_client_fetch_published_chunk_obs(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n,
                                                struct efs_chunk_entry *o, int *h) {
    (void)i; (void)c; reads++; memset(b, 'B', n); row(o); *h = 1; return EFS_OK;
}
static uint8_t sent[CS];
static uint64_t sent_bg;
static int sent_n;
static int dcache_put_now(efs_ino_t i, uint32_t c, const uint8_t *p, uint32_t n, uint64_t bg, uint64_t seq, uint32_t end,
                          uint32_t off, uint32_t len, const struct efs_chunk_entry *obs) {
    (void)i; (void)c; (void)n; (void)seq; (void)end; (void)off; (void)len; (void)obs;
    memcpy(sent, p, CS); sent_bg = bg; sent_n++; return EFS_OK;
}
#define dcache_stop_refuses(e) 0 /* K508: no stop here */
''' + ''.join(fn(s, n) + '\n' for n in (
    'dcache_full_overwrite', 'dcache_range_covered', 'dcache_unpublished', 'dcache_image_current', 'dcache_keep_on_drop',
    'dcache_add_range') + (('dcache_lazy_open', 'dcache_lazy_takes', 'dcache_lazy_settle') if 'dcache_lazy_open' in s else ()) + (
    'dcache_patch', 'dcache_take',
    'dcache_apply_init', 'dcache_store_owned_locked', 'dcache_merge_owned', 'dcache_load_and_patch',
    'dcache_install_image', 'dcache_look', 'efs_dcache_copy', 'efs_dcache_probe_mark', 'efs_dcache_overlay', 'dcache_fetch_merge_base', 'span_of',
    'dcache_cut_at_lost', 'dcache_steal_dirty_budgeted')) + r'''
static void dcache_ensure(void) {}

static uint8_t want[CS];
static void reset(void) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
#ifdef HAVE_OWN
    efs_buf_record_free(e->own, DCACHE_OWN_BYTES);
#endif
    memset(e, 0, sizeof(*e));
    loads = reads = pulls = no_row = no_local = rd_hit = load_fails = sent_n = 0;
    lost = UINT64_MAX; server_gen = 7;
    memset(want, 'B', CS);
}
static uint8_t src[CS];
static void put(uint32_t off, uint32_t len, uint8_t tag) {
    for (uint32_t k = 0; k < len; k++) src[k] = (uint8_t)(tag + k * 7);
    memcpy(want + off, src, len);
    assert(dcache_load_and_patch(7, 0, off, src, len, CS) == 0);
}
/* One flush of the entry; the image the PUT gets must be `want` (base overlaid with the writes, cut at a lost byte). */
static void flush(const char *name, int bytes_ok) {
    struct dcache_ent *e = &g_dcache.e[0];
    uint8_t *copy; uint32_t len, end, off, n; uint64_t bg, seq; struct efs_chunk_entry obs; int have = 0;
    assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) == 1);
    if (bytes_ok && memcmp(copy, want, CS)) {
        uint32_t k = 0; while (copy[k] == want[k]) k++;
        fprintf(stderr, "%s: the PUT image differs at byte %u: %02x, want %02x\n", name, k, copy[k], want[k]);
        abort();
    }
    dcache_install_image(e, copy, len, seq);
    free(copy);
}
static void counts(const char *name, int l, int f) {
    if (loads != l || reads != f) {
        fprintf(stderr, "%s: %d reads inside write(), %d at flush; want %d and %d\n", name, loads, reads, l, f);
        abort();
    }
}
#define HALF (CS / 2)
int main(void) {
    struct dcache_ent *e = &g_dcache.e[0];
    /* two halves, in order and reversed, and the split of a 1 MiB write from an unaligned buffer: nothing is read */
    reset(); put(0, HALF, 1); put(HALF, HALF, 2);
    assert(e->have_base && !IS_LAZY(e) && nruns(e) == 1 && e->base_gen != EFS_CHUNK_BASE_UNCOND);
    flush("halves", 1); counts("halves", 0, 0);
    reset(); put(HALF, HALF, 1); put(0, HALF, 2); flush("reversed halves", 1); counts("reversed halves", 0, 0);
    reset(); put(0, CS - 16, 1); put(CS - 16, 16, 2);
    assert(e->have_base && !IS_LAZY(e));
    flush("split tail", 1); counts("split tail", 0, 0);
    reset(); put(0, CS - 16, 1); put(CS - 16, 8, 2); put(CS - 8, 8, 3); flush("split in three", 1); counts("split in three", 0, 0);
    /* a gap never filled: the rest of the chunk is read, once, at flush */
    reset(); put(0, HALF, 1);
    assert(!e->have_base && IS_LAZY(e) && nruns(e) == 1);
    flush("gap", 1); counts("gap", 0, 1);
    /* the gap is read through the members and overlaid with the entry's range (no cached base to serve it) */
    reset(); put(0, HALF, 1);
    {
        uint8_t dst[CS];
        uint64_t mark = 0;
        assert(efs_dcache_probe_mark(7, 0, HALF, 4096, &mark) == -1 && mark == 42); /* K473 */
        assert(efs_dcache_probe_mark(7, 0, 100, 4096, &mark) == 0);
        assert(efs_dcache_copy(7, 0, HALF, dst, 4096) == -1);
        assert(efs_dcache_copy(7, 0, 100, dst, 4096) == 0 && !memcmp(dst, want + 100, 4096));
        memset(dst, 'B', CS);
        assert(efs_dcache_overlay(7, 0, dst, CS) == 1 && !memcmp(dst, want, CS));
    }
    /* a flush between the pieces reads (the bytes are needed), and the second piece is patched into the image */
    reset(); put(0, HALF, 1); flush("flush between, first", 1); counts("flush between, first", 0, 1);
    put(HALF, HALF, 2); flush("flush between, second", 1); counts("flush between", 0, 1);
    /* a piece under half a chunk, or touching neither end, is loaded as before */
    reset(); put(0, 4096, 1); counts("4 KiB piece", 1, 0); assert(e->have_base && !IS_LAZY(e));
    reset(); put(CS - 4096, 4096, 1); counts("4 KiB tail piece", 1, 0);
    reset(); put(HALF / 2, HALF, 1); counts("middle piece", 1, 0);
    reset(); put(0, HALF - 1, 1); counts("just under half", 1, 0);
    /* the chunk is in the read cache: it is used, nothing is deferred (the flush still reads the gap) */
    reset(); rd_hit = 1; put(0, HALF, 1); assert(e->have_base && !IS_LAZY(e)); flush("rdcache", 1); counts("rdcache", 0, 1);
    /* no local row: sparse zeros as before, no load */
    reset(); no_local = 1; put(0, HALF, 1); assert(!e->have_base && !IS_LAZY(e)); counts("no row", 0, 0);
    /* a disjoint second piece: the base is read and folded under the first range; 40 more disjoint bytes never
     * collapse the entry to UNCOND with zeros in the gaps */
    reset(); put(0, HALF, 1); put(HALF + 100, 1, 2); counts("disjoint", 1, 0);
    assert(e->have_base && !IS_LAZY(e) && e->base_gen == 7 && nruns(e) == 2);
    for (uint32_t k = 0; k < 40; k++) put(HALF + 1000 + k * 200, 1, (uint8_t)(3 + k));
    assert(nruns(e) == 42 && e->base_gen == 7); /* K474: no number of pieces collapses the record */
    flush("disjoint, 40 more", 1); counts("disjoint, 40 more", 1, 1);
    /* a second piece that touches the first keeps it lazy; a disjoint tiny write on top of that reads the base */
    reset(); put(0, HALF, 1); put(HALF, HALF / 2, 2); assert(IS_LAZY(e) && nruns(e) == 1 && !e->have_base);
    put(CS - 3, 3, 3); counts("touching then disjoint", 1, 0); assert(e->have_base);
    flush("touching then disjoint", 1);
    /* the entry refuses a deferred disjoint piece itself: nothing is stored, nothing changes */
    reset(); put(0, HALF, 1);
    {
        uint8_t *chunk = malloc(CS); memset(chunk, 0, CS);
#ifdef HAVE_LAZY
        struct dcache_init in = { 0, 7, 0, HALF + 10, 4096, 1
#ifdef HAVE_OWN
            , NULL
#endif
        };
        assert(dcache_merge_owned(7, 0, HALF + 10, src, 4096, chunk, CS, &in) == 2);
        assert(IS_LAZY(e) && !e->have_base && nruns(e) == 1 && run0(e) == HALF);
#endif
        free(chunk);
    }
    /* a failed load of a disjoint piece: sparse as before, not marked as having a base */
    reset(); put(0, HALF, 1); load_fails = 1;
    { uint32_t o = HALF + 100; for (uint32_t k = 0; k < 4; k++) src[k] = 9; memcpy(want + o, src, 4);
      assert(dcache_load_and_patch(7, 0, o, src, 4, CS) == 0); }
    assert(!e->have_base && !IS_LAZY(e) && nruns(e) == 2);
    /* a range cut at a lost byte (K217): the cut leaves it short of the chunk, so the flush reads */
    reset(); put(0, HALF, 1); put(HALF, HALF, 2);
    lost = CS - 100; memset(want + CS - 100, 'B', 100);
    flush("cut", 1); counts("cut", 0, 1);
    reset();
    printf("ok\n");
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
    ('disjoint piece accepted on a lazy entry', '&& dcache_lazy_open(e) && !dcache_lazy_takes(e, off, len)) {\n        pthread_mutex_unlock(mu);\n        return -1;',
     '&& 0) {\n        pthread_mutex_unlock(mu);\n        return -1;', 1),
    ('lazy needs no end of the chunk', ' && (!off || off + len == cs))\n            lazy = 1;', ')\n            lazy = 1;', 1),
    ('lazy for any size', '(uint64_t)len * 2 >= cs && ', '', 1),
    ('never settled to a whole chunk', 'if (dcache_lazy_open(e) && dcache_one_run(e->own, e->len, &a, &n) && !a && n == e->len) {',
     'if (dcache_lazy_open(e) && dcache_one_run(e->own, e->len, &a, &n) && !a && n > e->len) {', 1),
    ('base not folded under the first range', 'if (in && in->have_base) {\n                /* The base as read',
     'if (0) {\n                /* The base as read', 1),
    ('lazy flag never set', 'e->lazy = !in->have_base && in->lazy;', 'e->lazy = 0;', 1),
    ('deferred disjoint piece folded', 'if (in && in->lazy) {\n                pthread_mutex_unlock(mu);\n                return 2;',
     'if (0) {\n                pthread_mutex_unlock(mu);\n                return 2;', 1),
]
with tempfile.TemporaryDirectory(prefix='efs-k274l-') as d:
    if run(write, Path(d), 'test'):
        sys.exit('K274 lazy load: FAIL')
    if len(sys.argv) > 1:
        sys.exit('K274 lazy load: the given source passes')
    for k, (name, old, new, count) in enumerate(MUTANTS):
        assert write.count(old) == count, name
        assert run(write.replace(old, new), Path(d), 'mutant%d' % k, quiet=True), 'mutant not caught: ' + name
print('K274 lazy load PASS: a chunk written in two or more pieces is stored and flushed without a data read; gaps, '
      'small pieces, flushes between, disjoint pieces, cuts and failed loads still read; %d mutants red' % len(MUTANTS))
