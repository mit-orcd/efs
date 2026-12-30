#!/usr/bin/env python3
"""K522 on a mount: rewinddir() on an open directory shows it as it is now, without the removed names and with a new one.
Three members and one mount (k33_daemons, Linux with FUSE; 77 without). By hand: EFS_STORE_ROOT=<run> TMPDIR=<run>
python3 tests/test_k522_rewind_mounted.py"""
import ctypes, os, sys, tempfile
from pathlib import Path

import k33_daemons as k


class Dirent(ctypes.Structure):
    _fields_ = [('ino', ctypes.c_uint64), ('off', ctypes.c_int64), ('reclen', ctypes.c_uint16), ('type', ctypes.c_uint8),
                ('name', ctypes.c_char * 256)]


libc = ctypes.CDLL(None, use_errno=True)
libc.opendir.restype, libc.readdir.restype = ctypes.c_void_p, ctypes.POINTER(Dirent)
for f in (libc.readdir, libc.rewinddir, libc.closedir):
    f.argtypes = [ctypes.c_void_p]


def names(d):
    got = []
    while True:
        e = libc.readdir(d)
        if not e:
            return sorted(n for n in got if n not in ('.', '..'))
        got.append(e.contents.name.decode())


def main():
    if not k.fuse_ok():
        print('NOTRUN: no FUSE')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k522-'))
    c = k.Cluster(work, 'c', (1, 2, 3), dict(os.environ))
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        c.wait_members((1, 2, 3), 3)
        m = k.Mount(c, 1, 'a', env=dict(os.environ))
        top = m.path / 'd'
        top.mkdir()
        first = [f'f{i:03}' for i in range(600)]
        for n in first:
            (top / n).touch()
        d = libc.opendir(str(top).encode())
        assert d and names(d) == first
        for n in first:
            (top / n).unlink()
        (top / 'new').touch()
        libc.rewinddir(d)
        got = names(d)
        libc.closedir(d)
        print('PASS' if got == ['new'] else f'FAIL: {len(got)} names after rewinddir(), e.g. {got[:3]}')
        return 0 if got == ['new'] else 1
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
