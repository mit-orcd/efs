#!/usr/bin/env python3
"""Known paired effects and refusal of missing/failed/coverage-lost arms."""
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('e2e_report', ROOT / 'scripts/metrics_e2e_report.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    order = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))
    modes = ('off', 'counters', 'sampled', 'full')
    (root / 'manifest.json').write_text(json.dumps(dict(blocks=4, order=order, binaries={}, io_stats='counters')))
    (root / 'complete.json').write_text(json.dumps(dict(state='PASS', arms=16)))
    for b in range(4):
        for pos, mode_id in enumerate(order[b]):
            mode = modes[mode_id]; p = root / f'block-{b:02d}-{pos}-{mode}'; p.mkdir()
            # Large block drift cancels in paired ratios: zero/10/20/30% effect.
            value = (b + 1) * (1 + mode_id / 10)
            r = dict(state='PASS', mode=mode, daemon_exitcodes=[0]*3, mount_exitcodes=[0]*2,
                mounts_remaining=0, verified_bytes=260*1024*1024, io_stats='counters',
                telemetry=[dict(unavailable_threads=0, calls=100)]*5,
                phases={name: dict(seconds=value, cpu_seconds=value, p95_ms=value)
                    for name in ('durable_4k_roundtrip', 'stream_write_fsync', 'stream_read_verify')})
            (p / 'result.json').write_text(json.dumps(r))
    summary = m.report(root)['summary']['total']['seconds']
    for i, mode in enumerate(modes[1:], 1):
        assert abs(summary[mode]['median_percent'] - i*10) < 1e-9
        assert all(abs(v - i*10) < 1e-9 for v in summary[mode]['exploratory_95_percent'])
    p = root / 'block-00-1-counters/result.json'; original = p.read_text()
    for field, value in [('state', 'FAIL'), ('mounts_remaining', 1), ('verified_bytes', 0),
                         ('telemetry', [dict(unavailable_threads=1, calls=100)]*5)]:
        r = json.loads(original); r[field] = value; p.write_text(json.dumps(r))
        try: m.report(root)
        except AssertionError: pass
        else: raise AssertionError('invalid arm accepted: ' + field)
    p.unlink()
    try: m.report(root)
    except FileNotFoundError: pass
    else: raise AssertionError('missing arm silently excluded')
    p.write_text(original)
    manifest = json.loads((root / 'manifest.json').read_text())
    manifest['profile'] = 'read'
    (root / 'manifest.json').write_text(json.dumps(manifest))
    for p in root.glob('block-*/result.json'):
        r = json.loads(p.read_text())
        r.update(profile='read', verified_bytes=4096*1024*1024,
                 phases={'sustained_read_verify': r['phases']['stream_read_verify']})
        p.write_text(json.dumps(r))
    summary = m.report(root)['summary']
    assert set(summary) == {'sustained_read_verify', 'total'}
    assert abs(summary['total']['seconds']['full']['median_percent'] - 30) < 1e-9
    manifest.update(profile='combined', leader=1, read_passes=1024)
    (root / 'manifest.json').write_text(json.dumps(manifest))
    for p in root.glob('block-*/result.json'):
        r = json.loads(p.read_text()); v = r['phases']['sustained_read_verify']
        phases = {name: v for name in ('durable_4k_roundtrip', 'stream_write_fsync', 'sustained_read_verify')}
        t = dict(placement={str(i): {'0': 1, '2': 1} for i in (1, 2, 3)}, events={'1': 2, '2': 0, '3': 0})
        r.update(profile='combined', leader=1, verified_bytes=(65536+4)*1024*1024,
                 phases=phases, topology={name: dict(before=t, after=t) for name in phases})
        p.write_text(json.dumps(r))
    assert m.report(root)['topology_controlled']
    original = p.read_text()
    for change in ('profiled', 'leader_change'):
        r = json.loads(original)
        if change == 'profiled': r['profiled'] = True
        else: r['topology']['durable_4k_roundtrip']['after']['events']['1'] += 1
        p.write_text(json.dumps(r))
        try: m.report(root)
        except AssertionError: pass
        else: raise AssertionError('invalid controlled arm accepted: ' + change)
print('metrics end-to-end report: paired effects and incomplete/failed/coverage refusal PASS')
