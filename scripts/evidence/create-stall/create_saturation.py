#!/usr/bin/env python3
"""Devel create stall: new files per second and per-call latency under a parallel create load, on the tree this
file sits in. Adapted from the K236 saturation script (claude/k236-finish ad2bedd77,
scripts/evidence/k236/create_saturation.py).

Three loopback members over TCP. Each thread loops open(O_CREAT|O_EXCL) [+ pwrite(SIZE)] [+ fsync()] + close() in a
directory of its own for SECONDS. Mount i attaches to member 1 + i % 3 (as the K236 script), or to member 1 for
every mount with --one-member.

Prints one JSON line per shape: files per second (total, per mount, per thread min/max), per-second completions,
open/pwrite/fsync/close latency (median, p99, max, in ms), errors by call and errno, calls still running at the
end, and the members' commit growth per file.

Usage: create_saturation.py [--seconds S] [--size BYTES] [--fsync] [--one-member] SHAPE...
  SHAPE is MOUNTSxTHREADS:WRITES, e.g. 1x8:1 4x8:0 (WRITES is 0 or 1).
Ports: set EFS_EVIDENCE_PORTS=LOW-HIGH (tests/k33_daemons.py) to keep the members' ports in a range."""
import argparse, errno, json, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k


def commits(cluster):
    rc, out = k.mgmt(cluster.env, 'raft-status', cluster.ep(1))
    return sum(int(c) for c in re.findall(r'group \d+ hosted=\d+ .*?commit=(\d+)', out))


def space(cluster):
    """The status lines that name quota, used or free space (the members' own words)."""
    rc, out = k.mgmt(cluster.env, 'status', cluster.ep(1))
    return [l.strip() for l in out.splitlines() if re.search(r'quota|used|free', l, re.I)][:6]


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))] * 1000, 2)


class Worker(threading.Thread):
    def __init__(self, directory, args, writes, start, until):
        super().__init__(daemon=True)
        self.d, self.a, self.writes, self.start_t, self.until = directory, args, writes, start, until
        self.count, self.lat, self.errors, self.done_at = 0, {'open': [], 'pwrite': [], 'fsync': [], 'close': []}, {}, []
        self.in_call = None   # (call name, monotonic start) while a call runs

    def call(self, name, fn, *a):
        t = time.monotonic()
        self.in_call = (name, t)
        try:
            return fn(*a)
        except OSError as e:
            key = f'{name}:{errno.errorcode.get(e.errno, e.errno)}'
            self.errors[key] = self.errors.get(key, 0) + 1
            return None
        finally:
            self.lat[name].append(time.monotonic() - t)
            self.in_call = None

    def run(self):
        data = b'd' * self.a.size
        n = 0
        while time.monotonic() < self.until:
            fd = self.call('open', os.open, self.d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            n += 1
            if fd is None:
                continue
            if self.writes:
                self.call('pwrite', os.pwrite, fd, data, 0)
            if self.a.fsync:
                self.call('fsync', os.fsync, fd)
            self.call('close', os.close, fd)
            self.count += 1
            self.done_at.append(time.monotonic() - self.start_t)


def shape(cluster, mounts, threads, writes, tag, idle_per_s, a):
    dirs = []
    for m, mount in enumerate(mounts):
        for t in range(threads):
            d = mount.path / f'{tag}-{m}-{t}'
            os.mkdir(d)
            dirs.append((m, d))
    time.sleep(1)   # the mkdirs and the last shape's releases are not counted
    space_before = space(cluster)
    before, start = commits(cluster), time.monotonic()
    pool = [Worker(d, a, writes, start, start + a.seconds) for m, d in dirs]
    for w in pool:
        w.start()
    # A call that never returns is a finding, not a reason to hang the run: wait at most GRACE past the end.
    for w in pool:
        w.join(max(0, start + a.seconds + a.grace - time.monotonic()))
    took = time.monotonic() - start
    stuck = [{'call': w.in_call[0], 'running_s': round(time.monotonic() - w.in_call[1], 1)}
             for w in pool if w.is_alive() and w.in_call]
    time.sleep(1)
    grown = commits(cluster) - before - idle_per_s * (took + 1)
    files = sum(w.count for w in pool)
    per_mount = [round(sum(w.count for (m, _), w in zip(dirs, pool) if m == i) / a.seconds) for i in range(len(mounts))]
    per_thread = sorted(w.count for w in pool)
    secs = int(a.seconds) + 1
    timeline = [0] * secs
    for w in pool:
        for t in w.done_at:
            timeline[min(secs - 1, int(t))] += 1
    lat = {}
    for call in ('open', 'pwrite', 'fsync', 'close'):
        xs = [x for w in pool for x in w.lat[call]]
        if xs:
            lat[call] = {'n': len(xs), 'p50_ms': pct(xs, .5), 'p99_ms': pct(xs, .99), 'max_ms': pct(xs, 1)}
    errors = {}
    for w in pool:
        for key, n in w.errors.items():
            errors[key] = errors.get(key, 0) + n
    return {'commits_per_s': round((grown + idle_per_s * (took + 1)) / (took + 1)), 'space_before': space_before,
            'space_after': space(cluster), 'files_per_s': round(files / a.seconds), 'per_mount_per_s': per_mount,
            'per_thread_files_min_max': [per_thread[0], per_thread[-1]], 'per_second': timeline,
            'latency': lat, 'errors': errors, 'stuck': stuck, 'loop_s': round(took, 1),
            'commits_per_file': round(grown / files, 2) if files else None}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--seconds', type=float, default=4)
    p.add_argument('--grace', type=float, default=60)
    p.add_argument('--size', type=int, default=4096)
    p.add_argument('--fsync', action='store_true')
    p.add_argument('--quota', default='1G', help='per-member quota (k33_daemons default 1G)')
    p.add_argument('--one-member', action='store_true')
    p.add_argument('shapes', nargs='+')
    a = p.parse_args()
    shapes = []
    for s in a.shapes:
        m = re.fullmatch(r'(\d+)x(\d+):([01])', s)
        if not m:
            p.error(f'bad shape {s!r}')
        shapes.append((s, int(m[1]), int(m[2]), int(m[3])))
    work = Path(tempfile.mkdtemp(prefix='efs-createstall-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    cluster = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1, quota=a.quota)
        cluster.wait_members([1, 2, 3], 3)
        need = max(s[1] for s in shapes)
        mounts = [k.Mount(cluster, 1 if a.one_member else 1 + i % 3, f'm{i}') for i in range(need)]
        time.sleep(2)
        idle0 = commits(cluster); time.sleep(2); idle = (commits(cluster) - idle0) / 2
        print(json.dumps({'work': str(work), 'ports': cluster.ports, 'size': a.size, 'fsync': a.fsync,
                          'one_member': a.one_member, 'seconds': a.seconds, 'quota': a.quota,
                          'member_pids': {i: pr.pid for i, pr in cluster.procs.items()},
                          'mount_pids': [m.p.pid for m in mounts]}), flush=True)
        for i, (name, nm, threads, writes) in enumerate(shapes):
            r = shape(cluster, mounts[:nm], threads, writes, f's{i}', idle, a)
            print(json.dumps({'shape': name, **r}), flush=True)
            if r['stuck']:
                break   # a stuck call poisons later shapes; CREATESTALL_KEEP=1 holds the cluster instead
        if os.environ.get('CREATESTALL_KEEP'):
            print(json.dumps({'keep': str(work)}), flush=True)
            input()   # hold the cluster until stdin closes or a line arrives
    finally:
        cluster.stop_all()
    shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
