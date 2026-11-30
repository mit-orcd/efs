#!/usr/bin/env python3
"""posix_run.py OUT_DIR: tests/posix/posix_suite.py (mount a) and posix_2client.py (mounts a, b) on three private
loopback members, TCP. Run from the root of a built tree through scripts/evidence/k185/gate_ports.py. Writes the two
logs to OUT_DIR and prints each one's exit code, its failing lines and its last lines. Judges nothing itself."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
assert k.fuse_ok(), 'NOTRUN: FUSE unavailable'
work = Path(tempfile.mkdtemp(prefix='efs-k206-posix-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='64G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    a, b = k.Mount(c, 1, 'mnta'), k.Mount(c, 2, 'mntb')
    for name, argv in (('posix', ['tests/posix/posix_suite.py', str(a.path), '--jobs', '4']),
                       ('posix2', ['tests/posix/posix_2client.py', '--local', str(a.path), str(b.path)])):
        log = out / (name + '.log')
        with open(log, 'w') as f:
            rc = subprocess.run([sys.executable, '-u', *argv], stdout=f, stderr=subprocess.STDOUT, timeout=1500).returncode
        lines = log.read_text(errors='replace').splitlines()
        print('%s rc=%d' % (name, rc))
        print('\n'.join([x[:200] for x in lines if 'FAIL' in x][:40] + [x[:200] for x in lines[-4:]]), flush=True)
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
