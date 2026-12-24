#!/usr/bin/env python3
"""K501 on two mounts of one three-member cluster: does a mount store its older bytes over another mount's later ones?

Each try, a new file of one 128 KiB part, open on both mounts (shared: each pwrite() is published before it returns):
  1. A pwrite()s X at 4096; the member holds that REPORT before it proposes it (EFS_FAULT_REPORT_PAUSE_FILE).
  2. A pwrite()s Y at 65536 from a second thread, while X is unanswered.
  3. The member lets X go; X's pwrite() returns 0.
  4. B pwrite()s Z over X's range and fsync()s.
  5. Y's pwrite() returns, A fsync()s. A third mount must read Z at 4096 and Y at 65536.
X read back at 4096 is K501: B's write returned before A stored anything new there. Needs an EFS_FAULTS build and
FUSE. Exit 0: no try wrong; 1: wrong bytes; 77: NOTRUN.
By hand: EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k501_mounted.py [--tries N]"""
import argparse
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

import k33_daemons as k

CHUNK = 128 * 1024
X_AT, Y_AT, N = 4096, 65536, 4096


def one(i, a, b, fresh, cluster, work):
    pa = os.open(a.path / f'f{i}', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    assert os.pwrite(pa, b'0' * CHUNK, 0) == CHUNK
    os.fsync(pa)
    pb = os.open(b.path / f'f{i}', os.O_RDWR)
    assert os.pread(pb, CHUNK, 0) == b'0' * CHUNK
    ino = os.fstat(pa).st_ino
    held = work / f'pause.{ino}.held'
    held.write_text('')
    (work / f'pause.{ino}').write_text('')
    got = {}

    def put(name, at, byte):
        try:
            got[name] = os.pwrite(pa, byte * N, at)
        except OSError as exc:
            got[name] = exc.errno

    tx = threading.Thread(target=put, args=('X', X_AT, b'X'))
    tx.start()
    line = f'host-fault: report held ino={ino}\n'
    end = time.monotonic() + 20
    while not any(line in cluster.log(n) for n in (1, 2, 3)):
        assert time.monotonic() < end and tx.is_alive(), f'setup: no member held the REPORT of X, got={got}'
        time.sleep(0.01)
    ty = threading.Thread(target=put, args=('Y', Y_AT, b'Y'))
    ty.start()
    ty.join(0.5)   # Y is either done or waits for X
    early = not ty.is_alive()
    held.unlink()
    tx.join(60)
    assert os.pwrite(pb, b'Z' * N, X_AT) == N
    os.fsync(pb)
    ty.join(60)
    assert got == {'X': N, 'Y': N}, f'pwrite() on A: {got}'
    os.fsync(pa)
    f = os.open(fresh.path / f'f{i}', os.O_RDONLY)
    data = os.pread(f, CHUNK, 0)
    want = bytearray(b'0' * CHUNK)
    want[X_AT:X_AT + N] = b'Z' * N
    want[Y_AT:Y_AT + N] = b'Y' * N
    for fd in (pa, pb, f):
        os.close(fd)
    x, y = data[X_AT:X_AT + N], data[Y_AT:Y_AT + N]
    print(f'try {i}: Y returned before X: {early}; a fresh mount reads at 4096 {chr(x[0])}, at 65536 {chr(y[0])}',
          flush=True)
    return data != bytes(want)


def alone(i, a, b, fresh, cluster, work):
    """A holds the file alone (cached writes): X's background REPORT is held, A writes Y, then B opens and writes Z."""
    pa = os.open(a.path / f'g{i}', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    assert os.pwrite(pa, b'0' * CHUNK, 0) == CHUNK
    os.fsync(pa)
    ino = os.fstat(pa).st_ino
    held = work / f'pause.{ino}.held'
    try:
        held.write_text('')
        (work / f'pause.{ino}').write_text('')
        assert os.pwrite(pa, b'X' * N, X_AT) == N
        line = f'host-fault: report held ino={ino}\n'
        end = time.monotonic() + 20
        while not any(line in cluster.log(n) for n in (1, 2, 3)):
            assert time.monotonic() < end, 'setup: no background REPORT of X was held'
            time.sleep(0.01)
        assert os.pwrite(pa, b'Y' * N, Y_AT) == N
        got = []

        def peer():
            pb = os.open(b.path / f'g{i}', os.O_RDWR)
            got.append(os.pwrite(pb, b'Z' * N, X_AT))
            os.fsync(pb)
            os.close(pb)

        tb = threading.Thread(target=peer)
        tb.start()
        tb.join(2)
        early = not tb.is_alive()
        held.unlink()
        tb.join(60)
        assert got == [N], f'pwrite() on B: {got}'
        os.fsync(pa)
    finally:   # also on a failed set-up: an open file makes the unmount fail with EBUSY
        held.unlink(missing_ok=True)   # first: close() sends the REPORT, and a held one ends in EIO
        os.close(pa)
    f = os.open(fresh.path / f'g{i}', os.O_RDONLY)
    data = os.pread(f, CHUNK, 0)
    os.close(f)
    want = bytearray(b'0' * CHUNK)
    want[X_AT:X_AT + N] = b'Z' * N
    want[Y_AT:Y_AT + N] = b'Y' * N
    print(f'try {i}: B wrote while X was held: {early}; a fresh mount reads at 4096 {chr(data[X_AT])}, '
          f'at 65536 {chr(data[Y_AT])}', flush=True)
    return data != bytes(want)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tries', type=int, default=20)
    parser.add_argument('--alone', action='store_true', help='A holds the file alone; B opens only after Y')
    args = parser.parse_args()
    if not k.fuse_ok():
        print('NOTRUN: needs /dev/fuse, fusermount3 and efs-fuse')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k501m.'))
    env = dict(os.environ, EFS_FAULT_REPORT_PAUSE_FILE=str(work / 'pause'))
    cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
    ok = False
    try:
        for n in (1, 2, 3):
            cluster.start(n, join=None if n == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        a, b, fresh = (k.Mount(cluster, n, name) for n, name in ((1, 'a'), (2, 'b'), (3, 'fresh')))
        wrong = sum((alone if args.alone else one)(i, a, b, fresh, cluster, work) for i in range(args.tries))
        print(f'K501 mounted: {wrong} of {args.tries} tries with wrong bytes')
        ok = not wrong
        return 0 if ok else 1
    finally:
        cluster.stop_all()
        if ok:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f'kept: {work}')


if __name__ == '__main__':
    sys.exit(main())
