#!/usr/bin/env python3
"""k152_timeline.py RUNDIR...: one verdict line per run of an instrumented K152 test (k152_instrument.py
daemon + k152_runs.sh); with --print RUNDIR, that run's ordered timeline in ms from the first REPORT.
Times are CLOCK_MONOTONIC on one host. "m1" is member 1, the REPORT's host and the member read first."""
import re, sys
from pathlib import Path


def events(run):
    out = []
    for p in [run / 'test.log', *sorted((run / 'c').glob('*.log'))]:
        for ln in p.read_text(errors='replace').splitlines():
            m = re.search(r'K152 (\d+) (.*)$', ln)
            if m:
                out.append((int(m.group(1)), m.group(2)))
    return sorted(out)


def summary(run):
    ev = events(run)

    def first(pat, after=0):
        return next(((t, m) for t, m in ev if t >= after and re.search(pat, m.group(0) if hasattr(m, 'group') else m)), (None, None))

    t0, _ = first(r'report-in count=8 ')
    units = [re.search(r'txid=(\w+)', m).group(1) for t, m in ev if 'unit-begin' in m]
    eio, _ = first(r'^eio ')
    rb, _ = first(r'^read-begin member=1 group=0')
    re_t, re_m = first(r'^read-end member=1 group=0')
    r = dict(run=run.name, units=len(units))
    r['rc'] = 'PASS' if 'PASS' in (run / 'test.log').read_text() else 'FAIL'
    ms = lambda t: None if t is None else round((t - t0) / 1e6, 2)
    r['eio'] = ms(eio)
    r['report3_in'] = ms(next((t for t, m in ev if eio and t > eio and 'report-in count=8 ' in m), None))
    for k, tx in enumerate(units[:3], 1):
        r[f'retire{k}_m1'] = ms(first(rf'member=1 apply op=RETIRE txid={tx}')[0])
    third = units[2] if len(units) > 2 else None
    r['prep3_m1'] = ms(first(rf'member=1 apply op=PREPARE txid={third}')[0])
    r['commit3_m1'] = ms(first(rf'member=1 apply op=DECIDE txid={third} .*dec=1')[0])
    r['read_m1'] = f'{ms(rb)}..{ms(re_t)}'
    f = dict(re.findall(r'(\w+)=(\d+)', re_m))
    r['applied'], r['chunk'], r['stage'] = f['applied'], f['chunk'], f['stage']
    keys = re.findall(r"\((\d+), '\w+', '(\w+)'\)", re_m)
    r['keys'] = ','.join(f'{n}B/unit{units.index(x) + 1 if x in units else "?"}' for n, x in keys) or '-'
    return r


if sys.argv[1] == '--print':
    run = Path(sys.argv[2])
    ev = events(run)
    units = [re.search(r'txid=(\w+)', m).group(1) for t, m in ev if 'unit-begin' in m]
    t0 = next(t for t, m in ev if 'report-in count=8 ' in m)
    seen = {}
    for t, m in ev:
        if t < t0:
            continue
        for k, tx in enumerate(units, 1):
            m = m.replace(tx, f'unit{k}')
        # PREPARE and RESOLVE repeat per shard: print the first and last per member and unit.
        g = re.match(r'member=(\d) apply op=(PREPARE|RESOLVE) txid=(\w+)', m)
        if g:
            seen.setdefault(g.groups(), []).append((t, m))
            continue
        seen[t, m] = [(t, m)]
    lines = []
    for k, v in seen.items():
        t, m = v[0]
        if len(k) == 3:
            m = f'member={k[0]} apply {k[1]} {k[2]} x{len(v)}, last +{(v[-1][0] - t) / 1e6:.2f} ms'
        lines.append((t, m))
    for t, m in sorted(lines):
        print(f'{(t - t0) / 1e6:8.2f}  {m}')
else:
    for d in sys.argv[1:]:
        print(' '.join(f'{k}={v}' for k, v in summary(Path(d)).items()))
