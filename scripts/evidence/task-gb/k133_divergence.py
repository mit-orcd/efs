#!/usr/bin/env python3
"""K133 replica divergence study (read-side debug build): usage:
  EFS_DUMP_DIR=<dir> [K133_ROTATE=s] [K133_NOORPHAN=1] k133_divergence.py SECONDS [chunks]
Needs a daemon built with the DIVDBG block (efsd freezes its GC loop when <dir>/freeze exists and writes
<dir>/dump-n<id>.txt, one `hexkey vlen fnv [value hex for kinds 4,5,30]` line per KV key, when <dir>/dump exists).
Four writers on two mounts (ma->n1, mb->n2) rewrite `chunks` whole chunks (pwrite of the whole image + fsync) for SECONDS;
with K133_ROTATE every s seconds all writers pause, both mounts are unmounted (sessions revoked) and mounted again, so
the revocation-gated collector of an unmodified tree runs under load. Then: freeze, 25 s settle, three-way dump, and
what a client sees: fresh mounts on each member read the file (per-chunk sha1 and pattern); n2 is made the leader of
both groups and the same reads are repeated. Prints `READ ...` lines; the daemon logs stay in the kept work dir."""
import hashlib, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
CS = 128 * 1024
secs = float(sys.argv[1]); nch = int(sys.argv[2]) if len(sys.argv) > 2 else 8
rot = float(os.environ.get('K133_ROTATE', '0'))
dump = Path(os.environ['EFS_DUMP_DIR'])
work = Path(tempfile.mkdtemp(prefix='k133d-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)


def read_views(tag, nodes):
    """Fresh (cold) mount per node, whole file, per-chunk sha1 and pattern byte."""
    views = {}
    for n in nodes:
        m = k.Mount(c, n, f'r{tag}{n}')
        data = (m.path / 'f').read_bytes()
        views[n] = [(hashlib.sha1(data[i * CS:(i + 1) * CS]).hexdigest()[:12],
                     data[i * CS] if len(data) > i * CS else None,
                     len(set(data[i * CS:(i + 1) * CS])) == 1) for i in range(nch)]
        print(f'READ {tag} via n{n} size={len(data)} ' + ' '.join(f'c{i}={h}/p{p}{"" if u else "!mixed"}' for i, (h, p, u) in enumerate(views[n])), flush=True)
        m.close()
    ref = next(iter(views.values()))
    for n, v in views.items():
        print(f'READ {tag} n{n} equals first view: {v == ref}; differing chunks: {[i for i in range(nch) if v[i] != ref[i]]}', flush=True)


try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    mounts = [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
    gen = [0]

    def open_all():
        gen[0] += 1
        return [os.open(mounts[w % 2].path / 'f', os.O_WRONLY | os.O_CREAT, 0o644) for w in range(4)]
    fds = open_all()
    t0 = time.monotonic(); stop = t0 + secs
    res = [dict(ok=0, err={}) for _ in range(4)]
    gate = threading.Event(); gate.set()
    busy = [0]; lock = threading.Lock()

    def loop(w):
        while time.monotonic() < stop:
            gate.wait()
            with lock:
                busy[0] += 1
            try:
                os.pwrite(fds[w], bytes([w + 1]) * (CS * nch), 0)
                os.fsync(fds[w])
                res[w]['ok'] += 1
            except OSError as e:
                res[w]['err'][e.errno] = res[w]['err'].get(e.errno, 0) + 1
                time.sleep(0.05)
            finally:
                with lock:
                    busy[0] -= 1
    th = [threading.Thread(target=loop, args=(w,)) for w in range(4)]
    [t.start() for t in th]
    nxt = rot
    while time.monotonic() < stop:
        time.sleep(1)
        if rot and time.monotonic() - t0 >= nxt and time.monotonic() < stop - 10:
            gate.clear()
            while True:
                with lock:
                    if not busy[0]:
                        break
                time.sleep(0.05)
            for fd in fds:
                try: os.close(fd)
                except OSError as e: print('close errno', e.errno)
            for m in mounts:
                m.close()
            mounts = [k.Mount(c, 1, f'ma{gen[0]}'), k.Mount(c, 2, f'mb{gen[0]}')]
            fds[:] = open_all()
            print(f'## t={time.monotonic() - t0:.0f}s remounted (generation {gen[0]}) acked={sum(r["ok"] for r in res)}', flush=True)
            gate.set()
            nxt += rot
    [t.join() for t in th]
    print(f'## writers done acked={[r["ok"] for r in res]} errors={[r["err"] for r in res]}', flush=True)
    for fd in fds:
        try: os.close(fd)
        except OSError as e: print('close errno', e.errno)
    (dump / 'freeze').touch()
    time.sleep(25)          # the frozen collector stops; in-flight applies settle
    (dump / 'dump').touch()
    while len(list(dump.glob('dump-n*.txt'))) < 3:
        time.sleep(1)
    time.sleep(2)
    print('## dumped', flush=True)
    read_views('leader-n3', (1, 2, 3))
    k.place_leaders(c, 2, groups=(0, 2), timeout=30)
    read_views('leader-n2', (1, 2, 3))
    for m in mounts:
        m.close()
finally:
    c.stop_all()
    print('kept', work)
