#!/usr/bin/env python3
"""K231: does the ghost row of a renamed-over file that nobody has open stay in the mount's table?

python3 rename_rows.py [N]   one mount, three loopback members: N (default 10000) times write `v` (created once, then
rewritten and closed), create `m`, rename(m, v) in one directory; the victim is closed and not open at the rename.
A measurement build (see the K231 page) prints `k231-rows <inode_count of the table that holds the directory's files>` to
the mount log every 1000 renames; this script prints those numbers as `RENAME-ROWS N [...]`.
EFS_EVIDENCE_PORTS=lo-hi is required. Linux, FUSE. Run from the tree under test (it uses tests/k33_daemons.py)."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10000
work = Path(tempfile.mkdtemp(prefix='efs-k231r-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=30)
    a = k.Mount(c, 1, 'mntA')
    d = a.path / 'd'
    d.mkdir()
    for i in range(N):
        (d / 'v').write_bytes(b'v')
        (d / 'm').write_bytes(b'm')
        os.rename(d / 'm', d / 'v')
    rows = [x.split('k231-rows ')[1] for x in a.logp.read_text(errors='replace').splitlines() if 'k231-rows ' in x]
    for x in a.logp.read_text(errors='replace').splitlines():
        if 'k231-dump' in x: print(x[x.index('k231-dump'):])
    print('RENAME-ROWS', N, rows)
    for x in a.logp.read_text(errors='replace').splitlines():
        if 'k231-vic ' in x or 'k231-at ' in x:
            print(x[x.index('k231-'):])  # patch 'vic' variant only
finally:
    c.stop_all()
    if os.environ.get('K231_KEEP'):
        print('kept', work)  # the patch 'vic' variant: the mount log holds the backtraces
    else:
        subprocess.run(['rm', '-rf', str(work)])
