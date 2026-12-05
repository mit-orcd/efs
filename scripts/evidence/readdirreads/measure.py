#!/usr/bin/env python3
"""readdirreads piece 1: what the second quorum read of a spread directory's READDIR costs on one host.

Three loopback members (tests/faults/efsd, tcp), one mount on member 1, both groups' leaders placed on member 1.
EFS_FAULT_DIR_SPREAD_MIN=1000 on every member: `spread` gets 1001 names and spreads over the lanes of both groups (timed while SPLITTING if the drain is still running);
with the fourth argument `hashed`, `hashed` gets 1001 names first and is timed only after its split finished on all
three members (the `dir step kind=3` line, logged because EFS_FAULT_DIR_SERVE_FILE names a file that never exists;
several minutes at about 2.4 moved names a second);
`plain` gets 1000 names and stays LOCAL (the threshold is read at every create apply). EFS_READ_PROF=1 on every
member: efsd prints `read-prof:` every 1000 lookups+getattrs, whose ri_leader field is n/avg_us/max_us of the quorum
reads a leader waited a round for (readdir's reads included).

ROUNDS alternating rounds of CALLS os.listdir() on each directory (order flips per round), timed with perf_counter_ns.
Then 2001 first-time os.stat() calls on the names (lookups) to make the read-prof line print; the last line of
member 1 is reported.

usage (from the tree under test, after make all efsd tests/faults/efsd):
  EFS_EVIDENCE_PORTS=20200-20299 python3 scripts/evidence/readdirreads/measure.py OUTDIR [CALLS [ROUNDS [hashed]]]
Writes OUTDIR/measure.json and OUTDIR/n1-read-prof.txt; prints a summary. Exit 0 when the run finished."""
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.getcwd(), 'tests'))
import k33_daemons as k  # noqa: E402

out = Path(sys.argv[1])
calls = int(sys.argv[2]) if len(sys.argv) > 2 else 50
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 3
with_hashed = len(sys.argv) > 4 and sys.argv[4] == 'hashed'
out.mkdir(parents=True, exist_ok=True)


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip()


work = Path(tempfile.mkdtemp(prefix='efs-readdirreads-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='1000', EFS_READ_PROF='1',
           EFS_FAULT_DIR_SERVE_FILE=str(work / 'no-such-marker'))
c = k.Cluster(work, 'r', (1, 2, 3), env)
res = {'calls': calls, 'rounds': rounds, 'uptime_before': sh('uptime'),
       'own_procs_before': sh("pgrep -u $USER -af 'make|efsd|efs-fuse'")}
try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1, quota='8G')
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'ma')
    dirs = {'spread': (m.path / 'spread', 1001), 'plain': (m.path / 'plain', 1000)}
    if with_hashed:
        dirs = dict([('hashed', (m.path / 'hashed', 1001))] + list(dirs.items()))

    def fill(d, n):
        d.mkdir()
        for i in range(n):
            os.close(os.open(str(d / ('n%04d' % i)), os.O_CREAT | os.O_WRONLY, 0o644))

    def finish_lines(name):
        ino = os.stat(str(dirs[name][0])).st_ino
        return sum(c.log(i).count('dir step kind=3 ino=%d rc=0' % ino) for i in (1, 2, 3))
    if with_hashed:
        # the drain moves about 2.4 names a second on xorinox: fill `hashed` alone and wait for its finish first
        t0 = time.monotonic()
        fill(*dirs['hashed'])
        end = t0 + 1500 * k.SLOW
        while finish_lines('hashed') < 3:
            assert time.monotonic() < end, 'hashed never finished its split on all three members'
        res['hashed_drain_s'] = round(time.monotonic() - t0, 1)
    fill(*dirs['spread'])
    fill(*dirs['plain'])
    # the split drains the spread directory's names to the hashed lanes: per-lane rows (kind 12) appear in both groups
    end = time.monotonic() + 60 * k.SLOW
    while not all((k.kv_digest(c, 1, g) or {}).get('kinds', {}).get(12, (0, 0))[0] for g in (0, 2)):
        assert time.monotonic() < end, 'spread never reached the hashed layout in both groups'
    res['spread_finished_before_timing'] = finish_lines('spread')
    for name, (d, n) in dirs.items():
        for _ in range(5):  # warm-up, not counted
            assert len(os.listdir(str(d))) == n, name
    times = {x: [] for x in dirs}
    per_round = []
    for r in range(rounds):
        order = list(dirs) if r % 2 == 0 else list(reversed(list(dirs)))
        med = {}
        for name in order:
            d, n = dirs[name]
            t = []
            for _ in range(calls):
                t0 = time.perf_counter_ns()
                got = os.listdir(str(d))
                t.append((time.perf_counter_ns() - t0) / 1000.0)
                assert len(got) == n, (name, len(got))
            times[name] += t
            med[name] = statistics.median(t)
        per_round.append(med)
    res['spread_finished_after_timing'] = finish_lines('spread')
    for d, n in dirs.values():
        for i in range(n):
            os.stat(str(d / ('n%04d' % i)))
    res['per_round_median_us'] = per_round
    res['median_us'] = {x: statistics.median(v) for x, v in times.items()}
    res['p10_p90_us'] = {x: (sorted(v)[len(v) // 10], sorted(v)[len(v) * 9 // 10]) for x, v in times.items()}
    lines = [x for x in c.log(1).splitlines() if 'read-prof:' in x or 'read-phase-prof' in x]
    (out / 'n1-read-prof.txt').write_text('\n'.join(lines) + '\n')
    last = [x for x in lines if 'read-prof:' in x][-1]
    f = re.search(r' ri_leader=(\d+)/(\d+)/(\d+)', last)
    res['ri_leader_n_avg_max_us'] = [int(f.group(i)) for i in (1, 2, 3)]
    res['read_prof_last'] = last
    # with readdir-timing.patch applied: one line per READDIR RPC; layout 0 (LOCAL) is `plain`, 1 or 2 (SPLITTING, HASHED) `spread`
    rpcs = re.findall(r'readdirreads rpc parent=(\d+) layout=(\d+) .* rc=(-?\d+) r1_us=(\d+) r2_us=(\d+) r3_us=(\d+) '
                      r'total_us=(\d+)', c.log(1))
    if rpcs:
        (out / 'n1-readdir-rpcs.txt').write_text('\n'.join(x for x in c.log(1).splitlines() if 'readdirreads rpc' in x) + '\n')
        listdirs = 5 + calls * rounds
        ino = {x: os.stat(str(dirs[x][0])).st_ino for x in dirs}
        res['readdir_rpcs'] = {}
        for name in dirs:
            rows = [[int(v) for v in x[2:]] for x in rpcs if int(x[0]) == ino[name]]
            if rows:
                res['readdir_rpcs'][name] = {
                    'rpcs': len(rows), 'rpcs_per_listdir': len(rows) / listdirs,
                    'refused': sum(1 for x in rows if x[0] != 0),
                    'layouts': sorted(set(x[1] for x in rpcs if int(x[0]) == ino[name])),
                    'median_r1_us': statistics.median(x[1] for x in rows),
                    'median_r2_us': statistics.median(x[2] for x in rows),
                    'median_r3_us': statistics.median(x[3] for x in rows),
                    'median_total_us': statistics.median(x[4] for x in rows)}
    res['uptime_after'] = sh('uptime')
    (out / 'measure.json').write_text(json.dumps(res, indent=1) + '\n')
    print(json.dumps(res, indent=1))
finally:
    c.stop_all()
