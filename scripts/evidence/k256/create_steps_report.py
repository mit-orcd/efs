#!/usr/bin/env python3
"""K256: the figures of the create-steps page from create_steps.py's output: one line per arm (rate, open() time,
creates in flight), then per arm each member's stage times, requests, syncs and, for one process, the timeline.
Usage: create_steps_report.py OUT.jsonl..."""
import json, statistics, statistics as s, sys
R = [json.loads(l) for p in sys.argv[1:] for l in open(p)]
d = {}
for r in R:
    d.setdefault((r['procs'], r['own_dirs'], r['arm'], r['build']), []).append(r)
print('runs', len(R))
for k, v in sorted(d.items()):
    rate = [r['files_per_s'] for r in v]
    ms = s.median(r['open_us']['mean'] for r in v) / 1000
    p99 = s.median(r['open_us']['p99'] for r in v) / 1000
    fl = max(r['inflight'][n][1] for r in v for n in r['inflight'] if n.endswith(':create'))
    mean = s.median(sum(r['inflight'][n][0] for n in r['inflight'] if n.endswith(':create')) for r in v)
    print('procs=%-2d own=%d %-8s %-5s n=%d files/s %.0f (%.0f-%.0f) open mean %.2f p99 %.2f creates in flight mean %.2f max %d' % (*k, len(v), s.median(rate), min(rate), max(rate), ms, p99, mean, fl))
rows = R
NAMES = ['ReadIndex+row', 'admit+lookup+ino', 'append', 'commit+apply wait', 'reply', 'total']
med = statistics.median
def cells(f):
    d = {}
    for r in rows:
        d.setdefault((r['build'], r['arm'], r['procs'], r['own_dirs']), []).append(r)
    for k, v in sorted(d.items(), key=lambda kv: (kv[0][2], kv[0][3], kv[0][1], kv[0][0])):
        f(k, v)
def one(k, v):
    print('\n##', k, 'n=%d files/s %s' % (len(v), [round(r['files_per_s']) for r in v]),
          'open mean/p99 ms %.2f/%.2f close %.3f' % (med(r['open_us']['mean'] for r in v) / 1000,
          med(r['open_us']['p99'] for r in v) / 1000, med(r['close_us']['mean'] for r in v) / 1000),
          'leaders', sorted({tuple(r['leaders']) for r in v}))
    bins = [sum(r['open_ms_bins'][i] for r in v) for i in range(100)]
    top = sorted(range(100), key=lambda i: -bins[i])[:5]
    print('  open ms bins (top):', [(i, round(bins[i] / sum(bins), 2)) for i in sorted(top)])
    r = v[0]
    print('  inflight [mean,max]:', {a: b for a, b in r['inflight'].items() if b[1]})
    for i, m in r['members'].items():
        f = r['files']
        st = {NAMES[int(a[1:])]: round(b[1] / b[0] / 1000, 2) for a, b in m['kp'].items() if a[0] == 's'}
        rpc = {a[1:]: (round(b[0] / f, 2), round(b[1] / b[0] / 1000, 2)) for a, b in m['kp'].items()
               if a[0] == 't' and a[1:] not in ('93', '94') and b[0] > f * .5}
        h = {a: (round(b['n'] / f, 2), b['sum'] // b['n']) for a, b in m['hist'].items()
             if a in ('sync_us', 'sync_wait_us', 'inbox_age_us', 'pump_drain_us', 'kv_release_us')}
        print('  m%s stages %s\n     req/file,ms %s\n     hist n/file,mean us %s' % (i, st, rpc, h))
    t = r.get('timeline')
    if t:
        print('  last request before open returned:', t['last_before_return'][:4], 'open_us', t['open_us'], 'n', t['n'])
        print('  served per open:', [(s['member'], s['type'], s['op'], s['per_open'], s['at_us'], s['took_us'])
                                     for s in t['served'] if s['per_open'] >= .5])
cells(one)
