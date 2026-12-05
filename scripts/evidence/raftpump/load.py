#!/usr/bin/env python3
"""raftpump piece 1: a mixed metadata load from one mount on three loopback members.

Usage: EFS_RAFTPUMP_OBS_DIR=<dir> python3 scripts/evidence/raftpump/load.py [TREE]
TREE is a built tree (make all, make tests/faults/efsd), plain or with scripts/evidence/raftpump/obs.patch
(counts) or proto.patch (the one-sync prototype) applied.
RUN_SECONDS (default 70) and THREADS (default 4) set the load. Node 1 leads both groups, so nodes 2 and 3
follow both. LEADERS=split puts group 0 on node 1 and group 2 on node 2, so only node 3 follows both.
READERS (default 0) adds reader threads: each loops readdir() of a directory of 32 existing files, stat() of
each of them, and readdir() of one writer's directory; it prints reads/s and the stat() median.
Each member writes one line per pump pass to <dir>/obs-n<i>.txt (the patch's EFS_RAFTPUMP_OBS).
Each thread works in its own directory: open(O_CREAT) and write 1 byte, close, rename() within the
directory, unlink(), in a loop until the deadline. Prints uptime before and after, the loop count, files/s
(loops per second) and the median and p90 latency of the create (open+write+close), rename and unlink calls.
Summarize with scripts/evidence/raftpump/summarize.py <dir>/obs-n2.txt."""
import os, statistics, subprocess, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

SECONDS = int(os.environ.get('RUN_SECONDS', '70'))
SPLIT = os.environ.get('LEADERS', 'one') == 'split'
READERS = int(os.environ.get('READERS', '0'))
FIXED = 32
THREADS = int(os.environ.get('THREADS', '4'))
OBS = Path(os.environ['EFS_RAFTPUMP_OBS_DIR']).resolve()


def worker(d, deadline, out, idx, lat):
    n = 0
    pc = time.perf_counter
    while time.monotonic() < deadline:
        a, b = d / ('f%d' % n), d / ('r%d' % n)
        t0 = pc()
        fd = os.open(a, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o644)
        os.write(fd, b'x')
        os.close(fd)
        t1 = pc()
        os.rename(a, b)
        t2 = pc()
        os.unlink(b)
        t3 = pc()
        lat['create'].append(t1 - t0)
        lat['rename'].append(t2 - t1)
        lat['unlink'].append(t3 - t2)
        n += 1
    out[idx] = n


def reader(ro, dirs, deadline, out, idx, lat):
    n = 0
    pc = time.perf_counter
    k_ = idx
    while time.monotonic() < deadline:
        names = os.listdir(ro)
        n += 1
        for name in names:
            t0 = pc()
            os.stat(ro / name)
            lat['stat'].append(pc() - t0)
            n += 1
        os.listdir(dirs[k_ % len(dirs)])
        k_ += 1
        n += 1
    out[idx] = n


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    OBS.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='efs-raftpump-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and x != 'EFS_RAFTPUMP_OBS'}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_RAFTPUMP_OBS': str(OBS / ('obs-n%d.txt' % i))})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        if SPLIT:
            print('leaders g0', k.place_leaders(c, 1, groups=(0,), timeout=15), flush=True)
            print('leaders g2', k.place_leaders(c, 2, groups=(2,), timeout=15), flush=True)
            print('placement', c.leader_placement(1), flush=True)
        else:
            print('leaders', k.place_leaders(c, 1, groups=(0, 2), timeout=15), flush=True)
        m = k.Mount(c, 1, 'mnt')
        dirs = []
        for t in range(THREADS):
            d = m.path / ('d%d' % t)
            d.mkdir()
            dirs.append(d)
        ro = m.path / 'ro'
        ro.mkdir()
        for j in range(FIXED):
            (ro / ('s%d' % j)).write_bytes(b'x')
        print('uptime before:', subprocess.check_output(['uptime'], text=True).strip(), flush=True)
        t0 = time.monotonic()
        print('load start %d' % int(time.clock_gettime(time.CLOCK_MONOTONIC) * 1e6), flush=True)
        deadline = t0 + SECONDS
        out = [0] * THREADS
        lat = {'create': [], 'rename': [], 'unlink': []}
        ts = [threading.Thread(target=worker, args=(dirs[t], deadline, out, t, lat)) for t in range(THREADS)]
        rout = [0] * READERS
        rlat = {'stat': []}
        ts += [threading.Thread(target=reader, args=(ro, dirs, deadline, rout, t, rlat)) for t in range(READERS)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        end = int(time.clock_gettime(time.CLOCK_MONOTONIC) * 1e6)
        print('load end %d' % end, flush=True)
        print('uptime after:', subprocess.check_output(['uptime'], text=True).strip(), flush=True)
        print('loops per thread (open+write+close, rename, unlink each): %r, total %d in %.1f s' %
              (out, sum(out), time.monotonic() - t0), flush=True)
        print('files/s %.2f' % (sum(out) / SECONDS), flush=True)
        if READERS:
            xs = sorted(rlat['stat'])
            print('readers %d: reads/s %.1f (readdir and stat calls); stat us: n=%d median %.0f p90 %.0f' % (
                READERS, sum(rout) / SECONDS, len(xs), 1e6 * statistics.median(xs) if xs else 0,
                1e6 * xs[int(0.9 * (len(xs) - 1))] if xs else 0), flush=True)
        for op in ('create', 'rename', 'unlink'):
            xs = sorted(lat[op])
            print('%s us: n=%d median %.0f p90 %.0f' % (op, len(xs), 1e6 * statistics.median(xs),
                                                       1e6 * xs[int(0.9 * (len(xs) - 1))]), flush=True)
    finally:
        c.stop_all()
    return 0


sys.exit(main())
