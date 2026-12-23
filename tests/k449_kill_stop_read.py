#!/usr/bin/env python3
"""K449 cell, BY HAND (not a gate): five members (with three, two down leave no metadata quorum and no read() reaches
the fragments), one killed and one SIGSTOPped; a read() that starts while the mount
has marked the stopped one silent, SIGCONT 1 s into it. Expect the right bytes. ARM kill: both members killed: EIO.
The files are written through one mount and read through a second, so no cache answers.
The result is on docs/status/2026-12/k449-read-wait-20261222.md.
Run from a tree with `make all tests/faults/efsd`: python3 tests/k449_kill_stop_read.py stop|kill
(env EFS_STORE_ROOT, TMPDIR; Linux)."""
import errno, os, signal, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

ARM = sys.argv[1]
assert ARM in ('stop', 'kill'), ARM
work = Path(tempfile.mkdtemp(prefix='efs-k449ksr-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = k.Cluster(work, 'c', [1, 2, 3, 4, 5], env)
mounts, fd, took, body = [], {}, [], {n: os.urandom(32 << 20) for n in 'abc'}


def read(fd, name, off=20 << 20, size=1 << 20):
    t = time.monotonic()
    try:
        got = os.pread(fd, size, off)
        res = 'right bytes' if got == body[name][off:off + size] else f'WRONG: {len(got)} bytes'
    except OSError as e:
        res = errno.errorcode[e.errno]
    took.append(time.monotonic() - t)
    print(f'CELL read {name}: {res} after {took[-1]:.2f} s', flush=True)
    return res


try:
    for i in (1, 2, 3, 4, 5):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3, 4, 5], 5)
    w = k.Mount(c, 1, 'w', env=env)
    mounts.append(w)
    for n, data in body.items():
        with open(w.path / n, 'xb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    m = k.Mount(c, 1, 'r', env=dict(env, EFS_READ_FRAG_PROF='1'))
    mounts.append(m)
    for n in body:
        fd[n] = os.open(m.path / n, os.O_RDONLY)
    for n in body:  # the start of each file: its attributes and chunk map are then held, the spot read later is not
        assert read(fd[n], n, off=0, size=1 << 16) == 'right bytes'
    c.stop(4, signal.SIGKILL)
    if ARM == 'kill':
        c.stop(5, signal.SIGKILL)
        res = read(fd['c'], 'c')
        assert res == 'EIO', res
    else:
        c.procs[5].send_signal(signal.SIGSTOP)
        read(fd['b'], 'b')  # the dial or wait that finds member 3 silent
        until = time.monotonic() + 30
        while 'marked down' not in m.text() and time.monotonic() < until:
            time.sleep(0.1)
        assert 'marked down' in m.text(), 'the mount never marked member 5 silent'
        cont = threading.Timer(1.0, c.procs[5].send_signal, (signal.SIGCONT,))
        cont.start()
        res = read(fd['c'], 'c')
        cont.join()
        print(f'CELL K449KSR: {"PASS" if res == "right bytes" else "FAIL " + res}', flush=True)
    hits = [l for l in m.text().splitlines() if l.startswith('read-fragments') or ' read-fragments:' in l]
    print(f'CELL read-fragments lines {len(hits)}: {hits[-1][-90:] if hits else ""}', flush=True)
    print(f'CELL longest read() {max(took):.2f} s', flush=True)
finally:
    p = c.procs.get(5)
    if p and p.poll() is None:
        p.send_signal(signal.SIGCONT)
    for f in fd.values():
        os.close(f)
    for m in mounts:
        m.close()
    c.stop_all()
    print('kept', work)
