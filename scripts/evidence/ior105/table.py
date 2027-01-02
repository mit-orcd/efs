"""table.py --csv comparison.csv | table.py RUNDIR_c01 c02 c03 c04 (each holds events.jsonl; order base,cand,base,cand)."""
import csv, json, sys
from pathlib import Path
CASES = ['easy_write', 'easy_read', 'hard_write', 'hard_read']

def rows():
    if sys.argv[1] == '--csv':
        for r in csv.DictReader(open(sys.argv[2])):
            c = r['case'].replace('-', '_')
            if c.replace('ior_', '') in CASES:
                yield int(r['round'][1:]), r['transport'].lower().split()[0], c.replace('ior_', ''), float(r['wall_MiBs'])
    else:
        for n, d in enumerate(sys.argv[1:5], 1):
            for line in (Path(d)/'events.jsonl').read_text().splitlines():
                e = json.loads(line)
                if 'ior' in e:
                    yield n, 'rdma' if 'rdma' in e['tag'] else 'tcp', e['ior'], e['mibs']

def med(v):
    v = sorted(v)
    n = len(v)
    return v[n//2] if n % 2 else (v[n//2-1] + v[n//2]) / 2

data = {}
for n, tr, case, x in rows():
    data.setdefault((tr, case), {}).setdefault(n, []).append(x)
print('| Transport | Case | Base 1 | Candidate 1 | Base 2 | Candidate 2 | Base (6) | Candidate (6) | Change | Slowest candidate | Fastest base | Candidate slower anywhere? |')
print('|---|---|' + '---:|'*9 + '---|')
for tr, name in [('rdma', 'RDMA'), ('tcp', 'TCP over IB')]:
    for case in CASES:
        s = data[(tr, case)]
        assert sorted(s) == [1, 2, 3, 4] and all(len(s[i]) == 3 for i in s), (tr, case, s)
        b, c = s[1] + s[3], s[2] + s[4]
        print('| %s | %s | %s | %.2f | %.2f | %+.1f%% | %.2f | %.2f | %s |' % (
            name, case.replace('_', ' '), ' | '.join('%.2f' % med(s[i]) for i in (1, 2, 3, 4)), med(b), med(c),
            (med(c)/med(b)-1)*100, min(c), max(b), 'yes' if min(c) < max(b) else 'no'))
