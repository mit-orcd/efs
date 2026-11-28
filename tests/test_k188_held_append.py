#!/usr/bin/env python3
"""K188 live: an O_APPEND write applied by a flush that was answered STALE and other clients' appends.

Two mounts of one healthy cluster. A writes and fsyncs a chunk of Y, writes it again while a client fault keeps that
record out of A's reports (tests/faults/withhold-client), and B overwrites and fsyncs the chunk, so A's record is
stale. A appends one chunk to X while a member fault holds the completion
of X's appends, so A's own publication of X fails and keeps X dirty. A then opens and closes Z until its releases
start one report of everything dirty: the member applies X, refuses Y and completes no append in that round. The fault
is then removed. By case (arguments, default "rewrite"):

  rewrite  A overwrites 4 KiB at offset 0 of X and fsyncs; B's O_APPEND write to X must return its full count. Then B
           cuts X to 0, A writes 4 KiB at 0 and fsyncs, and B must see 4 KiB: the completed append's end is not claimed.
  open     A writes nothing more and keeps X open; B's write is timed and printed, not judged.
  closed   as open, after A close()s X.

SETUP failures mean the stale round did not happen as described. Skipped (NOTRUN, exit 0) without /dev/fuse,
fusermount3 or efs-fuse.
"""
import errno, hashlib, os, re, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok  # noqa: E402

CLIENT = Path(__file__).resolve().parent / 'faults/withhold-client'
k33_daemons.FUSE = CLIENT
for binary in (EFSD, MGMT, CLIENT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K188 held append: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

CHUNK, SMALL, BOUND = 128 * 1024, 4 * 1024, 10.0
cases = sys.argv[1:] or ['rewrite']
assert set(cases) <= {'rewrite', 'open', 'closed'}, cases
work = Path(tempfile.mkdtemp(prefix='efs-k188h-', dir=os.environ.get('TMPDIR')))
hold, withhold = work / 'hold', work / 'withhold'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_APPEND_HOLD_FILE=str(hold))


def content(seed, n):
    return hashlib.shake_256(seed.encode()).digest(n)


def one(c, case):
    A = Mount(c, 1, f'a-{case}', env=dict(env, EFS_REPORT_DBG='1', EFS_FAULT_REPORT_FILE=str(withhold)))
    B = Mount(c, 2, f'b-{case}')
    x, y, z = (f'{case}-{n}' for n in 'xyz')
    for name in (x, y, z):
        (A.path / name).touch()
    yfd = os.open(A.path / y, os.O_WRONLY)
    assert os.pwrite(yfd, content('a-y0', CHUNK), 0) == CHUNK, 'SETUP: A first write of Y'
    os.fsync(yfd)
    yino = os.fstat(yfd).st_ino
    withhold.write_text(f'WITHHOLD {yino}:0\n')  # A's second record of Y stays unsent until B has published
    assert os.pwrite(yfd, content('a-y1', CHUNK), 0) == CHUNK, 'SETUP: A second write of Y'
    A.wait_log(r'report-stale: .*retained=1')
    byfd = os.open(B.path / y, os.O_WRONLY)
    assert os.pwrite(byfd, content('b-y', CHUNK), 0) == CHUNK, 'SETUP: B write of Y'
    os.fsync(byfd)
    os.close(byfd)
    withhold.write_text('OFF\n')
    mark = len(A.text())
    xfd = os.open(A.path / x, os.O_WRONLY | os.O_APPEND)
    ino = os.fstat(xfd).st_ino
    hold.write_text(str(ino))
    try:
        assert os.write(xfd, content('a-x', CHUNK)) == CHUNK, 'SETUP: A append to X'
        retained = rf'append-idle-publish ino={ino} rc=-?\d+ retained'
        A.wait_log(retained)  # X's record is stored and still dirty
        want_line = r'report-stale: .*committed=[1-9]\d* replayed=[1-9].*'

        def release(n):
            for _ in range(n):
                os.close(os.open(A.path / z, os.O_RDONLY))

        # The 4096th release or write since the mount started reports everything dirty, and X is in that report only
        # while its own publication, about every other second, is not in flight: come close, then finish right after one.
        releases = 3968
        release(releases)
        seen, end = len(re.findall(retained, A.text())), time.monotonic() + 30
        while len(re.findall(retained, A.text())) <= seen:
            assert time.monotonic() < end, f'SETUP: no further publication of X\n{A.text()[-3000:]}'
            time.sleep(0.02)
        while not re.search(want_line, A.text()[mark:]):
            release(16)
            releases += 16
            assert releases < 4096 + 512, f'SETUP: no stale report with X after {releases} releases: ' \
                f"{re.findall(r'report-stale: .*', A.text())[-6:]}\n{A.text()[-3000:]}"
    finally:
        hold.unlink()
    print(f'{case}: after {releases} releases: {re.search(want_line, A.text()[mark:])[0]}', flush=True)
    want = CHUNK
    if case == 'rewrite':
        w = os.open(A.path / x, os.O_WRONLY)
        assert os.pwrite(w, content('a-x2', SMALL), 0) == SMALL, 'A overwrite of X'
        os.fsync(w)
        os.close(w)
    elif case == 'closed':
        os.close(xfd)
        xfd = -1
    bfd = os.open(B.path / x, os.O_WRONLY | os.O_APPEND)
    t = time.monotonic()
    try:
        got = os.write(bfd, content('b-x', SMALL))
        how = f'returned {got}'
    except OSError as e:
        got, how = -1, f'failed {errno.errorcode.get(e.errno, e.errno)}'
    waited = time.monotonic() - t
    size = os.stat(B.path / x).st_size
    print(f'{case}: B O_APPEND write() {how} after {waited:.2f} s; B stat size={size}', flush=True)
    bad = None
    if case == 'rewrite' and not (got == SMALL and waited < BOUND and size == want + SMALL):
        bad = f'{case}: B append {how} after {waited:.2f} s, size={size}'
    if case == 'rewrite' and not bad:
        os.close(bfd)
        bfd = -1
        os.truncate(B.path / x, 0)
        w = os.open(A.path / x, os.O_WRONLY)
        assert os.pwrite(w, content('a-x3', SMALL), 0) == SMALL, 'A write of X after the cut'
        os.fsync(w)
        os.close(w)
        end = time.monotonic() + BOUND
        while (size := os.stat(B.path / x).st_size) != SMALL and time.monotonic() < end:
            time.sleep(0.1)
        print(f'{case}: after B cut X and A wrote {SMALL} bytes: B stat size={size}', flush=True)
        if size != SMALL:
            bad = f'{case}: size {size} after the cut, want {SMALL}'
    for fd in (bfd, xfd, yfd):
        if fd >= 0:
            try:
                os.close(fd)
            except OSError as e:
                print(f'{case}: close: {e}', flush=True)
    B.close()
    A.close()
    return bad


c = Cluster(work, 'k188h', [1, 2, 3], env)
bad = []
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    bad = [b for b in (one(c, case) for case in cases) if b]
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, 'K188 held append FAIL:\n' + '\n'.join(bad)
print(f'K188 held append: PASS ({" ".join(cases)})')
