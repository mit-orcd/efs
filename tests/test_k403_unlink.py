#!/usr/bin/env python3
"""K403 unlink cells: an open descriptor keeps its unflushed bytes across unlink (docs/using/alpha-1.0-posix.md:81).

same: one mount. fd writes 128 KiB (unflushed), the name is unlinked, fd writes 128 KiB more, fsync(fd), then fd
reads both halves back. close(fd) must not raise.
cross: mount A holds fd with 128 KiB unflushed; mount B unlinks the name; fd (on A) writes 128 KiB more, fsync(fd),
then fd reads both halves back.

Expected (Linux/XFS and the page): fsync returns 0 and fd reads back everything written before and after the unlink.
Each call's return is printed. An EIO in the cross case is a limit to report, not to fix here.

Usage: test_k403_unlink.py [same|cross]   (default same). Exit 0 = PASS, 1 = FAIL, 3 = NOTRUN.
"""
import os, sys, tempfile
from pathlib import Path
import k33_daemons
k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
from k33_daemons import Cluster, Mount, fuse_ok, payload

MODE = sys.argv[1] if len(sys.argv) > 1 else 'same'
if not fuse_ok():
    print('K403 unlink: NOTRUN (FUSE unavailable)')
    raise SystemExit(3)
CHUNK = 131072
work = Path(tempfile.mkdtemp(prefix='efs-k403-ul-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_FAULT_PACK_MIN_AGE_MS='600000')
c = Cluster(work, 'ul', [1, 2, 3], env)


def call(label, fn):
    try:
        r = fn()
        print(f'K403 unlink [{MODE}]: {label} -> {r!r}', flush=True)
        return r, 0
    except OSError as e:
        print(f'K403 unlink [{MODE}]: {label} -> errno={e.errno} ({e.strerror})', flush=True)
        return None, e.errno


result = 'FAIL'
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'mnt-a')
    b = Mount(c, 1, 'mnt-b')
    p1, p2 = payload('ul-first', CHUNK), payload('ul-second', CHUNK)
    name = 'u'
    if MODE == 'same':
        fd = os.open(a.path / name, os.O_CREAT | os.O_RDWR, 0o644)
        call('write before unlink', lambda: os.pwrite(fd, p1, 0))
        call('unlink (same mount)', lambda: os.unlink(a.path / name))
        call('write after unlink', lambda: os.pwrite(fd, p2, CHUNK))
        ret, err = call('fsync after unlink', lambda: os.fsync(fd))
    else:
        fd = os.open(a.path / name, os.O_CREAT | os.O_RDWR, 0o644)
        call('write before unlink (mount A, unflushed)', lambda: os.pwrite(fd, p1, 0))
        call('unlink (mount B)', lambda: os.unlink(b.path / name))
        call('write after unlink (mount A fd)', lambda: os.pwrite(fd, p2, CHUNK))
        ret, err = call('fsync after unlink (mount A fd)', lambda: os.fsync(fd))
    got, gerr = call('pread both halves via fd', lambda: os.pread(fd, 2 * CHUNK, 0))
    st, _ = call('fstat size via fd', lambda: os.fstat(fd).st_size)
    cl, cerr = call('close fd', lambda: os.close(fd))
    if err == 0 and got == p1 + p2:
        print(f'K403 unlink [{MODE}]: PASS (fsync 0, fd reads back everything written before and after the unlink)',
              flush=True)
        result = 'PASS'
    elif err != 0:
        print(f'K403 unlink [{MODE}]: FAIL (fsync errno={err}); report, do not fix here', flush=True)
    else:
        print(f'K403 unlink [{MODE}]: FAIL (fsync 0 but fd bytes differ: len={len(got) if got else None} '
              f'intact={got == p1 + p2})', flush=True)
finally:
    c.stop_all()
print(f'K403 unlink [{MODE}]: {result}', flush=True)
raise SystemExit(0 if result == 'PASS' else 1)
