#!/usr/bin/env python3
"""K151: per-window table of the packer's pass lines in OUT/n*.log (see run_lag.py).

    python3 scripts/evidence/k151/analyse.py OUT [WINDOW_S]

Per group and window: passes, packed files/s (packed_total is per member, summed over groups it leads),
lag_s (max), rate (files/s budget), pressure, used_pct, candidates scanned, eligible, files per segment pass
and the time split scan/read/seg/pass in ms (mean per pass). Rates and ratios only; loadavg is in uptime.txt.
"""
import calendar, glob, re, sys, time
out, win = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
pat = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z packer: group=(\d+) term=\d+ (.*)$')
rows = []
for f in sorted(glob.glob(out + '/n*.log')):
    node = re.search(r'n(\d+)\.log', f).group(1)
    for line in open(f, errors='replace'):
        m = pat.match(line)
        if not m or 'candidates=' not in m.group(4):
            continue
        t = calendar.timegm(time.strptime(m.group(1), '%Y-%m-%dT%H:%M:%S')) + float(m.group(2) or 0)
        kv = dict(x.split('=', 1) for x in m.group(4).split() if '=' in x)
        rows.append((node, int(m.group(3)), t, {k: float(v) for k, v in kv.items()}))
if not rows:
    sys.exit('no pass lines')
t0 = min(r[2] for r in rows)
buckets = {}
for node, g, t, kv in rows:
    buckets.setdefault((node, g, int((t - t0) // win)), []).append((t, kv))
print('node grp  t_s passes  pk/s  lag_s  rate  press used%   cand  elig segs  scan  read   seg  young open super (mean)')
for (node, g, b), v in sorted(buckets.items()):
    n = len(v)
    pk = (v[-1][1]['packed_total'] - v[0][1]['packed_total']) / max(v[-1][0] - v[0][0], 1e-9) if n > 1 else 0
    mean = lambda k: sum(x[1].get(k, -1) for x in v) / n
    print(f'{node:>4} {g:>3} {b * win:>5.0f} {n:>6} {pk:>5.0f} {max(x[1]["lag_s"] for x in v):>6.0f} {mean("rate"):>5.0f} '
          f'{mean("pressure"):>5.2f} {mean("used_pct"):>5.1f} {mean("candidates"):>6.0f} {mean("eligible"):>5.0f} '
          f'{mean("segments"):>4.1f} {mean("scan_ms"):>5.0f} {mean("read_ms"):>5.0f} {mean("seg_ms"):>5.0f} {mean("pass_ms"):>5.0f} '
          f'{mean("young"):>5.0f} {mean("open"):>4.0f} {mean("superseded"):>5.0f}')
