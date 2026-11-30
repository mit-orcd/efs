#!/usr/bin/env python3
"""K207 mounted: a write() made while open(O_TRUNC) or ftruncate() of the same mount truncates the file never leaves cut
bytes behind: after another mount extends the file, nothing reads there that is not inside the size.

Three private daemons (tests/faults/efsd), a writing mount and a second one. Each round, on a new file: one write() of
4 KiB into chunk 1, left in the writer's cache; PUTs slowed by 2 s (EFS_FAULT_DEST_FILE); a thread truncates to 0. Once
a member logs the delayed PUT, the truncation's own flush is waiting for it: a second write() of 4 KiB goes into chunk 8.
Then the truncating call and the write() are waited for, the fault goes off, fsync() and close(); the second mount reads
the size, ftruncate()s past both chunks and reads: chunk 1 is zeros (it was written before the truncation), chunk 8
holds either zeros or, if the size already covered it, the second write()'s bytes.
Without the kernel's lock around the truncation (atomic O_TRUNC) the second write() returns inside the flush, stays in
the cache over the cut and the next flush publishes it above the size: each O_TRUNC round fails. The ftruncate() round
is the control; it passes either way.
Then open(O_TRUNC) permissions, on the mount and on a local directory, which must answer alike: O_RDONLY|O_TRUNC
truncates a writable file and is EACCES on one the caller may not write (skipped as root, who may).
Every round and the permissions are run before the test judges them. Skipped (NOTRUN) without FUSE.
"""
import errno, os, tempfile, threading, time
from pathlib import Path

import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok, payload

if not fuse_ok():
    print('K207 O_TRUNC writer: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
BLK, N4 = 1 << 17, 4096
FIRST, SECOND, END = BLK, 8 * BLK, 8 * BLK + N4
ROUNDS = ['otrunc', 'ftruncate', 'otrunc', 'otrunc']  # at most 20 delayed PUTs are logged per member
k33_daemons.EFSD = k33_daemons.root / 'tests/faults/efsd'
work = Path(tempfile.mkdtemp(prefix='efs-k207-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
fault = work / 'slow-put'
c = Cluster(work, 'k207', [1, 2, 3], env)


def delayed():
    return sum(c.log(i).count('fault: EFS_FAULT_DEST_FILE slow:2000 put') for i in (1, 2, 3))


def call(out, fn, *args):
    try:
        out.append(fn(*args))
    except OSError as e:
        out.append(e)


def permissions(d):
    got = []
    for n, (mode, access) in enumerate([(0o644, 'O_RDONLY'), (0o444, 'O_RDONLY'), (0o444, 'O_WRONLY'),
                                        (0o222, 'O_RDONLY'), (None, 'O_WRONLY')]):
        p = d / f'perm{n}'
        if mode is not None:
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            assert os.write(fd, bytes([1]) * N4) == N4
            os.close(fd)
            os.chmod(p, mode)
        try:
            # mode None: the name is new, and the mode it is created with does not refuse its creator
            os.close(os.open(p, getattr(os, access) | os.O_TRUNC | (os.O_CREAT if mode is None else 0), 0o444))
            answer = 'ok'
        except OSError as e:
            answer = errno.errorcode[e.errno]
        got.append((mode and oct(mode), access, answer, os.stat(p).st_size))
    return got


bad = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(fault)})
    c.wait_members([1, 2, 3], 3)
    w = Mount(c, 1, 'w', env=env)
    other = Mount(c, 2, 'other', env=env)
    for n, how in enumerate(ROUNDS):
        name = f'f{n}'
        first, second = payload(name + 'first', N4), payload(name + 'second', N4)
        fd = os.open(w.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.pwrite(fd, first, FIRST) == N4
        before = delayed()
        fault.write_text('slow:2000 put\n')
        cut, wrote = [], []
        if how == 'otrunc':
            t = threading.Thread(target=call, args=(cut, os.open, w.path / name, os.O_WRONLY | os.O_TRUNC))
        else:
            t = threading.Thread(target=call, args=(cut, os.ftruncate, fd, 0))
        t.start()
        end = time.monotonic() + 10
        while delayed() == before:
            assert time.monotonic() < end, (name, how, 'no delayed PUT: the truncation flushed nothing')
            time.sleep(0.01)
        assert t.is_alive(), (name, how, 'the truncating call ended before the look')
        s = threading.Thread(target=call, args=(wrote, os.pwrite, fd, second, SECOND))
        s.start()
        t.join(20)
        s.join(20)
        assert not t.is_alive() and not s.is_alive(), (name, how, 'a call has not returned')
        fault.unlink()
        assert wrote == [N4], (name, how, 'write()', wrote)
        assert len(cut) == 1 and not isinstance(cut[0], OSError), (name, how, 'truncating call', cut)
        if how == 'otrunc':
            os.close(cut[0])
        os.fsync(fd)
        os.close(fd)
        ofd = os.open(other.path / name, os.O_RDWR)
        try:
            size = os.fstat(ofd).st_size
            os.ftruncate(ofd, max(size, END))
            got = os.pread(ofd, END, 0)
        finally:
            os.close(ofd)
        want = second if size >= END else bytes(N4)
        why = [text for ok, text in (
            (got[FIRST:FIRST + N4] == bytes(N4), 'bytes written before the truncation are back'),
            (got[SECOND:END] == want, 'cut bytes are back above the size'),
            (not any(got[:FIRST]) and not any(got[FIRST + N4:SECOND]), 'bytes nobody wrote')) if not ok]
        print(f'K207 round {n} {how}: size {size} after fsync()/close(): {", ".join(why) or "ok"}', flush=True)
        bad += [(name, how, text, size) for text in why]
    if os.geteuid() == 0:
        print('K207 permissions: NOTRUN as root')
    else:
        (work / 'local').mkdir()
        local, mounted = permissions(work / 'local'), permissions(w.path)
        for here, there in zip(local, mounted):
            print(f'K207 open(O_TRUNC) mode {here[0]} {here[1]}: local {here[2:]} mount {there[2:]}', flush=True)
            if here != there:
                bad.append(('permissions', here, there))
    assert not bad, bad
    print('K207 O_TRUNC writer PASS')
finally:
    c.stop_all()
