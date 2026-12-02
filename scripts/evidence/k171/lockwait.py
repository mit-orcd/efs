#!/usr/bin/env python3
"""K171: record locks. A process is blocked in fcntl(F_SETLKW) on a file it already has open; the lock holder then
closes the file or is killed. Is the waiter granted within 20 s? Same mount and a second mount.

    python3 lockwait.py <built tree>

Three loopback daemons and two mounts (the tree's tests/k33_daemons.py; TCP). Asserts nothing about the answers.
Works under $TMPDIR (deleted at the end); about 100 s."""
import fcntl, os, select, signal, subprocess, sys, tempfile, shutil, time
from pathlib import Path


def holder(path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.lockf(fd, fcntl.LOCK_EX)
    print('locked', flush=True)
    sys.stdin.readline()
    os.close(fd)
    print('closed', flush=True)
    time.sleep(60)


def waiter(path):
    fd = os.open(path, os.O_RDWR)
    print('open', flush=True)
    fcntl.lockf(fd, fcntl.LOCK_EX)
    print('granted', flush=True)
    os._exit(0)


def main():
    if sys.argv[1] == 'holder':
        return holder(sys.argv[2])
    if sys.argv[1] == 'waiter':
        return waiter(sys.argv[2])
    tree = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    work = Path(tempfile.mkdtemp(prefix='efs-k171-lockw-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    waiters = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        mounts = [k.Mount(c, 1, n, env=c.env) for n in ('m1', 'm2')]
        for where, wm in (('other mount', mounts[1]), ('same mount', mounts[0])):
            for how in ('close', 'kill'):
                name = f'f-{how}-{wm.path.name}'
                h = subprocess.Popen([sys.executable, __file__, 'holder', str(mounts[0].path / name)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                assert h.stdout.readline().strip() == 'locked'
                w = subprocess.Popen([sys.executable, __file__, 'waiter', str(wm.path / name)],
                                     stdout=subprocess.PIPE, text=True, bufsize=1)
                waiters.append(w)
                assert w.stdout.readline().strip() == 'open'
                early = select.select([w.stdout], [], [], 2)[0]
                assert not early, f'granted while held: {w.stdout.readline()!r}'
                began = time.monotonic()
                if how == 'close':
                    h.stdin.write('close\n')
                    h.stdin.flush()
                    assert h.stdout.readline().strip() == 'closed'
                else:
                    h.send_signal(signal.SIGKILL)
                    h.wait(timeout=40)
                ready = select.select([w.stdout], [], [], 20)[0]
                got = w.stdout.readline().strip() if ready else ''
                print(f'waiter on {where}, holder {how}: '
                      + (f'{got} after {time.monotonic() - began:.1f} s' if ready else 'still blocked after 20 s'),
                      flush=True)
                if h.poll() is None:
                    h.send_signal(signal.SIGKILL)
                    h.wait(timeout=40)
    finally:
        # Ending the mount daemons answers the requests a blocked waiter sits in.
        c.stop_all()
        for w in waiters:
            if w.poll() is None:
                w.kill()
            print(f'waiter {w.pid} ended rc={w.wait(timeout=20)}', flush=True)
        shutil.rmtree(work, ignore_errors=True)


main()
