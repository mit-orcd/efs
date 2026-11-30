#!/usr/bin/env python3
"""k33-phases.py TEST [ARGS]: run a tests/k33_daemons.py cluster test and print the
time of every harness step (start of the test to the step's start, its duration),
then the total. Run from the tree under test."""
import functools, os, runpy, shutil, sys, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

T0 = time.monotonic()
depth = [0]


def timed(owner, name):
    f = getattr(owner, name)

    @functools.wraps(f)
    def w(*a, **kw):
        t = time.monotonic()
        depth[0] += 1
        try:
            return f(*a, **kw)
        finally:
            depth[0] -= 1
            extra = ' '.join(str(x) for x in a[1:3] if isinstance(x, (int, str)))[:40]
            print('STEP %7.2f %6.2f %s%s %s' % (t - T0, time.monotonic() - t, '  ' * depth[0], name, extra), flush=True)
    setattr(owner, name, w)


for n in ('start', 'wait_members', 'wait_voters', 'stop', 'stop_all'):
    if hasattr(k.Cluster, n):
        timed(k.Cluster, n)
timed(k, 'place_leaders')
timed(shutil, 'rmtree')
sys.argv = sys.argv[1:]
try:
    runpy.run_path(sys.argv[0], run_name='__main__')
finally:
    print('STEP %7.2f   0.00 end' % (time.monotonic() - T0), flush=True)
