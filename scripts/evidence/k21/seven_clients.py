#!/usr/bin/env python3
"""H-c (K21, W119, W65): seven POSIX clients on one cluster with query load, then concurrent clean stops.

The W119 shape of Oct 15 (four daemons, seven clients): here MEMBERS members (3 by default) and 7 efs-fuse mounts
spread over them, each running `tests/posix/posix_suite.py MOUNT --suite all --jobs JOBS --timeout-s 30`
concurrently; while they run, every mount is queried in a loop (`.efs/stats --json`, rc 0 or 75 "not indexed
yet" are the answers a healthy catalog gives; any other rc counts). When the suites end, all seven mounts are
stopped at once with `scripts/client.sh stop` (the W65 graceful-shutdown wait: no force, each stop must exit 0
within its own 600 s bound, efs-fuse exit 0 and the log line `session revoked at unmount ... rc=0`), then the
daemons are stopped by SIGTERM (exit 0).
Pass: all seven suites exit 0, no query rc other than 0/75, seven clean stops, daemons stop rc 0.
Proves: the original W119 gates (RDMA with --rdma-dev, TCP otherwise) on a candidate, one host.
Does not prove: seven physical hosts or a fabric; the W119 evidence of Oct 15 had a different build, so a failure
here is a finding on the candidate, not a reproduction of that run.
Usage: seven_clients.py --work EMPTY_DIR [--members 3] [--jobs 8] [--quota 16G] [--rdma-dev HCA --rdma-ip IP]
"""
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


def query_loop(mounts, stop, bad, seen):
    while not stop.is_set():
        for m in mounts:
            r = subprocess.run([sys.executable, str(m.path / '.efs/stats'), '--json'], capture_output=True, timeout=60)
            seen.append(r.returncode)
            if r.returncode not in (0, 75):
                bad.append(f'{m.path.name}: rc={r.returncode} {r.stderr.decode()[-80:]}')
        stop.wait(1)


def body():
    h.form(c, ids, quota=a.quota)
    mounts = [h.Mount(c, 1 + k % a.members, f'm{k}') for k in range(CLIENTS)]
    suites = [subprocess.Popen([sys.executable, str(h.ROOT / 'tests/posix/posix_suite.py'), str(m.path), '--suite', 'all',
                                '--jobs', str(a.jobs), '--timeout-s', '30', '--tag', f'k21-{m.path.name}',
                                '--results', str(res / f'{m.path.name}.tsv')],
                               stdout=open(res / f'{m.path.name}.out', 'w'), stderr=subprocess.STDOUT) for m in mounts]
    stop, bad, seen = threading.Event(), [], []
    q = threading.Thread(target=query_loop, args=(mounts, stop, bad, seen))
    q.start()
    t0 = time.time()
    rcs = [p.wait() for p in suites]
    stop.set()
    q.join()
    tails = [(res / f'm{k}.out').read_text().strip().splitlines()[-1:] for k in range(CLIENTS)]
    v.row('K21-suites', not any(rcs) and not bad,
          f'{CLIENTS} clients --suite all in {time.time() - t0:.0f} s: rc {rcs}; {len(seen)} queries, answers '
          f'{sorted(set(seen))}, bad {bad[:3] or 0}' + ('' if not any(rcs) else f'; tails {tails}'))
    stops, t1 = {}, time.time()

    def stop_one(m):
        r = subprocess.run([str(h.ROOT / 'scripts/client.sh'), 'stop', str(m.path)], capture_output=True, text=True,
                           env=env, timeout=700)
        stops[m.path.name] = (r.returncode, round(time.time() - t1, 1), r.stdout[-200:] + r.stderr[-200:])
    ts = [threading.Thread(target=stop_one, args=(m,)) for m in mounts]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    exits = [m.p.wait(timeout=60) for m in mounts]
    revoked = [bool(re.search(r'session revoked at unmount.* rc=0', m.text())) for m in mounts]
    ok = all(s[0] == 0 for s in stops.values()) and not any(exits) and all(revoked)
    v.row('K21-stop', ok, f'7 concurrent clean stops rc {[s[0] for s in stops.values()]} in <= '
          f'{max(s[1] for s in stops.values())} s, efs-fuse exits {exits}, revoke rc=0 lines {sum(revoked)}/7'
          + ('' if ok else f'; {stops}'))


code = h.main(body, v, [c])
sys.exit(code)
