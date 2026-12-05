#!/usr/bin/env python3
"""raftlogrotate piece 2: the transaction finisher's queue under a transaction load, with and without leader changes.

Usage: python3 scripts/evidence/raftlogrotate/fin_load.py TREE
TREE is a tree patched with scripts/evidence/raftlogrotate/fin_count_patch.py and built with
`make -j16 efs-fuse efs-mgmt tests/faults/efsd`. Environment: SECS (default 90) load duration,
THREADS (default 8), STEP (default 0) seconds between leader changes (0: none), PAUSE (default 0): with PAUSE > 0 a
leader change is made by stopping the member that leads group 0 with SIGSTOP (its exact pid, a child of this
script) for PAUSE seconds and then SIGCONT, instead of an efs-mgmt transfer (transfers answer BUSY under load).

Three loopback members (node 1 leads both groups at the start), one mount on node 1. Each worker loops, in
its own directories a/ and b/: open(O_CREAT|O_EXCL) and close a/f, link(a/f, b/l), rename(b/l, b/m),
unlink(a/f) (a file with two links: a transaction), unlink(b/m). Each call is timed; a failed call is counted
by errno and the loop goes on with the next name. With STEP > 0 a thread moves the leader of group 0 and of
group 2 to the next member every STEP seconds (efs-mgmt raft-step-down), so DECIDEs meet leader changes.
Prints, from every member's log: the finisher's items by kind with their wait in the ring, the
host_fin_one durations and drops; and from the workers: calls by kind, errors by errno, calls over 1 s.
"""
import errno, os, re, signal, statistics, sys, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

SECS = float(os.environ.get('SECS', '90'))
THREADS = int(os.environ.get('THREADS', '8'))
STEP = float(os.environ.get('STEP', '0'))
PAUSE = float(os.environ.get('PAUSE', '0'))  # seconds every leader-group member is held stopped (SIGSTOP) per STEP
KINDS = {0: 'full finish', 1: 'retire-only', 2: 'ABORT hand-off'}


def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else 0


def main():
    work = Path(os.environ.get('TMPDIR', '/tmp')) / ('rlf-%d' % os.getpid())
    work.mkdir()
    print('work', work, flush=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp')
    print('uptime before:', os.popen('uptime').read().strip(), flush=True)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    calls = {}  # op -> list of (seconds, errno or 0)
    lock = threading.Lock()
    steps = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        print('leaders', k.place_leaders(c, 1, groups=(0, 2), timeout=15), flush=True)
        m = k.Mount(c, 1, 'mnt')
        stop = time.time() + SECS

        def timed(op, fn, *a):
            t0 = time.perf_counter()
            e = 0
            try:
                fn(*a)
            except OSError as x:
                e = x.errno
            with lock:
                calls.setdefault(op, []).append((time.perf_counter() - t0, e))
            return e

        def worker(t):
            a, b = m.path / ('a%d' % t), m.path / ('b%d' % t)
            a.mkdir()
            b.mkdir()
            n = 0
            while time.time() < stop:
                f, l2, m2 = a / ('f%d' % n), b / ('l%d' % n), b / ('m%d' % n)
                n += 1
                if timed('create', lambda p: os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)), f):
                    continue
                if timed('link', os.link, f, l2):
                    timed('unlink', os.unlink, f)
                    continue
                timed('rename', os.rename, l2, m2)
                timed('unlink2', os.unlink, f)
                timed('unlink', os.unlink, m2 if os.path.lexists(m2) else l2)

        def stepper():
            ids = {c.node_id(i): i for i in (1, 2, 3)}
            order = [c.node_id(i) for i in (1, 2, 3)]
            r = 0
            while time.time() < stop - STEP:
                time.sleep(STEP)
                r += 1
                if PAUSE > 0:
                    place = {}
                    for i in (1, 2, 3):
                        try:
                            place = c.leader_placement(i)
                            break
                        except Exception:  # a member that just resumed may not answer yet
                            continue
                    lead = ids.get(place.get(0))
                    if not lead:
                        steps.append((0, 1))
                        continue
                    pid = c.procs[lead].pid
                    os.kill(pid, signal.SIGSTOP)
                    time.sleep(PAUSE)
                    os.kill(pid, signal.SIGCONT)
                    steps.append((0, 0))
                    continue
                place = c.leader_placement(1)
                for g in (0, 2):
                    cur = place[g]
                    want = order[(order.index(cur) + 1) % 3] if cur in order else order[0]
                    for _ in range(50):  # as place_leaders: BUSY while the target catches up, retry every 0.1 s
                        rc, out = k.mgmt(c.env, 'raft-step-down', c.ep(ids[cur]), str(g), str(want))
                        if rc == 0 or not re.search(r'\brc=-13\b', out):
                            break
                        time.sleep(.1)
                    steps.append((g, rc))
                    if rc and sum(1 for x in steps if x[1]) <= 3:
                        print('step-down g=%d from=%s to=%s rc=%d: %s' % (g, cur, want, rc, out.strip()[:300]), flush=True)
        ts = [threading.Thread(target=worker, args=(t,)) for t in range(THREADS)]
        if STEP > 0:
            ts.append(threading.Thread(target=stepper))
        t0 = time.time()
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        el = time.time() - t0
        print('load: %d threads, %.0f s, STEP=%s, leader transfers asked %d (rc 0: %d)' % (
            THREADS, el, STEP, len(steps), sum(1 for s in steps if s[1] == 0)), flush=True)
        print('uptime after:', os.popen('uptime').read().strip(), flush=True)
        for op in sorted(calls):
            xs = calls[op]
            errs = {}
            for d, e in xs:
                if e:
                    errs[errno.errorcode.get(e, str(e))] = errs.get(errno.errorcode.get(e, str(e)), 0) + 1
            ok = [d for d, e in xs if not e]
            print('CALL %-8s n=%d errors=%s over_1s=%d median_ms=%.2f p99_ms=%.1f max_ms=%.1f' % (
                op, len(xs), errs or 0, sum(1 for d, e in xs if d > 1), 1000 * statistics.median(ok) if ok else 0,
                1000 * q(ok, 0.99), 1000 * max(d for d, e in xs)), flush=True)
        items, ones = [], []
        for i in (1, 2, 3):
            text = c.log(i)
            items += [(i, int(a), int(b)) for a, b in re.findall(r'raftlogrotate-fin-item: kind=(\d) wait_us=(\d+)', text)]
            ones += [(i, int(a), int(b), int(d)) for a, b, d in
                     re.findall(r'raftlogrotate-fin-one: kind=(\d) us=(\d+) dropped=(\d)', text)]
        for kind in (0, 1, 2):
            ws = [w for i, kd, w in items if kd == kind]
            if ws:
                print('FIN item %-15s n=%d wait_us median=%d p99=%d max=%d over_1ms=%d over_100ms=%d over_1s=%d' % (
                    KINDS[kind], len(ws), statistics.median(ws), q(ws, 0.99), max(ws), sum(1 for w in ws if w > 1000),
                    sum(1 for w in ws if w > 100000), sum(1 for w in ws if w > 1000000)), flush=True)
        for kind in (0, 2):
            ds = [d for i, kd, d, dr in ones if kd == kind]
            if ds:
                print('FIN one  %-15s n=%d us median=%d max=%d over_100ms=%d dropped=%d' % (
                    KINDS[kind], len(ds), statistics.median(ds), max(ds), sum(1 for d in ds if d > 100000),
                    sum(dr for i, kd, d, dr in ones if kd == kind)), flush=True)
        print('FIN by member:', {i: sum(1 for x in items if x[0] == i) for i in (1, 2, 3)}, flush=True)
    finally:
        c.stop_all()


main()
