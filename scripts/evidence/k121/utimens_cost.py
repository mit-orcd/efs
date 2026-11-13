#!/usr/bin/env python3
"""K121 round 3, step 5 (measurement only, no product change): what the exact-image mtime transaction costs today.

A private 3-member loopback cluster (tests/k33_daemons.py, tests/faults/efsd with no fault armed, TCP), leaders on
node 3, one mount on node 1 (the measured client) and one on node 2 (the second writer of part b).

A lane is active when a client has written a chunk whose index % 64 maps to it (the lane bootstrap sets the inode row's
active_lanes bit); a file with N active lanes is built by writing 4096 bytes into each of chunks 0..N-1 (128 KiB
chunks) and fsync. utimens on a regular file (host_regular_mtime) PREPAREs the inode row plus one image per active lane
as separate Raft entries, then DECIDEs and RESOLVEs.

  a  utimensat latency (p50, p95, max) for N in 1 2 8 32 64, and ftruncate to size+1 (extend) on the same file
  b  utimens loop on the 8- and 64-lane file while a writer on the second mount does pwrite 128 KiB + fsync in a loop on
     the same file: the writer's errors, longest call, BUSY answers (RPC-PROF busy_n of the writer mount), against the
     same writer alone for the same wall time
  c  Raft entries per utimens: commit-index delta of groups 0 and 2 on the leader over 10 calls, minus idle drift

Bounds (K128): the writer thread is a daemon, stops after MAX_WRITER_OPS operations or 50 errors, and the main thread
always sets its stop event in a finally, so a vanished work directory cannot leave a spinning process (it did once, for
five hours, on amd). --runs repeats part b; --b-lanes picks its lane counts; --no-c skips part c.

usage: utimens_cost.py [--calls 200] [--lanes 1,2,8,32,64] [--b-lanes 8,64] [--runs 1] [--out DIR]   (TMPDIR for the work tree)"""
import argparse, json, os, re, statistics, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

CS = 131072
MAX_WRITER_OPS = 200000
MAX_WRITER_ERRORS = 50


def pct(v, p):
    s = sorted(v)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


def stats(v):
    return {'n': len(v), 'p50_ms': round(statistics.median(v), 2), 'p95_ms': round(pct(v, 95), 2),
            'max_ms': round(max(v), 2)}


def make_file(base, n, name='f', size=4096):
    f = base / f'{name}{n}'
    fd = os.open(f, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        for i in range(n):
            os.pwrite(fd, bytes([65 + i % 26]) * size, i * CS)
        os.fsync(fd)
    finally:
        os.close(fd)
    return f


def utimens_loop(path, calls, errors=None):
    """Latencies in ms of the calls that returned; a failed call is counted in `errors` (a dict) when given."""
    out = []
    base = time.time_ns()
    for i in range(calls):
        t0 = time.perf_counter_ns()
        try:
            os.utime(path, ns=(base + i, base + 2 * i))
        except OSError as e:
            if errors is None:
                raise
            errors['count'] = errors.get('count', 0) + 1
            errors['first'] = errors.get('first') or repr(e)
            errors['longest_failed_ms'] = round(max(errors.get('longest_failed_ms', 0), (time.perf_counter_ns() - t0) / 1e6), 1)
            continue
        out.append((time.perf_counter_ns() - t0) / 1e6)
    return out


def ftruncate_loop(path, calls):
    out = []
    fd = os.open(path, os.O_RDWR)
    try:
        size = os.fstat(fd).st_size
        for i in range(calls):
            t0 = time.perf_counter_ns()
            os.ftruncate(fd, size + 1 + i)
            out.append((time.perf_counter_ns() - t0) / 1e6)
    finally:
        os.close(fd)
    return out


def commits(c, node):
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(node))
    got = {int(g): int(x) for g, x in re.findall(r'group (\d+) hosted=\d+ role=LEADER .*? commit=(\d+)', out)}
    return got


def entries(c, node, n_calls, path):
    a = commits(c, node)
    b = commits(c, node)
    drift = sum(b.get(g, 0) - a.get(g, 0) for g in a)
    a = commits(c, node)
    utimens_loop(path, n_calls)
    b = commits(c, node)
    tot = sum(b.get(g, 0) - a.get(g, 0) for g in a)
    return {'groups': sorted(a), 'total': tot, 'idle_drift_between_two_reads': drift, 'per_call': round((tot - drift) / n_calls, 2)}


def writer(path, n, stop, res):
    fd = os.open(path, os.O_RDWR)
    i = 0
    data = b'W' * CS
    res.update(ops=0, errors=0, longest_ms=0.0, first_error='')
    try:
        while not stop.is_set() and res['ops'] < MAX_WRITER_OPS and res['errors'] < MAX_WRITER_ERRORS:
            t0 = time.perf_counter_ns()
            try:
                os.pwrite(fd, data, (i % n) * CS)
                os.fsync(fd)
            except OSError as e:
                res['errors'] += 1
                res['first_error'] = res['first_error'] or repr(e)
            ms = (time.perf_counter_ns() - t0) / 1e6
            res['longest_ms'] = round(max(res['longest_ms'], ms), 1)
            res['ops'] += 1
            i += 1
    finally:
        try:
            os.close(fd)
        except OSError as e:
            res['errors'] += 1
            res['first_error'] = res['first_error'] or repr(e)


def busy_n(m, probe):
    """Last RPC-PROF busy_n of the mount (the line is printed at most every 2 s, on an RPC): force one more."""
    last = -1
    end = time.time() + 15
    seen = len(re.findall(r'RPC-PROF', m.text()))
    while time.time() < end:
        os.stat(probe)   # a getattr that is not cached: the kernel attribute timeout is 0 on this mount
        now = len(re.findall(r'RPC-PROF', m.text()))
        if now > seen:
            break
        time.sleep(0.05)
    for x in re.findall(r'RPC-PROF calls=\d+ .*? busy_n=(\d+)', m.text()):
        last = int(x)
    return last


def obs(c):
    """K128 park round: counts of the trace lines a trace-patched efsd prints (zero on any other build), all nodes:
    REPORTs entering the leader's handler, parks with their duration in us, parks that hit the budget, cap refusals."""
    rep, caps, us, to = 0, 0, [], 0
    for i in (1, 2, 3):
        t = c.log(i)
        rep += t.count('K128-OBS report')
        caps += t.count('K128-OBS capped')
        for m in re.finditer(r'K128-OBS park_us=(\d+) timeout=(\d) ', t):
            us.append(int(m.group(1)))
            to += int(m.group(2))
    return {'reports': rep, 'capped': caps, 'park_us': us, 'timeouts': to}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--calls', type=int, default=200)
    ap.add_argument('--lanes', default='1,2,8,32,64')
    ap.add_argument('--b-lanes', default='8,64')
    ap.add_argument('--runs', type=int, default=1)
    ap.add_argument('--no-c', action='store_true')
    ap.add_argument('--out', default='.')
    a = ap.parse_args()
    lanes = [int(x) for x in a.lanes.split(',')]
    work = Path(tempfile.mkdtemp(prefix='efs-k121-cost-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    result = {'calls': a.calls, 'a': {}, 'b': {}, 'c': {}}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        penv = dict(c.env)
        penv['EFS_RPC_PROF'] = '1'
        m1 = k.Mount(c, 1, 'mnt1', env=penv)
        m2 = k.Mount(c, 2, 'mnt2', env=penv)
        d = m1.path / 'd'
        d.mkdir()
        files = {n: make_file(d, n) for n in lanes}
        for n in lanes:   # warm: one call each, not counted
            os.utime(files[n], ns=(1, 1))
            os.truncate(files[n], os.stat(files[n]).st_size)
        for n in lanes:
            u = utimens_loop(files[n], a.calls)
            t = ftruncate_loop(files[n], a.calls)
            result['a'][n] = {'utimens': stats(u), 'extend_ftruncate': stats(t)}
            print(f'a lanes={n}: utimens {result["a"][n]["utimens"]} ftruncate {result["a"][n]["extend_ftruncate"]}', flush=True)
        for n in (lanes if not a.no_c else ()):
            result['c'][n] = entries(c, 3, 10, files[n])
            print(f'c lanes={n}: {result["c"][n]}', flush=True)
        # The writer's file is created and filled by the writer's own mount (a second client overwriting chunks that
        # another mount wrote is a separate K122-class failure: report-stale, EIO, with no utimens running).
        for n in (int(x) for x in a.b_lanes.split(',')):
            if n not in files:
                files[n] = make_file(d, n)
            for run in range(a.runs):
                wf = make_file(m2.path / 'd', n, f'w{run}_', CS)
                wp = wf
                f1 = m1.path / 'd' / wf.name
                row = {}
                for label in ('with_utimens', 'alone'):   # the writer alone runs as long as the loop took
                    stop, res = threading.Event(), {}
                    b0 = busy_n(m2, wp)
                    o0 = obs(c)
                    th = threading.Thread(target=writer, args=(wp, n, stop, res), daemon=True)
                    t0 = time.monotonic()
                    th.start()
                    try:
                        if label == 'with_utimens':
                            err = {}
                            row['utimens_during_writer'] = stats(utimens_loop(f1, a.calls, err) or [0.0])
                            row['utimens_errors'] = err or {'count': 0}
                            row['with_utimens'] = {'wall_s': round(time.monotonic() - t0, 1)}
                        else:
                            stop.wait(row['with_utimens']['wall_s'])
                    finally:
                        stop.set()
                        th.join(timeout=60)
                    wall = round(time.monotonic() - t0, 1)
                    res['wall_s'] = row['with_utimens']['wall_s'] if label == 'with_utimens' else wall
                    res['busy_answers'] = busy_n(m2, wp) - b0
                    o1 = obs(c)
                    res['reports'] = o1['reports'] - o0['reports']
                    res['capped'] = o1['capped'] - o0['capped']
                    res['park_us'] = o1['park_us'][len(o0['park_us']):]
                    res['park_timeouts'] = o1['timeouts'] - o0['timeouts']
                    row[label] = res
                result['b'].setdefault(n, []).append(row)
                print(f'b lanes={n} run={run}: {row}', flush=True)
    finally:
        c.stop_all()
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / 'utimens_cost.json').write_text(json.dumps(result, indent=1))
        if os.environ.get('K128_KEEP'):
            print(f'kept {work}', flush=True)
        else:
            subprocess.run(['rm', '-rf', str(work)])
    return 0


if __name__ == '__main__':
    sys.exit(main())
