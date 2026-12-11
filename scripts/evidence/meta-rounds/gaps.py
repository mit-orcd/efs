#!/usr/bin/env python3
"""K301: usage: gaps.py OUT... (run.py outputs with ac_* operations). For each call right after close(): the parked
LOOKUP's idle time (its first thread's last reply to the first send of the thread that resumed it), when the RELEASE
replied (ms from the call's start), and the RPCs the call's own FUSE requests sent."""
import re, sys, bisect, statistics
from pathlib import Path
for run in sys.argv[1:]:
    mr = Path(run) / 'mr'
    fuse = []
    for p in mr.glob('efs-fuse.*.log'):
        for l in p.read_text(errors='replace').splitlines():
            a = l.split(' ', 2)
            if len(a) == 3 and a[0].isdigit():
                fuse.append((int(a[0]), int(a[1]), a[2]))
    fuse.sort()
    ts = [r[0] for r in fuse]
    marks = {}
    for l in (mr / 'driver.0.log').read_text().splitlines():
        m = re.match(r'(\d+) 0 op (begin|end) (ac_\w+) i=(\d+)(?: warm=(\d))?', l)
        if m:
            e = marks.setdefault((m[3], int(m[4])), {})
            e[m[2]] = int(m[1])
            if m[5]:
                e['warm'] = int(m[5])
    res = {}
    for (op, i), e in marks.items():
        if e.get('warm') or 'end' not in e:
            continue
        rows = fuse[bisect.bisect_left(ts, e['begin'] - 2_000_000):bisect.bisect_right(ts, e['end'])]
        lookups, release, released = [], {}, None
        for t, tid, s in rows:
            m = re.match(r'fuse dev unique: (\d+), opcode: (\w+)', s)
            if m:
                if m[2] == 'LOOKUP' and t >= e['begin']:
                    lookups.append((m[1], tid, t))
                if m[2] == 'RELEASE':
                    release[m[1]] = tid
                continue
            m = re.match(r'fuse +unique: (\d+),', s)
            if m and m[1] in release:
                released = t
        gap = None
        for uniq, tid, t0 in lookups:
            done = next(((t, th) for t, th, s in rows if t > t0 and re.match(r'fuse +unique: %s,' % uniq, s)), None)
            if done and done[1] != tid:  # answered by another thread: it parked
                first = next(t for t, th, s in rows if t > t0 and th == done[1] and s.startswith('send '))
                last = max(t for t, th, s in rows if t0 < t < first and th == tid and s.startswith('recv '))
                gap = ((first - last) / 1e6, (last - e['begin']) / 1e6, (first - e['begin']) / 1e6,
                       (released - e['begin']) / 1e6 if released else None)
        # RPCs the call's own FUSE requests sent: every send on a thread between its request and its reply
        # (the parked LOOKUP: both threads).
        own, open_reqs = 0, {}
        for t, tid, s in rows:
            if t < e['begin']:
                continue
            m = re.match(r'fuse dev unique: (\d+), opcode: (LOOKUP|SETATTR|RENAME2?|UNLINK|GETATTR)\b', s)
            if m:
                open_reqs[m[1]] = (tid, t)
        for uniq, (tid, t0) in open_reqs.items():
            t1, th = next(((t, th) for t, th, s in rows if t > t0 and re.match(r'fuse +unique: %s,' % uniq, s)), (e['end'], tid))
            if th == tid:
                own += sum(1 for t, x, s in rows if t0 < t < t1 and x == tid and s.startswith('send '))
            else:
                first = next(t for t, x, s in rows if t > t0 and x == th and s.startswith('send '))
                own += sum(1 for t, x, s in rows if s.startswith('send ') and ((x == tid and t0 < t < first) or (x == th and first <= t < t1)))
        res.setdefault(op, []).append((gap, (e['end'] - e['begin']) / 1e6, own))
    for op, v in res.items():
        g = [x[0] for x in v if x[0]]
        med = lambda k: statistics.median(a[k] for a in g if a[k] is not None) if g else 0
        print('own RPCs p50 %g' % statistics.median(x[2] for x in v), end=' | ')
        print('%s %-10s calls=%d parked=%d idle_ms p50=%.1f max=%.1f | parked at %.1f, resumed at %.1f, RELEASE replied at %.1f (p50) | wall p50 %.1f' % (
            run, op, len(v), len(g), med(0), max((a[0] for a in g), default=0), med(1), med(2), med(3),
            statistics.median(x[1] for x in v)))
