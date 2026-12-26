#!/usr/bin/env python3
"""K401: a mount's read-ahead beside another mount's change. Two mounts on one host, three loopback members, TCP.

usage: test_k401_remote.py [TREE]   (TREE: built with make all efsd efs-mgmt; K401T_ROUNDS=5)

Mount A reads a new file in order, or 128 KiB every 12th chunk ("stride"), until it has fetched chunks it was not
asked for. Mount B then changes a range ahead of A, fsync()s and closes. Cases:
  overwrite  A has closed the file; B rewrites the range; A opens again: every byte is B's.
  truncate   the same, B truncates into a fetched chunk and extends back: zeros from there on, never the old bytes.
  held       A keeps its descriptor open; B rewrites the range. A read() that starts after B's fsync() returned gives
             B's bytes (POSIX; docs/using/alpha-1.0-posix.md P21, K236 D74: a mount caches writes only while no other
             mount has the file open; that page says its verification is owed).
A round counts only if A had sent a fragment GET for a chunk of the changed range it never read, before B's open().
A case with any round that did not is NOTRUN, not a pass."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import k33_daemons as k

here = Path(__file__).resolve().parent
tree = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent).resolve()
k.EFSD, k.FUSE, k.MGMT = tree / 'efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
if not k.EFSD.exists() or not k.fuse_ok():
    print('NOTRUN: K401 remote needs FUSE and make all efsd efs-mgmt')
    raise SystemExit(0)

CS, CHUNKS, STEP = 128 * 1024, 384, 12
SIZE = CS * CHUNKS
ROUNDS = int(os.environ.get('K401T_ROUNDS', '5'))
work = Path(tempfile.mkdtemp(prefix='efs-k401r-', dir=os.environ.get('TMPDIR')))
shim, getlog = work / 'getlog.so', work / 'a.gets'
subprocess.run(['cc', '-shared', '-fPIC', '-O2', '-I', str(tree / 'include'), '-o', str(shim),
                str(here / 'k401_getlog.c'), '-ldl'], check=True)
env = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', [1, 2, 3], env)

# shape: chunks A reads, then the changed range [lo, hi) in chunks, ahead of every one of them
SHAPES = {'seq': (list(range(16)), 20, 64),
          'stride': ([i * STEP for i in range(8)], 90, 300)}


since = 0


def fetched(ino):
    """Chunks of INO that A has sent a fragment GET for since the round began (an earlier round's inode number may
    come back, so older lines do not count)."""
    text = getlog.read_text()[since:] if getlog.exists() else ''
    return {int(ci) for i, ci in (line.split() for line in text.splitlines()) if int(i) == ino}


def settle(ino):
    """A's fetches so far, once none has been sent for 300 ms."""
    last = fetched(ino)
    end = time.monotonic() + 20
    while True:
        time.sleep(0.3)
        now = fetched(ino)
        if now == last or time.monotonic() > end:
            return now
        last = now


def check(fd, want, chunks, what):
    for ci in chunks:
        got = os.pread(fd, CS, ci * CS)
        exp = want[ci * CS:(ci + 1) * CS]
        if got != exp:
            bad = next((j for j, (x, y) in enumerate(zip(got, exp)) if x != y), min(len(got), len(exp)))
            raise AssertionError('%s: STALE chunk %d at byte %d: got %s want %s (read %d of %d bytes)' %
                                 (what, ci, bad, got[bad:bad + 16].hex(), exp[bad:bad + 16].hex(), len(got), len(exp)))


def one_round(case, shape, i, a, b):
    name = '%s-%s-%d' % (case, shape, i)
    reads, lo, hi = SHAPES[shape]
    old = k.payload(name + '-old', SIZE)
    fd = os.open(b.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    for off in range(0, SIZE, 1 << 20):
        assert os.pwrite(fd, old[off:off + (1 << 20)], off) == len(old[off:off + (1 << 20)])
    os.fsync(fd)
    os.close(fd)

    global since
    since = len(getlog.read_text()) if getlog.exists() else 0
    fd = os.open(a.path / name, os.O_RDONLY)
    ino = os.fstat(fd).st_ino
    check(fd, old, reads[:-1], name + ' before the change')
    settle(ino)
    check(fd, old, reads[-1:], name + ' before the change')  # a last read just before B: A's mappings are young
    ahead = {ci for ci in settle(ino) if lo <= ci < hi} - set(reads)
    if case != 'held':
        os.close(fd)

    want = bytearray(old)
    wfd = os.open(b.path / name, os.O_WRONLY)
    if case == 'truncate':
        cut = (min(ahead) if ahead else lo) * CS + 50000
        os.ftruncate(wfd, cut)
        os.ftruncate(wfd, SIZE)
        want[cut:] = bytes(SIZE - cut)
    else:
        new = k.payload(name + '-new', (hi - lo) * CS)
        assert os.pwrite(wfd, new, lo * CS) == len(new)
        want[lo * CS:hi * CS] = new
    os.fsync(wfd)
    os.close(wfd)

    if case != 'held':
        fd = os.open(a.path / name, os.O_RDONLY)
    try:
        assert os.fstat(fd).st_size == SIZE, '%s: size %d' % (name, os.fstat(fd).st_size)
        # the fetched chunks first, while they are most likely still cached, then every byte
        check(fd, want, sorted(ahead), name)
        check(fd, want, range(CHUNKS), name)
    finally:
        os.close(fd)
    os.unlink(b.path / name)
    return len(ahead)


try:
    c.start(1, quota='4G')
    c.start(2, join=1, quota='4G')
    c.start(3, join=1, quota='4G')
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    a = k.Mount(c, 1, 'a', env=dict(env, LD_PRELOAD=str(shim), K401_GETLOG=str(getlog)))
    b = k.Mount(c, 1, 'b', env=env)
    missed = []
    for case in os.environ.get('K401T_CASES', 'overwrite truncate held').split():
        for shape in os.environ.get('K401T_SHAPES', 'seq stride').split():
            hits = [one_round(case, shape, i, a, b) for i in range(ROUNDS)]
            ran = sum(1 for n in hits if n)
            if ran < ROUNDS:
                missed.append('%s/%s %d of %d' % (case, shape, ROUNDS - ran, ROUNDS))
            print('K401 remote %-9s %-6s %d rounds, %d with read-ahead inside the changed range '
                  '(chunks per round %d to %d), every byte as expected' %
                  (case, shape, ROUNDS, ran, min(hits), max(hits)), flush=True)
    if missed:
        print('NOTRUN: K401 remote: rounds without read-ahead in the changed range: ' + ', '.join(missed))
    else:
        print('K401 remote PASS')
finally:
    c.stop_all()
