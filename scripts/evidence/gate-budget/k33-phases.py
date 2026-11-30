#!/usr/bin/env python3
"""k33-phases.py TEST [ARGS]: run a tests/k33_daemons.py cluster test and print the
time of every harness step (start of the test to the step's start, its duration),
the commit index of groups 0 and 2 once leaders are placed and again before the
cluster stops (ENTRIES lines), a JOIN line (joiner retries because the seed did not
answer, and HELLOs the seed held and answered with its proposal, which only a daemon
with the unmerged join-event product change logs), then the total.
Run from the tree under test."""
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


def entries(c, when):
    try:
        i = next(i for i in sorted(c.procs) if c.alive(i))
        print('ENTRIES %s %d %d' % (when, k.kv_position(c, i, 0)[1], k.kv_position(c, i, 2)[1]), flush=True)
    except Exception as e:  # a measurement must not change the test's verdict
        print('ENTRIES %s unread: %s' % (when, e), flush=True)


place, stop_all = k.place_leaders, k.Cluster.stop_all


def place_counted(c, *a, **kw):
    place(c, *a, **kw)
    entries(c, 'placed')


def stop_counted(c, *a, **kw):
    entries(c, 'stop')
    logs = ''.join(p.read_text(errors='replace') for p in c.dir.glob('n*.log'))
    print('JOIN retries %d held %d' % (logs.count('does not answer; retrying'),
                                       logs.count('answered with the formation proposal')), flush=True)
    return stop_all(c, *a, **kw)


k.place_leaders, k.Cluster.stop_all = place_counted, stop_counted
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
