#!/usr/bin/env python3
"""Per shape: files/s, longest close, peak used bytes, the seconds at which the quota was reached.
Usage: summarize2.py N... (reads $TMPDIR/step2-N.jsonl)"""
import json, os, sys
for n in sys.argv[1:]:
    print('run', n)
    for line in open(f"{os.environ['TMPDIR']}/step2-{n}.jsonl"):
        d = json.loads(line)
        if 'shape' not in d:
            print('  quota', d['quota']); continue
        u = [x for x in d['used_bytes_per_s'] if len(x) > 1]
        peak = max(max(x[1:]) for x in u)
        print(f"  {d['shape']:7} {d['files_per_s']:5}/s close_max_ms={d['latency']['close']['max_ms']} peak_used_MiB={peak >> 20} "
              f"zero_seconds={sum(1 for s in d['per_second'][:-1] if s == 0)} snapshot={d['snapshot']}")
