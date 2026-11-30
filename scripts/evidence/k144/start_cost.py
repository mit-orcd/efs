#!/usr/bin/env python3
"""start_cost.py OLD.py [PAIRS]: what the process starts of tests/k33_daemons.py cost, against another copy of that file.
Run from the root of a built tree on Linux, in a mount namespace this user is root in; copy the other harness file
beside the tree's as tests/OLD.py and give its name. PAIRS (default 20) times, alternating which goes first, each file
in a fresh Python: one cluster of three members started to three voters, then 10 `efs-mgmt raft-status` calls, then 10
more beside a thread that only counts (its longest pause and its rate show what a start holds back), and the joiners
that asked the seed before it listened (they ask again once a second). One JSON line per
process, then one summary line per file."""
import importlib, json, os, shutil, statistics, subprocess, sys, tempfile, threading, time
from pathlib import Path


def one(name):
    sys.path.insert(0, str(Path.cwd() / 'tests'))
    k = importlib.import_module(name)
    work = Path(tempfile.mkdtemp(prefix='efs-k144t-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        began = time.monotonic()
        starts = []
        for i in (1, 2, 3):
            t = time.monotonic()
            c.start(i) if i == 1 else c.start(i, join=1)
            starts.append(time.monotonic() - t)
        c.wait_voters((1, 2, 3), lambda i, v: k.voters_ok(c.node_id(i), v, 3), timeout=90)
        ready = time.monotonic() - began
        retried = sum('does not answer; retrying' in c.log(i) for i in (2, 3))  # asked before the seed listened

        def calls():
            out = []
            for _ in range(10):
                t = time.monotonic()
                rc, _text = k.mgmt(c.env, 'raft-status', c.ep(1))
                out.append(time.monotonic() - t)
                assert rc == 0, rc
            return out

        alone = calls()
        stop, seen = threading.Event(), {}

        def counter():
            n, longest, first = 0, 0.0, time.monotonic()
            last = first
            while not stop.is_set():
                n += 1
                now = time.monotonic()
                longest, last = max(longest, now - last), now
            seen.update(per_s=n / (last - first), longest_pause_s=longest)

        thread = threading.Thread(target=counter)
        thread.start()
        try:
            beside = calls()
        finally:
            stop.set()
            thread.join()
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    print(json.dumps(dict(harness=name, start_calls_s=starts, ready_s=ready, joiners_retried=retried, mgmt_s=alone, mgmt_beside_s=beside,
                          counter=seen)), flush=True)


def ms(values):
    return round(1000 * statistics.median(values), 2)


def main():
    if sys.argv[1] == '--one':
        return one(sys.argv[2])
    other = Path(sys.argv[1]).stem
    pairs = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    rows = []
    for n in range(pairs):
        for name in ((other, 'k33_daemons') if n % 2 == 0 else ('k33_daemons', other)):
            out = subprocess.check_output([sys.executable, '-B', os.path.abspath(__file__), '--one', name], text=True,
                                          timeout=300)
            line = [x for x in out.splitlines() if x.startswith('{"harness"')][-1]
            print(line, flush=True)
            rows.append(json.loads(line))
    for name in (other, 'k33_daemons'):
        r = [x for x in rows if x['harness'] == name]
        flat = lambda key: [v for x in r for v in x[key]]  # noqa: E731
        print(json.dumps(dict(
            summary=name, python=sys.version.split()[0], clusters=len(r), mgmt_calls=len(flat('mgmt_s')),
            start_call_ms_median=ms(flat('start_calls_s')),
            ready_s_median=round(statistics.median(x['ready_s'] for x in r), 3),
            ready_s_total=round(sum(x['ready_s'] for x in r), 2),
            ready_s_mean=round(statistics.mean(x['ready_s'] for x in r), 3),
            starts_with_a_joiner_retry=sum(x['joiners_retried'] > 0 for x in r),
            ready_s_median_by_retries={n: round(statistics.median(x['ready_s'] for x in r if x['joiners_retried'] == n), 2)
                                       for n in sorted({x['joiners_retried'] for x in r})},
            mgmt_ms_median=ms(flat('mgmt_s')), mgmt_s_total=round(sum(flat('mgmt_s')), 3),
            mgmt_beside_ms_median=ms(flat('mgmt_beside_s')), mgmt_beside_s_total=round(sum(flat('mgmt_beside_s')), 3),
            counter_per_s_median=round(statistics.median(x['counter']['per_s'] for x in r)),
            counter_longest_pause_ms_median=ms(x['counter']['longest_pause_s'] for x in r))), flush=True)


if __name__ == '__main__':
    main()
