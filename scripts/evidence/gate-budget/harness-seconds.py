#!/usr/bin/env python3
"""harness-seconds.py TREE NAME=gate-dir ... (one gate dir must be named devel: the reference). Compares the gates'
failure and over-budget sets, and sums the seconds of the tests that use the cluster harness (their file, or a
scripts/ file they name, mentions k33_daemons), split into the pool and the serial phases (EXCLUSIVE, LANE and BESIDE
of the runner). A gate-dir holds timings.tsv and summary.txt."""
import re, sys
from pathlib import Path
tree = Path(sys.argv[1])
sys.path.insert(0, str(tree / 'scripts'))
from refit_test_budgets import runner_pattern  # noqa: E402
runner = (tree / 'scripts/make_test_summary.sh').read_text()
serial = [runner_pattern(runner, n) for n in ('EXCLUSIVE', 'LANE', 'BESIDE')]
def uses(cmd):
    for f in re.findall(r'(?:tests|scripts)/[\w./-]+\.py', cmd):
        p = tree / f
        if p.is_file():
            t = p.read_text(errors='replace')
            if 'k33_daemons' in t or any(g != f and (tree / g).is_file() and 'k33_daemons' in (tree / g).read_text(errors='replace')
                                         for g in re.findall(r'scripts/[\w./-]+\.py', t)):
                return True
    return False
sets = {}
for arg in sys.argv[2:]:
    name, d = arg.split('=')
    rows = [l.split('\t') for l in Path(d, 'timings.tsv').read_text().splitlines()[1:]]
    summ = Path(d, 'summary.txt').read_text().splitlines()
    sets[name] = (sorted(l.split('\t')[2] for l in summ if re.match(r'\d+\t', l)),
                  sorted(l.split('\t')[4] for l in summ if l.startswith('OVERBUDGET')))
    pool = ser = 0.0; n = 0
    for r in rows:
        sec, cmd = float(r[1]), r[3]
        if uses(cmd):
            n += 1
            if any(p.search(cmd) for p in serial):
                ser += sec
            else:
                pool += sec
    print('%-8s harness tests %d pool_s %.1f serial_s %.1f' % (name, n, pool, ser))
ref = sets.get('devel')
for name, (f, o) in sets.items():
    print(name, 'fail', len(f), 'over', len(o), '| fail only here', sorted(set(f) - set(ref[0])), 'only devel', sorted(set(ref[0]) - set(f)),
          '| over only here', sorted(set(o) - set(ref[1])), 'only devel', sorted(set(ref[1]) - set(o)))
