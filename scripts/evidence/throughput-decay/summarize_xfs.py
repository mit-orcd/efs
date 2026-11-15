#!/usr/bin/env python3
"""Read-only analysis of retained XFS counters; no reset/tuning interface used.
Counter order: Linux v6.12 fs/xfs/xfs_stats.h; sysfs LSN format: xfs_sysfs.c.
Sequential head/tail reads are not atomic; negative gaps are reported, excluded.
"""
import argparse
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('host', type=Path)
p.add_argument('--device', default='dm-2')
p.add_argument('--log-basic-blocks', type=int, required=True)
a = p.parse_args()
samples = []
base = '/sys/fs/xfs/'+a.device
for line in a.host.read_text().splitlines():
    r = json.loads(line)
    if 'sample' in r:
        samples.append(dict(monotonic=r['monotonic']))
    elif r.get('path') == base+'/stats/stats' and 'text' in r:
        samples[-1]['stats'] = {f[0]:[int(x) for x in f[1:]] for l in r['text'].splitlines()
                                if len(f:=l.split())>1}
    elif r.get('path') in (base+'/log/log_head_lsn', base+'/log/log_tail_lsn') and 'text' in r:
        samples[-1][r['path'].split('/')[-1]] = [int(x) for x in r['text'].strip().split(':')]
valid = [r for r in samples if 'stats' in r]
if len(valid)<2:
    raise ValueError('insufficient per-filesystem counters')
names = {'log':['writes','basic_blocks','no_iclog','forces','force_sleeps'],
         'push_ail':['try_logspace','sleep_logspace','push_ail','success','pushbuf','pinned','locked','flushing','restarts','flush'],
         'extent_alloc':['alloc_extents','alloc_blocks','free_extents','free_blocks']}
changes = {}
for kind, labels in names.items():
    begin, end = valid[0]['stats'][kind], valid[-1]['stats'][kind]
    if len(begin)!=len(labels) or len(end)!=len(labels):
        raise ValueError('counter layout mismatch: '+kind)
    delta = [b-a for a,b in zip(begin,end)]
    if any(x<0 for x in delta):
        raise ValueError('counter reset or overflow')
    changes[kind] = dict(zip(labels,delta))
gaps = []
negative = 0
for r in valid:
    if 'log_head_lsn' not in r or 'log_tail_lsn' not in r:
        continue
    hc,hb=r['log_head_lsn'];tc,tb=r['log_tail_lsn']
    gap=(hc-tc)*a.log_basic_blocks+hb-tb
    if gap<0:
        negative+=1
    else:
        gaps.append(gap)
print(json.dumps(dict(samples=len(samples), observed_seconds=valid[-1]['monotonic']-valid[0]['monotonic'],
    counter_deltas=changes, log_basic_blocks=a.log_basic_blocks,
    max_observed_head_tail_gap_basic_blocks=max(gaps,default=None), non_atomic_negative_samples=negative,
    first_head=valid[0].get('log_head_lsn'), last_head=valid[-1].get('log_head_lsn'),
    first_tail=valid[0].get('log_tail_lsn'), last_tail=valid[-1].get('log_tail_lsn')),indent=2))
