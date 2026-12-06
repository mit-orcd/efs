#!/usr/bin/env python3
"""Compact view of one create_saturation.py --probe run: python3 summarize5.py FILE.jsonl [--stalled] (--stalled: exit 0
when a close() took over 10 s, else 1)."""
import json, sys, collections

stalled_only = '--stalled' in sys.argv
for line in open(sys.argv[1]):
    r = json.loads(line)
    if 'shape' not in r:
        continue
    close = r['latency'].get('close', {})
    if stalled_only:
        sys.exit(0 if close.get('max_ms', 0) > 10000 else 1)
    ps = r['per_second']
    cum, c = [], 0
    for x in ps:
        c += x
        cum.append(c)
    print('shape', r['shape'], 'files', sum(ps), 'close max ms', close.get('max_ms'), 'p99', close.get('p99_ms'),
          'zero seconds', sum(x == 0 for x in ps[:-1]), 'stuck', r['stuck'])
    print('per_second', ps)
    print('errors', r['errors'], 'live_file_MiB', round(r['live_file_bytes'] / 1048576))
    print('host_start', r['host_start'], 'first stall', {k: v for k, v in (r['snapshot'] or {}).items() if k in ('at_s', 'host', 'used_bytes')})
    es = r['error_samples']
    if es:
        by = collections.defaultdict(list)
        for key, waited, t in es:
            by[key].append((waited, t))
        for key, v in by.items():
            first = min(t for w, t in v)
            print('error', key, 'listed', len(v), 'of', r['errors'].get(key), 'waited s min/max', min(w for w, t in v), max(w for w, t in v),
                  'first at shape s', first, 'last at', max(t for w, t in v), 'files completed before the first:', cum[min(int(first), len(cum) - 1)])
    print('failed_check', r['failed_check'])
    print('recovery', r['recovery'])
    print('readback', r['readback'])
    print('packer_counts', {m: (v['written_degraded'], v['other_failure_lines'], v['other_lines']) for m, v in r['packer_counts'].items()})
    for m, v in (r['probe'] or {}).items():
        print('probe', m, v)
    print('used_bytes_per_s member1 (every 5th s)', [(x[0], x[1:]) for x in r['used_bytes_per_s'][::5]])
