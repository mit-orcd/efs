#!/usr/bin/env python3
"""K256: sum the probe's `KP` lines of each run of a create_rate.py output, per member, thread name and stage."""
import json, re, sys
from collections import defaultdict

for line in open(sys.argv[1]):
    if not line.startswith('{'):
        print(line.strip())
        continue
    r = json.loads(line)
    print(f"== {r['arm']} run {r['run']} leaders {r['leaders']} mount {r['mount_members']} files/s {r['files_per_s']}")
    for node in (1, 2, 3):
        obs = [x for x in open(f"{r['logs']}/n{node}.log", errors='replace') if 'batch-obs {' in x]
        if obs:  # EFS_BATCH_OBS=1: the last periodic line, so up to 5 s short of the end
            c = json.loads(obs[-1].split('batch-obs ', 1)[1])['counters']
            print(f'  n{node} sends ' + ' '.join(f'{k}={c[k]}' for k in ('ae_initial', 'ae_extend', 'ae_timeout', 'ae_other', 'inbox_drop', 'sync')))
        rows = defaultdict(lambda: [0, 0, defaultdict(int)])
        for x in open(f"{r['logs']}/n{node}.log", errors='replace'):
            m = re.search(r'\bKP (\S+) (\S+) (\d+) (\d+)(.*)', x)
            if m:
                row = rows[(m[1], m[2])]
                row[0] += int(m[3]); row[1] += int(m[4])
                for b, c in re.findall(r' (\d+):(\d+)', m[5]):
                    row[2][int(b)] += int(c)
        for (thread, stage), (n, total, bins) in sorted(rows.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            def q(f):
                seen = 0
                for b in sorted(bins):
                    seen += bins[b]
                    if seen >= f * n:
                        return b
            unit = '' if 'count' in stage else 'us'
            print(f'  n{node} {stage:28} {thread:10} n={n:<6} mean={total / n:>9.1f}{unit} total={total / 1e6:6.1f}s p50<{q(.5) + 2}ms p90<{q(.9) + 2}ms')
            if stage == 'own_apply_wait' and '--hist' in sys.argv:
                grouped = defaultdict(int)
                for b, c in bins.items():
                    grouped[b // 10 * 10] += c
                top = max(grouped.values())
                for b in sorted(grouped):
                    print(f'      {b:>4}-{b + 10:<4}ms {grouped[b]:5} {"#" * (50 * grouped[b] // top)}')
