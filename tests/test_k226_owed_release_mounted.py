#!/usr/bin/env python3
"""K226 piece 2: a record lock whose release at close() reached no member is released later, with no further close().

Three loopback daemons and two efs-fuse mounts a and b. Process H on mount a locks bytes 0 to 99 of a file; mount b keeps
the file open (so the server keeps its lock records) and checks the lock with F_SETLK (EAGAIN). Every member is killed;
H is killed: the kernel closes its descriptor, FLUSH asks for the release, nothing answers, and the mount waits its own
30 s (H lingers in exit meanwhile). The members are started again. H never closes again. Within the limit mount b gets
the lock (before: it stayed held until H's mount was unmounted; never, for a process that had gone).
Environment: none; the 30 s are the release's own deadline (EFS_IO_TIMEOUT_MS).
"""
import errno, fcntl, os, select, signal, subprocess, sys, tempfile, time
from pathlib import Path


def holder(path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, 0)
    print('locked', flush=True)
    time.sleep(600)


def take(path):
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, 0)
        fcntl.lockf(fd, fcntl.LOCK_UN, 100, 0)
        return 'got'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))
    finally:
        os.close(fd)


def main():
    if sys.argv[1:2] == ['holder']:
        return holder(sys.argv[2])
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import k33_daemons as k
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    limit = 20 * k.SLOW
    with tempfile.TemporaryDirectory(prefix='efs-k226-owed-', dir=os.environ.get('TMPDIR')) as w:
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = 'tcp'
        c = k.Cluster(Path(w), 'c', (1, 2, 3), env)
        h = None
        keep = None
        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            h = subprocess.Popen([sys.executable, __file__, 'holder', str(a.path / 'f')], stdout=subprocess.PIPE, text=True,
                                 bufsize=1)
            assert select.select([h.stdout], [], [], 30 * k.SLOW)[0] and h.stdout.readline().strip() == 'locked'
            keep = os.open(b.path / 'f', os.O_RDWR)
            assert take(b.path / 'f') == 'EAGAIN'
            for i in (1, 2, 3):
                c.stop(i, signal.SIGKILL)
            h.send_signal(signal.SIGKILL)
            h.wait(timeout=120 * k.SLOW)  # the exit's close() waits the release's 30 s
            for i in (1, 2, 3):
                c.start(i)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            began = time.monotonic()
            got = take(b.path / 'f')
            while got != 'got' and time.monotonic() - began < limit:
                time.sleep(0.2)
                got = take(b.path / 'f')
            if got != 'got':
                print('\n'.join(x[:200] for x in a.text().splitlines() if 'flush-lock' in x))
            assert got == 'got', f'the record lock of an ended process stayed held {limit:.0f} s after the members were back ({got})'
            print(f'K226 owed release: PASS (lock free {time.monotonic() - began:.1f} s after the members were back)')
        finally:
            if keep is not None:
                os.close(keep)
            if h is not None and h.poll() is None:
                h.kill()
                h.wait(timeout=60)
            c.stop_all()


if __name__ == '__main__':
    main()
