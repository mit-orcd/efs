#!/usr/bin/env python3
"""Read original K106 ops.jsonl without dropping successful slow operations.
Usage: analyze_ops.py OPS --stop EPOCH_SECONDS --resume EPOCH_SECONDS
STOP/RESUME must come from recorded signal events; never infer from max latency.
This reports temporal overlap only; it cannot prove an RPC was sent or its stage.
"""
import argparse
import hashlib
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('ops', type=Path)
p.add_argument('--stop', type=float, required=True)
p.add_argument('--resume', type=float, required=True)
a = p.parse_args()
if a.resume <= a.stop:
    p.error('resume must follow stop')
raw = a.ops.read_bytes()
rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
freeze = a.resume - a.stop
fsyncs = []
for row in rows:
    thread, op, start, duration, error = row
    if op != 'fsync':
        continue
    end = start + duration
    overlap = max(0, min(end, a.resume) - max(start, a.stop))
    fsyncs.append(dict(thread=thread, start=start, end=end, duration_s=duration,
                       errno=error, success=error == 0, freeze_overlap_s=overlap,
                       freeze_fraction=overlap/freeze,
                       caller_active_at_stop=start <= a.stop < end,
                       rpc_in_flight='UNKNOWN', stage='UNKNOWN'))
print(json.dumps(dict(input=str(a.ops), sha256=hashlib.sha256(raw).hexdigest(),
                      stop=a.stop, resume=a.resume, operation_count=len(rows),
                      error_count=sum(bool(row[4]) for row in rows), fsyncs=fsyncs), indent=2))
