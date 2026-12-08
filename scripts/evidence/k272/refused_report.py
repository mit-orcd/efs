#!/usr/bin/env python3
"""The defect found beside K272, not fixed by it: a REPORT is refused after an unpublished O_APPEND write().

One mount: write() on O_APPEND descriptor B, then an extending pwrite() through A, then fsync(A) (`fsync-*`) or a
second write() on B (`again-*`). Prints each call's errno, the bytes read afterwards and the time taken. A failing
case takes about 2 minutes. Run from a tree with `make EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd`; argument:
that tree (default: the current directory). TMPDIR holds the cluster.
"""
import errno, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve() / 'tests'))
import test_k272_append_second_fd as t

SHAPES = {'two-chunks': (100, 2 * t.CS), 'one-chunk': (100, 1000), 'far': (4 * t.CS, 1000)}


def case(then, shape):
    at, n = SHAPES[shape]

    def run(path):
        a = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        b = os.open(path, os.O_WRONLY | os.O_APPEND)
        start, said = time.monotonic(), 'calls ok'
        want = t.data(100) + bytes(at - 100) + t.data(n, at)
        try:
            os.write(b, t.data(100))
            os.pwrite(a, t.data(n, at), at)
            if then == 'again':
                os.write(b, t.TAIL)
                want += t.TAIL
            os.fsync(a)
        except OSError as e:
            said = errno.errorcode[e.errno]
        for fd in (a, b):
            try:
                os.close(fd)
            except OSError as e:
                said += ' close:' + errno.errorcode[e.errno]
        try:
            read = t.say(want, path.read_bytes()) or 'bytes right'
        except OSError as e:
            read = 'read: ' + errno.errorcode[e.errno]
        print(f'RESULT {then}-{shape}: {said}; {read}; {time.monotonic() - start:.1f} s', flush=True)
    run.__name__ = f'{then}-{shape}'
    return run


CASES = [case(then, shape) for then in ('fsync', 'again') for shape in SHAPES]
t.run = lambda path, c, look: (None, (not look and c(path)) or [])
t.CASES = CASES
sys.argv = sys.argv[:1]
sys.exit(t.main())
