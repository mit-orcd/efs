#!/usr/bin/env python3
"""K226: record locks at close(): what a mounted tree does. Three loopback daemons and two efs-fuse mounts (the tree's
tests/k33_daemons.py; TCP); works under $TMPDIR (deleted at the end). Prints figures and asserts nothing about them.

    probe.py <built tree> posix        the flock and fcntl cases of tests/posix (one mount, then two)
    probe.py <built tree> watch <s>    B blocked in F_SETLKW, on the second mount and on A's, A gets SIGKILL: is B
                                       granted within <s> s? Then A's mount is unmounted: is the second mount's B?
    probe.py <built tree> silent [alone]
                                       every member SIGSTOPped, A calls close(): when it returns and with what; the
                                       members resume, and the second mount asks for the lock after 5 and 45 s, then
                                       once more after A has opened and closed the file again. The second mount keeps
                                       the file open meanwhile; "alone": it does not, so A's close() is the last open
                                       of the file anywhere (the server drops every lock of a file then)
    probe.py <built tree> down [alone] the same with every member killed (nothing receives the request) and restarted
    probe.py <built tree> open         a thread of one process on A's mount waits in F_SETLKW (the second mount holds
                                       the range); another process then calls open() on the file, on A's mount and on
                                       the second one: what it returns and after how long
    probe.py <built tree> partial      A locks bytes 0 to 99 and unlocks 0 to 49, its descriptor open: what the unlock
                                       returns, and what the second mount gets for each half
    probe.py <built tree> owners       prints the "k226-owner" lines of A's mount log while one process locks,
                                       closes a second open(), a dup(), and forks. Needs an efs-fuse built with, as the
                                       first statement of efs_fuse_setlk_ino and of efs_fuse_plock_flush:
                                       fprintf(stderr, "k226-owner <setlk|flush> pid=%d owner=%llx\\n",
                                       (int)fuse_req_ctx(t_req)->pid, (unsigned long long)fi->lock_owner);
"""
import errno
import fcntl
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def take(path, length=0, start=0):
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, length, start)
        fcntl.lockf(fd, fcntl.LOCK_UN, length, start)  # on devel the close() below would keep it
        return 'got'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))
    finally:
        os.close(fd)


def role(name, path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    if name == 'waiter':
        print('open', flush=True)
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX)
            print('granted', flush=True)
        except OSError as e:
            print(f'errno {errno.errorcode.get(e.errno, e.errno)}', flush=True)
        os._exit(0)
    if name == 'owners':
        second = os.open(path, os.O_RDWR)
        fcntl.lockf(fd, fcntl.LOCK_EX)
        print(f'process {os.getpid()}: locked; closes a second open()', flush=True)
        os.close(second)
        fcntl.lockf(fd, fcntl.LOCK_EX)
        print('locked again; forked child closes the descriptor', flush=True)
        child = os.fork()
        if not child:
            os.close(fd)
            os._exit(0)
        os.waitpid(child, 0)
        print(f'child {child} ended; the parent closes a dup()', flush=True)
        os.close(os.dup(fd))
        os._exit(0)
    fcntl.lockf(fd, fcntl.LOCK_EX)
    print('locked', flush=True)
    sys.stdin.readline()
    began = time.monotonic()
    try:
        os.close(fd)
        got = '0'
    except OSError as e:
        got = errno.errorcode.get(e.errno, e.errno)
    print(f'close() returned {got} after {time.monotonic() - began:.2f} s', flush=True)
    sys.stdin.readline()
    os.close(os.open(path, os.O_RDWR))
    print('again', flush=True)
    time.sleep(600)


def child(name, path):
    return subprocess.Popen([sys.executable, __file__, 'role', name, str(path)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, bufsize=1)


def line(p, limit):
    return p.stdout.readline().strip() if select.select([p.stdout], [], [], limit)[0] else ''


def main():
    if sys.argv[1] == 'role':
        return role(*sys.argv[2:])
    tree, mode = Path(sys.argv[1]).resolve(), sys.argv[2]
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    assert k.fuse_ok(), 'no /dev/fuse, fusermount3 or efs-fuse'
    procs = []
    with tempfile.TemporaryDirectory(prefix='efs-k226-p-', dir=os.environ.get('TMPDIR')) as w:
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = 'tcp'
        c = k.Cluster(Path(w), 'c', (1, 2, 3), env)
        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            if mode == 'posix':
                for what in ('flock', 'fcntl'):
                    for cmd in (['posix_suite.py', str(a.path), '--filter', what],
                                ['posix_2client.py', '--local', str(a.path), str(b.path), '--filter', what]):
                        r = subprocess.run([sys.executable, str(tree / 'tests/posix' / cmd[0]), *cmd[1:]],
                                           capture_output=True, text=True, timeout=120)
                        print(f'== {cmd[0]} --filter {what}: exit {r.returncode}', flush=True)
                        print('\n'.join(r.stdout.splitlines()[-30:]), flush=True)
            elif mode == 'watch':
                seconds = float(sys.argv[3])
                pairs = []
                for where, m in (('second mount', b), ('same mount', a)):
                    h = child('holder', a.path / m.path.name)
                    procs.append(h)
                    assert line(h, 30) == 'locked'
                    p = child('waiter', m.path / m.path.name)
                    procs.append(p)
                    assert line(p, 30) == 'open'
                    pairs.append((where, h, p))
                time.sleep(2)
                assert not any(select.select([p.stdout], [], [], 0)[0] for _, _, p in pairs)
                began = time.monotonic()
                for _, h, _ in pairs:
                    h.send_signal(signal.SIGKILL)
                    h.wait(timeout=60)
                answered = {}
                while len(answered) < len(pairs) and time.monotonic() - began < seconds:
                    for where, _, p in pairs:
                        if where not in answered and select.select([p.stdout], [], [], 0.05)[0]:
                            answered[where] = p.stdout.readline().strip()
                            print(f'{where}: B {answered[where]} {time.monotonic() - began:.2f} s after the kill',
                                  flush=True)
                for where, _, _ in pairs:
                    if where not in answered:
                        print(f'{where}: B still in F_SETLKW {time.monotonic() - began:.1f} s after the kill', flush=True)
                if 'second mount' not in answered:
                    t = time.monotonic()
                    a.close()
                    print(f'A\'s mount unmounted: efs-fuse exit {a.p.returncode} after {time.monotonic() - t:.2f} s',
                          flush=True)
                    got = line(pairs[0][2], 60)
                    print(f'second mount: B {got or "still in F_SETLKW"} {time.monotonic() - t:.2f} s after the unmount '
                          f'began', flush=True)
            elif mode in ('silent', 'down'):
                h = child('holder', a.path / 'f')
                procs.append(h)
                assert line(h, 30) == 'locked'
                keep = None if sys.argv[3:] == ['alone'] else os.open(b.path / 'f', os.O_RDWR)
                print(f'second mount {"keeps no" if keep is None else "keeps an"} open descriptor of the file', flush=True)
                print(f'second mount before: {take(b.path / "f")}', flush=True)
                for i in (1, 2, 3):
                    if mode == 'down':
                        c.stop(i, signal.SIGKILL)
                    else:
                        c.procs[i].send_signal(signal.SIGSTOP)
                h.stdin.write('close\n')
                print(line(h, 120) or 'close() not back after 120 s', flush=True)
                for i in (1, 2, 3):
                    if mode == 'down':
                        c.start(i)
                    else:
                        c.procs[i].send_signal(signal.SIGCONT)
                back = time.monotonic()
                c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
                for after in (5, 45):
                    time.sleep(max(0.0, after - (time.monotonic() - back)))
                    print(f'second mount {after} s after the members resumed: {take(b.path / "f")}', flush=True)
                h.stdin.write('again\n')
                assert line(h, 60) == 'again'
                print(f'second mount after A opened and closed the file again: {take(b.path / "f")}', flush=True)
                if keep is not None:
                    os.close(keep)
                for x in [x for x in a.text().splitlines() if 'flush-lock' in x][:4]:
                    print(f'    {x[:200]}', flush=True)
            elif mode == 'partial':
                fd = os.open(a.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, 0)
                for start in (0, 50):
                    print(f'before: second mount, bytes {start} to {start + 49}: {take(b.path / "f", 50, start)}')
                fcntl.lockf(fd, fcntl.LOCK_UN, 50, 0)
                print('A: F_UNLCK of bytes 0 to 49 returned 0')
                for start in (0, 50):
                    print(f'after: second mount, bytes {start} to {start + 49}: {take(b.path / "f", 50, start)}', flush=True)
                os.close(fd)
            elif mode == 'open':
                (a.path / 'f').write_bytes(b'x')
                h = child('holder', b.path / 'f')
                procs.append(h)
                assert line(h, 30) == 'locked'
                p = child('waiter', a.path / 'f')
                procs.append(p)
                assert line(p, 30) == 'open'
                time.sleep(2)
                assert not select.select([p.stdout], [], [], 0)[0]
                for where, m in (('A\'s mount', a), ('the second mount', b)):
                    code = ('import errno, os, sys, time\nt = time.monotonic()\ntry:\n    os.open(sys.argv[1], os.O_RDWR); '
                            'got = "a descriptor"\nexcept OSError as e:\n    got = errno.errorcode[e.errno]\n'
                            'print(f"{got} after {time.monotonic() - t:.2f} s")')
                    r = subprocess.run([sys.executable, '-c', code, str(m.path / 'f')], capture_output=True, text=True,
                                       timeout=90)
                    print(f'open() on {where} while the waiter waits: {r.stdout.strip() or r.stderr[-200:]}', flush=True)
            else:
                assert mode == 'owners', __doc__
                seen = len(a.text())
                h = child('owners', a.path / 'f')
                procs.append(h)
                for out in h.stdout:
                    print(out.rstrip(), flush=True)
                h.wait(timeout=60)
                time.sleep(0.5)
                for x in [x for x in a.text()[seen:].splitlines() if 'k226-owner' in x]:
                    print(f'    {x}', flush=True)
        finally:
            c.stop_all()
            for p in procs:
                if p.poll() is None:
                    p.kill()
                p.wait(timeout=60)


if __name__ == '__main__':
    main()
