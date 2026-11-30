#!/usr/bin/env python3
"""virt_open.py: what open() answers on the .efs virtual files with and without O_TRUNC, on one private mount.

Three members, one mount, TCP. A command script (.efs/stats) and a stats query file (.efs/.query/v3...). Prints one
line per path and flag set: 'ok' with the bytes a read() of the descriptor returns, or the errno name. Run from the root
of a built tree.
"""
import errno, os, sys, tempfile, time
from pathlib import Path

sys.path[:0] = [str(Path.cwd() / 'tests'), str(Path.cwd() / 'tests/live')]
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402
from query_rpc import query_name  # noqa: E402

assert fuse_ok(), 'NOTRUN: FUSE unavailable'
work = Path(tempfile.mkdtemp(prefix='efs-k207-virt-', dir=os.environ.get('TMPDIR'))).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k207virt', [1, 2, 3], env)


def answer(path, flags):
    try:
        fd = os.open(path, flags)
    except OSError as e:
        return errno.errorcode[e.errno]
    try:
        if flags & os.O_ACCMODE == os.O_WRONLY:
            return 'ok'
        return 'ok, %s' % ('some bytes' if os.read(fd, 1 << 20) else 'no bytes')
    finally:
        os.close(fd)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    m = Mount(c, 1, 'w', env=env)
    (m.path / 'd').mkdir()
    nonce = 0
    for what in ('command script', 'stats query'):
        for flags in ('O_RDONLY', 'O_RDONLY|O_TRUNC', 'O_WRONLY|O_TRUNC'):
            bits = 0
            for f in flags.split('|'):
                bits |= getattr(os, f)
            end = time.monotonic() + 30
            while True:
                nonce += 1  # a query name is one page: a new one per open
                path = m.path / '.efs/stats' if what == 'command script' else \
                    m.path / 'd/.efs/.query' / query_name('stats', nonce=nonce)
                got = answer(path, bits)
                if got != 'ENODATA' or time.monotonic() >= end:  # ENODATA: not in the query index yet
                    break
                time.sleep(1)
            print('K207 virtual %s %s: %s' % (what, flags, got), flush=True)
finally:
    c.stop_all()
