#!/usr/bin/env python3
"""K204: a shrinking ftruncate() succeeds when the member serving it stops after it has marked the file's lanes.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one mount. The handler of ftruncate(fd, 4096) is
held after its PREPAREs and before its entry (EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE) and its member gets SIGSTOP. The mount
sends the same request to another member, which finds the stopped one's undecided marks under its own request identity,
decides them ABORT and cuts. Then the same descriptor pwrite()s past byte 4096 and fsync()s, the member gets SIGCONT
and its held handler runs on.
PASS: ftruncate(), pwrite() and fsync() return 0; a member logs `truncate-own-marks ... rc=0`; the resumed handler logs
that its caller is gone; a new mount reads the first 4096 old bytes followed by the newer ones. Without the change the
other members refuse the shrink while those marks stand, and ftruncate() fails EBUSY when the mount's 8 s are over.
"""
import os, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SIZE, CUT, NEW = 2 << 20, 4096, 65536
HOOK = 'EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE'


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k204-own-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    gate = {i: work / ('gate-%d' % i) for i in (1, 2, 3)}
    holder = 0

    def logged(i, text):
        return [x for x in c.last_run(i).splitlines() if text in x]

    def until(what, probe):
        end = time.monotonic() + 30
        while True:
            got = probe()
            if got:
                return got
            assert time.monotonic() < end, 'timed out: ' + what
            time.sleep(0.01)

    def opened(path):
        try:
            return os.open(path, os.O_WRONLY | os.O_NONBLOCK) + 1  # ENXIO until the held handler reads
        except OSError:
            return 0

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={HOOK: str(gate[i])})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0,), timeout=15)
        k.place_leaders(c, 2, groups=(2,), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        body, new = k.payload('k204 body', SIZE), k.payload('k204 newer', NEW)
        fd = os.open(m.path / 'f', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            assert os.pwrite(fd, body, 0) == SIZE
            os.fsync(fd)
            for i in (1, 2, 3):
                os.mkfifo(gate[i])
            call = {}

            def cut():
                at = time.monotonic()
                try:
                    os.ftruncate(fd, CUT)
                    call['error'] = None
                except OSError as e:  # the errno is the result
                    call['error'] = e.strerror
                call['s'] = time.monotonic() - at

            t = threading.Thread(target=cut)
            t.start()
            holder = until('a handler at the hold', lambda: next(
                (i for i in (1, 2, 3) if logged(i, HOOK + ' held')), 0))
            for i in (1, 2, 3):
                if i != holder:
                    os.unlink(gate[i])
            c.procs[holder].send_signal(signal.SIGSTOP)
            t.join(60)
            assert not t.is_alive(), 'ftruncate() did not return within 60 s'
            print('ftruncate(): %s after %.2f s, member %d stopped' % (call['error'] or 0, call['s'], holder), flush=True)
            assert call['error'] is None, 'ftruncate() failed'
            assert os.pwrite(fd, new, CUT) == NEW
            os.fsync(fd)
            c.procs[holder].send_signal(signal.SIGCONT)
            w = until('the held handler at the fifo', lambda: opened(gate[holder])) - 1
            os.unlink(gate[holder])
            os.close(w)  # EOF releases it
            gone = until('the resumed handler gave up',
                         lambda: logged(holder, 'truncate abandoned, its caller is gone'))
        finally:
            if holder:
                c.procs[holder].send_signal(signal.SIGCONT)
            os.close(fd)
        lines = [x for i in (1, 2, 3) for x in logged(i, 'raft-host: truncate-own-marks ')]
        assert any(x.endswith('rc=0') for x in lines), 'no member ended its own marks: %s' % lines
        print(lines[-1].split('raft-host: ')[1], flush=True)
        print(gone[-1].split('raft-host: ')[1], flush=True)
        view = k.Mount(c, 1 + holder % 3, 'chk')
        got = (view.path / 'f').read_bytes()
        assert got == body[:CUT] + new, 'a new mount reads %d other bytes' % len(got)
        print('K204 own marks: the retry cut the file and the resumed handler did nothing PASS')
        return 0
    finally:
        if holder:
            c.procs[holder].send_signal(signal.SIGCONT)
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
