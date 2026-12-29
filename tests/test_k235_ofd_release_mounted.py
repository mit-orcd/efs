#!/usr/bin/env python3
"""K235: a lock taken with fcntl(F_OFD_SETLK) is released when the last descriptor of its open file description is closed.

Three loopback daemons, two efs-fuse mounts a and b. Mount b keeps the file open (so the members keep the records) and
asks with F_SETLK. POSIX issue 8 and Linux: an open file description lock belongs to the description, not the process;
it is released by the close of the description's last descriptor (not by the close of another description of the
same file, and not by the first close of a dup()ed descriptor) and by the end of the process that holds the last one.
  1 fd1 locks 0 to 99 (F_OFD_SETLK); fd2, a second description of the file, stays open. B is refused. F_OFD_GETLK through
    fd2 reports the lock (F_WRLCK). close(fd2) releases nothing. close(fd1): B gets the lock at once; F_OFD_GETLK says F_UNLCK.
  2 fd3 locks, fd4 = dup(fd3): close(fd3) keeps the lock; close(fd4) releases it.
  3 a child process locks and is killed (SIGKILL): B gets the lock.
  4 fd5 locks, fork(): the parent closes fd5, the child still holds the description, so the lock stays; the child ends: B gets it.
Before: the lock stayed in all four (the kernel sends FLUSH with the process's lock owner, which an open file description
lock does not have, and its RELEASE names no owner). Usage: test_k235_ofd_release_mounted.py   (make test-long)"""
import errno, fcntl, os, select, signal, struct, subprocess, sys, tempfile, time
from pathlib import Path

F_OFD_GETLK, F_OFD_SETLK = 36, 37


def ofd(fd, typ, cmd=F_OFD_SETLK, start=0, length=100):
    return fcntl.fcntl(fd, cmd, struct.pack('hhqqi', typ, 0, start, length, 0))


def ofd_type(fd):
    return struct.unpack('hhqqi', ofd(fd, fcntl.F_WRLCK, F_OFD_GETLK))[0]


def child(path):
    fd = os.open(path, os.O_RDWR)
    ofd(fd, fcntl.F_WRLCK)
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


def until_free(path, limit):
    began = time.monotonic()
    got = take(path)
    while got != 'got' and time.monotonic() - began < limit:
        time.sleep(0.05)
        got = take(path)
    return got, time.monotonic() - began


def cases(pa, pb, limit, state, timeout=30):
    fd1 = os.open(pa, os.O_RDWR | os.O_CREAT, 0o644)
    fd2 = os.open(pa, os.O_RDWR)
    state['keep'] = os.open(pb, os.O_RDWR)
    state['fds'] = [fd1, fd2]
    ofd(fd1, fcntl.F_WRLCK)
    assert take(pb) == 'EAGAIN', 'case 1: held, B refused'
    assert ofd_type(fd2) == fcntl.F_WRLCK, 'case 1: F_OFD_GETLK through the other description sees the lock'
    os.close(fd2)
    state['fds'] = [fd1]
    time.sleep(0.5)
    assert take(pb) == 'EAGAIN', 'case 1: the close of another description released the lock'
    fd2 = os.open(pa, os.O_RDWR)
    state['fds'] = [fd1, fd2]
    os.close(fd1)
    state['fds'] = [fd2]
    got, t = until_free(pb, limit)
    assert got == 'got', f'case 1: the lock stayed after the close of its description ({got})'
    assert ofd_type(fd2) == fcntl.F_UNLCK, 'case 1: F_OFD_GETLK still reports the lock'
    print(f'case 1: free {t:.2f} s after close(fd1)')
    fd3 = os.open(pa, os.O_RDWR)
    fd4 = os.dup(fd3)
    state['fds'] = [fd2, fd3, fd4]
    ofd(fd3, fcntl.F_WRLCK)
    os.close(fd3)
    state['fds'] = [fd2, fd4]
    time.sleep(0.5)
    assert take(pb) == 'EAGAIN', 'case 2: the close of one dup()ed descriptor released the lock'
    os.close(fd4)
    state['fds'] = [fd2]
    got, t = until_free(pb, limit)
    assert got == 'got', f'case 2: the lock stayed after the last descriptor was closed ({got})'
    print(f'case 2: free {t:.2f} s after the last close')
    state['proc'] = proc = subprocess.Popen([sys.executable, __file__, 'child', str(pa)], stdout=subprocess.PIPE, text=True, bufsize=1)
    assert select.select([proc.stdout], [], [], timeout)[0] and proc.stdout.readline().strip() == 'locked'
    assert take(pb) == 'EAGAIN', 'case 3: held, B refused'
    proc.send_signal(signal.SIGKILL)
    proc.wait(timeout=30)
    got, t = until_free(pb, limit)
    assert got == 'got', f'case 3: the lock of a killed process stayed ({got})'
    print(f'case 3: free {t:.2f} s after the kill')
    fd5 = os.open(pa, os.O_RDWR)
    state['fds'] = [fd2, fd5]
    ofd(fd5, fcntl.F_WRLCK)
    rd, wr = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(wr)
        os.read(rd, 1)  # holds the description until the parent closes the pipe
        os._exit(0)
    os.close(rd)
    os.close(fd5)
    state['fds'] = [fd2]
    time.sleep(0.5)
    try:
        assert take(pb) == 'EAGAIN', 'case 4: the close of the parent released a description the child still holds'
    finally:
        os.close(wr)
        os.waitpid(pid, 0)
    got, t = until_free(pb, limit)
    assert got == 'got', f'case 4: the lock stayed after the child ended ({got})'
    print(f'case 4: free {t:.2f} s after the child ended')


def main():
    if sys.argv[1:2] == ['child']:
        return child(sys.argv[2])
    if sys.argv[1:2] == ['--reference']:  # the same steps on a local file system (tmpfs): the expected answers
        d = Path(sys.argv[2])
        d.mkdir(parents=True, exist_ok=True)
        state = {'fds': [], 'proc': None, 'keep': None}
        cases(d / 'f', d / 'f', 10, state)
        print('K235 reference: PASS')
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import k33_daemons as k
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    limit = 10 * k.SLOW
    with tempfile.TemporaryDirectory(prefix='efs-k235-', dir=os.environ.get('TMPDIR')) as w:
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = k.run_transport(env)
        c = k.Cluster(Path(w), 'c', (1, 2, 3), env)
        state = {'fds': [], 'proc': None, 'keep': None}
        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            cases(a.path / 'f', b.path / 'f', limit, state)
            print('K235 open file description locks: PASS')
        finally:
            for fd in state['fds'] + ([state['keep']] if state['keep'] is not None else []):
                try:
                    os.close(fd)
                except OSError:
                    pass
            proc = state['proc']
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=30)
            c.stop_all()


if __name__ == '__main__':
    main()
