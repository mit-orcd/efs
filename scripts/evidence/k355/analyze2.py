#!/usr/bin/env python3
"""analyze2.py RUNDIR: per member, measured from the start of the calls (t_before_calls), using the 0.5 s df sampler.
Reports sampler coverage (first/last sample relative to the calls, so a truncated sampler shows), inodes freed during
the calls (inode count at call start minus at call end), freed after the calls, total freed, drain end (last inode change),
and rates. Journal-empty time from the driver. One line per member."""
import csv, glob, json, os, re, sys
run = sys.argv[1]
txt = open(os.path.join(run, 'summary.txt')).read()
t0 = float(re.search(r'"t_before_calls": ([0-9.]+)', txt).group(1))
tce = float(re.search(r'"t_calls_end": ([0-9.]+)', txt).group(1))
mj = re.search(r'"t_journal_empty": ([0-9.]+)', txt)
tje = float(mj.group(1)) if mj else None
for f in sorted(glob.glob(os.path.join(run, 'sample-*.csv'))):
    host = os.path.basename(f)[len('sample-'):-4]
    rows = [(float(r['t']), int(r['inodes_used']), int(r['bytes_used'])) for r in csv.DictReader(open(f))]
    if not rows:
        print(host, 'empty sample'); continue
    first, last = rows[0][0], rows[-1][0]
    pre = [r for r in rows if r[0] <= t0]
    if not pre:
        print(host, 'no sample before calls'); continue
    base_i, base_b = pre[-1][1], pre[-1][2]
    during = [r for r in rows if t0 < r[0] <= tce]
    at_end = (during[-1] if during else pre[-1])
    post = [r for r in rows if r[0] > tce]
    cover_end = last - tce
    # drain end: last sample where inodes changed (over the whole window after call start)
    window = [r for r in rows if r[0] >= t0]
    changes = [window[k][0] for k in range(1, len(window)) if window[k][1] != window[k-1][1]]
    drain_t = changes[-1] if changes else t0
    low_i = min(r[1] for r in window if r[0] <= drain_t + 0.5)
    freed_calls = base_i - at_end[1]
    freed_after = at_end[1] - low_i
    freed_total = base_i - low_i
    dur_total = drain_t - t0
    dur_after = drain_t - tce
    gib = 2**30
    print(f"{host} sampler_covers_to_calls_end_plus_s={cover_end:+.0f} "
          f"freed_during_calls={freed_calls} freed_after={freed_after} freed_total={freed_total} "
          f"freed_total_GiB={(base_b-min(r[2] for r in window if r[0] <= drain_t+0.5))/gib:.2f} "
          f"start_to_flat_s={dur_total:.1f} after_calls_s={dur_after:.1f} "
          f"frag_per_s_total={freed_total/dur_total if dur_total>0 else 0:.0f} "
          f"journal_empty_after_calls_s={(tje-tce) if tje else float('nan'):.2f}")
