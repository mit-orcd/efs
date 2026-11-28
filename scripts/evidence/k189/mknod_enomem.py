#!/usr/bin/env python3
"""Client defect found while running split_rate.py, not part of K189: mknod() of regular files answers ENOMEM.
No faults and no holds. Run from the tree under test: run.py scripts/evidence/k189/mknod_enomem.py. One thread on one
mount makes up to COUNT regular files with mknod(), one after another, in a new directory. Prints K189P lines: how
many succeeded before the first error, and whether the refused name exists. Exit 0 if all succeed, 1 otherwise."""
import errno, os, stat, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k

COUNT = 2000


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k189p-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='4G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'a')
        d = m.path / 'd'
        d.mkdir()
        begun = time.monotonic()
        for n in range(COUNT):
            try:
                os.mknod(d / f'f{n}', stat.S_IFREG | 0o644)
            except OSError as e:
                failed = errno.errorcode.get(e.errno, str(e.errno))
                break
        took = time.monotonic() - begun
        if failed:
            n_ok = n
            print(f'K189P mknod: {n_ok} succeeded in {took:.2f}s, then {failed}; refused name exists: '
                  f'{os.path.lexists(d / f"f{n}")}; entries listed {len(os.listdir(d))}', flush=True)
        else:
            print(f'K189P mknod: all {COUNT} succeeded in {took:.2f}s', flush=True)
        m.close()
    finally:
        c.stop_all()
        print(f'K189P work {work}', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
