#!/usr/bin/env python3
"""K398: six members, three of them answered by another cluster: the mount is fenced (six to three).

Six members of one cluster (all on this host, distinct ports; the members share a machine, so this is not a
host-failure test). A mount on member 1 holds a file open with its bytes read. Members 4, 5 and 6 stop; their
addresses are then answered by a second cluster (three members, the same ports). Three foreign of six is not a
majority of the view that counts (n > (count - 1) / 2 is met only from four), so the old rule (n > count / 2) never
fenced it. The fix fences when the foreign members cannot be a majority of the view: the mount then answers EIO on
every call, and its old descriptor gets no bytes.

Usage: test_k398_six_member.py. Needs FUSE and the built efsd, efs-fuse and efs-mgmt.
"""
import errno, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

OLD = b'old cluster\n'
FENCED = 'Every call now fails EIO'
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k398-six-', dir=os.environ.get('TMPDIR')))
cluster = k.Cluster(work, 'six', [1, 2, 3, 4, 5, 6], env)
foreign = k.Cluster(work, 'foreign', [1, 2, 3], env)
mounts = []
failed = []


def expect(what, got, want):
    if got != want:
        failed.append(f'{what}: got {got!r}, want {want!r}')


def call(fn):
    try:
        return fn()
    except OSError as e:
        return errno.errorcode[e.errno]


try:
    for i in range(1, 7):
        cluster.start(i, join=None if i == 1 else 1, quota='1G')
    cluster.wait_members([1, 2, 3, 4, 5, 6], 6)
    mounts.append(k.Mount(cluster, 1, 'a'))
    a = mounts[0]
    fd = os.open(a.path / 'f', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    os.write(fd, OLD)
    os.fsync(fd)
    os.pread(fd, 4096, 0)  # the bytes are read once, so the page cache can answer them
    for i in (4, 5, 6):
        cluster.stop(i)
    for j, i in enumerate((1, 2, 3)):
        foreign.ports[i] = cluster.ports[4 + j]
    foreign.start(1, quota='1G')
    foreign.start(2, join=1, quota='1G')
    foreign.start(3, join=1, quota='1G')
    deadline = time.monotonic() + 40
    while FENCED not in a.text() and time.monotonic() < deadline:
        time.sleep(0.5)
    expect('fenced after three foreign of six', FENCED in a.text(), True)
    expect('old descriptor read after the fence', call(lambda: os.pread(fd, 4096, 0)), 'EIO')
    expect('stat after the fence', call(lambda: os.stat(a.path / 'f')), 'EIO')
    # 0 bytes: Linux returns 0 before FUSE is asked, so no daemon can answer it (D180: match Linux). It changes nothing.
    expect('zero-length write after the fence', call(lambda: os.pwrite(fd, b'', 0)), 0)
    expect('write after the fence', call(lambda: os.pwrite(fd, b'Z' * 4096, 0)), 'EIO')
    expect('close after the fence', call(lambda: os.close(fd)), 'EIO')
    # the refused calls changed nothing: the own members back, a new mount reads the bytes from before the fence
    mounts.pop().close()
    foreign.stop_all()
    for i in (4, 5, 6):
        cluster.start(i, join=1, quota='1G')
    cluster.wait_members([1, 2, 3, 4, 5, 6], 6)
    mounts.append(k.Mount(cluster, 1, 'b'))
    expect('a new mount after the members are back', call(lambda: (mounts[-1].path / 'f').read_bytes() == OLD), True)
    print('K398 six members, three foreign: fenced, every call EIO PASS' if not failed else '')
finally:
    for m in mounts:
        m.close()
    foreign.stop_all()
    cluster.stop_all()
assert not failed, 'K398 six-member cell:\n  ' + '\n  '.join(failed)
