#!/usr/bin/env python3
"""python3 forced_summary.py <dir of k106-fcstor013-forced.sh>: one line per group and transport of the forced runs.
open_after_abort runs: every second mount's open() seconds, sorted. halted_calls runs: per pass the longest part, the
parts that took 4.5 s or more and any errno. Both: the runs whose client logs hold a node-dial-silent line."""
import collections, json, re, sys
from pathlib import Path

root = Path(sys.argv[1])


def silent(d):
    return sum(f.read_text(errors='replace').count('node-dial-silent') for f in d.rglob('*.log'))


opens = collections.defaultdict(list)
marks = collections.Counter()
for d in sorted(root.glob('open/*-after-abort-*')):
    if not (d / 'run.log').is_file():
        continue
    key = ('open after abort', d.name.split('-')[0])
    line = [x for x in (d / 'run.log').read_text(errors='replace').splitlines() if x.startswith('OPEN ')]
    r = json.loads(line[-1][5:]) if line else {}
    opens[key].append((r.get('open_s'), r.get('verdict'), r.get('open_after_stop_s')))
    marks[key] += bool(silent(d))
for key, v in sorted(opens.items()):
    secs = sorted(x[0] for x in v if x[0] is not None)
    print(f'{key[0]} {key[1]}: runs={len(v)} open() s={[round(s, 3) for s in secs]} '
          f'verdicts={dict(collections.Counter(str(x[1])[:60] for x in v))} runs-with-dial-silent={marks[key]}')

groups = collections.defaultdict(list)
for group in sorted(p for p in root.iterdir() if p.is_dir() and p.name != 'open'):
    for d in sorted(group.iterdir()):
        if (d / 'result.json').is_file():
            groups[(group.name, d.name.split('-')[0])].append(d)
for (name, transport), runs in sorted(groups.items()):
    parts = collections.defaultdict(list)  # pass -> (seconds, call, part, errno, ok, start after stop, run)
    bad = []
    with_mark = 0
    for d in runs:
        res = json.loads((d / 'result.json').read_text())
        with_mark += bool(silent(d))
        for c in res['calls']:
            if 'parts' not in c:
                bad.append((d.name, c.get('call'), c.get('pass'), c.get('harness_error', 'no parts')))
            for p in c.get('parts', []):
                parts[c['pass']].append((p['s'], c['call'], p['part'], p['errno'], p['ok'],
                                         c.get('start_after_stop'), d.name))
    out = [f'{name} {transport}: runs={len(runs)} runs-with-dial-silent={with_mark} incomplete={len(bad)}']
    for n, v in sorted(parts.items()):
        slow = sorted((x for x in v if x[0] >= 4.5), reverse=True)
        errs = [x for x in v if x[3] or not x[4]]
        longest = max(v)
        starts = sorted({round(x[5]) for x in v if x[5] is not None})
        out.append(f'  pass {n} (starts +{starts[0]}..{starts[-1]} s): parts={len(v)} errno-or-wrong={len(errs)} '
                   f'>=4.5s={len(slow)} longest={longest[0]:.3f} s ({longest[1]}/{longest[2]})')
        for x in slow[:12] if n > 1 else slow[:3]:
            out.append(f'      {x[0]:.3f} s {x[1]}/{x[2]} start +{x[5]} s {x[6]}')
        for x in errs[:4]:
            out.append(f'      errno={x[3]} ok={x[4]} {x[1]}/{x[2]} {x[6]}')
    for x in bad[:4]:
        out.append(f'  incomplete: {x}')
    print('\n'.join(out))
