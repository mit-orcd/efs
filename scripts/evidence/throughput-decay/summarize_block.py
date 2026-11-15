#!/usr/bin/env python3
"""Block request deltas from retained host JSONL, aligned to workload-start.
Field definitions: https://docs.kernel.org/admin-guide/iostats.html .
These device-wide request means are neither physical NAND times nor fsync latency.
"""
import argparse
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('measurement', type=Path)
p.add_argument('host', type=Path)
p.add_argument('--disk', required=True)
a = p.parse_args()
start = next(json.loads(l)['monotonic'] for l in a.measurement.read_text().splitlines()
             if l.startswith('{') and 'monotonic' in json.loads(l) and
             json.loads(l).get('event') in ('workload-start', 'identity'))
samples = []
mono = None
for line in a.host.read_text().splitlines():
    r = json.loads(line)
    if 'sample' in r:
        mono = r['monotonic']
    if r.get('path') == '/proc/diskstats' and 'text' in r:
        for line in r['text'].splitlines():
            f = line.split()
            if len(f) >= 20 and f[2] == a.disk:
                samples.append((mono-start, [int(x) for x in f[3:]]))
if not samples:
    raise ValueError('no 17-field device statistics')
rows = []
for lo, hi in ((5, 15), (110, 140)):
    begin = min(samples, key=lambda s: abs(s[0]-lo))
    end = min(samples, key=lambda s: abs(s[0]-hi))
    d = [b-a for a, b in zip(begin[1], end[1])]
    if any(x < 0 for i, x in enumerate(d) if i != 8):
        raise ValueError('counter reset')
    rows.append(dict(start_s=begin[0], end_s=end[0], flushes=d[15], flush_ms=d[16],
                     mean_flush_ms=d[16]/d[15] if d[15] else None,
                     writes=d[4], write_ms=d[7], mean_write_ms=d[7]/d[4] if d[4] else None,
                     read_sectors=d[2], write_sectors=d[6]))
print(json.dumps(dict(disk=a.disk, windows=rows), indent=2))
