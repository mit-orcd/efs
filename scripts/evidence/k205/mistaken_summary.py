#!/usr/bin/env python3
"""python3 mistaken_summary.py <dir of <build>-<l0>-<l2>-<muted>-<round>.log from mistaken_mark.py>

Per run: who marked the muted member, then per operation the calls, errors and longest duration while the member
was muted. Then per (cell, build): errors by operation and errno, the longest call by operation, and the members'
cut, refusal and re-asking totals. Only calls that overlap the mute are counted.
"""
import collections, json, re, sys
from pathlib import Path

total = collections.defaultdict(lambda: {'runs': 0, 'calls': collections.Counter(), 'errors': collections.Counter(),
                                         'longest': collections.Counter(), 'lines': collections.Counter(),
                                         'asks': 0, 'refused': 0, 'ms': 0, 'outside': collections.Counter()})
for p in sorted(Path(sys.argv[1]).glob('*.log')):
    m = re.search(r'^K205 mistaken_mark (\{.*\})$', p.read_text(errors='replace'), re.M)
    if not m:
        print('NOJSON', p.name)
        continue
    d = json.loads(m.group(1))
    build, cell = p.stem.split('-')[0], ':'.join(p.stem.split('-')[1:4])
    t = total[(cell, build)]
    t['runs'] += 1
    muted = d['muted']
    by = sorted(int(i) for i, v in d['marked_by'].items() if muted in v and int(i) != muted)
    print('RUN %s %s muted=%d marked by %s' % (p.stem, d['verdict'], muted, by))
    for op, phases in d.get('ops', {}).items():
        row = phases.get('during')
        if row:
            t['calls'][op] += row['calls']
            t['longest'][op] = max(t['longest'][op], row['longest_s'])
            for e, n in row['errors'].items():
                t['errors'][(op, e)] += n
            print('   %-9s calls=%-5d longest=%.3f %s' % (op, row['calls'], row['longest_s'], row['errors'] or ''))
        for other in ('before', 'after'):
            for e, n in phases.get(other, {}).get('errors', {}).items():
                t['outside'][(other, op, e)] += n
    for lines in d['member_lines'].values():
        for line in lines:
            for key in ('forward-cut cmd=', 'forward-cut rpc=', 'forward-refused', 'forward-mark-end'):
                if key in line:
                    t['lines'][key] += 1
            a = re.search(r'forward-mark-end .*asks=(\d+) refused=(\d+) ms=(\d+)', line)
            if a:
                t['asks'] = max(t['asks'], int(a.group(1)))
                t['refused'] = max(t['refused'], int(a.group(2)))
                t['ms'] = max(t['ms'], int(a.group(3)))
print('--- per cell and build, calls that overlap the mute')
for k in sorted(total):
    t = total[k]
    print(k, 'runs=%d' % t['runs'])
    print('   errors:', dict(t['errors']) or 'none', ' outside the mute:', dict(t['outside']) or 'none')
    print('   calls / longest s:', ', '.join('%s %d/%.2f' % (o, t['calls'][o], t['longest'][o]) for o in sorted(t['calls'])))
    print('   lines (first 80 per member):', dict(t['lines']), ' re-asking max: asks=%d refused=%d ms=%d' % (
        t['asks'], t['refused'], t['ms']))
