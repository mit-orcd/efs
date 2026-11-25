#!/usr/bin/env python3
"""K126 guard: what a RENAME that overwrites a target costs. Measurement only.

Run the same script from each tree (TMPDIR for the work tree; the tree's own tests/faults/efsd and efs-fuse are used).
Private 3-member loopback cluster (tests/k33_daemons.py, TCP), leaders on node 3, the measured client on node 1.
Per case --files renames are timed (os.rename through the mount); the source (one small file) and the target
(4096 bytes into each of chunks 0..N-1, fsync, close) are built outside the timing.

  abs      the target name is absent
  ow1      the target has 1 lane  (lane 0 sits in the inode's group: no foreign pins)
  ow8      the target has 8 lanes
  ow64     the target has 64 lanes

Prints p50, p95, max (ms), renames per second, and Raft entries per call (commit-index delta of both groups on node 3
over 10 extra calls minus idle drift).
SPLIT_LEADERS=1: group 0's leader is node 3 and group 2's is node 2, so the handler's PREPARE/DROP entries for group 2 go to a remote leader.
usage: rename_cost.py [--files 150] [--cases abs,ow1,ow8,ow64] [--out DIR]"""
import argparse, json, os, subprocess, sys, tempfile, time
from pathlib import Path
here = Path(__file__).resolve()
sys.path.insert(0, str(here.parents[3] / 'tests'))
sys.path.insert(0, str(here.parent))
import k33_daemons as k  # noqa: E402
from utimens_cost import make_file, stats, commits  # noqa: E402

CASES = {'abs': 0, 'ow1': 1, 'ow8': 8, 'ow64': 64}


def build(d, lanes, tag, i):
    src = d / f'{tag}_s{i}'
    src.write_bytes(b'S')
    dst = d / f'{tag}_t{i}'
    if lanes:
        os.replace(make_file(d, lanes, f'{tag}_t{i}_'), dst)  # untimed setup: the target name is absent, so this is no overwrite
    return src, dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--files', type=int, default=150)
    ap.add_argument('--cases', default='abs,ow1,ow8,ow64')
    ap.add_argument('--out', default='.')
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix='efs-k126-rcost-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    result = {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        split = bool(os.environ.get('SPLIT_LEADERS'))   # group 0 on node 3, group 2 on node 2: the handler (group 0's leader) proposes the other group's entries to a remote leader
        if split:
            k.place_leaders(c, 3, groups=(0,), timeout=15)
            k.place_leaders(c, 2, groups=(2,), timeout=15)
        else:
            k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        cm = (lambda: {**commits(c, 3), **commits(c, 2)}) if split else (lambda: commits(c, 3))
        m = k.Mount(c, 1, 'mnt1', env=dict(c.env))
        d = m.path / 'd'
        d.mkdir()
        for case, lanes in ((x, CASES[x]) for x in a.cases.split(',')):
            pairs = [build(d, lanes, case, i) for i in range(a.files + 15)]
            lat = []
            for i, (s, t) in enumerate(pairs[:a.files + 5]):
                t0 = time.perf_counter_ns()
                os.rename(s, t)
                if i >= 5:   # the first five are warm-up
                    lat.append((time.perf_counter_ns() - t0) / 1e6)
            r = stats(lat)
            r['renames_per_s'] = round(len(lat) / (sum(lat) / 1000), 1)
            x0 = cm(); x1 = cm()
            drift = sum(x1.get(g, 0) - x0.get(g, 0) for g in x0)
            b0 = cm()
            for s, t in pairs[a.files + 5:]:
                os.rename(s, t)
            b1 = cm()
            r['entries_per_call'] = round((sum(b1.get(g, 0) - b0.get(g, 0) for g in b0) - drift) / 10, 2)
            result[case] = r
            print(f'r {case}: {r}', flush=True)
    finally:
        c.stop_all()
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / 'rename_cost.json').write_text(json.dumps(result, indent=1))
        mounts = subprocess.run(['findmnt', '-rn', '-o', 'TARGET'], capture_output=True, text=True, check=True)
        assert not any(Path(x) == work or work in Path(x).parents for x in mounts.stdout.splitlines()), \
            f'refusing cleanup: mount remains under {work}'
        subprocess.run([str(Path.home() / 'bin/edelete'), '--force', '--delete', str(work)], check=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
