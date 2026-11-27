#!/usr/bin/env python3
"""Reclaim from c1_one_host.py's out/space.tsv (3 members, 2+1). Rule: coordinator, Nov 27 (it replaces the Nov 26 one,
which read every rise of garbage as a finding although the live data of this workload grows for the whole run).

garbage per member = gc-status data_usage_bytes - that member's share of the tree bytes (2+1 on 3 members: half).
ratio = garbage / that share. "Over the last 30 min" is judged two ways, and either one finds: the change of the straight
line fitted to the samples of the window, "more than 10 %" of the window's median; and the median of the window's last
120 s (two compaction periods) less the median of its first 120 s, "more than 10 %" of the first (a late step the line
smooths away). Not seen by the second: a step that begins in about the last 60 s of the load.
PRODUCT finding (even if the run passes): any garbage above 4.1 GB (two 60 s compaction periods at 34 MB/s); or the ratio
rose by more than 10 %; or garbage rose by more than 10 % while the tree bytes did not grow (1 % at most). Garbage that
rises with a growing tree and no such rise of the ratio is a printed figure, not a finding. FIXTURE case: no finding.
INCOMPLETE: there are not 3 members, or a member's samples do not cover the window: fewer than 40 (of the 60 of a 30 s
sampler), a gap over 5 min (the window's edges included), or fewer than 2 in its first or last 120 s. A sample whose
data_bytes is "-" (gc-status timed out) is dropped and counted. A finding of a covered member, or a broken bound,
still reads PRODUCT.
The verdict is about reclaim only; the run's K017 PASS or FAIL is separate. Exit 0 FIXTURE; 1 PRODUCT, with a
`VERDICT K17 FAIL` line; 3 INCOMPLETE, with a `VERDICT K17 NOTRUN` line (group Hg of scripts/candidate_run.py reads both).
Usage: space_series.py out/space.tsv [--seconds 3600]    (per member and 10 min: garbage min, median and max, median tree
and ratio; then per member the samples used and dropped, and both measures of the last 30 min)
"""
import statistics, sys

BOUND, WINDOW, RISE, GREW = 4.1e9, 1800, 0.10, 0.01
SAMPLES, GAP, END = 40, 300, 120  # coverage of the window; the length of its two ends
HOW = ('fitted over the window', f'first to last {END} s')


def garbage(lines, seconds):
    """({member: [(s, garbage bytes, tree bytes)]}, {member: samples dropped}) of the load's samples; a sample without
    data_bytes is dropped, and a member with only such samples keeps an empty list."""
    g, dropped = {}, {}
    for line in lines[1:]:
        s, m, data, _, _, tree = line.split('\t')[:6]
        if float(s) <= seconds:
            v = g.setdefault(m, [])
            dropped.setdefault(m, 0)
            if data == '-':
                dropped[m] += 1
            else:
                v.append((float(s), int(data) - int(tree) / 2, int(tree)))
    return g, dropped


def trend(points):
    """(median of y, change over one window of the straight line fitted to [(s, y)])"""
    if not points:
        return 0, 0
    xs, ys = zip(*points)
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return statistics.median(ys), sum((x - mx) * (y - my) for x, y in points) / den * WINDOW if den else 0


def short(v, seconds):
    """Why a member's samples do not cover the judged window, or ''."""
    s = [x for x, _, _ in v if x >= seconds - WINDOW]
    gap = max(b - a for a, b in zip([seconds - WINDOW, *s], [*s, seconds]))
    end = min(sum(x <= seconds - WINDOW + END for x in s), sum(x >= seconds - END for x in s))
    if len(s) >= SAMPLES and gap <= GAP and end >= 2:
        return ''
    return (f'{len(s)} samples in the window (at least {SAMPLES}), widest gap {gap:.0f} s (at most {GAP}), '
            f'{end} in its thinner {END} s end (at least 2)')


def last(v, seconds):
    """The two measures of the last window (HOW), each [garbage, tree, ratio] as (level, change): the window's median and
    fitted change; the median of its first END seconds and the change to the median of its last. Ratio only with a tree."""
    w = [x for x in v if x[0] >= seconds - WINDOW]
    three = ([(s, b) for s, b, _ in w], [(s, t) for s, _, t in w], [(s, b / (t / 2)) for s, b, t in w if t])

    def ends(points):
        a = [y for s, y in points if s <= seconds - WINDOW + END]
        z = [y for s, y in points if s >= seconds - END]
        return (statistics.median(a), statistics.median(z) - statistics.median(a)) if a and z else (0, 0)
    return [trend(p) for p in three], [ends(p) for p in three]


def judge(g, seconds):
    over = [m for m, v in g.items() if any(b > BOUND for _, b, _ in v)]
    if over:
        return 'PRODUCT', f'member {",".join(sorted(over))} above {BOUND / 1e9} GB'
    uncovered = {m: why for m, v in sorted(g.items()) if (why := short(v, seconds))}
    found = []
    for m, v in sorted(g.items()):
        if m in uncovered:
            continue
        for how, ((b, db), (t, dt), (r, dr)) in zip(HOW, last(v, seconds)):
            if dr > RISE * abs(r):
                found.append(f'member {m} ratio rising ({how}): {r:.2f} {dr:+.2f}')
            elif db > RISE * abs(b) and not dt > GREW * t:
                found.append(f'member {m} garbage {db / 1e9:+.2f} GB ({how}) while the tree did not grow')
    if found:
        return 'PRODUCT', '; '.join(found)
    if len(g) < 3 or uncovered:
        return 'INCOMPLETE', '; '.join([f'{len(g)} members sampled, 3 expected'] * (len(g) < 3)
                                       + [f'member {m}: {why}' for m, why in uncovered.items()])
    return 'FIXTURE', 'bounded, no rising ratio, no growth without tree growth'


def main(argv):
    seconds = float(argv[2]) if argv[1:2] == ['--seconds'] else 3600
    text = open(argv[0]).read()
    g, dropped = garbage(text[:text.rfind('\n') + 1].splitlines(), seconds)  # a run killed mid-write leaves a part line: not a sample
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
        inside = sum(s >= seconds - WINDOW for s, _, _ in v)
        print(f'member {m}: {len(v)} samples used ({inside} in the last {WINDOW // 60} min), {dropped[m]} dropped (data_bytes "-"); '
              + (short(v, seconds) or 'window covered'))
        for how, ((b, db), (t, dt), (r, dr)) in zip(('median (fitted change)', f'first {END} s (change to last {END} s)'), last(v, seconds)):
            print(f'last {WINDOW // 60} min, member {m}, {how}: garbage {b / 1e9:.3f} GB ({db / 1e9:+.3f}), '
                  f'tree {t / 1e9:.3f} GB ({dt / 1e9:+.3f}), ratio {r:.3f} ({dr:+.3f})')
    verdict, why = judge(g, seconds)
    print('VERDICT reclaim', verdict, why)
    if verdict != 'FIXTURE':
        print('VERDICT K17', 'FAIL' if verdict == 'PRODUCT' else 'NOTRUN', f'reclaim {verdict}: {why}')
    return {'PRODUCT': 1, 'INCOMPLETE': 3, 'FIXTURE': 0}[verdict]


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
