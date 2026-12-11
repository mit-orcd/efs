#!/usr/bin/env python3
"""K298: ftruncate() across a clean stop of the metadata group 0 leader returns 0, never EBUSY.

Three loopback daemons (tests/k33_daemons.py), two mounts, THREADS writers on each. A writer does what the soak's
`overwrite` does: open without O_TRUNC, write N bytes (1, 512, 4096 or 8192), ftruncate(fd, N), fsync, close.
Each round pauses the writers, puts the group 0 leader on member 1, lets them run for 1 s, stops member 1 with
SIGTERM under that load, and starts it again.
A quorum is up throughout, so PASS is: no call fails. A failure prints the call, its errno, its time against the
stop, and what both mounts then read. Usage: test_k298_trunc_leader_stop.py [rounds (default 10)]. About one stop in ten failed before the fix, so run 20.
"""
import errno, os, random, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

THREADS = int(os.environ.get('K298_THREADS', '4'))
FILES = 32  # per writer, cycled: most opens meet a file whose rights the mount no longer uses


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    work = Path(tempfile.mkdtemp(prefix='efs-k298-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    stop, failures, calls, mark = threading.Event(), [], [0], [0.0]
    threads, go = [], threading.Event()
    go.set()
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        mounts = [k.Mount(c, 2, 'm0'), k.Mount(c, 3, 'm1')]

        def writer(m, t):
            rng = random.Random(m * 100 + t)
            seq = 0
            while go.wait() and not stop.is_set():
                name = 'f-%d-%d-%02d' % (m, t, seq % FILES)
                path = mounts[m].path / name
                size = rng.choice((1, 512, 4096, 8192))
                data = k.payload('%s %d' % (name, seq), size)
                step, fd, at = 'open', None, time.monotonic()
                try:
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
                    step = 'write'
                    assert os.write(fd, data) == size
                    step = 'ftruncate'
                    at = time.monotonic()
                    os.ftruncate(fd, size)
                    step = 'fsync'
                    os.fsync(fd)
                    step = 'close'
                    os.close(fd)
                    fd = None
                    calls[0] += 1
                except OSError as e:
                    now = time.monotonic()
                    seen = []
                    for other in mounts:
                        try:
                            got = (other.path / name).read_bytes()
                            seen.append('%d bytes, %s' % (len(got), 'the new data' if got == data else 'NOT the new data'))
                        except OSError as r:
                            seen.append(errno.errorcode.get(r.errno, r.errno))
                    failures.append((step, errno.errorcode.get(e.errno, e.errno)))
                    print('FAIL mount %d %s %s(%d): %s after %.3f s, %.3f s after the stop; then reads: %s' %
                          (m, name, step, size, errno.errorcode.get(e.errno, e.errno), now - at, now - mark[0], seen),
                          flush=True)
                finally:
                    if fd is not None:
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                seq += 1

        threads = [threading.Thread(target=writer, args=(m, t), daemon=True) for m in (0, 1) for t in range(THREADS)]
        for t in threads:
            t.start()
        bad = 0  # stops with a failed call
        for r in range(rounds):
            before = len(failures)
            go.clear()  # a leader transfer needs member 1 caught up, which a loaded group may never be
            k.place_leaders(c, 1, groups=(0,), timeout=60)
            go.set()
            time.sleep(1.0)
            mark[0] = time.monotonic()
            c.stop(1)
            time.sleep(3.0)
            c.expected.discard(1)
            c.restart(1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            bad += len(failures) > before
            print('round %d: %d overwrites, %d failed calls' % (r + 1, calls[0], len(failures)), flush=True)
        stop.set()
        go.set()
        for t in threads:
            t.join(60)
        if failures:
            keep = os.environ.get('K298_KEEP')
            if keep:
                for m in mounts:
                    shutil.copy(m.logp, Path(keep) / ('%s-%d-%s' % (work.name, os.getpid(), m.logp.name)))
                for i in (1, 2, 3):
                    shutil.copy(c.dir / ('n%d.log' % i), Path(keep) / ('%s-%d-n%d.log' % (work.name, os.getpid(), i)))
        assert calls[0], 'no overwrite completed'
        assert not failures, '%d of %d stops, %d failed calls: %s' % (bad, rounds, len(failures), sorted(set(failures)))
        print('K298 ftruncate across a clean leader stop PASS: %d stops, %d overwrites' % (rounds, calls[0]))
        return 0
    finally:
        stop.set()
        go.set()
        for t in threads:
            t.join(30)
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
