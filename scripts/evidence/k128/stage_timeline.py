#!/usr/bin/env python3
"""K128 writer stall, measurement only (no fix): where does the writer's time go beside a continuous utimens loop?

Run on a TRACED COPY of the tree (scripts/evidence/k128/stage_trace_patch.py TREE, then make -j8 and
make -j8 tests/faults/efsd in the copy; run this script from the copy). Three loopback daemons, two mounts (node 2 the
writer, node 1 the utimens), the file of tests/test_k128_utimens_writer.py (8 active lanes, 128 KiB pwrite + fsync in a
loop over its 8 chunks). Per run three arms, W seconds each: alone, with a continuous utimens loop on the other mount,
alone again. 3 runs = 3 fresh clusters.

Per writer operation the script keeps its window [start, end] (time.monotonic_ns: CLOCK_MONOTONIC, the clock of the trace
lines) and the time inside pwrite and inside fsync. Every `K128T t0 t1 tid name arg` line of the writer mount's log and of
the three daemon logs is clipped to the operation windows; per stage the table gives the summed overlap as a share of the
writer's operation wall time (inclusive: stages nest and run on several threads, so shares can add up to more than 100 %).
Client stages: dcache_flush_ino (client flush), put_fragments / put_pool_run (PUT), put_queue_wait, report_dirty_ino (the
REPORT cycle), snapshot_lock / pub_cv_wait / unit_wait_idle / report_admit (waits on the client), rpc_report (one REPORT
call, all attempts), conn_get, recv (send-to-reply wait of one attempt), pause (each BUSY or retry pause, inside a REPORT
call). Server stages (s_): s_report, s_read_index, s_session_admit, s_unit_commit (the PUBLISH transaction: s_batch_flush,
s_wait_refs = PREPARE, s_txn_commit = DECIDE and RESOLVE, s_unit_abort), s_propose_wait, s_batch_propose and s_batch_wait (the ordinary one-group publish: PROPOSE, then wait for
apply), s_unit_verdict (arg = the verdict of a publish, -13 = EFS_ERR_BUSY, -14 = EFS_ERR_STALE).
usage: stage_timeline.py [--runs 3] [--window 10] [--out DIR]    (TMPDIR for the work tree)"""
import argparse, json, os, re, statistics, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

CS, LANES = 131072, 8
LINE = re.compile(r'K128T (\d+) (\d+) (\d+) (\S+) (-?\d+)')


def writer(path, stop, ops):
    fd = os.open(path, os.O_RDWR)
    data, i = b'W' * CS, 0
    try:
        while not stop.is_set() and len(ops) < 200000:
            t0 = time.monotonic_ns()
            err = ''
            try:
                os.pwrite(fd, data, (i % LANES) * CS)
                t1 = time.monotonic_ns()
                os.fsync(fd)
            except OSError as e:
                t1, err = time.monotonic_ns(), repr(e)
            ops.append((t0, t1, time.monotonic_ns(), err))
            i += 1
    finally:
        os.close(fd)


def utimens_loop(path, stop, res):
    base, n = time.time_ns(), 0
    while not stop.is_set():
        n += 1
        t0 = time.monotonic_ns()
        try:
            os.utime(path, ns=(base + n, base + 2 * n))
        except OSError as e:
            res['errors'] = res.get('errors', 0) + 1
            res['first_error'] = res.get('first_error') or repr(e)
        res.setdefault('lat_ms', []).append((time.monotonic_ns() - t0) / 1e6)
    res['calls'] = n


def events(text):
    return [(int(a), int(b), int(t), n, int(g)) for a, b, t, n, g in LINE.findall(text)]


def overlap(ev, wins):
    """sum of the overlap of [t0,t1] with sorted disjoint windows"""
    t = 0
    for w0, w1 in wins:
        if ev[0] >= w1:
            continue
        if ev[1] <= w0:
            break
        t += min(ev[1], w1) - max(ev[0], w0)
    return t


def summarize(ops, evs, srv):
    wins = sorted((o[0], o[2]) for o in ops)
    wall = sum(b - a for a, b in wins) or 1
    row = {'ops': len(ops), 'errors': sum(1 for o in ops if o[3]),
           'op_ms_p50': round(statistics.median((o[2] - o[0]) / 1e6 for o in ops), 2) if ops else 0,
           'op_ms_max': round(max((o[2] - o[0]) / 1e6 for o in ops), 1) if ops else 0,
           'wall_s': round(wall / 1e9, 2), 'pwrite_share': round(sum(o[1] - o[0] for o in ops) / wall, 4),
           'fsync_share': round(sum(o[2] - o[1] for o in ops) / wall, 4)}
    rpc = [e for e in evs if e[3] == 'rpc_report']
    # a server stage counts only inside a REPORT handler (s_report of the same thread): the daemons also run the utimens
    # transaction's stages (s_batch_flush, s_txn_commit, ...), which are not the writer's
    reps = {}
    for e in srv:
        if e[3] == 's_report':
            reps.setdefault(e[2], []).append(e)
    srv = [e for e in srv if e[3] == 's_report' or any(r[0] <= e[0] and e[1] <= r[1] for r in reps.get(e[2], ()))]
    st = {}
    for e in evs + srv:
        name = e[3]
        if name == 'pause':   # a pause inside a REPORT call of the same thread is a REPORT pause
            name = 'pause_in_report' if any(r[2] == e[2] and r[0] <= e[0] and e[1] <= r[1] for r in rpc) else 'pause_other'
        elif name in ('recv', 'conn_get') and not any(r[2] == e[2] and r[0] <= e[0] and e[1] <= r[1] for r in rpc):
            name += '_other'
        d = st.setdefault(name, {'n': 0, 'ns': 0, 'max_ms': 0.0})
        o = overlap(e, wins)
        if o or e[0] == e[1]:
            d['n'] += 1
            d['ns'] += o
            d['max_ms'] = max(d['max_ms'], (min(e[1], wins[-1][1]) - e[0]) / 1e6 if o else 0)
    row['share'] = {n: round(d['ns'] / wall, 4) for n, d in sorted(st.items())}
    row['count'] = {n: d['n'] for n, d in sorted(st.items())}
    row['max_ms'] = {n: round(d['max_ms'], 1) for n, d in sorted(st.items())}
    ver = [e[4] for e in srv if e[3] == 's_unit_verdict' and overlap((e[0], e[0] + 1, 0, '', 0), wins)]
    row['unit_verdicts'] = {str(v): ver.count(v) for v in sorted(set(ver))}
    return row


def slowest(ops, evs, srv, path):
    if not ops:
        return
    o = max(ops, key=lambda x: x[2] - x[0])
    lines = [f'slowest operation: {(o[2]-o[0])/1e6:.1f} ms (pwrite {(o[1]-o[0])/1e6:.1f} ms, fsync {(o[2]-o[1])/1e6:.1f} ms)']
    for e in sorted(e for e in evs + srv if e[1] > o[0] and e[0] < o[2]):
        lines.append(f'  +{(max(e[0], o[0])-o[0])/1e6:9.1f} ms  {(e[1]-e[0])/1e6:9.1f} ms  tid={e[2]} {e[3]} arg={e[4]}')
    Path(path).write_text('\n'.join(lines) + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--runs', type=int, default=3)
    ap.add_argument('--window', type=float, default=10.0)
    ap.add_argument('--out', default='.')
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    result = []
    for run in range(1, a.runs + 1):
        work = Path(tempfile.mkdtemp(prefix='efs-k128t-', dir=os.environ.get('TMPDIR')))
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = 'tcp'
        c = k.Cluster(work, 'c', (1, 2, 3), env)
        arms = {}
        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            k.place_leaders(c, 3, groups=(0, 2), timeout=15)
            m1, m2 = k.Mount(c, 1, 'mnt1'), k.Mount(c, 2, 'mnt2')
            (m2.path / 'd').mkdir()
            wf = m2.path / 'd' / 'f'
            fd = os.open(wf, os.O_CREAT | os.O_RDWR, 0o644)
            for i in range(LANES):
                os.pwrite(fd, bytes([65 + i]) * 4096, i * CS)
            os.fsync(fd)
            os.close(fd)
            uf = m1.path / 'd' / 'f'
            os.utime(uf, ns=(1, 1))
            for arm in ('alone', 'with_utimens', 'alone2'):
                stop, ops, ures = threading.Event(), [], {}
                th = threading.Thread(target=writer, args=(wf, stop, ops), daemon=True)
                lt = threading.Thread(target=utimens_loop, args=(uf, stop, ures), daemon=True) if arm == 'with_utimens' else None
                th.start()
                if lt:
                    lt.start()
                stop.wait(a.window)
                stop.set()
                th.join(timeout=90)
                if lt:
                    lt.join(timeout=90)
                arms[arm] = (list(ops), ures)
                print(f'run {run} {arm}: ops={len(ops)} utimens={ures.get("calls")}', flush=True)
            ctext, stext = m2.text(), '\n'.join(c.log(i) for i in (1, 2, 3))
            evs, srv = sorted(events(ctext)), sorted(events(stext))
            (out / f'run{run}.client.trace').write_text('\n'.join(f'{x[0]} {x[1]} {x[2]} {x[3]} {x[4]}' for x in evs) + '\n')
            res = {}
            for arm, (ops, ures) in arms.items():
                res[arm] = summarize(ops, evs, srv)
                if arm == 'with_utimens':
                    lat = ures.get('lat_ms') or [0]
                    res[arm]['utimens'] = {'calls': ures.get('calls', 0), 'errors': ures.get('errors', 0),
                                           'p50_ms': round(statistics.median(lat), 1), 'max_ms': round(max(lat), 1)}
                slowest(ops, evs, srv, out / f'run{run}.{arm}.slowest.txt')
            res['load_1min'] = open('/proc/loadavg').read().split()[0]
            result.append(res)
            print(json.dumps(res['with_utimens'], indent=1), flush=True)
        finally:
            c.stop_all()
            if os.environ.get('K128_KEEP'):
                print(f'kept {work}', flush=True)
            else:
                subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)], capture_output=True)
        (out / 'stage_timeline.json').write_text(json.dumps(result, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
