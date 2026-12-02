#!/usr/bin/env python3
"""K228 limits (measured, not gated): what many processes waiting in F_SETLKW do to their mount.

    limits.py <built tree> <waiters> [<seconds the holder waits before it unlocks, 3>]

Three loopback daemons, two mounts a and b. A process on mount b holds up to 30 single bytes of a file (the lock table's cap is 32 records); <waiters>
processes on mount a each wait in F_SETLKW for one of them (waiter i: byte i modulo 30). After the wait it prints, per waiter, whether it is still waiting
or what it returned (and when), and how long stat() and open() of the file take on mount a while they wait; then the
holder unlocks and it prints what the waiters got. Works under $TMPDIR (deleted at the end).
"""
import errno, fcntl, os, select, subprocess, sys, tempfile, time
from pathlib import Path


def role(kind, path, i):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    if kind == 'holder':
        for b in range(min(int(i), 30)):
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, b)
        print('locked', flush=True)
        sys.stdin.readline()
        for b in range(min(int(i), 30)):
            fcntl.lockf(fd, fcntl.LOCK_UN, 1, b)
        print('unlocked', flush=True)
        time.sleep(600)
    print('open', flush=True)
    t = time.monotonic()
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX, 1, int(i) % 30)
        print(f'granted {time.monotonic() - t:.2f}', flush=True)
    except OSError as e:
        print(f'{errno.errorcode.get(e.errno, e.errno)} {time.monotonic() - t:.2f}', flush=True)
    time.sleep(600)


def spawn(*a):
    return subprocess.Popen([sys.executable, __file__, 'role', *a], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, bufsize=1)


def line(p, limit):
    return p.stdout.readline().strip() if select.select([p.stdout], [], [], limit)[0] else ''


def timed(f):
    """f runs in a child process: a stalled mount must not stall the probe."""
    t = time.monotonic()
    pid = os.fork()
    if not pid:
        try:
            f()
            os._exit(0)
        except OSError as e:
            os._exit(e.errno or 1)
    for _ in range(400):
        done, st = os.waitpid(pid, os.WNOHANG)
        if done:
            r = 'ok' if st == 0 else errno.errorcode.get(st >> 8, str(st >> 8))
            return f'{r} after {time.monotonic() - t:.2f} s'
        time.sleep(0.05)
    os.kill(pid, 9)  # a process in a FUSE wait may stay until the mount goes: not waited for
    return 'no answer in 20 s'


def main():
    if sys.argv[1] == 'role':
        return role(*sys.argv[2:])
    tree, n = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    procs = []
    with tempfile.TemporaryDirectory(prefix='efs-k228-l-', dir=os.environ.get('TMPDIR')) as w:
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = 'tcp'
        c = k.Cluster(Path(w), 'c', (1, 2, 3), env)
        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            h = spawn('holder', str(b.path / 'f'), str(n))
            procs.append(h)
            assert line(h, 60) == 'locked'
            ws = [spawn('waiter', str(a.path / 'f'), str(i)) for i in range(n)]
            procs += ws
            opened = [line(p, 5) == 'open' for p in ws]
            print(f'{n} waiters started; open() returned for {sum(opened)} of them within 5 s each')
            time.sleep(float(sys.argv[3]) if len(sys.argv) > 3 else 3)
            print(f'{n} waiters on mount a, that long after they started:')
            print('  stat() on mount a:', timed(lambda: os.stat(a.path / 'f')))
            print('  open() on mount a:', timed(lambda: os.close(os.open(a.path / 'f', os.O_RDWR))))
            print('  stat() on mount b:', timed(lambda: os.stat(b.path / 'f')))
            early = [(i, p.stdout.readline().strip()) for i, p in enumerate(ws) if select.select([p.stdout], [], [], 0)[0]]
            print(f'  waiters that already returned: {early}')
            h.stdin.write('go\n')
            h.stdin.flush()
            print('  holder:', line(h, 120) or 'not back after 120 s')
            got = [line(p, 60) or 'still waiting' for i, p in enumerate(ws) if (i, '') not in early and not any(i == j for j, _ in early)]
            print(f'  the others after the unlock: {len(got)} waiters: {sorted(set(x.split()[0] for x in got))}')
        finally:
            c.stop_all()
            for p in procs:
                if p.poll() is None:
                    p.kill()
                p.wait(timeout=60)


if __name__ == '__main__':
    main()
