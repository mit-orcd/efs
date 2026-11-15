#!/usr/bin/env python3
"""Bounded K133 timing follow-up. See the finding for quiet-window prerequisites.
Retains every fixture/log; never removes a store. Run from the source root.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k


def emit(**row):
    print(json.dumps(row, sort_keys=True), flush=True)


def deadline(_signum, _frame):
    raise TimeoutError('whole-fixture wall deadline; retaining fixture')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--owned-root', type=Path, required=True, help='new, absent path on disk, outside Git')
    p.add_argument('--quiet-window', required=True, help='operator-confirmed window/coordination reference')
    p.add_argument('--seconds', type=int, default=150, choices=range(120, 181))
    p.add_argument('--source-commit', help='exact archive commit, required when .git is absent')
    p.add_argument('--profile', action='store_true', help='separate attribution run only')
    a = p.parse_args()
    host = socket.gethostname()
    if host == 'intel2':
        gate = Path('/tmp/efs-intel2-four-task-gate.lock')
    elif host.startswith('amd'):
        gate = Path('/tmp/efs-amd-investigation-gate.lock')
    elif host in ('node9900', 'node9901', 'fstor007-mgmt', 'fstor007', 'nuc'):
        gate = Path('/tmp/efs-' + host + '-throughput-decay-gate.lock')
    else:
        p.error('host not authorized for this investigation')
    # Atomic cooperative exclusion; never touch an existing owner.
    gate.mkdir()
    owner = gate / 'throughput-decay-owner.json'
    c = None
    fds = []
    stop = threading.Event()
    try:
        owner.write_text(json.dumps(dict(task='throughput-decay', pid=os.getpid(),
            ownedroot=str(a.owned_root.resolve()), quiet_window=a.quiet_window)))
        a.owned_root.mkdir(parents=True, exist_ok=False)
        if ROOT == a.owned_root.resolve() or ROOT in a.owned_root.resolve().parents:
            raise ValueError('fixture must be outside source checkout')
        signal.signal(signal.SIGALRM, deadline)
        signal.alarm(300)
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_')}
        env['EFS_TRANSPORT'] = 'tcp'
        if a.profile:
            env['EFS_WRITE_PROF'] = '1'
        source = a.source_commit or subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        if len(source) != 40 or any(x not in '0123456789abcdef' for x in source):
            raise ValueError('source identity must be a full lowercase commit hash')
        identity = {}
        for b in (k.EFSD, k.MGMT, k.FUSE):
            identity[str(b.relative_to(ROOT))] = hashlib.sha256(b.read_bytes()).hexdigest()
        emit(event='identity', source=source,
             binaries=identity, command=sys.argv, host=host, profile=a.profile,
             topology='3 members TCP, 2 mounts, 4 own-file writers, 8x128KiB pwrite(0)+fsync, 1GiB/member')
        c = k.Cluster(a.owned_root, 'cluster', (1, 2, 3), env)
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        mounts = [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
        fds = [os.open(mounts[w % 2].path / f'f{w}', os.O_WRONLY | os.O_CREAT, 0o644) for w in range(4)]
        rows = [dict(ok=0, errors=0, pwrite_s=0., fsync_s=0., max_s=0.) for _ in fds]
        mu = threading.Lock()
        start = time.monotonic()
        end = start + a.seconds
        emit(event='workload-start', monotonic=start, unix=time.time())

        def writer(w):
            while not stop.is_set() and time.monotonic() < end:
                t = time.monotonic()
                try:
                    # Same allocation, payload, offset and fsync semantics as retained K133 driver.
                    wrote = os.pwrite(fds[w], bytes([w + 1]) * (8 * 128 * 1024), 0)
                    mid = time.monotonic()
                    if wrote != 8 * 128 * 1024:
                        raise OSError('short pwrite')
                    os.fsync(fds[w])
                    done = time.monotonic()
                    with mu:
                        r = rows[w]
                        r['ok'] += 1
                        r['pwrite_s'] += mid - t
                        r['fsync_s'] += done - mid
                        r['max_s'] = max(r['max_s'], done - t)
                except OSError as e:
                    with mu:
                        rows[w]['errors'] += 1
                    emit(event='operation-error', writer=w, error=str(e))
                    stop.set()

        threads = [threading.Thread(target=writer, args=(w,), daemon=True) for w in range(4)]
        for t in threads:
            t.start()
        last = start
        prev = [dict(r) for r in rows]
        while time.monotonic() < end and not stop.is_set():
            stop.wait(min(10, max(0, end - time.monotonic())))
            now = time.monotonic()
            with mu:
                current = [dict(r) for r in rows]
            delta = [{key: r[key] - old[key] for key in ('ok', 'errors', 'pwrite_s', 'fsync_s')}
                     for r, old in zip(current, prev)]
            emit(event='window', start_s=last-start, end_s=now-start, elapsed_s=now-last,
                 ops_s=sum(r['ok'] for r in delta)/(now-last), writers=delta,
                 cumulative=current)
            last, prev = now, current
            c.check_alive()
        stop.set()
        for t in threads:
            t.join(timeout=max(0, start + a.seconds + 35 - time.monotonic()))
        if any(t.is_alive() for t in threads):
            raise TimeoutError('writer failed to drain within 35s; retained')
        for fd in fds:
            os.close(fd)
        fds.clear()
        emit(event='complete', writers=rows, result='FAIL' if any(r['errors'] for r in rows) else 'PASS-workload-only')
    finally:
        stop.set()
        if c:
            c.stop_all()  # only processes/mounts created by this Cluster
            emit(event='cleanup', mounts_remaining=[str(m.path) for m in c.mounts if m.mounted()],
                 processes_remaining=[p.pid for p in c.procs.values() if p.poll() is None], retained=str(a.owned_root))
        signal.alarm(0)
        owner.unlink(missing_ok=True)
        gate.rmdir()  # fails if another file appeared; never recursive


if __name__ == '__main__':
    main()
