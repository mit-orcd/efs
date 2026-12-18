#!/usr/bin/env python3
"""K135 guard (wired): a refused full-chunk PUT keeps the write dirty; the next flush stores it and REPORTs it end to end.

Three loopback members (tests/k33_daemons.py), mounts A (writer) and B (peer). Every member refuses fragment PUTs while the
file named by EFS_FAULT_DEST_FILE says 'refuse put' (src/server/dest_fault.h). The writer makes one whole chunk (128 KiB at
offset 0) of 'o' bytes, then:
  1. refused: pwrite() of 128 KiB of 'P' at offset 0 returns the full count (a write is acknowledged into the cache);
     fsync() must NOT return 0 while the PUT is refused (a 0 here is the false 0); the writer's own pread() reads 'P'.
  2. allowed: the file is removed; fsync() must now return 0 (the dirty chunk was retried and its REPORT published).
  3. the peer B reads 'P' x 128 KiB exactly, and a reopened A reads it exactly.
POSIX terms: pwrite(2) returned the count, so the bytes are owed to the file until a later fsync(2) returns 0; a fsync(2)
returning 0 must mean every byte of earlier write(2)s is stored and reported (K135 invariant). Exit 0 pass, 1 fail,
77 NOTRUN (no FUSE). Requires an EFS_FAULTS=1 client (EFS_FAULT_DEST_FILE is a server hook; the writer's mount is plain)."""
import errno, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

CS = 128 * 1024
NEW = b'P' * CS
OLD = b'o' * CS


def call(fn, *args):
    try:
        return fn(*args), 'OK'
    except OSError as e:
        return None, errno.errorcode.get(e.errno, str(e.errno))


def main():
    if not k.fuse_ok():
        print('K135 refused full PUT: NOTRUN (no FUSE): not a pass'); return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k135-', dir=os.environ.get('TMPDIR')))
    dest = work / 'dest'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env.update(EFS_FAULT_DEST_FILE=str(dest), EFS_FAULT_PACK_MIN_AGE_MS='600000')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    mounts, bad = [], []
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        a = k.Mount(c, 1, 'a'); mounts.append(a)
        b = k.Mount(c, 2, 'b'); mounts.append(b)
        name = 'f.dat'
        (a.path / name).write_bytes(OLD)
        fd = os.open(a.path / name, os.O_RDWR)
        dest.write_text('refuse put\n')
        n, e = call(os.pwrite, fd, NEW, 0)
        print(f'refused: pwrite={n if e == "OK" else e} ({CS} bytes)', flush=True)
        if n != CS:
            bad.append(f'pwrite returned {e}')
        own = call(os.pread, fd, CS, 0)[0]
        if own != NEW:
            bad.append('writer does not read its acknowledged bytes')
        _, fe = call(os.fsync, fd)
        print(f'refused: fsync={fe}', flush=True)
        if fe == 'OK':
            bad.append('fsync returned 0 while the PUT was refused (false 0)')
        dest.unlink()
        _, fe2 = call(os.fsync, fd)
        print(f'allowed: fsync={fe2}', flush=True)
        if fe2 != 'OK':
            bad.append(f'fsync after the refusal was lifted returned {fe2}')
        peer = call(lambda: (b.path / name).read_bytes())[0]
        print(f'peer read: {len(peer or b"")} bytes, exact={peer == NEW}', flush=True)
        if peer != NEW:
            bad.append('peer does not read the acknowledged bytes')
        os.close(fd)
        again = call(lambda: (a.path / name).read_bytes())[0]
        if again != NEW:
            bad.append('reopened writer does not read the bytes')
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
    if bad:
        print('K135 refused full PUT: FAIL: ' + '; '.join(bad), flush=True)
        return 1
    print('K135 refused full PUT: PASS', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
