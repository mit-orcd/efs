#!/usr/bin/env python3
"""txnbatch piece 2b: case A (a file renamed within one directory) with the batch-observation counters on.

Usage: python3 scripts/evidence/txnbatch/rename_hold_obs.py [TREE]   (TREE: a built tree, default this checkout)
SECS (default 60) sets how long case A runs.

Three loopback members with EFS_BATCH_OBS=1, node 1 leading both raft groups, one mount on node 1. One file in a
fresh directory at the mount root is renamed a -> b -> a ... one call at a time for SECS seconds, and on until node 1 dumps after that; each call's end time
(CLOCK_MONOTONIC, the clock the dump's mono_us uses) and duration are kept. Node 1 prints a cumulative `batch-obs {...}`
line at most every 5 s. For each pair of consecutive dumps the script prints the renames that ended between them
(count, median, p90 in us, renames done by the window's end, node 1's memtable bytes from its last `kv-obs`
line) next to the counter deltas: sync, hold_skip, hold_open/hold_close, durable_skip, and for
the hists hold_us, hold_depth, sync_us, sync_wait_us, sync_waiters: n, mean and the max seen so far (max is
cumulative, not per window). Windows are labelled fast (median under 10 ms) or slow. Exit 0 when the run produced at
least two dumps and every rename checked out."""
import json, os, statistics, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

SECS = float(os.environ.get('SECS', '60'))
COUNTERS = ('sync', 'hold_skip', 'hold_open', 'hold_close', 'durable_skip')
HISTS = ('hold_us', 'hold_depth', 'sync_us', 'sync_wait_us', 'sync_waiters')


def dumps(log):
    out, mt = [], 0
    for line in log.splitlines():
        if 'kv-obs: mt_bytes=' in line:  # printed (when changed) by the same periodic render, before batch-obs
            mt = int(line.split('mt_bytes=')[1].split()[0])
        at = line.find('batch-obs {')  # after the log's timestamp
        if at >= 0:
            out.append(json.loads(line[at + len('batch-obs '):]))
            out[-1]['mt_bytes'] = mt
    return out


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-txnbatch-obs-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_BATCH_OBS'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    calls, ok = [], True
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        print('leaders', k.place_leaders(c, 1, groups=(0, 2), timeout=15), flush=True)
        m = k.Mount(c, 1, 'mnt')
        d = m.path / 'obs-a'
        d.mkdir()
        (d / 'a').write_bytes(b'a')
        ino = os.stat(d / 'a').st_ino
        names = ('a', 'b')
        end = time.monotonic() + SECS
        n = 0
        while True:
            if time.monotonic() >= end and n % 20 == 0:
                ds = dumps(c.log(1))  # keep renaming until a dump closes the last window
                if (ds and ds[-1]['mono_us'] >= end * 1e6) or time.monotonic() > end + 30:
                    break
            t0 = time.monotonic()
            os.rename(d / names[n % 2], d / names[(n + 1) % 2])
            t1 = time.monotonic()
            calls.append((t1 * 1e6, (t1 - t0) * 1e6))
            n += 1
        ok = os.stat(d / names[n % 2]).st_ino == ino and not (d / names[(n + 1) % 2]).exists()
        log = c.log(1)
    finally:
        c.stop_all()
    ds = dumps(log)
    print('renames %d, median %.0f us, dumps %d' % (len(calls), statistics.median(x[1] for x in calls), len(ds)))
    for a, b in zip(ds, ds[1:]):
        xs = sorted(x[1] for x in calls if a['mono_us'] < x[0] <= b['mono_us'])
        if len(xs) < 10:
            continue
        med = statistics.median(xs)
        done = sum(1 for x in calls if x[0] <= b['mono_us'])
        row = ['%s n=%d median=%.0f p90=%.0f done=%d mt_bytes=%d' % ('fast' if med < 10000 else 'slow', len(xs), med,
                                                                     xs[int(len(xs) * .9)], done, b['mt_bytes'])]
        row += ['%s=%d' % (cn, b['counters'][cn] - a['counters'][cn]) for cn in COUNTERS]
        for hn in HISTS:
            dn = b['hist'][hn]['n'] - a['hist'][hn]['n']
            ds_ = b['hist'][hn]['sum'] - a['hist'][hn]['sum']
            row.append('%s n=%d mean=%.1f max=%d' % (hn, dn, ds_ / dn if dn else 0, b['hist'][hn]['max']))
        print(' | '.join(row), flush=True)
    ok = ok and len(ds) >= 2
    print('RESULT', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


sys.exit(main())
