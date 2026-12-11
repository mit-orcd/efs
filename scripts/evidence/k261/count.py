#!/usr/bin/env python3
"""K261: ticket admission split on a streaming write, from a probe build (probe.patch).

usage: EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=<dir> count.py TREE GIB [PASSES]
TREE is a built source tree (efsd, efs-fuse, efs-mgmt, tests/k33_daemons.py). Three loopback members, one mount per
pass, one writer: 1 MiB write() calls from a RAM buffer, fsync, close. Pass "new" writes a new file; "rewrite" writes the
same bytes range again. The probe prints the client statistics when the mount ends and the member statistics every 2 s.
On amd this gives COUNTS (tickets per request, requests per GiB, waiters); no timing taken there is a result.
"""
import os, re, sys, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve(); gib = int(sys.argv[2])
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k
k.EFSD = tree / 'efsd'
from k33_daemons import Cluster, Mount, mgmt

env = dict(os.environ); env['EFS_PUT_TICKET_DBG'] = '1'
work = Path(os.environ.get('TMPDIR', '/tmp')) / f'k261-{os.getpid()}'
work.mkdir()
c = Cluster(work, 'c', [1, 2, 3], env)
buf = os.urandom(1 << 20)


def member_sums(i, start):
    tot = {}
    text = (c.dir / f'n{i}.log').read_text(errors='replace')[start:]
    for line in text.splitlines():
        if 'k261probe member' not in line:
            continue
        for m in re.finditer(r'(\w+):n=(\d+),tickets=(\d+),mean_us=(\d+),est_us=(\d+),prop_us=(\d+),max_us=(\d+)', line):
            nm, n, tk, mean, est, prop, mx = m.group(1), *map(int, m.groups()[1:])
            d = tot.setdefault(nm, [0, 0, 0, 0, 0, 0])
            d[0] += n; d[1] += tk; d[2] += n * mean; d[3] += n * est; d[4] += n * prop; d[5] = max(d[5], mx)
    return tot


def pass_(name, flags):
    starts = {i: (c.dir / f'n{i}.log').stat().st_size for i in (1, 2, 3)}
    m = Mount(c, 1, name)
    path = m.path / 'big'
    t0 = time.time()
    fd = os.open(path, flags, 0o644)
    for _ in range(gib << 10):
        os.write(fd, buf)
    os.fsync(fd); os.close(fd)
    secs = time.time() - t0
    m.close()
    text = m.logp.read_text(errors='replace')
    fin = [l for l in text.splitlines() if 'k261probe client final' in l]
    print(f'== {name}: {gib} GiB in {secs:.1f} s (amd: a count run, not a timing)')
    print(fin[-1] if fin else 'NO FINAL LINE\n' + text[-1500:])
    time.sleep(2.5)
    for i in (1, 2, 3):
        print(f' member {i}:', {k_: [v[0], v[1], round(v[2] / max(v[0], 1)), round(v[3] / max(v[0], 1)), round(v[4] / max(v[0], 1)), v[5]]
                                for k_, v in member_sums(i, starts[i]).items()})
    print(' fields: [requests, tickets, mean_us, session_proof_us, propose_commit_us, max_us]')


try:
    c.start(1, quota='30G'); c.start(2, join=1, quota='30G'); c.start(3, join=1, quota='30G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    pass_('new', os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    pass_('rewrite', os.O_WRONLY)
finally:
    c.stop_all()
