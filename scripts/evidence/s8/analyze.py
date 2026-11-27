#!/usr/bin/env python3
"""Per-instance memory analysis of a finished soak: analyze.py OUT_DIR

Reads OUT_DIR (soak.py --out): plateau.json, rss-quiet-*.txt, timeline.jsonl
and logs/n*.log. Read-only; prints the tables of the rehearsal page. An
"instance" is one process from its start to its end; age counts from its
first RSS sample. Also reads OUT_DIR/../samples.txt (sample.sh). Needs Python
3.10 or later."""
import calendar, collections, json, re, statistics as st, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rss_plateau import from_ps

out = Path(sys.argv[1])
report = json.loads((out / 'plateau.json').read_text())
roles = report['processes']
series, born_by, kind = collections.defaultdict(list), {}, 'initial'
for line in open(out / 'timeline.jsonl'):
    r = json.loads(line)
    if r['kind'] == 'rss':
        for item in r['values']:
            pid, kib = item.split(':')
            born_by.setdefault(pid, kind)
            series[pid].append((r['epoch'], int(kib) / 1024))
    elif r['kind'] == 'churn-start':
        kind = r['event']['kind']
t0 = min(s[0][0] for s in series.values())


def median(pid, lo, hi):
    """Median MiB of an instance between two ages (s); None unless covered."""
    s = series[pid]
    born = s[0][0]
    if s[-1][0] - born < hi - 30:
        return None
    return st.median(v for t, v in s if lo <= t - born < hi)


def slope_growth(pts):
    n = len(pts)
    mt, mk = sum(t for t, _ in pts) / n, sum(k for _, k in pts) / n
    return (sum((t - mt) * (k - mk) for t, k in pts) / sum((t - mt) ** 2 for t, _ in pts)
            * (pts[-1][0] - pts[0][0]))


windows = collections.defaultdict(list)
for w in report['windows']:
    if w['verdict'] == 'NOTRUN':
        continue
    pts = from_ps(out / w['path'])[w['pid']]
    first = int((out / w['path']).read_text().split()[0])
    sel = [p for p in pts if p[0] >= pts[0][0] + 120]
    third = sel[len(sel) * 2 // 3:]
    peak = max(k for _, k in sel)
    n = len(sel)
    mid = [k for _, k in sel[n // 3:n * 2 // 3]]
    windows[w['pid']].append(dict(
        w, span=third[-1][0] - third[0][0], age=max(0, first - series[w['pid']][0][0]), mib=third[-1][1] / 1024 - third[0][1] / 1024,
        fit=100 * slope_growth(third) / peak,
        med=100 * (st.median(k for _, k in third) - st.median(mid)) / peak))
assessed = [w for ws in windows.values() for w in ws]
assert all(abs(w['mib'] * 1024 - (w['growth_pct'] * w['peak'] / 100)) < 1 for w in assessed), 'rule not reproduced'

print('## Failing windows')
print('| window | role (PID) | instance started by | age at window start, min | peak MiB | rule: MiB / % '
      '| fitted % | later windows, same instance (rule %) |')
for pid, ws in windows.items():
    for i, w in enumerate(ws):
        if w['verdict'] == 'FAIL':
            later = ', '.join(f"{x['growth_pct']:+.1f}" for x in ws[i + 1:]) or 'none'
            print(f"| {w['path'][10:13]} | {w['role']} ({pid}) | {born_by[pid]} | {w['age'] / 60:.0f} | {w['peak'] / 1024:.1f} "
                  f"| {w['mib']:+.1f} / {w['growth_pct']:+.1f} | {w['fit']:+.1f} | {later} |")

print('\n## The same 97 windows, three ways of measuring last-third growth')
for key, label in (('growth_pct', 'rule (last sample - first sample)'), ('fit', 'least-squares fit x span'),
                   ('med', 'median(last third) - median(middle third)')):
    print(f"| {label} | {sum(w[key] > 5 for w in assessed)} | {sum(w[key] < -5 for w in assessed)} |")
fails = [w for w in assessed if w['verdict'] == 'FAIL']
last = [ws[-1]['verdict'] for ws in windows.values() if any(w['verdict'] == 'FAIL' for w in ws)]
print(f"failing windows by age: <=2 min {sum(w['age'] <= 120 for w in fails)}, "
      f"2-20 min {sum(120 < w['age'] < 1200 for w in fails)}, >=20 min {sum(w['age'] >= 1200 for w in fails)}; "
      f"instances with a FAIL: {len(last)}, last window PASS in {last.count('PASS')}")

members = [w for w in assessed if w['role'].startswith('node')]
need = {n: [0.05 * w['peak'] / 1024 / w['span'] * 3600 for w in ws]
        for n, ws in (('members', members), ('mounts', [w for w in assessed if w not in members]))}
print('smallest growth the rule can fail, MiB/h: ' + ', '.join(
    f'{n} median {st.median(v):.0f} ({min(v):.0f}-{max(v):.0f})' for n, v in need.items())
    + f"; last-third span median {st.median(w['span'] for w in assessed):.0f} s")

noise = collections.defaultdict(list)  # |10 s step| inside what the rule reads
for w in assessed:
    if w['role'].startswith('node'):
        pts = from_ps(out / w['path'])[w['pid']]
        sel = [k / 1024 for t, k in pts if t >= pts[0][0] + 120]
        noise[w['pid']] += [abs(b - a) for a, b in zip(sel, sel[1:])]
p95 = {pid: sorted(v)[int(len(v) * .95)] for pid, v in noise.items()}
ratio = [p95[w['pid']] / (0.05 * w['peak'] / 1024) for w in members]
print(f"members, assessed window samples: p95 10 s step per instance {min(p95.values()):.1f}-{max(p95.values()):.1f} MiB; "
      f"5 % of window peak {min(0.05 * w['peak'] / 1024 for w in members):.1f}-{max(0.05 * w['peak'] / 1024 for w in members):.1f} MiB; "
      f"p95 step at or above 5 % of peak in {sum(r >= 1 for r in ratio)} of {len(ratio)} windows")

print('\n## Instances: median MiB by age (10 min blocks), 10 s noise, 5 % of peak')
print('| role (PID) | started by, at min | life min | blocks | median / p95 10 s step MiB | 5 % of peak MiB | first to last block MiB/h |')
for pid, s in series.items():
    life = s[-1][0] - s[0][0]
    if life < 600:
        continue
    blocks = [median(pid, a, a + 600) for a in range(0, int(life + 30) - 599, 600)]
    steps = sorted(abs(b[1] - a[1]) for a, b in zip(s, s[1:]))
    print(f"| {roles[pid]} ({pid}) | {born_by[pid]}, {(s[0][0] - t0) / 60:.0f} | {life / 60:.0f} | "
          + ' '.join(f'{v:.1f}' for v in blocks)
          + f" | {st.median(steps):.1f} / {steps[int(len(steps) * .95)]:.1f} | {0.05 * max(v for _, v in s):.1f} | "
          + (f'{(blocks[-1] - blocks[0]) * 6 / (len(blocks) - 1):+.1f} |' if len(blocks) > 1 else '- |'))

print('\n## Repeat instances of one role at the same age (35-45 min median, MiB)')
same = collections.defaultdict(list)
for pid, s in series.items():
    v = median(pid, 2100, 2700)
    if v is not None:
        same[roles[pid]].append((round((s[0][0] - t0) / 60), round(v, 1)))
for role in sorted(same):
    print(f'| {role} |', ', '.join(f'{v} (born min {b})' for b, v in same[role]), '|')

print('\n## Long instances: consecutive 30 min medians after age 60 min')
for pid, s in series.items():
    life = s[-1][0] - s[0][0]
    v = [median(pid, a, a + 1800) for a in range(3600, int(life + 30) - 1799, 1800)]
    if len(v) >= 2:
        print(f"| {roles[pid]} ({pid}) |", ' '.join(f'{x:.1f}' for x in v), '|')


def change(pid, t):
    """MiB: median of the 1..6 min after t minus the 4 min before."""
    pre = [v for u, v in series[pid] if t - 240 <= u < t - 5]
    post = [v for u, v in series[pid] if t + 60 <= u < t + 360]
    if len(pre) < 20 or len(post) < 28:
        return None
    return st.median(post) - st.median(pre)


print('\n## Members 1-4: memory change around a logged leadership gain')
gains, quiet = [], []
for node in range(1, 5):
    times = []
    for line in open(out / 'logs' / f'n{node}.log', errors='replace'):
        m = re.match(r'(\S+?)(\.\d+)?Z raft: group=(\d) became leader', line)
        if m:
            times.append((calendar.timegm(time.strptime(m[1], '%Y-%m-%dT%H:%M:%S')), m[3]))
    for pid, s in series.items():
        if roles[pid] != f'node-{node}':
            continue
        moments = []  # two groups gained within a minute are one observation
        for t, g in times:
            if moments and t - moments[-1][0] <= 60:
                moments[-1][1].append(g)
            else:
                moments.append((t, [g]))
        for t, groups in moments:
            d = change(pid, t)
            if d is not None:
                gains.append(d)
                print(f"| node-{node} ({pid}) | group {'+'.join(groups)} | age {(t - s[0][0]) / 60:.0f} min | {d:+.1f} |")
        t = s[0][0] + 300
        while t < s[-1][0]:
            d = change(pid, t)
            if d is not None and all(abs(t - u) > 420 for u, _ in times):
                quiet.append(d)
            t += 300
print(f'leadership gains: n={len(gains)} median {st.median(gains):+.1f} MiB; '
      f'other times: n={len(quiet)} median {st.median(quiet):+.1f} MiB')

print('\n## Restart spikes: instances that ever sampled above 70 MiB (members only)')
print('| role (PID) | born min | first / max MiB | seconds from first sample until below 70 MiB |')
for pid, v in series.items():
    if roles[pid].startswith('node') and max(k for _, k in v) > 70:
        high = max(t for t, k in v if k > 70) - v[0][0]
        print(f"| {roles[pid]} ({pid}) | {(v[0][0] - t0) / 60:.0f} | {v[0][1]:.1f} / {max(k for _, k in v):.1f} | "
              f"{high:.0f}{' (to its end)' if v[-1][1] > 70 else ''} |")

print('\n## Proposed repeat-instance check: last instance minus median of earlier ones (35-45 min, MiB)')
for role in sorted(same):
    vals = [v for _, v in same[role]]
    if len(vals) >= 2:
        print(f'| {role} | {vals[-1] - st.median(vals[:-1]):+.1f} |')

print('\n## Member activity while growing (instances of 40 minutes or more)')
sampled = collections.defaultdict(list)  # sample.sh: PID -> (RSS KiB, threads, fds)
for line in open(out.parent / 'samples.txt'):
    f = line.split()
    if f[1] == 'proc':
        sampled[f[3]].append((int(f[5]), int(f[9]), int(f[11])))
logs = {}
for node in range(1, 8):
    logs[node] = []
    for line in open(out / 'logs' / f'n{node}.log', errors='replace'):
        m = re.match(r'(\d{4}-\d\d-\d\dT[\d:]{8})\S*Z (\S+ \S*)', line)
        if m:
            logs[node].append((calendar.timegm(time.strptime(m[1], '%Y-%m-%dT%H:%M:%S')),
                               re.sub(r'\d+', 'N', m[2]), line))


def corr(a, b):
    if len(a) < 3 or len(set(a)) < 2 or len(set(b)) < 2:
        return None
    return st.correlation(a, b)


print('| role (PID) | MiB first -> last 10 min | r(RSS, memtable bytes), 1 min | r(RSS, L1 tables) | threads first -> last '
      '| r(RSS, threads), 300 s |')
rt, rm, steps = [], [], {'node 1-4': [], 'node 5-7': []}
for pid, s in series.items():
    born, end = s[0][0], s[-1][0]
    if not roles[pid].startswith('node') or end - born < 2400:
        continue
    kv = [(t, dict(re.findall(r'(\w+)=(\d+)', line))) for t, k, line in logs[int(roles[pid][5:])]
          if k.startswith('kv-obs') and born <= t <= end]
    pairs = collections.defaultdict(list)
    for a in range(0, int(end - born), 60):
        rss = [v for t, v in s if born + a <= t < born + a + 60]
        near = [d for t, d in kv if born + a <= t < born + a + 60]
        if rss and near:
            for key in ('mt_bytes', 'l1'):
                pairs[key].append((st.median(rss), st.median(int(d[key]) for d in near)))
    r = {k: corr([x for x, _ in v], [y for _, y in v]) for k, v in pairs.items()}
    th = sampled[pid]
    c = corr([x[0] for x in th], [x[1] for x in th])
    # 300 s changes: removes the common upward trend of both series
    steps['node 1-4' if int(roles[pid][5:]) <= 4 else 'node 5-7'] += [
        ((b[0] - a[0]) / 1024, b[1] - a[1]) for a, b in zip(th, th[1:])]
    if c is not None:
        rt.append(c)
    if r.get('mt_bytes') is not None:
        rm.append(r['mt_bytes'])
    show = lambda x: '-' if x is None else f'{x:+.2f}'
    print(f"| {roles[pid]} ({pid}) | {median(pid, 0, 600):.0f} -> {st.median(v for t, v in s if t > end - 600):.0f} "
          f"| {show(r.get('mt_bytes'))} | {show(r.get('l1'))} | {th[0][1]} -> {th[-1][1]} | {show(c)} |")
print(f'r(RSS, memtable): {min(rm):+.2f} to {max(rm):+.2f}; r(RSS, threads): median {st.median(rt):+.2f}, '
      f'{min(rt):+.2f} to {max(rt):+.2f}, above +0.5 in {sum(x > .5 for x in rt)} of {len(rt)}')

for group, v in steps.items():
    x, y = [t for _, t in v], [m for m, _ in v]
    print(f'{group}: 300 s changes n={len(v)}, r(dRSS, dthreads) {st.correlation(x, y):+.2f}, '
          f'slope {st.linear_regression(x, y).slope:.2f} MiB per thread')

print('\n## Log line kinds, mean count per 5 min before and after a leadership gain (members 1-4)')
before, after, count = collections.Counter(), collections.Counter(), 0
for node in range(1, 5):
    moments = []
    for t, _, line in logs[node]:
        if 'became leader' in line and t - logs[node][0][0] >= 300 and (not moments or t - moments[-1] > 60):
            moments.append(t)
    for g in moments:
        count += 1
        for t, k, _ in logs[node]:
            if g - 300 <= t < g + 300:
                (before if t < g else after)[k] += 1
print(f'gains: {count}')
for k in sorted(set(before) | set(after), key=lambda k: before[k] - after[k]):
    if abs(after[k] - before[k]) >= 3 * count:
        print(f'| {k} | {before[k] / count:.1f} | {after[k] / count:.1f} |')

print('\n## Log line kinds of members 5-7 over the whole run')
for node in (5, 6, 7):
    print(f'| member {node} |', ', '.join(f'{k} x{v}' for k, v in
          collections.Counter(k for _, k, _ in logs[node]).most_common(10)), '|')

