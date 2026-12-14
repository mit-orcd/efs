#!/usr/bin/env python3
"""K397: what happens to the bytes of an fsync() that returned EIO. Six members, mounts A (member 1) and B (member 2).
Members 3 and 4 are stopped, so group 2 has no quorum and a new file's mirror stays pending; then they are continued.
Build first, from the tree's top: scripts/evidence/k397/timed.py . && scripts/evidence/k397/exchanges.py .
&& make efsd efs-fuse efs-mgmt tests/faults/efsd; run with EFS_STORE_ROOT and EFS_MOUNT_ROOT set. With the argument `more`: only the two later cases."""
import calendar, os, re, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path('tests').resolve()))
import k33_daemons as k

env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
QUIET = 60
REC = b'record-1\n'
cluster = k.Cluster(Path(tempfile.mkdtemp(prefix='efs-k397-eio-')), 'cluster', list(range(1, 7)), env)
mounts = []
T0 = time.time()


def say(*what):
    print(f'{time.time() - T0:7.1f}', *what, flush=True)


def call(label, fn, *args):
    start = time.monotonic()
    try:
        got, res = fn(*args), 'ok'
    except OSError as err:
        got, res = None, f'errno {err.errno}'
    shown = got.st_size if isinstance(got, os.stat_result) else got
    say(f'  {label}: {res}{"" if shown is None else f" -> {shown!r}"} ({time.monotonic() - start:.1f} s)')
    return got


def read_all(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.pread(fd, 65536, 0)
    finally:
        os.close(fd)


def lose(stop=(3, 4)):
    k.place_leaders(cluster, 1, groups=(0,))
    k.place_leaders(cluster, 3, groups=(2,))
    for i in stop:
        cluster.procs[i].send_signal(signal.SIGSTOP)


def heal(stopped=(3, 4)):
    for i in stopped:
        cluster.procs[i].send_signal(signal.SIGCONT)
    say(f'  members {stopped} continued')
    return time.time()


def mount_log(a, ino, healed):
    """What mount A did for this file with no call made on it, seconds after the members were continued."""
    out, sent, published = [], [], []
    for line in open(a.logp, errors='replace'):
        pub = re.match(r'(\d+-\d+-\d+T\d+:\d+:\d+)(\.\d+)Z report-irec ino=(\d+) size=(\d+) .* rc=0', line)
        if pub and pub[3] == str(ino) and pub[4] != '0':
            when = calendar.timegm(time.strptime(pub[1], '%Y-%m-%dT%H:%M:%S')) + float(pub[2]) - healed
            published.append(f'{when:+.1f}s size={pub[4]}')
        got = re.match(r'(\d+-\d+-\d+T\d+:\d+:\d+)(\.\d+)Z k397[tx] tid=\d+ (.*)', line)
        if not got:
            continue
        at = calendar.timegm(time.strptime(got[1], '%Y-%m-%dT%H:%M:%S')) + float(got[2]) - healed
        rest = got[3]
        if rest.startswith(f'admit-end ino={ino} '):
            out.append(f'{at:+.1f}s {rest.split(" ", 2)[2]}')
        elif 'cmd=' in rest and at > 0 and ' rc=0 ' in rest:
            sent.append(re.search(r'cmd=(\d+)', rest)[1])
    say(f'  A published ino {ino} (from the continue): {published}')
    say(f'  A admissions of ino {ino} (from the continue): {out[-8:]}')
    say(f'  A raft commands answered OK after the continue: {sorted(set(sent), key=int)}')


def after(a, b, name, ino, healed):
    time.sleep(QUIET)
    say(f'  no call on the file for {QUIET} s')
    mount_log(a, ino, healed)


def begin(a, name, flags=0):
    """Creates the file with group 2 stopped. A create can itself answer EBUSY then: continue the members and try
    another name. In the runs so far a cluster that did this never stopped, so a new run is what helps."""
    for again in range(6):
        lose()
        path = a.path / f'{name}{again or ""}'
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | flags, 0o600)
            break
        except OSError as err:
            say(f'  create: errno {err.errno}, starting over')
            heal()
            cluster.wait_voters([2, 3, 4], lambda i, v: v[2] == (1, 14))
            time.sleep(5)
    else:
        raise SystemExit('create() kept answering EBUSY; run again')
    ino = os.fstat(fd).st_ino
    say(f'  created {path.name} ino {ino} with group 2 stopped')
    return fd, ino, path.name


def seen(a, b, name, when):
    call(f'{when}: A stat size', os.stat, a.path / name)
    call(f'{when}: B stat size', os.stat, b.path / name)
    call(f'{when}: B open+read', read_all, b.path / name)


try:
    for node in (1, 2, 3):
        cluster.start(node, join=None if node == 1 else 1, quota='1G')
    cluster.wait_members([1, 2, 3], 3)
    for node in (4, 5, 6):
        cluster.start(node, join=1)
        cluster.wait_members(list(range(1, node + 1)), node)
    cluster.wait_voters([1, 2, 3], lambda i, v: v[0] == (1, 7))
    cluster.wait_voters([2, 3, 4], lambda i, v: v[2] == (1, 14))
    for node, name in ((1, 'a'), (2, 'b')):
        mounts.append(k.Mount(cluster, node, name, env=dict(cluster.env, EFS_DCACHE_TRACE='1')))
    a, b = mounts

    if sys.argv[1:] == ['more']:
        say('CASE closed, and the release runs while the members are still stopped')
        fd, ino, name = begin(a, 'released')
        call('write', os.write, fd, REC)
        call('fsync', os.fsync, fd)
        call('close', os.close, fd)
        time.sleep(90)
        healed = heal()
        time.sleep(QUIET)
        say(f'  no call on the file for {QUIET} s, the release long done')
        mount_log(a, ino, healed)
        seen(a, b, name, 'bytes')
        mount_log(a, ino, healed)

        say('CASE O_APPEND: write() returned, fsync() failed, the program retries when the members are back')
        fd = os.open(a.path / 'applog', os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_APPEND, 0o600)
        call('write record 0, healthy', os.write, fd, b'record-0\n')
        call('fsync, healthy', os.fsync, fd)
        call('write record 1, healthy', os.write, fd, REC)
        lose((2, 3))
        call('fsync of record 1', os.fsync, fd)
        heal((2, 3))
        time.sleep(5)
        call('program retry: write record 1 again', os.write, fd, REC)
        call('fsync', os.fsync, fd)
        seen(a, b, 'applog', 'bytes')
        os.close(fd)
        raise SystemExit(0)

    say('CASE held open')
    fd, ino, name = begin(a, 'held')
    call('write', os.write, fd, REC)
    call('fsync', os.fsync, fd)
    call('fsync again, members still stopped', os.fsync, fd)
    call('A stat size', os.stat, a.path / name)
    call('B stat size', os.stat, b.path / name)
    after(a, b, name, ino, heal())
    call('next fsync on the same descriptor', os.fsync, fd)
    seen(a, b, name, 'bytes')
    os.close(fd)

    say('CASE closed after the EIO')
    fd, ino, name = begin(a, 'closed')
    call('write', os.write, fd, REC)
    call('fsync', os.fsync, fd)
    call('close', os.close, fd)
    after(a, b, name, ino, heal())
    seen(a, b, name, 'bytes')

    say('CASE O_APPEND retried')
    fd, ino, name = begin(a, 'append', os.O_APPEND)
    call('write record', os.write, fd, REC)
    call('fsync', os.fsync, fd)
    call('program retry: write the record again', os.write, fd, REC)
    healed = heal()
    call('fsync after the retry', os.fsync, fd)
    seen(a, b, name, 'bytes')
    os.close(fd)

    say('CASE existing file, O_APPEND, members 2 and 3 stopped (neither group has a quorum)')
    fd = os.open(a.path / 'log', os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_APPEND, 0o600)
    call('write record 0, healthy', os.write, fd, b'record-0\n')
    call('fsync, healthy', os.fsync, fd)
    lose((2, 3))
    call('write record', os.write, fd, REC)
    call('fsync', os.fsync, fd)
    call('program retry: write the record again', os.write, fd, REC)
    call('fsync after the retry, members still stopped', os.fsync, fd)
    heal((2, 3))
    time.sleep(5)
    call('fsync', os.fsync, fd)
    seen(a, b, 'log', 'bytes')
    os.close(fd)
finally:
    for i in (2, 3, 4):
        try:
            cluster.procs[i].send_signal(signal.SIGCONT)
        except Exception:
            pass
    for m in mounts:
        m.close()
    cluster.stop_all()
    say(f'run directory {cluster.dir}')
