#!/usr/bin/env python3
"""K226 piece 2: an owed release of a process never removes a lock granted after it was made (T1's wait), and a lock of an ended
process whose release no member answered is released later.
Three loopback daemons (tests/faults/efsd, for the list of queued lock waiters) and two mounts a and b (a is
tests/faults/flock-client: its hook EFS_FAULT_PLOCK_RELEASE_NET_FILE makes a whole-file release answer a network error
without leaving the mount while a count is above zero, so a release is unanswered at once with every member up).
Holder H (mount b) locks bytes 0 to 99. Process P (mount a) holds bytes 200 to 299, has two descriptors of the file and
two threads: T1 waits in F_SETLKW for 0 to 99 and is seen queued at a member. T2 closes the other descriptor with the
count set: FLUSH asks for P's release, it is unanswered, and it is owed. H unlocks, T1's fcntl() returns 0: P holds 0 to 99.
Then the count is cleared: the retry worker sends the owed release again. It frees bytes 200 to 299 (what P held
before the close) and must not remove the lock T1 was granted: a process on mount b is refused (EAGAIN) on 0 to 99
right after the mount logs that the owed release was answered (before: the member removed T1's lock with the old release, and mount b got it). When P is killed, mount b
gets the lock (FLUSH at exit).
Last, the gate is set to 3 and P is killed: its release at exit (the kernel's FLUSH) is unanswered too, owed, and sent
again by the retry worker with no further close(): mount b gets the lock. (Before: the lock of an ended process stayed.)
Before this change the cases were driven by killing or stopping every member for the release's own 30 s (35 s and 46 s).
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
        env['EFS_TRANSPORT'] = k.run_transport(env)
        k.FUSE = k.root / 'tests/faults/flock-client'  # the client with the hook; efs-fuse has none
        if not k.FUSE.exists():
            print('NOTRUN: needs tests/faults/flock-client (make tests/faults/flock-client)')
            sys.exit(3)
        gate = work / 'drop'
        gate.write_text('0\n')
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
            a = k.Mount(c, 1, 'a', env=dict(c.env, EFS_FAULT_PLOCK_RELEASE_NET_FILE=str(gate)))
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
            gate.write_text('1000000\n')  # every release of mount a is unanswered
            p.stdin.write('close2\n')
            p.stdin.flush()
            got = line(p, 200)
            assert got == 'closed', f'close() of the second descriptor: {got!r} (exit {p.poll()})'
            assert any('flush-lock' in x and 'owed' in x for x in a.text().splitlines()), 'the release was not owed: ' + '|'.join(a.text().splitlines()[-12:])[-2200:]
            h.stdin.write('go\n')
            h.stdin.flush()
            assert line(h, limit) == 'unlocked'
            got = line(p, limit)
            assert got == 'granted', f'T1 after the unlock: {got!r}'
            assert take(b.path / 'f', 200) == 'EAGAIN', 'the unanswered release was sent'
            gate.write_text('0\n')  # the retry worker's next pass is answered

            def answered(n):  # the mount logs the line once the members have applied the release
                until = time.monotonic() + limit
                while sum('owed release answered' in x for x in a.text().splitlines()) < n:
                    assert time.monotonic() < until, f'owed release {n} was never answered'
                    time.sleep(0.01)

            answered(1)
            # the moment the late release could have removed T1's lock is now: one look, no watching
            assert take(b.path / 'f', 200) == 'got', 'bytes 200 to 299 stayed held after the owed release'
            assert take(b.path / 'f') == 'EAGAIN', 'the lock T1 was granted after the close was removed by the owed release'
            gate.write_text('3\n')  # the release at P's exit and the first two sends again are unanswered (the kill case)
            began = time.monotonic()
            p.kill()
            p.wait(timeout=120 * k.SLOW)
            answered(2)
            got = take(b.path / 'f')
            assert got == 'got', f'the lock of the ended process stayed held ({got})'
            print(f'K226 waiter and owed release: PASS (free {time.monotonic() - began:.1f} s after P was killed)')
        finally:
            for q in procs:  # first: a process that still holds a file keeps its mount busy and the unmount waits
                if q.poll() is None:
                    q.kill()
                    try:
                        q.wait(timeout=60)
                    except Exception:
                        pass
            c.stop_all()


if __name__ == '__main__':
    main()
