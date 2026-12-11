#!/usr/bin/env python3
"""K256: one posix_suite test on seven mounts at once, both metadata leaders forced onto one member.

seven_filter.py --work DIR --filter TEST [--leader 1] [--split] [--timeout-s 30]
Run from a built tree with EFS_STORE_ROOT set. Prints one JSON line: each mount's result of the test (PASS / FAIL and
the detail), the seconds the seven took, and from the members' logs the REPORT publications that ended BUSY, the
longest publication, and the clients' degraded acknowledgements. --split puts group 2 on the next member.
"""
import json, re, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402

a = h.parse(__doc__, lambda p: [p.add_argument('--filter', required=True),
                                p.add_argument('--leader', type=int, default=1),
                                p.add_argument('--split', action='store_true'),
                                p.add_argument('--timeout-s', default='30')])
env = h.base_env(a)
c = h.cluster(a, 'k256', [1, 2, 3], env)
res = a.work / 'results'
res.mkdir()
row = {}


def body():
    h.form(c, [1, 2, 3], quota='16G')
    want = (a.leader, a.leader % 3 + 1 if a.split else a.leader)
    for group, member in zip((0, 2), want):
        h.place_leaders(c, member, groups=(group,))
    found = c.leader_placement(1)
    by_id = {c.node_id(i): i for i in (1, 2, 3)}
    row.update(asked=want, leaders=(by_id[found[0]], by_id[found[2]]))
    mounts = [h.Mount(c, 1 + k % 3, f'm{k}') for k in range(7)]
    t0 = time.time()
    procs = [subprocess.Popen([sys.executable, str(h.ROOT / 'tests/posix/posix_suite.py'), str(m.path), '--suite', 'all',
                               '--filter', a.filter, '--jobs', '1', '--timeout-s', a.timeout_s,
                               '--results', str(res / f'{m.path.name}.tsv')],
                              stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT) for m in mounts]
    for p in procs:
        p.wait()
    row['seconds'] = round(time.time() - t0)
    row['results'] = []
    for m in mounts:
        t = [l.split('\t') for l in (res / f'{m.path.name}.tsv').read_text().splitlines() if l.startswith(a.filter)]
        row['results'].append(' '.join(t[0][1:3]).strip() if t else 'NO-RESULT')
    members = ''.join(p.read_text(errors='replace') for p in c.dir.glob('n*.log'))
    clients = ''.join(p.read_text(errors='replace') for p in c.dir.glob('m*.log'))
    ms = [int(x) for x in re.findall(r'report-receipt .* ms=(\d+)', members)]
    row.update(report_busy_unit=len(re.findall(r'report-busy .*phase=unit', members)), longest_report_ms=max(ms or [0]),
               degraded_acks=len(re.findall(r'degraded acknowledgement', clients)),
               fsync_eio=len(re.findall(r'fsync: I/O error', clients)))


v = h.Verdicts()
code = h.main(body, v, [c])
print(json.dumps(row), flush=True)
sys.exit(0 if code in (0, 1) else code)
