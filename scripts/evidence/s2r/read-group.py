"""read-group.py RUNDIR GROUP: one finished attempt's group verdict, its labels, rows it answers, transport lines."""
import collections, csv, pathlib, re, sys

run, group = pathlib.Path(sys.argv[1]), sys.argv[2]
csv.field_size_limit(10 ** 9)
for r in csv.DictReader(open(run / 'groups.tsv'), delimiter='\t'):
    print('group', r)
labels, rows = {}, collections.Counter()
passed = []
for r in csv.DictReader(open(run / 'results.tsv'), delimiter='\t', quoting=csv.QUOTE_NONE):
    rows[r['verdict']] += 1
    if r['verdict'] == 'PASS':
        passed.append(r['row'])
    if r['verdict'] == 'FAIL':
        print('ROW FAIL', r['row'], r['reason'][:600])
    for c in (r['checks'] or '').split(','):
        name, _, state = c.rpartition(':')
        if name.startswith(group + '/'):
            labels.setdefault(name, {}).setdefault(state, []).append(r['row'])
print('plan', r['plan'], 'sha', r['sha'], 'rows', dict(rows), 'PASS rows', passed)
c = collections.Counter(s for v in labels.values() for s in v)
print('labels', len(labels), dict(c))
for name, v in sorted(labels.items()):
    if set(v) != {'PASS'}:
        for state, who in v.items():
            reasons = []
            for r in csv.DictReader(open(run / 'results.tsv'), delimiter='\t', quoting=csv.QUOTE_NONE):
                if r['row'] in who:
                    label = name.split('/', 1)[1]
                    reasons += [p for p in r['reason'].split('; ') if label in p]
            print(' ', name, state, who, sorted(set(reasons))[:3])
t = collections.Counter()
for f in run.rglob('*.log'):
    if f.stat().st_size < 3e8 and 'mdraft' not in f.parts:
        with open(f, 'rb') as h:
            for line in h:
                m = re.search(rb'transport (rdma|tcp)[^\r\n"]{0,40}', line)
                if m:
                    t[m.group(0).decode(errors='replace')] += 1
print('transport lines', dict(t.most_common(8)))
for f in sorted(run.rglob('results.tsv'))[1:] + sorted(run.rglob('reps.tsv')):
    lines = f.read_text(errors='replace').splitlines()
    if lines and lines[0].split('\t')[:3] == ['label', 'i', 'rc']:
        bad = [l for l in lines[1:] if l.split('\t')[2] != '0']
        print(f.relative_to(run), 'reps', len(lines) - 1, 'nonzero', len(bad), bad[:10])
