#!/usr/bin/env python3
"""K209: a PREPARE that applies after its record was published does not make the file unreadable after a shrink.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd) and two mounts. Mount A extends the file to 2 MiB
and mount B opens it. A writes 1 MiB at 0 and calls fsync() while the EFS_FAULT_PUB_REPREPARE_FILE file exists: the
member that committed the publication proposes the first record's PREPARE once more, as an older attempt's late one.
B then shrinks the file to the 1 MiB written, which cuts none of those bytes. (B opens the file first: a chunk-map
request after the repeat would wait for recovery to resolve the stage, before the shrink.)
PASS: ftruncate() returns 0 and read() on B returns the 1 MiB A wrote. Without the change the repeat stages the record
again, the shrink applies over it, and read() fails EBUSY until a later transaction retires on the inode's shard 60 s or
more after (never, if none does).
The shrink must come before recovery looks at a 5 s old transaction (it would clear such a stage while the record still
resolves), so a run that is later than that fails as inconclusive.
"""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SIZE, REC_AGE = 1 << 20, 5.0
LINE = 'raft-host: K209 fault: PREPARE proposed again '

def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k209-late-', dir=os.environ.get('TMPDIR')))
    again = work / 'prepare-again'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env['EFS_RAFT_DBG'] = '1'
    env['EFS_FAULT_PUB_REPREPARE_FILE'] = str(again)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0,), timeout=15)
        k.place_leaders(c, 2, groups=(2,), timeout=15)
        a, b = k.Mount(c, 1, 'writer'), k.Mount(c, 3, 'cutter')
        body = k.payload('k209', SIZE)
        wfd = os.open(a.path / 'f', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            os.ftruncate(wfd, 2 * SIZE)
            fd = os.open(b.path / 'f', os.O_RDWR)
            again.write_text('')
            at = time.monotonic()
            assert os.pwrite(wfd, body, 0) == SIZE
            os.fsync(wfd)
        finally:
            os.close(wfd)
        lines = [x.split(LINE)[1] for i in (1, 2, 3) for x in c.last_run(i).splitlines() if LINE in x]
        assert len(lines) == 1 and lines[0].endswith(' rc=0'), 'the PREPARE was not proposed again once: %s' % lines
        # an even chunk is on a lane of the inode's group, where a stage left over is refused after the shrink
        assert int(lines[0].split(' ci=')[1].split()[0]) % 2 == 0, lines[0]
        try:
            os.ftruncate(fd, SIZE)
            took = time.monotonic() - at
            assert took < REC_AGE, 'inconclusive: the shrink ended %.1f s after the write began' % took
            try:
                got = os.pread(fd, SIZE, 0)
            except OSError as e:  # the errno is the result
                print('read(): %s after %.2f s' % (e.strerror, time.monotonic() - at - took), flush=True)
                raise
        finally:
            os.close(fd)
        assert got == body, 'read() returned other bytes (%d of them)' % len(got)
        shrunk = 'size=%d kind=1 rc=0' % SIZE
        assert any(shrunk in c.last_run(i) for i in (1, 2, 3)), 'no member applied a shrink'
        print('proposed again: %s; the shrink ended %.2f s after the write began' % (lines[0], took), flush=True)
        print('K209 late PREPARE: ftruncate() 0 and read() returns the written bytes PASS')
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
