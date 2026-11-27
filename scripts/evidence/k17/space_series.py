#!/usr/bin/env python3
"""Reclaim from c1_one_host.py's out/space.tsv (3 members, 2+1). Rule: coordinator, Nov 27 (it replaces the Nov 26 one,
which read every rise of garbage as a finding although the live data of this workload grows for the whole run).

garbage per member = gc-status data_usage_bytes - that member's share of the tree bytes (2+1 on 3 members: half).
ratio = garbage / that share. "Over the last 30 min" is judged two ways, and either one finds: the change of the straight
line fitted to the samples of the window, "more than 10 %" of the window's median; and the median of the load's last
120 s (two compaction periods) less the median of the baseline, "more than 10 %" of the baseline (a late step the line
smooths away, an early one a window that holds it hides). The baseline is the samples of the 180 s up to the window's
start, else the last sample before that. Known limits at the 60 s cadence: a step that begins in about the last 90 s of
the load may not be seen (it moves at most one of the two or three samples compared); a straight rise that begins at the
window's start is measured at about 95 % of its size (the last 120 s centre near 90 s before the end), so one under
about 10.6 % can pass.
PRODUCT finding (even if the run passes): any garbage above 4.1 GB (two 60 s compaction periods at 34 MB/s); or the ratio
rose by more than 10 %; or garbage rose by more than 10 % while the tree bytes did not grow (1 % at most). Garbage that
rises with a growing tree and no such rise of the ratio is a printed figure, not a finding. FIXTURE case: no finding.
INCOMPLETE: the members sampled are not those expected (--members), or a member's samples do not cover the window: fewer
than 20 sample times (of the 30 of a 60 s sampler; a time written twice counts once), a gap over 5 min (the window's edges
included), fewer than 2 in its first or last 180 s, or none in the 5 min up to its start (the baseline). A sampler round
over 45 s skips a tick (each_tick), so 11 such rounds in the window, or every round over 45 s, make it incomplete. A
sample whose data_bytes is "-" (gc-status timed out) is dropped and counted. A finding of a covered member, or a broken
bound, still reads PRODUCT. A seventh column, round_s (what that sample's round took), is summarised, not judged.
The verdict is about reclaim only; the run's K017 PASS or FAIL is separate. Exit 0 FIXTURE; 1 PRODUCT, with a
`VERDICT K17 FAIL` line; 3 INCOMPLETE, with a `VERDICT K17 NOTRUN` line (group Hg of scripts/candidate_run.py reads both).
Usage: space_series.py out/space.tsv [--seconds 3600] [--members 1,2,3]    (per member and 10 min: garbage min, median and max, median tree
and ratio; then per member the samples used and dropped, and both measures of the last 30 min)
"""
import math, statistics, sys, time

BOUND, WINDOW, RISE, GREW = 4.1e9, 1800, 0.10, 0.01
SAMPLES, GAP, END = 20, 300, 180  # coverage of the window; the length of its two ends and of the baseline
LAST = 120  # what the rise is read at: with 180 s a straight 10.5 % rise from the window's start reads under 10 % and passes
HOW = ('fitted over the window', f'before the window to last {LAST} s')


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


def each_tick(every, done, sample, clock=time.monotonic):
    """c1_one_host.py's sampler: sample(seconds since the start) at multiples of `every` until `done` is set. A round that
    ends past ticks skips them: the next is the first multiple at least a quarter cadence after it ended (at 60 s: a round
    over 45 s skips one), so slow rounds never make the tree walk continuous."""
    t0 = clock()
    due = t0 + every
    while not done.wait(max(0, due - clock())):
        sample(clock() - t0)
        end = clock()
        due = t0 + every * (math.floor((end - t0) / every) + 1)
        if due - end < every / 4:
            due += every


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
    start = seconds - WINDOW
    s = sorted({x for x, _, _ in v if x >= start})  # distinct times: a row written twice is one sample
    gap = max(b - a for a, b in zip([start, *s], [*s, seconds]))
    end = min(sum(x <= start + END for x in s), sum(x >= seconds - END for x in s))
    base = any(start - GAP <= x <= start for x, _, _ in v)
    if len(s) >= SAMPLES and gap <= GAP and end >= 2 and base:
        return ''
    return (f'{len(s)} samples in the window (at least {SAMPLES}), widest gap {gap:.0f} s (at most {GAP}), '
            f'{end} in its thinner {END} s end (at least 2)' + ('' if base else f', none in the {GAP} s up to its start'))


def baseline(v, seconds):
    """What the rise into the load's end is measured from: the samples of the END seconds up to the window's start,
    else the last one before that."""
    before = sorted(x for x in v if x[0] <= seconds - WINDOW)
    return [x for x in before if x[0] >= seconds - WINDOW - END] or before[-1:]


def last(v, seconds):
    """The two measures of the last window (HOW), each [garbage, tree, ratio] as (level, change): the window's median and
    fitted change; the baseline's median and the change from it to the median of the last LAST seconds (the last sample,
    if none is that late). Ratio only with a tree."""
    def three(rows):
        return [(s, b) for s, b, _ in rows], [(s, t) for s, _, t in rows], [(s, b / (t / 2)) for s, b, t in rows if t]

    def rise(a, z):
        a, z = [y for _, y in a], [y for _, y in z]
        return (statistics.median(a), statistics.median(z) - statistics.median(a)) if a and z else (0, 0)
    fitted = [trend(p) for p in three([x for x in v if x[0] >= seconds - WINDOW])]
    z = [x for x in v if x[0] >= seconds - LAST] or sorted(v)[-1:]
    return fitted, [rise(*p) for p in zip(three(baseline(v, seconds)), three(z))]


def judge(g, seconds, members):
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
    if set(g) != members or uncovered:
        wrong = [f'members sampled {",".join(sorted(g)) or "none"}, expected {",".join(sorted(members))}'] * (set(g) != members)
        return 'INCOMPLETE', '; '.join(wrong + [f'member {m}: {why}' for m, why in uncovered.items()])
    return 'FIXTURE', 'bounded, no rising ratio, no growth without tree growth'


def main(argv):
    opts = dict(zip(argv[1::2], argv[2::2]))
    if len(argv) % 2 != 1 or set(opts) - {'--seconds', '--members'}:
        print('usage: space_series.py out/space.tsv [--seconds 3600] [--members 1,2,3]', file=sys.stderr)
        return 2
    seconds, members = float(opts.get('--seconds', 3600)), set(opts.get('--members', '1,2,3').split(','))
    text = open(argv[0]).read()
    lines = text[:text.rfind('\n') + 1].splitlines()  # a run killed mid-write leaves a part line: not a sample
    g, dropped = garbage(lines, seconds)
    took = [float(r[6]) for r in (x.split('\t') for x in lines[1:]) if len(r) > 6]
    if took:
        print(f'sampler rounds: median {statistics.median(took):.1f} s, longest {max(took):.1f} s (one over 45 s skips a tick)')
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
        for how, ((b, db), (t, dt), (r, dr)) in zip(('median (fitted change)', f'before the window (change to last {LAST} s)'), last(v, seconds)):
            print(f'last {WINDOW // 60} min, member {m}, {how}: garbage {b / 1e9:.3f} GB ({db / 1e9:+.3f}), '
                  f'tree {t / 1e9:.3f} GB ({dt / 1e9:+.3f}), ratio {r:.3f} ({dr:+.3f})')
    verdict, why = judge(g, seconds, members)
    print('VERDICT reclaim', verdict, why)
    if verdict != 'FIXTURE':
        print('VERDICT K17', 'FAIL' if verdict == 'PRODUCT' else 'NOTRUN', f'reclaim {verdict}: {why}')
    return {'PRODUCT': 1, 'INCOMPLETE': 3, 'FIXTURE': 0}[verdict]


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
