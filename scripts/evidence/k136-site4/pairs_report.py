#!/usr/bin/env python3
"""Summarize counts and candidate overlap; inspect raw monitor before verdict.
Usage: pairs_report.py ARTIFACT_DIRECTORY [base final]
Not an equivalence proof: print all pairs, dispersion and the paired interval.
"""
import math,re,statistics,sys
from pathlib import Path
art=Path(sys.argv[1]);base,fix=sys.argv[2:4] if len(sys.argv)>3 else ('base','final')
diffs=[]
for i in range(1,5):
    counts=[]
    for name in (base,fix):
        text=(art/f'pair-{i}-{name}.log').read_text()
        m=re.search(r'K136 utimens: (\d+) create/unlink pairs',text)
        assert m and int(m[1])>0,(i,name)
        counts.append(int(m[1]))
    change=100*(counts[1]/counts[0]-1);diffs.append(change)
    print(f'pair {i} order={base+","+fix if i%2 else fix+","+base} base={counts[0]} fix={counts[1]} change={change:+.3f}%')
mean=statistics.mean(diffs);se=statistics.stdev(diffs)/math.sqrt(len(diffs));ci=3.182446*se
print(f'paired relative change: mean={mean:+.3f}%, sample_sd={statistics.stdev(diffs):.3f}%, SE={se:.3f}%, 95% t interval=[{mean-ci:+.3f},{mean+ci:+.3f}]%')
# This filter names suspicious process families; it cannot establish that
# an unrecognized process or device-I/O load was harmless. Review full samples.
text=(art/'pairs-host.log').read_text()
candidates=set()
for line in text.splitlines():
    if '/efs-t3/' in line:continue
    if re.search(r'(?:efsd|efs-fuse|cc1|gcc |clang |make |python3 |fio |stress|iperf)',line):candidates.add(line)
print('non-owned workload-name candidates:')
for line in sorted(candidates):print(line)
print('Full all-user process/mount/port/memory samples must be reviewed; candidates alone do not certify a quiet window.')
