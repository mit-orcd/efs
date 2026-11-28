#!/usr/bin/env python3
"""K188 live: an O_APPEND write applied by a flush that was answered STALE and other clients' appends.

Two mounts of one healthy cluster. A write()s one chunk with O_APPEND and fsync()s while a member fault
(EFS_FAULT_REPORT_STALE_FILE) answers that file's first publication STALE, as a stale record of another file in the same
flush would: every record applied, the append not completed, so B still stat()s size 0. By case (arguments, default
"rewrite"):

  rewrite  A overwrites 4 KiB at offset 0 of X and fsyncs; B's O_APPEND write to X must return its full count. Then B
           cuts X to 0, A writes 4 KiB at 0 and fsyncs, and B must see 4 KiB: the completed append's end is not claimed.
  open     A writes nothing more and keeps X open; B's write is timed and printed, not judged.
  closed   as open, after A close()s X.

A "SETUP:" failure means that state was not made and says nothing about the product. Skipped (NOTRUN, exit 0) without
/dev/fuse, fusermount3 or efs-fuse.
"""
import errno, hashlib, os, re, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, MGMT, FUSE, fuse_ok  # noqa: E402

for binary in (EFSD, MGMT, FUSE):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K188 held append: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

CHUNK, SMALL, BOUND = 128 * 1024, 4 * 1024, 10.0
cases = sys.argv[1:] or ['rewrite']
assert set(cases) <= {'rewrite', 'open', 'closed'}, cases
work = Path(tempfile.mkdtemp(prefix='efs-k188h-', dir=os.environ.get('TMPDIR')))
stale = work / 'stale'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_REPORT_STALE_FILE=str(stale))


def content(seed, n):
    return hashlib.shake_256(seed.encode()).digest(n)


def stale_append(c, case):
    """Mounts A and B, and X with one append of A applied by a publication answered STALE."""
    A = Mount(c, 1, f'a-{case}', env=dict(env, EFS_REPORT_DBG='1'))
    B = Mount(c, 2, f'b-{case}')
    x = f'{case}-x'
    (A.path / x).touch()
    xfd = os.open(A.path / x, os.O_WRONLY | os.O_APPEND)
    stale.write_text(str(os.fstat(xfd).st_ino))
    assert os.write(xfd, content('a-x', CHUNK)) == CHUNK, 'short append'
    os.fsync(xfd)
    assert not stale.exists(), 'no member answered a publication of X STALE'
    A.wait_log(r'report-stale: chunks=1 runs=1 committed=1 replayed=0 retained=0')
    assert (size := os.stat(B.path / x).st_size) == 0, f'the append is already complete: B sees size {size}'
    return A, B, x, xfd


def one(c, case):
    try:
        A, B, x, xfd = stale_append(c, case)
    except Exception as e:
        raise AssertionError(f'SETUP: {case}: {e!r}') from e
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
    for fd in (bfd, xfd):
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
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
    except Exception as e:
        raise AssertionError(f'SETUP: cluster: {e!r}') from e
    bad = [b for b in (one(c, case) for case in cases) if b]
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, 'K188 held append FAIL:\n' + '\n'.join(bad)
print(f'K188 held append: PASS ({" ".join(cases)})')
