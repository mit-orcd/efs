#!/usr/bin/env python3
"""P3-G: reduce bounded collect_profile.py JSON; never infer handoff latency.

Read-only, no SSH/process control. Input <= 4 MiB, <=16 snapshots/service.
Cumulative quantiles cannot be differenced. Interval means are separate per
phase and are NOT additive. Input must represent one daemon lifetime/service.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

PHASES = ('persist', 'commit_apply', 'wake', 'mu', 'mu_after', 'apply')
LIMIT = 4 * 1024 * 1024


def parse(line):
    match = re.search(r'write-phase-prof mono_us=(\d+) arc_fallback=\d+(.*)$', line)
    if not match:
        raise ValueError('malformed phase snapshot')
    phases = {}
    for field in match[2].split():
        name, values = field.split('=', 1)
        nums = [int(n) for n in values.split('/')]
        if len(nums) != 6 or min(nums) < 0 or name in phases:
            raise ValueError('invalid phase counters')
        phases[name] = nums
    return int(match[1]), phases


def summarize(lines):
    if len(lines) > 16:
        raise ValueError('more than 16 snapshots per service')
    snapshots = [parse(line) for line in lines]
    if not snapshots:
        return {'verdict': 'NOTRUN', 'reason': 'no retained phase snapshots'}
    for (ta, a), (tb, b) in zip(snapshots, snapshots[1:]):
        if tb <= ta:
            raise ValueError('non-increasing time: duplicate/restart/reordered snapshots')
        for key, val in a.items():
            if key not in b or any(b[key][i] < val[i] for i in (0, 1, 2)):
                raise ValueError('counter reset or missing phase: separate daemon lifetimes')
    start, first = snapshots[0]
    end, last = snapshots[-1]
    out = {'verdict': 'PASS', 'snapshots': len(snapshots),
           'snapshot_span_us': end - start, 'phases': {}}
    for name in PHASES:
        if name not in last:
            continue
        n, total, maximum, p50, p95, p99 = last[name]
        row = {'cumulative_n': n, 'cumulative_mean_us': total/n if n else None,
               'cumulative_max_us': maximum, 'cumulative_quantile_upper_us': [p50, p95, p99]}
        if len(snapshots) > 1:
            old = first.get(name, [0]*6)
            dn, ds = n-old[0], total-old[1]
            row.update(interval_n=dn, interval_sum_us=ds,
                       interval_mean_us=ds/dn if dn else None)
        out['phases'][name] = row
    out['handoff_latency_us'] = None
    out['interval_quantiles_us'] = None
    return out


def reduce_file(path):
    with path.open('rb') as f:
        raw = f.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError('input exceeds 4 MiB')
    data = json.loads(raw)
    services = {}
    for host, value in data.items():
        for service, log in value['logs'].items():
            lines = log.get('write_phase_last16', [])
            if lines:
                services[host+'/'+service] = summarize(lines)
    return {'input_sha256': hashlib.sha256(raw).hexdigest(),
            'verdict': 'PASS' if services else 'NOTRUN', 'services': services,
            'interpretation': 'parser verdict only; unpaired overlapping phases; '
            'no subtraction to derive handoff; no interval quantiles or full-run coverage claim'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('summary', type=Path)
    args = parser.parse_args()
    print(json.dumps(reduce_file(args.summary), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
