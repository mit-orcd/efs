"""usage: trace_of.py RUN STATE:OP [lines]  (in the artifact dir): the writer mount's R3 lines for that case's inode."""
import json, re, sys
from collections import Counter
run, case = sys.argv[1], sys.argv[2]; n = int(sys.argv[3]) if len(sys.argv) > 3 else 12
st, op = case.split(':')
rows = [json.loads(l[4:]) for l in open(run + '.out') if l.startswith('R3C {')]
r = [x for x in rows if x['state'] == st and x['op'] == op][0]
idx = rows.index(r)
pat = re.compile(r'R3 (\d+\.\d+) (\S+) ino=(\d+) rpc=(-?\d+)/(-?\d+) local=(-?\d+)/(-?\d+) (.*)')
lines = [m for m in (pat.search(l) for l in open(run + '-logs/ma.log', errors='replace')) if m]
order = list(dict.fromkeys(m[3] for m in lines))
c = Counter(m[3] for m in lines if m[3] == str(r['ino']))
print(case, json.dumps({k: r[k] for k in ('want', 'A_first', 'A_fresh_after_s') if k in r}))
print(' inodes traced in the case window', c.most_common(4))
if not c: sys.exit()
ino = max(c, key=lambda i: (c[i], order.index(i)))
sel = [m for m in lines if m[3] == ino]
prev = None; shown = 0; same = 0
for m in sel:
    key = (m[2], m[4], m[5], m[6], m[7], re.sub(r'age_ms=\d+', '', m[8]))
    if key == prev: same += 1; continue
    if same: print('     (+%d identical)' % same); same = 0
    prev = key; shown += 1
    if shown <= n: print('  ', m[1], m[2], 'rpc', m[4], m[5], 'local', m[6], m[7], m[8])
if same: print('     (+%d identical)' % same)
print(' distinct lines', shown)
