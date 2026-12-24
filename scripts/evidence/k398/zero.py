#!/usr/bin/env python3
"""zero.py same|reform: a process that never forks reads an open file in a loop while the three members are stopped one by one and then
the same stores start again (same) or are re-formatted (reform). Every successful read that is not the old bytes is
printed with its start and end (UTC) and the size fstat gave around it. The reads run in a process of their own that
never forks, forked before any helper is started. Exit 10 when one is all zero bytes."""
import datetime, mmap, os, pickle, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k

form_ = sys.argv[1]
OLD = b'old cluster\n'
NEW = b'NEW CLUSTER, another file, another size\n'
env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k398z-'))
cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
mounts, reads, waited, stop = [], [], {}, threading.Event()


def utc(t):
    return datetime.datetime.utcfromtimestamp(t).strftime('%H:%M:%S.%f')[:-3]


def mark(what):
    print('MARK %s %s' % (utc(time.time()), what), flush=True)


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


def call(label, fn):
    t0 = time.time()
    try:
        got, err = fn(), 0
    except OSError as e:
        got, err = None, e.errno
    if isinstance(got, os.stat_result):
        got = got.st_size
    reads.append((t0, time.time(), label, err, got))


def reopen(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.read(fd, 4096)
    finally:
        os.close(fd)


def loop(fd, path):
    while not stop.is_set():
        call('pread', lambda: os.pread(fd, 4096, 0))
        call('fstat', lambda: os.fstat(fd))
        call('reopen', lambda: reopen(path))
        time.sleep(0.1)


def reader_process(fd, path, out, stopfile):
    # its own process, which never forks: a fork() beside a read can leave its buffer unfilled (P2, K010)
    pid = os.fork()
    if pid:
        return pid
    try:
        def watch():
            while not stopfile.exists():
                time.sleep(0.05)
            stop.set()
        threading.Thread(target=watch, daemon=True).start()
        loop(fd, path)
        for i, r in enumerate(reads):
            if isinstance(r[4], os.stat_result):
                reads[i] = r[:4] + (r[4].st_size,)
        out.write_bytes(pickle.dumps(reads))
    finally:
        os._exit(0)


def waiting(name, fn):
    def run():
        t = time.time()
        try:
            fn()
            e = 0
        except OSError as x:
            e = x.errno
        waited[name] = (utc(t), utc(time.time()), e)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


zeros = 0
try:
    form()
    mounts.append(k.Mount(cluster, 1, 'a'))
    a = mounts[0]
    mounts.append(k.Mount(cluster, 3, 'idle'))
    old = put(a.path / 'f', OLD)
    (a.path / 'd').mkdir()
    (a.path / 'ln').symlink_to('f')
    put(a.path / 'u', b'old-u')
    put(a.path / 'w', b'old-w')
    reading = os.open(a.path / 'f', os.O_RDONLY)
    writing = os.open(a.path / 'f', os.O_WRONLY)
    assert os.pread(reading, 4096, 0) == OLD
    mapped = mmap.mmap(reading, len(OLD), flags=mmap.MAP_PRIVATE, prot=mmap.PROT_READ)
    assert mapped[:] == OLD
    reader = reader_process(reading, a.path / 'f', work / 'reads', work / 'stop')
    helper = subprocess.Popen([sys.executable, '-c', 'import os,sys\nfd=os.open(sys.argv[1], os.O_WRONLY)\nprint("ready", flush=True)\nsys.stdin.readline()\ntry:\n    os.pwrite(fd, b"Z"*8192, 0); os.fsync(fd); e=0\nexcept OSError as x:\n    e=x.errno\nprint(e, flush=True)', str(a.path / 'w')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert helper.stdout.readline().strip() == 'ready'
    for node in (1, 2, 3):
        mark('stop %d begins' % node)
        cluster.stop(node)
        mark('stop %d done' % node)
    neighbour = subprocess.Popen([sys.executable, '-c', 'import os,sys\ntry:\n    os.stat(sys.argv[1])\nexcept OSError:\n    pass', f'/proc/{os.getpid()}/fd/{reading}'])
    lookup = waiting('lookup', lambda: os.stat(a.path / 'd' / 'look'))
    time.sleep(0.3)
    unlink = waiting('unlink', lambda: os.unlink(a.path / 'u'))
    helper.stdin.write('go\n')
    helper.stdin.flush()
    if form_ == 'reform':
        for node in (1, 2, 3):
            shutil.rmtree(cluster.dir / f'n{node}')
            (cluster.dir / f'n{node}.log').rename(cluster.dir / f'old-n{node}.log')
        if hasattr(cluster, '_first'):
            cluster._first.clear()
    mark('form begins (%s)' % form_)
    form()
    mark('form done')
    if form_ == 'reform':
        b = k.Mount(cluster, 2, 'b')
        mounts.append(b)
        assert put(b.path / 'other-file', NEW) == old
        (b.path / 'd').mkdir()
        (b.path / 'ln').symlink_to('other-file')
        put(b.path / 'u', b'new-u-bytes')
        put(b.path / 'w', b'new-w-bytes')
        put(b.path / 'd' / 'look', b'new-look')
        mark('new files written')
    time.sleep(14)
    (work / 'stop').touch()
    os.waitpid(reader, 0)
    reads.extend(pickle.loads((work / 'reads').read_bytes()))
    lookup.join(60)
    unlink.join(60)
    neighbour.wait(60)
    fsync_errno = helper.stdout.readline().strip()
    helper.wait(60)
    print('waited %s fsync errno %s' % (waited, fsync_errno), flush=True)
    size, ok, other = None, 0, 0
    for i, (t0, t1, label, err, got) in enumerate(reads):
        if label == 'fstat':
            size = got
            continue
        if err:
            continue
        if got == OLD:
            ok += 1
            continue
        kind = 'ZERO' if got and not got.strip(b'\0') else 'NEW' if got == NEW else 'OTHER'
        zeros += kind == 'ZERO'
        other += kind != 'ZERO'
        nxt = next((v for _, _, l, e, v in reads[i + 1:] if l == 'fstat'), None)
        print('WRONG %s %s began %s ended %s got %r size before %s after %s' % (kind, label, utc(t0), utc(t1), got[:48], size, nxt), flush=True)
    for line in (cluster.dir / 'a.log').read_text(errors='replace').splitlines():
        if 'answer as another' in line or 'read hole' in line or 'fenced' in line:
            print('ALOG %s' % line[:200], flush=True)
    print('SUMMARY reads_old=%d zeros=%d other=%d errors=%d' % (ok, zeros, other, sum(1 for r in reads if r[3])), flush=True)
    mapped.close()
    for fd in (reading, writing):
        try:
            os.close(fd)
        except OSError:
            pass
finally:
    stop.set()
    (work / 'stop').touch()
    if 'reader' in globals() and isinstance(reader, int):
        try:
            os.waitpid(reader, 0)  # it holds descriptors on the mount
        except ChildProcessError:
            pass
    for m in mounts:
        try:
            m.close()
        except AssertionError as e:
            print('close: %s' % str(e)[:200], flush=True)
    cluster.stop_all()
print('work %s' % work)
sys.exit(10 if zeros else 0)
