#!/usr/bin/env python3
"""K211 measurement only, never committed to src/: how long an O_APPEND reservation is open on a file, and how long the
append bars outlive the last one.

bar_window.py patch TREE      then make efsd there (may be combined with unit_refusal_hooks.py). Every write of an append
                              cursor row or a lane row prints "k211 row us kind ino lane v" to efsd's stderr: v is the
                              cursor's open count, or the lane's append bar; 0 for a deleted row.
bar_window.py report DIR...   each DIR holds member1.log of one append_beside.py run (K190_KEEP=1 K190_TRACE=DIR). Per
                              file, in member 1's apply order: OPEN (a reservation is open), BAR (none open, a bar still
                              on some lane), CLEAR (neither), from the first of these rows to the last change. Per run:
                              the share of that time in each state and the lengths of the BAR intervals, split by how
                              they ended.
"""
import collections
import re
import sys
from pathlib import Path

if sys.argv[1] == 'patch':
    path = Path(sys.argv[2]) / 'src/kv/kv_lsm.c'
    text = path.read_text()
    old = '    if (!l || (n && !items)) return EFS_ERR_INVAL;\n    if (apply_staging(l)) {\n'
    assert text.count(old) == 1, text.count(old)
    text = text.replace(old, '    if (!l || (n && !items)) return EFS_ERR_INVAL;\n    k211_rows(items, n);\n'
                        '    if (apply_staging(l)) {\n')
    old = 'static int lsm_batch(void *ctx, const struct efs_kv_item *items, uint32_t n)\n{\n'
    assert text.count(old) == 1, text.count(old)
    text = text.replace(old, r'''static void k211_rows(const struct efs_kv_item *items, uint32_t n)
{
    for (uint32_t i = 0; i < n; i++) {
        const struct efs_kv_item *it = &items[i];
        if (!it->key || it->klen < 19)
            continue;
        int kind = it->key[2];
        if (kind != EFS_KV_KIND_LANE && kind != EFS_KV_KIND_APPEND_CUR)
            continue;
        unsigned long long ino = 0, v = 0;
        for (int b = 0; b < 8; b++)
            ino = ino << 8 | it->key[3 + b];
        uint32_t at = kind == EFS_KV_KIND_LANE ? 48 : 16, w = kind == EFS_KV_KIND_LANE ? 8 : 4;
        if (it->op == EFS_KV_PUT && it->vlen >= at + w)
            for (uint32_t b = 0; b < w; b++)
                v = v << 8 | ((const uint8_t *)it->val)[at + b];
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        fprintf(stderr, "k211 row us=%llu kind=%d ino=%llu lane=%d v=%llu\n",
                (unsigned long long)ts.tv_sec * 1000000u + (unsigned long long)ts.tv_nsec / 1000u, kind, ino,
                kind == EFS_KV_KIND_LANE && it->klen >= 20 ? it->key[19] : -1, v);
    }
}

''' + old)
    text = text.replace('#include <dirent.h>\n', '#include <time.h>\n#include <dirent.h>\n', 1)
    path.write_text(text)
    print('patched', sys.argv[2])
    sys.exit()

assert sys.argv[1] == 'report', __doc__
kv = (Path(__file__).resolve().parents[3] / 'include/efs/kv_key.h').read_text()
LANE, CUR = (int(re.search(rf'#define\s+EFS_KV_KIND_{k}\s+(\d+)', kv)[1]) for k in ('LANE', 'APPEND_CUR'))
ROW = re.compile(r'k211 row us=(\d+) kind=(\d+) ino=(\d+) lane=(-?\d+) v=(\d+)')


def state(nopen, bars):
    return 'open' if nopen else 'bar' if any(bars.values()) else 'clear'


def pct(xs, p):
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else 0


for d in sys.argv[2:]:
    files = {}
    for line in open(Path(d) / 'member1.log', errors='replace'):
        if m := ROW.search(line):
            us, kind, ino, lane, v = map(int, m.groups())
            f = files.setdefault(ino, {'nopen': 0, 'bars': {}, 'since': None, 'in': 'clear'})
            if kind == CUR:
                f['nopen'] = v
            elif kind == LANE:
                f['bars'][lane] = v
            now = state(f['nopen'], f['bars'])
            if f['since'] is None:
                if now == 'clear':
                    continue  # before the first reservation
                f['since'], f['in'], f['spans'] = us, now, []
            elif now != f['in']:
                f['spans'].append((f['in'], now, us - f['since']))
                f['since'], f['in'] = us, now
    share, bar = collections.Counter(), collections.defaultdict(list)
    spans = [f.get('spans', []) for f in files.values()]
    for per in spans:
        # the file's last interval has no end; a final CLEAR after the appender stopped is not counted
        for was, then, length in per:
            share[was] += length
            if was == 'bar':
                bar[then].append(length / 1000)
    total = sum(share.values()) or 1
    out = ' '.join(f'{k} {100 * share[k] / total:.0f}%' for k in ('open', 'bar', 'clear'))
    print(f'{Path(d).name}: files {sum(1 for s in spans if s)} {out}', end='')
    for then, xs in sorted(bar.items()):
        xs.sort()
        print(f' | bar->{then} n={len(xs)} ms median {pct(xs, .5):.1f} p90 {pct(xs, .9):.1f} max {xs[-1]:.1f}', end='')
    print()
