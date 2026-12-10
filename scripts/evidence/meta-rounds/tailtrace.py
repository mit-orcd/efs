#!/usr/bin/env python3
"""Where a slow rename() completion gap spends its time. usage: tailtrace.py TRACE_DIR ARM...
Reads TRACE_DIR/armN/done.json (tail.py) and TRACE_DIR/mrN/*.log (probe.py). A slow gap is more than 40 ms above the
arm's median; an ordinary one is within 5 ms of it. For the member that runs the renames (the efsd with the largest
log) prints, per logged step, the mean time per gap in each class, and for the slow gaps the longest silence."""
import bisect, collections, json, re, sys
from pathlib import Path

root = Path(sys.argv[1])
totals = {c: collections.Counter() for c in ('ordinary', 'slow')}
count = collections.Counter()
length = collections.Counter()
longest = collections.Counter()
per_gap = []
waits = {c: [] for c in ('ordinary', 'slow')}
rcs = {c: collections.Counter() for c in ('ordinary', 'slow')}
for arm in sys.argv[2:]:
    logs = sorted((root / ('mr' + arm)).glob('efsd.*.log'), key=lambda p: p.stat().st_size)
    rows = []
    for line in open(logs[-1]):
        f = line.split(None, 2)
        rows.append((int(f[0]), int(f[1]), f[2].strip()))
    rows.sort()
    at = [r[0] for r in rows]
    done = json.loads((root / ('arm' + arm) / 'done.json').read_text())
    ends = sorted(e for e, _ in done)[100:]
    gaps = [b - a for a, b in zip(ends, ends[1:])]
    median = sorted(gaps)[len(gaps) // 2]
    for a, b in zip(ends, ends[1:]):
        g = b - a
        cls = 'slow' if g > median + 40e6 else 'ordinary' if abs(g - median) < 5e6 else None
        if not cls:
            continue
        count[cls] += 1
        length[cls] += g / 1e6
        inside = rows[bisect.bisect_left(at, a):bisect.bisect_left(at, b)]
        steps = collections.Counter()
        one = ('none', 0.0)  # the longest single step on the reply path (TXN_RETIRE, cmd 83, is the finisher's)
        for _, _, text in inside:
            r = re.match(r'inode-rc rc=(-?\d+)', text)
            if r:
                rcs[cls][r.group(1)] += 1
            d = re.search(r'\bus=(\d+)', text)
            if d and (text.startswith('wait ') or text.startswith('fsync ') or
                      (text.startswith('prop ') and ' cmd=6 ' in text)):
                ms = int(d.group(1)) / 1000
                name = text.split()[0] if not text.startswith('prop') else 'DECIDE'
                if name == 'wait':
                    waits[cls].append(ms)
                if ms > one[1]:
                    one = (name, ms)
            m = re.search(r'\bus=(\d+)', text)
            if not m or text.startswith('lockwait'):
                continue
            key = ' '.join(w for w in text.split() if not re.match(r'(idx|us|slept|asked|remote_sent|count|entries|sub|rc)=', w))
            steps[key] += int(m.group(1)) / 1000
        totals[cls].update(steps)
        if cls == 'slow':
            hole = max(zip(inside, inside[1:]), key=lambda p: p[1][0] - p[0][0], default=None)
            if hole:
                strip = lambda t: re.sub(r' (idx|us|fd|len|slept|asked|remote_sent|peer|mine)=\S+', '', t)
                longest[(strip(hole[0][2]), strip(hole[1][2]))] += 1
            per_gap.append((arm, g / 1e6, one))

for c in ('ordinary', 'slow'):
    print('%s gaps: %d, mean %.1f ms' % (c, count[c], length[c] / max(1, count[c])))
print('\nmean ms per gap spent in each logged step (member running the renames), largest difference first')
keys = set(totals['slow']) | set(totals['ordinary'])
diff = lambda k: totals['slow'][k] / max(1, count['slow']) - totals['ordinary'][k] / max(1, count['ordinary'])
for k in sorted(keys, key=diff, reverse=True)[:12]:
    print('%7.1f %7.1f  %s' % (totals['ordinary'][k] / count['ordinary'], totals['slow'][k] / count['slow'], k))
print('\nlongest silence inside each slow gap: events before and after it')
for (x, y), n in longest.most_common(8):
    print('%3d  [%s] -> [%s]' % (n, x, y))

print('\neach slow gap: arm, gap ms, its longest single step and ms, longest first')
for arm, g, (name, ms) in sorted(per_gap, key=lambda r: -r[2][1]):
    print('  %s %6.1f  %-6s %6.1f' % (arm, g, name, ms))
print('\nsingle waits for commit and apply, count by 5 ms bin')
for c in ('ordinary', 'slow'):
    bins = collections.Counter(int(v // 5) * 5 for v in waits[c])
    print('  %-8s %s' % (c, ' '.join('%d:%d' % kv for kv in sorted(bins.items()))))
print('\nnon-OK inode replies (rc: count per gap)')
for c in ('ordinary', 'slow'):
    print('  %-8s %s' % (c, ' '.join('%s: %.2f' % (k, v / count[c]) for k, v in sorted(rcs[c].items()))))

print('\nper arm: median gap, the cohort fsync() as logged, and the store device from /proc/diskstats over the renames')
for arm in sys.argv[2:]:
    logs = sorted((root / ('mr' + arm)).glob('efsd.*.log'), key=lambda p: p.stat().st_size)
    done = json.loads((root / ('arm' + arm) / 'done.json').read_text())
    ends = sorted(e for e, _ in done)[100:]
    sync = sorted(int(re.search(r'us=(\d+)', l).group(1)) / 1000 for l in open(logs[-1])
                  if ' fsync what=cohort entries=8 ' in l and ends[0] <= int(l.split()[0]) <= ends[-1])
    disk = [(int(f[0]), [int(x) for x in f[4:]]) for f in (l.split() for l in open(root / ('disk%s.txt' % arm)))]
    disk = [d for d in disk if ends[0] <= d[0] <= ends[-1]]
    d = [b - a for a, b in zip(disk[0][1], disk[-1][1])]
    secs = (disk[-1][0] - disk[0][0]) / 1e9
    gaps = sorted((b - a) / 1e6 for a, b in zip(ends, ends[1:]))
    q = lambda v, p: v[min(len(v) - 1, int(len(v) * p / 100))]
    print('arm %s: median gap %.1f ms; 8-entry fsync() p50 %.1f p95 %.1f p99 %.1f max %.1f ms (n=%d); device %.0f '
          'flushes/s, %.2f ms per flush, %.1f MB/s written' % (arm, q(gaps, 50), q(sync, 50), q(sync, 95), q(sync, 99),
          sync[-1], len(sync), d[15] / secs, d[16] / max(1, d[15]), d[6] * 512 / 1e6 / secs))
