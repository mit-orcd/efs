#!/usr/bin/env python3
"""K201 mounted: close() returns 0 while another thread of the mount goes on writing the same file at lower offsets.

Three private daemons, one mount, one file. Threads write 64 KiB write()s forward (64 KiB: a single chunk, which no
unit rule holds back): one from 1 GiB, LOW of them in their own ranges from 0. Meanwhile another thread calls close()
on a duplicate descriptor, one call after the other: Linux keeps write() going during close(), so a REPORT that must
wait for the lower writers' newest bytes can find new ones every time. Every close() must return 0; at the end a second
mount reads the whole size and what every writer wrote.
The failure is a race, so a pass is not proof: the measured detection rate is on the K201 page.
Preconditions (a failure names a run that did not show the shape): close() calls ran while both threads wrote, and
write()s returned inside them. Skipped (NOTRUN) without FUSE.
"""
import bisect, errno, os, tempfile, threading, time
from pathlib import Path

from k33_daemons import Cluster, Mount, fuse_ok, payload

if not fuse_ok():
    print('K201 two writers: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
MB = 1 << 20
N, HIGH = MB >> 4, 1024 * MB
EACH = int(os.environ.get('K201_TWOENDS_MB', '768')) * MB  # per writer
LOW = int(os.environ.get('K201_TWOENDS_LOW', '1'))  # writers below 1 GiB
BASES = [i * EACH for i in range(LOW)] + [HIGH]
assert LOW * EACH <= HIGH
PERIOD = float(os.environ.get('K201_TWOENDS_PERIOD', '0'))  # between close() calls; measurement runs only
work = Path(tempfile.mkdtemp(prefix='efs-k201t-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k201t', [1, 2, 3], env)
block = payload('twoends', MB)

try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    c.wait_members([1, 2, 3], 3)
    w = Mount(c, 1, 'w', env=env)
    fd = os.open(w.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    done, closes, returned, errors = threading.Event(), [], [], []

    def writer(base):
        try:
            for at in range(0, EACH, N):
                assert os.pwrite(fd, block[at % MB:at % MB + N], base + at) == N
                returned.append(time.monotonic())
        except (OSError, AssertionError) as e:
            errors.append((base, at, repr(e)))
        finally:
            done.set()  # the first writer to end stops close(): after it there is no race left to run

    def closer():
        while not done.is_set():
            t = time.monotonic()
            try:
                os.close(os.dup(fd))
                rc = 'OK'
            except OSError as e:
                rc = errno.errorcode.get(e.errno, e.errno)
            closes.append((t, time.monotonic(), rc))
            if PERIOD:
                done.wait(PERIOD)

    ts = [threading.Thread(target=writer, args=(a,)) for a in BASES] + [threading.Thread(target=closer)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    failed = [(round(b - a, 2), rc) for a, b, rc in closes if rc != 'OK']
    returned.sort()
    inside = sum(bisect.bisect_left(returned, b) - bisect.bisect_right(returned, a) for a, b, _ in closes)
    print(f'K201 two writers: {len(closes)} close() calls, {len(failed)} failed, {inside} write()s returned inside them')
    assert not errors, errors
    assert not failed, f'close() beside a running writer: {len(failed)} of {len(closes)} failed, (seconds, errno) {failed[:6]}'
    assert closes and inside, ('setup: no close() ran beside the writers', len(closes), inside)
    os.close(fd)
    v = Mount(c, 1, 'fresh', env=env)
    fd = os.open(v.path / 'f', os.O_RDONLY)
    try:
        assert os.fstat(fd).st_size == HIGH + EACH, ('size', os.fstat(fd).st_size, HIGH + EACH)
        wrong = [base + at for base in BASES for at in range(0, EACH, MB) if os.pread(fd, MB, base + at) != block]
    finally:
        os.close(fd)
    assert not wrong, f'{len(wrong)} MiB differ from what write() accepted, first at {wrong[:4]}'
    v.close()
    w.close()
    print('K201 two writers PASS')
finally:
    c.stop_all()
