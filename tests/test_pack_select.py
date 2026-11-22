#!/usr/bin/env python3
"""K151: the packer's candidate selection (pk_select, pk_key_superseded), compiled from src/server/packer.c.

Young keys in front of an eligible one must not hide it, a republished file leaves one key, no
candidate starves across passes, failing files do not pin the cursor, the lag signal does not
depend on where a pass started, and one inode never occupies two slots of a segment. Mutants that
must fail: the old first-window-then-filter selection, a cursor that never wraps, no removal of
superseded keys, failed files counted as never attempted, a lag stored only after a pass that read
the index end, and no per-inode dedupe."""
from pathlib import Path
import os, re, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/server/packer.c').read_text()
a = s.index('/* BEGIN pk_select'); b = s.index('/* END pk_select */')
block = s[a:b]
pre = '\n'.join(re.search(p, s).group(0) for p in (
    r'#define PK_SCAN_MAX [^\n]*', r'#define PK_CHUNK [^\n]*', r'#define PK_SKIP_BUDGET [^\n]*',
    r'#define PK_PROBES [^\n]*', r'struct pk_cur \{[^\n]*\};', r'struct pk_lag \{[^\n]*\};', r'struct pk_entry \{[^\n]*\};'))
d0 = s.index('static int pk_file_ino_cmp'); d1 = s.index('/* END pk_dedupe */')
dedupe = s[d0:d1]
assert 'nfiles = pk_dedupe(files, nfiles);' in s, 'pk_group must dedupe through pk_dedupe'
assert 'pk_lag_note(&pk.g[pk_gi(group)].lag' in s and 'pk_resume(&pk.g[pk_gi(group)].cur' in s
assert 'pk_select(&sel, &pk.g[pk_gi(group)].cur' in s, 'pk_group must select through pk_select with the persistent cursor'
assert 'pk_op_superseded' in s and 'efs_pack_epoch_s()' in s
CODE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
typedef uint64_t efs_ino_t;
#define EFS_OK 0
''' + pre + '\n' + block + r'''
struct pk_file { struct { efs_ino_t ino; } c; uint64_t epoch; };
''' + dedupe + r'''
#define MAXK 200000
#define MAXI 400000
struct mfile { uint64_t eligible_at, mtime_epoch; };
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
static int m_chunk(void *u, const struct pk_cur *from, struct pk_entry *e, uint32_t max, uint32_t *n,
                   struct pk_cur *last, int *end)
{
    (void)u;
    uint32_t i = from->set ? lower(from) : 0, c = 0;
    for (; i < nidx && c < max; i++) e[c++] = idx[i];
    *n = c; *end = i >= nidx; last->set = 0;
    return 0;
}
static int m_verdict(void *u, const struct pk_entry *e, uint32_t slot)
{
    (void)u; (void)slot;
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
static struct pk_entry keep[PK_SCAN_MAX], drop[PK_SCAN_MAX];
static uint32_t attempt_cap = UINT32_MAX;   /* files of a pass the segment cap lets it attempt */
static int fail_on;                         /* inodes 100..109 never pack: their read fails every pass */
static int failing(efs_ino_t ino) { return fail_on && ino >= 100 && ino < 110; }
/* One pass as pk_group runs it: select, attempt the first `attempt_cap` kept files (a failing file
 * stays in the index), unindex what was dropped, then resume at the first file never attempted. */
static struct pk_selres pass(uint32_t need, uint32_t *nkeep_out)
{
    struct pk_sel sel = {m_chunk, m_verdict, m_superseded, m_weight, NULL};
    struct pk_selres r;
    uint32_t nk, nd;
    pk_select(&sel, &cur, need, maxbytes, PK_SKIP_BUDGET, keep, &nk, drop, PK_SCAN_MAX / 2, &nd, &r);
    uint32_t a = nk < attempt_cap ? nk : attempt_cap;
    for (uint32_t i = 0; i < a; i++) if (!failing(keep[i].ino)) del(&keep[i]);
    for (uint32_t i = 0; i < nd; i++) del(&drop[i]);
    uint32_t left = a;
    LEFT_EXPR
    if (left < nk) pk_resume(&cur, &keep[left]);
    *nkeep_out = nk;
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
    (void)m_probe; (void)pk_key_superseded;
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
        for (uint32_t i = 10; i < 60; i++) { mf[i].eligible_at = 1000; mf[i].mtime_epoch = 3; add(3, i, 1, 1); }
        uint32_t nk;
        for (int p = 0; p < 4; p++) pass(64, &nk);
        assert(keys_of(1) == 1);
        for (uint32_t i = 0; i < nidx; i++) if (idx[i].ino == 1) assert(idx[i].epoch == 100);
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
real = CODE.replace('SUPERSEDED_EXPR', 'pk_key_superseded(m_probe, NULL, e, mf[e->ino].mtime_epoch)').replace('LEFT_EXPR', LEFT_REAL)
run(real, True, 'real')
def mutant(old, new, label, only, code=real):
    assert old in code, label
    run(code.replace(old, new), False, label, only)
# 1: the old selection, the first PK_SCAN_MAX keys and then the filter
mutant('PK_SKIP_BUDGET, keep', 'PK_SCAN_MAX, keep', 'first-window selection', 'a')
# 2: the cursor never goes back to the front, so keys behind it are never read again
assert 'cur->set = 0;\n            r->end = 1;' in block
mutant('cur->set = 0;\n            r->end = 1;', 'r->end = 1;', 'no cursor wrap', 'c')
# 3: superseded keys are never removed
run(CODE.replace('SUPERSEDED_EXPR', '0').replace('LEFT_EXPR', LEFT_REAL), False, 'no superseded removal', 'b')
# 4: a file whose pack failed counts as never attempted, so the cursor goes back to it every pass
run(CODE.replace('SUPERSEDED_EXPR', 'pk_key_superseded(m_probe, NULL, e, mf[e->ino].mtime_epoch)').replace(
    'LEFT_EXPR', 'for (uint32_t i = 0; i < a; i++) if (failing(keep[i].ino)) { left = i; break; }'), False, 'failed files rewound to', 'e')
# 5: the lag is only reported by a pass that read the index end
mutant('uint64_t v = l->wrap > l->prev ? l->wrap : l->prev;', 'uint64_t v = end ? (l->wrap > l->prev ? l->wrap : l->prev) : 0;', 'lag only at a wrap', 'd')
# 6: no per-inode dedupe
mutant('    return u;', '    return n;', 'no dedupe', 'g')
# 7: the pass keeps files beyond what its segments can hold
mutant('if (*nkeep >= need || bytes >= maxbytes ||', 'if (*nkeep >= need ||', 'no segment capacity (loop exit)', 'h',
       real.replace('bytes < maxbytes && r->examined', 'r->examined').replace('uint64_t bytes = 0;', 'uint64_t bytes = 0; (void)bytes;'))
print('pack select: eligible key behind many young keys, republish leaves one key, no starvation, failing files do not pin the cursor, lag independent of the start, one entry per inode; 7 mutants killed PASS')
