#!/usr/bin/env python3
"""K567: one minute of creates on three probe daemons on loopback, no mount; prints the probes' last totals.
EFS_STORE_ROOT=... python3 load.py TREE PROBE_EFSD [seconds] [threads]"""
import os, re, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402
k.EFSD = Path(sys.argv[2]).resolve()
secs, threads = int(sys.argv[3]) if len(sys.argv) > 3 else 60, int(sys.argv[4]) if len(sys.argv) > 4 else 32

work = Path(tempfile.mkdtemp(prefix='k567load-', dir=os.environ['TMPDIR']))
env = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', [1, 2, 3], env)


def create(i, parent, name, mode):
    rc, out = k.mgmt(env, 'raft-create', c.ep(i), str(parent), name, str(mode))
    m = re.search(r'status=(\d+)(?: primary=(\d+))?', out)
    ino = re.search(r'ino=(\d+)', out)
    return (int(m[1]) if m else None), int(m[2] or 0) if m else 0, int(ino[1]) if ino else 0


try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, quota='1G', extra_env={'K567_EPISODES': str(work / f'ep{i}')})
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0,))
    k.place_leaders(c, 2, groups=(2,))
    print('leaders', c.leader_placement(1), 'work', work, flush=True)
    by_id = {c.node_id(i): i for i in (1, 2, 3)}
    dirs = []
    for n in range(16):
        st, primary, ino = create(1, 1, f'd{n}', 0o040755)
        if st == 7:
            st, primary, ino = create(by_id[primary], 1, f'd{n}', 0o040755)
        assert st == 0, (st, primary)
        dirs.append(ino)
    done, stop = [0] * threads, time.monotonic() + secs

    def work_one(t):
        member, n = {}, 0
        while time.monotonic() < stop:
            d = dirs[(t + n) % len(dirs)]
            st, primary, _ = create(member.get(d, 1), d, f't{t}f{n}', 0o100644)
            if st == 7 and primary in by_id:
                member[d] = by_id[primary]
                continue
            done[t] += st == 0
            n += 1

    ts = [threading.Thread(target=work_one, args=(t,)) for t in range(threads)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    time.sleep(2)
    print(f'{sum(done)} creates in {secs} s by {threads} clients')
    for i in (1, 2, 3):
        lines = [l for l in c.log(i).splitlines() if 'K567PROBE leader' in l or 'K567PROBE follower' in l]
        print(f'member {i}:', *lines[-2:], sep='\n  ')
    eps = {i: [tuple(map(int, l.split())) for l in (work / f'ep{i}').read_text().splitlines() if len(l.split()) == 2]
           for i in (1, 2, 3)}
    for i, e in eps.items():
        d = sorted((b - a) / 1e6 for a, b in e)
        if d:
            print(f'member {i} leader above: {len(e)} episodes, {sum(d):.0f} ms in all; each ms median {d[len(d) // 2]:.2f} '
                  f'p90 {d[len(d) * 9 // 10]:.2f} p99 {d[len(d) * 99 // 100]:.2f} max {d[-1]:.1f}')
    for x, y in ((1, 2), (1, 3), (2, 3)):
        both = [min(b, q) - max(a, p) for a, b in eps[x] for p, q in eps[y] if min(b, q) > max(a, p)]
        if eps[x] and eps[y]:
            print(f'members {x} and {y} above at the same instant: {len(both)} overlaps, {sum(both) / 1e6:.2f} ms in all, '
                  f'longest {max(both, default=0) / 1e6:.2f} ms')
finally:
    c.stop_all()
