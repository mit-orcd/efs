#!/usr/bin/env python3
"""K121 cost: the guard's RESOLVE wait is off the caller's path and a writer behind the caller is not refused.

A multi-lane truncate pins the lanes that lie in the other Raft group (PREPARE), commits its entry, and releases
the pins (RESOLVE). The caller used to wait for the RESOLVE to commit: the third synced proposal of the call. Now
the RESOLVEs are proposed, in order, before the reply and the finisher waits for them (HOST_FIN_AWAIT). This test
holds every wait for the RESOLVE proposals (EFS_FAULT_RESOLVE_WAIT_HOLD_FILE, a FIFO): where the caller itself waits
(the handler, with the deferral off) the truncate never returns, so the deadline ends the caller and the test fails.
With the deferral every truncate returns while the finisher is held, and the writer on the second mount that
publishes a lane of the same file right behind it is not refused (no BUSY answer: its publication follows the
RESOLVE in the group's log). Then the hold is released, the finisher drains, and one more round and the file's
bytes, compared with a model of every call, show nothing was lost.

Three TCP loopback members, both groups led by node 3; two mounts. A timeout or missing FUSE is not a pass."""
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts/evidence/k121'))
import k33_daemons as k
import test_k121_late_entry as le
from utimens_cost import CS, busy_n, make_file

HOOK = 'EFS_FAULT_RESOLVE_WAIT_HOLD_FILE'
LANES, ROUNDS, W = 8, 12, 4096


def run(fn):
    """fn() on a thread, joined within the deadline: a call that does not return is the failure, not a hang of the test."""
    out = {}

    def body():
        try:
            fn()
        except OSError as exc:
            out['err'] = repr(exc)

    t = threading.Thread(target=body, daemon=True)
    t.start()
    t.join(timeout=le.DEADLINE)
    assert not t.is_alive(), 'a call did not return: the caller waits for the RESOLVE commit'
    assert 'err' not in out, out['err']


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121-resolve-defer-', dir=os.environ.get('TMPDIR')))
    print('WORK:', work, flush=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    gate = work / 'resolve-wait'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for node in (1, 2, 3):
            c.start(node, join=None if node == 1 else 1, extra_env={HOOK: str(gate)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        penv = dict(c.env)
        penv['EFS_RPC_PROF'] = '1'
        m1, m2 = k.Mount(c, 1, 'caller', env=penv), k.Mount(c, 2, 'writer', env=penv)
        (m1.path / 'd').mkdir()
        f1 = make_file(m1.path / 'd', LANES)
        f2 = m2.path / 'd' / f1.name
        model = bytearray()
        for i in range(LANES):
            model += bytes(i * CS - len(model)) + bytes([65 + i % 26]) * W
        size = len(model)
        os.mkfifo(gate)
        held0 = le.count(c, 'host-fault: ' + HOOK + ' held')
        b0 = busy_n(m2, f2)

        def pair(i):
            nonlocal model
            n = size - 1 if i % 2 == 0 else size
            fd = os.open(f1, os.O_RDWR)
            try:
                run(lambda: os.ftruncate(fd, n))
            finally:
                os.close(fd)
            model = bytearray(model[:n] + bytes(max(0, n - len(model))))
            lane = i % LANES
            wfd = os.open(f2, os.O_RDWR)
            try:
                def write():
                    os.pwrite(wfd, b'W' * W, lane * CS)
                    os.fsync(wfd)
                run(write)
            finally:
                os.close(wfd)
            model[lane * CS:lane * CS + W] = b'W' * W

        for i in range(ROUNDS):
            pair(i)
        assert le.count(c, 'host-fault: ' + HOOK + ' held') > held0, 'no wait for a RESOLVE reached the hold'
        assert busy_n(m2, f2) == b0, 'a writer right behind a truncate was answered BUSY: its pin was still there'
        le.release(c, gate)
        pair(ROUNDS)
        assert open(f2, 'rb').read() == bytes(model), 'the file differs from the model of every call'
        print('PASS: %d truncate+write pairs returned with every RESOLVE wait held; no BUSY; bytes exact' % (ROUNDS + 1))
        return 0
    finally:
        gate.unlink(missing_ok=True)   # a request still blocked in it dies with its daemon
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
