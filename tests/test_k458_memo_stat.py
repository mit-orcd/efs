#!/usr/bin/env python3
"""K458 mounted cell: after a change made on mount A has returned, what does stat() on mount B still show from before it?
Each round B looks the object up (priming the 50 ms lookup memo of efs-fuse), A changes it, B asks. The same user
on both mounts. A red is any old answer. Control: the same cell with LOOKUP_MEMO_US 0 in
src/client/efs_fuse/getattr.c (rebuild efs-fuse) must report no old answer. chown() of the owner runs only as root
(NOTRUN otherwise); the group needs root or a second group. Env: K458_ROUNDS (100)."""
import collections
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROUNDS = int(os.environ.get('K458_ROUNDS', '100'))


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k458-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    old_total = 0
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        a, b = k.Mount(c, 1, 'mnt-a'), k.Mount(c, 2, 'mnt-b')
        da, db = a.path / 'd', b.path / 'd'
        da.mkdir()
        (da / 'f').write_bytes(b'x')
        root = os.geteuid() == 0
        groups = [1234] if root else sorted(set(os.getgroups()) - {os.getgid()})
        n = [0]

        def fresh_name():
            n[0] += 1
            return 'n%d' % n[0]

        def append_fsync():
            fd = os.open(da / 'f', os.O_WRONLY | os.O_APPEND)
            try:
                os.write(fd, b'y')
                os.fsync(fd)
            finally:
                os.close(fd)

        def flip(path, i):
            os.chmod(path, 0o750 if i % 2 else 0o755)

        def times(path, i):
            os.utime(path, (1000 + i, 1000 + i))

        def path_stat(t):
            return os.stat(db / t if t else db)

        def opath_fstat(t):
            fd = os.open(db / t if t else db, os.O_PATH)
            try:
                return os.fstat(fd)
            finally:
                os.close(fd)

        # (label, target under d, change on A, attribute of the answer)
        rows = [
            ('chmod(dir) mode', '', lambda i: flip(da, i), 'st_mode'),
            ('chmod(file) mode', 'f', lambda i: flip(da / 'f', i), 'st_mode'),
            ('truncate(file) size', 'f', lambda i: os.truncate(da / 'f', 10 + i), 'st_size'),
            ('write+fsync(file) size', 'f', lambda i: append_fsync(), 'st_size'),
            ('write+fsync(file) mtime', 'f', lambda i: append_fsync(), 'st_mtime_ns'),
            ('utimensat(dir) mtime', '', lambda i: times(da, i), 'st_mtime_ns'),
            ('utimensat(file) mtime', 'f', lambda i: times(da / 'f', i), 'st_mtime_ns'),
            ('link(file) nlink', 'f', lambda i: os.link(da / 'f', da / fresh_name()), 'st_nlink'),
            ('mkdir in dir nlink', '', lambda i: os.mkdir(da / fresh_name()), 'st_nlink'),
        ]
        if groups:
            rows += [('chown(dir) gid', '', lambda i: os.chown(da, -1, groups[0] if i % 2 else os.getgid()), 'st_gid'),
                     ('chown(file) gid', 'f', lambda i: os.chown(da / 'f', -1, groups[0] if i % 2 else os.getgid()), 'st_gid')]
        else:
            print('K458 chown gid: NOTRUN (the user has one group)')
        if root:
            rows += [('chown(dir) uid', '', lambda i: os.chown(da, 1234 if i % 2 else 0, -1), 'st_uid'),
                     ('chown(file) uid', 'f', lambda i: os.chown(da / 'f', 1234 if i % 2 else 0, -1), 'st_uid')]
        else:
            print('K458 chown uid: NOTRUN (needs root)')
        askers = [('stat(path)', path_stat)]
        if hasattr(os, 'O_PATH'):
            askers.append(('open(O_PATH)+fstat', opath_fstat))
        # A descriptor opened before the lookup: fstat() sends GETATTR with no LOOKUP before it.
        held = {}

        def held_fstat(t):
            return os.fstat(held[t])

        for t in ('', 'f'):
            held[t] = os.open(db / t if t else db, os.O_RDONLY)
        askers.append(('fstat(held fd)', held_fstat))
        for aname, ask in askers:
            for label, target, change, attr in rows:
                got = collections.Counter()
                for i in range(1, ROUNDS + 1):
                    # d/f looks up d and then f: d's row is left unused in the memo.
                    os.stat(db / 'f')
                    change(i)
                    seen = getattr(ask(target), attr)
                    now = getattr(os.stat(da / target if target else da), attr)
                    got['old' if seen != now else 'new'] += 1
                old_total += got['old']
                print('K458 %-20s %-26s old %d of %d' % (aname, label, got['old'], ROUNDS), flush=True)
        for fd in held.values():
            os.close(fd)
    finally:
        c.stop_all()
    assert not old_total, 'K458: %d old answers' % old_total
    print('K458 PASS')


if __name__ == '__main__':
    main()
