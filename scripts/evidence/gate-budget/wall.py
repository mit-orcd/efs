#!/usr/bin/env python3
"""Suite wall time the runner's pool order predicts for two versions of tests/budgets.tsv.

  wall.py OLD.tsv NEW.tsv GATE_DIR...   from the repository root; each directory holds timings.tsv
                                        and summary.txt. Writes nothing.

Replays each run's measured command times through scripts/refit_test_budgets.py's copy of the
runner's schedule, once per table. The difference is the effect of the start order alone: a
command's time is assumed not to change with what runs beside it.
"""
import re, sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, 'scripts')
import refit_test_budgets as R


def table(path):
    rows = (l.split('\t') for l in Path(path).read_text().split('\n') if not l.startswith('#'))
    return {f[0].strip()[:150]: (Decimal(f[1]), int(f[2]), f[3]) for f in rows if len(f) >= 7 and f[0] != 'command'}


old, new = table(sys.argv[1]), table(sys.argv[2])
runner = Path('scripts/make_test_summary.sh').read_text()
patterns = [R.runner_pattern(runner, n) for n in ('EXCLUSIVE', 'LANE', 'BESIDE')]
print('| Run | Recorded, s | Replayed old, s | Replayed new, s | New minus old, s |\n|---|---:|---:|---:|---:|')
for d in sys.argv[3:]:
    lines = Path(d, 'timings.tsv').read_text(errors='replace').split('\n')[1:]
    rows = sorted((int(f[0]), f[3], Decimal(f[1])) for f in (l.split('\t') for l in lines) if len(f) >= 4)
    assert [r[0] for r in rows] == list(range(len(rows))), d
    cmds, took = [r[1] for r in rows], {r[0]: r[2] for r in rows}
    wall = int(re.search(r'\((\d+)s\)', Path(d, 'summary.txt').read_text().split('\n')[0])[1])
    a, b = (R.schedule(cmds, t, took, *patterns)['total_s'] for t in (old, new))
    print('| %s | %d | %.0f | %.0f | %+.1f |' % (Path(d).name, wall, a, b, b - a))
