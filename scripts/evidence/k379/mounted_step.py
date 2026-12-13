#!/usr/bin/env python3
"""K379 through the real request path: four members on loopback, group 0 led by node 1 and group 2 by node 4, so
each leader hosts only one metadata group and must ask the other's leader for its lane stamps.

Run from a built tree (`make tests/faults/efsd efs-fuse efs-mgmt`) with EFS_STORE_ROOT set. Writes eight 4 MiB
files (four in each metadata group), truncates each to 0, then waits for `gc-status` on each leader to show truncate histories pending and then none.
PASS: each leader is seen with pending > 0, both reach 0 in 30 s and neither leader counted an unswept skip. Before the fix it never reaches 0."""
import os, re, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402


def status(c, node):
    rc, text = k.mgmt(c.env, 'gc-status', c.ep(node))
    m = re.search(r'trunc_pending group0=(\d+) group2=(\d+)', text)
    assert rc == 0 and m, text
    u = re.search(r'trunc_unswept=(\d+)', text)
    return int(m[1]), int(m[2]), int(u[1]) if u else None, text


def main():
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    work = Path(tempfile.mkdtemp(prefix='efs-k379-mounted-', dir=os.environ.get('TMPDIR')))
    c = k.Cluster(work, 'c', (1, 2, 3, 4), env)
    try:
        c.start(1)
        for i in (2, 3, 4):
            c.start(i, join=1)
        for i in (1, 2, 3, 4):
            c.wait_log(i, r'raft-host: formed: 4 members')
        k.place_leaders(c, 1, groups=(0,), timeout=30)
        k.place_leaders(c, 4, groups=(2,), timeout=30)
        m = k.Mount(c, 2, 'writer')
        # A file's group is its inode's low bit (odd: group 0, even: group 2) and root's files are group 0, so half go
        # under a directory with an even inode.
        even = None
        for i in range(16):
            d = m.path / f'd{i}'
            d.mkdir()
            if d.stat().st_ino % 2 == 0:
                even = d
                break
        assert even is not None, 'no directory with an even inode in 16 tries'
        names = [m.path / f'f{i}' for i in range(4)] + [even / f'f{i}' for i in range(4)]
        for f in names:
            with open(f, 'wb') as out:
                out.write(k.payload(f.name, 4 << 20))
                out.flush()
                os.fsync(out.fileno())
        inos = [f.stat().st_ino for f in names]
        assert {n % 2 for n in inos} == {0, 1}, 'files cover one group only: %s' % inos
        for f in names:
            os.truncate(f, 0)
        # The count is filled by the sweep pass, so it reads 0 until a pass has seen the truncates: wait for each
        # leader to show its own group pending first (it stays up for one pass period, 1 s).
        at = time.monotonic()
        most = [0, 0]
        while True:
            a, b = status(c, 1), status(c, 4)
            most = [max(most[0], a[0]), max(most[1], b[1])]
            if all(most) and not a[0] and not b[1]:
                break
            assert time.monotonic() - at < 30, 'most pending %s, now:\n' % most + a[3] + b[3]
            time.sleep(.1)
        print('pending %s then 0 after %.1f s, trunc_unswept %s and %s' % (most, time.monotonic() - at, a[2], b[2]))
        assert not a[2] and not b[2], 'a leader skipped an inode: trunc_unswept %s %s' % (a[2], b[2])
        print('K379 mounted step: both one-group leaders retired the truncate histories PASS')
    finally:
        c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
