#!/usr/bin/env python3
"""K397: classify failed fsync() calls over 31 s from a mount log with timed.py + exchanges.py stamps.
Usage: classify.py 'GLOB of mount logs', e.g. 'st*/c-*/mnt1-*.log'. Movement = an ADMIT (cmd 39) answered OK, the only OK in these
stamps that raises the call's record (rpc_put_ticket); a delegation OK raises nothing."""
import glob, re, datetime, collections, sys
T = lambda s: datetime.datetime.strptime(s[:23], '%Y-%m-%dT%H:%M:%S.%f').timestamp()
rows, tails = [], collections.Counter()
for m in sorted(glob.glob(sys.argv[1])):
    L = [(T(a[1]), a[2]) for a in (re.match(r'(\S+Z) (.*)', x) for x in open(m, errors='replace')) if a]
    calls = {}
    for i, (t, r) in enumerate(L):
        k = re.match(r'k397([tx]) tid=(\d+) (.*)', r)
        if not k:
            continue
        kind, tid, rest = k.groups()
        if rest.startswith('fsync-begin'):
            calls[tid] = [t, i, []]
            continue
        if tid not in calls:
            continue
        t0, last, ev = calls[tid]
        ev.append((t - t0, rest))
        if kind == 'x':
            calls[tid][1] = i
        if not rest.startswith('fsync-end'):
            continue
        last = calls[tid][1]
        calls.pop(tid)
        d = t - t0
        if d <= 31 or 'rc=-5' not in rest:
            continue
        moved = max([dt for dt, e in ev if ' cmd=39 ' in e and ' rc=0 ' in e], default=0)
        ranout, start, prev = 0, None, 0   # delegation asked 25 s or more with no OK, then the call went on
        for dt, e in ev:
            if ' cmd=112 ' in e:
                start = prev if start is None else start
                if ' rc=0 ' in e:
                    start = None
            elif e.startswith('admit-ledger') and start is not None:
                ranout += dt - start >= 25
                start = None
            prev = dt
        rows.append((round(d), d - moved, ranout, m.split('/')[1]))
        if t - L[last][0] < 5:
            tails['ADMIT loop'] += 1
        else:
            seen = {s.split()[0] for u, s in L[last:i + 40] if abs(u - t) < 0.5 and
                    s.startswith(('report-loop', 'dcache-flush-fail'))}
            tails['+'.join(sorted(seen)) or 'unrecorded'] += 1
print(len(rows), 'calls; over 32 s since the last movement:', sum(r[1] > 32 for r in rows))
print('calls that went on after a delegation wait that ran out:', sum(r[2] > 0 for r in rows),
      'per call:', dict(collections.Counter(r[2] for r in rows)))
print('both halves met:', sum(r[1] <= 32 and not r[2] for r in rows))
print('(duration, since movement, ran-out waits): count', sorted(collections.Counter((r[0], round(r[1]), r[2]) for r in rows).items()))
print('last 30 s:', dict(tails))
