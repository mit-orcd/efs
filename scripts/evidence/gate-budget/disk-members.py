#!/usr/bin/env python3
"""disk-members.py GATEDIR BUDGETS RUNNER MD MEMBER MEMBER [NAME...]: a gate
host's `iostat -y -x -d -t 5` log (GATEDIR/iostat.log) against its timings.tsv.

Prints each member's write await over the whole gate, the worst samples of MD and
those where one member is much later than the other, each with both members and
the longest commands running then (not shown to be the writers), and the same for
the window of
each command whose line contains a NAME. timings.tsv has no start times: they
are replayed from the runner's rules (RUNNER: scripts/make_test_summary.sh of
the tested tree, serial exclusive phase only) with the measured durations, so a
window is good to a few seconds; the replayed total is printed beside the
gate's own wall time.
"""
import datetime, heapq, re, sys

gate, budgets, runner, md, a, b = sys.argv[1:7]
names = sys.argv[7:]
src = open(runner).read()
EX = re.compile(''.join(re.findall(r'"([^"]*)"', re.search(r'EXCLUSIVE=re\.compile\((.*?)\)\n', src, re.S)[1])))
assert 'LANE=re.compile' not in src, 'a runner with a second lane is not replayed here'
B = {}
for line in open(budgets):
    f = line.rstrip('\n').split('\t')
    if len(f) >= 3 and not f[0].startswith('#') and f[0] != 'command':
        B[f[0].strip()[:150]] = (float(f[1]), int(f[2]))
rows = []  # (index, seconds, command)
for line in open(gate + '/timings.tsv').read().split('\n')[1:]:
    f = line.split('\t')
    if len(f) >= 4:
        rows.append((int(f[0]), float(f[1]), f[3].strip()))
rows.sort()
slots = lambda c: min(B.get(c, (0, 1))[1], 8)
pending = sorted([r for r in rows if not EX.search(r[2])], key=lambda r: (-slots(r[2]), -B.get(r[2], (0,))[0], r[0]))
running, free, now, at = [], 8, 0.0, {}
while pending:
    k = next((k for k, r in enumerate(pending) if slots(r[2]) <= free), None)
    if k is None:
        now, got = heapq.heappop(running)
        free += got
        continue
    i, sec, c = pending.pop(k)
    heapq.heappush(running, (now + sec, slots(c)))
    free -= slots(c)
    at[i] = (now, now + sec)
end = max(e for e, _ in running)
pool_end = end
for i, sec, c in rows:
    if EX.search(c):
        at[i] = (end, end + sec)
        end += sec
wall = open(gate + '/summary.txt').readline()
print('replay: pool ends %.0f s, total %.0f s; gate: %s' % (pool_end, end, wall.strip()))

start = None
for line in open(gate + '/wait.log'):
    m = re.match(r'(\d\d):(\d\d):(\d\d) start', line)
    if m:
        start = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
assert start is not None, 'no "HH:MM:SS start" line in wait.log'
samples, t, cols = [], None, None
for line in open(gate + '/iostat.log'):
    f = line.split()
    if len(f) == 2 and '/' in f[0]:
        h, m, s = map(int, f[1].split(':'))
        t = h * 3600 + m * 60 + s - start
        samples.append((t, {}))
    elif f and f[0] == 'Device':
        cols = {name: i for i, name in enumerate(f)}
    elif f and f[0] in (md, a, b):
        v = lambda n: float(f[cols[n]])
        samples[-1][1][f[0]] = dict(wa=v('w_await'), w=v('w/s'), mb=v('wkB/s') / 1024, ra=v('r_await'),
                                    q=v('aqu-sz'), util=v('%util'), f=v('f/s'), fa=v('f_await'))
IVAL = 5  # a sample covers the interval before its stamp


def during(lo, hi):
    return [(t, d) for t, d in samples if t > lo and t - IVAL < hi]


def summary(label, part):
    out = []
    for dev in (md, a, b):
        w = [d[dev]['wa'] for _, d in part]
        out.append('%s mean %.2f max %.2f ms, >1 ms %d, >2 ms %d' % (dev, sum(w) / len(w), max(w), sum(x > 1 for x in w), sum(x > 2 for x in w)))
    late = [(d[a]['wa'], d[b]['wa']) for _, d in part]
    one = lambda x, y: x > 1 and x > 3 * y
    print('%s: %d samples, %.0f MB/s mean | %s | one member >1 ms and >3x the other: %s %d, %s %d' % (
        label, len(part), sum(d[md]['mb'] for _, d in part) / len(part), ' | '.join(out),
        a, sum(one(x, y) for x, y in late), b, sum(one(y, x) for x, y in late)))
    mean = lambda dev, k: sum(d[dev][k] for _, d in part) / len(part)
    for dev in (md, a, b):
        print('      %s means: %.0f w/s %.1f MB/s, %.0f flush/s, f_await %.2f (max %.2f) ms, r_await %.2f ms, queue %.2f, util %.0f%%' % (
            dev, mean(dev, 'w'), mean(dev, 'mb'), mean(dev, 'f'), mean(dev, 'fa'), max(d[dev]['fa'] for _, d in part),
            mean(dev, 'ra'), mean(dev, 'q'), mean(dev, 'util')))


def show(t, d):
    run = sorted((i for i in at if at[i][0] < t and at[i][1] > t - IVAL), key=lambda i: -(at[i][1] - at[i][0]))
    cmd = {i: c for i, _, c in rows}
    print('  +%4.0f s  w_await %s %.2f %s %.2f %s %.2f ms | %.0f MB/s %.0f w/s util %.0f%% | running %d, longest: %s' % (
        t, md, d[md]['wa'], a, d[a]['wa'], b, d[b]['wa'], d[md]['mb'], d[md]['w'], d[md]['util'], len(run),
        '; '.join(cmd[i].replace('python3 tests/', '').replace('./tests/', '')[:40] for i in run[:5])))


summary('whole gate', samples)
print('12 worst %s samples:' % md)
for t, d in sorted(samples, key=lambda s: -s[1][md]['wa'])[:12]:
    show(t, d)
print('samples with one member over 1 ms and over 3 times the other:')
for t, d in samples:
    x, y = d[a]['wa'], d[b]['wa']
    if max(x, y) > 1 and max(x, y) > 3 * min(x, y):
        show(t, d)
for n in names:
    for i, sec, c in rows:
        if n in c:
            lo, hi = at[i]
            print('== %s (%.1f s, replayed +%.0f to +%.0f s)' % (c[:90], sec, lo, hi))
            summary('   window', during(lo, hi))
            for t, d in during(lo, hi):
                show(t, d)
