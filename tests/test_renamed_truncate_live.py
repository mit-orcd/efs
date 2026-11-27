#!/usr/bin/env python3
"""A rename on one mount must not let its next write undo another mount's truncate.

Three loopback daemons (tests/k33_daemons.py), mounts A and B. Mount A renames a file (once one that B wrote, once one
it wrote and closed itself), B truncates it from 8192 to 5000, A stats it and writes 1 byte at offset 0. A third case
is the other side: A renames with the descriptor open and nothing flushed, writes on and closes. A and B are then
unmounted and a fresh mount C reads size and content.
Before the fix the rename marked the file dirty with no data: A stat'ed 8192 after B's truncate and C read 8192 bytes,
zeros from 5000. Exit 0 on pass, 1 on a failed check; NOTRUN (exit 0) without FUSE."""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-rentrunc-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed, want = [], {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'mnta'), k.Mount(c, 2, 'mntb')
        (a.path / 'd').mkdir()
        for name, writer in (('other', b), ('own', a)):
            (writer.path / 'd' / (name + '.src')).write_bytes(b'x' * 8192)
            os.rename(a.path / 'd' / (name + '.src'), a.path / 'd' / name)
            os.truncate(b.path / 'd' / name, 5000)
            size = os.stat(a.path / 'd' / name).st_size
            if size != 5000:
                failed.append(f'{name}: A stats {size} after B truncated to 5000')
            fd = os.open(a.path / 'd' / name, os.O_WRONLY)
            os.pwrite(fd, b'W', 0)
            os.close(fd)
            want[name] = b'W' + b'x' * 4999
        fd = os.open(a.path / 'd' / 'open.src', os.O_CREAT | os.O_WRONLY, 0o644)
        os.write(fd, b'A' * 8192)
        os.rename(a.path / 'd' / 'open.src', a.path / 'd' / 'open')
        os.write(fd, b'Z' * 100)
        os.close(fd)
        want['open'] = b'A' * 8192 + b'Z' * 100
        a.close()
        b.close()
        fresh = k.Mount(c, 3, 'mntc')
        for name, data in want.items():
            path = fresh.path / 'd' / name
            got, size = path.read_bytes(), os.stat(path).st_size
            print(f'{name}: fresh mount reads size {size}, {len(got)} bytes, expected {len(data)}')
            if got != data or size != len(data):
                failed.append(f'{name}: fresh mount reads size {size}, {got.count(0)} zero bytes, expected {len(data)}')
    finally:
        c.stop_all()
    for line in failed:
        print('FAIL:', line)
    if failed:
        print('work directory retained:', work)
        return 1
    import shutil
    shutil.rmtree(work)
    print('renamed-truncate PASS: B\'s truncate stands after A\'s write, unflushed data survives the rename')
    return 0


if __name__ == '__main__':
    sys.exit(main())
