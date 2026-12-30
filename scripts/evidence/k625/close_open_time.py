#!/usr/bin/env python3
"""K625 measurement i: close() and open() times while a last close() meets a full store. Plain efs-fuse, so the
same file runs on v1.0.3-alpha and on the repair. Three members (member 3 at 4 MiB), one mount writes, one fills.

usage: close_open_time.py TREE   (a built tree: all efsd efs-mgmt tests/faults/efsd; EFS_STORE_ROOT, TMPDIR set)
Per file: close() ms and errno; open() ms and errno of the same file right after; worst open() of another file on the
same open-edge stripe, and of one on another stripe, sampled from the close() until 5 s after it returned."""
import errno
import fcntl
import os
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]) / 'tests'))
import k33_daemons as k  # noqa: E402

CHUNK, PART, N = 128 * 1024, 4096, 5


def slot(ino):  # include/efs/common.h efs_ino_lock_slot(ino, OPEN_EDGE_SHARDS)
    m = (1 << 64) - 1
    ino ^= ino >> 33
    ino = ino * 0xff51afd7ed558ccd & m
    ino ^= ino >> 33
    ino = ino * 0xc4ceb9fe1a85ec53 & m
    return (ino ^ ino >> 33) % 64


def timed(call, *args):
    t0 = time.monotonic()
    try:
        got, err = call(*args), 0
    except OSError as e:
        got, err = None, e.errno
    return got, errno.errorcode.get(err, str(err)) if err else 'ok', (time.monotonic() - t0) * 1000


def make(path, data=b''):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    if data:
        os.pwrite(fd, data, 0)
    os.close(fd)


def main():
    work = Path(tempfile.mkdtemp(prefix='k625t-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_FAULT_PACK_MIN_AGE_MS'] = '600000'
    cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1, quota='4M' if node == 3 else '1G')
        cluster.wait_members([1, 2, 3], 3)
        owner = k.Mount(cluster, 1, 'owner', env=cluster.env)
        peer = k.Mount(cluster, 2, 'peer', env=cluster.env)
        stored = k.payload('k625-stored', CHUNK)
        fds, near, far = {}, {}, {}
        for i in range(N):
            fds[i] = fd = os.open(owner.path / f't{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.pwrite(fd, stored, 0)
            os.fsync(fd)
            for _ in range(3):
                os.pwrite(fd, stored[:PART], 0)
                os.fsync(fd)
        want = {slot(os.fstat(fd).st_ino): i for i, fd in fds.items()}
        for j in range(2000):
            path = owner.path / f'p{j}'
            make(path)
            s = slot(path.stat().st_ino)
            if s in want:
                near.setdefault(want[s], path)
            else:
                far.setdefault(0, path)
            if len(near) == len(want):
                break
        assert len(near) == len(want) == N, (len(near), len(want))
        for size in (1 << 20, CHUNK, PART):
            for i in range(64):
                fd = os.open(peer.path / f'fill-{size}-{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                _, err, _ = timed(os.write, fd, k.payload(f'fill-{size}-{i}', size))
                if err == 'ok':
                    _, err, _ = timed(os.fsync, fd)
                timed(os.close, fd)
                if err != 'ok':
                    break
        for i, fd in fds.items():
            fcntl.fcntl(fd, fcntl.F_SETFL, os.O_APPEND)
            _, err, _ = timed(os.write, fd, k.payload(f't{i}', PART))
            assert err == 'ok', f'NOTRUN: write() refused {err}'
        rows = []
        for i, fd in fds.items():
            stop = threading.Event()
            worst = {'near': 0.0, 'far': 0.0}

            def sample(name, path):
                while not stop.is_set():
                    other, err, ms = timed(os.open, path, os.O_RDONLY)
                    worst[name] = max(worst[name], ms)
                    if other is not None:
                        os.close(other)
                    time.sleep(0.02)

            threads = [threading.Thread(target=sample, args=a) for a in (('near', near[i]), ('far', far[0]))]
            for t in threads:
                t.start()
            try:
                _, cerr, cms = timed(os.close, fd)
                again, oerr, oms = timed(os.open, owner.path / f't{i}', os.O_RDONLY)
                c1 = timed(os.close, again)[1] if again is not None else '-'
                time.sleep(5)
                later, lerr, _ = timed(os.open, owner.path / f't{i}', os.O_RDONLY)
                c2 = timed(os.close, later)[1] if later is not None else lerr
            finally:
                stop.set()
                for t in threads:
                    t.join()
            rows.append((cms, oms, worst['near'], worst['far']))
            print(f'file {i}: close()={cerr} {cms:.0f} ms; open()={oerr} {oms:.0f} ms, its close()={c1}; 5 s later '
                  f'open+close={c2}; other open worst: same stripe {worst["near"]:.0f} ms, other stripe '
                  f'{worst["far"]:.0f} ms', flush=True)
        for name, col in zip(('close', 'next open', 'same stripe worst', 'other stripe worst'), zip(*rows)):
            print(f'TABLE {name}: median {statistics.median(col):.0f} ms, min {min(col):.0f}, max {max(col):.0f}')
    finally:
        cluster.stop_all()
        print(f'run directory {work} (kept)', flush=True)


if __name__ == '__main__':
    main()
