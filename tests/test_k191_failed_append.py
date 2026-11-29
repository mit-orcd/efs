#!/usr/bin/env python3
"""K191 live: a failed O_APPEND write() leaves the file's size and content unchanged.

One healthy cluster, two mounts. Mount A drops the answer of its second append reservation after the member granted it
(EFS_FAULT_APPEND_LOSE_EVERY=2, once), so that write() returns EIO and A abandons the reservation. stat() on both
mounts must show the size of the first record, A's next O_APPEND write() must land right after it, and B must read the
two records with nothing between them.

A "SETUP:" failure means that state was not made and says nothing about the product. Skipped (NOTRUN, exit 0) without
/dev/fuse, fusermount3 or efs-fuse. Mount A is the client fault build (`make tests/faults/symlink-replay-client`)."""
import errno, hashlib, os, re, shutil, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
from k33_daemons import Cluster, Mount, EFSD, MGMT, FUSE, fuse_ok  # noqa: E402

FAULTY = k.root / 'tests/faults/symlink-replay-client'
for binary in (EFSD, MGMT, FUSE, FAULTY):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K191 failed append: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

N = 128 * 1024
work = Path(tempfile.mkdtemp(prefix='efs-k191-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')


def content(seed):
    return hashlib.shake_256(seed.encode()).digest(N)


c = Cluster(work, 'k191', [1, 2, 3], env)
bad = []
try:
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
    except Exception as e:
        raise AssertionError(f'SETUP: cluster: {e!r}') from e
    k.FUSE = FAULTY
    A = Mount(c, 1, 'a', env=dict(env, EFS_FAULT_APPEND_LOSE_EVERY='2', EFS_FAULT_APPEND_LOSE_MAX='1'))
    k.FUSE = FUSE
    B = Mount(c, 2, 'b')
    fd = os.open(A.path / 'x', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    assert os.write(fd, content('first')) == N, 'short first append'
    os.fsync(fd)
    try:
        got = os.write(fd, content('lost'))
    except OSError as e:
        got = errno.errorcode.get(e.errno, e.errno)
    lost = len(re.findall(r'append-reserve fault ino=\d+ seq=\d+ lost-reply=1', A.text()))
    assert lost == 1 and got == 'EIO', f'SETUP: {lost} reservation answers dropped, second write() gave {got}'
    for name, m in (('A', A), ('B', B)):
        if (size := os.stat(m.path / 'x').st_size) != N:
            bad.append(f'{name} stat() after the failed write(): size {size}, want {N}')
    assert os.write(fd, content('third')) == N, 'short third append'
    os.fsync(fd)
    os.close(fd)
    data = (B.path / 'x').read_bytes()
    if data != content('first') + content('third'):
        bad.append(f'B read() {len(data)} bytes, want {2 * N}: the first and third records; zero bytes in '
                   f'[{N}, {2 * N}): {not any(data[N:2 * N])}')
    abandon = re.findall(r'append-abandon .*', A.text())
    print(f'K191: A logged {abandon}', flush=True)
    B.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, 'K191 failed append FAIL:\n' + '\n'.join(bad)
print('K191 failed append: a write() that returned EIO left size and content unchanged PASS')
