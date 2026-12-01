#!/usr/bin/env python3
"""compare.py BASE_TREE BRANCH_TREE: command times of two whole runs (timings.tsv), split by whether the command's
test stops a k33_daemons Cluster (it names `stop_all` and `k33_daemons`, directly or through a tests/live driver)."""
import re, sys
from pathlib import Path

base, br = map(Path, sys.argv[1:3])


def read(tree):
    rows = {}
    for line in (tree / 'timings.tsv').read_text().splitlines()[1:]:
        i, s, rc, cmd = line.split('\t')[:4]
        rows[cmd.replace(str(tree), 'TREE')] = (float(s), int(rc))
    return rows


def uses_cluster(cmd):
    seen, todo = set(), [br / x for x in re.findall(r'tests/[\w/]+\.py', cmd)]
    while todo:
        p = todo.pop()
        if p in seen or not p.is_file():
            continue
        seen.add(p)
        t = p.read_text(errors='replace')
        if 'k33_daemons' in t and 'stop_all' in t and p.name != 'k33_daemons.py':
            return True
        todo += [br / x for x in re.findall(r"tests/(?:live/)?\w+\.py", t)]
        todo += [br / 'tests/live' / x for x in re.findall(r"'live' / '(\w+\.py)'|tests/live'?\s*/\s*'(\w+\.py)", t) for x in x if x]
    return False


a, b = read(base), read(br)
both = [c for c in a if c in b and a[c][1] == 0 and b[c][1] == 0]
for name, cmds in (('stops a k33 cluster', [c for c in both if uses_cluster(c)]),
                   ('other commands', [c for c in both if not uses_cluster(c)])):
    x, y = sum(a[c][0] for c in cmds), sum(b[c][0] for c in cmds)
    d = sorted(a[c][0] - b[c][0] for c in cmds)
    print(f'{name}: {len(cmds)} commands passing in both; base {x:.1f} s, branch {y:.1f} s, difference {x - y:+.1f} s; '
          f'faster {sum(v > 0.05 for v in d)}, slower {sum(v < -0.05 for v in d)}, median difference {d[len(d) // 2]:+.2f} s')
    if name.startswith('stops'):
        top = sorted(cmds, key=lambda c: a[c][0] - b[c][0])
        for c in top[-8:][::-1] + top[:5]:
            print(f'  {a[c][0] - b[c][0]:+7.1f} s  {a[c][0]:6.1f} -> {b[c][0]:6.1f}  {c[:110]}')
