#!/usr/bin/env python3
"""K227: fcntl() record locks over part of an own lock: F_UNLCK frees exactly that part, and a request of another type
replaces exactly that part (upgrade, downgrade).

Three loopback daemons and two efs-fuse mounts. Process A (this one) holds record locks on bytes 0 to 99 of a file in
ten slots of ten bytes. For each case a second process (a fork) asks, for every slot, F_GETLK and a non-blocking F_SETLK
(write; and read where the case needs it), on A's mount and on the second mount, and the set of slots it is refused is
compared with POSIX's:
  unlock head 0-49, middle 30-69, tail 50-99 of a write lock; upgrade 30-59 of a read lock; downgrade 30-59 of a write
  lock; a lock request that joins two own ranges; the rest unlocked at once and at close().
"""
import errno, fcntl, os, struct, sys, tempfile
from pathlib import Path

SLOT = 10
SLOTS = 10
W, R, U = fcntl.F_WRLCK, fcntl.F_RDLCK, fcntl.F_UNLCK


def setlk(fd, typ, start, length):
    fcntl.fcntl(fd, fcntl.F_SETLK, struct.pack('hhqqi', typ, 0, start, length, 0))


def getlk(fd, typ, start, length):
    return struct.unpack('hhqqi', fcntl.fcntl(fd, fcntl.F_GETLK, struct.pack('hhqqi', typ, 0, start, length, 0)))[0]


def others(path, typ):
    """Slots another process is refused for a lock of `typ`, by F_SETLK and by F_GETLK (they must agree)."""
    r, wr = os.pipe()
    pid = os.fork()
    if not pid:
        fd = os.open(path, os.O_RDWR)
        refused, reported = [], []
        for s in range(SLOTS):
            if getlk(fd, typ, s * SLOT, SLOT) != U:
                reported.append(s)
            try:
                setlk(fd, typ, s * SLOT, SLOT)
                setlk(fd, U, s * SLOT, SLOT)
            except OSError as e:
                assert e.errno in (errno.EAGAIN, errno.EACCES), e
                refused.append(s)
        os.write(wr, repr((refused, reported)).encode())
        os._exit(0)
    os.close(wr)
    got = eval(os.read(r, 4096).decode())
    os.close(r)
    os.waitpid(pid, 0)
    return got


def probe(path, typ, start, length):
    """What a second process gets from F_GETLK for [start, start+length): (type, l_start, l_len) of the lock it names."""
    r, wr = os.pipe()
    pid = os.fork()
    if not pid:
        fd = os.open(path, os.O_RDWR)
        res = struct.unpack('hhqqi', fcntl.fcntl(fd, fcntl.F_GETLK, struct.pack('hhqqi', typ, 0, start, length, 0)))
        os.write(wr, repr((res[0], res[2], res[3])).encode())
        os._exit(0)
    os.close(wr)
    got = eval(os.read(r, 100).decode())
    os.close(r)
    os.waitpid(pid, 0)
    return got


def slots(first, last):
    return list(range(first // SLOT, (last + 1) // SLOT))


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import k33_daemons as k
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    with tempfile.TemporaryDirectory(prefix='efs-k227-m-', dir=os.environ.get('TMPDIR')) as w:
        work = Path(w)
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = k.run_transport(env)
        c = k.Cluster(work, 'c', (1, 2, 3), env)
        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            n = 0
            for where, m in (('same mount', a), ('second mount', b)):
                def expect(case, fd, path, typ, held):
                    nonlocal n
                    refused, reported = others(path, typ)
                    assert refused == held, f'{where}, {case}: {typ} refused slots {refused}, POSIX {held}'
                    assert reported == held, f'{where}, {case}: F_GETLK reports slots {reported}, POSIX {held}'
                    n += 1

                def fresh(name):
                    fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
                    return fd, m.path / name

                for case, (lo, hi), held in (('head', (0, 49), slots(50, 99)), ('middle', (30, 69), slots(0, 29) + slots(70, 99)),
                                             ('tail', (50, 99), slots(0, 49))):
                    fd, path = fresh(f'{case}-{m.path.name}')
                    setlk(fd, W, 0, 100)
                    expect(f'{case}: all held', fd, path, W, slots(0, 99))
                    setlk(fd, U, lo, hi - lo + 1)
                    expect(f'unlock {case}', fd, path, W, held)
                    expect(f'unlock {case}, read', fd, path, R, held)
                    setlk(fd, U, 0, 0)  # the rest, to the end of the file
                    expect(f'unlock {case}, then the rest', fd, path, W, [])
                    setlk(fd, W, 0, 100)
                    setlk(fd, U, lo, hi - lo + 1)
                    os.close(fd)  # close() removes what is left
                    expect(f'close after unlock {case}', fd, path, W, [])
                # boundaries that are not slot edges: F_GETLK names the remaining ranges, not only a type
                fd, path = fresh(f'edge-{m.path.name}')
                setlk(fd, W, 0, 100)
                setlk(fd, U, 33, 14)  # frees 33-46
                got = probe(path, W, 0, 100)
                assert got == (W, 0, 33), f'{where}: GETLK over 0-99 names {got}, POSIX (W, 0, 33)'
                got = probe(path, W, 33, 67)
                assert got == (W, 47, 53), f'{where}: GETLK over 33-99 names {got}, POSIX (W, 47, 53)'
                assert probe(path, W, 33, 14)[0] == U, f'{where}: bytes 33-46 are free'
                assert probe(path, W, 32, 2)[0] == W and probe(path, W, 46, 2)[0] == W, f'{where}: bytes 32 and 46 are held'
                setlk(fd, R, 50, 7)  # downgrade 50-56 inside the tail
                got = probe(path, R, 47, 53)
                assert got == (W, 47, 3), f'{where}: GETLK for a read over 47-99 names {got}, POSIX (W, 47, 3)'
                got = probe(path, W, 50, 7)
                assert got == (R, 50, 7), f'{where}: GETLK for a write over 50-56 names {got}, POSIX (R, 50, 7)'
                os.close(fd)
                n += 1
                # upgrade of part of a read lock
                fd, path = fresh(f'up-{m.path.name}')
                setlk(fd, R, 0, 100)
                expect('read lock: write refused everywhere', fd, path, W, slots(0, 99))
                expect('read lock: read free', fd, path, R, [])
                setlk(fd, W, 30, 30)
                expect('upgrade 30-59: write', fd, path, W, slots(0, 99))
                expect('upgrade 30-59: read', fd, path, R, slots(30, 59))
                setlk(fd, U, 30, 30)
                expect('then unlock 30-59: write', fd, path, W, slots(0, 29) + slots(60, 99))
                os.close(fd)
                # downgrade of part of a write lock
                fd, path = fresh(f'down-{m.path.name}')
                setlk(fd, W, 0, 100)
                setlk(fd, R, 30, 30)
                expect('downgrade 30-59: read', fd, path, R, slots(0, 29) + slots(60, 99))
                expect('downgrade 30-59: write', fd, path, W, slots(0, 99))
                setlk(fd, W, 40, 10)  # inside the read part: write again
                expect('upgrade back 40-49: read', fd, path, R, slots(0, 29) + slots(40, 49) + slots(60, 99))
                # a request that joins its own ranges, the neighbours stay
                setlk(fd, R, 20, 50)  # 20-69 read over write 0-29, read 30-39, write 40-49, read 50-59, write 60-99
                expect('read 20-69: read', fd, path, R, slots(0, 19) + slots(70, 99))
                expect('read 20-69: write', fd, path, W, slots(0, 99))
                os.close(fd)
            print(f'K227 partial unlock, upgrade and downgrade, both mounts: {n} checks PASS', flush=True)
        finally:
            c.stop_all()


if __name__ == '__main__':
    main()
