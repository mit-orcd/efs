#!/usr/bin/env python3
"""Fitted-slope reading of a soak's memory: slopes.py OUT_DIR [SAMPLES10_JSONL]

OUT_DIR is soak.py --out. Without SAMPLES10_JSONL (sample10.py) the series come
from timeline.jsonl and thread counts from OUT_DIR/../samples.txt (every 300 s,
nearest sample). Read-only. Needs Python 3.10 or later.

W (window check): every window rss_plateau judges (>=360 s after 120 s warm-up),
least-squares slope of the remaining samples against a threshold that sample
noise would exceed about once in 700 windows.
H (long-horizon check): per instance, 5 minute medians from age 60 minutes,
fitted slope with a 95 % interval widened for lag-1 autocorrelation, raw and
with a fixed memory-per-thread term removed. Constants were measured on the
Nov 27 run of ced200c52 and fixed before the second run started."""
import calendar, collections, json, math, random, re, statistics as st, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rss_plateau import from_ps

SIGMA, RHO, K = 1.4, 0.4, 3          # window noise: members 1-4 medians
LIMIT = 2.0                          # H threshold, MiB/h
LONG = 11                            # complete 5 min blocks needed after age 60 min
T95 = [12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20, 2.18, 2.16,
       2.14, 2.13, 2.12, 2.11, 2.10, 2.09, 2.09, 2.08, 2.07, 2.07, 2.06, 2.06, 2.06,
       2.05, 2.05, 2.05, 2.04]


def per_thread(role):
    if role.startswith('client'):
        return 0.0
    return 0.23 if int(role[5:]) <= 4 else 0.17


def fit(points):
    """(slope per hour, low, high) of [(seconds, MiB)], at least three points."""
    xs, ys = [t / 3600 for t, _ in points], [v for _, v in points]
    line = st.linear_regression(xs, ys)
    res = [y - (line.slope * x + line.intercept) for x, y in zip(xs, ys)]
    square = sum(r * r for r in res)
    sxx = sum((x - st.mean(xs)) ** 2 for x in xs)
    rho = sum(a * b for a, b in zip(res, res[1:])) / square if square else 0
    rho = min(0.9, max(0.0, rho))
    df = len(points) - 2
    half = ((T95[df - 1] if df <= len(T95) else 1.96) * math.sqrt(square / df / sxx)
            * math.sqrt((1 + rho) / (1 - rho)))
    return line.slope, line.slope - half, line.slope + half


def blocks(series, born, start):
    """5 minute medians [(age s, MiB, threads)] of complete blocks from age start."""
    out, end, a = [], series[-1][0] - born, start
    while a + 300 <= end + 10:
        inside = [(v, n) for t, v, n in series if a <= t - born < a + 300]
        if inside:
            out.append((a + 150, st.median(v for v, _ in inside), st.median(n for _, n in inside)))
        a += 300
    return out


def leak(role, b):
    """The LEAK condition on blocks: raw and threads-removed lower bounds, and
    the threads-removed slope of the last hour, all above the limit."""
    c = per_thread(role)
    adj = [(a, v - c * n) for a, v, n in b]
    return (fit([(a, v) for a, v, _ in b])[1] > LIMIT and fit(adj)[1] > LIMIT
            and fit(adj[-12:])[0] > LIMIT)


def judge(role, series, gains=()):
    """H for one instance [(epoch, MiB, threads)]; None unless long enough.
    gains: epochs at which this process was seen to gain a Raft leadership."""
    b = blocks(series, series[0][0], 3600)
    if len(b) < LONG:
        return None
    c = per_thread(role)
    raw = fit([(a, v) for a, v, _ in b])
    adj = fit([(a, v - c * n) for a, v, n in b])
    tail = fit([(a, v - c * n) for a, v, n in b[-12:]])[0]
    threads = fit([(a, n) for a, _, n in b[-12:]])[0]
    born = series[0][0]
    late = [g - born for g in gains if 3300 <= g - born <= series[-1][0] - born]
    if leak(role, b):
        # A leadership gain is a step, not a slope: the growth must go on after it.
        after = [x for x in b if not late or x[0] - 150 >= max(late) + 300]
        verdict = 'LEAK' if len(after) >= 6 and leak(role, after) else 'UNRESOLVED'
    elif raw[2] < LIMIT:
        verdict = 'BELOW'
    elif raw[1] > LIMIT and adj[2] < LIMIT:
        verdict = 'THREADS'
    else:
        verdict = 'UNRESOLVED'
    return dict(raw=raw, adj=adj, tail=tail, threads=threads, verdict=verdict, n=len(b))


def self_test():
    rnd = random.Random(1)
    make = lambda rate, tr: [(t, 40 + rate * t / 3600 + rnd.gauss(0, 1),
                              60 + tr * t / 3600) for t in range(0, 3 * 3600, 10)]
    assert judge('node-1', make(0, 0))['verdict'] == 'BELOW'
    assert judge('node-1', make(6, 0))['verdict'] == 'LEAK'
    assert judge('node-1', make(0.23 * 30, 30))['verdict'] == 'THREADS'
    assert judge('node-1', make(0, 0)[:600]) is None
    assert judge('node-1', make(0, -30))['verdict'] != 'LEAK'  # threads fall, memory flat
    step = [(t, v + (7 if t >= 5400 else 0), n) for t, v, n in make(0, 0)[:720]]
    assert judge('node-1', step, [5400])['verdict'] == 'UNRESOLVED'
    assert judge('node-1', make(8, 0), [5400])['verdict'] == 'LEAK'


def load(out, sample10):
    series, born = collections.defaultdict(list), {}
    if sample10:
        for line in open(sample10):
            r = json.loads(line)
            if r['role'].startswith('n'):
                role = 'node-' + r['role'][1:]
            else:
                role = 'client-' + re.search(r'mnt-(?:final-)?(\d)', r['role'])[1]
            series[(role, f"{r['pid']}.{r['start']}")].append((r['t'], r['rss'] / 1024, r['threads']))
    else:
        roles = json.loads((out / 'plateau.json').read_text())['processes']
        threads = collections.defaultdict(list)
        for line in open(out.parent / 'samples.txt'):
            f = line.split()
            if f[1] == 'proc':
                threads[f[3]].append((calendar.timegm(time.strptime(f[0], '%Y-%m-%dT%H:%M:%SZ')), int(f[9])))
        for line in open(out / 'timeline.jsonl'):
            if '"kind": "rss"' in line:
                r = json.loads(line)
                for item in r['values']:
                    pid, kib = item.split(':')
                    near = min(threads[pid], key=lambda x: abs(x[0] - r['epoch']), default=(0, 0))[1]
                    series[(roles[pid], pid)].append((r['epoch'], int(kib) / 1024, near))
    return series


def leader_gains(out, sample10):
    """{node role: [epoch]} from the members' rate-limited "became leader" lines
    and, when sample10.py ran, from raft-status turning LEADER."""
    gains = collections.defaultdict(list)
    for path in (out / 'logs').glob('n*.log'):
        for line in open(path, errors='replace'):
            m = re.match(r'(\S{19})\S*Z raft: group=\d became leader', line)
            if m:
                gains['node-' + path.stem[1:]].append(calendar.timegm(time.strptime(m[1], '%Y-%m-%dT%H:%M:%S')))
    status = Path(sample10).with_name('raft-status.txt') if sample10 else None
    if status and status.exists():
        leading, when, node = set(), 0, ''
        for line in open(status):
            head = re.match(r'== (\d+) n(\d)', line)
            group = re.match(r'\s+group (\d+) hosted=\d role=(\S+)', line)
            if head:
                when, node = int(head[1]), 'node-' + head[2]
            elif group:
                key = (node, group[1])
                if group[2] == 'LEADER' and key not in leading:
                    gains[node].append(when)
                leading.add(key) if group[2] == 'LEADER' else leading.discard(key)
    return gains


def windows(out):
    over, rows, by = [], 0, collections.defaultdict(list)
    report = json.loads((out / 'plateau.json').read_text())
    for w in report['windows']:
        if w['verdict'] == 'NOTRUN':
            continue
        pts = from_ps(out / w['path'])[w['pid']]
        sel = [(t, k / 1024) for t, k in pts if t >= pts[0][0] + 120]
        xs = [t for t, _ in sel]
        slope = st.linear_regression(xs, [v for _, v in sel]).slope * 3600
        sxx = sum((x - st.mean(xs)) ** 2 for x in xs)
        limit = K * SIGMA * math.sqrt((1 + RHO) / (1 - RHO)) * 3600 / math.sqrt(sxx)
        rows += 1
        by[w['pid']].append(slope > limit)
        if slope > limit:
            over.append((w['path'][10:13], w['role'], slope, limit, w['verdict']))
    print(f"## W: {rows} windows; present rule fails {sum(w['verdict'] == 'FAIL' for w in report['windows'])}; "
          f'fitted slope above threshold {len(over)}; two consecutive windows of one instance above it '
          f'{sum(a and b for v in by.values() for a, b in zip(v, v[1:]))}')
    for path, role, slope, limit, verdict in over:
        print(f'| {path} | {role} | {slope:.1f} | {limit:.1f} | present rule {verdict} |')


def main():
    self_test()
    out = Path(sys.argv[1])
    sample10 = sys.argv[2] if len(sys.argv) > 2 else None
    windows(out)
    series = load(out, sample10)
    t0 = min(s[0][0] for s in series.values())
    interval = lambda f: f'{f[0]:+.1f} [{f[1]:+.1f}, {f[2]:+.1f}]'
    print('\n## Instances of 30 minutes or more, MiB/h [95 %]')
    print('| role (PID) | start min | life min | from age 10 min | H: from age 60 min | H: threads removed '
          '| last hour, threads removed | threads/h, last hour | H verdict |')
    verdicts = collections.defaultdict(list)  # role -> [(life, verdict)]
    gains = leader_gains(out, sample10)
    for (role, pid), s in sorted(series.items(), key=lambda kv: (kv[0][0], kv[1][0][0])):
        life = s[-1][0] - s[0][0]
        if life < 1800 - 30:
            continue
        early = [(a, v) for a, v, _ in blocks(s, s[0][0], 600)]
        h = judge(role, s, gains.get(role, ()))
        if h:
            verdicts[role].append((life, h['verdict']))
        print(f'| {role} ({pid}) | {(s[0][0] - t0) / 60:.0f} | {life / 60:.0f} | {interval(fit(early))} | '
              + (f"{interval(h['raw'])} | {interval(h['adj'])} | {h['tail']:+.1f} | {h['threads']:+.1f} | {h['verdict']} |"
                 if h else '- | - | - | - | - |'))
    print('\n## H by role (any LEAK, else the longest judged instance)')
    for role in sorted({r for r, _ in series}):
        v = verdicts.get(role)
        print(f"| {role} | {'NOTRUN' if not v else 'LEAK' if any(x == 'LEAK' for _, x in v) else max(v)[1]} |")


if __name__ == '__main__':
    main()
