#!/usr/bin/env python3
"""Summarize completed selected syscalls in strace -f -ttt -T -yy samples.
Calls cut at attach/detach are reported, not assigned invented latency.
Thread times overlap and must not be added as end-to-end latency.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import re

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('trace', type=Path)
a = p.parse_args()
pending = {}
groups = defaultdict(list)
unmatched = 0
for line in a.trace.read_text(errors='replace').splitlines():
    m = re.match(r'^(\d+)\s+\d+\.\d+\s+(.*)$', line)
    if not m:
        continue
    pid, body = m.groups()
    resumed = re.match(r'<\.\.\. (\w+) resumed>', body)
    if resumed:
        if pid not in pending:
            unmatched += 1
            continue
        original = pending.pop(pid)
    else:
        original = body
    if '<unfinished ...>' in body:
        pending[pid] = body
        continue
    duration = re.search(r'<([0-9]+\.[0-9]+)>$', body)
    call = re.match(r'(\w+)\(', original)
    if not duration or not call:
        continue
    name = call[1]
    if '/mdraft/log/raft.log' in original:
        kind = 'raft-log'
    elif '/mdraft/kv/wal' in original:
        kind = 'kv-wal'
    elif '/data/' in original:
        kind = 'data'
    elif name == 'syncfs':
        kind = 'filesystem-barrier'
    else:
        kind = 'other'
    groups[(name, kind)].append(float(duration[1])*1000)
rows = []
for (call, kind), values in sorted(groups.items()):
    values.sort()
    rows.append(dict(call=call, file_class=kind, n=len(values), mean_ms=sum(values)/len(values),
                     p50_ms=values[math.ceil(.5*len(values))-1], p95_ms=values[math.ceil(.95*len(values))-1],
                     max_ms=max(values)))
print(json.dumps(dict(trace=str(a.trace), completed=rows, unmatched_resumes=unmatched,
                      incomplete_at_detach=len(pending)), indent=2))
