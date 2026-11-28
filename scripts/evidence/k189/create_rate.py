#!/usr/bin/env python3
"""K189 review: what the intent check costs on the create path. Release efsd (not the fault build), three members on
loopback TCP, one mount, no faults. Run from the tree under test: ../k184/run.py scripts/evidence/k189/create_rate.py
For open(O_CREAT|O_EXCL)+close and for mkdir, on 1 and on 8 threads: calls without pause for SECONDS, each case in a new
LOCAL directory below the root. Prints one K189T line per case; exit 1 if a call fails.
"""
import os, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k

SECONDS = 5.0


def create(path):
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))


def measure(m, name, call, threads):
    d = m.path / f'{name}{threads}'
    d.mkdir()
    call(d / 'warm')  # session establishment is not part of the rate
    counts, failed = [0] * threads, []
    begun = time.monotonic()
    end = begun + SECONDS

    def run(i):
        n = 0
        while time.monotonic() < end:
            try:
                call(d / f't{i}-{n}')
            except OSError as e:
                failed.append(str(e))
                return
            n += 1
        counts[i] = n

    workers = [threading.Thread(target=run, args=(i,)) for i in range(threads)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    took = time.monotonic() - begun
    print(f'K189T {name} threads {threads}: {sum(counts)} calls in {took:.2f}s = {sum(counts) / took:.1f}/s'
          + (f' FAILED {failed[:3]}' if failed else ''), flush=True)
    return not failed


def main():
    k.EFSD = Path(os.getcwd()) / 'efsd'
    work = Path(tempfile.mkdtemp(prefix='efs-k189t-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = True
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='4G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'a')
        for name, call in (('create', create), ('mkdir', os.mkdir)):
            for threads in (1, 8):
                ok &= measure(m, name, call, threads)
        m.close()
        c.check_alive()
    finally:
        c.stop_all()
    if ok:
        shutil.rmtree(work)
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
