#!/usr/bin/env python3
"""K398: a mount left up while its cluster is re-formatted on the same addresses never shows the new cluster.

Three members, mount A holds a file open (read once, so its pages are cached) with a reader looping pread()/fstat() on
the old descriptor and re-opening the old path. The members are stopped, their stores removed, and they are formed
again; mount B creates a file, which gets the same inode number. No call of A ever returns bytes or a size of the new
cluster (the page cache may still answer the old bytes), and every call made once A has seen the new members answers
EIO, fsync() and close() included; every operation of the mount's table is walked. A mount that makes no call is
fenced too. A second case: one member's address served by another cluster leaves the mount working."""
import errno, fcntl, mmap, os, pickle, re, shutil, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

OLD = b'old cluster\n'
NEW = b'NEW CLUSTER, another file, another size\n'
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k398-'))
cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
foreign = k.Cluster(work, 'foreign', [1], env)
mounts, calls, stop = [], [], threading.Event()
longest = {}  # label: (seconds, start) of its longest call
FENCED = 'Every call now fails EIO'
# The table's entries with no walk: teardown, and read/write, which the session fence answers (walked above).
NOT_WALKED = {'init', 'destroy', 'forget', 'forget_multi', 'release', 'releasedir', 'read', 'write', 'write_buf'}


def walk(root, reading, writing):
    """One call per operation in the mount's table (efs_ll_ops): a new entry without one fails here."""
    def access():
        if not os.access(root, os.W_OK):
            raise OSError(errno.EIO, 'access refused')

    lock = lambda: fcntl.lockf(writing, fcntl.LOCK_EX | fcntl.LOCK_NB)
    cases = {
        'lookup': lambda: os.stat(root / 'never-looked-up'), 'getattr': lambda: os.fstat(reading),
        'setattr': lambda: os.fchmod(writing, 0o600), 'readlink': lambda: os.readlink(root / 'ln'),
        'mknod': lambda: os.mkfifo(root / 'fifo'), 'mkdir': lambda: os.mkdir(root / 'dd'),
        'unlink': lambda: os.unlink(root / 'f'), 'rmdir': lambda: os.rmdir(root / 'd'),
        'symlink': lambda: os.symlink('f', root / 'ln2'), 'rename': lambda: os.rename(root / 'f', root / 'g'),
        'link': lambda: os.link(root / 'f', root / 'h'), 'open': lambda: os.close(os.open(root / 'f', os.O_RDWR)),
        'flush': lambda: os.close(os.dup(writing)), 'fsync': lambda: os.fsync(writing),
        'fallocate': lambda: os.posix_fallocate(writing, 0, 4096), 'opendir': lambda: os.close(os.open(root, os.O_RDONLY)),
        'readdir': lambda: os.listdir(root), 'statfs': lambda: os.statvfs(root), 'access': access,
        'create': lambda: os.close(os.open(root / 'new', os.O_CREAT | os.O_WRONLY)), 'getlk': lambda: fcntl.fcntl(
            writing, fcntl.F_GETLK, bytes(32)), 'setlk': lock, 'flock': lambda: fcntl.flock(reading, fcntl.LOCK_SH),
        'lseek': lambda: os.lseek(reading, 0, os.SEEK_DATA), 'setxattr': lambda: os.setxattr(root / 'f', 'user.a', b'1'),
        'getxattr': lambda: os.getxattr(root / 'f', 'user.a'), 'listxattr': lambda: os.listxattr(root / 'f'),
        'removexattr': lambda: os.removexattr(root / 'f', 'user.a'),
    }
    source = (Path(__file__).resolve().parent.parent / 'src/client/efs_fuse/main.c').read_text()
    table = re.search(r'efs_ll_ops = \{(.*?)\n\};', source, re.S)[1]
    ops = set(re.findall(r'^\s*\.(\w+) =', table, re.M))
    assert ops - NOT_WALKED == set(cases), f'operations with no walk: {sorted(ops - NOT_WALKED - set(cases))}'
    # A walk can get its EIO from the lookup before its own handler, so each handler's check is read too.
    bodies = (Path(__file__).resolve().parent.parent / 'src/client/efs_fuse/ll_run.c').read_text()
    unchecked = [op for op in ops - NOT_WALKED
                 if not re.search(r'^(?:static )?void ll_%s(?:_run)?\([^{;]*\)\n\{\n    LL_REPLACED\(' % op, bodies, re.M)]
    assert not unchecked, f'handlers without the fence check first: {sorted(unchecked)}'
    for op, fn in cases.items():
        call(f'walk {op}', fn)


def answered_zero():
    """Members that answer cluster 0: a mount with an identity sends them nothing, and is not fenced."""
    second = k.Mount(cluster, 2, 'w')
    mounts.append(second)
    put(second.path / 'cold', OLD)
    second.close()
    a, flag = mounts[0], work / 'zero'
    cold = os.open(a.path / 'cold', os.O_RDONLY)  # never read by this mount
    for node in (1, 2, 3):
        cluster.stop(node)
    flag.write_text('')
    for node in (1, 2, 3):
        cluster.start(node, join=None if node == 1 else 1, quota='1G',
                      extra_env={'EFS_FAULT_DECLARE_ZERO_FILE': str(flag)})
    cluster.wait_members([1, 2, 3], 3)
    try:
        got = os.pread(cold, 4096, 0)
    except OSError as e:
        got = e.errno
    assert got == errno.EIO, got
    logs = ''.join((cluster.dir / f'n{i}.log').read_text(errors='replace') for i in (1, 2, 3))
    assert 'a frame followed' not in logs, 'the mount sent a request to a member that answered 0'
    flag.unlink()
    for node in (1, 2, 3):
        cluster.stop(node)
    for node in (1, 2, 3):
        cluster.start(node, join=None if node == 1 else 1, quota='1G')
    cluster.wait_members([1, 2, 3], 3)
    assert os.pread(cold, 4096, 0) == OLD and FENCED not in a.text()
    os.close(cold)
    print('K398: members answering cluster 0: nothing sent, no fence PASS')


def one_foreign_member():
    """Member 3's address answers as another cluster: refused, and the mount goes on with the other two."""
    second = k.Mount(cluster, 2, 'c')
    mounts.append(second)
    put(second.path / 'kept', OLD)
    cluster.stop(3)
    foreign.ports[1] = cluster.ports[3]
    foreign.start(1, quota='1G')
    a = mounts[0]
    deadline = time.monotonic() + 30
    while 'refused a member of cluster' not in a.text() and time.monotonic() < deadline:
        time.sleep(0.5)
    assert 'refused a member of cluster' in a.text(), 'the foreign member was never met'
    assert (a.path / 'kept').read_bytes() == OLD
    put(a.path / 'while-foreign', OLD)  # create and fsync with that address foreign
    assert FENCED not in a.text(), 'one foreign member fenced a healthy mount'
    foreign.stop(1)
    cluster.start(3, join=1, quota='1G')
    cluster.wait_members([1, 2, 3], 3)
    second.close()
    mounts.remove(second)
    print('K398: one foreign member: refused, the mount works PASS')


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
    longest[label] = max(longest.get(label, (0.0, 0.0)), (time.monotonic() - start, start))
    return err


def reopen(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.read(fd, 4096)
    finally:
        os.close(fd)


def loop(reading, path):
    # One full pass after the stop is seen: the stop can come while any of the three calls waits (up to its deadline on
    # stopped members), and each of them must also have begun after the fence.
    last = False
    while not last:
        last = stop.is_set()
        call('pread old descriptor', lambda: os.pread(reading, 4096, 0))
        call('fstat old descriptor', lambda: os.fstat(reading))
        call('re-open old path', lambda: reopen(path))
        time.sleep(0.1)


def ended(pid, seconds):
    deadline = time.monotonic() + seconds
    while not os.waitpid(pid, os.WNOHANG)[0]:
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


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


reader = 0
try:
    form()
    mounts.append(k.Mount(cluster, 1, 'a'))
    a = mounts[0]
    idle = k.Mount(cluster, 3, 'idle')
    mounts.append(idle)
    old = put(a.path / 'f', OLD)
    (a.path / 'd').mkdir()
    (a.path / 'ln').symlink_to('f')
    one_foreign_member()
    answered_zero()
    reading = os.open(a.path / 'f', os.O_RDONLY)
    writing = os.open(a.path / 'f', os.O_WRONLY)
    assert os.pread(reading, 4096, 0) == OLD
    mapped = mmap.mmap(reading, len(OLD), flags=mmap.MAP_PRIVATE, prot=mmap.PROT_READ)
    assert mapped[:] == OLD  # the page is resident before the fence
    # The reader is its own process, which never forks: a read() beside a fork() can return bytes nobody wrote (K010,
    # L10), and this test starts members and a mount while the reads run.
    records, stopfile = cluster.dir / 'reads', cluster.dir / 'stop'
    reader = os.fork()
    if not reader:
        try:
            def watch():
                while not stopfile.exists():
                    time.sleep(0.05)
                stop.set()
            threading.Thread(target=watch, daemon=True).start()
            calls.clear()
            longest.clear()
            loop(reading, a.path / 'f')
            records.write_bytes(pickle.dumps((calls, longest)))
        finally:
            os._exit(0)
    for node in (1, 2, 3):  # one by one: stop_all() would unmount A
        cluster.stop(node)
    for node in (1, 2, 3):
        shutil.rmtree(cluster.dir / f'n{node}')
        (cluster.dir / f'n{node}.log').rename(cluster.dir / f'old-n{node}.log')
    cluster._first.clear()  # K498: a re-format founds again, with --init-cluster
    form()
    b = k.Mount(cluster, 2, 'b')
    mounts.append(b)
    new = put(b.path / 'other-file', NEW)
    assert new == old, f'the probe needs the number again: {old} then {new}'
    time.sleep(10)  # A's view thread asks every second
    assert FENCED in idle.text(), 'a mount that makes no call was not fenced'
    after = time.monotonic()
    time.sleep(2)
    walk(a.path, reading, writing)
    call('pread old descriptor', lambda: os.pread(reading, 4096, 0))  # read() of bytes this mount has served
    call('stat new name', lambda: os.stat(a.path / 'other-file'))
    call('open+read new name', lambda: reopen(a.path / 'other-file'))
    call('stat old name', lambda: os.stat(a.path / 'f'))
    call('listdir', lambda: os.listdir(a.path))
    call('create', lambda: put(a.path / 'made-by-a', b'x'))
    call('pwrite old descriptor', lambda: os.pwrite(writing, b'OLD-WRITE', 0))
    call('fsync', lambda: os.fsync(writing))
    call('close writing descriptor', lambda: os.close(writing))
    stopfile.touch()
    assert ended(reader, 60), 'the reader is stuck'
    reader = 0
    read_calls, read_longest = pickle.loads(records.read_bytes())
    calls.extend(read_calls)
    for label, (took, start) in sorted(read_longest.items()):
        print(f'reader, longest {label}: {took:.3f} s, begun {start - after:+.3f} s from the fence mark')
    calls.sort(key=lambda c: c[0])
    assert (b.path / 'other-file').read_bytes() == NEW

    leaked = sorted({(label, got) for _, label, err, got in calls
                     if not err and got not in (None, OLD, len(OLD))})
    bad = {}
    seen = {}
    for start, label, err, got in calls:
        if start >= after:
            seen.setdefault(label, {}).setdefault((errno.errorcode.get(err, err), got if not err else None), [0])[0] += 1
    for label, results in sorted(seen.items()):
        print('after the fence', label, {what: n[0] for what, n in results.items()})
    child = os.fork()  # in a child: a page the kernel dropped faults, the read is refused and the access is SIGBUS
    if not child:
        os._exit(0 if mapped[:] == OLD else 1)
    got = os.waitpid(child, 0)[1]
    print('after the fence, a page mapped before it:', 'SIGBUS' if got & 127 == signal.SIGBUS else
          'old bytes' if not got else f'status {got}')
    mapped.close()
    for start, label, err, got in calls:
        if start >= after and err != errno.EIO:
            bad.setdefault(label, (err, got))
    for label, what in sorted(bad.items()):
        print(f'after the restart, {label}: errno {what[0]} {what[1]!r}')
    for label, got in leaked:
        print(f'LEAKED from the new cluster, {label}: {got!r}')
    assert not leaked and not bad, f'{len(leaked)} leaks, {len(bad)} calls without EIO'
    begun = {label for start, label, _, _ in read_calls if start >= after}
    missing = {'pread old descriptor', 'fstat old descriptor', 're-open old path'} - begun
    assert not missing, f'the reader began no call after the fence: {sorted(missing)}'
    assert call('close reading descriptor', lambda: os.close(reading)) == errno.EIO
    a.close()  # fusermount3 -u of the fenced mount succeeds and efs-fuse ends
    mounts.remove(a)
    assert not cluster.notes, cluster.notes
    print('K398: a re-formatted cluster shows nothing to a mount left up; its calls answer EIO PASS')
finally:
    stop.set()
    if reader:  # a failed run: it holds descriptors on the mount, end it before the unmount
        stopfile.touch()
        if not ended(reader, 30):
            os.kill(reader, signal.SIGKILL)
            os.waitpid(reader, 0)
    for m in mounts:
        m.close()
    foreign.stop_all()
    cluster.stop_all()
