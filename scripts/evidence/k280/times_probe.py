#!/usr/bin/env python3
"""K280: do a same-size ftruncate(fd) and truncate(path) change st_mtime/st_ctime? Usage: times_probe.py DIR
Prints the file system of DIR and, per call, whether mtime and ctime advanced (one file, 1 s apart so a tick shows)."""
import os, subprocess, sys, time

d = sys.argv[1]
print(subprocess.run(['stat', '-f', '-c', 'fs=%T', d], capture_output=True, text=True).stdout.strip())
p = os.path.join(d, 'k280-times-%d' % os.getpid())
fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
try:
    os.pwrite(fd, b'x' * 4096, 0)
    os.fsync(fd)
    for name, call in (('ftruncate(fd, same)', lambda: os.ftruncate(fd, 4096)), ('truncate(path, same)', lambda: os.truncate(p, 4096))):
        a = os.fstat(fd)
        time.sleep(1.1)
        call()
        b = os.fstat(fd)
        print('%s: mtime %s ctime %s' % (name, 'advanced' if b.st_mtime_ns > a.st_mtime_ns else 'same',
                                          'advanced' if b.st_ctime_ns > a.st_ctime_ns else 'same'))
finally:
    os.close(fd)
    os.unlink(p)
