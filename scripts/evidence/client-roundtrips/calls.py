#!/usr/bin/env python3
"""Per-call times of the two cases of docs/status/2026-12/client-roundtrips-20261225.md.

usage: calls.py create|createsync|fsync DIR [N]     (DIR: a fresh directory on the mount under test)
create: N times open(O_CREAT|O_EXCL), pwrite 4 KiB, close.
createsync: the same with fsync before close.
fsync:  one file of one 4 KiB block, written and synced, then N times pwrite 4 KiB + fsync. The first
        WARM rounds are left out: a newly opened file writes through until its third data call.
Prints median and 90th percentile in ms for each call.
"""
import os, sys, time

WARM = 5

def timed(out, name, fn, *args):
    t = time.monotonic()
    r = fn(*args)
    out.setdefault(name, []).append((time.monotonic() - t) * 1000)
    return r

def main():
    case, d = sys.argv[1], sys.argv[2]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
    buf, out = os.urandom(4096), {}
    if case in ('create', 'createsync'):
        for i in range(n):
            path = os.path.join(d, 'f%06d' % i)
            fd = timed(out, 'open', os.open, path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            assert timed(out, 'pwrite', os.pwrite, fd, buf, 0) == 4096
            if case == 'createsync':
                timed(out, 'fsync', os.fsync, fd)
            timed(out, 'close', os.close, fd)
    elif case == 'fsync':
        path = os.path.join(d, 'one')
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        assert os.pwrite(fd, buf, 0) == 4096
        os.fsync(fd)
        os.close(fd)
        fd = os.open(path, os.O_WRONLY)
        for i in range(n + WARM):
            o = out if i >= WARM else {}
            assert timed(o, 'pwrite', os.pwrite, fd, buf, 0) == 4096
            timed(o, 'fsync', os.fsync, fd)
        os.close(fd)
    else:
        sys.exit(__doc__)
    for name, v in out.items():
        v.sort()
        print('%s %s n=%d median_ms=%.3f p90_ms=%.3f' % (case, name, len(v), v[len(v) // 2], v[len(v) * 9 // 10]))

main()
