#!/usr/bin/env python3
"""K130 on real daemons: a whole-chunk rewrite after a small write of the same
chunk must publish. One writer, one mount, no fault.

The 4 KiB write publishes a span; the client's table lists it but cannot know
the lane seq the host gave it (delta_seq stays the newest seq a GETCHUNKS
installed), so the next whole-chunk image named seq 0 for a list of one span
and the host refused it as FOLD_LIST (a span newer than the writer's view) in
every round; the client kept the record as its owned body and fsync returned
EIO after about 1.5 s. Fixed: a retained record whose delta view differs from
the repulled one replays under the fresh view.

Cases (each a fresh file; every pwrite/fsync/close must return 0, then a read
through the second mount equals the last bytes written):
  basic     whole chunk, 4 KiB at 0, whole chunk (fsync after each write)
  offset    the 4 KiB at 8192
  two       two 4 KiB writes (0 and 16384) before the rewrite
  twochunks a rewrite of two chunks where only chunk 0 holds a span
  buffered  the same writes with one fsync at the end
  otherspan the span comes from the second mount, which the first mount's table
            has not seen (the host's span list is not the writer's view)
Skipped (NOTRUN) without FUSE.
"""
import os, sys, tempfile, time
from pathlib import Path
from k33_daemons import Cluster, Mount, fuse_ok, payload

if not fuse_ok():
    print('K130 rewrite after span: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS = 128 * 1024
SMALL = 4096
work = Path(tempfile.mkdtemp(prefix='efs-k130-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env.pop('EFS_GC_DISABLE', None)
c = Cluster(work, 'k130', [1, 2, 3], env)
t0 = time.time()

# name -> (writes as (offset, length) in order, fsync after each write)
CASES = {
    'basic': ([(0, CS), (0, SMALL), (0, CS)], True),
    'offset': ([(0, CS), (8192, SMALL), (0, CS)], True),
    'two': ([(0, CS), (0, SMALL), (16384, SMALL), (0, CS)], True),
    'twochunks': ([(0, 2 * CS), (0, SMALL), (0, 2 * CS)], True),
    'buffered': ([(0, CS), (0, SMALL), (0, CS)], False),
}


def run_case(m, b, name):
    writes, sync_each = CASES[name]
    fd = os.open(m.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    image = bytearray()
    slow = 0.0
    try:
        for k, (off, n) in enumerate(writes):
            data = payload(f'{name}-{k}', n)
            assert os.pwrite(fd, data, off) == n, (name, k)
            image.extend(bytes(max(0, off + n - len(image))))
            image[off:off + n] = data
            if sync_each:
                t = time.monotonic()
                os.fsync(fd)           # EIO here is the defect
                slow = max(slow, time.monotonic() - t)
        if not sync_each:
            t = time.monotonic()
            os.fsync(fd)
            slow = max(slow, time.monotonic() - t)
    finally:
        os.close(fd)                   # a stalled inode's error also reaches close
    got = (b.path / name).read_bytes()
    assert got == bytes(image), f'{name}: read-back through the second mount differs ({len(got)} vs {len(image)} bytes)'
    print(f'K130 {name}: all calls 0, read-back exact, slowest fsync {slow:.2f} s', flush=True)


def run_otherspan(m, b):
    name = 'otherspan'
    fa = os.open(m.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        first, small, last = payload(name + '-0', CS), payload(name + '-1', SMALL), payload(name + '-2', CS)
        assert os.pwrite(fa, first, 0) == CS
        os.fsync(fa)
        fb = os.open(b.path / name, os.O_RDWR)
        try:
            assert os.pwrite(fb, small, 0) == SMALL
            os.fsync(fb)
        finally:
            os.close(fb)
        t = time.monotonic()
        assert os.pwrite(fa, last, 0) == CS
        os.fsync(fa)
        slow = time.monotonic() - t
    finally:
        os.close(fa)
    assert (b.path / name).read_bytes() == last, f'{name}: read-back differs'
    print(f'K130 {name}: all calls 0, read-back exact, rewrite fsync {slow:.2f} s', flush=True)


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    m = Mount(c, 1, 'mnt')
    b = Mount(c, 2, 'mntb')
    for name in CASES:
        run_case(m, b, name)
    run_otherspan(m, b)
    print(f'K130 whole-chunk rewrite after a span, {len(CASES) + 1} cases: PASS ({time.time() - t0:.1f} s)')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
