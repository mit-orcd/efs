#!/usr/bin/env python3
"""K204: what the writer and the publications got in a placed-leadership stress.

eio_sum.py CELL...  where CELL holds log/run*.log (stress.py output) and t/N/efs-k208s-*/k208s/*.log (the kept logs).
One line per cell, summed over its runs.
"""
import glob
import re
import sys


def read(pattern):
    return ''.join(open(p, errors='replace').read() for p in sorted(glob.glob(pattern)))


for cell in sys.argv[1:]:
    logs = sorted(glob.glob(cell + '/log/run*.log'), key=lambda p: int(re.search(r'run(\d+)\.log$', p)[1]))
    runs = [open(p).read() for p in logs]
    eio = [sum(map(int, re.findall(r'^  (\d+) x fsync\(\): EIO', r, re.M))) for r in runs]
    ok = sum(int(n) for r in runs for n in re.findall(r' (\d+) fsync\(\) 0,', r))
    shrinks = sum(int(n) for r in runs for n in re.findall(r' (\d+) shrinks,', r))
    members = read(cell + '/t/*/efs-k208s-*/k208s/n[0-9].log')
    mount = read(cell + '/t/*/efs-k208s-*/k208s/a.log')
    print('%s: runs %d, shrinks 0 %d, fsync() 0 %d, fsync() EIO %d in %d runs (a run: %s), unit refusals rc=-13 %d, '
          'finisher-abort lines %d, report-no-progress lines %d' % (
              cell, len(runs), shrinks, ok, sum(eio), sum(map(bool, eio)), ' '.join(map(str, eio)),
              len(re.findall(r'report-receipt .* how=ran rc=-13 .* phase=unit ', members)),
              members.count('(finisher abort)'), mount.count('report-no-progress')))
