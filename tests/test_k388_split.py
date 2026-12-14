#!/usr/bin/env python3
"""K388: a write() the kernel splits into several requests is one write to another mount. Red until the write turn.

test_k388_split.py [CASE ...]   (default: all), from a tree with efsd, efs-mgmt and tests/faults/fullwait-client built.

Mount A's 2 MiB pwrite() past the end is held before its second request (EFS_FAULT_U1_HOLD "write-request"), and
mount B then acts on the same file. B may wait for A; what must hold is that the result is one of the two serial orders.
  first-share  A is the only writer so far; B open()s O_APPEND and write()s 4 KiB (the recall path)
  append       B held the O_APPEND descriptor before A wrote
  overwrite    B pwrite()s the same 2 MiB
  unaligned    A writes 1 MiB from an unaligned buffer; B overwrites it
  segments     A pwritev()s 1 MiB in 1024 pieces; B overwrites it
  truncate     B ftruncate()s the file to 0
  appenders    no hold: two mounts write() 2 MiB O_APPEND records at once, 10 each
"""
import mmap, os, sys, tempfile, shutil, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

MIB = 1024 * 1024
CASES = ('first-share', 'append', 'overwrite', 'truncate', 'unaligned', 'segments', 'appenders')


def aligned(byte, size):
    """A page-aligned buffer: the kernel cuts the call into requests of 1 MiB, so MiB 2 starts the second one."""
    m = mmap.mmap(-1, size)
    m.write(byte * size)
    return m


def start(fn):
    out = []

    def run():
        try:
            out.append((fn(), None))
        except OSError as e:
            out.append((None, e))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, out


def held_case(case, A, B, control, fifo):
    path = A.path / case
    path.write_bytes(b'x' * MIB)
    a = os.open(path, os.O_WRONLY)
    b = None
    try:
        if case != 'first-share':
            b = os.open(B.path / case, os.O_WRONLY | (os.O_APPEND if case == 'append' else 0))
        os.fsync(a)
        control.write_text(f'write-request 1 {fifo}\n')  # the second request
        size = MIB if case in ('unaligned', 'segments') else 2 * MIB
        def mine():
            if case == 'unaligned':  # both requests start in the same MiB
                return os.pwrite(a, memoryview(aligned(b'a', size + 4096))[48:48 + size], MIB)
            if case == 'segments':  # 1024 pieces of 1 KiB, a page each: four requests
                return os.pwritev(a, [b'a' * 1024] * 1024, MIB)
            return os.pwrite(a, aligned(b'a', size), MIB)
        wa, a_out = start(mine)
        end = time.monotonic() + 30
        while not Path(f'{fifo}.ready').exists():  # not the mount log: an earlier case's line is still there
            assert time.monotonic() < end, f'{case}: the second request was never held'
            time.sleep(.01)

        def other():
            nonlocal b
            if case in ('overwrite', 'unaligned', 'segments'):
                return os.pwrite(b, aligned(b'b', size), MIB)
            if case == 'truncate':
                return os.ftruncate(b, 0)
            if b is None:
                b = os.open(B.path / case, os.O_WRONLY | os.O_APPEND)
            return os.write(b, b'b' * 4096)
        wb, b_out = start(other)
        wb.join(5)  # longer than the K211 park of 2 s
        early = None
        if not wb.is_alive() and case in ('first-share', 'append'):  # B went first: its record is at the old end
            early = (B.path / case).read_bytes().find(b'b')
        release = os.open(fifo, os.O_WRONLY)
        os.write(release, b'G')
        os.close(release)
        wa.join(60)
        wb.join(60)
        assert a_out == [(size, None)], f'A {a_out}'
        assert len(b_out) == 1 and b_out[0][1] is None, f'B {b_out}'
        os.fsync(a)
        os.fsync(b)
    finally:
        os.close(a)
        if b is not None:
            os.close(b)
    data = (B.path / case).read_bytes()
    A_all, x = b'a' * size, b'x' * MIB
    if case in ('first-share', 'append'):
        assert early in (None, MIB), f'{case}: B returned first with its record at {early}, inside A\'s write'
        legal = [x + A_all + b'b' * 4096] if early is None else [x + A_all]  # B first: A's later bytes cover it
    elif case in ('overwrite', 'unaligned', 'segments'):
        legal = [x + A_all, x + b'b' * size]
    else:
        legal = [b'', bytes(MIB) + A_all]
    assert data in legal, (f'{case}: size {len(data)}, a {data.count(b"a")}, b {data.count(b"b")}, '
                           f'first b at {data.find(b"b")}')


def appenders(A, B):
    path = A.path / 'appenders'
    path.write_bytes(b'')

    def run(mount, byte):
        fd = os.open(mount.path / 'appenders', os.O_WRONLY | os.O_APPEND)
        try:
            for _ in range(10):
                assert os.write(fd, aligned(byte, 2 * MIB)) == 2 * MIB
            os.fsync(fd)
        finally:
            os.close(fd)
    ts = [start(lambda m=m, c=c: run(m, c)) for m, c in ((A, b'a'), (B, b'b'))]
    for t, out in ts:
        t.join(120)
        assert out == [(None, None)], out
    data = path.read_bytes()
    assert len(data) == 40 * MIB, len(data)
    torn = sum(len(set(data[i:i + 2 * MIB])) != 1 for i in range(0, len(data), 2 * MIB))
    assert not torn, f'appenders: {torn} of 20 records torn'


def main():
    if unknown := set(sys.argv[1:]) - set(CASES):
        sys.exit(f'unknown case: {sorted(unknown)}; one of {CASES}')
    if not k.fuse_ok():
        print('NOTRUN: no FUSE')
        return 0
    cases = sys.argv[1:] or list(CASES)
    work = Path(tempfile.mkdtemp(prefix='efs-k388-')).resolve()
    env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = k.run_transport(env)
    k.EFSD = k.root / 'efsd'
    cluster = k.Cluster(work, 'k388', (1, 2, 3), env)
    control, fifo, mounts, red = work / 'hold', work / 'hold.fifo', [], []
    os.mkfifo(fifo)
    try:
        for n in (1, 2, 3):
            cluster.start(n, join=None if n == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        normal = k.FUSE
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        try:
            mounts.append(k.Mount(cluster, 1, 'a', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control))))
        finally:
            k.FUSE = normal
        mounts.append(k.Mount(cluster, 2, 'b'))
        for case in cases:
            try:
                if case == 'appenders':
                    appenders(*mounts)
                else:
                    Path(str(fifo) + '.ready').unlink(missing_ok=True)
                    held_case(case, *mounts, control, fifo)
                print(f'PASS {case}', flush=True)
            except AssertionError as e:
                red.append(case)
                print(f'FAIL {case}: {str(e)[:300]}', flush=True)
    finally:
        for m in mounts:
            m.close()
        cluster.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    return 1 if red else 0


if __name__ == '__main__':
    sys.exit(main())
