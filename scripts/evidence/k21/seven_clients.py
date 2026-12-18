#!/usr/bin/env python3
"""H-c (K21, W119, W65): seven POSIX clients on one cluster with query load, then concurrent clean stops.

The W119 shape of Oct 15 (four daemons, seven clients): here MEMBERS members (3 by default) and 7 efs-fuse mounts
spread over them, each running `tests/posix/posix_suite.py MOUNT --suite all --jobs JOBS --timeout-s 30`
concurrently; while they run, every mount is queried in a loop (`.efs/stats --json`, rc 0 or 75 "not indexed
yet" are the answers a healthy catalog gives; any other rc counts). When the suites end, all seven mounts are
stopped at once with `scripts/client.sh stop` (the W65 graceful-shutdown wait: no force, each stop must exit 0
within its own 600 s bound, efs-fuse exit 0 and the log line `session revoked at unmount ... rc=0`), then the
daemons are stopped by SIGTERM (exit 0).
Pass: all seven suites exit 0, the sampler completes with an answer during each suite, no query rc
other than 0/75, seven clean stops, daemons stop rc 0.
Proves: the original W119 gates (RDMA with --rdma-dev, TCP otherwise) on a candidate, one host.
Does not prove: seven physical hosts or a fabric; the W119 evidence of Oct 15 had a different build, so a failure
here is a finding on the candidate, not a reproduction of that run.
Usage: seven_clients.py --work EMPTY_DIR [--members 3] [--jobs 8] [--quota 16G] [--rdma-dev HCA --rdma-ip IP]
"""
from concurrent.futures import ThreadPoolExecutor
import re, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402

a = h.parse(__doc__, lambda p: [p.add_argument('--members', type=int, default=3),
                                p.add_argument('--jobs', type=int, default=8),
                                p.add_argument('--quota', default='16G', help='per-member quota: 7 suites write large files at once')])
v = h.Verdicts()
env = h.base_env(a)
ids = list(range(1, a.members + 1))
c = h.cluster(a, 'k21', ids, env)
CLIENTS = 7
res = a.work / 'results'
res.mkdir()


def query_loop(mounts, suites, first_sweep, stop, bad, seen):
    try:
        while not stop.is_set():
            for m, suite in zip(mounts, suites):
                r = subprocess.run([sys.executable, str(m.path / '.efs/stats'), '--json'],
                                   capture_output=True, timeout=60)
                seen.append(r.returncode)
                if not first_sweep.is_set() and suite.poll() is not None:
                    bad.append(f'{m.path.name}: suite ended before first query returned')
                if r.returncode not in (0, 75):
                    bad.append(f'{m.path.name}: rc={r.returncode} {r.stderr.decode()[-80:]}')
            first_sweep.set()
            stop.wait(1)
    finally:
        first_sweep.set()  # also release the waiter if a query raised


def body():
    h.form(c, ids, quota=a.quota)
    mounts = [h.Mount(c, 1 + k % a.members, f'm{k}') for k in range(CLIENTS)]
    suites = [subprocess.Popen([sys.executable, str(h.ROOT / 'tests/posix/posix_suite.py'), str(m.path), '--suite', 'all',
                                '--jobs', str(a.jobs), '--timeout-s', '30', '--tag', f'k21-{m.path.name}',
                                '--results', str(res / f'{m.path.name}.tsv')],
                               stdout=open(res / f'{m.path.name}.out', 'w'), stderr=subprocess.STDOUT) for m in mounts]
    stop, bad, seen = threading.Event(), [], []
    names = [f'm{k}' for k in range(CLIENTS)]
    t0 = time.monotonic()
    first_sweep = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as sampler:
        result = sampler.submit(query_loop, mounts, suites, first_sweep, stop, bad, seen)
        # Do not race poll() against wait() holding the process's waitpid lock.
        first_sweep.wait()
        try:
            rcs = [p.wait() for p in suites]
        finally:
            stop.set()
        try:
            result.result()
        except Exception as exc:
            bad.append(f'query sampler failed: {exc!r}')
    tails = [(res / f'm{k}.out').read_text().strip().splitlines()[-1:] for k in range(CLIENTS)]
    v.row('K21-suites', len(seen) >= CLIENTS and not any(rcs) and not bad,
          f'{CLIENTS} clients --suite all in {time.monotonic() - t0:.0f} s: rc {rcs}; {len(seen)} queries, answers '
          f'{sorted(set(seen))}, bad {bad[:3] or 0}' + ('' if not any(rcs) else f'; tails {tails}'))

    def stop_one(m):
        started = time.monotonic()
        r = subprocess.run([str(h.ROOT / 'scripts/client.sh'), 'stop', str(m.path)], capture_output=True, text=True,
                           env=env, timeout=700)
        return r.returncode, time.monotonic() - started, r.stdout[-200:] + r.stderr[-200:]

    # Collect every result, including exceptions, before deciding on a clean stop.
    stops = {}
    with ThreadPoolExecutor(max_workers=CLIENTS) as pool:
        pending = [(m.path.name, pool.submit(stop_one, m)) for m in mounts]
        for name, result in pending:
            try:
                stops[name] = result.result()
            except Exception as exc:
                stops[name] = (None, None, repr(exc))
    helpers_ok = (set(stops) == set(names) and len(pending) == CLIENTS
                  and all(rc == 0 and elapsed <= 600 for rc, elapsed, _ in stops.values()))
    exits = [m.p.wait(timeout=60) for m in mounts]
    revoked = [bool(re.search(r'session revoked at unmount.* rc=0\b', m.text())) for m in mounts]
    ok = helpers_ok and not any(exits) and all(revoked)
    times = [(name, rc, round(t, 3) if t is not None else None) for name, (rc, t, _) in stops.items()]
    v.row('K21-stop', ok, f'concurrent stops (mount, rc, seconds) {times}, '
          f'efs-fuse exits {exits}, revoke rc=0 lines {sum(revoked)}/{CLIENTS}'
          + ('' if ok else f'; {stops}'))


code = h.main(body, v, [c])
sys.exit(code)
