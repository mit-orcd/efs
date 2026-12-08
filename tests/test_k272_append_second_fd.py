#!/usr/bin/env python3
"""K272 mounted: an O_APPEND write() must start after this mount's own pwrite() bytes not yet published.

One mount writes through descriptor A, then write()s 4096 bytes through an O_APPEND descriptor B of the same
file, then fsync(B). The file must hold A's bytes followed by B's, as read through A, by a second mount and by
a new mount after the writer unmounted. fstat(B) and lseek(B, 0, SEEK_END) are checked before the append too.

Each case runs without and with a size query before the append. Cases name what A did: whole chunks, one 4 KiB piece, one 1 MiB call, bytes past an earlier append or past a
published end, ftruncate() on B before the append, and the two that were never red (one descriptor, fsync(A)).
Argument: rounds (default 1). EFS_TRANSPORT defaults to tcp.
Needs `make EFS_FAULTS=1` binaries and FUSE. NOTRUN without FUSE.
"""
import errno, os, shutil, sys, tempfile, traceback
from pathlib import Path
from k33_daemons import Cluster, Mount, fuse_ok

CS = 128 * 1024
TAIL = b'z' * 4096


# Made once: building it between two pwrite()s gives the background REPORT time to publish them and hides the case.
DATA = b''.join(bytes([i % 23 + 65]) * 4096 for i in range(12 * CS // 4096))


def data(n, at=0):
    return DATA[at:at + n]


def chunks(a, b):
    pieces = [data(CS, i * CS) for i in range(8)]
    for i in range(8):
        os.pwrite(a, pieces[i], i * CS)
    return data(8 * CS)


def piece(a, b):
    os.pwrite(a, data(4096), 0)
    return data(4096)


def one_call(a, b):
    os.pwrite(a, data(8 * CS), 0)
    return data(8 * CS)


def after_append(a, b):
    os.write(b, data(100))
    os.fsync(b)    # without it the REPORT of the pwrite() can be refused (EIO): scripts/evidence/k272/refused_report.py
    os.pwrite(a, data(2 * CS, 100), 100)
    return data(2 * CS + 100)


def after_publish(a, b):
    os.pwrite(a, data(100), 0)
    os.fsync(a)
    os.pwrite(a, data(CS, 100), 100)
    return data(CS + 100)


def sparse(a, b):
    os.pwrite(a, data(10), 3 * CS)
    return bytes(3 * CS) + data(10)


def truncated(a, b):
    chunks(a, b)
    os.ftruncate(b, CS + 7)
    return data(CS + 7)


def fsynced(a, b):
    chunks(a, b)
    os.fsync(a)
    return data(8 * CS)


def one_fd(a, b):
    os.write(b, data(CS))
    return data(CS)


CASES = [chunks, piece, one_call, after_append, after_publish, sparse, truncated, fsynced, one_fd]


def say(want, got):
    if got == want:
        return None
    at = next((i for i, (x, y) in enumerate(zip(want, got)) if x != y), min(len(want), len(got)))
    return f'{len(got)} bytes for {len(want)}, first difference at {at}: {got[at:at + 4]!r}'


def run(path, case, look):
    a = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    b = os.open(path, os.O_WRONLY | os.O_APPEND)
    bad = []
    try:
        want = case(a, b)
        if look:    # a size query may itself change what the mount has published, so half the runs make none
            for name, got in (('fstat(B)', os.fstat(b).st_size), ('lseek(B, 0, SEEK_END)', os.lseek(b, 0, os.SEEK_END))):
                if got != len(want):
                    bad.append(f'{name} before the append: {got} for {len(want)}')
        assert os.write(b, TAIL) == len(TAIL)
        os.fsync(b)
        want += TAIL
        if os.fstat(b).st_size != len(want):
            bad.append(f'fstat(B) after fsync(B): {os.fstat(b).st_size} for {len(want)}')
        diff = say(want, os.pread(a, len(want) + 1, 0))
        if diff:
            bad.append(f'pread(A): {diff}')
    except OSError as e:
        bad.append(f'errno {errno.errorcode.get(e.errno)} in {traceback.extract_tb(e.__traceback__)[-1].line}')
        want = None
    finally:
        for fd in (a, b):
            try:
                os.close(fd)
            except OSError as e:
                bad.append(f'close: errno {errno.errorcode.get(e.errno)}')
    return want, bad


def main():
    if not fuse_ok():
        print('K272 mounted: NOTRUN (FUSE unavailable)')
        return 0
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    work = Path(tempfile.mkdtemp(prefix='efs-k272-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = Cluster(work, 'c', [1, 2, 3], env)
    failed = {case.__name__ + look: [] for case in CASES for look in ('', '+stat')}
    wants = {}
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        a, b = Mount(c, 1, 'a', env=env), Mount(c, 2, 'b', env=env)
        for r in range(rounds):
            for case in CASES:
                for look in (False, True):
                    name = f'{case.__name__}{"+stat" if look else ""}-{r}'
                    want, bad = run(a.path / name, case, look)
                    if want is not None:
                        wants[name] = want
                    diff = want is not None and say(want, (b.path / name).read_bytes())
                    if diff:
                        bad.append(f'second mount: {diff}')
                    print(name, bad or 'ok', flush=True)
                    if bad:
                        failed[name.rsplit('-', 1)[0]].append(bad)
        a.close()
        again = Mount(c, 1, 'again', env=env)
        for name, want in wants.items():
            diff = say(want, (again.path / name).read_bytes())
            if diff:
                failed[name.rsplit('-', 1)[0]].append([f'new mount: {diff}'])
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    for name, bad in failed.items():
        print(f'K272 {name}: ' + (f'FAIL, {len(bad)} reports, first: {"; ".join(bad[0])}' if bad else 'ok'))
    red = sorted(n for n, bad in failed.items() if bad)
    print(f'K272 mounted: {"FAIL " + str(red) if red else "PASS"} ({rounds} rounds)')
    return 1 if red else 0


if __name__ == '__main__':
    sys.exit(main())
