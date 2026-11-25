#!/usr/bin/env python3
"""Slow-query report for one run_d3.sh result directory.
usage: slow.py RUNDIR [MIN_SECONDS=2]
Reads RUNDIR/qlog.txt (end_epoch seconds kind rc verdict) and RUNDIR/out/loopback/efsd-n*.log; prints each query
over MIN_SECONDS with its start/end UTC time, then the stalls (queries over MIN_SECONDS that end within 1 s of
each other) with the nearest query-publish line and the q1-query / page-admission lines inside the window."""
import glob, re, sys, time
d = sys.argv[1]; lim = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0
rows = []
for ln in open(d + '/qlog.txt'):
    f = ln.split()
    end, sec = float(f[0]), float(f[1])
    rows.append((end - sec, end, sec, f[2], f[3], ' '.join(f[4:])))
slow = sorted(r for r in rows if r[2] >= lim)
def t(x): return time.strftime('%H:%M:%S', time.gmtime(x)) + '.%03d' % int((x % 1) * 1000)
print(f'{len(rows)} queries, {len(slow)} over {lim}s, max {max(r[2] for r in rows):.3f}s')
for s, e, sec, kind, rc, v in slow:
    print(f'  {t(s)} -> {t(e)} {sec:7.3f}s {kind:5} {rc} {v}')
logs = {}
for p in sorted(glob.glob(d + '/out/loopback/efsd-n*.log')):
    logs[p.rsplit('-', 1)[1][:2]] = open(p, errors='replace').read().splitlines()
groups, cur = [], []
for r in slow:
    if cur and r[1] - cur[-1][1] > 1.0:
        groups.append(cur); cur = []
    cur.append(r)
if cur: groups.append(cur)
for g in groups:
    a, b = min(r[0] for r in g), max(r[1] for r in g)
    print(f'\nSTALL {t(a)} .. {t(b)} ({b - a:.1f}s, {len(g)} queries over {lim}s)')
    for n, lines in sorted(logs.items()):
        for ln in lines:
            m = re.match(r'(\d+)-(\d+)-(\d+)T(\d+):(\d+):(\d+\.\d+)Z (.*)', ln)
            if not m: continue
            sec = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + float(m.group(6))
            day = a - (a % 86400)
            if day + sec < a - 2 or day + sec > b + 2: continue
            if re.search(r'query-publish|q1-query|query-refresh|stage=(page|checkpoint|transaction|lag)', m.group(7)):
                print(f'   {n} {m.group(4)}:{m.group(5)}:{m.group(6)} {m.group(7)[:170]}')
