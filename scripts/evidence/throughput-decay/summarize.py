#!/usr/bin/env python3
"""Summarize retained JSONL; output does not infer quietness or causal attribution."""
import argparse
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('measurement', type=Path)
p.add_argument('--host', type=Path)
p.add_argument('--disk', default='xi_dev00', help='block device from /proc/diskstats')
a = p.parse_args()
rows = [json.loads(line) for line in a.measurement.read_text().splitlines() if line.startswith('{')]
windows = [r for r in rows if r.get('event') == 'window']
result = {'windows': []}
for start in range(0, 150, 30):
    group = [r for r in windows if start <= r['start_s'] < start + 30]
    if not group:
        continue
    seconds = sum(r['elapsed_s'] for r in group)
    count = sum(w['ok'] for r in group for w in r['writers'])
    result['windows'].append(dict(start_s=group[0]['start_s'], end_s=group[-1]['end_s'],
                                  completed=count, elapsed_s=seconds, ops_s=count/seconds))
result['completion'] = [r for r in rows if r.get('event') in ('complete', 'cleanup')]
if a.host:
    samples = []
    for line in a.host.read_text().splitlines():
        r = json.loads(line)
        if 'sample' in r:
            samples.append(r)
        elif r.get('path') == '/proc/stat' and 'text' in r:
            samples[-1]['cpu'] = [int(x) for x in r['text'].splitlines()[0].split()[1:9]]
        elif r.get('path') == '/proc/diskstats' and 'text' in r:
            samples[-1]['disks'] = {f[2]: [int(x) for x in f[3:]]
                                   for line in r['text'].splitlines() if len(f := line.split()) >= 14}
    idle, wait, disk_busy = [], [], []
    for before, after in zip(samples, samples[1:]):
        dt = after['monotonic'] - before['monotonic']
        if 'cpu' in before and 'cpu' in after:
            delta = [b-a for a, b in zip(before['cpu'], after['cpu'])]
            total = sum(delta)
            if total:
                idle.append(100*delta[3]/total)
                wait.append(100*delta[4]/total)
        old, new = before.get('disks', {}), after.get('disks', {})
        if a.disk in old and a.disk in new:
            disk_busy.append(100*(new[a.disk][9]-old[a.disk][9])/(dt*1000))
    result['host'] = dict(samples=len(samples), min_global_idle_pct=min(idle, default=None),
                          max_global_iowait_pct=max(wait, default=None),
                          disk_device=a.disk, max_disk_busy_pct=max(disk_busy, default=None))
print(json.dumps(result, indent=2))
