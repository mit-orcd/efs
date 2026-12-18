#!/usr/bin/env python3
"""K062 mounted cell (gated form of tests/live/bb_overlay_authority.py:102-115): bytes a peer's shrink discarded stay zero after a regrow.

POSIX terms. Mount B holds a file open O_RDONLY (300,000 bytes written by mount A, fsync'd). A truncate(65536). Then B:
fstat() -> size 65536 (a held descriptor's getattr sees the peer's truncate) and pread(4096 at 131072) -> 0 bytes (EOF).
A truncate(300000) (a regrow: the hole reads zeros). Then B: fstat() -> size 300000 and pread(4096 at 131072) -> exactly
4096 zero bytes. Linux on xfs (one file system) does exactly this; the K062 defect showed the old, discarded bytes at that
offset after the regrow (stale mapping freshness), and before it hid the shrink. A fresh third open also reads zeros there.
Each step is its own assertion with the actual length/hash printed; NOTRUN is exit 77 (never a pass).
"""
import hashlib, os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

N, KEEP, AT = 300000, 65536, 131072


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k062-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    problems, fd, a, b = [], None, None, None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        data = k.payload('k062', N)
        with (a.path / 'f').open('wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        fd = os.open(b.path / 'f', os.O_RDONLY)
        got = os.pread(fd, N, 0)
        if got != data:
            problems.append(f'setup: B reads {len(got)} bytes, not the image')
        os.truncate(a.path / 'f', KEEP)
        size = os.fstat(fd).st_size
        if size != KEEP:
            problems.append(f'after the shrink: fstat of the held descriptor says {size}, wanted {KEEP}')
        tail = os.pread(fd, 4096, AT)
        if tail != b'':
            problems.append(f'after the shrink: pread at {AT} returned {len(tail)} bytes {hashlib.sha256(tail).hexdigest()[:12]}, wanted EOF (0 bytes)')
        os.truncate(a.path / 'f', N)
        size = os.fstat(fd).st_size
        if size != N:
            problems.append(f'after the regrow: fstat says {size}, wanted {N}')
        tail = os.pread(fd, 4096, AT)
        if tail != bytes(4096):
            problems.append(f'after the regrow: pread at {AT} returned {len(tail)} bytes, sha {hashlib.sha256(tail).hexdigest()[:12]}, '
                            f'nonzero bytes {sum(1 for x in tail if x)}; wanted 4096 zero bytes (old data resurfaced)' if tail else
                            f'after the regrow: pread at {AT} returned EOF, wanted 4096 zero bytes')
        fresh = (b.path / 'f').read_bytes()
        if fresh != data[:KEEP] + bytes(N - KEEP):
            problems.append(f'a fresh open reads {len(fresh)} bytes that are not the kept prefix plus zeros')
        print(f'k062: problems {len(problems)}', flush=True)
    finally:
        if fd is not None:
            os.close(fd)
        for m in (b, a):
            if m is not None:
                m.close()
        c.stop_all()
    if problems:
        print('K062 shrink/regrow: FAIL', *problems, sep='\n  ')
        print('kept', work)
        return 1
    shutil.rmtree(work, ignore_errors=True)
    print('K062 shrink/regrow: PASS (EOF after the shrink, 4096 zeros after the regrow, on the held descriptor and a fresh open)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
