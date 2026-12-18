#!/usr/bin/env python3
"""K273 under load: an extending pwrite() past this mount's own unpublished O_APPEND
write() succeeds on a healthy three-member cluster while other mounts write.

Starts from tests/test_k273_write_past_append.py (the same call order: append on B,
extending pwrite() on A, fsync(A), second append on B). Added: background writers on
a second mount (node 3) that keep the cluster busy for the whole run. Each round uses
a new file and checks:
  - every call returns its expected count (100, 1000, 0);
  - after the load stops, a second mount (node 2) reads back the exact image.
Output: rounds, failed rounds, the first errno seen per call and its elapsed time
(durations are recorded, never the oracle).
Usage: TMPDIR=R EFS_STORE_ROOT=R python3 tests/test_k273_load.py [ROUNDS]
Skipped (NOTRUN, exit 77) without /dev/fuse, fusermount3 or efs-fuse.
"""
import errno, os, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, fuse_ok, payload

if not fuse_ok():
    print('K273 load: NOTRUN (FUSE unavailable)')
    raise SystemExit(77)

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 150
WRITERS = 8
LOAD_FILE = 1024 * 1024


def record(n):
    return (b'#%06d#' % n).ljust(100, b'.')


def round_once(path, n):
    """The K273 sequence on one file. Returns (failures, expected bytes)."""
    fails = []
    want = bytearray()

    def call(label, expect, fn):
        t = time.monotonic()
        try:
            got = fn()
        except OSError as e:
            fails.append((label, errno.errorcode.get(e.errno, e.errno), round(time.monotonic() - t, 2)))
            return
        if got != expect:
            fails.append((label, f'returned {got}, wanted {expect}', round(time.monotonic() - t, 2)))

    a = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    b = os.open(path, os.O_WRONLY | os.O_APPEND)
    try:
        call('append-1', 100, lambda: os.write(b, record(n)))
        want += record(n)
        pos = len(want) + 50
        call('pwrite-past', 1000, lambda: os.pwrite(a, payload(f'{path.name}-x', 1000), pos))
        want += bytes(50) + payload(f'{path.name}-x', 1000)
        call('fsync', None, lambda: os.fsync(a))   # os.fsync returns None on success (C: 0)
        call('append-2', 100, lambda: os.write(b, record(n + 1000000)))
        want += record(n + 1000000)
    finally:
        os.close(a)
        os.close(b)
    return fails, bytes(want)


def writer(mount, stop, errors):
    k = 0
    while not stop.is_set():
        p = mount.path / f'load-{threading.get_ident()}-{k % 8}'
        k += 1
        try:
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            os.write(fd, payload(p.name, LOAD_FILE))
            os.close(fd)
        except OSError as e:
            errors.append(errno.errorcode.get(e.errno, e.errno))


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k273-load-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = Cluster(work, 'k273', [1, 2, 3], env)
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        a = Mount(c, 1, 'a', env=env)
        load = Mount(c, 3, 'load', env=env)
        reader = Mount(c, 2, 'reader', env=env)
        stop = threading.Event()
        load_errors = []
        ths = [threading.Thread(target=writer, args=(load, stop, load_errors)) for _ in range(WRITERS)]
        for t in ths:
            t.start()
        failed_rounds = []
        starts = time.monotonic()
        for n in range(ROUNDS):
            path = a.path / f'k273-{n}'
            fails, want = round_once(path, n)
            if not fails:
                got = (reader.path / path.name).read_bytes()
                if got != want:
                    fails.append(('readback', f'{len(got)} bytes, wanted {len(want)}', 0.0))
            if fails:
                failed_rounds.append((n, fails))
                print(f'round {n}: {fails}', flush=True)
        stop.set()
        for t in ths:
            t.join()
        took = round(time.monotonic() - starts, 1)
        print(f'K273 load: rounds={ROUNDS} failed={len(failed_rounds)} wall={took}s '
              f'load_errors={len(load_errors)} {sorted(set(load_errors))}')
        for n in range(ROUNDS):
            path = a.path / f'k273-{n}'
            if path.exists():
                path.unlink()
        if failed_rounds:
            raise SystemExit(1)
        print('K273 load: PASS')
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    if c.notes:   # a lazy or forced unmount was needed: the run fails
        print('K273 load: unmount notes', c.notes)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
