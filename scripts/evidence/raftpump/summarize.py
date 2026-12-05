#!/usr/bin/env python3
"""raftpump: summarize one member's pump-pass lines (scripts/evidence/raftpump/obs.patch).

Usage: python3 scripts/evidence/raftpump/summarize.py OBS_FILE [START_US END_US]
Only passes whose monotonic start lies in [START_US, END_US] count (load.py prints both).
A pass "appended new entries" for a group when that group's last log index grew during the pass
(retransmits and duplicates do not count). Time is the pump thread's own fdatasync() time:
f1 the first call of the pass, frest every later one (what one sync per pass could save).
Drop rule (brief): passes with new entries for both groups under 1 in 20 of passes with new entries,
or frest under 5 percent of those passes' time."""
import re, statistics, sys

pat = re.compile(r'(\w+)=(-?\d+)')
rows = []
for line in open(sys.argv[1]):
    if line.startswith('pass '):
        rows.append({k: int(v) for k, v in pat.findall(line)})
if len(sys.argv) > 3:
    lo, hi = int(sys.argv[2]), int(sys.argv[3])
    rows = [r for r in rows if lo <= r['t'] <= hi]
new = [r for r in rows if r['new']]
both = [r for r in rows if r['new'] == 3]
carried_both = sum(r['carried'] == 3 for r in rows)
print('passes %d; carried entries for both groups %d; new entries %d (group 0 only %d, group 2 only %d, both %d)' % (
    len(rows), carried_both, len(new), sum(r['new'] == 1 for r in rows), sum(r['new'] == 2 for r in rows), len(both)))
if new:
    print('both-new passes per pass with new entries: %.1f%%' % (100.0 * len(both) / len(new)))
for name, sel in (('one group new', [r for r in new if r['new'] != 3]), ('both groups new', both)):
    if not sel:
        continue
    us = sorted(r['us'] for r in sel)
    print('%s: n=%d pass us median %d p90 %d; runs median %d; fdatasync per pass median %d max %d; '
          'first fdatasync us median %d; later fdatasync us median %d' % (
              name, len(sel), statistics.median(us), us[int(0.9 * (len(us) - 1))],
              statistics.median(r['runs'] for r in sel), statistics.median(r['fsyncs'] for r in sel),
              max(r['fsyncs'] for r in sel), statistics.median(r['f1'] for r in sel),
              statistics.median(r['frest'] for r in sel)))
if both:
    tot = sum(r['us'] for r in both)
    rest = sum(r['frest'] for r in both)
    print('both-new passes: later fdatasync %d us of %d us pass time = %.1f%%' % (
        rest, tot, 100.0 * rest / tot if tot else 0.0))
    print('later fdatasync per second of load window: %.1f ms/s' % (
        rest / 1000.0 / max((rows[-1]['t'] - rows[0]['t']) / 1e6, 1e-9)))
