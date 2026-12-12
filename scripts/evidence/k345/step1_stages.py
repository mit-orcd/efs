#!/usr/bin/env python3
"""K345 step one: the stat()ed file's handovers in each run, from the client logs of step1_arms.sh's OUT.
Usage: step1_stages.py OUT ARM... . Times are seconds from the creator's last write, which the test follows with the
stat() at once. The members' `k345 leg` lines name the wrong inode, so commits cannot be matched to the file."""
import re, sys
from datetime import datetime
from pathlib import Path

out = Path(sys.argv[1])
NAMES = ['LOOKUP row read + session admit', 'mirror pair 1 + BEGIN', 'owner dequeues', 'owner ticket + store + publication',
         'SURRENDER', 'mirror pair 2 + row read + CANCEL']


def stamped(path):
    for line in path.read_text(errors='replace').split('\n'):
        m = re.match(r'(\d{4}-\d\d-\d\dT[\d:.]+)Z (.*)', line)
        if m:
            yield datetime.strptime(m[1], '%Y-%m-%dT%H:%M:%S.%f').timestamp(), m[2]


def mid(v):
    v = sorted(v)
    return v[len(v) // 2] if v else float('nan')


for arm in sys.argv[2:]:
    rows, legs, skew = [], {}, []
    for run in sorted(out.glob(arm + '-*.out'), key=lambda p: int(p.stem.split('-')[1])):
        text = run.read_text(errors='replace')
        kept = re.search(r'^run directory (\S+)', text, re.M)
        logs = sorted(out.glob(run.stem + '.*.log')) or sorted(Path(kept[1], 'cluster').glob('*.log'))
        log = {p.name.split('.')[-2]: list(stamped(p)) for p in logs}
        for n in ('n1', 'n2', 'n3'):
            for _, line in log.get(n, []):
                m = re.match(r'k345 leg op=(\w+) ino=\d+ rc=(-?\d+)', line)
                if m:
                    key = (n, m[1], 'ok' if m[2] == '0' else 'refused')
                    legs[key] = legs.get(key, 0) + 1
        ino = re.search(r'STATINO open (\d+)', text)[1]
        secs = float(re.search(r'STAT open returned=\S+ seconds=([\d.]+)', text)[1])
        ended = datetime.strptime(re.search(r'STAT open .*ended=([\d:T-]+)Z', text)[1], '%Y-%m-%dT%H:%M:%S').timestamp()
        a, b = log['creator'], log['other']

        def first(lines, pattern, after=0):
            return next((t for t, line in lines if t >= after and re.match(pattern, line)), None)
        t0 = max(t for t, line in a if re.match(r'dcache ino=%s ci=\d+ patch ' % ino, line))
        skew.append(t0 + secs - ended)
        seen = first(b, r'delegation metadata ino=%s ' % ino)
        begin = first(b, r'delegation metadata ino=%s .*barrier=1' % ino)
        ask = first(a, r'k345 recall-ask ino=%s ' % ino)
        dequeue = first(a, r'k345 dequeue ino=%s$' % ino, ask)
        published = first(a, r'report-irec ino=%s size=12288 .*rc=0' % ino)
        surrendered = first(a, r'delegation observe ino=%s .*phase=5 ' % ino)
        at = [seen, begin, dequeue, published, surrendered, t0 + secs]
        if None in at:
            rows.append((run.stem, secs, None))
            continue
        rows.append((run.stem, secs, [x - y for x, y in zip(at, [t0] + at[:-1])]))
    whole = [r for r in rows if r[2]]
    print(f'== {arm}: {len(whole)} of {len(rows)} runs with every stamp; t0 + seconds - ended: {min(skew):.1f} to {max(skew):.1f} s')
    print('| run | stat() s | ' + ' | '.join(NAMES) + ' |')
    print('|---' * (len(NAMES) + 2) + '|')
    for name, secs, d in rows:
        print(f'| {name} | {secs:.1f} | ' + (' | '.join('%.2f' % x for x in d) if d else 'stamps missing' + ' |' * 5) + ' |')
    print('| **p50** | %.1f | ' % mid([r[1] for r in rows]) + ' | '.join('%.2f' % mid([r[2][i] for r in whole]) for i in range(len(NAMES))) + ' |')
    print('proposals by member, op, result:', ', '.join('%s %s %s %d' % (*k, v) for k, v in sorted(legs.items())))
    changes = {n: legs.get((n, 'sync', 'ok'), 0) for n in ('n1', 'n2', 'n3')}
    print('per completed sync, by the syncing member:', {n: '%.2f' % (sum(v for k, v in legs.items() if k[0] == n) / c)
                                                        for n, c in changes.items() if c})
