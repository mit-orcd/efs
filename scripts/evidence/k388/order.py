#!/usr/bin/env python3
# K388: does the next WRITE request of a call arrive while an earlier one is unanswered? Needs hold.py only (it also
# logs each request's offset). A 4 MiB write() at 4 MiB is held in its FIRST request; after 2 s the offsets the mount
# has been handed are listed. x86_64.
import ctypes, mmap, os, re, shutil, time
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


mounts = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    mounts = [Mount(c, 1, 'a-1', env=dict(env, K388_HOLD=hold, K388_HOLD_OFF=str(4 * MIB)))]
    A = mounts[0]
    log = Path(c.mount_logs[-1])
    ctx = ctypes.c_ulong()
    assert libc.syscall(206, 8, ctypes.byref(ctx)) == 0
    n = 0
    for how in ('buffered pwrite', 'O_DIRECT pwrite', 'O_DIRECT aio'):
        for where, size in (('inside', 16 * MIB), ('extending', 4 * MIB)):
            n += 1
            for s in ('.go', '.held'):
                Path(hold + s).unlink(missing_ok=True)
            path = A.path / f'f{n}'
            path.write_bytes(b'x' * size)
            fd = os.open(path, os.O_WRONLY | (os.O_DIRECT if 'DIRECT' in how else 0))
            buf = mmap.mmap(-1, 4 * MIB)
            buf[:] = b'a' * (4 * MIB)
            seen = len(log.read_text(errors='replace'))
            if 'aio' in how:
                ref = (ctypes.c_char * (4 * MIB)).from_buffer(buf)
                cb = Iocb(opcode=1, fd=fd, buf=ctypes.addressof(ref), nbytes=4 * MIB, offset=4 * MIB)
                ptr = (ctypes.POINTER(Iocb) * 1)(ctypes.pointer(cb))
                th, _ = start(lambda: libc.syscall(209, ctx, 1, ptr))
            else:
                th, _ = start(lambda: os.pwrite(fd, buf, 4 * MIB))
            t0 = time.monotonic()
            while not Path(hold + '.held').exists() and time.monotonic() - t0 < 30:
                time.sleep(0.01)
            time.sleep(2)
            got = [int(x) // MIB for x in re.findall(r'K388 request off=(\d+)', log.read_text(errors='replace')[seen:])]
            Path(hold + '.go').touch()
            th.join(60)
            if 'aio' in how:
                ev = (ctypes.c_int64 * 4)()
                assert libc.syscall(208, ctx, 1, 1, ev, None) == 1
            print(f'CELL order {how}, {where}: requests handed over while the first (4 MiB) is unanswered: {got} (MiB)',
                  flush=True)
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
