#!/usr/bin/env python3
"""K151: one row per run dir: load-window lag_s (pass lines), packed files/s, created files/s, create latency.

    python3 scripts/evidence/k151/summary.py OUT [OUT ...]

The load window is [load_started_epoch_s, +load_s] from d4-result.json; lag_s is the packer's own pass-line value
(oldest eligible candidate's wait beyond its quiet age) over passes inside the window; the D4 result's
pack_lag_ms_max also covers the drain after the load, where the daily compaction window (03:00 UTC) slows passes.
"""
import calendar, glob, json, re, statistics, sys, time
pat = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z packer: group=\d+ term=\d+ (.*)$')
print('run                          created/s  create p50/p99 ms   load-window lag_s p50/p90/max   packed/s(load)  host load0   cores: packer/all efsd')
for out in sys.argv[1:]:
    d = json.load(open(out + '/d4-result.json'))
    m = d['measured']
    t0 = m['load_started_epoch_s']
    lat = m.get('load_create_latency_s') or {}
    lags, packed = [], {}
    for f in glob.glob(out + '/n*.log'):
        for line in open(f, errors='replace'):
            r = pat.match(line)
            if not r or 'lag_s=' not in r.group(3):
                continue
            t = calendar.timegm(time.strptime(r.group(1), '%Y-%m-%dT%H:%M:%S'))
            kv = dict(x.split('=', 1) for x in r.group(3).split() if '=' in x)
            if t0 + 60 <= t <= t0 + 180:      # after the first quiet age, until the load ends
                lags.append(float(kv['lag_s']))
            packed.setdefault(f, []).append((t, float(kv['packed_total'])))
    pk = sum(max(v for t, v in s if t <= t0 + 180) - min(v for t, v in s if t >= t0) for s in packed.values() if s) / 180
    lags.sort()
    q = lambda p: lags[min(len(lags) - 1, int(len(lags) * p))] if lags else float('nan')
    created = m['load_created'] / 180
    try: load0 = open(out + '.load0').read().split('load average:')[1].split(',')[0].strip()
    except OSError: load0 = '?'
    cores = '?'
    try:
        rows = [l.split('\t') for l in open(out + '/cpu.tsv') if l.strip()]
        win = [(int(a), int(b), int(c), int(e)) for a, b, c, e in rows if t0 <= int(a) <= t0 + 180]
        tot = [0, 0]
        for node in {w[1] for w in win}:
            w = sorted(x for x in win if x[1] == node)
            tot[0] += w[-1][3] - w[0][3]; tot[1] += w[-1][2] - w[0][2]
        cores = f'{tot[0] / 100 / 180:.2f}/{tot[1] / 100 / 180:.2f}'
    except (OSError, ValueError):
        pass
    print(f'{out.rstrip("/").split("/")[-1]:<28} {created:>9.0f}  {lat.get("p50", 0) * 1000:>6.1f}/{lat.get("p99", 0) * 1000:<6.1f}'
          f'        {q(.5):>5.0f}/{q(.9):>3.0f}/{lags[-1] if lags else float("nan"):>4.0f}          {pk:>8.0f}        {load0:<8} {cores}')
