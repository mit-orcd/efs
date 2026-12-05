#!/usr/bin/env python3
"""raftlogrotate piece 1: how long do log appends wait behind a raft log rotation's locked final step?

Usage: python3 scripts/evidence/raftlogrotate/rotate_load.py TREE
TREE is a tree patched with scripts/evidence/raftlogrotate/count_patch.py and built with
`make -j16 efs-fuse efs-mgmt tests/faults/efsd` (k33_daemons runs tests/faults/efsd).
Environment: SECS (default 300) load duration, THREADS (default 8) workers,
NAME (default 200) file name length,
SNAP (default 1048576) EFS_FAULT_SNAP_BYTES: each member snapshots after that many bytes of new
commands and keeps that window, so its log file reaches the rotation trigger (file >= check_at,
at least 4 MiB, and >= 3 x live bytes) within seconds instead of after about 1.5 GiB.

Three loopback members (node 1 leads both groups), one mount on node 1. Each worker loops
open(O_CREAT|O_EXCL|O_WRONLY), close(), unlink() on names in its own directory until SECS is up.
Then it reads every member's log and prints, per member and in total:
rotations, the lock time of each final step and of each of its calls, and the waits on d->mu that
began while the rotation thread held it (count, count over 1 ms, longest, by caller).
Exit 0 when the run completed; the verdict (drop rule: no append waits over 1 ms) is the page's.
"""
import os, re, statistics, subprocess, sys, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

SECS = float(os.environ.get('SECS', '300'))
THREADS = int(os.environ.get('THREADS', '8'))
SNAP = os.environ.get('SNAP', str(1 << 20))
NAME = int(os.environ.get('NAME', '200'))  # file name length: a longer name makes each raft entry larger
WRITERS = {'disk_append', 'disk_save_hard', 'disk_truncate_from', 'disk_save_snap', 'disk_save_cfg'}


def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else 0


_names = {}


def chain(bt):
    """caller chain of a wait, from the efsd binary's return offsets"""
    offs = [x for x in bt.split(',') if x]
    new = [x for x in offs if x not in _names]
    if new:
        exe = tree / 'tests/faults/efsd'
        with open(exe, 'rb') as f:
            exec_type = f.read(18)[16]  # ELF e_type: 2 = ET_EXEC, loaded at 0x400000 (x86-64); 3 = PIE
        base = 0x400000 if exec_type == 2 else 0
        out = subprocess.run(['addr2line', '-f', '-e', str(exe)] + ['0x%x' % (int(x, 16) + base) for x in new],
                             capture_output=True, text=True).stdout.split('\n')
        for i, x in enumerate(new):
            _names[x] = out[2 * i] if 2 * i < len(out) else '?'
    return '<'.join(_names[x] for x in offs[:6])


def summarize(label, text):
    rots = [dict(kv.split('=') for kv in m.group(1).split())
            for m in re.finditer(r'raftlogrotate-rot: (ok=1 [^\n]*)', text)]
    bad = len(re.findall(r'raftlogrotate-rot: ok=0', text))
    waits = [(m.group(1), int(m.group(2)), m.group(3), m.group(4))
             for m in re.finditer(r'raftlogrotate-wait: fn=(\S+) us=(\d+) phase=(\w+) bt=(\S*)', text)]
    print('%s: rotations=%d failed_final=%d' % (label, len(rots), bad))
    for f in ('x', 'tail', 'copy_us', 'fdatasync_us', 'rename_us', 'dirsync_us', 'final_us', 'hold_max_us'):
        xs = [int(r[f]) for r in rots]
        if xs:
            print('  %-13s median=%d p90=%d max=%d' % (f, statistics.median(xs), q(xs, 0.9), max(xs)))
    for phase in ('final', 'other'):
        for kind, sel in (('append', lambda fn: fn in WRITERS), ('sync', lambda fn: 'sync' in fn or 'defer' in fn),
                          ('read/other', lambda fn: fn not in WRITERS and 'sync' not in fn and 'defer' not in fn)):
            ws = [us for fn, us, ph, bt in waits if ph == phase and sel(fn)]
            if ws:
                print('  waits phase=%s %-10s n=%d over_1ms=%d median=%d max=%d us' % (
                    phase, kind, len(ws), sum(1 for w in ws if w > 1000), statistics.median(ws), max(ws)))
        fns = {}
        for fn, us, ph, bt in waits:
            if ph == phase:
                fns.setdefault((fn, chain(bt) if phase == 'final' else ''), []).append(us)
        for key in sorted(fns):
            print('    %s %s n=%d over_1ms=%d max=%d us %s' % (phase, key[0], len(fns[key]),
                  sum(1 for w in fns[key] if w > 1000), max(fns[key]), key[1]))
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
                p = d / ('f%d-' % n).ljust(NAME, 'x')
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
        after = []
        for i in (1, 2, 3):
            after += [(m.group(1), int(m.group(2)), int(m.group(3)))
                      for m in re.finditer(r'raftlogrotate-after: fn=(\S+) gap_us=(\d+) waited_us=(\d+)', c.log(i))]
        for fn in sorted(set(a[0] for a in after)):
            xs = [a for a in after if a[0] == fn]
            print('AFTER %s n=%d gap_us median=%d max=%d; the wait before it: over_1ms=%d max=%d us' % (
                fn, len(xs), statistics.median(a[1] for a in xs), max(a[1] for a in xs),
                sum(1 for a in xs if a[2] > 1000), max(a[2] for a in xs)), flush=True)
        for label, sel in (('store_writer', lambda fn, c: fn in WRITERS),
                           ('append_path', lambda fn, c: fn in WRITERS or 'append_local' in c or 'efs_raft_recv' in c or 'efs_raft_propose' in c),
                           ('any', lambda fn, c: True)):
            fin = [us for fn, us, ph, bt in all_waits if ph == 'final' and sel(fn, chain(bt))]
            print('TOTAL rotations=%d final_waits_%s=%d over_1ms=%d max_us=%d' % (
                len(all_rots), label, len(fin), sum(1 for w in fin if w > 1000), max(fin) if fin else 0), flush=True)
    finally:
        c.stop_all()


main()
