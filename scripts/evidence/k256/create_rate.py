#!/usr/bin/env python3
"""K256: files created per second with both metadata leaders on one member against on two, placement forced.

Each thread loops open(O_CREAT|O_EXCL) + pwrite() of 4 KiB + close() in a directory of its own for --seconds.
Every run is a new three-member cluster; before any mount, groups 0 and 2 are moved with `efs-mgmt raft-step-down`.
Arms alternate. One JSON line per run: files/s, leaders (asked and found at the end), the mounts' members, and the CPU
seconds of the busiest threads of each member during the load. A final line gives medians, ranges and together/split.
Run from a built tree (efsd, efs-fuse, efs-mgmt) with EFS_STORE_ROOT on a data disk; --work is an empty directory
under /data1/efs/mounts (the mount points go there, AGENTS.md).
With --attach LOGDIR the three members already run (on three hosts, three_hosts.sh): only placement, mount and load.
"""
import json, os, statistics, sys, threading, time
from fractions import Fraction
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402

a = h.parse(__doc__, lambda p: [p.add_argument('--runs', type=int, default=6, help='runs per arm'),
                                p.add_argument('--seconds', type=float, default=4),
                                p.add_argument('--mounts', type=int, default=1),
                                p.add_argument('--threads', type=int, default=32, help='per mount'),
                                p.add_argument('--arms', default='together,split'),
                                p.add_argument('--first-run', type=int, default=0),
                                p.add_argument('--attach', type=Path, help='directory with n1.log..n3.log of running members'),
                                p.add_argument('--ips', help='with --attach: the three members\' addresses'),
                                p.add_argument('--port', type=int, default=23456)])
TICK = os.sysconf('SC_CLK_TCK')


def thread_cpu(pid):
    out = {}
    for task in Path(f'/proc/{pid}/task').iterdir():
        try:
            stat = (task / 'stat').read_text()
        except OSError:
            continue
        name = stat[stat.index('(') + 1:stat.rindex(')')]
        f = stat[stat.rindex(')') + 2:].split()
        out[f'{name}/{task.name}'] = (int(f[11]) + int(f[12])) / TICK
    return out


def worker(directory, until, receipt):
    n = 0
    try:
        while time.monotonic_ns() < until:
            fd = os.open(directory / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            try:
                written = os.pwrite(fd, b'd' * 4096, 0)
                if written != 4096:
                    raise OSError(f'short pwrite: {written}/4096')
            finally:
                os.close(fd)
            n += 1
        if not n:
            raise RuntimeError('no completed files')
    except Exception as exc:
        receipt['error'] = repr(exc)
        if exc.__context__ is not None:
            receipt['prior_error'] = repr(exc.__context__)
    else:
        receipt['ok'] = True
    finally:
        receipt['files'] = n


def run(r, arm):
    first = 1 + (r + r // 3) % 3
    want = (first, first) if arm == 'together' else (first, first % 3 + 1)
    env = h.base_env(a)
    sub = a.work / f'{arm}{r}'
    sub.mkdir()
    hosts = {i: a.rdma_ip for i in (1, 2, 3)} if a.rdma_ip else None
    if a.attach:
        c = h.Cluster.__new__(h.Cluster)
        c.dir, c.mnt, c.env, c.dead = a.attach, sub / '.m', env, None
        c.ports, c.hosts = {i: a.port + i - 1 for i in (1, 2, 3)}, dict(zip((1, 2, 3), a.ips.split(',')))
        c.procs, c.mounts, c.mount_logs, c.notes = {}, [], [], []
    else:
        c = h.Cluster(sub, 'c', [1, 2, 3], env, hosts=hosts)
    row = {'run': r, 'arm': arm, 'asked': want, 'logs': str(c.dir.resolve())}
    mounts = []
    try:
        if a.attach:
            for i in (1, 2, 3):
                c.wait_log(i, r'raft-host: formed: 3 members')
        else:
            h.form(c, quota='4G')
        for group, member in zip((0, 2), want):
            h.place_leaders(c, member, groups=(group,))
        on = [1 + (r + i) % 3 for i in range(a.mounts)]
        mounts = [h.Mount(c, node, f'm{i}') for i, node in enumerate(on)]
        dirs = []
        for i, m in enumerate(mounts):
            for t in range(a.threads):
                dirs.append(m.path / f'{i}-{t}')
                os.mkdir(dirs[-1])
        time.sleep(1)  # the mkdirs are not part of the load
        pids = {i: p.pid for i, p in c.procs.items()}  # none with --attach
        before = {i: thread_cpu(p) for i, p in pids.items()}
        workers = [dict(id=i, ok=False, files=0) for i in range(len(dirs))]
        duration = round(Fraction(str(a.seconds)) * 10**9)
        if duration <= 0 or not workers:
            raise ValueError('need positive duration and workers')
        start = time.monotonic_ns()
        pool = [threading.Thread(target=worker, args=(d, start + duration, receipt))
                for d, receipt in zip(dirs, workers)]
        # Finish earlier workers before mount cleanup if a later start fails.
        started = 0
        try:
            for t in pool:
                t.start()
                started += 1
        finally:
            for i in range(started):
                pool[i].join()
        elapsed = time.monotonic_ns() - start
        if elapsed < duration or not all(w['ok'] for w in workers):
            raise RuntimeError('incomplete create load: ' + json.dumps(dict(
                run=r, arm=arm, elapsed_ns=elapsed, workers=workers)))
        rate = round(Fraction(sum(w['files'] for w in workers) * 10**9, elapsed))
        took = round(Fraction(elapsed, 10**9), 2)
        cpu = {}
        for i, p in pids.items():
            used = {k: round(v - before[i].get(k, 0), 2) for k, v in thread_cpu(p).items()}
            cpu[i] = {'total': round(sum(used.values()), 1),
                      'top': sorted(used.items(), key=lambda kv: -kv[1])[:5]}
        found = c.leader_placement(1)
        by_id = {c.node_id(i): i for i in (1, 2, 3)}
        row.update(files_per_s=rate, took=int(took) if took.denominator == 1 else float(took),
                   elapsed_ns=elapsed, workers=workers,
                   load=dict(threads=a.threads, mounts=a.mounts,
                             seconds=int(a.seconds) if float(a.seconds).is_integer() else a.seconds),
                   leaders=(by_id[found[0]], by_id[found[2]]), mount_members=on, cpu_s=cpu)
    finally:
        for m in mounts:
            m.close()
        if not a.attach:
            c.stop_all()
    print(json.dumps(row), flush=True)
    return row


rows = [run(r, arm) for r in range(a.first_run, a.first_run + a.runs) for arm in a.arms.split(',')]
summary = {}
for arm in a.arms.split(','):
    rates = [x['files_per_s'] for x in rows if x['arm'] == arm and tuple(x['leaders']) == tuple(x['asked'])]
    if rates:
        summary[arm] = {'n': len(rates), 'median': statistics.median(rates), 'min': min(rates), 'max': max(rates)}
if len(summary) == 2:
    summary['together/split'] = round(summary['together']['median'] / summary['split']['median'], 2)
print('SUMMARY', json.dumps(summary))
