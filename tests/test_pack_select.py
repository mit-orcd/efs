#!/usr/bin/env python3
"""K151: the packer's candidate selection (pk_select, pk_key_superseded), compiled from src/server/packer.c.

Young keys in front of an eligible one must not hide it, a republished file leaves one key, and no
candidate starves across passes. Three mutants must fail: the old first-window-then-filter
selection, a selection that never wraps its cursor, and no removal of superseded keys."""
from pathlib import Path
import os, re, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/server/packer.c').read_text()
a = s.index('/* BEGIN pk_select'); b = s.index('/* END pk_select */')
block = s[a:b]
pre = '\n'.join(re.search(p, s).group(0) for p in (
    r'#define PK_SCAN_MAX [^\n]*', r'#define PK_CHUNK [^\n]*', r'#define PK_SKIP_BUDGET [^\n]*',
    r'#define PK_PROBES [^\n]*', r'struct pk_cur \{[^\n]*\};', r'struct pk_entry \{[^\n]*\};'))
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
static int m_superseded(void *u, const struct pk_entry *e, uint32_t slot)
{
    (void)u; (void)slot;
    return SUPERSEDED_EXPR;
}
static struct pk_cur cur;
static struct pk_entry keep[PK_SCAN_MAX], drop[PK_SCAN_MAX];
/* One pass as pk_group runs it: select, then apply what it kept (packed) and dropped (unindexed). */
static struct pk_selres pass(uint32_t need, uint32_t *nkeep_out)
{
    struct pk_sel sel = {m_chunk, m_verdict, m_superseded, NULL};
    struct pk_selres r;
    uint32_t nk, nd;
    pk_select(&sel, &cur, need, PK_SKIP_BUDGET, keep, &nk, drop, PK_SCAN_MAX / 2, &nd, &r);
    for (uint32_t i = 0; i < nk; i++) del(&keep[i]);
    for (uint32_t i = 0; i < nd; i++) del(&drop[i]);
    *nkeep_out = nk;
    return r;
}
static uint32_t keys_of(efs_ino_t ino)
{
    uint32_t n = 0;
    for (uint32_t i = 0; i < nidx; i++) n += idx[i].ino == ino;
    return n;
}
int main(void)
{
    (void)m_probe; (void)pk_key_superseded;
    /* (a) 3 windows of young keys in front of one old eligible key, same epoch, higher inode */
    {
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
    {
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
    {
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
    puts("pack select PASS");
    return 0;
}
'''
def run(code, expect_ok, label, quiet=False):
    with tempfile.TemporaryDirectory(prefix='efs-pack-select-') as d:
        c = os.path.join(d, 't.c'); x = os.path.join(d, 't'); open(c, 'w').write(code)
        subprocess.check_call([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Werror', '-O1', '-o', x, c])
        r = subprocess.run([x], capture_output=True, text=True)
    assert (r.returncode == 0) == expect_ok, f'{label}: rc={r.returncode} {r.stdout}{r.stderr}'
    if expect_ok: print(r.stdout.strip())
real = CODE.replace('SUPERSEDED_EXPR', 'pk_key_superseded(m_probe, NULL, e, mf[e->ino].mtime_epoch)')
run(real, True, 'real')
# mutant 1: the old selection, the first PK_SCAN_MAX keys and then the filter
run(real.replace('PK_SKIP_BUDGET, keep', 'PK_SCAN_MAX, keep'), False, 'first-window selection')
# mutant 2: the cursor never goes back to the front, so keys behind it are never read again
assert 'cur->set = 0;\n            r->end = 1;' in block
mut = real.replace('cur->set = 0;\n            r->end = 1;', 'r->end = 1;')
assert mut != real
run(mut, False, 'no cursor wrap')
# mutant 3: superseded keys are never removed
run(CODE.replace('SUPERSEDED_EXPR', '0'), False, 'no superseded removal')
print('pack select: eligible key behind many young keys, republish leaves one key, no starvation; 3 mutants killed PASS')
