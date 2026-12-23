#!/usr/bin/env python3
"""analyze3.py RUNDIR: round-2 per-member figures from the sampler (df inodes/bytes, efsd CPU ticks, disk io_ms).
Window = call start to drain end (last inode change). Prints deleters/commit from summary, then one line per member:
freed inodes (total, during calls, after calls), fragment-inode drain rate per second, efsd CPU seconds in window,
mean disk busy per store device (io_ms/1000 per second of window, averaged over that member's devices, sum/n)."""
import csv, glob, json, os, re, sys
run = sys.argv[1]
txt = open(os.path.join(run, 'summary.txt')).read()
t0 = float(re.search(r'"t_before_calls": ([0-9.]+)', txt).group(1))
tce = float(re.search(r'"t_calls_end": ([0-9.]+)', txt).group(1))
dl = re.search(r'deleters=(\S+)', txt); cm = re.search(r'commit=(\S+)', txt)
print(f"{os.path.basename(run.rstrip('/'))} commit={cm.group(1) if cm else '?'} deleters={dl.group(1) if dl else '?'}")
for f in sorted(glob.glob(os.path.join(run, 'sample-*.csv'))):
    host = os.path.basename(f)[len('sample-'):-4]
    rows = list(csv.DictReader(open(f)))
    if not rows or 'efsd_cpu_ticks' not in rows[0]:
        print(host, 'no cpu/io columns'); continue
    R = [(float(r['t']), int(r['inodes_used']), int(r['bytes_used']), int(r['efsd_cpu_ticks']), int(r['io_ms_sum']), int(r['io_ms_max'])) for r in rows]
    pre = [r for r in R if r[0] <= t0]
    if not pre: print(host, 'no sample before calls'); continue
    b = pre[-1]
    win = [r for r in R if r[0] >= t0]
    ch = [win[k][0] for k in range(1, len(win)) if win[k][1] != win[k-1][1]]
    te = ch[-1] if ch else t0
    e = ([r for r in win if r[0] <= te + 0.5] or [b])[-1]
    lo = min([r[1] for r in win if r[0] <= te + 0.5] or [b[1]])
    at_end = ([r for r in win if r[0] <= tce] or [b])[-1]
    dur = te - t0
    freed = b[1] - lo
    cpu_s = (e[3] - b[3]) / 100.0
    io_s = (e[4] - b[4]) / 1000.0
    ndev = max(1, int(os.environ.get('NDEV', '4')))
    print(f"  {host} freed={freed} during_calls={b[1]-at_end[1]} after_calls={at_end[1]-lo} "
          f"window_s={dur:.2f} after_calls_s={te-tce:.2f} frag_per_s={freed/dur if dur>0 else 0:.0f} "
          f"efsd_cpu_s={cpu_s:.2f} disk_busy_s_per_store={io_s/ndev:.2f} (sum {io_s:.2f} over {ndev} stores)")
