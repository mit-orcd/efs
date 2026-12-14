#!/usr/bin/env python3
# K388: what an O_DIRECT AIO write() leaves locked. Needs hold.py, proto.py, proto2.py, no K388_TURN (x86_64). A 2 MiB
# io_submit() is held before its second request; reported: did io_submit() return, does setxattr() on the file (it
# takes the inode lock, as the probe does) get through, and when does the completion arrive.
import ctypes, mmap, os, sys, shutil, threading, time
from pathlib import Path
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)
c, hold, work, env, Mount, start, MIB = (ns[k] for k in ('c', 'hold', 'work', 'env', 'Mount', 'start', 'MIB'))
libc = ctypes.CDLL(None, use_errno=True)


class Iocb(ctypes.Structure):
    _fields_ = [('data', ctypes.c_uint64), ('key', ctypes.c_uint32), ('rw_flags', ctypes.c_uint32),
                ('opcode', ctypes.c_uint16), ('reqprio', ctypes.c_int16), ('fd', ctypes.c_uint32),
                ('buf', ctypes.c_uint64), ('nbytes', ctypes.c_uint64), ('offset', ctypes.c_int64),
                ('r2', ctypes.c_uint64), ('flags', ctypes.c_uint32), ('resfd', ctypes.c_uint32)]


def check(r):
    if r < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return r


mounts = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    mounts = [Mount(c, 1, 'a-1', env=dict(env, K388_HOLD=hold, K388_HOLD_OFF=str(5 * MIB)))]
    A = mounts[0]
    ctx = ctypes.c_ulong()
    check(libc.syscall(206, 8, ctypes.byref(ctx)))
    for n, (cell, size) in enumerate((('inside', 8 * MIB), ('extending', 4 * MIB))):
        for s in ('.go', '.held'):
            Path(hold + s).unlink(missing_ok=True)
        path = A.path / f'f{n}'
        path.write_bytes(b'x' * size)
        fd = os.open(path, os.O_WRONLY | os.O_DIRECT)
        buf = mmap.mmap(-1, 2 * MIB)
        buf[:] = b'a' * (2 * MIB)
        ref = (ctypes.c_char * (2 * MIB)).from_buffer(buf)
        cb = Iocb(opcode=1, fd=fd, buf=ctypes.addressof(ref), nbytes=2 * MIB, offset=4 * MIB)
        ptr = (ctypes.POINTER(Iocb) * 1)(ctypes.pointer(cb))
        sub, sub_out = start(lambda: check(libc.syscall(209, ctx, 1, ptr)))
        t0 = time.monotonic()
        while not Path(hold + '.held').exists() and time.monotonic() - t0 < 30:
            time.sleep(0.01)
        assert Path(hold + '.held').exists(), 'the second request never came'
        sub.join(2)
        returned = not sub.is_alive()
        probe, probe_out = start(lambda: os.setxattr(path, 'system.efs.k388', b''))
        probe.join(3)
        through = not probe.is_alive()
        Path(hold + '.go').touch()
        sub.join(30)
        probe.join(30)
        ev = (ctypes.c_int64 * 4)()
        check(libc.syscall(208, ctx, 1, 1, ev, None))
        print(f'CELL aio {cell}: io_submit() returned while held {returned}; setxattr() got through while held {through} '
              f'({probe_out}); completion {ev[2]} bytes', flush=True)
        os.close(fd)
finally:
    Path(hold + '.go').touch()
    for m in mounts:
        m.closing = True
        try:
            m.close()
        except Exception as e:
            print('close', e)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
