#!/usr/bin/env python3
"""Hold one pinned run lock through exec of the unmodified scanner.

Caller bounds THIS process to 15 seconds, including lock admission. exec keeps
the PID and inherited lock descriptor: timeout kill/reap releases exclusion
only when the scanner is dead. A lock timeout is not RETRY_MISSING.
"""
import fcntl
import os
import stat
import sys

def main():
    path, dev, ino, scanner, *roots = sys.argv[1:]
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    st = os.fstat(fd)
    assert stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid()
    assert st.st_nlink == 1 and stat.S_IMODE(st.st_mode) == 0o600
    assert (st.st_dev, st.st_ino) == (int(dev), int(ino))
    fcntl.flock(fd, fcntl.LOCK_EX)
    now = os.stat(path, follow_symlinks=False)
    assert (now.st_dev, now.st_ino) == (st.st_dev, st.st_ino)
    os.set_inheritable(fd, True)
    os.execv(sys.executable, [sys.executable, scanner] + roots)

if __name__ == '__main__':
    main()
