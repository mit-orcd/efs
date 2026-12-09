#!/usr/bin/env python3
"""K280 hand-over: the loaded 2 GiB uutils dd series on two trees, alternating base and head so both meet the same host.
usage: ab_run.py BASE HEAD STORE MOUNTS SRC [RUNS_EACH]. BASE and HEAD are built trees (efsd, efs-fuse). Each run is
trace_run.one(): a new cluster of three loopback members on TCP, EFS_STORE_ROOT STORE/rN, a new mount, `strace -f` of dd, SHA-256
read back on a second mount; the load (env LOAD=cpu|disk|both, SPIN=n busy loops, DISKW=n dsync writers: the driver's own
processes, stopped by pid group at the end) is restarted before every run and its figure recorded with the host load."""
import os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import trace_run as T


def main(base, head, store, mounts, src, each):
    sys.path.insert(0, str(base / 'tests'))
    store.mkdir()
    mounts.mkdir()
    out = open(mounts / 'results.log', 'a')

    def say(s):
        print(s, file=out, flush=True)

    want, gen = T.sha(src), T.Load(store)
    n = 0
    seen = {'base': [0, 0], 'head': [0, 0]}  # runs, failures
    say('source sha256 %s, %d runs each, LOAD=%s SPIN=%s DISKW=%s' % (
        want, each, os.environ.get('LOAD'), os.environ.get('SPIN'), os.environ.get('DISKW')))
    try:
        for i in range(each):
            for name in (('base', 'head') if i % 2 == 0 else ('head', 'base')):
                gen.down()
                gen.up()
                time.sleep(20)  # the one-minute load average follows
                n += 1
                ok = T.one(n, name,
                           base if name == 'base' else head, store, mounts, src, want, say)
                if ok is not None:
                    seen[name][0] += 1
                    seen[name][1] += ok is False
                say('counts %s' % seen)
    finally:
        gen.down()
        say('done %s' % seen)


if __name__ == '__main__':
    a = sys.argv[1:]
    main(*(Path(x).resolve() for x in a[:5]), int(a[5]) if len(a) > 5 else 36)
