#!/usr/bin/env python3
"""K329 host load: CPUPROCS busy processes and WRITERS processes that each rewrite a 256 MiB file in DIR with
fdatasync() after every 1 MiB. Runs until killed; its children die with it (SIGTERM or SIGINT to the parent).
Usage: load.py DIR CPUPROCS WRITERS"""
import multiprocessing, os, signal, sys


def spin():
    while True:
        pass


def write(path):
    block = os.urandom(1 << 20)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    while True:
        for i in range(256):
            os.pwrite(fd, block, i << 20)
            os.fdatasync(fd)


if __name__ == '__main__':
    where, cpus, writers = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    fork = multiprocessing.get_context('fork')
    files = [os.path.join(where, 'load%d' % i) for i in range(writers)]
    kids = [fork.Process(target=spin, daemon=True) for _ in range(cpus)]
    kids += [fork.Process(target=write, args=(f,), daemon=True) for f in files]
    for p in kids:
        p.start()
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    try:
        signal.pause()
    finally:
        for p in kids:
            p.kill()
        for f in files:
            if os.path.exists(f):
                os.unlink(f)
