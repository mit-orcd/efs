#!/usr/bin/env python3
"""Validate a complete metrics_e2e campaign and emit compact paired comparisons.

Bootstrap intervals are exploratory (eight time blocks by default), not a
production SLO or universal overhead bound. All arms are retained and included.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import statistics


def comparison(values):
    rng = random.Random(20261113)
    n = len(values)
    medians = sorted(statistics.median(rng.choices(values, k=n)) for _ in range(8192))
    return dict(median_percent=statistics.median(values),
                exploratory_95_percent=[medians[204], medians[7987]],
                min_percent=min(values), max_percent=max(values), blocks=n,
                investigate=statistics.median(values) > 5)


def report(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    done = json.loads((root / 'complete.json').read_text())
    assert done == dict(state='PASS', arms=manifest['blocks'] * 4)
    modes = ('off', 'counters', 'sampled', 'full')
    profile = manifest.get('profile', 'mixed')
    assert profile in ('mixed', 'read', 'combined', 'write')
    results = {}
    hashes = {}
    for b in range(manifest['blocks']):
        row = {}
        for pos, m in enumerate(manifest['order'][b % 4]):
            mode = modes[m]
            path = root / f'block-{b:02d}-{pos}-{mode}' / 'result.json'
            raw = path.read_bytes(); hashes[str(path.relative_to(root))] = hashlib.sha256(raw).hexdigest()
            r = json.loads(raw)
            if manifest.get('compact'):
                pruned = json.loads((path.parent / 'pruned.json').read_text())
                assert pruned['state'] == 'COMPLETE' and pruned['result_sha256'] == hashlib.sha256(raw).hexdigest()
            assert r['state'] == 'PASS' and r['mode'] == mode
            assert not r.get('profiled', False), 'profiled arm is not an overhead comparison'
            assert r.get('profile', 'mixed') == profile
            assert r['daemon_exitcodes'] == [0, 0, 0] and r['mount_exitcodes'] == [0, 0]
            assert r['mounts_remaining'] == 0 and r['verified_bytes'] == (64 if profile == 'write' else 260 if profile == 'mixed' else 64 * manifest.get('read_passes', 64) + (4 if profile == 'combined' else 0)) * 1024 * 1024
            assert r['io_stats'] == manifest['io_stats'] == 'counters'
            if mode != 'off':
                assert len(r['telemetry']) == 5
                assert all(t['unavailable_threads'] == 0 and t['calls'] > 0 for t in r['telemetry'])
            phases = r['phases']
            expected = {'durable_4k_roundtrip', 'stream_write_fsync', 'stream_read_verify'} if profile == 'mixed' else {'sustained_read_verify'}
            if profile == 'write':
                expected = {'sustained_write_fsync'}
                assert r['write_passes'] == manifest['write_passes']
                assert r['written_bytes'] == 64 * manifest['write_passes'] * 1024 * 1024
                assert r['fsyncs'] == 4 * manifest['write_passes']
            if profile == 'combined':
                expected = {'durable_4k_roundtrip', 'stream_write_fsync', 'sustained_read_verify'}
            assert set(phases) == expected
            if manifest.get('leader'):
                assert r['leader'] == manifest['leader']
                assert set(r['topology']) == expected
                for t in r['topology'].values():
                    assert t['before'] == t['after'], 'leader events during timing'
                    assert set(t['before']['placement']) == {'1', '2', '3'}
                    assert all(v == {'0': r['leader'], '2': r['leader']} for v in t['before']['placement'].values())
            for p in phases.values():
                assert p['seconds'] > 0 and p['cpu_seconds'] > 0
            phases['total'] = {key: sum(p[key] for p in phases.values()) for key in ('seconds', 'cpu_seconds')}
            row[mode] = phases
        results[b] = row
    summary = {}
    for phase in results[0]['off']:
        summary[phase] = {}
        keys = ['seconds', 'cpu_seconds'] + (['p95_ms'] if phase == 'durable_4k_roundtrip' else [])
        for key in keys:
            baseline = [r['off'][phase][key] for r in results.values()]
            entry = dict(off_median=statistics.median(baseline), off_min=min(baseline), off_max=max(baseline))
            for mode in modes[1:]:
                ratios = [(r[mode][phase][key] / r['off'][phase][key] - 1) * 100 for r in results.values()]
                entry[mode] = comparison(ratios)
                entry[mode]['paired_percent_by_block'] = ratios
            summary[phase][key] = entry
    return dict(state='PASS', arms=done['arms'], topology_controlled=bool(manifest.get('leader')), binaries=manifest['binaries'], summary=summary,
                result_hashes=hashes, interpretation='Positive is increased elapsed time/CPU/latency; paired within time blocks. No samples excluded. Exploratory intervals, not production acceptance.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('campaign', type=Path)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    r = report(a.campaign)
    with a.output.open('x') as f:
        json.dump(r, f, indent=2)
    print(json.dumps({k: r[k] for k in ('state', 'arms', 'summary')}))
