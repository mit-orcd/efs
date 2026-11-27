#!/usr/bin/env python3
"""Reclaim from c1_one_host.py's out/space.tsv (3 members, 2+1). Rule: coordinator, Nov 27 (it replaces the Nov 26 one,
which read every rise of garbage as a finding although the live data of this workload grows for the whole run).

garbage per member = gc-status data_usage_bytes - that member's share of the tree bytes (2+1 on 3 members: half).
ratio = garbage / that share. "Over the last 30 min" is the change of the straight line fitted to the samples of the last
30 min of the load; "more than 10 %" is of that window's median.
PRODUCT finding (even if the run passes): any garbage above 4.1 GB (two 60 s compaction periods at 34 MB/s); or the ratio
rose by more than 10 %; or garbage rose by more than 10 % while the tree bytes did not grow (1 % at most). Garbage that
rises with a growing tree and no such rise of the ratio is a printed figure, not a finding. FIXTURE case: no finding.
INCOMPLETE: a member has no samples reaching the last 5 min of the load (a bound already broken still reads PRODUCT).
The verdict is about reclaim only; the run's K017 PASS or FAIL is separate. Exit 0 FIXTURE; 1 PRODUCT, with a
`VERDICT K17 FAIL` line; 3 INCOMPLETE, with a `VERDICT K17 NOTRUN` line (group Hg of scripts/candidate_run.py reads both).
Usage: space_series.py out/space.tsv [--seconds 3600]    (per member and 10 min: garbage min, median and max, median tree
and ratio; then the last 30 min per member: median and fitted change)
"""
import statistics, sys

BOUND, WINDOW, RISE, GREW = 4.1e9, 1800, 0.10, 0.01


def garbage(lines, seconds):
    """{member: [(s, garbage bytes, tree bytes)]} of the samples taken during the load; a sample without data_bytes is dropped."""
    g = {}
    for line in lines[1:]:
        s, m, data, _, _, tree = line.split('\t')[:6]
        if data != '-' and float(s) <= seconds:
            g.setdefault(m, []).append((float(s), int(data) - int(tree) / 2, int(tree)))
    return g


def trend(points):
    """(median of y, change over one window of the straight line fitted to [(s, y)])"""
    if not points:
        return 0, 0
    xs, ys = zip(*points)
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return statistics.median(ys), sum((x - mx) * (y - my) for x, y in points) / den * WINDOW if den else 0


def last(v, seconds):
    """trend() of garbage, tree and ratio over the last window; the ratio only from samples with a tree"""
    w = [x for x in v if x[0] >= seconds - WINDOW]
    return (trend([(s, b) for s, b, _ in w]), trend([(s, t) for s, _, t in w]),
            trend([(s, b / (t / 2)) for s, b, t in w if t]))


def judge(g, seconds):
    over = [m for m, v in g.items() if max(b for _, b, _ in v) > BOUND]
    if over:
        return 'PRODUCT', f'member {",".join(sorted(over))} above {BOUND / 1e9} GB'
    if len(g) < 3 or any(v[-1][0] < seconds - 300 for v in g.values()):
        return 'INCOMPLETE', 'a member has no sample in the last 5 min of the load'
    found = []
    for m, v in sorted(g.items()):
        (b, db), (t, dt), (r, dr) = last(v, seconds)
        if dr > RISE * abs(r):
            found.append(f'member {m} ratio rising: {r:.2f} {dr:+.2f} per {WINDOW // 60} min')
        elif db > RISE * abs(b) and not dt > GREW * t:
            found.append(f'member {m} garbage {db / 1e9:+.2f} GB per {WINDOW // 60} min while the tree did not grow')
    return ('PRODUCT', '; '.join(found)) if found else ('FIXTURE', 'bounded, no rising ratio, no growth without tree growth')


def main(argv):
    seconds = float(argv[2]) if argv[1:2] == ['--seconds'] else 3600
    text = open(argv[0]).read()
    g = garbage(text[:text.rfind('\n') + 1].splitlines(), seconds)  # a run killed mid-write leaves a part line: not a sample
    print('member\tminutes\tsamples\tmin_gb\tmedian_gb\tmax_gb\ttree_gb\tratio')
    for m, v in sorted(g.items()):
        for k in range(int((seconds - 1) // 600) + 1):
            w = [x for x in v if k * 600 < x[0] <= (k + 1) * 600]
            if w:
                b = [x / 1e9 for _, x, _ in w]
                r = [x / (t / 2) for _, x, t in w if t]
                print(f'{m}\t{k * 10}-{k * 10 + 10}\t{len(b)}\t{min(b):.3f}\t{statistics.median(b):.3f}\t{max(b):.3f}'
                      f'\t{statistics.median(t for _, _, t in w) / 1e9:.3f}\t' + (f'{statistics.median(r):.3f}' if r else '-'))
    for m, v in sorted(g.items()):
        (b, db), (t, dt), (r, dr) = last(v, seconds)
        print(f'last {WINDOW // 60} min, member {m}, median (fitted change): garbage {b / 1e9:.3f} GB ({db / 1e9:+.3f}), '
              f'tree {t / 1e9:.3f} GB ({dt / 1e9:+.3f}), ratio {r:.3f} ({dr:+.3f})')
    verdict, why = judge(g, seconds)
    print('VERDICT reclaim', verdict, why)
    if verdict != 'FIXTURE':
        print('VERDICT K17', 'FAIL' if verdict == 'PRODUCT' else 'NOTRUN', f'reclaim {verdict}: {why}')
    return {'PRODUCT': 1, 'INCOMPLETE': 3, 'FIXTURE': 0}[verdict]


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
