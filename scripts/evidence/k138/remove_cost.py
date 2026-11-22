#!/usr/bin/env python3
"""K138 gate cost: unlink latency in a HASHED directory, devel versus the fix.

Run from the root of an already built tree (`make all efsd tests/faults/efsd`):
    python3 scripts/evidence/k138/remove_cost.py [files] [even|odd]
Three private TCP members, one FUSE mount. A directory is spread (EFS_FAULT_DIR_SPREAD_MIN=4) to
HASHED (16 mixed-lane seed files; the script waits until both groups gain DSEQ rows), `files` one-byte files are created with a
nonzero even name lane (a dentry shard other than the parent's, in the parent's group: the gate pays
the second window probe), then each is unlinked and timed with perf_counter. Prints one line with the
files whose inode is in the parent's group (the single-entry path) and the others, p50/p90 in
microseconds. Alternate the two trees pair by pair and compare the same-group p50.
`odd` (K154) names have an odd lane: the dentry shard is in the OTHER group, where the gate also probes
the parent's shard; `even` (default) keeps the dentry in the parent's group.
"""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
ODD = len(sys.argv) > 2 and sys.argv[2] == 'odd'
def lane(name):
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64

def rows(c):
    return [((k.kv_digest(c, 1, g) or {'kinds': {}})['kinds'].get(12, (0, 0))[0]) for g in (0, 2)]

def q(v, f):
    return v[min(len(v) - 1, int(len(v) * f))] if v else 0

work = Path(tempfile.mkdtemp(prefix='efs-k138cost-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4')
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'cost')
    d = m.path / 'd'
    d.mkdir()
    before = rows(c)
    for j in range(16):                    # mixed lanes: the split puts DSEQ rows in both groups
        (d / f'seed{j}').write_bytes(b'y')
    t0 = time.monotonic()
    while not all(a > b for a, b in zip(rows(c), before)):
        c.check_alive()
        assert time.monotonic() - t0 < 30, 'directory did not split'
    names = [n for n in (f'f{j}' for j in range(20 * N)) if lane(n) and lane(n) % 2 == int(ODD)][:N]
    for n in names:
        (d / n).write_bytes(b'x')
    pg = d.stat().st_ino % 2
    same, other = [], []
    for n in names:
        p = d / n
        g = p.stat().st_ino % 2 == pg
        t = time.perf_counter()
        os.unlink(p)
        (same if g else other).append((time.perf_counter() - t) * 1e6)
    same.sort(); other.sort()
    print(f'{"odd" if ODD else "even"}-lane same-group n={len(same)} p50={q(same,.5):.0f} p90={q(same,.9):.0f}  '
          f'other-group n={len(other)} p50={q(other,.5):.0f} p90={q(other,.9):.0f}')
    m.close()
finally:
    c.stop_all()
