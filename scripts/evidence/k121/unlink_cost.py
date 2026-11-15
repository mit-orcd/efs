#!/usr/bin/env python3
"""K121 guard (stage 4): what an unlink costs, devel against the guard branch. Measurement only.

Run the same script from each tree (TMPDIR for the work tree; the tree's own tests/faults/efsd and efs-fuse are used).
Private 3-member loopback cluster (tests/k33_daemons.py, TCP), leaders on node 3, the measured client on node 1.
Per case --files files are built outside the timing (4096 bytes into each of chunks 0..N-1, fsync, close; the
`hl` cases also get a second hard link), then each is unlinked and timed (os.unlink through the mount).

  one       1 chunk, one link (lane 0 sits in the inode's group: no pins, one entry)
  lanes8    8 lanes, one link
  lanes64   64 lanes, one link
  hl1       1 chunk, two links; the first name is unlinked (nlink 2 -> 1, identity compare only)
  hl8       8 lanes, two links, same

Prints p50, p95, max (ms) and unlinks per second (files / summed call time) per case.
usage: unlink_cost.py [--files 150] [--cases one,lanes8,lanes64,hl1,hl8] [--out DIR]"""
import argparse, json, os, subprocess, sys, tempfile, time
from pathlib import Path
here = Path(__file__).resolve()
sys.path.insert(0, str(here.parents[3] / 'tests'))
sys.path.insert(0, str(here.parent))
import k33_daemons as k  # noqa: E402
from utimens_cost import make_file, stats  # noqa: E402

CASES = {'one': (1, False), 'lanes8': (8, False), 'lanes64': (64, False), 'hl1': (1, True), 'hl8': (8, True)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--files', type=int, default=150)
    ap.add_argument('--cases', default='one,lanes8,lanes64,hl1,hl8')
    ap.add_argument('--out', default='.')
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix='efs-k121-ucost-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    result = {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt1', env=dict(c.env))
        d = m.path / 'd'
        d.mkdir()
        for case in a.cases.split(','):
            lanes, hl = CASES[case]
            names = []
            for i in range(a.files + 5):
                f = make_file(d, lanes, f'{case}_{i}_')
                if hl:
                    os.link(f, d / (f.name + '.l'))
                names.append(f)
            lat = []
            for i, f in enumerate(names):
                t0 = time.perf_counter_ns()
                os.unlink(f)
                if i >= 5:   # the first five are warm-up
                    lat.append((time.perf_counter_ns() - t0) / 1e6)
            r = stats(lat)
            r['unlinks_per_s'] = round(len(lat) / (sum(lat) / 1000), 1)
            result[case] = r
            print(f'u {case}: {r}', flush=True)
    finally:
        c.stop_all()
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / 'unlink_cost.json').write_text(json.dumps(result, indent=1))
        mounts = subprocess.run(['findmnt', '-rn', '-o', 'TARGET'], capture_output=True, text=True, check=True)
        assert not any(Path(x) == work or work in Path(x).parents for x in mounts.stdout.splitlines()), \
            f'refusing cleanup: mount remains under {work}'
        subprocess.run([str(Path.home() / 'bin/edelete'), '--force', '--delete', str(work)], check=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
