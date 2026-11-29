#!/usr/bin/env python3
"""K187 with members down: one mount (mapttl-client, freshness 0) reads a file it holds open at its end. Prints what
read() and fstat() return and after how long. Run from a built tree. Argument:
  (none)  members 2 and 3 stopped (SIGTERM): no metadata quorum
  stop1   one member stopped (SIGTERM)
  hang1   one member hung (SIGSTOP)
stop1 and hang1 run a fresh cluster for each of: member 1 (the one the mount dials) or 2 down; that member leading
every group, or leading none; read() first, or fstat() first (the wait any metadata call has on this build)."""
import errno, os, shutil, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount, place_leaders

env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
N = 100000
KIND = sys.argv[1] if len(sys.argv) > 1 else 'noquorum'
assert KIND in ('noquorum', 'stop1', 'hang1'), KIND
k33_daemons.FUSE = Path.cwd() / 'tests/faults/mapttl-client'


def timed(name, call):
    start = time.monotonic()
    try:
        got = call()
    except OSError as e:
        got = f'errno {errno.errorcode[e.errno]}'
    print(f'{name}: {got} after {time.monotonic() - start:.3f} s', flush=True)


def run(down, led=False, first='read'):
    work = Path(tempfile.mkdtemp(prefix='efs-eof-', dir=os.environ.get('TMPDIR')))
    c = Cluster(work, 'eof', [1, 2, 3], env)
    fd = -1
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        B = Mount(c, 1, 'b', env=dict(env, EFS_FAULT_MAP_TTL_MS='0'))
        with open(B.path / 'f', 'wb') as f:
            f.write(b'x' * N)
        fd = os.open(B.path / 'f', os.O_RDONLY)
        assert os.pread(fd, 2 * N, 0) == b'x' * N
        if KIND != 'noquorum':
            d = down[0]
            leaders = place_leaders(c, d if led else d % 3 + 1)
            print(f'{KIND}: member {d} (node {c.node_id(d)}) down, group leaders {leaders}, {first} first', flush=True)
        # after the placement, so the client already knows the leader
        timed('healthy: read at end', lambda: f'{len(os.pread(fd, 4096, N))} bytes')
        for i in down:
            if KIND == 'hang1':
                c.procs[i].send_signal(signal.SIGSTOP)
            else:
                c.stop(i)
        def fstat():
            timed(f'{KIND}: fstat', lambda: f'size {os.fstat(fd).st_size}')

        if first == 'fstat':
            fstat()
        for n in (1, 2, 3):
            timed(f'{KIND}: read {n} at end', lambda: f'{len(os.pread(fd, 4096, N))} bytes')
        if first == 'read':
            fstat()
    finally:
        for p in c.procs.values():
            p.send_signal(signal.SIGCONT)
        if fd >= 0:
            os.close(fd)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if KIND == 'noquorum':
    run((2, 3))
else:
    for d in (1, 2):
        for led in (True, False):
            for first in ('read', 'fstat'):
                run((d,), led, first)
