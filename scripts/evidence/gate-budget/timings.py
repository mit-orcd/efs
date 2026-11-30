#!/usr/bin/env python3
"""Read the gate artifacts (timings.tsv, summary.txt) of waves 155 to 158, read only.

  timings.py BUDGETS [ARTIFACTS]            ranking, growth, near-limit commands, schedule
  timings.py BUDGETS [ARTIFACTS] --cohort FILE   the commands of the pool's tail (start
                                            at 830 s or later in wave 158 fstor007), for replay.py
  timings.py BUDGETS [ARTIFACTS] --refit FILE    command<TAB>budget<TAB>ok|slower for every test-long
                                            row that 1.25 x its slowest run of any wave on either
                                            host (5 s steps) would lower; also lists the rows whose
                                            own note cites a slower host above that value
"""
import glob, heapq, math, os, re, statistics as st, sys

args = [a for a in sys.argv[1:]]
opt = {}
for o in ('--cohort', '--refit'):
    if o in args:
        i = args.index(o)
        opt[o] = args[i + 1]
        del args[i:i + 2]
A = args[1] if len(args) > 1 else os.path.expanduser('~/efs-artifacts')
B, NOTE = {}, {}
for line in open(args[0]):
    f = line.rstrip('\n').split('\t')
    if len(f) >= 7 and not f[0].startswith('#') and f[0] != 'command':
        B[f[0].strip()[:150]] = (float(f[1]), int(f[2]), f[4])
        NOTE[f[0].strip()[:150]] = f[3]
runner = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../make_test_summary.sh')).read() \
    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../make_test_summary.sh')) else \
    open('scripts/make_test_summary.sh').read()
EX = re.compile(''.join(re.findall(r'"([^"]*)"', re.search(r'EXCLUSIVE=re\.compile\((.*?)\)\n', runner, re.S).group(1))))
HOSTS = ('fstor007', 'node9900')


def load(d):
    rows = {}
    for line in open(d + '/timings.tsv').read().split('\n')[1:]:
        f = line.split('\t')
        if len(f) >= 4:
            rows[f[3].strip()] = (float(f[1]), int(f[0]))
    return rows


runs = {h: [(os.path.basename(d).split('-')[1][4:] + ('r2' if d.endswith('run2') else ''), d, load(d))
            for d in sorted(glob.glob(A + '/merge-wave15[5678]*-' + h + '*')) if os.path.exists(d + '/timings.tsv')]
        for h in HOSTS}
slots = lambda c: min(B.get(c, (0, 1))[1], 8)


def schedule(rows):
    """The runner's pool replayed with measured durations: (events, makespan, exclusive seconds)."""
    items = sorted((i, d, c) for c, (d, i) in rows.items())
    pending = sorted([x for x in items if not EX.search(x[2])], key=lambda x: (-slots(x[2]), -B.get(x[2], (0,))[0], x[0]))
    running, free, now, events = [], 8, 0.0, []
    while pending:
        k = next((k for k, x in enumerate(pending) if slots(x[2]) <= free), None)
        if k is None:
            now, got = heapq.heappop(running)
            free += got
            continue
        i, d, c = pending.pop(k)
        heapq.heappush(running, (now + d, slots(c)))
        free -= slots(c)
        events.append((now, d, i, c))
    return events, max(e for e, _ in running), sum(d for i, d, c in items if EX.search(c))


def fmt(series):
    return ' '.join('-' if x is None else '%.1f' % x for x in series)


for h in HOSTS:
    print('\n#### %s: %s' % (h, ' '.join(w for w, _, _ in runs[h])))
    for w, d, rows in runs[h]:
        ev, mk, alone = schedule(rows)
        print('%s | replay: pool %.0f s (slot-seconds/8 %.0f) + exclusive %.0f s = %.0f | %s' % (
            w, mk, sum(d_ * slots(c) for _, d_, _, c in ev) / 8, alone, mk + alone, open(d + '/summary.txt').readline().strip()[:110]))
    cmds = set().union(*[r for _, _, r in runs[h]])
    ser = {c: [r.get(c, (None,))[0] for _, _, r in runs[h]] for c in cmds}
    med = {c: st.median(x for x in s if x is not None) for c, s in ser.items()}
    peak = {c: max(x for x in s if x is not None) for c, s in ser.items()}
    print('== top 30 by wall (median, budget, slots, series)')
    for c in sorted(cmds, key=lambda c: -med[c])[:30]:
        print('%6.1f b=%s s=%d | %s | %s' % (med[c], B.get(c, ('-',))[0], slots(c), fmt(ser[c]), c))
    print('== top 30 by budget x slots (slot-seconds)')
    for c in sorted((c for c in cmds if c in B and B[c][2] == 'test-long'), key=lambda c: -B[c][0] * slots(c))[:30]:
        print('%5.0f b=%g s=%d med %.1f | %s' % (B[c][0] * slots(c), B[c][0], slots(c), med[c], c))
    print('== grew from the first wave to the median of the last three (>= 1.5 s)')
    grew = []
    for c in cmds:
        tail = [x for x in ser[c][-3:] if x is not None]
        if ser[c][0] is not None and tail and st.median(tail) - ser[c][0] >= 1.5:
            grew.append((st.median(tail) - ser[c][0], c))
    for d, c in sorted(grew, reverse=True):
        print('+%.1f | %s | %s' % (d, fmt(ser[c]), c))
    print('== new since the first wave')
    for c in sorted((c for c in cmds if ser[c][0] is None), key=lambda c: -med[c]):
        print('%6.1f | %s | %s' % (med[c], fmt(ser[c]), c))
    print('== budget <= 5 s and slowest run >= 3.5 s (within 30 % of the limit)')
    for c in sorted(cmds, key=lambda c: -peak[c]):
        if c in B and B[c][0] <= 5 and peak[c] >= 3.5:
            print('max %.1f b=%g %s | %s | %s' % (peak[c], B[c][0], B[c][2], fmt(ser[c]), c))

if '--cohort' in opt:
    rows = next(r for w, _, r in runs['fstor007'] if w == '158')
    ev = schedule(rows)[0]
    open(opt['--cohort'], 'w').write(''.join(c + '\n' for s, d, i, c in sorted(ev, key=lambda e: (e[0], e[2])) if s >= 830))
if '--refit' in opt:
    out = []
    for c, (b, s_, target) in B.items():
        m = [r[c][0] for h in HOSTS for _, _, r in runs[h] if c in r]
        if target == 'test-long' and m:
            new = max(5, 5 * math.ceil(1.25 * max(m) / 5))
            if new < b:
                seen = [float(v) for v in re.findall(r'(?:amd|intel1|intel2|xorinox|nuc)[ :]+([0-9]+\.[0-9]+)', NOTE[c])]
                out.append((c, new, b, max(m), len(m), max(seen) if seen else None))
    open(opt['--refit'], 'w').write(''.join('%s\t%d\t%s\n' % (c, n, 'slower' if sl and sl > n else 'ok')
                                          for c, n, b, m, k, sl in out))
    slow = [x for x in out if x[5] and x[5] > x[1]]
    print('\n== rows a refit would lower: %d (largest first: new, old, slowest run, runs)' % len(out))
    for c, n, b, m, k, sl in sorted(out, key=lambda x: x[1] - x[2]):
        print('%d <- %g (%.1f of %d)%s %s' % (n, b, m, k, ' NOTE-CITES-SLOWER %.1f' % sl if sl and sl > n else '', c))
    print('rows whose own note cites a time on amd/intel/nuc/xorinox above the new value: %d' % len(slow))
