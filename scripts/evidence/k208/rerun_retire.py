#!/usr/bin/env python3
"""The Nov 30 K208 rerun's diagnosis: what became of each TXN_RETIRE that census_split.py's runs counted over a stage
written again. From the saved raft logs: whether a commit DECIDE entry lies between the last re-PREPARE and the retire,
and whether any shard of that transaction got a commit RESOLVE after the last re-PREPARE (or ever). Per cluster with
kept member logs: commit DECIDE entries that every later RESOLVE answered with abort, beside the members'
"decide rc=-7 (finisher abort)" lines. A raft log holds no apply verdicts.

    K209_ORDER_BASE=order.py rerun_retire.py DIAGDIR RAFTDIR CLUSTERDIR
DIAGDIR = the diagnosis runs' logs, RAFTDIR = the saved raft-*.log files, CLUSTERDIR = the kept efs-k208* directories."""
import collections, glob, importlib.util, os, re, sys

spec = importlib.util.spec_from_file_location('order', os.environ['K209_ORDER_BASE'])
o = importlib.util.module_from_spec(spec)
spec.loader.exec_module(o)
D, R, C = sys.argv[1:]
runs = []
for f in sorted(glob.glob(D + '/*.log')):
    for m in re.finditer(r'K209-census (\S+) .*raft \S*/(raft-\w+\.log)', open(f).read()):
        runs.append((os.path.basename(f), m[1], m[2]))
total = collections.defaultdict(collections.Counter)
examples = []
for run, cluster, raft in runs:
    seq, pub = collections.defaultdict(list), set()
    for (g, i), e in sorted(o.entries(f'{R}/{raft}').items()):
        for c in o.commands(e):
            if c[0] == o.PREPARE and c[1] == o.PUBLISH:
                tx, _, sh, key, _ = o.prepare(c)
                pub.add(tx)
                if key[2] != o.INODE:
                    seq[g, tx].append((i, 'P', sh, 0))
            elif c[0] in (o.DECIDE, o.RESOLVE) and c[1:17] in pub:
                seq[g, c[1:17]].append((i, 'D' if c[0] == o.DECIDE else 'R', int.from_bytes(c[17:21], 'big'), c[21]))
            elif c[0] == o.RETIRE and c[1:17] in pub:
                seq[g, c[1:17]].append((i, 'T', 0, 0))
    n = collections.Counter()
    for (g, tx), ev in seq.items():
        commit_at = [i for i, k, _, d in ev if k == 'D' and d == 1]
        commit_resolved = [i for i, k, _, d in ev if k == 'R' and d == 1]
        for i in commit_at:
            later = [d for j, k, _, d in ev if k == 'R' and j > i]
            n['commit DECIDE, every later RESOLVE abort'] += bool(later) and 1 not in later
            n['commit DECIDE, no later RESOLVE'] += not later
        resolved, again = set(), {}
        for i, k, sh, _ in ev:
            if k == 'P' and sh in resolved:
                again[sh] = i
            elif k == 'R':
                resolved.add(sh)
                again.pop(sh, None)
            elif k == 'T' and again:
                last = max(again.values())
                between = [d for j, kk, _, d in ev if kk == 'D' and last < j < i]
                n['flagged retires'] += 1
                n['flagged: commit DECIDE between re-PREPARE and retire'] += 1 in between
                n['flagged: no DECIDE between'] += not between
                n['flagged: commit RESOLVE after the re-PREPARE'] += any(j > last for j in commit_resolved)
                n['flagged: commit RESOLVE ever'] += bool(commit_resolved)
                if 1 in between and not any(x[0] == run for x in examples):
                    examples.append((run, raft, tx.hex(), f'group {g}', f're-PREPARE {last}', f'retire {i}',
                                     'DECIDE (index, decision) ' + str([(j, d) for j, kk, _, d in ev if kk == 'D'])))
    members = glob.glob(f'{C}/{cluster}/n[0-9].log')
    tree = run.split('-')[1]
    if members:
        lines = sum(open(p, errors='replace').read().count('decide rc=-7 (finisher abort)') for p in members)
        print(f'{run:22} {cluster:30} commit DECIDEs then aborted {n["commit DECIDE, every later RESOLVE abort"]:3}, '
              f'never resolved {n["commit DECIDE, no later RESOLVE"]}; member "decide rc=-7" lines {lines}')
    total[tree].update(n)
for tree, n in sorted(total.items()):
    print(tree, dict(n))
for x in examples:
    print('example', *x)
print(len(runs), 'raft logs')
