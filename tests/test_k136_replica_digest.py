#!/usr/bin/env python3
"""K136: the members of a Raft group hold identical rows after a load that aborts publications.

Three members (1 GiB quota each), two mounts (n1, n2), four writers rewrite the 8 chunks of one file with a whole
image and fsync, so whole-file races abort publication transactions across both groups. Every ROTATE seconds all
writers pause, both mounts are unmounted (their sessions are revoked, which starts the abandoned-upload collector)
and mounted again. After SECS the writers stop and `assert_replicas_identical` (efs-mgmt kvdigest on each member:
one applied index on every member, equal digests per key kind) must hold for both groups. On devel `13d2c6714` the
members differ: an apply of one group read the other group's ABORT decision (K136).
Usage: test_k136_replica_digest.py [SECS [ROTATE]]. Skipped (NOTRUN) without FUSE."""
import os, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

if not k.fuse_ok():
    print('K136 replica digest: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS, NCH = 128 * 1024, 8
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 240.0
rot = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
work = Path(tempfile.mkdtemp(prefix='efs-k136-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
passed = False
try:
    for n in (1, 2, 3):
        # 1G fills on a fast host (K133: stores grow while clients stay mounted)
        c.start(n, join=None if n == 1 else 1, quota='8G')
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    mounts = [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
    gen = [0]
    fds = []

    def open_all():
        gen[0] += 1
        fds[:] = [os.open(mounts[w % 2].path / 'f', os.O_WRONLY | os.O_CREAT, 0o644) for w in range(4)]
    open_all()
    t0 = time.monotonic()
    stop = t0 + secs
    acked = [0] * 4
    gate = threading.Event()
    gate.set()
    done = threading.Event()   # never set: a timed wait for the rotation schedule
    busy, lock = [0], threading.Lock()
    idle = threading.Condition(lock)

    def loop(w):
        while time.monotonic() < stop:
            gate.wait()
            with lock:
                busy[0] += 1
            try:
                os.pwrite(fds[w], bytes([w + 1]) * (CS * NCH), 0)
                os.fsync(fds[w])
                acked[w] += 1
            except OSError:
                pass   # ENOSPC/EIO while the quota is full are not the subject
            finally:
                with idle:
                    busy[0] -= 1
                    idle.notify_all()
    th = [threading.Thread(target=loop, args=(w,), daemon=True) for w in range(4)]
    [t.start() for t in th]
    nxt = rot
    while time.monotonic() < stop:
        done.wait(max(0.0, min(t0 + nxt, stop) - time.monotonic()))   # the next rotation, or the end
        if time.monotonic() - t0 >= nxt and time.monotonic() < stop - 10:
            gate.clear()
            with idle:
                idle.wait_for(lambda: busy[0] == 0)
            for fd in fds:
                os.close(fd)
            for m in mounts:
                m.close()
            mounts = [k.Mount(c, 1, f'ma{gen[0]}'), k.Mount(c, 2, f'mb{gen[0]}')]
            open_all()
            gate.set()
            nxt += rot
    [t.join() for t in th]
    for fd in fds:
        os.close(fd)
    for m in mounts:
        m.close()
    print(f'K136 writers done after {secs:.0f} s: acknowledged {acked}, {gen[0]} mount generations', flush=True)
    assert all(acked), f'a writer made no progress: {acked}'
    k.assert_replicas_identical(c)
    passed = True
    print(f'K136 replica digest: PASS ({time.monotonic() - t0:.0f} s)')
finally:
    c.stop_all()
    if passed:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
