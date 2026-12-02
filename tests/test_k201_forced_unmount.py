#!/usr/bin/env python3
"""K201 mounted: after a forced unmount of a mount on a full store, no read() below a file's size returns zeros for
bytes write() accepted.

Three private daemons with a small quota. The writing mount is tests/faults/fullwait-client. It writes 1 MiB and
fsync()s it, then has the first flush of chunk 11 held (EFS_FAULT_U1_HOLD, at most 8 s) while 1 MiB write()s go forward
until one is refused ENOSPC (about 30 s: the client's own wait before it calls the cluster full): later chunks fill the
stores within the hold, so chunk 11 can never be stored. close(), fusermount -u, then a fresh mount reads.
Without the rule the size covers chunk 11 and read() there returns zeros; with it the size ends before the lost chunk
and still covers the fsync()ed MiB.
Preconditions (a failure names a run that did not show the shape, not the rule): chunk 11 was never stored, the unmount
discarded it, and a chunk above it had been stored. Skipped (NOTRUN) without FUSE.
"""
import errno, os, re, subprocess, tempfile
from pathlib import Path

import k33_daemons
plain = k33_daemons.FUSE
from k33_daemons import Cluster, Mount, fuse_ok, payload

if not fuse_ok():
    print('K201 forced unmount: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
BLK, MB = 1 << 17, 1 << 20
HELD = 11  # a chunk of the second MiB; the first is fsync()ed
LIMIT = 1024 * MB  # far past what the stores take
work = Path(tempfile.mkdtemp(prefix='efs-k201f-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_FAULT_PACK_MIN_AGE_MS'] = '600000'  # the packer must not free room under the test
c = Cluster(work, 'k201f', [1, 2, 3], env)
block = payload('forced', MB)

try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='24M')
    c.wait_members([1, 2, 3], 3)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
    try:
        # The default dirty budget (256 MiB) is above what three 24 MiB stores take, so held chunks do not stall
        # write() before the store is full.
        w = Mount(c, 1, 'w', env=dict(env, EFS_FAULT_U1_HOLD=str(hold), EFS_DCACHE_TRACE='1'))
    finally:
        k33_daemons.FUSE = plain
    fd = os.open(w.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    ino = os.fstat(fd).st_ino
    assert os.pwrite(fd, block, 0) == MB
    os.fsync(fd)
    hold.write_text(f'detached {HELD} {fifo}\n')
    end, refused = MB, None
    while end < LIMIT and not refused:
        try:
            end += os.pwrite(fd, block[end % MB:], end)
        except OSError as e:
            refused = errno.errorcode.get(e.errno, e.errno)
    assert refused == 'ENOSPC', ('write()', refused, end)
    assert re.search(rf'u1-held phase=detached ino={ino} ci={HELD}\n', w.text()), 'setup: the chunk was never held'
    os.write(release, b'R')  # already ended if write() took longer than the hold's own 8 s; the store is full either way
    try:
        os.close(fd)
        closed = 'OK'
    except OSError as e:
        closed = errno.errorcode.get(e.errno, e.errno)
    assert closed == 'ENOSPC', ('close()', closed)
    w.closing = True
    r = subprocess.run(['fusermount3', '-u', str(w.path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    w.p.wait(timeout=120)  # only ends a hung run; the product's drain bound is 60 s
    w.log.close()
    c.mounts.remove(w)
    os.close(release)
    log = w.text()
    lost = {int(x) for x in re.findall(rf'force-discard ino={ino} ci=(\d+) ', log)}
    stored = {int(x) for x in re.findall(rf'dcache ino={ino} ci=(\d+) put-record', log)}
    assert HELD in lost and HELD not in stored, ('setup: the held chunk was stored or not discarded', HELD in stored,
                                                 sorted(lost)[:8])
    assert any(ci > HELD for ci in stored), 'setup: nothing above the held chunk was stored'  # discarded under the rule

    k33_daemons.attest_exited_mount(c, w)
    v = Mount(c, 1, 'fresh', env=env)
    fd = os.open(v.path / 'f', os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        assert MB <= size <= end, ('size', size, 'fsync()ed', MB, 'accepted', end)
        wrong = [at // BLK for at in range(0, size, BLK)
                 if os.pread(fd, min(BLK, size - at), at) != block[at % MB:at % MB + min(BLK, size - at)]]
    finally:
        os.close(fd)
    assert not wrong, f'size {size}: read() below it differs from what write() accepted in {len(wrong)} chunks, ' \
                      f'first {wrong[:6]} (discarded {len(lost)}, first {sorted(lost)[:6]})'
    v.close()
    print(f'K201 forced unmount PASS: accepted {end}, size {size}, {len(lost)} chunks discarded')
finally:
    c.stop_all()
