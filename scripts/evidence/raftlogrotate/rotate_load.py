#!/usr/bin/env python3
"""raftlogrotate piece 1: how long do log appends wait behind a raft log rotation's locked final step?

Usage: python3 scripts/evidence/raftlogrotate/rotate_load.py TREE
TREE is a tree patched with scripts/evidence/raftlogrotate/count_patch.py and built with
`make -j16 efs-fuse efs-mgmt tests/faults/efsd` (k33_daemons runs tests/faults/efsd).
Environment: SECS (default 300) load duration, THREADS (default 8) workers,
SNAP (default 4194304) EFS_FAULT_SNAP_BYTES: each member snapshots after that many bytes of new
commands and keeps that window, so its log file reaches the rotation trigger (file >= check_at,
at least 4 MiB, and >= 3 x live bytes) within seconds instead of after about 1.5 GiB.

Three loopback members (node 1 leads both groups), one mount on node 1. Each worker loops
open(O_CREAT|O_EXCL|O_WRONLY), close(), unlink() on names in its own directory until SECS is up.
Then it reads every member's log and prints, per member and in total:
rotations, the lock time of each final step and of each of its calls, and the waits on d->mu that
began while the rotation thread held it (count, count over 1 ms, longest, by caller).
Exit 0 when the run completed; the verdict (drop rule: no append waits over 1 ms) is the page's.
"""
import os, re, statistics, sys, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

SECS = float(os.environ.get('SECS', '300'))
THREADS = int(os.environ.get('THREADS', '8'))
SNAP = os.environ.get('SNAP', str(4 << 20))
WRITERS = {'disk_append', 'disk_save_hard', 'disk_truncate_from', 'disk_save_snap', 'disk_save_cfg'}


def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else 0


def summarize(label, text):
    rots = [dict(kv.split('=') for kv in m.group(1).split())
            for m in re.finditer(r'raftlogrotate-rot: (ok=1 [^\n]*)', text)]
    bad = len(re.findall(r'raftlogrotate-rot: ok=0', text))
    waits = [(m.group(1), int(m.group(2)), m.group(3))
             for m in re.finditer(r'raftlogrotate-wait: fn=(\S+) us=(\d+) phase=(\w+)', text)]
    print('%s: rotations=%d failed_final=%d' % (label, len(rots), bad))
    for f in ('x', 'tail', 'copy_us', 'fdatasync_us', 'rename_us', 'dirsync_us', 'final_us', 'hold_max_us'):
        xs = [int(r[f]) for r in rots]
        if xs:
            print('  %-13s median=%d p90=%d max=%d' % (f, statistics.median(xs), q(xs, 0.9), max(xs)))
    for phase in ('final', 'other'):
        for kind, sel in (('append', lambda fn: fn in WRITERS), ('sync', lambda fn: 'sync' in fn or 'defer' in fn),
                          ('read/other', lambda fn: fn not in WRITERS and 'sync' not in fn and 'defer' not in fn)):
            ws = [us for fn, us, ph in waits if ph == phase and sel(fn)]
            if ws:
                print('  waits phase=%s %-10s n=%d over_1ms=%d median=%d max=%d us' % (
                    phase, kind, len(ws), sum(1 for w in ws if w > 1000), statistics.median(ws), max(ws)))
        fns = {}
        for fn, us, ph in waits:
            if ph == phase:
                fns.setdefault(fn, []).append(us)
        for fn in sorted(fns):
            print('    %s %s n=%d max=%d us' % (phase, fn, len(fns[fn]), max(fns[fn])))
    return rots, waits


def main():
    work = Path(os.environ.get('TMPDIR', '/tmp')) / ('rlr-%d' % os.getpid())
    work.mkdir()
    print('work', work, flush=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_SNAP_BYTES=SNAP)
    print('uptime before:', os.popen('uptime').read().strip(), flush=True)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ops = [0] * THREADS
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        print('leaders', k.place_leaders(c, 1, groups=(0, 2), timeout=15), flush=True)
        m = k.Mount(c, 1, 'mnt')
        stop = time.time() + SECS

        def worker(t):
            d = m.path / ('w%d' % t)
            d.mkdir()
            n = 0
            while time.time() < stop:
                p = d / ('f%d' % n)
                os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
                os.unlink(p)
                n += 1
            ops[t] = n
        ts = [threading.Thread(target=worker, args=(t,)) for t in range(THREADS)]
        t0 = time.time()
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        el = time.time() - t0
        print('load: %d threads, %.0f s, %d create+unlink pairs (%.0f/s)' % (THREADS, el, sum(ops), sum(ops) / el),
              flush=True)
        print('uptime after:', os.popen('uptime').read().strip(), flush=True)
        all_rots, all_waits = [], []
        for i in (1, 2, 3):
            r, w = summarize('node %d' % i, c.log(i))
            all_rots += r
            all_waits += w
            sz = [(p.name, p.stat().st_size) for p in sorted((c.dir / ('n%d' % i)).rglob('raft.log'))]
            print('  raft.log now:', sz)
        fin = [us for fn, us, ph in all_waits if ph == 'final' and fn in WRITERS]
        print('TOTAL rotations=%d append_waits_final=%d over_1ms=%d max_us=%d' % (
            len(all_rots), len(fin), sum(1 for w in fin if w > 1000), max(fin) if fin else 0), flush=True)
    finally:
        c.stop_all()


main()
