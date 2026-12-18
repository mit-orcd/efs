#!/usr/bin/env python3
"""K174 mounted cell: after mount A renames a clean file, mount B's SHORTER REWRITE and B's BACKWARD MTIME are what A sees.

POSIX terms. Calls: rename() on A; on B open(O_TRUNC)+write+close (arm 1) or utimensat(earlier explicit mtime) (arm 2);
then on A stat()/fstat() (also through a read-only descriptor A already held), pwrite(1 byte at 0) and close(); a fresh
third mount C reads. Linux on xfs (one file system): stat() after B's close returns B's new size and mtime at once; A's
one-byte pwrite returns 1 and close() returns 0; C reads exactly B's image with byte 0 replaced and B's size. Failure
before the K174 fix: the rename marked the file dirty with no data, so A's next write or flush put its old size or old
mtime back over B's change (A stat'ed the old size, C read zeros past the short image).
One renamed clean file per arm, each arm's source written by the other mount in turn. Exits strict: any errno, count or
byte mismatch fails; NOTRUN exits 77. The cache of A may take the attribute from the server only at its next call, so
the first stat after B's close is the one judged (no polling, no duration).
"""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

OLD_MTIME = 946684800 * 10**9 + 123456789   # 2000-01-01, earlier than any file the run makes


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k174-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed, want, arms = [], {}, 0
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'mnta'), k.Mount(c, 2, 'mntb')
        (a.path / 'd').mkdir()
        for name, writer in (('short-other', b), ('short-own', a), ('time-other', b), ('time-own', a)):
            (writer.path / 'd' / (name + '.src')).write_bytes(b'x' * 8192)
            os.sync()
            os.rename(a.path / 'd' / (name + '.src'), a.path / 'd' / name)
            held = os.open(a.path / 'd' / name, os.O_RDONLY)   # A's read-only descriptor, open across B's change
            try:
                if name.startswith('short'):
                    (b.path / 'd' / name).write_bytes(b'S' * 3000)          # open(O_TRUNC), write, close
                    arms += 1
                    first, via = os.stat(a.path / 'd' / name).st_size, os.fstat(held).st_size
                    for what, got in (('stat', first), ('fstat of a held descriptor', via)):
                        if got != 3000:
                            failed.append(f'{name}: A {what} after B rewrote it to 3000 bytes: {got}')
                    want[name] = b'W' + b'S' * 2999
                else:
                    os.utime(b.path / 'd' / name, ns=(OLD_MTIME, OLD_MTIME))
                    arms += 1
                    first, via = os.stat(a.path / 'd' / name).st_mtime_ns, os.fstat(held).st_mtime_ns
                    for what, got in (('stat', first), ('fstat of a held descriptor', via)):
                        if got != OLD_MTIME:
                            failed.append(f'{name}: A {what} mtime after B set it back: {got}, wanted {OLD_MTIME}')
                    want[name] = b'W' + b'x' * 8191
            finally:
                os.close(held)
            fd = os.open(a.path / 'd' / name, os.O_WRONLY)
            n = os.pwrite(fd, b'W', 0)
            if n != 1:
                failed.append(f'{name}: A pwrite returned {n}')
            os.close(fd)
        a.close()
        b.close()
        fresh = k.Mount(c, 3, 'mntc')
        for name, data in want.items():
            path = fresh.path / 'd' / name
            got, st = path.read_bytes(), os.stat(path)
            print(f'{name}: fresh mount reads size {st.st_size}, {len(got)} bytes, expected {len(data)}')
            if got != data or st.st_size != len(data):
                failed.append(f'{name}: fresh mount reads size {st.st_size}, {got.count(0)} zero bytes, expected {len(data)}')
            if name.startswith('time') and st.st_mtime_ns < OLD_MTIME:
                failed.append(f'{name}: fresh mount mtime {st.st_mtime_ns} before the set time')
    finally:
        c.stop_all()
    if arms != 4 and not failed:
        failed.append(f'only {arms} of 4 arms completed')
    for line in failed:
        print('FAIL:', line)
    if failed:
        print('work directory retained:', work)
        return 1
    shutil.rmtree(work)
    print('K174 renamed rewrite PASS: B\'s shorter image and earlier mtime stand after A\'s rename and write')
    return 0


if __name__ == '__main__':
    sys.exit(main())
