#!/usr/bin/env python3
"""K188: O_APPEND write() calls per second on one mount.

append_rate.py --appenders N [--seconds S] [--tree DIR]: three members on loopback (tests/k33_daemons.py of the built
tree DIR, default this one), one mount; N processes each append 4 KiB blocks to their own file for S seconds. Prints
one line: appends per second.

Rule, fixed before measuring: over 4 alternated runs per tree, one tree is slower beyond noise when its median is
below the other's by more than the larger of the two trees' max - min.

Pin ports on a shared host (as for getattr_cost.py).
"""
import argparse, multiprocessing, os, shutil, sys, tempfile, time
from pathlib import Path

BLOCK = 4096


def appender(path, stop, out):
    data = os.urandom(BLOCK)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    done = 0
    while time.monotonic() < stop:
        assert os.write(fd, data) == BLOCK
        done += 1
    out.put(done)
    os.close(fd)


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--appenders', type=int, required=True)
    a.add_argument('--seconds', type=float, default=15)
    a.add_argument('--tree', default=str(Path(__file__).resolve().parents[3]))
    a = a.parse_args()
    sys.path.insert(0, str(Path(a.tree).resolve() / 'tests'))
    from k33_daemons import Cluster, Mount
    ctx = multiprocessing.get_context('fork')
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='efs-k188-rate-', dir=os.environ.get('TMPDIR')))
    c = Cluster(work, 'rate', [1, 2, 3], env)
    try:
        c.start(1, quota='4G')
        for i in (2, 3):
            c.start(i, join=1, quota='4G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = Mount(c, 1, 'a')
        for n in range(a.appenders):
            (m.path / f'a{n}').touch()
        stop = time.monotonic() + a.seconds
        out = ctx.Queue()
        procs = [ctx.Process(target=appender, args=(m.path / f'a{n}', stop, out)) for n in range(a.appenders)]
        for p in procs:
            p.start()
        total = sum(out.get(timeout=a.seconds + 60) for _ in procs)
        for p in procs:
            p.join(60)
            assert p.exitcode == 0, f'appender rc={p.exitcode}'
        print(f'appenders={a.appenders} appends_per_s={total / a.seconds:.0f}', flush=True)
        m.close()
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
