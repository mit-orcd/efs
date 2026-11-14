#!/usr/bin/env python3
"""Cross-group read audit workload: a broad POSIX metadata mix on three mounts (files and directories spread over
both Raft groups) against a daemon build that logs `XGROUP ...` once per call site whenever an apply of one group
reads or writes a key of the other. Usage: xgroup_workload.py SECONDS. Needs TMPDIR; prints the kept work dir."""
import errno, fcntl, os, random, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
secs = float(sys.argv[1])
work = Path(tempfile.mkdtemp(prefix='xg-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
errs = {}
def tolerate(fn, *a):
    try:
        return fn(*a)
    except OSError as e:
        errs[e.errno] = errs.get(e.errno, 0) + 1
def worker(root, seed, stop):
    r = random.Random(seed)
    dirs = [root / f'd{seed}_{i}' for i in range(12)]
    for d in dirs:
        tolerate(os.mkdir, d)
    big = root / f'big{seed}'
    big.mkdir(exist_ok=True)
    for i in range(400):   # one directory grows into the hashed/splitting layout
        tolerate(lambda: open(big / f'e{i}', 'wb').close())
    for i in range(0, 400, 3):
        tolerate(os.unlink, big / f'e{i}')
    for i in range(3):     # multi-chunk files, open-unlinked reads, truncate, whole-file rewrite
        p = root / f'huge{seed}_{i}'
        def huge():
            fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o644)
            os.pwrite(fd, os.urandom(6 << 20), 0); os.fsync(fd)
            os.unlink(p); os.pread(fd, 4096, 1 << 20); os.ftruncate(fd, 1 << 20); os.close(fd)
        tolerate(huge)
    n = 0
    while time.monotonic() < stop:
        n += 1
        d1, d2 = r.choice(dirs), r.choice(dirs)
        f = d1 / f'f{r.randrange(40)}'
        op = r.randrange(14)
        if op == 0:
            tolerate(lambda: open(f, 'wb').write(os.urandom(r.choice([1, 5000, 200000, 700000]))))
        elif op == 1:
            tolerate(os.rename, f, d2 / f'f{r.randrange(40)}')
        elif op == 2:
            tolerate(os.link, f, d2 / f'l{r.randrange(40)}')
        elif op == 3:
            tolerate(os.unlink, f)
        elif op == 4:
            tolerate(os.truncate, f, r.choice([0, 100, 300000, 900000]))
        elif op == 5:
            def app():
                with open(f, 'ab') as fh:
                    fh.write(b'x' * r.choice([10, 4096, 150000])); fh.flush(); os.fsync(fh.fileno())
            tolerate(app)
        elif op == 6:
            tolerate(os.setxattr, f, 'user.k', b'v%d' % n)
        elif op == 7:
            tolerate(os.utime, f, None)
        elif op == 8:
            tolerate(os.chmod, f, r.choice([0o600, 0o644]))
        elif op == 9:
            def lk():
                with open(f, 'ab') as fh:
                    fcntl.flock(fh, fcntl.LOCK_EX); fcntl.flock(fh, fcntl.LOCK_UN)
            tolerate(lk)
        elif op == 10:
            tolerate(os.symlink, 'x', d1 / f's{r.randrange(20)}')
        elif op == 11:
            tolerate(os.rmdir, d1 / f'sub{r.randrange(5)}'); tolerate(os.mkdir, d1 / f'sub{r.randrange(5)}')
        elif op == 12:
            tolerate(lambda: open(f, 'rb').read())
        else:
            tolerate(os.rename, d1 / f'sub{r.randrange(5)}', d2 / f'sub{r.randrange(5)}')
try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    ms = [k.Mount(c, n, f'm{n}') for n in (1, 2, 3)]
    stop = time.monotonic() + secs
    th = [threading.Thread(target=worker, args=(ms[i % 3].path, i, stop)) for i in range(6)]
    [t.start() for t in th]; [t.join() for t in th]
    print('## done errors', errs, flush=True)
    for m in ms:
        m.close()
finally:
    c.stop_all()
    print('kept', work)
