#!/usr/bin/env python3
"""K149 cost: latency of `rename over an existing file` on a 3-member loopback cluster (TCP, one mount on node 1).

Run from the root of a built tree (the script uses that tree's efsd/efs-fuse), once per tree, alternating trees:
  python3 scripts/evidence/k149_rename_latency.py OUT.json [N]
Cases (N renames each, microseconds per rename, os.rename through the mount):
  same    : source and one-link victim in the directory's group (no extra ReadIndex before or after the fix);
  other   : the victim's inode in the other group, both groups led by node 3 (local ReadIndex);
  split   : as `other`, group A led by node 3 and group B by node 1 (the ReadIndex of B is a remote round).
Needs FUSE; prints one JSON line with the medians and writes all samples to OUT.json."""
import json, os, statistics, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

grp = lambda ino: 0 if ino & 1 else 2


def main():
    out, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 200
    work = Path(tempfile.mkdtemp(prefix='efs-k149lat-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    res = {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'ma')
        d = m.path / 'd'
        d.mkdir()
        ga = grp(d.stat().st_ino)
        d2 = None
        for i in range(32):
            d2 = m.path / f'd2-{i}'
            d2.mkdir()
            if grp(d2.stat().st_ino) != ga:
                break
        assert grp(d2.stat().st_ino) != ga

        def prep(case):
            for i in range(n):
                (d / f's-{case}-{i}').write_bytes(b'S')
                if case == 'same':
                    (d / f't-{case}-{i}').write_bytes(b'T' * 100)
                else:   # victim inode in the other group, one link
                    (d2 / f'w{case}{i}').write_bytes(b'T' * 100)
                    os.link(d2 / f'w{case}{i}', d / f't-{case}-{i}')
                    os.unlink(d2 / f'w{case}{i}')

        def run(case):
            xs = []
            for i in range(n):
                a, b = d / f's-{case}-{i}', d / f't-{case}-{i}'
                t0 = time.perf_counter()
                os.rename(a, b)
                xs.append((time.perf_counter() - t0) * 1e6)
            res[case] = xs

        for case in ('same', 'other'):
            prep(case)
            run(case)
        k.place_leaders(c, 1, groups=(2 - ga,), timeout=15)
        prep('split')
        run('split')
        m.close()
    finally:
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])
    json.dump(res, open(out, 'w'))
    print(json.dumps({k_: round(statistics.median(v), 1) for k_, v in res.items()}))


main()
