#!/usr/bin/env python3
"""K388: the kernel hands the mount one WRITE request of a call at a time, io_submit() included. The write turn's rule
(a call's requests are contiguous and arrive in order) depends on it. Red with FUSE_CAP_ASYNC_DIO asked for, which the mount clears (D129).

test_k388_order.py, from a tree with efsd, efs-mgmt and tests/faults/fullwait-client built. x86_64 or aarch64 (raw AIO syscalls).
A 4 MiB write at 4 MiB is held in its first request (EFS_FAULT_U1_HOLD "write-request"); the requests the mount has
been handed 2 s later are read from its log. O_DIRECT pwrite() is the control; io_submit() inside and past the end.
"""
import ctypes, mmap, os, platform, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SETUP, SUBMIT, GETEVENTS = (0, 2, 4) if platform.machine() == 'aarch64' else (206, 209, 208)

MIB = 1024 * 1024


class Iocb(ctypes.Structure):
    _fields_ = [('data', ctypes.c_uint64), ('key', ctypes.c_uint32), ('rw_flags', ctypes.c_uint32),
                ('opcode', ctypes.c_uint16), ('reqprio', ctypes.c_int16), ('fd', ctypes.c_uint32),
                ('buf', ctypes.c_uint64), ('nbytes', ctypes.c_uint64), ('offset', ctypes.c_int64),
                ('r2', ctypes.c_uint64), ('flags', ctypes.c_uint32), ('resfd', ctypes.c_uint32)]


def cell(A, ctx, control, fifo, name, aio, size):
    libc = ctypes.CDLL(None, use_errno=True)
    path = A.path / name
    path.write_bytes(b'x' * size)
    fd = os.open(path, os.O_WRONLY | os.O_DIRECT)
    buf = mmap.mmap(-1, 4 * MIB)
    buf.write(b'a' * (4 * MIB))
    ref = (ctypes.c_char * (4 * MIB)).from_buffer(buf)
    Path(f'{fifo}.ready').unlink(missing_ok=True)
    seen = len(A.logp.read_text(errors='replace'))
    control.write_text(f'write-request 0 {fifo}\n')
    cb = Iocb(opcode=1, fd=fd, buf=ctypes.addressof(ref), nbytes=4 * MIB, offset=4 * MIB)
    ptr = (ctypes.POINTER(Iocb) * 1)(ctypes.pointer(cb))
    t = threading.Thread(target=(lambda: libc.syscall(SUBMIT, ctx, 1, ptr)) if aio else
                         (lambda: os.pwrite(fd, buf, 4 * MIB)), daemon=True)
    t.start()
    end = time.monotonic() + 30
    while not Path(f'{fifo}.ready').exists():
        assert time.monotonic() < end, f'{name}: the first request was never held'
        time.sleep(.01)
    time.sleep(2)
    got = [int(x) for x in re.findall(r'write-request ino=\d+ mib=(\d+)', A.logp.read_text(errors='replace')[seen:])]
    release = os.open(fifo, os.O_WRONLY)
    os.write(release, b'G')
    os.close(release)
    t.join(60)
    if aio:
        ev = (ctypes.c_int64 * 4)()
        assert libc.syscall(GETEVENTS, ctx, 1, 1, ev, None) == 1 and ev[2] == 4 * MIB, f'{name}: completion {ev[2]}'
    os.close(fd)
    return got


def main():
    if sys.argv[1:]:
        sys.exit(f'test_k388_order.py takes no case name: {sys.argv[1:]}')
    if not k.fuse_ok() or platform.machine() not in ('x86_64', 'aarch64'):
        print('NOTRUN: no FUSE, or neither x86_64 nor aarch64')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k388o-')).resolve()
    env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = k.run_transport(env)
    k.EFSD = k.root / 'efsd'
    cluster = k.Cluster(work, 'k388o', (1, 2, 3), env)
    control, fifo, A, red = work / 'hold', work / 'hold.fifo', None, []
    os.mkfifo(fifo)
    try:
        for n in (1, 2, 3):
            cluster.start(n, join=None if n == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        normal = k.FUSE
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        try:
            A = k.Mount(cluster, 1, 'a', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control)))
        finally:
            k.FUSE = normal
        ctx = ctypes.c_ulong()
        assert ctypes.CDLL(None).syscall(SETUP, 8, ctypes.byref(ctx)) == 0
        for name, aio, size in (('pwrite', False, 4 * MIB), ('aio-inside', True, 16 * MIB), ('aio-extending', True, 4 * MIB)):
            got = cell(A, ctx, control, fifo, name, aio, size)
            ok = got == [4]
            red += [] if ok else [name]
            print(f'{"PASS" if ok else "FAIL"} {name}: handed over while the first is unanswered, MiB {got}', flush=True)
    finally:
        if A:
            A.close()
        cluster.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    return 1 if red else 0


if __name__ == '__main__':
    sys.exit(main())
