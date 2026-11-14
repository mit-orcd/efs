#!/usr/bin/env python3
"""K133 measurement (Task HE): store bytes per member and acknowledged rewrites of a rewrite run.

  TMPDIR=<dir> python3 k133_run.py SECONDS [ROTATE_SECONDS]   (run from the tree root; 0 or absent: no remount)

Three members (8G quota), two mounts (n1, n2), four writers rewrite the 8 chunks (128 KiB) of one file, each with
one pwrite of a whole image of its own byte plus fsync. With ROTATE_SECONDS every writer pauses, both mounts are
unmounted (the session is revoked) and mounted again. Every 30 s the bytes and files of each member's data/ are
printed. At the end: one acknowledged write of a final image through a mount, then reads of it through the live mounts
and fresh cold mounts on all three members must equal it, and `assert_replicas_identical` must hold. Prints
`RESULT {json}`: acked rewrites, errors, samples, peak and final bytes per member. Exit 0 only when all checks hold."""
import json, os, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
CS, NCH = 128 * 1024, 8
secs = float(sys.argv[1]); rot = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
work = Path(tempfile.mkdtemp(prefix='k133r-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)


def store(n):
    b = f = 0
    for r, _d, fs in os.walk(c.dir / f'n{n}' / 'data'):
        for x in fs:
            try:
                b += os.lstat(os.path.join(r, x)).st_size; f += 1
            except OSError:
                pass
    return b, f


ok = False
try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1, quota='8G')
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
        img = bytes([w + 1]) * (CS * NCH)
        while time.monotonic() < stop:
            gate.wait()
            with lock:
                busy[0] += 1
            try:
                os.pwrite(fds[w], img, 0); os.fsync(fds[w]); res[w]['ok'] += 1
            except OSError as e:
                res[w]['err'][e.errno] = res[w]['err'].get(e.errno, 0) + 1
                time.sleep(0.05)
            finally:
                with lock:
                    busy[0] -= 1
    th = [threading.Thread(target=loop, args=(w,)) for w in range(4)]
    [t.start() for t in th]
    samples, nxt_s, nxt_r = [], 0.0, rot
    while time.monotonic() < stop:
        time.sleep(1)
        el = time.monotonic() - t0
        if el >= nxt_s:
            nxt_s += 30
            s = {'t': round(el), 'acked': sum(r['ok'] for r in res), 'store': [store(n) for n in (1, 2, 3)]}
            samples.append(s); print('SAMPLE', json.dumps(s), flush=True)
        if rot and el >= nxt_r and time.monotonic() < stop - 10:
            gate.clear()
            while True:
                with lock:
                    if not busy[0]:
                        break
                time.sleep(0.05)
            for fd in fds:
                os.close(fd)
            for m in mounts:
                m.close()
            mounts = [k.Mount(c, 1, f'ma{gen[0]}'), k.Mount(c, 2, f'mb{gen[0]}')]
            fds[:] = open_all(); nxt_r += rot
            gate.set()
    [t.join() for t in th]
    for fd in fds:
        os.close(fd)
    final = [store(n) for n in (1, 2, 3)]
    # The last acknowledged write: one image, then every view must equal it.
    img = bytes([0xA5]) * (CS * NCH)
    fd = os.open(mounts[0].path / 'f', os.O_WRONLY); os.pwrite(fd, img, 0); os.fsync(fd); os.close(fd)
    views = [(m.path / 'f').read_bytes() for m in mounts]
    for n in (1, 2, 3):
        m = k.Mount(c, n, f'cold{n}'); views.append((m.path / 'f').read_bytes()); m.close()
    reads_equal = all(v == img for v in views)
    k.assert_replicas_identical(c)
    out = dict(secs=secs, rotate=rot, acked=sum(r['ok'] for r in res), acked_each=[r['ok'] for r in res],
               errors=[r['err'] for r in res], remounts=gen[0] - 1, final_store=final,
               peak_bytes=[max(s['store'][i][0] for s in samples) for i in range(3)], samples=samples,
               reads_equal=reads_equal, replicas_identical=True)
    print('RESULT', json.dumps(out), flush=True)
    ok = reads_equal and not any(r['err'] for r in res)
    for m in mounts:
        m.close()
finally:
    c.stop_all()
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
sys.exit(0 if ok else 1)
