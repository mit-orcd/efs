#!/usr/bin/env python3
"""K427 client side: attach to three running members, place leaders, mount, sample, print one JSON row.
usage: run427.py --work DIR --attach MEMBERLOGDIR --ips IP1,IP2,IP3 --label LABEL [--n 3000]
Leaders forced: group 0 -> member 1, group 2 -> member 2 (split); the mount's member is 1. Records both leaders found and the mount's member.
Needs a built tree (run from it): tests/k33_daemons-style helper common.py in scripts/evidence/v1."""
import json, os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402
a = h.parse(__doc__, lambda p: [p.add_argument('--attach', type=Path, required=True), p.add_argument('--ips', required=True),
                                p.add_argument('--label', required=True), p.add_argument('--n', default='3000'),
                                p.add_argument('--out', required=True), p.add_argument('--port', type=int, default=23456)])
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.setdefault('EFS_RPC_PROF', '1')
c = h.Cluster.__new__(h.Cluster)
c.dir, c.mnt, c.env, c.dead = a.attach, a.work / '.m', env, None
c.ports, c.hosts = {i: a.port + i - 1 for i in (1, 2, 3)}, dict(zip((1, 2, 3), a.ips.split(',')))
c.procs, c.mounts, c.mount_logs, c.notes = {}, [], [], []
row = {'label': a.label, 'EFS_TRANSPORT': env.get('EFS_TRANSPORT'), 'EFS_DCACHE_BYTES': env.get('EFS_DCACHE_BYTES', 'unset (default 128 MiB)')}
m = None
try:
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    h.place_leaders(c, 1, groups=(0,)); h.place_leaders(c, 2, groups=(2,))
    m = h.Mount(c, 1, 'm0')
    time.sleep(1)
    found = c.leader_placement(1)
    by_id = {c.node_id(i): i for i in (1, 2, 3)}
    row.update(leaders=(by_id[found[0]], by_id[found[2]]), mount_member=1)
    r = subprocess.run([sys.executable, str(Path(__file__).with_name('sample_calls.py')), '--mnt', str(m.path), '--label', a.label,
                        '--n', a.n, '--out', a.out], capture_output=True, text=True, timeout=1500)
    row.update(sampler_rc=r.returncode, sampler=r.stdout[-400:], err=r.stderr[-300:])
    found2 = c.leader_placement(1)
    row['leaders_after'] = (by_id[found2[0]], by_id[found2[2]])
finally:
    if m: m.close()
print(json.dumps(row), flush=True)
