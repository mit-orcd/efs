#!/usr/bin/env python3
"""Analyze retained global VM counters; no host operation or sysctl write.
The intersample net-counter quantity is not a peak bound, continuous trace or per-BDI limit.
"""
import argparse
import json
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('measurement',type=Path)
p.add_argument('host',type=Path)
a=p.parse_args()
rows=[json.loads(l) for l in a.measurement.read_text().splitlines() if l.startswith('{')]
start=next(r['monotonic'] for r in rows if 'monotonic' in r and
           r.get('event') in ('identity','workload-start'))
samples=[]
mono=None
for line in a.host.read_text().splitlines():
    r=json.loads(line)
    if 'sample' in r:
        mono=r['monotonic']-start
    if r.get('path')=='/proc/vmstat' and 'text' in r and mono is not None and 0<=mono<=150:
        vm={f[0]:int(f[1]) for l in r['text'].splitlines() if len(f:=l.split())==2}
        samples.append((mono,vm))
if len(samples)<2:
    raise ValueError('insufficient active-window VM samples')
bounds=[]
for (ta,before),(tb,after) in zip(samples,samples[1:]):
    added=after['nr_dirtied']-before['nr_dirtied']
    bounds.append(before['nr_dirty']+added)
result=dict(active_samples=len(samples),sample_start_s=samples[0][0],sample_end_s=samples[-1][0],
    unit='pages',max_observed_dirty=max(v['nr_dirty'] for _,v in samples),
    max_observed_writeback=max(v['nr_writeback'] for _,v in samples),
    min_observed_background_threshold=min(v['nr_dirty_background_threshold'] for _,v in samples),
    min_observed_dirty_threshold=min(v['nr_dirty_threshold'] for _,v in samples),
    max_start_dirty_plus_interval_net_dirtied=max(bounds),
    caveat='Global non-atomic snapshots; nr_dirtied has redirty accounting adjustments. Not a peak bound, per-BDI/cgroup limit, dirty age or request timing.')
print(json.dumps(result,indent=2))
