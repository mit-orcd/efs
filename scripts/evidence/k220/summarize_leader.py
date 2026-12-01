#!/usr/bin/env python3
"""python3 summarize_leader.py <out dir of run_leader.sh>: one Markdown row per cell, from every run's result.json and
mount log. Fails on a run that did not finish, wrote to a mount over anything but TCP, or left a wrong file."""
import json, re, sys
from pathlib import Path

root = Path(sys.argv[1])
cells = {}
for p in sorted(root.glob('*-*-*/result.json')):
    r = json.loads(p.read_text())
    fault, who, _ = p.parent.name.split('-')
    assert r['verdict'] == 'RUN' and r['tcp_in_every_log'] and r['on_disk']['ok'], (p, r.get('error'), r.get('on_disk'))
    assert r['fault'] == fault and (r['uid'] == 0) == (who == 'root') and r['victim_state'] in 'TZ', p
    assert not r['writer']['capped'] and 'blocked' not in r and not r.get('mount_left'), p
    r['mount'] = (p.parent / 'm.log').read_text(errors='replace')
    cells.setdefault((fault, who), []).append(r)


def span(v, f='%.2f'):
    return f % min(v) if min(v) == max(v) else (f + ' to ' + f) % (min(v), max(v))


print('| signal | writer | runs | write() calls | calls that did not return 4096 | new leader after, s | longest write(), s '
      '| writes of 0.1 s or more per run | calls/s before | fsync(), s | file = acknowledged blocks |')
print('|---|---|---|---|---|---|---|---|---|---|---|')
for (fault, who), runs in sorted(cells.items(), key=lambda x: (x[0][0] != 'stop', x[0])):
    bad = sum(n for r in runs for k, n in r['results'].items() if k != 'ok')
    assert all(r['writer']['fsync'][0] == 0 and r['writer']['close'][0] == 0 for r in runs)
    print('| %s | %s | %d | %s | %d | %s | %s | %s | %s | %s, all 0 | %d of %d |' % (
        fault, who, len(runs), '{:,}'.format(sum(r['calls'] for r in runs)), bad,
        span([r['new_leader']['s'] for r in runs]), span([r['longest_after']['s'] for r in runs]),
        span([r['not_ok_or_over_100ms_count'] for r in runs], '%d'),
        span([r['before']['calls_per_s'] for r in runs], '%.0f'), span([r['writer']['fsync'][1] for r in runs]),
        sum(r['on_disk']['ok'] for r in runs), len(runs)))

print('\n| run | longest write(): began, s | took, s | new leader, s | in the mount log |')
print('|---|---|---|---|---|')
for (fault, who), runs in sorted(cells.items(), key=lambda x: (x[0][0] != 'stop', x[0])):
    for n, r in enumerate(runs, 1):
        x = r['longest_after']
        said = [m.group(0) for m in (re.search(p, r['mount']) for p in (
            r'slow-ok type=\d+ attempts=\d+', r'node-waiter-cut: node=\d+', r'dcache-pressure')) if m]
        print('| %s-%s-%d | %.3f | %.3f | %.3f | %s |' %
              (fault, who, n, x['start'], x['s'], r['new_leader']['s'], '; '.join(said) or '-'))
