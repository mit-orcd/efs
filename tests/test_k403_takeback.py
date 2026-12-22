#!/usr/bin/env python3
"""K403 take-back cell: a failed write() on one descriptor must not take the accepted bytes of another.

Two descriptors on one mount write chunk 0 of one file. fd1's write() returns success (128 KiB). fd2's write()
into the same chunk meets a full member (node 3 at its 4 MiB quota) and returns an error. Then fd1 fsync()s and
reads back, on this mount and on a second mount, and st_size is read through fd1.

Expected (POSIX, and the page's contract): fd1's fsync() returns EIO (the bytes fd1 wrote were not stored, or
another write() on the same chunk failed) or fd1's bytes read back intact. fsync() returning 0 while the bytes
of fd1's successful write() are gone is the finding (K403 take-back).

Control: the same sequence with fd2's write() succeeding (no fill, the quota is not reached).

Usage: test_k403_takeback.py [shared|fill|control]   (default shared)
Skipped (NOTRUN) without FUSE. Exit 0 = PASS, 1 = FAIL (red), 3 = NOTRUN.
"""
import errno, os, re, sys, tempfile
from pathlib import Path
import k33_daemons
k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
from k33_daemons import Cluster, Mount, fuse_ok, mgmt, payload

MODE = sys.argv[1] if len(sys.argv) > 1 else 'shared'
if not fuse_ok():
    print('K403 take-back: NOTRUN (FUSE unavailable)')
    raise SystemExit(3)
QUOTA = 4 << 20
FRAGMENT = 65536
CHUNK = 131072
work = Path(tempfile.mkdtemp(prefix='efs-k403-tb-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_FAULT_PACK_MIN_AGE_MS='600000')
env['EFS_FAULT_FULL_WAIT_MS'] = '1000'
c = Cluster(work, 'tb', [1, 2, 3], env)


def used():
    rc, text = mgmt(env, 'gc-status', c.ep(3))
    m = re.search(r'\bdata_usage_bytes=(\d+)', text)
    assert rc == 0 and m, text
    return int(m[1])


def errno_of(fn):
    try:
        return fn(), 0
    except OSError as e:
        return None, e.errno


result = 'FAIL'
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1, quota=str(QUOTA >> 20) + 'M')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'mnt-a')
    b = Mount(c, 1, 'mnt-b')
    name = 'tb'
    # Shared mode: a second mount holds the file open, so writes on mount A publish before they return (no
    # exclusive delegation). Without it, a write() only stages and the error reaches fsync().
    holder = None
    if MODE in ('shared', 'control'):
        holder = os.open(b.path / name, os.O_CREAT | os.O_RDWR, 0o644)
    fd1 = os.open(a.path / name, os.O_CREAT | os.O_RDWR, 0o644)
    fd2 = os.open(a.path / name, os.O_RDWR)
    one, two = payload('tb-one', CHUNK), payload('tb-two', CHUNK)
    w1, e1 = errno_of(lambda: os.pwrite(fd1, one, 0))
    print(f'K403 take-back: fd1 pwrite(0,128K) -> {w1} errno={e1}', flush=True)
    if MODE in ('fill', 'shared'):
        now, fills = used(), 0
        while QUOTA - now >= FRAGMENT:
            fd = os.open(a.path / f'fill-{fills}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.write(fd, payload(f'fill-{fills}', 2 * FRAGMENT))
            os.fsync(fd)
            os.close(fd)
            fills += 1
            now = used()
            assert fills < 80, 'quota never filled'
        print(f'K403 take-back: filled node 3 in {fills} files, ledger {now} of {QUOTA}', flush=True)
    w2, e2 = errno_of(lambda: os.pwrite(fd2, two, 0))
    print(f'K403 take-back: fd2 pwrite(0,128K) -> {w2} errno={e2}', flush=True)
    f1, ef1 = errno_of(lambda: os.fsync(fd1))
    print(f'K403 take-back: fd1 fsync -> {f1} errno={ef1}', flush=True)
    size1 = os.fstat(fd1).st_size
    local, el = errno_of(lambda: os.pread(fd1, CHUNK, 0))
    print(f'K403 take-back: fd1 pread on this mount -> len={len(local) if local is not None else None} '
          f'errno={el} st_size={size1}', flush=True)
    which = lambda x: 'one' if x == one else ('two' if x == two else ('none' if x is None else 'other'))
    local2, el2 = errno_of(lambda: os.pread(fd2, CHUNK, 0))
    print(f'K403 take-back: fd2 pread on this mount -> len={len(local2) if local2 is not None else None} '
          f'errno={el2} matches={which(local2)}', flush=True)
    print(f'K403 take-back: fd1 pread matches={which(local)}', flush=True)
    bfd = os.open(b.path / name, os.O_RDONLY)
    remote, er = errno_of(lambda: os.read(bfd, CHUNK))
    os.close(bfd)
    print(f'K403 take-back: second mount read -> len={len(remote) if remote is not None else None} '
          f'errno={er} matches={which(remote)}', flush=True)
    c1, ec1 = errno_of(lambda: os.close(fd1))
    c2, ec2 = errno_of(lambda: os.close(fd2))
    print(f'K403 take-back: close fd1 -> errno={ec1}, close fd2 -> errno={ec2}', flush=True)
    if holder is not None:
        os.close(holder)
    intact = local == one or local == two
    stored = remote == one or remote == two
    if ef1 != 0:
        print('K403 take-back: fsync reports the loss (EIO) to fd1', flush=True)
        result = 'PASS'
    elif intact and stored:
        print('K403 take-back: fsync 0 and bytes intact on both mounts', flush=True)
        result = 'PASS'
    else:
        print('K403 take-back: RED: fsync returned 0 but the bytes are not intact '
              f'(local_intact={intact} remote_intact={stored})', flush=True)
finally:
    c.stop_all()
print(f'K403 take-back [{MODE}]: {result}', flush=True)
raise SystemExit(0 if result == 'PASS' else 1)
