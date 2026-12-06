#!/usr/bin/env python3
"""K236 (D83): how long each call of a new file's life takes on one mount, on the tree this file is run in.

Three loopback members (TCP; set TMPDIR to a disk file system to have the stores on a disk), one mount, files in a
subdirectory. For N new files without a write and N with one 4 KiB pwrite(): the median of open(O_CREAT | O_EXCL),
pwrite() and close() each, in microseconds, and the commits of all groups per file. With PAUSE_MS the loop sleeps
that long after every close(), so a call does not queue behind what the mount sends for the file before it.
With GAP_MS the loop sleeps that long between pwrite() and close() (not counted in either).
Usage: per_call.py [N, default 200] [PAUSE_MS, default 0] [GAP_MS, default 0]"""
import json, os, re, shutil, statistics, sys, tempfile, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
PAUSE = (float(sys.argv[2]) if len(sys.argv) > 2 else 0) / 1000
GAP = (float(sys.argv[3]) if len(sys.argv) > 3 else 0) / 1000


def commits(cluster):
    rc, out = k.mgmt(cluster.env, 'raft-status', cluster.ep(1))
    return sum(int(c) for c in re.findall(r'group \d+ hosted=\d+ .*?commit=(\d+)', out))


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k236-call-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    cluster = k.Cluster(work, 'c', (1, 2, 3), env)
    out = {}
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        mount = k.Mount(cluster, 1, 'one')
        time.sleep(2)
        idle0 = commits(cluster); time.sleep(2); idle = (commits(cluster) - idle0) / 2
        for writes in (0, 1):
            d = mount.path / f'w{writes}'
            os.mkdir(d)
            time.sleep(1)
            took = {'open': [], 'pwrite': [], 'close': []}
            before, start = commits(cluster), time.monotonic()
            for i in range(N):
                t0 = time.perf_counter_ns()
                fd = os.open(d / f'f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                t1 = time.perf_counter_ns()
                if writes:
                    os.pwrite(fd, b'd' * 4096, 0)
                t2 = time.perf_counter_ns()
                time.sleep(GAP)
                t2b = time.perf_counter_ns()
                os.close(fd)
                t3 = time.perf_counter_ns()
                time.sleep(PAUSE)
                took['open'].append(t1 - t0); took['pwrite'].append(t2 - t1); took['close'].append(t3 - t2b)
            spent = time.monotonic() - start
            time.sleep(1)
            for call, values in took.items():
                if writes or call != 'pwrite':
                    out[f'w{writes}_{call}_us'] = round(statistics.median(values) / 1000)
            out[f'w{writes}_commits'] = round((commits(cluster) - before - idle * (spent + 1)) / N, 2)
        print(json.dumps(out))
    finally:
        cluster.stop_all()
    shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
