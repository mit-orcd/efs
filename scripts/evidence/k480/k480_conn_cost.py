#!/usr/bin/env python3
"""K480: what one idle connection costs one member.

Three members on this host (k33 harness, ephemeral ports), one client mount on member 1 for stat().
Idle TCP connections are opened to member 1 and nothing is sent on them. After each step (0, 100, 1,024,
3,500 idle) the member's /proc numbers and the median of 30 stat() calls through the mount are recorded.
Run from the tree root with EFS_STORE_ROOT, TMPDIR and K480_DIR set by the caller (see the page for the commands).
"""
import json
import os
import resource
import socket
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, 'tests')
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

if not fuse_ok():
    print('K480: NOTRUN (FUSE unavailable)')
    raise SystemExit(2)
run = Path(os.environ['K480_DIR'])
run.mkdir(parents=True, exist_ok=True)
# Client-side descriptors only: raise this process's soft limit to its hard limit (no privilege).
soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
STEPS = [0, 100, 1024, 3500]
out = open(run / 'k480.jsonl', 'w')


def proc_status(pid):
    f = {}
    for line in open(f'/proc/{pid}/status'):
        key, _, val = line.partition(':')
        if key in ('Threads', 'VmRSS', 'VmData', 'VmLck'):
            f[key] = val.strip()
    f['fds'] = len(os.listdir(f'/proc/{pid}/fd'))
    return f


def stat_us(path):
    xs = []
    for _ in range(30):
        t0 = time.perf_counter()
        os.stat(path)
        xs.append((time.perf_counter() - t0) * 1e6)
    return round(statistics.median(xs), 1)


TRANSPORT = os.environ.get('K480_TRANSPORT', 'tcp')
env = dict(os.environ)
if TRANSPORT == 'rdma':
    env.update(EFS_TRANSPORT='rdma', EFS_RDMA_DEV='mlx5_0')
c = Cluster(run / 'c', 'k480', [1, 2, 3], env)
conns = []
mounts = []
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    m = Mount(c, 1, 'stat', env=env)
    probe = m.path / 'probe'
    probe.write_text('x')
    pid = c.procs[1].pid
    host, port = '127.0.0.1', c.ports[1]
    if TRANSPORT == 'rdma':
        # One RDMA connection per mount is not controllable: count member 1's threads (one per connection).
        base = proc_status(pid)
        for k in (1, 4, 8):
            while len(mounts) < k:
                mounts.append(Mount(c, 1, f'rdma{len(mounts)}', env=env))
            time.sleep(3)
            rec = {'transport': 'rdma', 'mounts': len(mounts), 'base_VmRSS': base['VmRSS'], 'base_Threads': base['Threads'], **proc_status(pid),
                   'threads_over_base': int(proc_status(pid)['Threads']) - int(base['Threads']),
                   'stat_us_median': stat_us(probe)}
            line = json.dumps(rec)
            print(line, flush=True)
            out.write(line + '\n')
            out.flush()
        raise SystemExit(0)
    for step in STEPS:
        while len(conns) < step:
            conns.append(socket.create_connection((host, port), timeout=10))
        time.sleep(3)  # let the accept loop finish its threads
        rec = {'idle': len(conns), 'nofile_soft_client': hard, **proc_status(pid),
               'stat_us_median': stat_us(probe)}
        line = json.dumps(rec)
        print(line, flush=True)
        out.write(line + '\n')
        out.flush()
finally:
    for s in conns:
        s.close()
    c.stop_all()
    out.close()
