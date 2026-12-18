#!/usr/bin/env python3
"""K392 mounted, non-root: a write() or ftruncate() after set-ID bits were set on an open file returns its count and
clears them, also while a mount holds cache rights on the file.

Mount A writes, mount B holds rights in `peer_holds`; a third mount reads every byte and mode at the end.
`warmed` is 20 write()s before the chmod() (the mount holds rights at the chmod()), `read_between` a read() on the
same descriptor after it, `chown` and `ftruncate` the other calls that must clear the bits, `two_writers` two direct writes per round.
Completion counts do not establish overlap.
EFS_TRANSPORT defaults to tcp. Needs efsd, efs-fuse, efs-mgmt and FUSE; root keeps the bits, so NOTRUN as root.
`python3 test_k392_mounted.py [cell ...]` runs the named cells.
"""
import ctypes, errno, mmap, os, platform, shutil, stat, sys, tempfile
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok

k33_daemons.EFSD = k33_daemons.root / 'efsd'  # no fault hook used: the server a candidate ships

OLD, NEW = b'a' * 4096, b'b' * 4096


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class Iocb(ctypes.Structure):
    _fields_ = [('data', ctypes.c_uint64), ('key', ctypes.c_uint32), ('rw_flags', ctypes.c_uint32),
                ('opcode', ctypes.c_uint16), ('reqprio', ctypes.c_int16), ('fd', ctypes.c_uint32),
                ('buf', ctypes.c_uint64), ('nbytes', ctypes.c_uint64), ('offset', ctypes.c_int64),
                ('res2', ctypes.c_uint64), ('flags', ctypes.c_uint32), ('resfd', ctypes.c_uint32)]


def two_writers(path):
    """Check both direct write counts over existing bytes. The requests may execute serially."""
    setup, destroy, submit, getevents = {'x86_64': (206, 207, 209, 208), 'aarch64': (0, 1, 2, 4)}[platform.machine()]
    libc = ctypes.CDLL(None, use_errno=True)
    fd = os.open(path, os.O_WRONLY)
    try:
        assert os.write(fd, OLD * 2) == 8192
    finally:
        os.close(fd)
    bufs = [mmap.mmap(-1, 4096), mmap.mmap(-1, 4096)]  # page aligned, for O_DIRECT
    for buf, byte in zip(bufs, (b'b', b'c')):
        buf.write(byte * 4096)
    ctx = ctypes.c_ulong()
    assert libc.syscall(setup, 2, ctypes.byref(ctx)) == 0, os.strerror(ctypes.get_errno())
    fd = os.open(path, os.O_WRONLY | os.O_DIRECT)
    try:
        for _ in range(10):
            os.chmod(path, 0o6755)
            cbs = [Iocb(opcode=1, fd=fd, buf=ctypes.addressof(ctypes.c_char.from_buffer(b)), nbytes=4096,
                        offset=n * 4096) for n, b in enumerate(bufs)]  # opcode 1: IOCB_CMD_PWRITE
            ptrs = (ctypes.POINTER(Iocb) * 2)(*map(ctypes.pointer, cbs))
            assert libc.syscall(submit, ctx, 2, ptrs) == 2, os.strerror(ctypes.get_errno())
            events, limit = (ctypes.c_int64 * 8)(), (ctypes.c_int64 * 2)(60, 0)  # struct io_event[2], timespec
            got = libc.syscall(getevents, ctx, 2, 2, events, limit)
            assert got == 2, f'{got} of 2 writes completed in 60 s'
            for res in (events[2], events[6]):
                if res != 4096:
                    raise OSError(-res if res < 0 else errno.EIO, 'aio write')
            assert mode(path) == 0o755, oct(mode(path))
        os.fsync(fd)
    finally:
        os.close(fd)
        libc.syscall(destroy, ctx)
    return b'b' * 4096 + b'c' * 4096


def peer_holds(path, peer):
    """B holds cache rights (it reads: a write() of B's would clear the bits itself), then A opens and writes."""
    fd = os.open(path, os.O_WRONLY)
    try:
        assert os.write(fd, OLD) == 4096
    finally:
        os.close(fd)
    os.chmod(path, 0o6755)
    other = os.open(peer, os.O_RDONLY)
    try:
        for _ in range(30):
            assert os.pread(other, 4096, 0) == OLD
        print('peer_holds: B has read, A opens', flush=True)
        fd = os.open(path, os.O_WRONLY)
        try:
            assert os.pwrite(fd, NEW, 4096) == 4096
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        os.close(other)
    return OLD + NEW


def cell(name, a, b):
    """Returns the bytes the file must hold at the end; its mode must be 0755 (0600 in held_0600)."""
    path = a / name
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755))
    if name == 'chmod_before_open':
        os.chmod(path, 0o6755)
    if name == 'peer_holds':
        return peer_holds(path, b / name)
    if name == 'two_writers':
        return two_writers(path)
    fd = os.open(path, os.O_RDWR)
    want = b''
    try:
        if name == 'warmed':
            for _ in range(20):
                assert os.write(fd, OLD) == 4096
            want = OLD * 20
        if name in ('read_between', 'ftruncate', 'chown'):
            assert os.write(fd, OLD) == 4096
            want = OLD
        if name == 'held_fchmod':
            os.fchmod(fd, 0o6755)
        elif name == 'held_0600':
            os.chmod(path, 0o600)
        elif name != 'chmod_before_open':
            os.chmod(path, 0o6755)
        if name == 'read_between':
            for _ in range(20):
                assert os.pread(fd, 4096, 0) == OLD
        if name == 'ftruncate':
            os.ftruncate(fd, 2048)
            return OLD[:2048]
        elif name == 'chown':
            os.chown(path, -1, os.getgid())
            return want
        else:
            assert os.write(fd, NEW) == 4096
        os.fsync(fd)
        return want + NEW
    finally:
        os.close(fd)


CELLS = ('own_chmod', 'warmed', 'chmod_before_open', 'held_0600', 'held_fchmod', 'read_between', 'peer_holds',
         'ftruncate', 'chown', 'two_writers')


def check_logs(mounts, problems):
    """Keep earlier vetoes even if a later scan sees different contents."""
    for m in mounts:
        try:
            text = m.logp.read_text(errors='replace')
        except OSError as exc:
            problem = f'{m.logp} unavailable: {exc}'
        else:
            if 'reply-eio' not in text:
                continue
            problem = f'{m.logp} logged reply-eio'
        if problem not in problems:
            problems.add(problem)
            print('FAIL:', problem)


def main(names):
    if set(names) - set(CELLS):  # an unknown name would run the plain own_chmod shape under its name
        sys.exit(f'unknown cell: {sorted(set(names) - set(CELLS))}')
    if os.getuid() == 0:
        print('NOTRUN: test_k392_mounted (root keeps the set-ID bits)')
        return 77
    if not fuse_ok():
        print('NOTRUN: test_k392_mounted (no FUSE)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k392-', dir=os.environ.get('TMPDIR')))
    env = dict({k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')})
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = Cluster(work, 'c', [1, 2, 3], env)
    mounts, failed, want = [], [], {}
    problems = set()
    completed = False
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='2G')
        c.wait_members((1, 2, 3), 3, timeout=120)
        for node, label in ((1, 'a'), (2, 'b')):
            mounts.append(Mount(c, node, label))
        a, b = (m.path for m in mounts)
        for name in names:
            try:
                want[name] = cell(name, a, b)
                print(f'ok   {name}', flush=True)
            except OSError as e:
                failed.append(name)
                print(f'FAIL {name}: -1 {errno.errorcode[e.errno]}', flush=True)
        check_logs(mounts, problems)
        mounts.append(Mount(c, 3, 'fresh'))
        for name, data in want.items():
            path = mounts[-1].path / name
            got, bits, expected = path.read_bytes(), mode(path), 0o600 if name == 'held_0600' else 0o755
            if got != data or bits != expected:
                failed.append(name)
                print(f'FAIL {name}: fresh mount size {len(got)} (want {len(data)}), mode {bits:o} (want {expected:o})')
        completed = True
    finally:
        # stop_all closes registered mounts before stopping the members.
        stopped = False
        try:
            c.stop_all()
            stopped = True
        except Exception as exc:
            if completed:
                raise
            print(f'FAIL: cleanup also failed: {exc}', file=sys.stderr)
        finally:
            check_logs(mounts, problems)
            if not completed or not stopped or failed or problems:
                print('kept', work)
            else:
                shutil.rmtree(work, ignore_errors=True)
    print(f"test_k392_mounted: {len(names) - len(set(failed))} of {len(names)} cells passed")
    return 1 if failed or problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:] or CELLS))
