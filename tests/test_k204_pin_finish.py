#!/usr/bin/env python3
"""K204: a shrinking ftruncate() finishes a publication that was committed and not retired, instead of failing EBUSY.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), a writer mount on member 1, a second mount on
member 3. While the EFS_FAULT_RETIRE_DROP_FILE file exists the finisher, the recovery pass and the decision sweep
propose no TXN_RETIRE: the writer's publication ends after its RESOLVEs and its pin stands, as when the coordinator
stopped there and no sweep has reached it. The file stays; the other mount then cuts the file.
PASS: ftruncate() and fsync() return 0, a member logs `truncate-pin-finish ... rc=0`, and a third mount reads the first
4096 bytes of the new data and nothing else. Without the change nothing retires the pin: ftruncate() fails EBUSY when
the mount's 8 s are over.
"""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SIZE, CUT = 2 << 20, 4096

def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k204-pin-', dir=os.environ.get('TMPDIR')))
    drop = work / 'drop-retire'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env['EFS_RAFT_DBG'] = '1'
    env['EFS_FAULT_RETIRE_DROP_FILE'] = str(drop)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0,), timeout=15)
        k.place_leaders(c, 2, groups=(2,), timeout=15)
        w, t = k.Mount(c, 1, 'writer'), k.Mount(c, 3, 'cutter')
        body = k.payload('k204 new', SIZE)
        fd = os.open(w.path / 'f', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            assert os.pwrite(fd, k.payload('k204 old', SIZE), 0) == SIZE
            os.fsync(fd)
            drop.write_text('')
            assert os.pwrite(fd, body, 0) == SIZE
            os.fsync(fd)
            # the finisher retires after fsync() has returned: go on once it has tried and been dropped
            end = time.monotonic() + 30
            while not any('TXN_RETIRE not proposed' in c.last_run(i) for i in (1, 2, 3)):
                assert time.monotonic() < end, 'no publication tried to retire'
                time.sleep(0.02)
        finally:
            os.close(fd)
        fd = os.open(t.path / 'f', os.O_RDWR)
        try:
            at = time.monotonic()
            try:
                os.ftruncate(fd, CUT)
            except OSError as e:  # the errno is the result
                print('ftruncate(): %s after %.2f s' % (e.strerror, time.monotonic() - at), flush=True)
                raise
            os.fsync(fd)
            took = time.monotonic() - at
        finally:
            os.close(fd)
        print('ftruncate() and fsync(): 0 after %.2f s' % took, flush=True)
        lines = [x for i in (1, 2, 3) for x in c.last_run(i).splitlines() if 'raft-host: truncate-pin-finish ' in x]
        assert any(x.endswith('rc=0') for x in lines), 'no member finished the pin: %s' % lines
        print(lines[-1].split('raft-host: ')[1], flush=True)
        view = k.Mount(c, 2, 'chk')
        got = (view.path / 'f').read_bytes()
        assert got == body[:CUT], 'the third mount reads %d other bytes' % len(got)
        print('K204 pin finish: the shrink retired the decided publication; ftruncate() and fsync() succeeded PASS')
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
