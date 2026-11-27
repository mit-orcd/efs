#!/usr/bin/env python3
"""Reclaim lag from c1_one_host.py's out/space.tsv (3 members, 2+1). Rule fixed before the run (coordinator, Nov 26).

garbage per member = gc-status data_usage_bytes - that member's share of the tree bytes (2+1 on 3 members: half).
PRODUCT finding (even if the run passes): any garbage above 4.1 GB (two 60 s compaction periods at 34 MB/s), or garbage still climbing at the end: the straight line fitted over the last
30 min of the load rises by more than 10 % of that window's median. FIXTURE case: neither. INCOMPLETE: a member has
no samples reaching the last 5 min of the load (a bound already broken still reads PRODUCT). The verdict is about
reclaim only; the run's K017 PASS or FAIL is separate. Exit 0 FIXTURE; 1 PRODUCT, with a `VERDICT K17 FAIL` line;
3 INCOMPLETE, with a `VERDICT K17 NOTRUN` line (group Hg of scripts/candidate_run.py reads both).
Usage: space_series.py out/space.tsv [--seconds 3600]    (prints min, median and max per member per 10 min, GB)
       space_series.py --self-test
"""
import statistics, sys

BOUND, WINDOW, RISE = 4.1e9, 1800, 0.10


def garbage(lines, seconds):
    """{member: [(s, bytes)]} of the samples taken during the load; a sample without data_bytes is dropped."""
    g = {}
    for line in lines[1:]:
        s, m, data, _, _, tree = line.split('\t')[:6]
        if data != '-' and float(s) <= seconds:
            g.setdefault(m, []).append((float(s), int(data) - int(tree) / 2))
    return g


def judge(g, seconds):
    over = [m for m, v in g.items() if max(b for _, b in v) > BOUND]
    if over:
        return 'PRODUCT', f'member {",".join(sorted(over))} above {BOUND / 1e9} GB'
    if len(g) < 3 or any(v[-1][0] < seconds - 300 for v in g.values()):
        return 'INCOMPLETE', 'a member has no sample in the last 5 min of the load'
    rising = []
    for m, v in sorted(g.items()):
        w = [(s, b) for s, b in v if s >= seconds - WINDOW]
        xs, ys = zip(*w)
        mx, my = statistics.fmean(xs), statistics.fmean(ys)
        den = sum((x - mx) ** 2 for x in xs)
        rise = sum((x - mx) * (y - my) for x, y in w) / den * WINDOW if den else 0
        if rise > RISE * abs(statistics.median(ys)):
            rising.append(f'member {m} +{rise / 1e9:.2f} GB per {WINDOW // 60} min')
    return ('PRODUCT', 'still climbing: ' + '; '.join(rising)) if rising else ('FIXTURE', 'bounded and not climbing')


def main(argv):
    if argv == ['--self-test']:
        def run(f, end=3600):
            lines = ['header'] + [f'{s}\t{m}\t{int(f(s) + 5e8)}\t0\t10\t1000000000' for s in range(30, end + 1, 30) for m in (1, 2, 3)]
            return judge(garbage(lines, 3600), 3600)[0]
        assert run(lambda s: 1e9 + (s % 120) * 1e6) == 'FIXTURE'
        assert run(lambda s: 2e8 + s * 5e5) == 'PRODUCT'          # climbing, under the bound
        assert run(lambda s: 4.2e9) == 'PRODUCT'                  # flat, over the bound
        assert run(lambda s: 4e9) == 'FIXTURE'                    # flat, under it
        assert run(lambda s: 1e9, end=3100) == 'INCOMPLETE'
        print('self-test ok')
        return 0
    seconds = float(argv[2]) if argv[1:2] == ['--seconds'] else 3600
    text = open(argv[0]).read()
    g = garbage(text[:text.rfind('\n') + 1].splitlines(), seconds)  # a run killed mid-write leaves a part line: not a sample
    print('member\tminutes\tsamples\tmin_gb\tmedian_gb\tmax_gb')
    for m, v in sorted(g.items()):
        for k in range(int((seconds - 1) // 600) + 1):
            b = [x / 1e9 for s, x in v if k * 600 < s <= (k + 1) * 600]
            if b:
                print(f'{m}\t{k * 10}-{k * 10 + 10}\t{len(b)}\t{min(b):.3f}\t{statistics.median(b):.3f}\t{max(b):.3f}')
    verdict, why = judge(g, seconds)
    print('VERDICT reclaim', verdict, why)
    if verdict != 'FIXTURE':
        print('VERDICT K17', 'FAIL' if verdict == 'PRODUCT' else 'NOTRUN', f'reclaim {verdict}: {why}')
    return {'PRODUCT': 1, 'INCOMPLETE': 3, 'FIXTURE': 0}[verdict]


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
