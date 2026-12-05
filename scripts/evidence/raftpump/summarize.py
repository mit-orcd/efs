#!/usr/bin/env python3
"""raftpump piece 1: summarize one member's pump-pass lines (scripts/evidence/raftpump/obs.patch).

Usage: python3 scripts/evidence/raftpump/summarize.py OBS_FILE [START_US END_US]
Only passes whose monotonic start lies in [START_US, END_US] count (load.py prints both). Counts
passes, passes with appended entries for one or both groups, the log barriers per pass, and for
passes with both groups the time of every barrier after the first as a share of the pass.
Drop rule (brief): both-group passes under 1 in 20 of passes with entries, or that share under 5 percent."""
import re, statistics, sys

pat = re.compile(r'(\w+)=(-?\d+)')
rows = []
for line in open(sys.argv[1]):
    if line.startswith('pass '):
        rows.append({k: int(v) for k, v in pat.findall(line)})
if len(sys.argv) > 3:
    lo, hi = int(sys.argv[2]), int(sys.argv[3])
    rows = [r for r in rows if lo <= r['t'] <= hi]
entries = [r for r in rows if r['groups']]
both = [r for r in rows if r['groups'] == 3]
print('passes %d, with appended entries %d (group 0 only %d, group 2 only %d, both %d)' % (
    len(rows), len(entries), sum(r['groups'] == 1 for r in rows), sum(r['groups'] == 2 for r in rows), len(both)))
print('roles seen (0 follower, 1 candidate, 2 leader): group0 %s group2 %s' % (
    sorted({r['role0'] for r in rows}), sorted({r['role2'] for r in rows})))
if entries:
    print('both-group passes per pass with entries: 1 in %.1f (%.1f%%)' % (
        len(entries) / max(len(both), 1), 100.0 * len(both) / len(entries)))
for name, sel in (('one group', [r for r in entries if r['groups'] != 3]), ('both groups', both)):
    if not sel:
        continue
    us = sorted(r['us'] for r in sel)
    print('%s: n=%d pass us median %d p90 %d; runs median %d max %d; barriers median %d max %d; '
          'first barrier us median %d; later barriers us median %d' % (
              name, len(sel), statistics.median(us), us[int(0.9 * (len(us) - 1))],
              statistics.median(r['runs'] for r in sel), max(r['runs'] for r in sel),
              statistics.median(r['barriers'] for r in sel), max(r['barriers'] for r in sel),
              statistics.median(r['b1'] for r in sel), statistics.median(r['brest'] for r in sel)))
if both:
    tot = sum(r['us'] for r in both)
    rest = sum(r['brest'] for r in both)
    shares = sorted(100.0 * r['brest'] / r['us'] for r in both if r['us'])
    print('both-group passes: later barriers %d us of %d us pass time = %.1f%% (per-pass share median %.1f%%)' % (
        rest, tot, 100.0 * rest / tot if tot else 0.0, statistics.median(shares) if shares else 0.0))
    if entries:
        print('share of all entry-pass time on this member: %.1f%%' % (
            100.0 * rest / max(sum(r['us'] for r in entries), 1)))
