#!/usr/bin/env python3
"""K398: a mount left up while its cluster is re-formatted on the same addresses never shows the new cluster.

Three members, mount A holds a file open (read once, so its pages are cached) with a reader looping pread()/fstat() on
the old descriptor and re-opening the old path. The members are stopped, their stores removed, and they are formed
again; mount B creates a file, which gets the same inode number. No call of A ever returns bytes or a size of the new
cluster (the page cache may still answer the old bytes), and every call made once A has seen the new members answers
EIO, fsync() and close() included."""
import errno, os, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

OLD = b'old cluster\n'
NEW = b'NEW CLUSTER, another file, another size\n'
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
cluster = k.Cluster(Path(tempfile.mkdtemp(prefix='efs-k398-')), 'cluster', [1, 2, 3], env)
mounts, calls, stop = [], [], threading.Event()


def call(label, fn):
    """(start, label, errno or 0, value)."""
    start = time.monotonic()
    try:
        got, err = fn(), 0
    except OSError as e:
        got, err = None, e.errno
    if isinstance(got, os.stat_result):
        got = got.st_size
    elif isinstance(got, list):
        got = tuple(sorted(got))
    calls.append((start, label, err, got))
    return err


def reopen(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.read(fd, 4096)
    finally:
        os.close(fd)


def loop(reading, path):
    while not stop.is_set():
        call('pread old descriptor', lambda: os.pread(reading, 4096, 0))
        call('fstat old descriptor', lambda: os.fstat(reading))
        call('re-open old path', lambda: reopen(path))
        time.sleep(0.1)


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
    old = put(a.path / 'f', OLD)
    reading = os.open(a.path / 'f', os.O_RDONLY)
    writing = os.open(a.path / 'f', os.O_WRONLY)
    assert os.pread(reading, 4096, 0) == OLD
    reader = threading.Thread(target=loop, args=(reading, a.path / 'f'), daemon=True)
    reader.start()
    for node in (1, 2, 3):  # one by one: stop_all() would unmount A
        cluster.stop(node)
    for node in (1, 2, 3):
        shutil.rmtree(cluster.dir / f'n{node}')
        (cluster.dir / f'n{node}.log').rename(cluster.dir / f'old-n{node}.log')
    form()
    mounts.append(k.Mount(cluster, 2, 'b'))
    b = mounts[1]
    new = put(b.path / 'other-file', NEW)
    assert new == old, f'the probe needs the number again: {old} then {new}'
    time.sleep(10)  # A's view thread asks every second
    after = time.monotonic()
    time.sleep(2)
    call('stat new name', lambda: os.stat(a.path / 'other-file'))
    call('open+read new name', lambda: reopen(a.path / 'other-file'))
    call('stat old name', lambda: os.stat(a.path / 'f'))
    call('listdir', lambda: os.listdir(a.path))
    call('create', lambda: put(a.path / 'made-by-a', b'x'))
    call('pwrite old descriptor', lambda: os.pwrite(writing, b'OLD-WRITE', 0))
    call('fsync', lambda: os.fsync(writing))
    call('close writing descriptor', lambda: os.close(writing))
    stop.set()
    reader.join(60)
    assert not reader.is_alive(), 'the reader is stuck'
    assert (b.path / 'other-file').read_bytes() == NEW

    leaked = sorted({(label, got) for _, label, err, got in calls
                     if not err and got not in (None, OLD, len(OLD))})
    bad = {}
    for start, label, err, got in calls:
        # The page cache may answer a range read before: old bytes, never anything else.
        cached = label == 'pread old descriptor' and not err and got == OLD
        if start >= after and err != errno.EIO and not cached:
            bad.setdefault(label, (err, got))
    for label, what in sorted(bad.items()):
        print(f'after the restart, {label}: errno {what[0]} {what[1]!r}')
    for label, got in leaked:
        print(f'LEAKED from the new cluster, {label}: {got!r}')
    assert not leaked and not bad, f'{len(leaked)} leaks, {len(bad)} calls without EIO'
    assert any(start >= after and label == 'fstat old descriptor' for start, label, _, _ in calls)
    assert call('close reading descriptor', lambda: os.close(reading)) == errno.EIO
    print('K398: a re-formatted cluster shows nothing to a mount left up; its calls answer EIO PASS')
finally:
    stop.set()
    for m in mounts:
        m.close()
    cluster.stop_all()
