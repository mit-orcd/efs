#!/usr/bin/env python3
"""K398: a mount left running while its cluster is re-formatted on the same addresses. Three members, mount A holds a
file open, the members are stopped, their stores removed, and they are formed again. Mount B then creates files until
one gets A's inode number, and A uses its old descriptors. Build efsd, efs-fuse, efs-mgmt first; EFS_STORE_ROOT and
EFS_MOUNT_ROOT set."""
import os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path('tests').resolve()))
import k33_daemons as k

env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
cluster = k.Cluster(Path(tempfile.mkdtemp(prefix='efs-k398-reformat-')), 'cluster', [1, 2, 3], env)
mounts = []


def say(*what):
    print(*what, flush=True)


def call(label, fn, *args):
    start = time.monotonic()
    try:
        got, res = fn(*args), 'ok'
    except OSError as err:
        got, res = None, f'errno {err.errno}'
    shown = (got.st_ino, got.st_size) if isinstance(got, os.stat_result) else got
    say(f'  {label}: {res}{"" if shown is None else f" -> {shown!r}"} ({time.monotonic() - start:.1f} s)')


def form():
    for node in (1, 2, 3):
        cluster.start(node, join=None if node == 1 else 1, quota='1G')
    cluster.wait_members([1, 2, 3], 3)


def put(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.write(fd, data)
    os.fsync(fd)
    ino = os.fstat(fd).st_ino
    os.close(fd)
    return ino


try:
    form()
    mounts.append(k.Mount(cluster, 1, 'a'))
    a = mounts[0]
    old = put(a.path / 'f', b'old cluster\n')
    reading = os.open(a.path / 'f', os.O_RDONLY)
    writing = os.open(a.path / 'f', os.O_WRONLY)
    say(f'old cluster: file ino {old}, held open by mount A')
    for node in (1, 2, 3):  # one by one: stop_all() would unmount A
        cluster.stop(node)
    for node in (1, 2, 3):
        shutil.rmtree(cluster.dir / f'n{node}')
        (cluster.dir / f'n{node}.log').rename(cluster.dir / f'old-n{node}.log')
    form()
    mounts.append(k.Mount(cluster, 2, 'b'))
    b = mounts[1]
    new = put(b.path / 'other-file', b'NEW CLUSTER, another file\n')
    say(f'new cluster: first file of mount B has ino {new}{" (the same number)" if new == old else ""}')
    time.sleep(10)
    say('mount A, its mount still up:')
    call('fstat on the old descriptor', os.fstat, reading)
    call('pread on the old descriptor', os.pread, reading, 4096, 0)
    call('stat of the old name', os.stat, a.path / 'f')
    call('listdir', os.listdir, a.path)
    call('stat of the new name', os.stat, a.path / 'other-file')
    call('open+read of the new name', lambda: (a.path / 'other-file').read_bytes())
    call('pwrite on the old descriptor', os.pwrite, writing, b'OLD-WRITE', 0)
    call('fsync', os.fsync, writing)
    call('mount B reads its file again', lambda: (b.path / 'other-file').read_bytes())
    for line in a.logp.read_text(errors='replace').splitlines():
        if 'fence' in line.lower() or 'refused' in line.lower() or 'other cluster' in line.lower():
            say('  A log:', line[:200])
            break
    os.close(reading)
    call('close the writing descriptor', os.close, writing)
finally:
    for m in mounts:
        m.close()
    cluster.stop_all()
    say(f'run directory {cluster.dir}')
