#!/usr/bin/env python3
"""Task GH: where did the final fsync of an append_failover.py kill run land, relative to the last kill?

usage: fsync_vs_outage.py STDOUT_LOG RUNDIR      (RUNDIR holds report.json, writer-N-progress.json, logs/efsd-nN.log)
Prints one line: last kill (node, time), that node's restart and verified-recovery time, the fsync start
(writer 'done' time minus its fsync seconds), the verdict (OUTAGE / RECOVERY-FENCE / AFTER) and the margin.
Read-only; times are UTC seconds of day.
"""
import json, re, sys, datetime as dt
from pathlib import Path

log, run = sys.argv[1], Path(sys.argv[2])
sod = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc)
kills = [json.loads(l[9:]) for l in open(log, errors='replace') if l.startswith('failover ') and '"killed"' in l]
last = kills[-1]
node, tk = last['killed'], last['t']
rep = json.load(open(run / 'report.json'))
wr = {w['writer']: w for w in rep['writers']}
starts = []
for i in range(4):
    p = json.load(open(run / f'writer-{i}-progress.json'))
    starts.append(p['wall'] - wr[i]['final_fsync_seconds'])
fs = min(starts)
tm = re.compile(r'^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d\.\d+)Z (.*)')
boots, ver = [], []
for l in open(run / 'logs' / f'efsd-n{node}.log', errors='replace'):
    m = tm.match(l)
    if not m:
        continue
    t = dt.datetime.fromisoformat(m.group(1) + 'T' + m.group(2) + '+00:00').timestamp()
    if 'store: put sync' in m.group(3) and ' async boot=' in m.group(3):
        boots.append(t)
    elif 'verified in' in m.group(3) and 'fence cleared' in m.group(3):
        ver.append(t)
rs = min(t for t in boots if t > tk)                 # restart after the last kill
rv = min([t for t in ver if t >= rs] or [float('inf')])  # recovery verified
how = 'BEFORE-LAST-KILL' if fs < tk else 'OUTAGE' if fs < rs else ('RECOVERY-FENCE' if fs < rv else 'AFTER')
f = lambda t: sod(t).strftime('%H:%M:%S.%f')[:-3]
print(f"kills={len(kills)} last_kill=n{node}@{f(tk)} restart@{f(rs)} verified@{f(rv)} fsync_start@{f(fs)} "
      f"fsync_s={max(w['final_fsync_seconds'] for w in wr.values()):.3f} errno={sorted({w['final_fsync_errno'] for w in wr.values()})} "
      f"{how} (fsync - last_kill={fs-tk:+.1f}s, fsync - verified={fs-rv:+.1f}s)")
