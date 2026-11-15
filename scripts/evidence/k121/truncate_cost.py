#!/usr/bin/env python3
"""K121 guard (stage 3): what a truncate costs, devel against the guard branch. Measurement only.

Run the same script from each tree (TMPDIR for the work tree; the tree's own tests/faults/efsd and efs-fuse are used).
Private 3-member loopback cluster (tests/k33_daemons.py, TCP), leaders on node 3, the measured client on node 1, a writer
mount on node 2. A file with N active lanes is built as in utimens_cost.py (4096 bytes into each of chunks 0..N-1).
The measured call alternates ftruncate to size-1 (SHRINK) and back to size (EXTEND): the lane count never changes.

  a  truncate latency (p50, p95, max) alone, N in --lanes
  b  the same beside a writer (pwrite 128 KiB + fsync loop on the second mount, the writer's own file of N lanes), and the
     writer alone for the same wall time: its errors, longest call, BUSY answers
  c  Raft entries per truncate: commit-index delta of groups 0 and 2 on the leader over 10 calls, minus idle drift

usage: truncate_cost.py [--calls 200] [--lanes 1,8,64] [--b-lanes 8,64] [--b-calls 1500 | --b-seconds 10] [--no-c] [--out DIR]"""
import argparse, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
here = Path(__file__).resolve()
sys.path.insert(0, str(here.parents[3] / 'tests'))
sys.path.insert(0, str(here.parent))
import k33_daemons as k  # noqa: E402
from utimens_cost import CS, make_file, stats, writer, busy_n, commits  # noqa: E402


def trunc_loop(path, calls, errors=None, seconds=0.0):
    """calls truncates, or as many as fit in `seconds` when given."""
    out = []
    end = time.monotonic() + seconds
    fd = os.open(path, os.O_RDWR)
    try:
        size = os.fstat(fd).st_size
        i = -1
        while (time.monotonic() < end) if seconds else (i + 1 < calls):
            i += 1
            t0 = time.perf_counter_ns()
            try:
                os.ftruncate(fd, size - 1 if i % 2 == 0 else size)
            except OSError as e:
                if errors is None:
                    raise
                errors['count'] = errors.get('count', 0) + 1
                errors['first'] = errors.get('first') or repr(e)
                continue
            out.append((time.perf_counter_ns() - t0) / 1e6)
        if i % 2 == 0:
            os.ftruncate(fd, size)
    finally:
        os.close(fd)
    return out


def entries(c, path, n):
    a = commits(c, 3); b = commits(c, 3)
    drift = sum(b.get(g, 0) - a.get(g, 0) for g in a)
    a = commits(c, 3)
    trunc_loop(path, n)
    b = commits(c, 3)
    tot = sum(b.get(g, 0) - a.get(g, 0) for g in a)
    return {'total': tot, 'idle_drift': drift, 'per_call': round((tot - drift) / n, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--calls', type=int, default=200)
    ap.add_argument('--lanes', default='1,8,64')
    ap.add_argument('--b-lanes', default='8,64')
    ap.add_argument('--b-calls', type=int, default=1500, help='truncates beside the writer (long enough for the writer to run)')
    ap.add_argument('--b-seconds', type=float, default=0, help='run the truncate loop beside the writer for this long instead of --b-calls')
    ap.add_argument('--no-c', action='store_true')
    ap.add_argument('--out', default='.')
    a = ap.parse_args()
    lanes = [int(x) for x in a.lanes.split(',')]
    work = Path(tempfile.mkdtemp(prefix='efs-k121-tcost-', dir=os.environ.get('TMPDIR')))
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
        files = {n: make_file(d, n) for n in set(lanes) | {int(x) for x in a.b_lanes.split(',') if x}}
        for n in lanes:
            trunc_loop(files[n], 4)   # warm, not counted
            result['a'][n] = stats(trunc_loop(files[n], a.calls))
            print(f'a lanes={n}: {result["a"][n]}', flush=True)
        for n in (lanes if not a.no_c else ()):
            result['c'][n] = entries(c, files[n], 10)
            print(f'c lanes={n}: {result["c"][n]}', flush=True)
        for n in (int(x) for x in a.b_lanes.split(',') if x):
            wf = make_file(m2.path / 'd', n, 'w0_', CS)
            f1 = m1.path / 'd' / wf.name
            row = {}
            for label in ('with_truncate', 'alone'):
                stop, res = threading.Event(), {}
                b0 = busy_n(m2, wf)
                th = threading.Thread(target=writer, args=(wf, n, stop, res), daemon=True)
                t0 = time.monotonic()
                th.start()
                try:
                    if label == 'with_truncate':
                        err = {}
                        row['truncate_during_writer'] = stats(trunc_loop(f1, a.b_calls, err, a.b_seconds) or [0.0])
                        row['truncate_errors'] = err or {'count': 0}
                        row['wall_s'] = round(time.monotonic() - t0, 1)
                    else:
                        stop.wait(row['wall_s'])
                finally:
                    stop.set()
                    th.join(timeout=60)
                res['busy_answers'] = busy_n(m2, wf) - b0
                row[label] = res
            result['b'][n] = row
            print(f'b lanes={n}: {row}', flush=True)
    finally:
        c.stop_all()
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / 'truncate_cost.json').write_text(json.dumps(result, indent=1))
        mounts = subprocess.run(['findmnt', '-rn', '-o', 'TARGET'], capture_output=True, text=True, check=True)
        assert not any(Path(x) == work or work in Path(x).parents for x in mounts.stdout.splitlines()), \
            f'refusing cleanup: mount remains under {work}'
        subprocess.run([str(Path.home() / 'bin/edelete'), '--force', '--delete', str(work)], check=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
