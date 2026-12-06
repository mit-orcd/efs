#!/usr/bin/env python3
"""K171/D64, mounted: write(), fsync() and close() have no 30 s total; they end for lack of progress.

    python3 tests/test_k171_cap_removed.py slow|stopped|slowroom|slowqueue|onedown

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd) and efs-fuse mounts; the legs run side by side. Every leg's result and duration is printed before anything is asserted, so a run on a build with the cap shows
what that build answers.

slow     Every member answers a fragment PUT only after 20 s (EFS_FAULT_DEST_FILE `slow:20000 put`), so no wait is
         longer than that. Three files are closed, each on its own mount, and written again while the first uploads are
         out: that close() (its REPORT uploads the held units again), an fsync() and an O_SYNC write() each need two
         uploads in turn, 40 s in all. So does an O_APPEND|O_SYNC write() behind another descriptor's. Wanted: each of
         the four succeeds after more than 30 s, and another mount reads every byte. With the cap: -1 at 30 s.
stopped  Evidence, not a gate row. All three members are SIGSTOPped; one mount has the smallest write cache (32 MiB).
         On it an O_NONBLOCK write() loop, then a blocking one, a close() of a file the pressure drain holds and a writer
         that is SIGKILLed in a write(), one earlier write() of it returned on the silent cluster (its exit has bytes to
         flush); on a second mount, with nothing in their way, fsync() and close(). Asserted: the errnos (EIO; EAGAIN
         for O_NONBLOCK); that each failing call ends 28 to 34 s after the last progress (the failing write() itself,
         not the loop of them); and, once the members are back and one fsync() succeeded, that the second mount reads
         every piece whose write() returned and nothing of the one that failed (D53).
slowroom Evidence. The 32 MiB cache, every fragment PUT answered after 8 s: blocking write()s wait for room behind
         uploads that progress, one of them for more than 30 s, and all succeed. With the cap: -1 EAGAIN at 30 s.
slowqueue
         Evidence. As slowroom with a second blocking writer on another file, begun once the first one waits for room,
         so it queues behind the first one's drain: every write() of both returns its count. The longest call of each is
         printed.
onedown  Evidence. Member 3 is SIGKILLed first: write(), O_SYNC write(), fsync() and close() succeed.

From the daemons' start on, a run has one bound (200 s times the harness's slow factor). Skipped (NOTRUN, exit 0)
without /dev/fuse, fusermount3 or efs-fuse. K171_KEEP=1 keeps the work directory."""
import errno
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

KB, MB = 1024, 1 << 20
OFF, LEN, PIECE = 80 * KB, 96 * KB, 128 * KB
SLOW_MS, CAP_S, BOUND_S = 20000, 30.0, 200
ROOM_SLOW_MS, ROOM_WRITES = 8000, 232
KILL_WRITER = '''
import os, sys
fd = os.open(sys.argv[1], os.O_WRONLY)
print('open', flush=True)
sys.stdin.readline()
os.pwrite(fd, bytes(128 * 1024), 0)
print('dirty', flush=True)
sys.stdin.readline()
for i in range(1, 64):
    print('call', flush=True)
    os.pwrite(fd, bytes(128 * 1024), i * 128 * 1024)
'''


class Leg(threading.Thread):
    """One application call on its own thread: what it returned or which errno, and after how long."""

    def __init__(self, name, call):
        super().__init__(daemon=True)
        self.name_, self.call, self.got, self.seconds = name, call, None, None
        self.start()

    def run(self):
        began = time.monotonic()
        try:
            self.got = self.call()
        except OSError as e:
            self.got = errno.errorcode.get(e.errno, str(e.errno))
        self.seconds = time.monotonic() - began


def report(mode, legs):
    for leg in legs:
        leg.join()
        print(f'K171 cap removed [{mode}] {leg.name_}: {leg.got} after {leg.seconds:.2f} s', flush=True)


def until(seen, what):
    end = time.monotonic() + 30 * k.SLOW
    while not seen():
        assert time.monotonic() < end, f'setup: no {what}'
        time.sleep(0.05)


def new(path, flags=0):
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | flags, 0o644)


def slow(c, m, faults):
    names = ('close', 'fsync', 'osync')
    # A mount per file: one mount's calls would share its upload connections and start their uploads one after another.
    mounts = {n: k.Mount(c, 1 + i % 3, n, env=c.env) for i, n in enumerate(names)}
    a = {n: k.cached(new(mounts[n].path / n)) for n in names}
    b = {n: os.open(mounts[n].path / n, os.O_WRONLY | (os.O_SYNC if n == 'osync' else 0)) for n in names}
    ap = {n: os.open(m.path / 'append', os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_SYNC, 0o644) for n in (1, 2)}
    first = {n: os.urandom(LEN) for n in names}
    second = {n: os.urandom(LEN) for n in names}

    def puts():
        return sum(c.log(i).count('fault: EFS_FAULT_DEST_FILE slow') for i in (1, 2, 3))

    for f in faults.values():
        f.write_text(f'slow:{SLOW_MS} put\n')
    for n in names:
        assert os.pwrite(a[n], first[n], OFF) == LEN
    closes = {n: Leg(f'close of {n}', lambda n=n: os.close(a[n])) for n in names}
    # Each flush is two chunks of three fragments, and the hook logs before it sleeps: all three are uploading.
    until(lambda: puts() >= 18, 'first uploads of all three files')
    assert all(leg.is_alive() for leg in closes.values()), 'setup: a close ended before the second write'
    # The second write of a file: held units for the close under way, and work for fsync() and the O_SYNC write().
    for n in ('close', 'fsync'):
        assert os.pwrite(b[n], second[n], OFF) == LEN
    legs = [Leg('fsync', lambda: os.fsync(b['fsync'])),
            Leg('osync write', lambda: os.pwrite(b['osync'], second['osync'], OFF))]
    head, tail = os.urandom(PIECE // 2), os.urandom(PIECE // 2)
    before = puts()
    legs.append(Leg('first append osync write', lambda: os.write(ap[1], head)))
    until(lambda: puts() >= before + 3, 'upload of the first append')
    legs.append(Leg('second append osync write', lambda: os.write(ap[2], tail)))
    legs += closes.values()
    report('slow', legs)
    for f in faults.values():
        f.unlink()
    assert [leg.got for leg in legs] == [None, LEN, len(head), len(tail), None, None, None], \
        'a call that was progressing failed'
    short = [leg.name_ for leg in (legs[0], legs[1], legs[3], closes['close']) if leg.seconds <= CAP_S]
    assert not short, f'setup: {short} did not need more than the old cap'
    for fd in (*b.values(), *ap.values()):
        os.close(fd)
    other = k.Mount(c, 2, 'other')
    for n in names:
        assert (other.path / n).read_bytes() == bytes(OFF) + second[n], f'{n}: another mount reads other bytes'
    assert (other.path / 'append').read_bytes() == head + tail, 'append: another mount reads other bytes'


def writes(fd, at, limit):
    """128 KiB write()s from offset 0 until one fails; at: the running call's start, calls returned, last duration."""
    def call():
        for i in range(limit):
            at['since'] = time.monotonic()
            try:
                assert os.pwrite(fd, bytes([i % 250 + 1]) * PIECE, i * PIECE) == PIECE  # piece i is marked i
            finally:
                took = time.monotonic() - at['since']
                at['longest'] = max(at['longest'], took)
                at['last'] = took
            at['done'] += 1
        return 'all written'
    return call


def calls():
    return {'since': time.monotonic(), 'done': 0, 'last': 0.0, 'longest': 0.0}


def blocked(leg, at):
    until(lambda: time.monotonic() - at['since'] > 2 or not leg.is_alive(), 'write() that waits')
    assert leg.is_alive(), f'setup: no write() had to wait ({leg.got})'


def said(mode, name, at):
    print(f'K171 cap removed [{mode}] {name}: {at["done"]} calls returned, the last ran {at["last"]:.2f} s, '
          f'the longest {at["longest"]:.2f} s', flush=True)


def stopped(c, m, faults):
    aside = k.Mount(c, 1, 'aside', env=c.env)  # the default cache: no drain of another call is in its way
    alone = {n: new(aside.path / f'{n}-alone') for n in ('close', 'fsync')}
    append = new(aside.path / 'append-alone', os.O_APPEND)
    behind = new(m.path / 'close-behind')  # on the small cache, made first: the pressure drain takes it first
    full = new(m.path / 'full')
    nonblock = new(m.path / 'nonblock', os.O_NONBLOCK)
    os.close(new(m.path / 'killed'))
    # It opens its file now: a silent cluster answers no open().
    victim = subprocess.Popen([sys.executable, '-c', KILL_WRITER, str(m.path / 'killed')],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert victim.stdout.readline() == b'open\n'
    for i in (1, 2, 3):
        c.procs[i].send_signal(signal.SIGSTOP)
    try:
        victim.stdin.write(b'dirty\n')
        victim.stdin.flush()
        # One write() that returns, before any other call fills the cache: the process has bytes only its mount holds.
        assert victim.stdout.readline() == b'dirty\n'
        for fd in (*alone.values(), behind):
            assert os.pwrite(fd, os.urandom(LEN), OFF) == LEN
        at = {n: calls() for n in ('nonblock write', 'blocking write')}
        # The O_NONBLOCK writer is the first to wait for room: that wait's refusal is the one that is -EAGAIN.
        legs = [Leg('nonblock write', writes(nonblock, at['nonblock write'], 320))]
        blocked(legs[0], at['nonblock write'])
        at['blocking write']['since'] = time.monotonic()  # blocked() times its running call, not the setup
        legs.append(Leg('blocking write', writes(full, at['blocking write'], 320)))
        blocked(legs[1], at['blocking write'])
        legs += [Leg('fsync alone', lambda: os.fsync(alone['fsync'])),
                 Leg('close alone', lambda: os.close(alone['close'])),
                 Leg('append write', lambda: os.write(append, os.urandom(LEN))),
                 Leg('close behind a drain', lambda: os.close(behind))]
        victim.stdin.write(b'go\n')
        victim.stdin.flush()
        assert victim.stdout.readline() == b'call\n'
        time.sleep(2)  # the forced condition: the process is inside a write() that has nowhere to go
        assert victim.poll() is None, 'setup: the victim ended before the kill'
        victim.kill()
        # Its own leg: waited for after the others, it could not be seen to be gone before them.
        gone = Leg('killed writer, until gone', lambda: victim.wait(timeout=120 * k.SLOW))
        report('stopped', legs + [gone])
        for name, a in at.items():
            said('stopped', name, a)
        assert [leg.got for leg in legs] == ['EAGAIN', 'EIO', 'EIO', 'EIO', 'EIO', 'EIO'], 'errno on a silent cluster'
        # D64: each call fails one no-progress budget after the cluster's last answer (the members were stopped
        # moments before every call began), not two: write(), O_APPEND write(), fsync() and close().
        # The write legs are loops: the failing call is the last one, not the whole leg.
        took = {leg.name_: at[leg.name_]['last'] if leg.name_ in at else leg.seconds for leg in legs}
        late = [(n, round(t, 1)) for n, t in took.items() if not 28 <= t <= 34]
        assert not late, f'a call did not fail about {CAP_S:.0f} s after the last progress: {late}'
    finally:
        for i in (1, 2, 3):
            c.procs[i].send_signal(signal.SIGCONT)
    # D53: a write() that failed has no effect, later either. The cluster is back: publish what the mount holds,
    # and the second mount must not see the call that failed (piece `done` of the blocking writer) or any byte
    # that is neither a hole nor its own piece.
    synced = False
    for _ in range(2):
        try:
            os.fsync(full)
            synced = True
            break
        except OSError:
            pass
    assert synced, 'setup: no fsync() of the blocking writer succeeded after the members were back'
    other = k.Mount(c, 2, 'other', env=c.env)
    seen = (other.path / 'full').read_bytes()
    done = at['blocking write']['done']
    assert len(seen) <= done * PIECE, f'the write() that failed was stored: {len(seen)} bytes, {done} calls returned'
    wrong = [i for i in range(len(seen) // PIECE) if set(seen[i * PIECE:(i + 1) * PIECE]) - {0, i % 250 + 1}]
    assert not wrong, f'pieces with bytes of no write(): {wrong[:4]}'
    # D53 the other way: every write() that returned is stored and readable on the other mount.
    assert len(seen) >= done * PIECE, f'{done} calls returned, the second mount reads {len(seen)} bytes'
    lost = [i for i in range(done) if seen[i * PIECE:(i + 1) * PIECE] != bytes([i % 250 + 1]) * PIECE]
    assert not lost, f'write()s that returned but are not stored: {lost[:4]}'
    print(f'K171 cap removed [stopped]: {done} calls returned, the second mount reads {len(seen)} bytes, none of the failed call',
          flush=True)


def slowroom(c, m, faults):
    fd = new(m.path / 'full')
    for f in faults.values():
        f.write_text(f'slow:{ROOM_SLOW_MS} put\n')
    at = calls()
    legs = [Leg('blocking writes', writes(fd, at, ROOM_WRITES))]
    report('slowroom', legs)
    said('slowroom', 'blocking write', at)
    for f in faults.values():
        f.unlink()
    assert legs[0].got == 'all written', 'a write() that waited for room behind progressing uploads failed'
    assert at['longest'] > CAP_S, 'setup: no write() needed more than the old cap'
    os.close(fd)
    assert (m.path / 'full').stat().st_size == ROOM_WRITES * PIECE


def slowqueue(c, m, faults):
    fds = [new(m.path / n) for n in ('first', 'second')]
    for f in faults.values():
        f.write_text(f'slow:{ROOM_SLOW_MS} put\n')
    at = [calls(), calls()]
    legs = [Leg('first writer', writes(fds[0], at[0], ROOM_WRITES))]
    blocked(legs[0], at[0])
    at[1]['since'] = time.monotonic()
    legs.append(Leg('second writer', writes(fds[1], at[1], ROOM_WRITES)))
    report('slowqueue', legs)
    for name, a in zip(('first writer', 'second writer'), at):
        said('slowqueue', name, a)
    for f in faults.values():
        f.unlink()
    assert [leg.got for leg in legs] == ['all written'] * 2, 'a write() that waited for room behind progressing uploads failed'
    for fd, name in zip(fds, ('first', 'second')):
        os.close(fd)
        assert (m.path / name).stat().st_size == ROOM_WRITES * PIECE


def onedown(c, m, faults):
    fds = {n: new(m.path / n, os.O_SYNC if n == 'osync' else 0) for n in ('plain', 'osync')}
    c.stop(3, signal.SIGKILL)
    data = os.urandom(4 * MB)
    legs = [Leg('write', lambda: os.pwrite(fds['plain'], data, 0))]
    report('onedown', legs)
    legs += [Leg('fsync', lambda: os.fsync(fds['plain']))]
    report('onedown', legs[-1:])
    legs += [Leg('close', lambda: os.close(fds['plain']))]
    report('onedown', legs[-1:])
    legs += [Leg('osync write', lambda: os.pwrite(fds['osync'], data, 0))]
    report('onedown', legs[-1:])
    assert [leg.got for leg in legs] == [len(data), None, None, len(data)], 'a call failed with one member down'
    os.close(fds['osync'])
    assert (m.path / 'plain').read_bytes() == data


def main():
    cases = {'slow': slow, 'stopped': stopped, 'slowroom': slowroom, 'slowqueue': slowqueue, 'onedown': onedown}
    if len(sys.argv) != 2 or sys.argv[1] not in cases:
        sys.exit(__doc__.split('\n\n')[1])
    mode = sys.argv[1]
    for b in (k.EFSD, k.MGMT):
        if not b.exists():
            sys.exit(f'{b} missing: run make first')
    if not k.fuse_ok():
        print('K171 cap removed: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
        return
    work = Path(tempfile.mkdtemp(prefix='efs-k171-cap-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    faults = {i: work / f'fault-n{i}' for i in (1, 2, 3)}
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed = []

    def body():
        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            extra = {'EFS_DCACHE_HARD_BYTES': str(32 * MB)} if mode in ('stopped', 'slowroom', 'slowqueue') else {}
            cases[mode](c, k.Mount(c, 1, 'mnt', env={**c.env, **extra}), faults)
        except BaseException as e:
            failed.append(e)

    ok = False
    try:
        th = threading.Thread(target=body, daemon=True)  # daemon: a call hung in the mount cannot keep us alive
        th.start()
        th.join(BOUND_S * k.SLOW)
        assert not th.is_alive(), f'hung: no result within {BOUND_S * k.SLOW} s'
        if failed:
            raise failed[0]
        ok = True
        print(f'K171 cap removed [{mode}]: PASS', flush=True)
    finally:
        for f in faults.values():
            f.unlink(missing_ok=True)
        for p in c.procs.values():
            p.send_signal(signal.SIGCONT)
        c.stop_all()
        if ok and not os.environ.get('K171_KEEP'):
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f'kept {work}', file=sys.stderr)


if __name__ == '__main__':
    main()
