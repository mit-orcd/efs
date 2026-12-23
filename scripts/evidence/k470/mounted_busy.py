#!/usr/bin/env python3
"""K470 on a mount: while the members answer BUSY to the open lease (busy_patch.py), open() of an existing file and
open(O_CREAT|O_EXCL) each return EIO with one line, and the created file exists. By hand, in a tree with the patch,
after `make all tests/faults/efsd`: EFS_STORE_ROOT=<run dir> TMPDIR=<local dir> python3 <this file>."""
import errno, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k

work = Path(tempfile.mkdtemp(prefix='efs-k470m-', dir=os.environ['TMPDIR']))
flag = work / 'busy'
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', K470_BUSY=str(flag))
c = k.Cluster(work, 'c', (1, 2, 3), env)
bad = 0


def call(what, path, flags):
    t = time.monotonic()
    try:
        os.close(os.open(path, flags, 0o644))
        got = 'OK'
    except OSError as e:
        got = errno.errorcode[e.errno]
    print(f'{what}: {got} after {time.monotonic() - t:.2f} s', flush=True)
    return got


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    a, b = k.Mount(c, 1, 'mntA'), k.Mount(c, 2, 'mntB')
    (a.path / 'old').write_bytes(b'x' * 4096)
    os.stat(b.path / 'old')
    flag.write_text('')
    bad += call('open() of an existing file', b.path / 'old', os.O_RDONLY) != 'EIO'
    bad += call('open(O_CREAT|O_EXCL)', b.path / 'new', os.O_CREAT | os.O_EXCL | os.O_WRONLY) != 'EIO'
    flag.unlink()
    log = b.logp.read_text(errors='replace').splitlines()
    plain = [x for x in log if x.startswith('open ino=')]
    create = [x for x in log if x.startswith('create-eio stage=open-acquire')]
    print('lines:', len(plain), 'plain,', len(create), 'create')
    for x in plain + create:
        print(' ', x)
    bad += len(plain) != 1 or len(create) != 1
    bad += call('after: open() of the old file', b.path / 'old', os.O_RDONLY) != 'OK'
    bad += call('after: open() of the created file', a.path / 'new', os.O_RDONLY) != 'OK'
    bad += call('after: open(O_CREAT|O_EXCL) again', b.path / 'new', os.O_CREAT | os.O_EXCL | os.O_WRONLY) != 'EEXIST'
finally:
    c.stop_all()
print('K470 mounted:', 'FAIL' if bad else 'PASS', flush=True)
sys.exit(1 if bad else 0)
