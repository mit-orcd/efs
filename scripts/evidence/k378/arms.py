#!/usr/bin/env python3
"""K378 landing condition: client write and read latency and errors while a rebuild of at least --marks degraded
chunks runs, against the same load with none, on one host, arms alternating.

Every run is a new three-member cluster (loopback, TCP) and one mount on member 1. Both arms first write --gib GiB
through the mount; in the `rebuild` arm member 3 is stopped for that write, so every chunk is acknowledged degraded,
then started again and the load runs until the leaders report no pending mark (or --max-seconds). In the `none` arm
all members stay up and the load runs for as long as the last `rebuild` arm took (--seconds without one).
Load: one writer (open, pwrite 1 MiB, fsync, close, a new file each time) and one reader (read 1 MiB of a file the
writer finished, through a new open), in a directory of their own. One JSON line per run: calls, p50/p99/max in
ms and errno counts for each, the degraded counts before and after, the rebuild's duration.
Run from a built tree (efsd, efs-fuse, efs-mgmt) with EFS_STORE_ROOT on a data disk; --work is an empty directory
under the mount root of the host (/tmp/efs/mounts/<run> on fcstor)."""
import json, os, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'task-gg'))
import common as h  # noqa: E402
import degraded  # noqa: E402

a = h.parse(__doc__, lambda p: [p.add_argument('--runs', type=int, default=3, help='runs per arm'),
                                p.add_argument('--marks', type=int, default=32768),
                                p.add_argument('--gib', type=float, default=4.5),
                                p.add_argument('--seconds', type=float, default=60),
                                p.add_argument('--max-seconds', type=float, default=900),
                                p.add_argument('--arms', default='rebuild,none'),
                                p.add_argument('--quota', default='16G')])
MIB = 1 << 20


def fill(mount, gib, threads=4):
    """gib GiB in 64 MiB files, fsynced."""
    want = int(gib * 1024 // 64)
    todo = list(range(want))
    lock = threading.Lock()

    def one():
        buf = b'f' * MIB
        while True:
            with lock:
                if not todo:
                    return
                n = todo.pop()
            fd = os.open(mount / f'fill{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            for off in range(64):
                os.pwrite(fd, buf, off * MIB)
            os.fsync(fd)
            os.close(fd)

    pool = [threading.Thread(target=one) for _ in range(threads)]
    for t in pool:
        t.start()
    for t in pool:
        t.join()


def load(d, stop, out):
    """The writer and the reader run until stop is set; out gets ('w'|'r', seconds, errno or 0)."""
    done = []
    buf = b'l' * MIB

    def writer():
        n = 0
        while not stop.is_set():
            t = time.monotonic()
            err = 0
            try:
                fd = os.open(d / f'w{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                os.pwrite(fd, buf, 0)
                os.fsync(fd)
                os.close(fd)
                done.append(n)
            except OSError as e:
                err = e.errno
            out.append(('w', time.monotonic() - t, err))
            n += 1

    def reader():
        i = 0
        while not stop.is_set():
            if len(done) < 4:
                time.sleep(0.05)
                continue
            n = done[i % max(1, len(done) - 2)]
            i += 1
            t = time.monotonic()
            err = 0
            try:
                fd = os.open(d / f'w{n}', os.O_RDONLY)
                os.pread(fd, MIB, 0)
                os.close(fd)
            except OSError as e:
                err = e.errno
            out.append(('r', time.monotonic() - t, err))

    pool = [threading.Thread(target=writer), threading.Thread(target=reader)]
    for t in pool:
        t.start()
    return pool


def pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))] * 1000, 1) if xs else None


def pending(c):
    for node in (1, 2, 3):
        try:
            p = degraded.status(h, c.env, c, node)[0]
        except (AssertionError, OSError):
            continue
        if p is not None:
            return p
    return None


def run(r, arm, last_rebuild):
    env = h.base_env(a)
    sub = a.work / f'{arm}{r}'
    sub.mkdir()
    c = h.cluster(a, 'c', [1, 2, 3], env)
    row = {'run': r, 'arm': arm, 'logs': str(c.dir.resolve())}
    m = None
    try:
        h.form(c, quota=a.quota)
        m = h.Mount(c, 1, 'm0')
        d = m.path / 'load'
        os.mkdir(d)
        if arm == 'rebuild':
            c.stop(3)
        fill(m.path, a.gib)
        row['marks_before'] = pending(c) if arm == 'rebuild' else 0
        if arm == 'rebuild':
            assert row['marks_before'] and row['marks_before'] >= a.marks, row
        out, stop = [], threading.Event()
        pool = load(d, stop, out)
        t0 = time.monotonic()
        if arm == 'rebuild':
            c.restart(3, quota=a.quota)
            while time.monotonic() - t0 < a.max_seconds:
                time.sleep(1)
                p = pending(c)
                if p == 0:
                    break
            row['rebuild_s'] = round(time.monotonic() - t0, 1)
            row['marks_after'] = pending(c)
        else:
            time.sleep(last_rebuild or a.seconds)
            row['rebuild_s'] = round(time.monotonic() - t0, 1)
        stop.set()
        for t in pool:
            t.join()
        for kind in 'wr':
            xs = [s for k, s, e in out if k == kind and not e]
            errs = {}
            for k, s, e in out:
                if k == kind and e:
                    errs[os.strerror(e)] = errs.get(os.strerror(e), 0) + 1
            row[kind] = {'calls': len(xs), 'p50_ms': pct(xs, .5), 'p99_ms': pct(xs, .99), 'max_ms': pct(xs, 1), 'errors': errs}
    finally:
        if m:
            m.close()
        c.stop_all()
    print(json.dumps(row), flush=True)
    return row


rows, last = [], None
for r in range(a.runs):
    for arm in a.arms.split(','):
        row = run(r, arm, last)
        rows.append(row)
        if arm == 'rebuild' and row.get('rebuild_s'):
            last = row['rebuild_s']
print('SUMMARY', json.dumps({arm: [(x['w']['p99_ms'], x['r']['p99_ms']) for x in rows if x['arm'] == arm] for arm in a.arms.split(',')}))
