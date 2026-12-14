#!/usr/bin/env python3
"""K397/K372 by-hand facts. Six members, members 3 and 4 stopped (group 2 has no quorum).

`umount`: fsync() answered EIO; read() on the same mount at once; then fusermount3 -u with the members still away
(what it returns, how long, the exit code of efs-fuse), then the members return: what a second mount reads.
`ebusy`, `ebusy-first`: create() in that state, after some files were made or as the cluster's first create; when it
answers EBUSY, the facts about that cluster after the members return.
`outage`, `outage-closed`, `return30`, `stat-first`, `stat-0`, `stat-45`, `moment-a3`, `moment-a4`, `moment-b`: see the functions.
Build first: make efsd efs-fuse efs-mgmt tests/faults/efsd. Set EFS_STORE_ROOT and EFS_MOUNT_ROOT; argument is the
case. A new cluster each run."""
import threading
import os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path('tests').resolve()))
import k33_daemons as k

env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
REC = b'record-1\n'
cluster = k.Cluster(Path(tempfile.mkdtemp(prefix='efs-k397-more-')), 'cluster', list(range(1, 7)), env)
mounts = []
T0 = time.time()


def say(*what):
    print(f'{time.time() - T0:7.1f}', *what, flush=True)


def call(label, fn, *args):
    start = time.monotonic()
    try:
        got, res, err = fn(*args), 'ok', 0
    except OSError as e:
        got, res, err = None, f'errno {e.errno}', e.errno
    shown = got.st_size if isinstance(got, os.stat_result) else got
    say(f'  {label}: {res}{"" if shown is None else f" -> {shown!r}"} ({time.monotonic() - start:.1f} s)')
    return got, err


def read_all(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.pread(fd, 65536, 0)
    finally:
        os.close(fd)


def put(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def mount(node, name):
    mounts.append(k.Mount(cluster, node, name))
    return mounts[-1]


def form():
    for node in (1, 2, 3):
        cluster.start(node, join=None if node == 1 else 1, quota='1G')
    cluster.wait_members([1, 2, 3], 3)
    for node in (4, 5, 6):
        cluster.start(node, join=1)
        cluster.wait_members(list(range(1, node + 1)), node)
    cluster.wait_voters([1, 2, 3], lambda i, v: v[0] == (1, 7))
    cluster.wait_voters([2, 3, 4], lambda i, v: v[2] == (1, 14))


def stop():
    k.place_leaders(cluster, 1, groups=(0,))
    k.place_leaders(cluster, 3, groups=(2,))
    for i in (3, 4):
        cluster.procs[i].send_signal(signal.SIGSTOP)


def cont():
    for i in (3, 4):
        cluster.procs[i].send_signal(signal.SIGCONT)
    say('members 3,4 continued')


def raft(when):
    for i in (1, 2, 3):
        rc, out = k.mgmt(cluster.env, 'raft-status', cluster.ep(i))
        say(f'  {when}: raft-status on member {i} rc={rc}: ' +
            ' | '.join(l.strip() for l in out.splitlines() if re.search(r'group 0\b', l)))


def umount():
    a, b = mount(1, 'a'), mount(2, 'b')
    for again in range(6):
        stop()
        path = a.path / f'f{again}'
        fd, err = call('create with group 2 stopped', os.open, path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        if not err:
            break
        cont()
        time.sleep(15)
    else:
        raise SystemExit('NOTRUN: create() kept answering EBUSY')
    call('write', os.write, fd, REC)
    call('fsync', os.fsync, fd)
    call('A read() on the same descriptor, at once', os.pread, fd, 64, 0)
    call('A open+read, at once', read_all, path)
    call('close', os.close, fd)
    start = time.monotonic()
    r = subprocess.run([k.tool('fusermount3'), '-u', str(a.path)], capture_output=True, text=True, timeout=600)
    say(f'  fusermount3 -u with members away: rc={r.returncode} {r.stderr.strip()!r} ({time.monotonic() - start:.1f} s)')
    try:
        a.p.wait(timeout=180)
        say(f'  efs-fuse exit {a.p.returncode} ({time.monotonic() - start:.1f} s after the unmount began)')
    except subprocess.TimeoutExpired:
        say('  efs-fuse still running 180 s after the unmount')
    for line in a.text().splitlines()[-25:]:
        if re.search(r'unmount|discard|flush|report-sync|drain|lost|unsaved|not stored', line, re.I):
            say('  A log:', line[:220])
    cont()
    time.sleep(30)
    call('B stat', os.stat, b.path / path.name)
    call('B open+read', read_all, b.path / path.name)


def open_read(label, path):
    fd, err = call(f'{label}: open', os.open, path, os.O_RDONLY)
    if not err:
        call(f'{label}: read', os.pread, fd, 64, 0)
        os.close(fd)


def failed_fsync():
    """A file whose fsync() answered EIO with group 2 down: mounts a and b, the path and a's descriptor."""
    a, b = mount(1, 'a'), mount(2, 'b')
    put(a.path / 'pre', b'x')  # a first create before the stop: without it create() itself often answers EBUSY (K372)
    for again in range(6):
        stop()
        path = a.path / f'f{again}'
        fd, err = call('create with group 2 stopped', os.open, path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        if not err:
            break
        cont()
        time.sleep(15)
    else:
        raise SystemExit('NOTRUN: create() kept answering EBUSY')
    call('write', os.write, fd, REC)
    call('fsync', os.fsync, fd)
    return a, b, path, fd


def outage(close_away):
    """Which call of a new open()+read() fails while the members are away, on this mount and on another, and what a
    new one reads after they return. `outage-closed` closes the written descriptor before that."""
    a, b, path, fd = failed_fsync()
    if close_away:
        call('close', os.close, fd)
    call('A stat size', os.stat, path)
    if not close_away:
        call('A pread on the held descriptor', os.pread, fd, 64, 0)
    open_read('A new, members away', path)
    open_read('B, members away', b.path / path.name)
    call('B stat size', os.stat, b.path / path.name)
    cont()
    open_read('A new, at once after the return', path)
    time.sleep(30)
    open_read('A new, 30 s after the return', path)
    open_read('B, 30 s after the return', b.path / path.name)
    if not close_away:
        call('close', os.close, fd)


def return30():
    """The members return 30 s into the unmount's wait."""
    a, b, path, fd = failed_fsync()
    call('close', os.close, fd)
    start = time.monotonic()
    r = subprocess.run([k.tool('fusermount3'), '-u', str(a.path)], capture_output=True, text=True, timeout=600)
    say(f'  fusermount3 -u with members away: rc={r.returncode} {r.stderr.strip()!r} ({time.monotonic() - start:.1f} s)')
    time.sleep(30)
    say(f'  efs-fuse before the return: {"running" if a.p.poll() is None else "exit %d" % a.p.returncode}')
    cont()
    try:
        a.p.wait(timeout=180)
        say(f'  efs-fuse exit {a.p.returncode} ({time.monotonic() - start:.1f} s after the unmount began)')
    except subprocess.TimeoutExpired:
        say('  efs-fuse still running 180 s after the return')
    for line in a.text().splitlines()[-30:]:
        if re.search(r'unmount|DATA LOSS|drain', line, re.I):
            say('  A log:', line[:220])
    open_read('B after the exit', b.path / path.name)


def statbound(delay):
    """Which bound ends stat(): `first` asks about a stored, closed file the moment members stop; a number asks about
    the file with kept bytes that many seconds after its close() returned EIO."""
    if delay == 'first':
        a, b = mount(1, 'a'), mount(2, 'b')
        put(a.path / 'pre', REC)
        stop()
        call('A stat, at the stop', os.stat, a.path / 'pre')
        call('B stat, after it', os.stat, b.path / 'pre')
        cont()
        return
    a, b, path, fd = failed_fsync()
    call('close', os.close, fd)
    time.sleep(int(delay))
    call(f'A stat, {delay} s after close', os.stat, path)
    call('A stat again', os.stat, path)
    cont()


def moment(stopped):
    """stat() at the moment `stopped` members stop for 20 s, of a file holding bytes not yet written back and of one
    holding none; with two members stopped (group 2 loses quorum) also open()+read() and a second write()."""
    a, b = mount(1, 'a'), mount(2, 'b')
    clean, path = a.path / 'clean', a.path / 'dirty'
    put(clean, REC)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    k.place_leaders(cluster, 1, groups=(0,))
    k.place_leaders(cluster, 3, groups=(2,))
    os.write(fd, REC)  # after the placement, so nothing has had time to write it back
    for i in stopped:
        cluster.procs[i].send_signal(signal.SIGSTOP)
    say(f'members {stopped} stopped')
    calls = [('stat, kept bytes', os.stat, path), ('stat, no kept bytes', os.stat, clean)]
    calls += [('open+read, kept bytes', open_read, 'open+read, kept bytes', path),
                  ('second write(), held descriptor', os.pwrite, fd, REC, len(REC))]
    threads = [threading.Thread(target=call, args=c) for c in calls]
    for t in threads:
        t.start()
    time.sleep(20)
    for i in stopped:
        cluster.procs[i].send_signal(signal.SIGCONT)
    say(f'members {stopped} continued (20 s)')
    for t in threads:
        t.join(200)
    call('after: stat, kept bytes', os.stat, path)
    call('after: fsync', os.fsync, fd)
    call('after: close', os.close, fd)
    open_read('after: second mount', b.path / 'dirty')
    for line in a.text().splitlines():
        if 'reply-eio' in line:
            say('  A log:', line[:200])


def ebusy():
    a = mount(1, 'a')
    before = sys.argv[1] == 'ebusy'  # `ebusy-first`: the stop comes before the cluster's first create
    if before:
        put(a.path / 'pre', b'before\n')
        (a.path / 'predir').mkdir()
    stop()
    path = a.path / 'f'
    fd, err = call('create with group 2 stopped', os.open, path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    cont()
    if not err:
        os.close(fd)
        say('NOTRUN: create() succeeded in this cluster')
        return
    time.sleep(20)
    raft('after the members returned')
    call('stat of the failed name', os.stat, path)
    for n in range(4):
        fd, err = call(f'retry {n + 1}: create a new name', os.open, a.path / f'r{n}',
                       os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        if not err:
            os.close(fd)
        call(f'retry {n + 1}: stat of that name', os.stat, a.path / f'r{n}')
        time.sleep(5)
    call('create the first name again', put, path, REC)
    call('mkdir', os.mkdir, a.path / 'd-after')
    call('create in the new dir', put, a.path / 'd-after' / 'g', REC)
    if before:
        call('create in the old dir', put, a.path / 'predir' / 'g', REC)

    def append():
        fd = os.open(a.path / 'pre', os.O_WRONLY | os.O_APPEND)
        try:
            os.write(fd, b'after\n')
            os.fsync(fd)
        finally:
            os.close(fd)
    if before:
        call('append + fsync to an existing file', append)
        call('read it', read_all, a.path / 'pre')
    c = mount(2, 'fresh')
    call('fresh mount: create', put, c.path / 'from-fresh', REC)
    call('fresh mount: stat of the failed name', os.stat, c.path / 'f')
    time.sleep(120)
    call('150 s later: create', put, a.path / 'late', REC)
    raft('at the end')
    for i in range(1, 7):
        hits = [l for l in (cluster.dir / f'n{i}.log').read_text(errors='replace').splitlines()
                if re.search(r'group[= ]0\b.*(leader|became|step|term)', l)]
        for line in hits[-6:]:
            say(f'  n{i}:', line[:200])


try:
    form()
    {'umount': umount, 'ebusy': ebusy, 'ebusy-first': ebusy, 'return30': return30,
     'outage': lambda: outage(False), 'outage-closed': lambda: outage(True),
     **{f'stat-{d}': (lambda d=d: statbound(d)) for d in ('first', '0', '45')},
     'moment-a3': lambda: moment((3,)), 'moment-a4': lambda: moment((4,)), 'moment-b': lambda: moment((3, 4))}[sys.argv[1]]()
finally:
    for i in (3, 4):
        try:
            cluster.procs[i].send_signal(signal.SIGCONT)
        except Exception:
            pass
    for m in list(mounts):
        m.close()
    cluster.stop_all()
    say(f'run directory {cluster.dir}')
