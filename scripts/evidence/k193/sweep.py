#!/usr/bin/env python3
# usage: sweep.py TREE CMDS LOGDIR BUDGET_S : run recipe lines 4 at a time, resumable; no new start after BUDGET_S
import os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
tree, cmds, logs, budget = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
os.makedirs(logs, exist_ok=True)
res = os.path.join(logs, 'results.tsv')
done = {int(l.split('\t')[0]) for l in open(res)} if os.path.exists(res) else set()
lines = [l.rstrip('\n') for l in open(cmds)]
t0 = time.monotonic()
def run(i):
    if time.monotonic() - t0 > budget: return
    s = time.monotonic()
    with open(os.path.join(logs, '%04d.log' % i), 'w') as f:
        p = subprocess.Popen(lines[i], shell=True, cwd=tree, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        try: rc = p.wait(timeout=max(10, budget + 100 - (s - t0)))
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, 9); p.wait(); rc = 'timeout'
    with open(res, 'a') as r: r.write('%d\t%s\t%.1f\t%s\n' % (i, rc, time.monotonic() - s, lines[i]))
with ThreadPoolExecutor(4) as ex: list(ex.map(run, [i for i in range(len(lines)) if i not in done]))
rows = [l.rstrip('\n').split('\t') for l in open(res)]
print('done %d of %d' % (len(rows), len(lines)))
for r in rows:
    if r[1] != '0': print('FAIL', *r)
