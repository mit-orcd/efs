#!/usr/bin/env python3
"""K273 mounted: a write() that grows a file past this mount's own unpublished O_APPEND write() must succeed.

One mount, descriptor B with O_APPEND, descriptor A without. The six shapes of scripts/evidence/k272/refused_report.py
(append, extending pwrite(A), then fsync(A) or a second append); `alternate`, ten rounds of that; `burst`, appends over
several chunks then pwrite(A) and ftruncate(A) past them; `threads`, one thread appending beside one that extends the
file with pwrite(). No call may fail and a second mount reads every byte.
EFS_TRANSPORT defaults to tcp. Needs `make EFS_FAULTS=1` binaries and FUSE. NOTRUN without FUSE.
"""
import errno, os, shutil, sys, tempfile, threading
from pathlib import Path
from k33_daemons import Cluster, Mount, fuse_ok
from test_k272_append_second_fd import data, say

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/evidence/k272'))
from refused_report import SHAPES, run

STEP, APPENDS = 256 * 1024, 200


def record(n):
    return (b'#%06d#' % n).ljust(100, b'.')


def alternate(path):
    a = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    b = os.open(path, os.O_WRONLY | os.O_APPEND)
    want = bytearray()
    try:
        for n in range(10):
            os.write(b, record(n))
            want += record(n)
            os.pwrite(a, data(1000), len(want) + 50)
            want += bytes(50) + data(1000)
        os.fsync(a)
    finally:
        os.close(a)
        os.close(b)
    diff = say(bytes(want), path.read_bytes())
    return [diff] if diff else []


def burst(path):    # appends that cross chunk boundaries, then a pwrite() and a ftruncate() past them
    a = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    b = os.open(path, os.O_WRONLY | os.O_APPEND)
    try:
        for n in range(4):
            os.write(b, data(100000, n * 100000))
        os.pwrite(a, data(1000), 700000)
        for n in range(4):
            os.write(b, data(100000, n * 100000))
        os.ftruncate(a, 1200000)
        os.fsync(a)
    finally:
        os.close(a)
        os.close(b)
    first = data(400000) + bytes(300000) + data(1000)
    diff = say(first + data(400000) + bytes(1200000 - len(first) - 400000), path.read_bytes())
    return [diff] if diff else []


def threads(path):
    a = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    b = os.open(path, os.O_WRONLY | os.O_APPEND)
    bad = []

    def go(what):
        try:
            what()
        except OSError as e:
            bad.append(f'{what.__name__}: {errno.errorcode[e.errno]}')

    def appender():
        for n in range(APPENDS):
            assert os.write(b, record(n)) == 100

    def extender():    # past every append: they total less than STEP
        for i in range(1, 21):
            os.pwrite(a, data(4096), i * STEP)

    both = [threading.Thread(target=go, args=(w,)) for w in (appender, extender)]
    for t in both:
        t.start()
    for t in both:
        t.join()
    go(lambda: os.fsync(a))
    os.close(a)
    os.close(b)
    got = path.read_bytes()
    bad += [f'pwrite {i} lost' for i in range(1, 21) if got[i * STEP:i * STEP + 4096] != data(4096)]
    bad += [f'append {n}: {got.count(record(n))} copies' for n in range(APPENDS) if got.count(record(n)) != 1]
    return bad[:5]


def main():
    if not fuse_ok():
        print('K273 mounted: NOTRUN (FUSE unavailable)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k273-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = Cluster(work, 'c', [1, 2, 3], env)
    red = []
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        a, b = Mount(c, 1, 'a', env=env), Mount(c, 2, 'b', env=env)
        for then in ('fsync', 'again'):
            for shape in SHAPES:
                name = f'{then}-{shape}'
                if not run(a.path / name, then, shape):
                    red.append(name)
                elif (b.path / name).read_bytes() != (a.path / name).read_bytes():
                    red.append(name + ' (second mount)')
        for case in (alternate, burst, threads):
            try:
                bad = case(a.path / case.__name__)
                if not bad and (b.path / case.__name__).read_bytes() != (a.path / case.__name__).read_bytes():
                    bad = ['second mount differs']
            except OSError as e:
                bad = [errno.errorcode[e.errno]]
            print(f'{case.__name__}: {bad or "ok"}', flush=True)
            if bad:
                red.append(case.__name__)
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    print(f'K273 mounted: {"FAIL " + str(red) if red else "PASS"}')
    return 1 if red else 0


if __name__ == '__main__':
    sys.exit(main())
