#!/usr/bin/env python3
"""Packer compaction makes progress and abandoned admissions drain, compiled from src/server/packer.c
over real segments and ledgers (the file table, the KV scan and the output segment's copy are models):
a batch gets past 64 candidates it cannot move and returns to them later; a source is copied from only
when all its live records move, so dead bytes never grow; a lone underfilled segment is neither
rewritten forever nor in the way; a failed segment write ends the batch until the backoff passes; the
abandon sweep also cancels this packer's own admissions left pending, resumes at a failed cancel and
steps over one that fails twice."""
from pathlib import Path
import os, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/server/packer.c').read_text()
m = (root / 'src/meta/pack_mapping.c').read_text()


def cut(text, start, end):
    a = text.index(start)
    return text[a:text.index(end, a)]


def fn(sig, end='\n}\n'):
    a = s.index(sig)
    return s[a:s.index(end, a) + len(end)]


def line(sig):
    a = s.index(sig)
    return s[a:s.index('\n', a) + 1]


assert 'uint32_t built = pk_compact_batch(kv, group, term, nodes, count, want, req);' in s, 'the pass runs the batch'

head = r'''
#include "efs/pack_mapping.h"
#include "efs/byteorder.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
''' + line('struct pk_stuck {') + r'''
static struct {
    int stop;
    uint64_t compact_idle_ns, compact_cold_ns, compact_batch_budget_ns;
    struct { uint32_t compact_req; struct pk_stuck *stuck; uint32_t nstuck, stuck_cap;
             struct efs_pack_abandon_scan abandon; uint64_t abandon_term, abandon_failed, backoff_until_ns; } g[2];
    struct { uint64_t read_errors, compacted, abandoned, abandon_scanned, abandon_actionable, abandon_refused; } st;
} pk;
#define STAT_ADD(f, n) (pk.st.f += (n))
#define efs_telemetry_log(...) ((void)0)
#define S 1000000000ull

/* ---- the model: segments with real images and ledgers, and the files pointing into them ---- */
#define NSEG 1024
#define NFILE 8192
static struct seg { struct efs_pack_object o; uint8_t *image; int unreadable; } seg[NSEG];
static struct file { struct efs_pack_ref ref; uint32_t len; int held, gone, delta, unlinked; } file[NFILE];
static uint32_t nseg, nfile, reads, outputs, attempts;
static uint64_t held_checked[NFILE];
static int fail_output;
static uint64_t clock_ns = 1000000 * S;
static uint64_t pk_now_ns(void) { return clock_ns; }

static struct seg *by_id(uint64_t id)
{
    for (uint32_t i = 0; i < nseg; i++) if (seg[i].o.ledger.segment_id == id) return &seg[i];
    assert(!"unknown segment");
    return NULL;
}
/* A segment of n records (inodes ino[], lengths len[]) with every record PENDING. */
static struct seg *admit(const uint64_t *ino, const uint32_t *len, uint32_t n, uint32_t flags,
                         uint32_t owner_term, struct efs_pack_ref *refs)
{
    static uint8_t bytes[16384];
    struct efs_pack_record rec[EFS_PACK_MAX_RECORDS];
    assert(nseg < NSEG);
    struct seg *g = &seg[nseg];
    memset(g, 0, sizeof(*g));
    uint64_t id = ((clock_ns - 10 * S + nseg) << 8) | 1;
    for (uint32_t i = 0; i < n; i++)
        rec[i] = (struct efs_pack_record){.ino = ino[i], .inode_generation = 1, .record_generation = id ^ ino[i],
                                          .len = len[i], .data = bytes};
    g->image = malloc(EFS_SEGMENT_MAX_SIZE);
    size_t geometry;
    assert(!efs_pack_build(id, 1, 0, rec, n, g->image, EFS_SEGMENT_MAX_SIZE, &geometry, refs));
    struct efs_opid owner = {.session_epoch = owner_term, .seq = id};
    memcpy(owner.client_uuid, "EFSPACK", 7);
    assert(!efs_pack_ledger_init(g->image, geometry, refs, n, &owner, 7, flags, &g->o.ledger));
    nseg++;
    return g;
}
/* A published segment of n files of `len` bytes, the first `released` of them deleted since. */
static struct seg *packed(uint32_t n, uint32_t len, uint32_t released, uint32_t flags, int held)
{
    uint64_t ino[EFS_PACK_MAX_RECORDS];
    uint32_t lens[EFS_PACK_MAX_RECORDS];
    struct efs_pack_ref refs[EFS_PACK_MAX_RECORDS];
    for (uint32_t i = 0; i < n; i++) { ino[i] = 100 + nfile + i; lens[i] = len; }
    struct seg *g = admit(ino, lens, n, flags, 1, refs);
    for (uint32_t i = 0; i < n; i++) {
        assert(nfile < NFILE);
        file[nfile] = (struct file){refs[i], len, held, i < released};
        assert(!efs_pack_ledger_publish(&g->o.ledger, &refs[i]));
        if (i < released) assert(!efs_pack_ledger_release(&g->o.ledger, &refs[i]));
        nfile++;
    }
    return g;
}
static void totals(uint64_t *total, uint64_t *dead, uint32_t *holed)
{
    *total = *dead = *holed = 0;
    for (uint32_t i = 0; i < nseg; i++) {
        struct efs_pack_ledger_usage u;
        if (seg[i].o.ledger.phase != EFS_PACK_ACTIVE) continue;
        efs_pack_ledger_usage(&seg[i].o.ledger, &u);
        *total += u.total_bytes; *dead += u.dead_bytes; *holed += u.live && u.dead;
    }
}
uint32_t efs_pack_group_anchor(uint32_t group) { return group ? 2 : 1; }
static int efs_kv_lsm_scan_yield(struct efs_kv *kv, const uint8_t *p, uint32_t pl, uint32_t y,
    int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u)
{
    (void)kv; (void)pl; (void)y;
    for (uint32_t i = 0; i < nseg; i++) {
        uint8_t k[EFS_PACK_OBJECT_KEY_BYTES] = {p[0], p[1], p[2]};
        cb(u, k, sizeof(k), (const uint8_t *)&i, sizeof(i));
    }
    return 0;
}
int efs_pack_object_decode(const uint8_t *v, size_t len, struct efs_pack_object *o)
{
    uint32_t i;
    assert(len == sizeof(i)); memcpy(&i, v, sizeof(i)); *o = seg[i].o;
    return EFS_OK;
}
int efs_meta_pack_candidate(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, struct efs_pack_candidate *c)
{
    (void)kv; (void)gen;
    struct file *f = &file[ino - 100];
    if (f->gone) return EFS_ERR_STALE;
    memset(c, 0, sizeof(*c));
    c->ino = ino; c->inode_generation = 1; c->nlink = !f->unlinked; c->ndelta = f->delta; c->base_visible = f->len;
    c->base.coding_profile_id = EFS_META_PROFILE_PACK; c->base.packed = f->ref;
    return EFS_OK;
}
int efs_lease_any(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    (void)kv; (void)gen;
    uint32_t i = (uint32_t)(ino - 100);
    /* Frozen time and unchanged held state: the pass-over filter must prevent
     * revalidating this source until the model advances time. Detect a broken
     * filter on its first repeated refusal, before all 256 batch passes. */
    if (file[i].held) {
        assert(held_checked[i] != clock_ns && "held source revalidated without time advancing");
        held_checked[i] = clock_ns;
    }
    return file[i].held;
}
'''

compact = line('#define PK_SEG_WORK ') + fn('struct pk_file {', '\n};\n') + fn('static int pk_file_cmp(') + r'''
static int pk_read_segment(const struct efs_node *nodes, uint32_t count, const struct efs_pack_object *o,
                           uint8_t *work, struct efs_pack_view *view)
{
    (void)nodes; (void)count;
    struct seg *g = by_id(o->ledger.segment_id);
    reads++;
    if (g->unreadable) return EFS_ERR_IO;
    memcpy(work, g->image, o->ledger.geometry);
    return efs_pack_view_open(work, o->ledger.geometry, view);
}
static void pk_read_failure(const char *k, uint8_t g, uint64_t o, uint64_t gen, int rc)
{ (void)k; (void)g; (void)o; (void)gen; (void)rc; }
static int pk_gi(uint8_t group) { return group ? 1 : 0; }
static uint64_t pk_backoff_until(uint8_t group) { return pk.g[pk_gi(group)].backoff_until_ns; }
struct pk_entry { int unused; };
/* The output segment: admit, publish, release each source record (what the switch apply does). */
static uint32_t pk_segment(uint8_t group, uint64_t term, const struct efs_node *nodes, uint32_t count,
                           struct pk_file *files, uint32_t n, struct pk_entry *done, uint32_t *ndone, uint32_t flags)
{
    (void)group; (void)nodes; (void)count; (void)done; (void)ndone;
    uint64_t ino[EFS_PACK_MAX_RECORDS];
    uint32_t len[EFS_PACK_MAX_RECORDS];
    struct efs_pack_ref refs[EFS_PACK_MAX_RECORDS];
    attempts++;
    if (fail_output) { pk.g[0].backoff_until_ns = clock_ns + 30 * S; return 0; } /* a failed admission */
    for (uint32_t i = 0; i < n; i++) { ino[i] = files[i].c.ino; len[i] = (uint32_t)files[i].c.size; }
    struct seg *g = admit(ino, len, n, flags, (uint32_t)term, refs);
    for (uint32_t i = 0; i < n; i++) {
        struct file *f = &file[ino[i] - 100];
        struct seg *from = by_id(f->ref.segment_id);
        assert(!efs_pack_ledger_publish(&g->o.ledger, &refs[i]));
        assert(!efs_pack_ledger_release(&from->o.ledger, &f->ref));
        int rc = efs_pack_ledger_reclaim_begin(&from->o.ledger);
        assert(rc == EFS_OK || rc == EFS_ERR_BUSY);
        f->ref = refs[i];
    }
    outputs++;
    return n;
}
''' + cut(s, '#define PK_COMPACT_MAX', '/* Fragmentation summary') + fn('static int pk_seg_cmp(') + \
    cut(s, '/* One output segment. Returns', '/* ---- backfill')

abandon = cut(m, '/* Encoded object offsets', 'int efs_pack_chunk_identity') + fn('static void pk_owner(') + r'''
static int cancel_rc, cancels;
static uint64_t cancel_bad; /* a record whose cancel always fails */
static int pk_cancel(uint8_t group, uint64_t id, uint64_t gen)
{
    (void)group; (void)gen;
    cancels++;
    if (cancel_rc || id == cancel_bad) return EFS_ERR_BUSY;
    struct seg *g = by_id(id);
    for (uint32_t i = 0; i < g->o.ledger.count; i++)
        if (g->o.ledger.state[i] == EFS_PACK_PENDING) g->o.ledger.state[i] = EFS_PACK_CANCELLED;
    (void)efs_pack_ledger_reclaim_begin(&g->o.ledger);
    return EFS_OK;
}
''' + line('#define PK_ABANDON_KEYS ') + fn('static void pk_abandon(')

abandon_model = cut(m, 'int efs_pack_object_key', 'int efs_pack_degraded_key') + r'''
int efs_pack_object_get(struct efs_kv *kv, uint32_t group, uint64_t id, uint64_t gen, struct efs_pack_object *o)
{ (void)kv; (void)group; (void)gen; *o = by_id(id)->o; return EFS_OK; }
/* The product's bounded scan: keys from `start` on in key order (ids grow with the array), at most
 * `max`; 1 on a callback or bound stop, with the resume key only for the bound. */
static int efs_kv_lsm_scan_work(struct efs_kv *kv, const uint8_t *p, uint32_t pl, const uint8_t *start,
    uint32_t sl, uint32_t max, int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u,
    uint8_t *resume, uint32_t *rl)
{
    (void)kv; (void)pl; *rl = 0;
    uint32_t seen = 0;
    for (uint32_t i = 0; i < nseg; i++) {
        uint8_t k[EFS_PACK_OBJECT_KEY_BYTES] = {p[0], p[1], p[2]};
        efs_store_be64(k + 3, seg[i].o.ledger.segment_id); efs_store_be64(k + 11, 1);
        uint32_t shared = sl < sizeof(k) ? sl : sizeof(k);
        int c = sl ? memcmp(k, start, shared) : 1;
        if (c < 0 || (!c && sizeof(k) < sl)) continue;
        int stop = cb(u, k, sizeof(k), (const uint8_t *)"", 0);
        if (++seen == max) { memcpy(resume, k, sizeof(k)); *rl = sizeof(k); return 1; }
        if (stop) return 1;
    }
    return 0;
}
'''

main = r'''
static void reset(void)
{
    for (uint32_t i = 0; i < nseg; i++) free(seg[i].image);
    nseg = nfile = reads = outputs = attempts = 0;
    memset(held_checked, 0, sizeof(held_checked));
    fail_output = cancel_rc = 0; cancel_bad = 0;
    free(pk.g[0].stuck); memset(&pk.g[0], 0, sizeof(pk.g[0]));
}
static uint32_t batch(void) { return pk_compact_batch(NULL, 0, 1, NULL, 0, 256, 0); }
/* An admission of two files under this packer's term that stayed pending. */
static struct seg *pending_own(void)
{
    static uint64_t next = 9000;
    uint64_t ino[2] = {next, next + 1}; uint32_t len[2] = {4000, 4000}; struct efs_pack_ref refs[2];
    next += 2;
    struct seg *g = admit(ino, len, 2, 0, 7, refs);
    struct efs_opid me; pk_owner(0, 7, &me);
    memcpy(g->o.ledger.owner.client_uuid, me.client_uuid, sizeof(me.client_uuid));
    return g;
}
static void sweep(void) { pk_abandon((struct efs_kv *)1, 0, 7); }
/* Every live file reads from an ACTIVE segment that holds its record as LIVE. */
static void files_exact(void)
{
    for (uint32_t i = 0; i < nfile; i++) {
        unsigned at;
        if (file[i].gone) continue;
        struct seg *g = by_id(file[i].ref.segment_id);
        assert(g->o.ledger.phase == EFS_PACK_ACTIVE);
        assert(!efs_pack_ledger_slot(&g->o.ledger, &file[i].ref, &at) && g->o.ledger.state[at] == EFS_PACK_LIVE);
    }
}
/* An argument runs that scenario alone (scripts/evidence/pk/before.py). */
#define SCENARIO(n) if (!only || only == (n))
int main(int argc, char **argv)
{
    int only = argc > 1 ? atoi(argv[1]) : 0;
    uint64_t total, dead, t0, d0;
    uint32_t holed;
    pk.compact_idle_ns = 60 * S; pk.compact_cold_ns = 86400 * S; pk.compact_batch_budget_ns = 10 * S;

    SCENARIO(1) {
    reset();
        /* 1. 150 holed segments of open files rank above 20 movable ones. */
        for (int i = 0; i < 150; i++) packed(10, 12000, 1, 0, 1);
        for (int i = 0; i < 20; i++) packed(10, 12000, 5, 0, 0);
        batch();
        totals(&total, &dead, &holed);
        assert(holed == 150 && "movable candidates below the stuck ones are compacted");
        files_exact();
        /* the files close: the passed-over segments wait out their ten idle periods, then move */
        for (uint32_t i = 0; i < nfile; i++) file[i].held = 0;
        uint32_t before = outputs;
        batch();
        assert(outputs == before);
        clock_ns += PK_STUCK_PERIODS * pk.compact_idle_ns + 1;
        batch();
        totals(&total, &dead, &holed);
        assert(!holed && !dead && "a passed-over segment is tried again");
        files_exact();

    }
    SCENARIO(2) {
    reset();
        /* 2. unreadable segments do not keep the others waiting either */
        for (int i = 0; i < 70; i++) packed(10, 12000, 1, 0, 0)->unreadable = 1;
        for (int i = 0; i < 4; i++) packed(10, 12000, 5, 0, 0);
        batch();
        totals(&total, &dead, &holed);
        assert(holed == 70 && pk.st.read_errors == 70);

    }
    SCENARIO(3) {
    reset();
        /* 3. mixed live shares: after every pass neither total nor dead bytes have grown, every
         * source it copied from is freed, and it read no source it did not copy. */
        for (int i = 0; i < 90; i++) packed(10, 12000, 1 + (uint32_t)i % 7, 0, 0);
        totals(&t0, &d0, &holed);
        for (;;) {
            uint32_t passed, r0 = reads, active0 = 0, active1 = 0, had = nseg;
            for (uint32_t i = 0; i < had; i++) active0 += seg[i].o.ledger.phase == EFS_PACK_ACTIVE;
            uint32_t moved = pk_compact(NULL, 0, 1, NULL, 0, &passed);
            for (uint32_t i = 0; i < had; i++) active1 += seg[i].o.ledger.phase == EFS_PACK_ACTIVE;
            if (!moved && !passed) break;
            totals(&total, &dead, &holed);
            assert(total <= t0 && dead <= d0 && "compaction does not add dead bytes");
            assert(reads - r0 == active0 - active1 && "each source read is freed, none read in vain");
            t0 = total; d0 = dead;
        }
        assert(!dead && !holed);
        files_exact();

    }
    SCENARIO(4) {
    reset();
        /* 4. a lone underfilled segment ranks first and fits with nothing: it is not in the way */
        uint64_t small = packed(1, 4000, 0, EFS_PACK_LEDGER_F_COLD, 0)->o.ledger.segment_id;
        {
            uint64_t ino[9]; uint32_t len[9]; struct efs_pack_ref refs[9];
            for (int i = 0; i < 9; i++) { ino[i] = 100 + nfile + i; len[i] = i ? 16000 : 1000; }
            struct seg *big = admit(ino, len, 9, 0, 1, refs);
            for (int i = 0; i < 9; i++) {
                file[nfile] = (struct file){refs[i], len[i], 0, !i};
                assert(!efs_pack_ledger_publish(&big->o.ledger, &refs[i]));
                if (!i) assert(!efs_pack_ledger_release(&big->o.ledger, &refs[i]));
                nfile++;
            }
        }
        batch();
        totals(&total, &dead, &holed);
        assert(!dead && "the holed segment below it is compacted");
        assert(by_id(small)->o.ledger.phase == EFS_PACK_ACTIVE && outputs == 1);

    }
    SCENARIO(5) {
    reset();
        /* 5. a holed segment of open files above a lone underfilled one: nothing is rewritten */
        packed(10, 12000, 1, EFS_PACK_LEDGER_F_COLD, 1); /* ranks first: tiny hole, cold */
        packed(1, 4000, 0, 0, 0);
        batch();
        assert(!outputs && "a lone underfilled segment is not copied into another one");

    }
    SCENARIO(6) {
    reset();
        /* 6. abandon: an admission of this packer's own term that stayed pending is cancelled */
        packed(4, 4000, 0, 0, 0);
        struct seg *own = pending_own(), *old;
        uint64_t ino[2] = {8000, 8001}; uint32_t len[2] = {4000, 4000}; struct efs_pack_ref refs[2];
        old = admit(ino, len, 2, 0, 6, refs);
        sweep();
        assert(own->o.ledger.phase == EFS_PACK_RECLAIMING && "own pending records are abandoned");
        assert(old->o.ledger.phase == EFS_PACK_RECLAIMING);
        assert(pk.st.abandoned == 2 && seg[0].o.ledger.phase == EFS_PACK_ACTIVE);
    }
    SCENARIO(7) {
    reset();
        /* 7. one record that cannot move (open, changed by a delta, unlinked and not yet reaped, gone
         * since the scan) keeps its whole source: nothing of it is copied, the others are compacted */
        struct seg *mixed[4];
        for (int i = 0; i < 4; i++) {
            mixed[i] = packed(10, 12000, 1, EFS_PACK_LEDGER_F_COLD, 0);
            struct file *f = &file[nfile - 5];
            if (i == 0) f->held = 1;
            if (i == 1) f->delta = 1;
            if (i == 2) f->unlinked = 1;
            if (i == 3) f->gone = 1;
        }
        for (int i = 0; i < 20; i++) packed(10, 12000, 5, 0, 0);
        totals(&t0, &d0, &holed);
        batch();
        totals(&total, &dead, &holed);
        for (int i = 0; i < 4; i++) {
            struct efs_pack_ledger_usage u;
            efs_pack_ledger_usage(&mixed[i]->o.ledger, &u);
            assert(u.live == 9 && u.dead == 1 && "a source with a record that cannot move is not copied from");
        }
        assert(holed == 4 && dead < d0 && total < t0 && "the others are compacted and dead bytes fall");
        files_exact();
        /* all four become movable again: they are reclaimed after the pass-over time */
        for (uint32_t i = 0; i < nfile; i++) if (i < 40) file[i].held = file[i].delta = file[i].unlinked = 0;
        file[35].gone = 0;
        clock_ns += PK_STUCK_PERIODS * pk.compact_idle_ns + 1;
        batch();
        totals(&total, &dead, &holed);
        assert(!holed && !dead);
        files_exact();
    }
    SCENARIO(8) {
    reset();
        /* 8. a failed segment write ends the batch, although the pass passed candidates over; the
         * operator's request stays queued; the batch goes on after the backoff */
        for (int i = 0; i < 10; i++) packed(10, 12000, 1, EFS_PACK_LEDGER_F_COLD, 1);
        for (int i = 0; i < 20; i++) packed(10, 12000, 5, 0, 0);
        fail_output = 1;
        pk.g[0].compact_req = 5;
        pk_compact_batch(NULL, 0, 1, NULL, 0, 256, 5);
        assert(attempts == 1 && "no second admission while the group is backed off");
        assert(pk.g[0].compact_req == 5);
        pk_compact_batch(NULL, 0, 1, NULL, 0, 256, 5);
        assert(attempts == 1 && "a batch does not start while the group is backed off");
        /* a pass that passes nothing over and fails keeps the request too */
        clock_ns += 31 * S;
        pk_compact_batch(NULL, 0, 1, NULL, 0, 256, 5);
        assert(attempts == 2 && pk.g[0].compact_req == 5 && "a failed pass is not the end of the work");
        clock_ns += 31 * S;
        fail_output = 0;
        batch();
        totals(&total, &dead, &holed);
        assert(holed == 10);
        files_exact();
    }
    SCENARIO(9) {
    reset();
        /* 9. 70 pending records, more than one sweep's 64: a failed cancel ends the sweep, which
         * counts only what it tried and resumes at that record on the next pass */
        struct seg *p[70];
        for (int i = 0; i < 70; i++) p[i] = pending_own();
        cancel_rc = EFS_ERR_BUSY; cancels = 0;
        uint64_t a0 = pk.st.abandon_actionable;
        sweep();
        assert(cancels == 1 && "a failed cancel ends the sweep");
        assert(pk.st.abandon_actionable - a0 == 1 && "records never tried are not counted");
        cancel_rc = 0;
        sweep();
        assert(p[0]->o.ledger.phase == EFS_PACK_RECLAIMING && p[63]->o.ledger.phase == EFS_PACK_RECLAIMING &&
               "the next sweep resumes at the record that failed");
        sweep();
        for (int i = 0; i < 70; i++) assert(p[i]->o.ledger.phase == EFS_PACK_RECLAIMING);
        /* a record whose cancel always fails is stepped over after two tries */
        reset();
        for (int i = 0; i < 70; i++) p[i] = pending_own();
        cancel_bad = p[2]->o.ledger.segment_id; cancels = 0;
        sweep();
        sweep();
        assert(cancels == 4);
        sweep();
        assert(p[1]->o.ledger.phase == EFS_PACK_RECLAIMING && p[2]->o.ledger.phase == EFS_PACK_ACTIVE);
        assert(p[3]->o.ledger.phase == EFS_PACK_RECLAIMING && p[66]->o.ledger.phase == EFS_PACK_RECLAIMING &&
               "a record that fails twice does not hold back those behind it");
    }
    reset();
    puts("PASS");
    return 0;
}
'''

FLAGS = ['-O2', '-std=gnu11', '-Wall', '-Werror', '-Wno-unused-function', '-D_GNU_SOURCE', '-DBLAKE3_NO_SSE2',
         '-DBLAKE3_NO_SSE41', '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512', '-DBLAKE3_USE_NEON=0',
         '-I' + str(root / 'include'), '-I' + str(root / 'src/common'), '-I' + str(root / 'deps/blake3')]
LIBS = ['src/common/packed_segment.c', 'src/common/pack_ledger.c', 'src/common/checksum.c', 'src/data/erasure.c',
        'deps/blake3/blake3.c', 'deps/blake3/blake3_dispatch.c', 'deps/blake3/blake3_portable.c']


def cc(*args):
    subprocess.check_call([os.environ.get('CC', 'cc'), *FLAGS, *args])


def build(d, compact_src, abandon_src, tag):
    src = head + compact_src + abandon_model + abandon_src.replace('pk.s->id', '1u') + main
    c = os.path.join(d, tag + '.c')
    x = os.path.join(d, tag)
    open(c, 'w').write(src)
    objs = [os.path.join(d, os.path.basename(p) + '.o') for p in LIBS]
    for p, o in zip(LIBS, objs):  # the library sources once for all the binaries
        if not os.path.exists(o):
            cc('-c', '-o', o, str(root / p))
    cc('-o', x, c, *objs, '-lpthread', '-lm')
    return x


# Each mutant takes one part of the behaviour away; the program must then fail.
MUTANTS = [
    ('the scan ignores passed-over segments', 'if (st && st->until > c->now) return 0;', '(void)st;'),
    ('a passed-over segment never expires', 'if (st && st->until > c->now) return 0;', 'if (st) return 0;'),
    ('a batch ends at the first pass that moves nothing', '&passed) && !passed)', '&passed))'),
    ('a source is copied from although a record of it stays',
     'if (nfiles - before == use.live) {', 'if (nfiles > before) {'),
    ('a batch ignores the backoff',
     'if (pk_now_ns() < pk_backoff_until(group)) break;', ''),
    ('a failed pass ends the operator request',
     'if (req && pk_now_ns() >= pk_backoff_until(group))', 'if (req)'),
    ('sources are copied in part',
     'used + use.live * EFS_PACK_RECORD_BYTES + use.live_bytes > EFS_SEGMENT_MAX_SIZE) continue;', '0) continue;'),
    ('worth judged by the top candidate', 'used_segs == 1 && sc.s[last_used].holes', 'used_segs == 1 && sc.s[0].holes'),
    ('a lone underfilled segment is not passed over',
     'if (!worth && used_segs == 1) pass_over[npassed++]', 'if (0) pass_over[npassed++]'),
    ('a failed cancel does not end the sweep', 'break; /* the sweep ends here */', ';'),
    ('untried records are counted', 'STAT_ADD(abandon_actionable, 1);', 'STAT_ADD(abandon_actionable, i ? 0 : n);'),
    ('the next sweep does not resume at the failed record',
     'if (efs_pack_object_key(group, ids[i], gens[i], sc->cursor) == EFS_OK)',
     'if (0 && efs_pack_object_key(group, ids[i], gens[i], sc->cursor) == EFS_OK)'),
    ('a record that fails twice is not stepped over', 'EFS_PACK_OBJECT_KEY_BYTES - !again;', 'EFS_PACK_OBJECT_KEY_BYTES - (again || 1);'),
    ('the sweep spares its own admissions', 'efs_pack_abandon_scan(kv, group, &nobody, sc,',
     '(pk_owner(group, term, &nobody), efs_pack_abandon_scan)(kv, group, &nobody, sc,'),
]

with tempfile.TemporaryDirectory(prefix='efs-pack-progress-') as d:
    subprocess.check_call([build(d, compact, abandon, 't')], stdout=subprocess.DEVNULL, timeout=20)
    for n, (name, old, new) in enumerate(MUTANTS):
        whole = compact + abandon
        assert whole.count(old) == 1, f'mutant "{name}" matches {whole.count(old)} times'
        c2, a2 = compact.replace(old, new), abandon.replace(old, new)
        # a mutant that drops the whole-source capacity check relies on the in-loop stop it replaced
        if name == 'sources are copied in part':
            c2 = c2.replace('            /* The file must still point at exactly this record. */',
                            '            if (used + EFS_PACK_RECORD_BYTES + ref.len > EFS_SEGMENT_MAX_SIZE) break;\n'
                            '            /* The file must still point at exactly this record. */')
            assert c2.count('> EFS_SEGMENT_MAX_SIZE) break;') == 1
        x = build(d, c2, a2, f'm{n}')
        try:
            result = subprocess.run([x], capture_output=True, timeout=20)
            r = result.returncode
        except subprocess.TimeoutExpired:
            r = 'timeout'
        assert r != 0, f'mutant survived: {name}'
        if name == 'the scan ignores passed-over segments':
            assert r != 'timeout', 'the repeated held-source refusal must fail deterministically'
            assert b'held source revalidated without time advancing' in result.stderr, result.stderr
print('pack compaction progress: past unmovable candidates and back to them, sources taken whole or not at all, '
      'dead bytes never grow, lone underfilled segment, backoff ends a batch, own pending admissions abandoned, '
      f'failed cancel resumed and stepped over; {len(MUTANTS)} mutants killed PASS')
