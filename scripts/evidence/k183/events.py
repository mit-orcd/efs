#!/usr/bin/env python3
"""Where server memory grew in a soak: around other members' stop, restart and
join events, or between them. Post hoc; decides nothing.

    events.py OUT_DIR...        each a soak.py --out directory

From timeline.jsonl: VmRSS every 10 s and the churn events. For each server
process, from age 10 minutes until its own stop, its change is split exactly
into event windows (10 s before a server event on another member until TAIL
after the event ended) and the quiet stretches between. A value at a boundary is
the median of the samples within 15 s. `moved` repeats the split with every
window shifted into quiet time, a control for sawtooth noise.

Each event window that rose 5 MiB or more is then listed with the process's
thread count before and after, from OUT_DIR/k183.jsonl (every 60 s),
OUT_DIR/../samples.txt (every 300 s) or
OUT_DIR/../../<run>-extra/samples10.jsonl (every 10 s)."""
import calendar, collections, json, statistics as st, sys, time
from pathlib import Path

WARM, LEAD, EDGE, STEP = 600, 10, 15, 5.0


def value(points, t):
    near = [v for x, v in points if abs(x - t) <= EDGE]
    return st.median(near) if near else min(points, key=lambda p: abs(p[0] - t))[1]


def split(points, windows, a, b):
    """({True: [MiB, seconds, pieces], False: [...]}, [(start, end, MiB) of each
    window]) of [a, b]; True = inside windows."""
    merged = []
    for s, e in sorted(windows):
        s, e = max(s, a), min(e, b)
        if s >= e:
            continue
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    out, changes = {True: [0.0, 0.0, 0], False: [0.0, 0.0, 0]}, []
    at = a
    for s, e in merged + [[b, b]]:
        for key, x, y in ((False, at, s), (True, s, e)):
            if y > x:
                change = value(points, y) - value(points, x)
                out[key][0] += change
                out[key][1] += y - x
                out[key][2] += 1
                if key:
                    changes.append((x, y, change))
        at = e
    return out, changes


def run(out, tail, shift=0):
    """{member: Counter of sums}, the events, and the rising windows
    [(member, pid, start, end, MiB)]."""
    roles = json.loads((out / 'plateau.json').read_text())['processes']
    series, starts, events = collections.defaultdict(list), {}, []
    for line in open(out / 'timeline.jsonl'):
        r = json.loads(line)
        if r['kind'] == 'rss':
            for item in r['values']:
                pid, kib = item.split(':')
                if roles[pid].startswith('node-'):
                    series[pid].append((r['epoch'], int(kib) / 1024))
        elif r['kind'] in ('churn-start', 'churn-end'):
            e = r['event']
            if r['kind'] == 'churn-start':
                starts[e['at']] = r['epoch']
            elif e['kind'] in ('clean', 'crash', 'add'):
                events.append((starts[e['at']], r['epoch'], e['victim']))
    total, rises = collections.defaultdict(collections.Counter), []
    for pid, points in series.items():
        member = int(roles[pid][5:])
        born, died = points[0][0], points[-1][0]
        own = [s for s, _, v in events if v == member and born < s <= died + 30]
        a, b = born + WARM, min([died] + [s - LEAD for s in own])
        if b - a < 300:
            continue
        windows = [(s - LEAD + shift, e + tail + shift) for s, e, victim in events if victim != member]
        got, changes = split(points, windows, a, b)
        assert abs(got[True][0] + got[False][0] - (value(points, b) - value(points, a))) < 1e-6
        c = total[member]
        rises += [(member, pid, x, y, d) for x, y, d in changes if d >= STEP]
        c['instances'] += 1
        for name, big in (('up', [d for *_, d in changes if d >= STEP]),
                          ('down', [d for *_, d in changes if d <= -STEP])):
            c[name + '_mib'] += sum(big)
            c[name + '_n'] += len(big)
        for name, key in (('event', True), ('quiet', False)):
            c[name + '_mib'] += got[key][0]
            c[name + '_s'] += got[key][1]
            c[name + '_n'] += got[key][2]
    return total, events, rises


def threads(out):
    """{pid: [(epoch, threads)]} from whichever sample file the run kept."""
    got = collections.defaultdict(list)
    every10 = out.parent.parent / (out.parent.name + '-extra') / 'samples10.jsonl'
    if (out / 'k183.jsonl').exists():
        every10 = out / 'k183.jsonl'
    if every10.exists():
        for line in open(every10):
            r = json.loads(line)
            if 'threads' in r:
                got[str(r['pid'])].append((r['t'], r['threads']))
    else:
        for line in open(out.parent / 'samples.txt'):
            f = line.split()
            if f[1] == 'proc':
                got[f[3]].append((calendar.timegm(time.strptime(f[0], '%Y-%m-%dT%H:%M:%SZ')), int(f[9])))
    return got


def self_test():
    points = [(t, t / 360 + (8 if t >= 1000 else 0)) for t in range(0, 3600, 10)]
    got, changes = split(points, [(940, 1120), (2000, 2100)], 0, 3590)
    assert abs(got[True][0] - (8 + 280 / 360)) < .2 and got[True][2] == 2, got
    assert abs(got[False][0] + got[True][0] - (points[-1][1] - points[0][1])) < .2
    assert len(changes) == 2 and abs(changes[0][2] - 8.5) < .2


def main(argv):
    self_test()
    for path in map(Path, argv):
        events = run(path, 120)[1]
        if len(events) < 2:  # no interval between events, so no windows or control to compare
            print(f'\n## {path.parent.name}: {len(events)} server events; nothing to split')
            continue
        gap = st.median(b[0] - a[0] for a, b in zip(events, events[1:]))
        never = sorted({int(r[5:]) for r in json.loads((path / 'plateau.json').read_text())['processes'].values()
                        if r.startswith('node-')} - {v for _, _, v in events if v <= 5})
        print(f'\n## {path.parent.name}: {len(events)} server events, median {gap / 60:.0f} min apart; '
              f'members never stopped: {never or "none"}')
        for tail in (120, 300):
            total = run(path, tail)[0]
            moved = run(path, tail, shift=int(gap / 2))[0]
            print(f'\nevent window ends {tail} s after the event; MiB (and MiB/h)')
            print('| member | processes | quiet h | quiet growth | event windows | event h | event growth '
                  '| windows rising 5 MiB or more | falling 5 MiB or more | moved: window growth | moved: other |')
            print('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |')
            rate = lambda c, k: f"{c[k + '_mib']:+.1f} ({c[k + '_mib'] / c[k + '_s'] * 3600:+.1f})" if c[k + '_s'] else '-'
            for m, c in sorted(total.items()):
                print(f"| {m} | {c['instances']} | {c['quiet_s'] / 3600:.2f} | {rate(c, 'quiet')} | {c['event_n']} "
                      f"| {c['event_s'] / 3600:.2f} | {rate(c, 'event')} "
                      f"| {c['up_mib']:+.1f} in {c['up_n']} | {c['down_mib']:+.1f} in {c['down_n']} "
                      f"| {rate(moved[m], 'event')} | {rate(moved[m], 'quiet')} |")
            # Counter addition drops negative totals, so sum by key.
            s, f = (collections.Counter({k: sum(c[k] for c in d.values()) for k in set().union(*d.values())})
                    for d in (total, moved))
            print(f"| all | {s['instances']} | {s['quiet_s'] / 3600:.2f} | {rate(s, 'quiet')} | {s['event_n']} "
                  f"| {s['event_s'] / 3600:.2f} | {rate(s, 'event')} "
                  f"| {s['up_mib']:+.1f} in {s['up_n']} | {s['down_mib']:+.1f} in {s['down_n']} "
                  f"| {rate(f, 'event')} | {rate(f, 'quiet')} |")
        print('\nevent windows (120 s tail) rising 5 MiB or more: member, MiB, threads before -> after')
        seen = threads(path)
        for member, pid, x, y, d in run(path, 120)[2]:
            before = [n for t, n in seen[pid] if t <= x]
            after = [n for t, n in seen[pid] if t >= y]
            print(f'  {member} {d:+.1f} ' + (f'{before[-1]} -> {after[0]}' if before and after else 'no thread sample'))


if __name__ == '__main__':
    main(sys.argv[1:])
