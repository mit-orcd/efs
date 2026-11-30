#!/usr/bin/env python3
"""compare-report.py WORK [FIRST]: the tables of a compare.sh run (alone runs and gates, devel against the change).

FIRST is the first gate whose change tree holds the whole change (default 1);
change gates before it are shown in their own column group, "part".
"""
import glob, os, re, statistics as st, sys

W = sys.argv[1]
FIRST = int(sys.argv[2]) if len(sys.argv) > 2 else 1
for name in ('alone.tsv', 'after.tsv'):
    if not os.path.exists(W + '/' + name):
        continue
    print('== %s: command | devel runs | change runs (seconds)' % name)
    runs, bad = {}, []
    for line in open(W + '/' + name).read().split('\n')[1:]:
        if line:
            tag, run, sec, rc, cmd = line.split('\t')
            runs.setdefault(cmd, {}).setdefault(tag, []).append(float(sec))
            if rc != '0':
                bad.append(line)
    for cmd, t in runs.items():
        print('%s | %s | %s' % (cmd, ' '.join('%.2f' % x for x in t.get('dev', [])), ' '.join('%.2f' % x for x in t.get('new', []))))
    print('runs with rc != 0: %s' % (bad or 'none'))
    if name == 'alone.tsv':
        alone = runs

gates = []  # (round, tree, summary lines, {command: (seconds, rc, budget)})
for d in glob.glob(W + '/*/gate-[0-9]'):
    rows = {}
    for line in open(d + '/timings.tsv').read().split('\n')[1:]:
        f = line.split('\t')
        if len(f) >= 4:
            rows[f[3].strip()] = (float(f[1]), int(f[2]), float(f[4]) if len(f) > 4 and f[4] else None)
    summary = open(d + '/summary.txt').read().split('\n')
    for line in summary:  # the runner records NOTRUN with exit status 0: not a pass
        f = line.split('\t')
        if f[0] == 'NOTRUN' and f[2] in rows:
            rows[f[2]] = (rows[f[2]][0], 'NOTRUN', rows[f[2]][2])
    gates.append((int(d[-1]), d.split('/')[-2], summary, rows))
gates.sort()
fails = lambda s: sorted(l.split('\t')[2] for l in s if re.match(r'\d+\t', l))
over = lambda s: sorted(l.split('\t')[4] for l in s if l.startswith('OVERBUDGET\t'))
print('\n== gates')
for k, tag, s, rows in gates:
    print('gate %d %s: %s' % (k, tag, s[0]))
groups = [('devel', [g for g in gates if g[1] == 'dev']),
          ('part', [g for g in gates if g[1] == 'new' and g[0] < FIRST]),
          ('change', [g for g in gates if g[1] == 'new' and g[0] >= FIRST])]
groups = [(n, m) for n, m in groups if m]
order = [g for n, m in groups for g in m]
header = ' | '.join(n + ' ' + ' '.join('g%d' % g[0] for g in m) for n, m in groups)
print('\n== seconds in gate: command | ' + header)
every = set().union(*[g[3] for g in gates])
# every command with a limit of 5 s or less that came to 4 s in any gate, and the commands that moved
near = [c for c in every if any(c in g[3] and g[3][c][0] >= 4.0 and (g[3][c][2] or 5) <= 5 for g in gates)]
show = list(alone) + sorted(set(near) - set(alone))
def table(commands):
    for c in commands:
        cell = lambda g: ('%.1f%s' % (g[3][c][0], '' if g[3][c][1] == 0 else '(NOTRUN)' if g[3][c][1] == 'NOTRUN' else '(rc %d)' % g[3][c][1])) if c in g[3] else '-'
        print('%s | %s' % (c[:100], ' | '.join(' '.join(cell(g) for g in m) for n, m in groups)))

table(show)
# the two side-by-side series of the change's runner: each command, passes N of N and longest time against its budget
runner = open(W + '/new/tree/scripts/make_test_summary.sh').read()
for name in ('LANE', 'BESIDE'):
    found = re.search(r'^' + name + r'=re\.compile\((.*?)\)\n', runner, re.S | re.M)
    if not found:
        continue
    pattern = re.compile(''.join(re.findall(r'"([^"]*)"', found[1])))
    members = sorted(c for c in every if pattern.search(c))
    print('\n== %s: command | %s' % (name, header))
    table(members)
    print('%s: command | budget | %s' % (name, ' | '.join(n + ' passed/runs, longest s' for n, m in groups)))
    for c in members:
        cells = []
        for n, m in groups:
            runs = [g[3][c] for g in m if c in g[3]]
            cells.append('%d/%d %.1f' % (sum(r[1] == 0 for r in runs), len(runs), max(r[0] for r in runs)) if runs else '-')
        budget = next(g[3][c][2] for g in order if c in g[3])
        print('%s | %s | %s' % (c[:100], budget or '-', ' | '.join(cells)))
print('\n== failures and over-budget commands')
base = set(fails(gates[0][2]))
for k, tag, s, rows in order:
    f = fails(s)
    print('gate %d %s: FAIL %d (not in gate %d: %s; absent here: %s)' % (
        k, tag, len(f), gates[0][0], sorted(set(f) - base), sorted(base - set(f))))
    print('   OVERBUDGET %d: %s' % (len(over(s)), '; '.join(c[:60] for c in over(s))))
for name, m in groups:
    wall = [float(re.search(r'\((\d+)s\)', g[2][0])[1]) for g in m]
    print('wall %s: %s median %.0f s' % (name, ' '.join('%.0f' % w for w in wall), st.median(wall)))
