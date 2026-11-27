#!/usr/bin/env python3
"""K175 stress shape (NOT the AO gate): one spread directory, creates and unlinks on one mount while a second mount
stats the directory and its names. Run from the tree under test through run.py. Env: K175_SECONDS (60), K175_WRITERS
(8), K175_STATTERS (8), K175_SYS (client syscall times, `epoch_end op us rc name`), TMPDIR."""
import os, random, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k

seconds = int(os.environ.get('K175_SECONDS', 60))
writers = int(os.environ.get('K175_WRITERS', 8))
statters = int(os.environ.get('K175_STATTERS', 8))
fixture = Path(tempfile.mkdtemp(prefix='efs-k175-live-', dir=os.environ.get('TMPDIR')))
(fixture / 'evidence').mkdir(); (fixture / 'work').mkdir()
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='64')
c = k.Cluster(fixture / 'work', 'cluster', (1, 2, 3), env, hosts={i: '127.0.0.1' for i in (1, 2, 3)})
log = open(os.environ['K175_SYS'], 'a', buffering=1)
stop = threading.Event()
errors, done = [], []


def timed(op, name, fn):
    t, rc = time.monotonic(), 'ok'
    try:
        fn()
    except FileNotFoundError:
        rc = '2'  # a stat may lose the race with an unlink
    except OSError as e:
        rc = str(e.errno)
    log.write(f'{time.time():.3f} {op} {int((time.monotonic() - t) * 1e6)} {rc} {name}\n')


try:
    for i in (1, 2, 3): c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    a, b = k.Mount(c, 1, 'mnt'), k.Mount(c, 2, 'mnt2')
    d = a.path / 'ao-stable'; d.mkdir()
    for n in range(100): (d / f's{n:04d}').touch()
    # leaders of the two groups on different members, so a follower's reduction read has to ask the other group
    k.place_leaders(c, 1, groups=(0,), timeout=15); k.place_leaders(c, 2, groups=(2,), timeout=15)

    def write(w):
        i = 0
        while not stop.is_set():
            p = d / f'w{w}-{i:07d}'
            timed('open-create', p.name, lambda: os.close(os.open(p, os.O_CREAT | os.O_WRONLY, 0o644)))
            if i >= 20:
                q = d / f'w{w}-{i - 20:07d}'
                timed('unlink', q.name, lambda: os.unlink(q))
            i += 1
        done.append(i)

    def stat(s):
        e = b.path / 'ao-stable'
        while not stop.is_set():
            timed('stat-dir', 'ao-stable', lambda: os.stat(e))
            name = f's{random.randrange(100):04d}'
            timed('stat-name', name, lambda: os.stat(e / name))

    threads = [threading.Thread(target=write, args=(n,)) for n in range(writers)]
    threads += [threading.Thread(target=stat, args=(n,)) for n in range(statters)]
    print('K175 stress start', f'{time.time():.3f}', flush=True)
    for t in threads: t.start()
    time.sleep(seconds)
    stop.set()
    for t in threads:
        t.join(60); assert not t.is_alive(), 'an operation did not return within 60 s'
    print('K175 stress done creates', sum(done), flush=True)
finally:
    stop.set()
    c.stop_all()
    for f in c.dir.glob('*.log'): (fixture / 'evidence' / f.name).write_bytes(f.read_bytes())
