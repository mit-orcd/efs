#!/usr/bin/env python3
"""K345 step one: per arm, from step1_arms.sh's OUT. Usage: step1.py OUT ARM..."""
import re, sys
from datetime import datetime
from pathlib import Path

out = Path(sys.argv[1])


def stamped(path):
    for line in path.read_text(errors='replace').split('\n'):
        m = re.match(r'(\d{4}-\d\d-\d\dT[\d:.]+)Z (.*)', line)
        if m:
            yield datetime.strptime(m[1], '%Y-%m-%dT%H:%M:%S.%f').timestamp(), m[2]


def med(v):
    v = sorted(v)
    return '-' if not v else 'n=%d p50=%.3f p90=%.3f max=%.3f' % (len(v), v[len(v) // 2], v[len(v) * 9 // 10], v[-1])


for arm in sys.argv[2:]:
    took, waits, stat_waits, mirrored, legs, done = [], [], [], [], {}, {}
    dropped = created = runs = 0
    per_s, shapes = [], {}
    for run in sorted(out.glob(f'{arm}-*.out')):
        runs += 1
        stem = run.name[:-4]
        text = run.read_text(errors='replace')
        stat = re.search(r'STAT open returned=(\S+) seconds=([\d.]+)', text)
        ino = re.search(r'STATINO open (\d+)', text)
        if stat:
            took.append((float(stat[2]), stat[1]))
        kept = re.search(r'^run directory (\S+)', text, re.M)   # a late run's directory stays; a passed run's logs are copied
        logs = sorted(out.glob(stem + '.*.log')) or sorted(Path(kept[1], 'cluster').glob('*.log'))
        makes, views = [], []   # when each file was created; (revision, phase, barrier) as the stat()ing mount saw them
        for log in logs:
            if log.name.endswith('other.log') and ino:
                for m in re.finditer(r'delegation metadata ino=%s rev=(\d+) phase=(\d+) barrier=(\d)' % ino[1],
                                     log.read_text(errors='replace')):
                    v = '%s:%s%s' % (m[1], m[2], 'b' if m[3] == '1' else '')
                    if v not in views:
                        views.append(v)
            member = re.search(r'(?:^|\.)(n\d)\.log$', log.name)
            born, told, asked = {}, {}, {}
            for t, line in stamped(log):
                if member:
                    m = re.match(r'k345 leg op=(\w+) ino=\d+ rc=(-?\d+)', line)
                    if m:
                        legs[member[1]] = legs.get(member[1], 0) + 1
                        if m[1] == 'sync' and m[2] == '0':
                            done[member[1]] = done.get(member[1], 0) + 1
                    continue
                m = re.match(r'k345 (\S+) ino=(\d+)(.*)', line)
                if not m:
                    continue
                kind, i, rest = m[1], m[2], m[3]
                if kind == 'created':
                    created += 1
                    makes.append(t)
                    born[i] = t
                    dropped += rest.endswith('queued=0')
                elif kind in ('worked', 'granted') and i in born and i not in told and \
                        (rest.endswith('ok=1') or rest.endswith('rc=0')):
                    told[i] = t
                elif kind == 'recall-ask':
                    asked.setdefault(i, t)
                elif kind == 'dequeue' and i in asked:
                    wait = t - asked.pop(i)
                    waits.append(wait)
                    if ino and i == ino[1] and log.name.endswith('creator.log'):
                        stat_waits.append(wait)
            mirrored += [told[i] - born[i] for i in told]
        if len(makes) > 1:
            per_s.append((len(makes) - 1) / (max(makes) - min(makes)))
        shapes[' '.join(views)] = shapes.get(' '.join(views), 0) + 1
    late = [s for s, _ in took if s > 5]
    secs = [s for s, _ in took]
    print(f'== {arm}: runs {runs}, stat() lines {len(took)}, late {len(late)}, mean {sum(secs) / max(len(secs), 1):.1f} s, '
          f'range {min(secs, default=0):.1f} to {max(secs, default=0):.1f} s, returned {sorted(set(r for _, r in took))}')
    print('   the stat()ed file, recall ask -> dequeue (s):', med(stat_waits))
    print('   every recall ask -> dequeue (s):', med(waits))
    print('   create -> grant told (s):', med(mirrored), f'(creates {created}, not queued {dropped}, not seen told {created - len(mirrored)})')
    print('   creates/s per run:', med(per_s), 'mean %.1f' % (sum(per_s) / max(len(per_s), 1)))
    print("   the stat()ing mount's views of the file, revision:phase, b = barrier (phase 4 PAUSING, 5 PAUSED):", shapes)
    print('   legs by member:', dict(sorted(legs.items())), 'completed syncs:', dict(sorted(done.items())),
          'per completed change: %.2f' % (sum(legs.values()) / max(sum(done.values()), 1)))
