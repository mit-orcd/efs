#!/usr/bin/env python3
"""K151: the packer's candidate selection (pk_select, pk_key_superseded), compiled from src/server/packer.c.

Young keys in front of an eligible one must not hide it, a republished file leaves one key, no
candidate starves across passes, failing files do not pin the cursor, the lag signal does not
depend on where a pass started, and one inode never occupies two slots of a segment. The pass's own ordering (parent sort, the
attempted prefix of key order, the rewind) is compiled from packer.c and driven end to end. Mutants
that must fail: the old first-window-then-filter selection, a cursor that never wraps, no removal of
superseded keys, failed files counted as never attempted, a lag stored only after a pass that read
the index end, no per-inode dedupe, no segment capacity, attempting the parent-sorted first files
and rewinding to the lowest unattempted key (the pin), no chunk bound, a deleted-only chunk that
does not advance the cursor, and keys of the young tail read."""
from pathlib import Path
import os, re, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/server/packer.c').read_text()
a = s.index('/* BEGIN pk_select'); b = s.index('/* END pk_select */')
block = s[a:b]
pre = '\n'.join(re.search(p, s).group(0) for p in (
    r'#define PK_SCAN_MAX [^\n]*', r'#define PK_CHUNK [^\n]*', r'#define PK_SKIP_BUDGET [^\n]*',
    r'#define PK_PROBES [^\n]*', r'struct pk_cur \{[^\n]*\};', r'struct pk_lag \{[^\n]*\};', r'struct pk_entry \{[^\n]*\};'))
d0 = s.index('/* BEGIN pk_dedupe'); d1 = s.index('/* END pk_dedupe */')
dedupe = s[d0:d1]
assert 'nfiles = pk_dedupe(files, nfiles);' in s, 'pk_group must dedupe through pk_dedupe'
assert 'pk_attempt(files, nfiles, maxsegs, tmp, &after)' in s and 'pk_resume_at(files, i, nfiles, after)' in s and 'pk_more(sr.exhausted, sr.end, nfiles, npacked' in s, 'pk_group must plan the pass through pk_attempt and pk_resume_at'
assert 'pk_lag_note(&pk.g[pk_gi(group)].lag' in s and 'pk_resume(&pk.g[pk_gi(group)].cur' in s
assert 'pk_select(&sel, &pk.g[pk_gi(group)].cur' in s, 'pk_group must select through pk_select with the persistent cursor'
assert 'pk_op_superseded' in s and 'efs_pack_epoch_s()' in s
assert 'index read failed or stuck; pass abandoned' in s and 'if (sr.err) {' in s, 'pk_group no longer logs a failed pass'
assert 'if (pk_backlog_known(&sr))' in s and 'pk.g[g].next_ns = pk_next_run(gm' in s and 'pk_chunk_stuck(*n, *end, last) ? -1 : 0' in s, 'pk_group/pk_main/pk_op_chunk no longer use the compiled helpers'
CODE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
typedef uint64_t efs_ino_t;
#define EFS_OK 0
#define EFS_PACK_HEADER_BYTES 16u
#define EFS_HASH_SIZE 16u
#define EFS_PACK_RECORD_BYTES 64u
#define EFS_PACK_MAX_RECORDS 512u
#define EFS_SEGMENT_MAX_SIZE (32u + 8u * (64u + 4096u))   /* room for exactly 8 files of 4 KiB */
''' + pre + '\n' + block + r'''
struct pk_file { struct { efs_ino_t ino, parent; uint64_t size; } c; uint64_t epoch; uint32_t order; };
''' + dedupe + r'''
#define DEAD 0xdeadull
#define MAXK 200000
#define MAXI 400000
struct mfile { uint64_t eligible_at, mtime_epoch; int kind; };       /* kind 1: leased, 2: skipped */
static struct pk_entry idx[MAXK];
static uint32_t nidx;
static struct mfile mf[MAXI];
static uint64_t step;
static uint32_t lower(const struct pk_cur *c)
{
    uint32_t lo = 0, hi = nidx;
    while (lo < hi) { uint32_t m = (lo + hi) / 2; if (pk_entry_cmp_cur(&idx[m], c) < 0) lo = m + 1; else hi = m; }
    return lo;
}
static void add(uint64_t epoch, efs_ino_t ino, uint64_t gen, uint64_t stamp)
{
    struct pk_cur c = {epoch, ino, 1};
    uint32_t i = lower(&c);
    memmove(&idx[i + 1], &idx[i], (nidx - i) * sizeof(idx[0]));
    idx[i] = (struct pk_entry){epoch, ino, gen, stamp};
    nidx++;
}
static void del(const struct pk_entry *e) /* exact value, as UNINDEX */
{
    struct pk_cur c = {e->epoch, e->ino, 1};
    uint32_t i = lower(&c);
    if (i < nidx && idx[i].epoch == e->epoch && idx[i].ino == e->ino && idx[i].gen == e->gen && idx[i].stamp == e->stamp) {
        memmove(&idx[i], &idx[i + 1], (nidx - i - 1) * sizeof(idx[0]));
        nidx--;
    }
}
static int stuck_resume;
static int m_chunk(void *u, const struct pk_cur *from, struct pk_entry *e, uint32_t max, uint32_t *n,
                   struct pk_cur *last, int *end)
{
    (void)u;
    if (stuck_resume) { *n = 0; *end = 0; last->set = 0; return pk_chunk_stuck(*n, *end, last) ? -1 : 0; } /* pk_op_chunk's tail */
    /* As the LSM: up to max merged keys, deleted ones (gen DEAD) counted but not returned, so a
     * chunk can hold no live key at all while the index goes on; *last is where it stopped. */
    uint32_t i = from->set ? lower(from) : 0, c = 0, consumed = 0;
    for (; i < nidx && consumed < max; i++, consumed++) if (idx[i].gen != DEAD) e[c++] = idx[i];
    *n = c; *end = i >= nidx; last->set = 0;
    if (!*end) pk_cur_after(last, idx[i - 1].epoch, idx[i - 1].ino);
    return 0;
}
static int m_verdict(void *u, const struct pk_entry *e, uint32_t slot)
{
    (void)u; (void)slot;
    if (mf[e->ino].kind) return mf[e->ino].kind == 1 ? PK_OPEN : PK_SKIP;
    return mf[e->ino].eligible_at <= step ? PK_KEEP : PK_YOUNG;
}
static int m_probe(void *u, uint64_t epoch, efs_ino_t ino, uint64_t *gen, uint64_t *stamp)
{
    (void)u;
    struct pk_cur c = {epoch, ino, 1};
    uint32_t i = lower(&c);
    if (i >= nidx || idx[i].epoch != epoch || idx[i].ino != ino) return -1;
    *gen = idx[i].gen; *stamp = idx[i].stamp;
    return EFS_OK;
}
static uint64_t maxbytes = UINT64_MAX;       /* what the segments of a pass can hold */
static uint64_t m_weight(void *u, uint32_t slot) { (void)u; (void)slot; return 4096; }
static int m_superseded(void *u, const struct pk_entry *e, uint32_t slot)
{
    (void)u; (void)slot;
    return SUPERSEDED_EXPR;
}
static struct pk_cur cur;
static uint64_t tail = UINT64_MAX;          /* first epoch certainly young */
static struct pk_entry keep[PK_SCAN_MAX], drop[PK_SCAN_MAX];
static uint32_t attempt_cap = UINT32_MAX;   /* files of a pass the segment cap lets it attempt */
static int fail_on;                         /* inodes 100..109 never pack: their read fails every pass */
static int enum_mode;                       /* case (l): the failing files are the bits of failmask */
static uint32_t failmask;
static uint32_t fsize = 4096;
static uint32_t tokcap = UINT32_MAX;        /* files the bucket lets a pass attempt */
static int failing(efs_ino_t ino)
{
    if (enum_mode) return ino >= 1 && ino <= 16 && ((failmask >> (ino - 1)) & 1);
    return fail_on && ino >= 100 && ino < 110;
}
/* One pass as pk_group runs it: select, attempt the first `attempt_cap` kept files (a failing file
 * stays in the index), unindex what was dropped, then resume at the first file never attempted. */
static struct pk_selres pass(uint32_t need, uint32_t *nkeep_out)
{
    struct pk_sel sel = {m_chunk, m_verdict, m_superseded, m_weight, NULL};
    struct pk_selres r;
    uint32_t nk, nd;
    pk_select(&sel, &cur, need, maxbytes, PK_SKIP_BUDGET, tail, keep, &nk, drop, PK_SCAN_MAX / 2, &nd, &r);
    uint32_t a = nk < attempt_cap ? nk : attempt_cap;
    for (uint32_t i = 0; i < a; i++) if (!failing(keep[i].ino)) del(&keep[i]);
    for (uint32_t i = 0; i < nd; i++) del(&drop[i]);
    uint32_t left = a;
    LEFT_EXPR
    if (left < nk) pk_resume(&cur, &keep[left]);
    *nkeep_out = nk;
    return r;
}
static int last_more;
static uint32_t par[MAXI];                  /* parent directory of each file: the segment order's second key */
static uint32_t maxsegs = 1;
/* One pass as pk_group runs it: select, then dedupe, key order, the attempted prefix (parent
 * order), the files that fail stay in the index, and the cursor resumes where pk_group puts it. */
static struct pk_selres pass2(uint32_t need)
{
    struct pk_sel sel = {m_chunk, m_verdict, m_superseded, m_weight, NULL};
    struct pk_selres r;
    static struct pk_file f[PK_SCAN_MAX], tmp[PK_SCAN_MAX];
    uint32_t nk, nd, K, after;
    (void)tmp;
    pk_select(&sel, &cur, need, maxbytes, PK_SKIP_BUDGET, tail, keep, &nk, drop, PK_SCAN_MAX / 2, &nd, &r);
    for (uint32_t x = 0; x < nk; x++)
        f[x] = (struct pk_file){{keep[x].ino, par[keep[x].ino], fsize}, keep[x].epoch, x};
    uint32_t n = pk_dedupe(f, nk);
    qsort(f, n, sizeof(f[0]), pk_order_cmp);
    ATTEMPT_CODE
    uint32_t att = K < tokcap ? K : tokcap, packed = 0;   /* attempted in layout order */
    for (uint32_t x = 0; x < att; x++) if (!failing(f[x].c.ino)) { del(&keep[f[x].order]); packed++; }
    for (uint32_t x = 0; x < nd; x++) del(&drop[x]);
    uint32_t at = pk_resume_at(f, att, K, after);
    if (at != UINT32_MAX) pk_resume(&cur, &keep[at]);
    last_more = pk_more(r.exhausted, r.end, K, packed, at != UINT32_MAX, 1);
    /* the packer waits its interval after a pass whose every attempted file failed, and goes on after
     * one that packed something and stopped on a bound or left files */
    if (K && !packed) assert(!last_more);
    if (packed && (!r.exhausted || at != UINT32_MAX)) assert(last_more);
    if (r.exhausted) assert(r.end);
    /* no never-attempted file is behind the cursor, in the order the pass examined the keys (the
     * cursor sequence; after a wrap it is not key order): those of the prefix are exempt when the pass
     * attempted files and packed none, since every attempted file failed and rewinding in front of
     * them would pin */
    if (at != UINT32_MAX) {
        for (uint32_t x = att; x < K; x++) assert(f[x].order >= at);
        for (uint32_t o = after; o < nk && after != UINT32_MAX; o++) assert(o >= at);
    }
    return r;
}
static uint32_t keys_of(efs_ino_t ino)
{
    uint32_t n = 0;
    for (uint32_t i = 0; i < nidx; i++) n += idx[i].ino == ino;
    return n;
}
static int sel;
static int want(char c) { return !sel || sel == c; }
int main(int argc, char **argv)
{
    sel = argc > 1 ? argv[1][0] : 0;
    (void)m_probe; (void)pk_key_superseded; (void)pk_attempt;
    /* (a) 3 windows of young keys in front of one old eligible key, same epoch, higher inode */
    if (want('a')) {
        uint32_t N = 3 * PK_SCAN_MAX;
        for (uint32_t i = 1; i <= N; i++) { mf[i].eligible_at = 1000; add(5, i, 1, 1); }
        mf[N + 1].eligible_at = 0; add(5, N + 1, 1, 1);
        uint32_t nk;
        struct pk_selres r = pass(1, &nk);
        assert(nk == 1 && keep[0].ino == N + 1);
        assert(r.examined <= PK_SKIP_BUDGET && r.young == N);
        nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (b) a file republished M times keeps one key; other files and unrelated generations keep theirs */
    if (want('b')) {
        step = 0;
        for (uint64_t e = 1; e <= 100; e++) add(e, 1, 7, e * 10);
        mf[1].eligible_at = 1000; mf[1].mtime_epoch = 100;
        add(1, 2, 1, 5); add(2, 2, 2, 9);                   /* a new generation: not superseded */
        mf[2].eligible_at = 1000; mf[2].mtime_epoch = 2;
        mf[70].eligible_at = 1000; mf[70].mtime_epoch = 6; add(5, 70, 3, 7); add(6, 70, 3, 0); /* newest key overwritten by a backfill: stamp 0 */
        for (uint32_t i = 10; i < 60; i++) { mf[i].eligible_at = 1000; mf[i].mtime_epoch = 3; add(3, i, 1, 1); }
        uint32_t nk;
        for (int p = 0; p < 4; p++) pass(64, &nk);
        assert(keys_of(1) == 1);
        for (uint32_t i = 0; i < nidx; i++) if (idx[i].ino == 1) assert(idx[i].epoch == 100);
        assert(keys_of(70) == 1);
        for (uint32_t i = 0; i < nidx; i++) if (idx[i].ino == 70) assert(idx[i].epoch == 6);
        assert(keys_of(2) == 2);
        for (uint32_t i = 10; i < 60; i++) assert(keys_of(i) == 1);
        nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (c) steady arrivals, the index much larger than one pass reads: no file waits long once eligible */
    if (want('c')) {
        enum { ARR = 3000, AGE = 20, STEPS = 120, NEED = 4096 };
        uint32_t next = 1, worst = 0;
        static uint64_t kept_at[MAXI];
        for (step = 0; step < STEPS; step++) {
            for (uint32_t k = 0; k < ARR; k++, next++) { mf[next].eligible_at = step + AGE; add(step, next, 1, 1); }
            uint32_t nk;
            pass(NEED, &nk);
            for (uint32_t i = 0; i < nk; i++) kept_at[keep[i].ino] = step + 1;
        }
        for (uint32_t i = 1; i < next; i++) {
            if (mf[i].eligible_at + 8 >= STEPS) continue;     /* not yet due to have been served */
            assert(kept_at[i]);
            uint64_t w = kept_at[i] - 1 - mf[i].eligible_at;
            if (w > worst) worst = (uint32_t)w;
        }
        assert(worst <= 6);
        printf("max wait %u passes\n", worst);
    }
    /* (d) the lag does not depend on where a pass started: passes that never reach the index end
     * still report the wait of what they kept, and it falls to 0 two complete wraps after the
     * last eligible file */
    if (want('d')) {
        struct pk_lag l = {0, 0};
        assert(pk_lag_note(&l, 5, 0) == 5);                 /* mid-index pass */
        assert(pk_lag_note(&l, 7, 0) == 7);
        assert(pk_lag_note(&l, 0, 0) == 7);                 /* a pass with nothing eligible: not lowered */
        assert(pk_lag_note(&l, 0, 1) == 7);                 /* a wrap completes */
        assert(pk_lag_note(&l, 0, 1) == 7);                 /* the last complete wrap still counts */
        assert(pk_lag_note(&l, 0, 1) == 0);                 /* two wraps without a wait */
    }
    /* (e) files whose pack fails every pass do not pin the cursor: more failing keys than a pass
     * wants, then 200 others behind them, all served; and a key in front (young at first) too */
    if (want('e')) {
        step = 0; nidx = 0; cur = (struct pk_cur){0, 0, 0}; fail_on = 1;
        mf[50].eligible_at = 3; add(5, 50, 1, 1);
        for (uint32_t i = 100; i < 110; i++) { mf[i].eligible_at = 0; add(5, i, 1, 1); }
        for (uint32_t i = 110; i < 310; i++) { mf[i].eligible_at = 0; add(5, i, 1, 1); }
        uint32_t nk, p = 0;
        for (; p < 80 && (keys_of(50) || nidx > 10); p++) { step = p; pass(8, &nk); }
        assert(keys_of(50) == 0);                           /* the front key, eligible from pass 3, was served */
        assert(nidx == 10);                                 /* only the failing ten remain */
        fail_on = 0; nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (f) files the segment cap did not let a pass attempt are first in the next one */
    if (want('f')) {
        step = 100; attempt_cap = 3;
        for (uint32_t i = 1; i <= 40; i++) { mf[i].eligible_at = 0; add(7, i, 1, 1); }
        uint32_t nk;
        pass(8, &nk);
        assert(nk == 8 && keep[0].ino == 1);
        efs_ino_t third = keep[3].ino;
        pass(8, &nk);
        assert(keep[0].ino == third);
        attempt_cap = UINT32_MAX; nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (h) a pass keeps no more than its segments can hold: 6,000 eligible keys and room for 100
     * files: it stops after the hundredth and has examined no more than that */
    if (want('h')) {
        step = 100; nidx = 0; cur = (struct pk_cur){0, 0, 0};
        for (uint32_t i = 1; i <= 6000; i++) { mf[i].eligible_at = 0; add(7, i, 1, 1); }
        maxbytes = 100 * 4096;
        uint32_t nk;
        struct pk_selres r = pass(4096, &nk);
        assert(nk == 100 && r.examined == 100);
        maxbytes = UINT64_MAX; nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (g) one entry per inode, its oldest key */
    if (want('g')) {
        struct pk_file f[4] = {{{5}, 2}, {{3}, 9}, {{5}, 1}, {{3}, 9}};
        uint32_t n = pk_dedupe(f, 4);
        assert(n == 2 && f[0].c.ino == 3 && f[1].c.ino == 5 && f[1].epoch == 1);
    }
    /* (i) the pass's own ordering: 200 eligible keys, ten that never pack, room for 8 files in a
     * pass; the lowest key sorts last by parent, so attempting the parent-sorted first files and
     * rewinding to the lowest unattempted key goes back to the same keys every pass */
    if (want('i')) {
        step = 100; nidx = 0; cur = (struct pk_cur){0, 0, 0}; fail_on = 1; maxbytes = EFS_SEGMENT_MAX_SIZE - 32u;
        for (uint32_t i = 100; i < 300; i++) { mf[i].eligible_at = 0; par[i] = i == 100 ? 99 : i < 110 ? 0 : 50; add(5, i, 1, 1); }
        int p = 0;
        for (; p < 200 && nidx > 10; p++) pass2(64);
        assert(nidx == 10 && p < 100);                       /* only the failing ten remain, served in under 100 passes */
        fail_on = 0; maxbytes = UINT64_MAX; nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (j) a chunk of deleted keys only goes on from where it stopped, and the chunks one pass reads
     * are bounded */
    if (want('j')) {
        step = 100; nidx = 0; cur = (struct pk_cur){0, 0, 0};
        for (uint32_t i = 1; i <= 5 * PK_CHUNK; i++) add(5, i, DEAD, 0);
        mf[9000].eligible_at = 0; add(5, 9000, 1, 1);
        uint32_t nk;
        pass(1, &nk);
        assert(nk == 1 && keep[0].ino == 9000);
        nidx = 0; cur = (struct pk_cur){0, 0, 0};
        for (uint32_t i = 1; i <= 20 * PK_CHUNK; i++) add(5, i, DEAD, 0);
        mf[30000].eligible_at = 0; add(5, 30000, 1, 1);
        struct pk_selres r = pass(1, &nk);
        assert(nk == 0 && !r.end && r.chunks == PK_SKIP_BUDGET / PK_CHUNK);
        pass(1, &nk);
        assert(nk == 1 && keep[0].ino == 30000);
        nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (k) keys of the young tail are not read: the index ends at the first epoch >= tail */
    if (want('k')) {
        step = 100; nidx = 0; cur = (struct pk_cur){0, 0, 0};
        for (uint32_t e = 1; e <= 9; e++)
            for (uint32_t j = 0; j < 10; j++) { mf[e * 100 + j].eligible_at = e >= 6 ? 1000 : 0; add(e, e * 100 + j, 1, 1); }
        tail = 6;
        uint32_t nk;
        struct pk_selres r = pass(1000, &nk);
        assert(nk == 50 && r.examined == 50 && r.young == 0 && r.end && r.tail && !cur.set);
        tail = UINT64_MAX; nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (l) every small case: 5 files in one epoch, parents from {0,1,2}, any subset that never
     * packs, a pass that wants 5 and has room for 8 or 4, a bucket that lets it attempt all or 2:
     * every healthy file packs within 18 passes (all attempted) and no never-attempted file is left behind the cursor */
    if (want('l')) {
        enum { N = 5, P = 18 };
        enum_mode = 1; step = 100;
        for (uint32_t pm = 0; pm < 243; pm++)
            for (uint32_t fm = 0; fm < (1u << N); fm++)
                for (int big = 0; big < 2; big++)
                    for (int small = 0; small < 2; small++) {
                        nidx = 0; cur = (struct pk_cur){0, 0, 0};
                        failmask = fm; fsize = big ? 8192 : 4096; tokcap = small ? 2 : UINT32_MAX;
                        uint32_t d = pm, nfail = 0;
                        for (uint32_t i = 1; i <= N; i++, d /= 3) { par[i] = d % 3; mf[i].eligible_at = 0; add(5, i, 1, 1); nfail += (fm >> (i - 1)) & 1; }
                        for (int p = 0; p < P && nidx > nfail; p++) pass2(5);
                        if (!small) assert(nidx == nfail);   /* a bucket cutting inside the prefix cannot happen (need <= tokens); there only the cursor invariant is checked */
                    }
        enum_mode = 0; fsize = 4096; tokcap = UINT32_MAX; failmask = 0; nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (m) a pass that wraps and then stops on its need still read the index end (lag, backlog) but
     * did not exhaust it: the packer goes straight on */
    if (want('m')) {
        step = 100; nidx = 0; cur = (struct pk_cur){0, 0, 0}; enum_mode = 0;
        for (uint32_t i = 1; i <= 20; i++) { mf[i].eligible_at = 0; add(5, i, 1, 1); }
        cur = (struct pk_cur){5, 19, 1};
        uint32_t nk;
        struct pk_selres r = pass(5, &nk);
        assert(nk == 5 && r.end && !r.exhausted);
        nidx = 0; cur = (struct pk_cur){0, 0, 0};
        for (uint32_t i = 1; i <= 3; i++) { mf[i].eligible_at = 0; add(5, i, 1, 1); }
        r = pass(5, &nk);
        assert(nk == 3 && r.end && r.exhausted);              /* nothing left to read */
        nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (n) the packer waits its interval once per lap that packs nothing: rings of young, leased and
     * skipped keys much larger than one pass's bounds, and a run of deleted keys, never run more than
     * a lap's passes back to back, and every lap ends in a wait */
    if (want('n')) {
        enum { PASSES = 40 };
        step = 100;
        for (int kind = 0; kind < 4; kind++)
            for (uint32_t mult = 2; mult <= 5; mult += 3) {
                nidx = 0; cur = (struct pk_cur){0, 0, 0};
                uint32_t nkeys = mult * PK_SKIP_BUDGET;
                for (uint32_t i = 1; i <= nkeys; i++) { mf[i].eligible_at = 1000; mf[i].kind = kind == 2 ? 1 : kind == 3 ? 2 : 0; add(5, i, 1, 1); }
                if (kind == 1) { nidx = 0; for (uint32_t i = 1; i <= 2 * nkeys; i++) add(5, i, DEAD, 0); for (uint32_t i = 1; i <= 10; i++) { mf[2 * nkeys + i].eligible_at = 1000; add(5, 2 * nkeys + i, 1, 1); } }
                uint32_t run = 0, maxrun = 0, sleeps = 0;
                for (int p = 0; p < PASSES; p++) {
                    pass2(64);
                    if (last_more) { if (++run > maxrun) maxrun = run; } else { run = 0; sleeps++; }
                }
                /* a lap takes keys / budget (or chunk bound) passes plus the one that reads the end */
                uint32_t keys = kind == 1 ? 2 * nkeys + 10 : nkeys, lap = (keys + PK_SKIP_BUDGET - 1) / PK_SKIP_BUDGET + 1;
                assert(maxrun <= lap && sleeps >= PASSES / (lap + 1) - 1);
                for (uint32_t i = 1; i <= 2 * nkeys + 10; i++) mf[i].kind = 0;
            }
        nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (o) the backlog is taken from a pass only when it read the index from its start to its real end
     * (a tail stop or a pass begun mid-index leaves it to the periodic count); a chunk that read nothing,
     * did not reach the end and gave no key to go on from fails closed (it would be read again forever) */
    if (want('o')) {
        struct pk_selres b = {0};
        b.from_start = 1; b.end = 1;
        assert(pk_backlog_known(&b));
        b.tail = 1; assert(!pk_backlog_known(&b));
        b.tail = 0; b.from_start = 0; assert(!pk_backlog_known(&b));
        b.from_start = 1; b.end = 0; assert(!pk_backlog_known(&b));
        /* through the real select: a young tail stops the pass at the tail, a full index does not */
        step = 0;
        for (uint64_t e = 1; e <= 8; e++) for (uint32_t i = 1; i <= 5; i++) { uint32_t ino = (uint32_t)e * 10 + i; mf[ino].eligible_at = 1000; add(e, ino, 1, 1); }
        tail = 6;
        uint32_t nk;
        struct pk_selres r = pass(1, &nk);
        assert(r.from_start && r.end && r.tail && !pk_backlog_known(&r));
        nidx = 0; cur = (struct pk_cur){0, 0, 0}; tail = UINT64_MAX;
        for (uint32_t i = 1; i <= 5; i++) { mf[i].eligible_at = 1000; add(1, i, 1, 1); }
        r = pass(64, &nk);
        assert(r.from_start && r.end && !r.tail && pk_backlog_known(&r));
        struct pk_cur set = {1, 1, 1}, unset = {0, 0, 0};
        assert(pk_chunk_stuck(0, 0, &unset));
        assert(!pk_chunk_stuck(0, 1, &unset) && !pk_chunk_stuck(0, 0, &set) && !pk_chunk_stuck(3, 0, &unset));
        /* a stuck chunk: the pass ends in err with nothing kept and the cursor as it was, and the caller
         * (pk_group: err -> log, more=0) waits one interval instead of reading it again at once */
        for (uint32_t i = 1; i <= 5; i++) { mf[i].eligible_at = 1000; add(1, i, 1, 1); }
        cur = (struct pk_cur){1, 2, 1};
        stuck_resume = 1;
        r = pass(64, &nk);
        stuck_resume = 0;
        assert(r.err && nk == 0 && cur.epoch == 1 && cur.ino == 2);
        assert(pk_next_run(0, 7, 1000) == 1007);
        nidx = 0; cur = (struct pk_cur){0, 0, 0};
    }
    /* (p) the two groups' loop (pk_main): a group whose pass says no more waits its interval, however many
     * passes the other group runs back to back; the clock is simulated, 1 s interval, 10 ms per pass */
    if (want('p')) {
        const uint64_t INTERVAL = 1000000000ull, STEP = 10000000ull;
        uint64_t next[2] = {0, 0}, now = 0;
        uint32_t scans[2] = {0, 0};
        for (int it = 0; it < 1000; it++, now += STEP) {      /* 10 s */
            for (int g = 0; g < 2; g++) {
                if (now < next[g]) continue;
                scans[g]++;
                int more = g == 1;                              /* group 1 always has more, group 0 never */
                next[g] = pk_next_run(more, now, INTERVAL);
            }
        }
        assert(scans[1] == 1000);
        assert(scans[0] <= 11);                                 /* once per interval, not once per pass of group 1 */
        assert(pk_next_run(1, 5, INTERVAL) == 0 && pk_next_run(0, 5, INTERVAL) == 5 + INTERVAL);
    }
    puts("pack select PASS");
    return 0;
}
'''
def run(code, expect_ok, label, only=''):
    with tempfile.TemporaryDirectory(prefix='efs-pack-select-') as d:
        c = os.path.join(d, 't.c'); x = os.path.join(d, 't'); open(c, 'w').write(code)
        subprocess.check_call([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Werror', '-O1', '-o', x, c])
        r = subprocess.run([x] + ([only] if only else []), capture_output=True, text=True)
    assert (r.returncode == 0) == expect_ok, f'{label}: rc={r.returncode} {r.stdout}{r.stderr}'
    if expect_ok: print(r.stdout.strip())
LEFT_REAL = ''
ATTEMPT_REAL = 'K = pk_attempt(f, n, maxsegs, tmp, &after);'
real_helper = r"""
static uint32_t pin_segcount(const struct pk_file *f, uint32_t n) {
    uint32_t segs=0,i=0;
    while(i<n) { uint32_t j=i,used=EFS_PACK_HEADER_BYTES+EFS_HASH_SIZE;
        while(j<n && j-i<EFS_PACK_MAX_RECORDS && used+EFS_PACK_RECORD_BYTES+f[j].c.size<=EFS_SEGMENT_MAX_SIZE) {used+=EFS_PACK_RECORD_BYTES+f[j].c.size;j++;}
        i=j>i?j:i+1;segs++;
    } return segs;
}
"""
ATTEMPT_PIN = ('qsort(f, n, sizeof(f[0]), pk_file_cmp); K = n; while (K && pin_segcount(f, K) > maxsegs) K--; '
               'after = UINT32_MAX; for (uint32_t x = K; x < n; x++) if (f[x].order < after) after = f[x].order;')
real = CODE.replace('SUPERSEDED_EXPR', 'pk_key_superseded(m_probe, NULL, e, mf[e->ino].mtime_epoch)').replace('LEFT_EXPR', LEFT_REAL).replace('ATTEMPT_CODE', ATTEMPT_REAL)
run(real, True, 'real')
from concurrent.futures import ThreadPoolExecutor
pool = ThreadPoolExecutor(max_workers=os.cpu_count() or 4)
futs = []
def run_mutant(code, label, only):
    futs.append(pool.submit(run, code, False, label, only))
def mutant(old, new, label, only, code=real):
    assert old in code, label
    run_mutant(code.replace(old, new), label, only)
# 1: the old selection, the first PK_SCAN_MAX keys and then the filter
mutant('PK_SKIP_BUDGET, tail, keep', 'PK_SCAN_MAX, tail, keep', 'first-window selection', 'a')
# 2: the cursor never goes back to the front, so keys behind it are never read again
assert 'cur->set = 0;\n            r->end = 1;' in block
mutant('cur->set = 0;\n            r->end = 1;', 'r->end = 1;', 'no cursor wrap', 'c')
# 3: superseded keys are never removed
run_mutant(CODE.replace('SUPERSEDED_EXPR', '0').replace('LEFT_EXPR', LEFT_REAL).replace('ATTEMPT_CODE', ATTEMPT_REAL), 'no superseded removal', 'b')
# 3b: a backfilled (stamp 0) newest key is not taken as the successor
mutant('(stamp > e->stamp || !stamp)', 'stamp > e->stamp', 'stamp-0 successor ignored', 'b')
# 4: a file whose pack failed counts as never attempted, so the cursor goes back to it every pass
run_mutant(CODE.replace('SUPERSEDED_EXPR', 'pk_key_superseded(m_probe, NULL, e, mf[e->ino].mtime_epoch)').replace(
    'LEFT_EXPR', 'for (uint32_t i = 0; i < a; i++) if (failing(keep[i].ino)) { left = i; break; }').replace('ATTEMPT_CODE', ATTEMPT_REAL), 'failed files rewound to', 'e')
# 5: the lag is only reported by a pass that read the index end
mutant('uint64_t v = l->wrap > l->prev ? l->wrap : l->prev;', 'uint64_t v = end ? (l->wrap > l->prev ? l->wrap : l->prev) : 0;', 'lag only at a wrap', 'd')
# 6: no per-inode dedupe
mutant('    return u;', '    return n;', 'no dedupe', 'g')
# 7: the pass keeps files beyond what its segments can hold
mutant('if (*nkeep >= need || bytes >= maxbytes ||', 'if (*nkeep >= need ||', 'no segment capacity (loop exit)', 'h',
       real.replace('bytes < maxbytes && r->examined', 'r->examined').replace('uint64_t bytes = 0;', 'uint64_t bytes = 0; (void)bytes;'))
# 8: the pass attempts the parent-sorted first files and goes back to the lowest unattempted key
run_mutant(real.replace(ATTEMPT_REAL, ATTEMPT_PIN).replace('static struct pk_selres pass2(', real_helper + '\nstatic struct pk_selres pass2('), 'parent-sorted attempt with min-order rewind', 'i')
# 9: no bound on the chunks one pass reads
mutant(' && r->chunks < budget / PK_CHUNK', '', 'no chunk bound', 'j')
# 10: a chunk of deleted keys does not advance the cursor
mutant('*cur = last;', '(void)last;', 'deleted-only chunk does not advance', 'j')
# 11: the young tail is read
mutant('if (e->epoch >= tail) { end = 1; r->tail = 1; break; }', '', 'young tail read', 'k')
# 12: the tail stop is not reported, so the backlog would count a part of the index as all of it
mutant('end = 1; r->tail = 1; break;', 'end = 1; break;', 'tail stop not reported', 'k')
# 13: the cursor resumes at the first unattempted file of the layout, not the lowest key among them
mutant('for (uint32_t x = i; x < n; x++) if (files[x].order < after) after = files[x].order;',
       'if (i < n) after = files[i].order;', 'resume without the minimum', 'l')
# 14: the pass goes on after attempting files and packing none (the packer would spin on failing files)
mutant('return (!exhausted || resumed) && (packed || !nattempted) && (packed || !end) && tokens_ok;',
       'return (!exhausted || resumed) && (!end || packed) && tokens_ok;', 'more after an all-failed pass', 'l')
# 15: exhausted is set wherever the index end is read, also by a pass that wrapped and stopped on its need
mutant('r->end = 1;\n            if (!start.set || wrapped) { r->exhausted = 1; return; }',
       'r->end = r->exhausted = 1;\n            if (!start.set || wrapped) { return; }', 'exhausted = end', 'm')
# 16: a lap that packed nothing and read the index end goes on at once (a ring larger than one pass spins)
mutant('&& (packed || !end) && tokens_ok;', '&& tokens_ok;', 'no wait after an empty lap', 'n')
# 17: a tail stop is taken as the real end for the backlog
mutant('return r->from_start && r->end && !r->tail;', 'return r->from_start && r->end;', 'backlog from a tail stop', 'o')
# 18: a pass begun mid-index counts as the whole index
mutant('return r->from_start && r->end && !r->tail;', 'return r->end && !r->tail;', 'backlog from a mid-index pass', 'o')
# 19: a chunk that cannot advance the cursor is read again (a spin)
mutant('return !n && !end && !last->set;', 'return 0;', 'stuck chunk allowed', 'o')
# 20: a group whose lap ended runs again at once (the other group's passes re-scan it)
mutant('return more ? 0 : now + interval_ns;', 'return 0;', 'no per-group wait', 'p')
for f in futs: f.result()   # each mutant run asserts that the test fails on it
print('pack select: eligible key behind many young keys, republish leaves one key, no starvation, failing files do not pin the cursor (pass ordering compiled from packer.c), deleted-only chunks, chunk bound, young tail not read, lag independent of the start, one entry per inode; 21 mutants killed PASS')
