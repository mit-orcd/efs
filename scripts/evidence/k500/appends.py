#!/usr/bin/env python3
"""posix_suite's concurrent_appends cases (overlapping close()s of one file) on one mount; prints the suite's lines and
the mount's k500cost line (cost_count.py: overlap = a PUT over an uncommitted object of the same part).
usage: appends.py ROUNDS   (built tree: make all tests/faults/efsd; EFS_STORE_ROOT and TMPDIR set)"""
import os, re, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402

work = Path(tempfile.mkdtemp(prefix='efs-k500p-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'c', [1, 2, 3], {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')})
try:
    c.start(1, join=None)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    a = k.Mount(c, 1, 'a')
    for n in range(int(sys.argv[1])):
        d = a.path / f'r{n}'
        d.mkdir()
        p = subprocess.run([sys.executable, str(root / 'tests/posix/posix_suite.py'), str(d), '--filter',
                            'concurrent_appends'], capture_output=True, text=True, timeout=400)
        print(f'ROUND {n} rc={p.returncode} ' + ' | '.join(x for x in p.stdout.splitlines() if 'concurrent' in x or 'FAIL' in x),
              flush=True)
    a.close()
    log = a.logp.read_text(errors='replace')
    got = re.findall(r'efs: k500cost puts=(\d+) replays=(\d+) overlap=(\d+)', log)
    print('APPENDS puts=%s replays=%s overlap=%s' % (got[-1] if got else ('noline',) * 3),
          'stale_lines=%d' % len(re.findall(r'^.*report-stale:', log, re.M)))
finally:
    c.stop_all()
