#!/usr/bin/env python3
"""K664: the cost without an import. One arm: 3 loopback members, both groups led by member 1, one mount through
member 2, the cell loop of dirty_group_cell.py for 20 s once the cluster is 60 s up. Prints rounds done and the leaders
at start and end. Alternate arms of two builds by running this file from each built tree (copy it into the tree without it).

    python3 scripts/evidence/k664/rounds_cell.py

Fault build (tests/faults/efsd), FUSE, EFS_STORE_ROOT and TMPDIR on the data volume. Exit 1 if a call failed, 2 NOTRUN."""
import errno, os, sys, tempfile, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
sys.path.insert(0, str(root / 'tests/live'))
import k33_daemons as k  # noqa: E402

LOOP_S = 20


def put(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    try:
        os.write(fd, b'x' * 4096)
        os.fsync(fd)
    finally:
        os.close(fd)


def append(path):
    with open(path, 'ab') as f:
        f.write(b'y' * 4096)
        f.flush()
        os.fsync(f.fileno())


def round_(d, n):
    g = d / 'g'
    os.mkdir(d)
    put(d / 'f')
    os.stat(d / 'f')
    put(g)
    os.chmod(g, 0o600)
    os.utime(g, (1000, 1000))
    os.truncate(g, 100)
    append(g)
    os.link(g, d / 'h')
    os.rename(g, d / 'i')
    os.unlink(d / 'h')
    os.unlink(d / 'i')
    os.mkdir(d / 'e')
    os.rmdir(d / 'e')
    (d / 'b').write_bytes(bytes([1 + n % 250]) * (8 << 20))
    os.unlink(d / 'b')


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE: not a pass'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-k664r-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    m = None
    try:
        up = time.monotonic()
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        m = k.Mount(c, 2, 'a')
        time.sleep(max(0.0, up + 60 - time.monotonic()))
        first = c.leader_placement(3)
        start, n, bad = time.monotonic(), 0, []
        while time.monotonic() - start < LOOP_S:
            try:
                round_(m.path / ('r%d' % n), n)
            except OSError as e:
                bad.append((n, errno.errorcode.get(e.errno, e.errno)))
            n += 1
            time.sleep(0.05)
        took = time.monotonic() - start
        print('K664 rounds=%d seconds=%.2f failed=%d leaders-start=%s leaders-end=%s nodes=%s' %
              (n, took, len(bad), first, c.leader_placement(3), [c.node_id(i) for i in (1, 2, 3)]), flush=True)
        return 1 if bad else 0
    finally:
        if m:
            m.close()
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
