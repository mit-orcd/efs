#!/usr/bin/env python3
"""K217 gate: after a write() is given up wholly below the file's published size, the writer's mount reads what is stored.

Three members on loopback (tests/k33_daemons.py). The writing mount is tests/faults/fullwait-client with
EFS_FAULT_GIVE_UP: the record of one chunk is given up as report-stuck gives one up, so fsync() fails. Rounds, each
with a fresh writing mount:

- before: the writer read the chunk (it holds a published partial write, so the read is fetched and cached) before the
  write();
- after: it read the chunk after the write(), so the cached image holds the unflushed bytes;
- hole: the chunk was never stored (a hole below the size).

In each, read() of chunk 2, 4 KiB and the whole chunk, on the writing descriptor and on one opened afterwards returns
the stored bytes (zeros for the hole), the size is unchanged, and the writer's mount reads another mount's later
pwrite() over the given-up range after that mount's fsync(). The errno does not change: write(), fsync() and close() on
that file return EIO, also on a descriptor opened afterwards; another file on the mount is not affected.

Round names as arguments run only those. On a tree without the change a round fails at its first read() after the
fsync(). Skipped (NOTRUN, exit 0) without FUSE.
"""
import errno, os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons  # noqa: E402
plain = k33_daemons.FUSE
from k33_daemons import Cluster, Mount, fuse_ok, payload  # noqa: E402

if not fuse_ok():
    print('K217 read after a given-up write: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
FAULT = k33_daemons.root / 'tests/faults/fullwait-client'
if not FAULT.exists():
    sys.exit(f'{FAULT} missing: build it with make')
BLK, PAGE = 1 << 17, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k217m-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k217m', [1, 2, 3], env)


def result(call, *args):
    try:
        call(*args)
        return 'OK'
    except OSError as e:
        return errno.errorcode[e.errno]


def reads(fd, want, dropped, what):
    """Chunk 2 by a 4 KiB read() and by a whole-chunk read()."""
    for n in (PAGE, BLK):
        got = os.pread(fd, n, 2 * BLK)
        assert got == want[:n], (f'{what}: a {n} byte read() of chunk 2 returned {len(got)} bytes, '
                                 f'{"the given-up ones" if got[:PAGE] == dropped else "not the stored ones"}')


def stored_write(fd, data, at):
    assert os.pwrite(fd, data, at) == len(data)
    os.fsync(fd)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    other = Mount(c, 2, 'other')
    for how in sys.argv[1:] or ('before', 'after', 'hole'):
        give = work / f'{how}.giveup'
        k33_daemons.FUSE = FAULT
        try:
            w = Mount(c, 1, f'w-{how}', env=dict(env, EFS_FAULT_GIVE_UP=str(give)))
        finally:
            k33_daemons.FUSE = plain
        path = w.path / how
        old, span, x = payload(how + 'old', 4 * BLK), payload(how + 'span', PAGE), payload(how + 'x', PAGE)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        if how == 'hole':
            assert os.pwrite(fd, old[:2 * BLK], 0) == 2 * BLK
            stored_write(fd, old[3 * BLK:], 3 * BLK)
            stored = bytes(BLK)
        else:
            stored_write(fd, old, 0)
            stored_write(fd, span, 2 * BLK + 2 * PAGE)
            stored = old[2 * BLK:2 * BLK + 2 * PAGE] + span + old[2 * BLK + 3 * PAGE:3 * BLK]
        if how == 'before':
            assert os.pread(fd, BLK, 2 * BLK) == stored, 'before: read() of the stored chunk'
        give.write_text('2\n')
        assert os.pwrite(fd, x, 2 * BLK) == PAGE
        if how == 'after':
            assert os.pread(fd, BLK, 2 * BLK) == x + stored[PAGE:], 'after: own unflushed bytes not read back'
        ran = result(os.fsync, fd)
        assert ran == 'EIO' and 'fault-give-up' in w.text(), f'{how}: SETUP: fsync() {ran}, no record given up'

        reads(fd, stored, x, f'{how}: writing descriptor')
        assert result(os.pwrite, fd, x, 3 * BLK) == 'OK', f'{how}: write() on the writing descriptor after its one EIO'
        new = os.open(path, os.O_RDWR)
        reads(new, stored, x, f'{how}: descriptor opened afterwards')
        assert os.fstat(new).st_size == 4 * BLK, f'{how}: size {os.fstat(new).st_size}'
        got = [result(os.pwrite, new, x, 0), result(os.fsync, new), result(os.close, new)]
        assert got == ['OK'] * 3, f'{how}: write(), fsync(), close() on a descriptor opened afterwards: {got}'
        got = [result(os.close, fd), result(os.close, os.open(path, os.O_RDONLY))]
        assert got == ['OK'] * 2, f'{how}: close() of the writing and of a later read-only descriptor: {got}'
        side = os.open(w.path / (how + '-side'), os.O_WRONLY | os.O_CREAT, 0o644)
        stored_write(side, x, 0)
        os.close(side)

        over = payload(how + 'over', PAGE)
        peer = os.open(other.path / how, os.O_RDWR)
        reads(peer, stored, x, f'{how}: other mount')
        stored_write(peer, over, 2 * BLK)
        os.close(peer)
        late = os.open(path, os.O_RDONLY)
        reads(late, over + stored[PAGE:], x, f"{how}: writer's mount after the other mount's fsync()")
        assert result(os.close, late) == 'OK', f'{how}: close() after the other mount wrote'
        w.close()
        print(f'K217 {how}: stored bytes read, later descriptors succeed', flush=True)
    print('K217 read after a given-up write PASS')
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
