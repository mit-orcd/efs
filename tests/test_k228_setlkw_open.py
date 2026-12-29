#!/usr/bin/env python3
"""K228: a process waiting in fcntl(F_SETLKW) holds up no other call on its mount.

Three loopback daemons (tests/faults/efsd, for the list of queued lock waiters) and two efs-fuse mounts a and b.
Holder H (a process on mount b) locks byte 0 of a file. Waiter W (a process on mount a) waits for it in F_SETLKW and
is seen queued at a member. Meanwhile a third process C on mount a, beside W's wait, calls
  open(), stat(), pread() and pwrite() on a descriptor opened before W waited, close()
and each returns at once (the limit is a few seconds; the defect was open() = EBUSY after 30 s). Then
  case unlock  H unlocks: W gets the lock;
  case signal  W gets a signal with a handler: its fcntl() returns EINTR, and the lock it asked for is never granted
               to it afterwards: H unlocks and a lock request of a process on mount b and one on mount a are granted;
  case kill    W gets SIGKILL while it waits: after H unlocks, a lock request of a process on mount b and one on mount
               a are granted at once (the member did not keep the dead waiter in front);
  case flock   the same as unlock with flock(LOCK_EX) in place of record locks (it shares the open() path).
Environment: EFS_K228_ROUNDS (rounds per case; 1).
"""
import errno, fcntl, os, select, signal, subprocess, sys, tempfile, time
from pathlib import Path


def holder(path, kind='fcntl'):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    lock = (lambda op: fcntl.flock(fd, op)) if kind == 'flock' else (lambda op: fcntl.lockf(fd, op, 1, 0))
    lock(fcntl.LOCK_EX | fcntl.LOCK_NB)
    print('locked', flush=True)
    sys.stdin.readline()
    lock(fcntl.LOCK_UN)
    print('unlocked', flush=True)
    time.sleep(600)


def waiter(path, kind='fcntl'):
    def stop(*_):
        raise InterruptedError(errno.EINTR, 'signal')
    signal.signal(signal.SIGUSR1, stop)
    fd = os.open(path, os.O_RDWR)
    print('open', flush=True)
    try:
        if kind == 'flock':
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            fcntl.lockf(fd, fcntl.LOCK_EX, 1, 0)
        print('granted', flush=True)
    except InterruptedError:
        print('EINTR', flush=True)
    except OSError as e:
        print(errno.errorcode.get(e.errno, str(e.errno)), flush=True)
    time.sleep(600)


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
    rounds = int(os.environ.get('EFS_K228_ROUNDS', '1'))
    limit = 20 * k.SLOW
    quick = 3 * k.SLOW  # "at once": the defect took 30 s
    with tempfile.TemporaryDirectory(prefix='efs-k228-', dir=os.environ.get('TMPDIR')) as w:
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

        def timed(what, call):
            began = time.monotonic()
            got = call()
            took = time.monotonic() - began
            assert took < quick, f'{what} took {took:.1f} s while a process waits in F_SETLKW'
            return got, took

        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_LOCK_WAITERS_FILE': str(work / f'w{i}')})
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            for case in ('unlock', 'signal', 'kill', 'flock'):
                took_all, figures = [], []
                for r in range(rounds):
                    name = f'{case}-{r}'
                    kind = 'flock' if case == 'flock' else 'fcntl'
                    h = child('holder', str(b.path / name), kind)
                    procs.append(h)
                    assert line(h, 30 * k.SLOW) == 'locked'
                    before_fd = os.open(a.path / name, os.O_RDWR)  # opened before W waits
                    before = queued()
                    p = child('waiter', str(a.path / name), kind)
                    procs.append(p)
                    assert line(p, 30 * k.SLOW) == 'open'
                    until = time.monotonic() + 30 * k.SLOW
                    while queued() <= before:
                        assert time.monotonic() < until and p.poll() is None, 'W never queued in F_SETLKW'
                        time.sleep(0.002)
                    fd, t = timed('open()', lambda: os.open(a.path / name, os.O_RDWR))
                    figures.append(t)
                    _, t = timed('stat()', lambda: os.stat(a.path / name))
                    figures.append(t)
                    data, t = timed('pwrite()', lambda: os.pwrite(before_fd, b'k228', 0))
                    figures.append(t)
                    data, t = timed('pread()', lambda: os.pread(before_fd, 4, 0))
                    assert data == b'k228', data
                    figures.append(t)
                    _, t = timed('open() O_RDONLY', lambda: os.close(os.open(a.path / name, os.O_RDONLY)))
                    figures.append(t)
                    _, t = timed('close()', lambda: os.close(fd))
                    figures.append(t)
                    _, t = timed('readdir', lambda: os.listdir(a.path))
                    figures.append(t)
                    assert not select.select([p.stdout], [], [], 0)[0], 'W was granted while H held the lock'
                    began = time.monotonic()
                    if case in ('unlock', 'flock'):
                        h.stdin.write('go\n')
                        h.stdin.flush()
                        got = line(p, limit)
                        assert got == 'granted', f'W after the unlock: {got!r}'
                    else:
                        if case == 'kill':
                            p.send_signal(signal.SIGKILL)
                            p.wait(timeout=limit)
                            got = 'EINTR'  # the process is gone; its request must not outlive it
                        else:
                            p.send_signal(signal.SIGUSR1)
                            got = line(p, limit)
                        assert got == 'EINTR', f'W after {case}: {got!r}'
                        h.stdin.write('go\n')
                        h.stdin.flush()
                        assert line(h, limit) == 'unlocked'
                        # W's request must not be granted later: a process on mount b gets the byte at once, and so
                        # does a process on mount a.
                        for where in (b, a):
                            fdb = os.open(where.path / name, os.O_RDWR)
                            pid = os.fork()
                            if not pid:
                                try:
                                    fcntl.lockf(fdb, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0)
                                    os._exit(0)
                                except OSError:
                                    os._exit(1)
                            assert os.waitpid(pid, 0)[1] == 0, f'the {case} request took effect: the byte is held ({where.path.name})'
                            os.close(fdb)
                    took_all.append(time.monotonic() - began)
                    os.close(before_fd)
                    end(p)
                    end(h)
                print(f'K228 {case}: open/stat/pwrite/pread/close/readdir beside a waiter, slowest {max(figures) * 1000:.0f} ms ({rounds} rounds);'
                      f' W resolved in {max(took_all) * 1000:.0f} ms: PASS', flush=True)
            print('K228 F_SETLKW holds up no other call, EINTR on a signal: PASS', flush=True)
        finally:
            c.stop_all()  # ending the daemons answers a request a blocked process sits in
            for p in procs:
                end(p)


if __name__ == '__main__':
    main()
