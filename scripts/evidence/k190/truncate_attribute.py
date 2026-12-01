#!/usr/bin/env python3
"""K190 truncate series: what the members said about each own_zeros example between the pwrite() and the read.

truncate_attribute.py DIR TREE...    DIR holds truncate_series.py's TREE-N.json and the kept TREE-N.nI.log files

Per read with a finding (OUT.json keeps up to 20 examples a kind a run): did member 1..3 refuse a record of the
chunk that reads as zeros, between that chunk's pwrite() and the end of the read ("pub-stale ... ci=" at the pack,
"report-apply refused ... ci=" at the apply)? And how long after that pwrite() did the read start?
"""
import collections, datetime, json, re, sys
from pathlib import Path

CS = 128 * 1024
LINE = re.compile(r'^(\S+Z) .*?(pub-stale why=(\S+)|report-apply refused why=(\d+)) .*?ci=(\d+)')

for tree in sys.argv[2:]:
    total, ages = collections.Counter(), []
    for path in sorted(Path(sys.argv[1]).glob(f'{tree}-*.json')):
        d = json.loads(path.read_text())
        found = {(e['read'], e['offset'] // CS): e for e in d['examples'] if e['kind'].startswith('own_zeros')}
        if not found:
            continue
        said = []
        for i in (1, 2, 3):
            for line in path.with_suffix(f'.n{i}.log').read_text(errors='replace').splitlines():
                m = LINE.match(line)
                if m:
                    t = datetime.datetime.fromisoformat(m[1][:-1] + '+00:00').timestamp()
                    said.append((t, int(m[5]), 'pack ' + m[3] if m[3] else 'apply why=' + m[4]))
        off = d['wall_minus_monotonic']
        for (read, chunk), e in found.items():
            lo, hi = e['wrote'] + off - .002, read + off + .05
            why = sorted({w for t, ci, w in said if ci == chunk and lo <= t <= hi})
            total['reads and chunks'] += 1
            total['no refusal of that chunk' if not why else 'refused: ' + ', '.join(why)] += 1
            ages.append(read - e['wrote'])
    ages.sort()
    print(tree, dict(total))
    if ages:
        print(tree, 'seconds from that pwrite() to the read: median %.3f p90 %.3f max %.3f' %
              (ages[len(ages) // 2], ages[int(.9 * len(ages))], ages[-1]))
