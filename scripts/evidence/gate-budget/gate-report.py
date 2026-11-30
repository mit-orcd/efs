#!/usr/bin/env python3
"""gate-report.py GATEDIR [LO HI]: disk, dirty pages and writers while the wrapped commands ran
(gate-sampled.sh). With LO HI, also every md0 sample and each writer between those seconds of the gate."""
import collections, os, re, statistics as st, sys, time, datetime
G = sys.argv[1]
t0 = float(open(G + '/start').readline())
win = []
for l in open(G + '/windows.txt'):
    p = l.split()
    real = float(p[3]); win.append((float(p[0]), float(p[0]) + real, real, float(p[4]) + float(p[5]), p[1], ' '.join(p[6:])))
io = []   # (time, dev, {col: value})
hdr = None; now = None
for l in open(G + '/iostat.txt'):
    p = l.split()
    if not p: continue
    if re.match(r'\d{4}-\d\d-\d\dT', p[0]): now = datetime.datetime.strptime(p[0][:19], '%Y-%m-%dT%H:%M:%S').astimezone().timestamp() if len(p[0]) < 20 else datetime.datetime.fromisoformat(p[0][:19] + p[0][19:22] + ':' + p[0][-2:]).timestamp()
    elif p[0].startswith('Device'): hdr = p
    elif hdr and now: io.append((now, p[0], dict(zip(hdr[1:], map(float, p[1:])))))
mem = [tuple(map(float, l.split('\t')[:4])) for l in open(G + '/mem.tsv')]
wr = [l.rstrip('\n').split('\t') for l in open(G + '/writers.tsv')]
def stats(a, b, label):
    d = [x for t, dev, x in io if dev == 'md0' and a - 1 <= t <= b + 2]
    m = [x for x in mem if a - 1 <= x[0] <= b + 1]
    med = lambda k: st.median(x[k] for x in d) if d else float('nan')
    mx = lambda k: max(x[k] for x in d) if d else float('nan')
    print('%-34s md0 n=%d MB/s med %.0f max %.0f | w/s med %.0f | w_await ms med %.2f max %.2f | util med %.0f | Dirty MiB med %.0f max %.0f | Writeback max %.0f | load %.1f' % (
        label, len(d), med('wkB/s') / 1000, mx('wkB/s') / 1000, med('w/s'), med('w_await'), mx('w_await'), med('%util'),
        st.median(x[1] for x in m) / 1024 if m else 0, max((x[1] for x in m), default=0) / 1024, max((x[2] for x in m), default=0) / 1024, st.median(x[3] for x in m) if m else 0))
end = float(open(G + '/start').read().split('\n')[2])
print('gate wall %.0f s' % (end - t0))
for a, b, real, cpu, rc, c in win:
    print('+%.0f s: %.2f s (cpu %.2f) %s %s' % (a - t0, real, cpu, rc, c))
stats(t0, end, 'whole gate')
for k in range(int((end - t0) // 120) + 1):
    stats(t0 + 120 * k, min(end, t0 + 120 * k + 119), 'minutes %d-%d' % (2 * k, 2 * k + 2))
a = min(w[0] for w in win); b = max(w[1] for w in win)
stats(a, b, 'the wrapped commands window')
print('== bytes written by this user\'s processes inside that window, by TMPDIR case and program (MiB)')
acc = collections.Counter()
for t, p, d, tm, a_, cwd in wr:
    if a - 2 <= float(t) <= b + 2 and a_.strip() not in ('python3 -', '/usr/bin/python3 -') and not a_.startswith(('bash ', 'make ')):
        # a parent's /proc io counters absorb each reaped child's: the runner and shells are left out
        acc[(tm, ' '.join(a_.split()[:3])[:90])] += int(d)
for (tm, c), n in acc.most_common(14): print('%7.0f  %s  %s' % (n / 2**20, tm, c))
print('sum %.0f MiB' % (sum(acc.values()) / 2**20))
if sys.argv[2:]:
    lo, hi = map(float, sys.argv[2:4])
    print('== md0 samples from +%.0f to +%.0f s: MB/s, writes/s, write await ms, %% busy' % (lo, hi))
    for t, dev, x in io:
        if dev == 'md0' and lo <= t - t0 <= hi:
            print('+%.0f %4.0f %6.0f %6.2f %4.0f' % (t - t0, x['wkB/s'] / 1000, x['w/s'], x['w_await'], x['%util']))
    acc = collections.defaultdict(list)
    for t, p, d, tm, a_, cwd in wr:
        if lo <= float(t) - t0 <= hi and a_.strip() not in ('python3 -', '/usr/bin/python3 -') and not a_.startswith(('bash ', 'make ')):
            acc[(tm, ' '.join(a_.split()[:2])[-70:])].append((float(t) - t0, int(d)))
    print('== writers in those seconds (MiB, first and last sample)')
    for (tm, c), v in sorted(acc.items(), key=lambda kv: -sum(d for _, d in kv[1]))[:12]:
        print('%5.0f +%.0f..+%.0f %s %s' % (sum(d for _, d in v) / 2**20, min(v)[0], max(v)[0], tm, c))
