#!/usr/bin/env python3
"""K195 gate: a client with unflushed data reads the length stat() reports after another client's truncate.

Three members on loopback (tests/k33_daemons.py), mounts A (node 1) and B (node 2). A writes a 1 MiB file; B holds
it open, reads it, writes 4 KiB at offset 0 or at 500 KiB without fsync and is stopped (SIGSTOP) while A truncates
the file to 100 KiB, or to 0 and writes 100 KiB, and closes. B then reads the descriptor, after an fstat() or
without one. Its view is A's new file with its own 4 KiB at their offset: 100 KiB, or 504 KiB with zeros from
100 KiB to 500 KiB. After the fstat() every read must return that view at once. Without it the read learns of the
truncate from the mappings it pulls, within BOUND seconds, and answers the old view until then. B then writes 4 KiB
more at 600 KiB, which every read must include, and fsync()s: the same bytes. A reads A's file all the while,
which shows that B's bytes were unpublished when B read them. Before the fix B reads 1 MiB.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import hashlib, os, shutil, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok  # noqa: E402

for binary in (EFSD, MGMT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K195 read with unflushed data after a truncate: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

K = 1024
BOUND = 5.0
OLD, NEW, MINE, FAR, LATE = 1024 * K, 100 * K, 4 * K, 500 * K, 600 * K
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'


def content(seed, n):
    """n bytes, none zero, so a zero in a read is never file content."""
    return hashlib.shake_256(seed.encode()).digest(n).translate(bytes([1] + list(range(1, 256))))


def laid(base, data, at):
    """base with data written at offset at, as a local file system lays it."""
    base = base + bytes(max(0, at - len(base)))
    return base[:at] + data + base[at + len(data):]


def whole(path):
    with open(path, 'rb') as f:
        return f.read()


def diff(got, want, old):
    """Where two reads of one length differ, and what stands there instead."""
    bad = [i for i, (x, y) in enumerate(zip(got, want)) if x != y]
    if not bad:
        return ''
    return (f' ({len(bad)} bytes differ in [{bad[0]}, {bad[-1]}]: {sum(got[i] == 0 for i in bad)} zeros, '
            f'{sum(got[i] == old[i] for i in bad)} from before the truncate)')


def check(name, fd, view, old):
    """Every shape of read against view: the whole file, past its end, a small and a chunk-sized piece."""
    for off, n in ((0, OLD), (0, MINE), (200 * K, MINE), (128 * K, 128 * K), (0, 256 * K), (len(view), MINE),
                   (len(view) - MINE, 2 * MINE)):
        got, want = os.pread(fd, n, off), view[off:off + n]
        assert got == want, (f'{name}: pread({n}, {off}) returned {len(got)} bytes, want {len(want)}'
                             f'{diff(got, want, old)}')


def one(A, B, name, ask, at, cut):
    old, new, mine, late = (content(name + s, n) for s, n in
                            (('old', OLD), ('new', NEW), ('mine', MINE), ('late', MINE)))
    with open(A.path / name, 'wb') as f:
        f.write(old)
    fd = os.open(B.path / name, os.O_RDWR)
    assert os.pread(fd, OLD, 0) == old, f'SETUP {name}: B read'
    w = os.open(A.path / name, os.O_WRONLY)
    assert os.pwrite(fd, mine, at) == MINE, f'SETUP {name}: B write'
    B.p.send_signal(signal.SIGSTOP)  # B's data cannot be published before the truncate
    try:
        if cut == 'rewrite':
            os.ftruncate(w, 0)
            assert os.pwrite(w, new, 0) == NEW, f'SETUP {name}: A write'
        else:
            os.ftruncate(w, NEW)
            new = old[:NEW]
        os.close(w)
    finally:
        B.p.send_signal(signal.SIGCONT)
    view = laid(new, mine, at)
    if ask == 'stat':
        seen = os.fstat(fd).st_size
        assert seen == len(view), f'{name}: B stat={seen}, want {len(view)}'
    else:
        before, start = laid(old, mine, at), time.monotonic()
        while (got := os.pread(fd, OLD, 0)) != view:
            assert got == before, (f'{name}: B read {len(got)} bytes that are neither the old view nor the new'
                                   f'{diff(got, view, old)}')
            assert time.monotonic() - start < BOUND, \
                f'{name}: after {BOUND} s B still reads {len(got)} bytes, want {len(view)}'
            time.sleep(0.02)
        print(f'{name}: read alone saw the truncate after {time.monotonic() - start:.2f} s', flush=True)
    check(name, fd, view, old)
    seen = os.fstat(fd).st_size
    assert seen == len(view), f'{name}: B stat={seen} beside a read of {len(view)}'
    assert whole(A.path / name) == new, f'SETUP {name}: B published its data before it read'
    # what this client writes after it has seen the truncate is part of its view at once
    view = laid(view, late, LATE)
    assert os.pwrite(fd, late, LATE) == MINE, f'SETUP {name}: B second write'
    assert os.fstat(fd).st_size == len(view), f'{name}: B stat after its second write'
    check(name + ' own', fd, view, old)
    os.fsync(fd)
    check(name + ' fsynced', fd, view, old)
    os.close(fd)
    got = whole(A.path / name)
    assert got == view, f'{name}: A after B fsync reads {len(got)} bytes, want {len(view)}'
    print(f'{name}: {ask} first, B wrote at {at}, A {cut}: PASS', flush=True)


work = Path(tempfile.mkdtemp(prefix='efs-k195-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'k195', [1, 2, 3], env)
bad = []
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a')
    B = Mount(c, 2, 'b')
    cases = [(ask, at, cut) for ask in ('stat', 'read') for at in (0, FAR) for cut in ('rewrite', 'shrink')]
    for n, case in enumerate(cases):
        try:
            one(A, B, f'f{n}', *case)
        except AssertionError as e:
            if str(e).startswith('SETUP'):
                raise
            bad.append(f'{case}: {e}')
            print(bad[-1], flush=True)
    B.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, f'K195 FAIL, {len(bad)} of 8 cases:\n' + '\n'.join(bad)
print('K195 read with unflushed data after a truncate: PASS (8 cases)')
