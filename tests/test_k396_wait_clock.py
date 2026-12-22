#!/usr/bin/env python3
"""K396 unit (D64 clock): case i (room wait carried into the upload wait) and
case ii (publish wait on a silent holder, acks on the file from another thread).

Builds tests/k396_wait_clock.c against the real src/client/progress.c and
src/client/bufpool.c with -DEFS_WAIT_HOOKS (stubs: clock, sleep, net deadline).
Exit 0: both green (each wait keeps D64). Exit 1: at least one red, i.e. the
row's reproducer. Exit 2: harness error. No mount, no daemon."""
import os, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = root / 'tests' / 'k396_wait_clock.c'
work = Path(tempfile.mkdtemp(prefix='k396-'))
exe = work / 'k396_wait_clock'
cc = os.environ.get('CC', 'cc')
build = subprocess.run([cc, '-std=gnu11', '-DEFS_WAIT_HOOKS', '-DEFS_WAIT_B_MS=30000u',
                        '-Wall', '-Werror', '-I.', '-Iinclude', '-Isrc/client', '-pthread',
                        '-o', str(exe), str(src)], cwd=root, capture_output=True, text=True)
if build.returncode:
    print(build.stdout, build.stderr)
    sys.exit(2)
rc = 0
for case in ('i', 'ii'):
    run = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=60)
    sys.stdout.write(run.stdout)
    if run.returncode not in (0, 1):
        print('K396 %s: harness error rc=%d %s' % (case, run.returncode, run.stderr))
        sys.exit(2)
    rc = max(rc, run.returncode)
sys.exit(rc)
