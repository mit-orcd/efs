#!/usr/bin/env python3
"""K226 piece 2: a waiting F_SETLKW is not a held lock, so an owed release of the same process never removes it.

Three loopback daemons (tests/faults/efsd, for the list of queued lock waiters) and two efs-fuse mounts a and b.
Holder H (mount b) locks bytes 0 to 99. Process P (mount a) has two descriptors of the file and two threads: T1 waits
in F_SETLKW for the bytes and is seen queued at a member. All members are stopped (SIGSTOP: the connections stay open and silent). T2 closes the other descriptor: FLUSH
asks for P's release, nothing answers, it becomes owed (close() returns after the release's own deadline). The members
are continued, H unlocks, T1's fcntl() returns 0: P holds the bytes. The retry worker sends the owed release
again. For 8 s a process on mount b is refused (EAGAIN) on the bytes (before: the member removed T1's lock with the old
release, and mount b got it). When P is killed, mount b gets the lock (FLUSH at exit).
"""
import errno, fcntl, os, select, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path


def holder(path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, 0)
    print('locked', flush=True)
    sys.stdin.readline()
    fcntl.lockf(fd, fcntl.LOCK_UN, 100, 0)
    print('unlocked', flush=True)
    time.sleep(600)


def process(path):
    fd1 = os.open(path, os.O_RDWR)
    fd2 = os.open(path, os.O_RDWR)
    fcntl.lockf(fd1, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, 200)  # held: the close of fd2 has something to release
    print('held', flush=True)

    def wait_lock():
        try:
            fcntl.lockf(fd1, fcntl.LOCK_EX, 100, 0)
            print('granted', flush=True)
        except OSError as e:
            print(errno.errorcode.get(e.errno, str(e.errno)), flush=True)

    t = threading.Thread(target=wait_lock, daemon=True)
    t.start()
    print('waiting', flush=True)
    sys.stdin.readline()  # close2
    os.close(fd2)
    print('closed', flush=True)
    time.sleep(600)


def take(path, start=0):
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, start)
        fcntl.lockf(fd, fcntl.LOCK_UN, 100, start)
        return 'got'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))
    finally:
        os.close(fd)


def child(mode, path):
    return subprocess.Popen([sys.executable, __file__, mode, path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, bufsize=1)


def line(p, limit):
    return p.stdout.readline().strip() if select.select([p.stdout], [], [], limit)[0] else ''


def main():
    if sys.argv[1:2] == ['holder']:
        return holder(sys.argv[2])
    if sys.argv[1:2] == ['process']:
        return process(sys.argv[2])
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import k33_daemons as k
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    limit = 20 * k.SLOW
    with tempfile.TemporaryDirectory(prefix='efs-k226-w-', dir=os.environ.get('TMPDIR')) as w:
        work = Path(w)
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = 'tcp'
        k.EFSD = k.root / 'tests/faults/efsd'
        assert k.EFSD.exists(), 'run: make tests/faults/efsd'
        c = k.Cluster(work, 'c', (1, 2, 3), env)
        procs = []

        def queued():
            n = 0
            for i in (1, 2, 3):
                try:
                    n += int((work / f'w{i}').read_text().splitlines()[0].split('=')[1])
                except (FileNotFoundError, IndexError, ValueError):
                    pass
            return n

        def start_all(join):
            for i in (1, 2, 3):
                c.start(i, join=join(i), extra_env={'EFS_FAULT_LOCK_WAITERS_FILE': str(work / f'w{i}')})
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})

        try:
            start_all(lambda i: None if i == 1 else 1)
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            h = child('holder', str(b.path / 'f'))
            procs.append(h)
            assert line(h, 30 * k.SLOW) == 'locked'
            p = child('process', str(a.path / 'f'))
            procs.append(p)
            assert line(p, 30 * k.SLOW) == 'held'
            assert line(p, 30 * k.SLOW) == 'waiting'
            until = time.monotonic() + 30 * k.SLOW
            while queued() < 1:
                assert time.monotonic() < until and p.poll() is None, 'T1 never queued in F_SETLKW'
                time.sleep(0.002)
            for i in (1, 2, 3):
                c.procs[i].send_signal(signal.SIGSTOP)  # silent members: T1's wait stays open, the release gets no answer
            p.stdin.write('close2\n')
            p.stdin.flush()
            got = line(p, 200)
            assert got == 'closed', f'close() of the second descriptor: {got!r} (exit {p.poll()})'
            assert any('flush-lock' in x and 'owed' in x for x in a.text().splitlines()), 'the release was not owed: ' + '|'.join(a.text().splitlines()[-12:])[-2200:]
            for i in (1, 2, 3):
                c.procs[i].send_signal(signal.SIGCONT)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            h.stdin.write('go\n')
            h.stdin.flush()
            assert line(h, limit) == 'unlocked'
            got = line(p, limit)
            assert got == 'granted', f'T1 after the unlock: {got!r}'
            began = time.monotonic()
            while take(b.path / 'f', 200) != 'got':  # the owed release removed what P held before the close
                assert time.monotonic() - began < limit, 'bytes 200 to 299 stayed held after the owed release'
                time.sleep(0.2)
            began = time.monotonic()
            while time.monotonic() - began < 8:
                assert take(b.path / 'f') == 'EAGAIN', 'the lock T1 was granted after the close was removed by the owed release'
                time.sleep(0.25)
            answered = any('owed release answered' in x for x in a.text().splitlines())
            p.kill()
            p.wait(timeout=120 * k.SLOW)
            began = time.monotonic()
            got = take(b.path / 'f')
            while got != 'got' and time.monotonic() - began < limit:
                time.sleep(0.2)
                got = take(b.path / 'f')
            assert got == 'got', f'the lock of the ended process stayed held ({got})'
            print(f'K226 waiter and owed release: PASS (owed release answered while P lived: {answered}; free {time.monotonic() - began:.1f} s after P was killed)')
        finally:
            c.stop_all()
            for q in procs:
                if q.poll() is None:
                    q.kill()
                    try:
                        q.wait(timeout=60)
                    except Exception:
                        pass


if __name__ == '__main__':
    main()
