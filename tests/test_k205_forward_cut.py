#!/usr/bin/env python3
"""K205 path a: a member's forwarded RESOLVE to a leader that stopped is sent to the group's next leader, so the
ftruncate() that waits on it succeeds.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on member 1; member 1 leads
group 0, member 2 group 2. A 2 MiB file (lanes in both groups) is cut to 4096 bytes: member 1 pins the lanes of group 2,
holds just before it proposes (EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE, a FIFO), member 2 gets SIGSTOP (its TCP stays open),
the hold is released. The entry commits in group 0 and member 1 forwards the batched RESOLVE to member 2.
PASS: ftruncate() returns 0, member 1 logs `forward-cut` for that command, and a mount on member 3 reads the first 4096
bytes and nothing else. Without the cut the forward waits 30 s and ftruncate() fails with EBUSY at the client's 8 s bound.
TCP unless EFS_TRANSPORT (with EFS_RDMA_DEV) says otherwise.
"""
import os, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

HOOK = 'EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE'
SIZE, CUT = 2 << 20, 4096
DEADLINE = 30


def wait_until(what, probe):
    end = time.monotonic() + DEADLINE
    while not probe():
        assert time.monotonic() < end, 'timed out waiting for ' + what
        time.sleep(0.02)


def release(gate):
    """Hold the fifo open for writing, remove it (a later request is not held), close: the held read gets EOF."""
    w = []

    def opened():
        try:
            w.append(os.open(gate, os.O_WRONLY | os.O_NONBLOCK))  # ENXIO until the handler reads it
            return True
        except OSError:
            return False
    wait_until('the handler at the fifo', opened)
    os.unlink(gate)
    os.close(w[0])


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k205-cut-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env['EFS_RAFT_DBG'] = '1'
    gate = work / 'hold-propose'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    held = lambda: c.last_run(1).count(HOOK + ' held')
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={HOOK: str(gate)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0,), timeout=15)
        k.place_leaders(c, 2, groups=(2,), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        body = k.payload('k205', SIZE)
        fd = os.open(m.path / 'f', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            assert os.pwrite(fd, body, 0) == SIZE
            os.fsync(fd)
            os.mkfifo(gate)
            out = {}

            def cut():
                at = time.monotonic()
                try:
                    os.ftruncate(fd, CUT)
                    out['errno'] = None
                except OSError as e:
                    out['errno'] = e.errno
                out['s'] = time.monotonic() - at

            t = threading.Thread(target=cut, daemon=True)
            t.start()
            wait_until('the truncate held on member 1', held)
            c.procs[2].send_signal(signal.SIGSTOP)
            try:
                release(gate)
                t.join(60)
                assert not t.is_alive(), 'ftruncate() did not return within 60 s'
            finally:
                c.procs[2].send_signal(signal.SIGCONT)
            print('ftruncate(): errno %s after %.2f s' % (out['errno'], out['s']), flush=True)
            assert out['errno'] is None, 'ftruncate() failed with errno %s' % out['errno']
            cuts = [x for x in c.last_run(1).splitlines() if 'raft-host: forward-cut ' in x]
            assert any('cmd=88 sub=7 group=2 to=1 ' in x for x in cuts), 'no cut of the batched RESOLVE: %s' % cuts
            print(cuts[0].split('raft-host: ')[1], flush=True)
        finally:
            os.close(fd)
        view = k.Mount(c, 3, 'chk')
        assert (view.path / 'f').read_bytes() == body[:CUT], 'the other mount reads other bytes'
        print('K205 forward cut: the RESOLVE moved to the new leader; ftruncate() succeeded and the file is cut PASS')
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
