#!/usr/bin/env python3
"""Actual-elapsed summaries for cumulative WAL-only/mixed control JSONL.
Units are WAL records made durable, not EFS application operations.
"""
import argparse
import json
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('measurement',type=Path)
a=p.parse_args()
rows=[json.loads(l) for l in a.measurement.read_text().splitlines() if l.startswith('{')]
windows=[r for r in rows if r.get('event')=='window']
summary=[]
prev=0
for start in range(0,150,30):
    group=[r for r in windows if start<=r['start_s']<start+30]
    if not group:
        continue
    count=sum(w['ok'] for w in group[-1]['writers'])
    seconds=sum(r['elapsed_s'] for r in group)
    summary.append(dict(start_s=group[0]['start_s'],end_s=group[-1]['end_s'],
                        records=count-prev,elapsed_s=seconds,ops_s=(count-prev)/seconds))
    prev=count
print(json.dumps(dict(unit='1KiB WAL append plus fdatasync',windows=summary,
                      identity=next((r for r in rows if r.get('event')=='identity'),None),
                      completion=[r for r in rows if r.get('event')=='complete']),indent=2))
