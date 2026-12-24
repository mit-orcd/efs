#!/usr/bin/env python3
"""K527/L16: mount A writes and neither fsync()s nor close()s; after 5 s mount B stat()s and read()s the file.

Usage: peer_read.py CLIENT SEED OUT. Both mounts are on this host. No subprocess is started while A holds a file open:
closing an inherited descriptor would flush A. The member's REPORT pause file, with no .held file, holds nothing: it is
gone once a REPORT with a chunk record of the file has reached the member."""
import ctypes, mmap, os, subprocess, sys, time
from pathlib import Path

exe, seed, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
MIB = 1 << 20


def mount(tag):
    name = f'peer-{tag}-{os.getpid()}'
    mnt = Path('/tmp/efs/mounts') / name
    mnt.mkdir(parents=True)
    p = subprocess.Popen([exe, seed, str(mnt), '-f'], stdin=subprocess.DEVNULL, stdout=open(out / f'{name}.log', 'ab'),
                         stderr=subprocess.STDOUT)
    for _ in range(300):
        if os.path.ismount(mnt):
            return mnt, p
        time.sleep(0.1)
    raise SystemExit('mount failed: ' + name)


def buf(byte, aligned):
    if aligned:
        m = mmap.mmap(-1, MIB)
        m[:] = byte * MIB
        return m
    return byte * MIB  # a bytes object: its data is not page-aligned


def misalign(b):
    return None if isinstance(b, mmap.mmap) else ctypes.cast(ctypes.c_char_p(b), ctypes.c_void_p).value % 4096


def look(path, want_len):
    t = time.time()
    try:
        fd = os.open(path, os.O_RDONLY)
        size = os.fstat(fd).st_size
        data = b''
        while len(data) < want_len:
            part = os.read(fd, want_len - len(data))
            if not part:
                break
            data += part
        os.close(fd)
    except OSError as e:
        return f'errno={e.errno} after {time.time() - t:.1f}s'
    chunks = ''.join('N' if set(c) == {ord('N')} else 'o' if set(c) == {ord('o')} else '0' if set(c) == {0} else 'm'
                     for c in (data[i:i + 131072] for i in range(0, len(data), 131072)))
    return f'size={size} read={len(data)} chunks={chunks} in {time.time() - t:.1f}s'


a, pa = mount('a')
b, pb = mount('b')
try:
    for case, aligned in (('overwrite', False), ('overwrite', True), ('append', False), ('o_append', False),
                          ('new', False), ('new', True)):
        name = f'{case}-{int(aligned)}-{os.getpid()}'
        path = a / name
        if case != 'new':
            fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
            os.write(fd, buf(b'o', True))
            os.fsync(fd)
            os.close(fd)
            time.sleep(1)
        flags = os.O_WRONLY | (os.O_CREAT if case == 'new' else 0) | (os.O_APPEND if case == 'o_append' else 0)
        fd = os.open(path, flags, 0o600)
        gate = out / f'pause.{os.fstat(fd).st_ino}'
        gate.write_text('')
        data = buf(b'N', aligned)
        off = MIB if case in ('append', 'o_append') else 0
        n = os.write(fd, data) if case == 'o_append' else os.pwrite(fd, data, off)
        assert n == MIB, n
        time.sleep(5)
        sent = gate.name not in os.listdir(out)
        total = off + MIB
        first = look(b / name, total)
        after = gate.name not in os.listdir(out)
        print(f'{case} {"aligned" if aligned else "unaligned"} buffer_mod_4096={misalign(data)} report_before_read={sent}'
              f' report_after_read={after}\n  B at 5 s: {first}', flush=True)
        time.sleep(30)
        print(f'  B at 35 s: {look(b / name, total)}', flush=True)
        os.close(fd)
        time.sleep(2)
        print(f'  B after close: {look(b / name, total)}', flush=True)
        gate.unlink(missing_ok=True)
finally:
    for mnt, p in ((b, pb), (a, pa)):
        subprocess.run(['fusermount3', '-u', str(mnt)], timeout=600)
        print('client exit', p.wait(600))
