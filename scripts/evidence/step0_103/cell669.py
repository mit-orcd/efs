#!/usr/bin/env python3
"""usage: cell669.py MOUNT_DIR MOUNT_LOG -- 6 rounds of 200 creat(); medians of the rounds' medians."""
import os, re, statistics, sys, time
d, log = sys.argv[1], sys.argv[2]
os.mkdir(d)
rows = []
for r in range(6):
    off, ts = os.path.getsize(log), []
    for i in range(200):
        t = time.perf_counter_ns()
        fd = os.open(f'{d}/f{r}-{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        ts.append((time.perf_counter_ns() - t) / 1e3)
        os.close(fd)
    time.sleep(0.5)
    text = open(log, errors='replace').read()[off:]
    part = {p: [float(x) for x in re.findall(rf'K669T probe={p} us=([0-9.]+)', text)] for p in (1, 0)}
    rows.append([statistics.median(ts), statistics.median(part[1]), statistics.median(part[0]), len(part[1]), len(part[0])])
for n, k in enumerate(('creat_us', 'probe_rtt_us', 'submit_rtt_us')):
    v = [x[n] for x in rows]
    print(f'K669 {k}={statistics.median(v):.1f} range={min(v):.1f}..{max(v):.1f}')
print('requests per round (probe, submit):', [(x[3], x[4]) for x in rows])
print(f'K669 probe share of creat = {100 * statistics.median(x[1] for x in rows) / statistics.median(x[0] for x in rows):.1f} %')
