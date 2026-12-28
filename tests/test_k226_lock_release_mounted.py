#!/usr/bin/env python3
"""K226: a process's fcntl() record locks are gone when it closes any descriptor of the file, exits or is killed.

Three loopback daemons (tests/faults/efsd, for the list of queued lock waiters) and two efs-fuse mounts. Holder A and
waiter B are processes. B is blocked in fcntl(F_SETLKW), on A's mount or on the second one, when A
  close   closes its only descriptor            second  closes a descriptor of a second open(), the first stays open
  dup     closes a dup() of its descriptor      exit    ends without closing        kill  gets SIGKILL
and B's call returns 0. The time from A's call (or the signal) to B's return is printed per case. Then, on both mounts:
a forked child's close() and exit leave the parent's locks; a close() of a descriptor that also holds flock() removes
the record lock only, the flock() goes with the last close; a lock partly unlocked goes whole; a close() beside a
thread blocked in F_SETLKW removes the held locks and leaves the wait.

  test_k226_lock_release_mounted.py          one round of each (make test-long)
Environment: EFS_K226_ROUNDS (20 for the evidence run), EFS_K226_WAIT_S (how long B may take, 20),
EFS_K226_REPORT=1 (count the blocked rounds instead of failing; the other cases are skipped).
"""
import errno, fcntl, os, select, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path


def take(fd, start=0, length=0):
    """Non-blocking record lock: 'got' (and given back) or the errno name."""
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, length, start)
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))
    fcntl.lockf(fd, fcntl.LOCK_UN, length, start)
    return 'got'


def holder(path, how):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    other = os.open(path, os.O_RDWR) if how == 'second' else os.dup(fd) if how == 'dup' else None
    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print('locked', flush=True)
    sys.stdin.readline()
    if how == 'close':
        os.close(fd)
    elif how in ('second', 'dup'):
        os.close(other)
    elif how == 'exit':
        os._exit(0)
    time.sleep(600)


def waiter(path):
    fd = os.open(path, os.O_RDWR)
    print('open', flush=True)
    fcntl.lockf(fd, fcntl.LOCK_EX)
    print('granted', flush=True)
    os._exit(0)


def child(mode, *args):
    return subprocess.Popen([sys.executable, __file__, mode, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, bufsize=1)


def line(p, limit):
    return p.stdout.readline().strip() if select.select([p.stdout], [], [], limit)[0] else ''


def end(p):
    if p.poll() is None:
        p.kill()
    p.wait(timeout=60)


def main():
    if sys.argv[1:2] == ['holder']:
        return holder(*sys.argv[2:])
    if sys.argv[1:2] == ['waiter']:
        return waiter(*sys.argv[2:])
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import k33_daemons as k
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    rounds = int(os.environ.get('EFS_K226_ROUNDS', '1'))
    limit = float(os.environ.get('EFS_K226_WAIT_S', '20')) * k.SLOW
    report = os.environ.get('EFS_K226_REPORT') == '1'
    with tempfile.TemporaryDirectory(prefix='efs-k226-m-', dir=os.environ.get('TMPDIR')) as w:
        work = Path(w)
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = k.run_transport(env)
        k.EFSD = k.root / 'tests/faults/efsd'
        assert k.EFSD.exists(), 'run: make tests/faults/efsd'
        c = k.Cluster(work, 'c', (1, 2, 3), env)
        procs = []

        def queued():
            n = 0
            for i in (1, 2, 3):
                try:
                    n += int((work / f'w{i}').read_text().splitlines()[0].split('=')[1])
                except (FileNotFoundError, IndexError):
                    pass
            return n

        def parked(p, same, before):
            """B's call is waiting: queued on the server (second mount), or its FUSE request is unanswered."""
            until = time.monotonic() + 30 * k.SLOW
            while True:
                if same:
                    if 'request_wait_answer' in Path(f'/proc/{p.pid}/wchan').read_text():
                        break
                elif queued() > before:
                    break
                assert time.monotonic() < until and p.poll() is None, 'B never blocked in F_SETLKW'
                time.sleep(0.002)
            assert not select.select([p.stdout], [], [], 0)[0], 'B was granted while A held the lock'

        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_LOCK_WAITERS_FILE': str(work / f'w{i}')})
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            blocked = 0
            for where, m in (('second mount', b), ('same mount', a)):
                for how in ('close', 'second', 'dup', 'exit', 'kill'):
                    took = []
                    for r in range(rounds):
                        name = f'{how}-{m.path.name}-{r}'
                        h = child('holder', str(a.path / name), how)
                        procs.append(h)
                        assert line(h, 30 * k.SLOW) == 'locked'
                        before = queued()
                        p = child('waiter', str(m.path / name))
                        procs.append(p)
                        assert line(p, 30 * k.SLOW) == 'open'
                        parked(p, m is a, before)
                        began = time.monotonic()
                        if how == 'kill':
                            h.send_signal(signal.SIGKILL)
                        else:
                            h.stdin.write('go\n')
                            h.stdin.flush()
                        got = line(p, limit)
                        if got == 'granted':
                            took.append(time.monotonic() - began)
                        else:
                            blocked += 1
                            assert report, f'{where}, {how}, round {r}: B still blocked after {limit:.0f} s'
                        if how in ('close', 'second', 'dup'):
                            assert h.poll() is None, 'A ended: the release was not the close()'
                        end(h)
                        if got != 'granted':
                            # nothing but the end of the mount may answer it: leave it for the cleanup
                            continue
                        assert p.wait(timeout=60) == 0
                    took.sort()
                    figures = (f'granted {len(took)} of {rounds}' +
                               (f', {took[0] * 1000:.0f} / {took[len(took) // 2] * 1000:.0f} / {took[-1] * 1000:.0f} ms '
                                f'(least / middle / most)' if took else f', none within {limit:.0f} s'))
                    print(f'K226 {where}, A {how}: {figures}', flush=True)
            if report:
                print(f'K226 blocked rounds: {blocked} of {10 * rounds}', flush=True)
                return

            for where, m in (('second mount', b), ('same mount', a)):
                name = f'extra-{m.path.name}'
                fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
                probe = os.open(m.path / name, os.O_RDWR)

                def theirs(start=0, length=0):
                    """What another process gets for a non-blocking record lock now. It uses the inherited descriptor: on
                    a mount where a thread waits in F_SETLKW on the file, a further open() fails (not K226)."""
                    r, wr = os.pipe()
                    pid = os.fork()
                    if not pid:
                        os.write(wr, take(probe, start, length).encode())
                        os._exit(0)
                    os.close(wr)
                    got = os.read(r, 32).decode()
                    os.close(r)
                    os.waitpid(pid, 0)
                    return got

                # A forked child that took no lock: its close() and its exit remove nothing of the parent's.
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                pid = os.fork()
                if not pid:
                    os.close(fd)
                    os._exit(0)
                assert os.waitpid(pid, 0)[1] == 0
                assert theirs() == 'EAGAIN', f'{where}: a forked child\'s close() removed the parent\'s lock'
                # flock() and a record lock on one file; a FLUSH removes the record lock only.
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.close(os.dup(fd))
                assert theirs() == 'got', f'{where}: close() of a dup() kept the record lock'
                try:
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    raise AssertionError(f'{where}: close() of a dup() removed the flock() lock')
                except OSError as e:
                    assert e.errno == errno.EAGAIN, e
                os.close(fd)
                until = time.monotonic() + limit
                while True:
                    try:
                        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError as e:
                        assert e.errno == errno.EAGAIN and time.monotonic() < until, e
                        time.sleep(0.01)  # RELEASE follows the last close() without the caller waiting for it
                fcntl.flock(probe, fcntl.LOCK_UN)
                # A lock partly unlocked goes whole at close().
                fd = os.open(a.path / name, os.O_RDWR)
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, 0)
                fcntl.lockf(fd, fcntl.LOCK_UN, 50, 0)
                os.close(fd)
                assert theirs(0, 100) == 'got', f'{where}: after a partial F_UNLCK, close() left a lock'
                # close() beside a thread of A blocked in F_SETLKW on a range the second mount holds.
                fd = os.open(a.path / name, os.O_RDWR)
                h = child('holder-range', str(b.path / name))
                procs.append(h)
                assert line(h, 30 * k.SLOW) == 'locked'
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, 0)
                before = queued()
                t = threading.Thread(target=fcntl.lockf, args=(fd, fcntl.LOCK_EX, 100, 500), daemon=True)
                t.start()
                until = time.monotonic() + 30 * k.SLOW
                while queued() <= before:
                    assert time.monotonic() < until and t.is_alive(), f'{where}: the thread never queued'
                    time.sleep(0.002)
                began = time.monotonic()
                os.close(os.dup(fd))
                took = time.monotonic() - began
                assert theirs(0, 100) == 'got', f'{where}: close() beside a blocked thread kept the held lock'
                assert t.is_alive() and took < 5 * k.SLOW, (t.is_alive(), took)
                end(h)
                t.join(limit)
                assert not t.is_alive(), f'{where}: the thread was not granted after the holder ended'
                assert theirs(500, 100) == 'EAGAIN'
                os.close(fd)
                assert theirs(500, 100) == 'got', f'{where}: a lock granted before that close() stayed'
                os.close(probe)
                print(f'K226 {where}: fork, flock beside fcntl, partial unlock, close() beside a blocked thread '
                      f'({took * 1000:.0f} ms): PASS', flush=True)
            print('K226 record locks at close, mounted: PASS', flush=True)
        finally:
            c.stop_all()  # ending the daemons answers a request a blocked process sits in
            for p in procs:
                end(p)


if __name__ == '__main__':
    if sys.argv[1:2] == ['holder-range']:
        fd_ = os.open(sys.argv[2], os.O_RDWR)
        fcntl.lockf(fd_, fcntl.LOCK_EX, 100, 500)
        print('locked', flush=True)
        time.sleep(600)
    else:
        main()
