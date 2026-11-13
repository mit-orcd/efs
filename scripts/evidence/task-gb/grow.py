#!/usr/bin/env python3
"""Store growth under same-chunk contention. usage: grow.py SECONDS [chunks]
4 writers on 2 mounts rewrite one chunk (or `chunks` chunks) + fsync for SECONDS; the three stores are sized (du, MB) every
5 s; then both mounts are unmounted and the stores sized for 40 s more. The file itself needs 0.19 MB per chunk."""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
CS = 128 * 1024
secs = float(sys.argv[1]); nch = int(sys.argv[2]) if len(sys.argv) > 2 else 1
idle = int(sys.argv[3]) if len(sys.argv) > 3 else 0  # seconds idle, still mounted, before the unmount
work = Path(tempfile.mkdtemp(prefix='grow-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)


def du():
    out = subprocess.run(['du', '-sm'] + [str(c.dir / f'n{n}') for n in (1, 2, 3)], capture_output=True, text=True).stdout
    return [int(l.split()[0]) for l in out.splitlines()]


try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    mounts = [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
    fds = [os.open(mounts[w % 2].path / 'f', os.O_WRONLY | os.O_CREAT, 0o644) for w in range(4)]
    t0 = time.monotonic(); stop = t0 + secs
    res = [dict(ok=0, err={}) for _ in range(4)]

    def loop(w):
        it = 0
        while time.monotonic() < stop:
            it += 1
            try:
                os.pwrite(fds[w], bytes([w + 1]) * (CS * nch), 0)
                os.fsync(fds[w])
                res[w]['ok'] += 1
            except OSError as e:
                res[w]['err'][e.errno] = res[w]['err'].get(e.errno, 0) + 1
    th = [threading.Thread(target=loop, args=(w,)) for w in range(4)]
    [t.start() for t in th]
    print(f'tree {Path(__file__).resolve().parents[3].name} chunks {nch}: t(s) n1 n2 n3 (MB)', flush=True)
    while time.monotonic() < stop:
        print(f'  {time.monotonic() - t0:5.0f} {du()}', flush=True)
        time.sleep(5)
    [t.join() for t in th]
    for fd in fds:
        os.close(fd)
    print(f'  writers done: acked {[r["ok"] for r in res]} errors {[r["err"] for r in res]} store {du()}', flush=True)
    t1 = time.monotonic()
    for _ in range(idle // 5):
        time.sleep(5)
        print(f'  idle, mounted +{time.monotonic() - t1:3.0f}s {du()}', flush=True)
    for m in list(mounts):
        m.close()
    t1 = time.monotonic()
    for _ in range(8):
        time.sleep(5)
        print(f'  unmounted +{time.monotonic() - t1:3.0f}s {du()}', flush=True)
finally:
    c.stop_all()
    if os.environ.get('GROW_KEEP'):
        print('kept', work)
    else:
        subprocess.run(['rm', '-rf', str(work)])
