#!/usr/bin/env python3
"""K129, dead owner, option A (operator only): a SIGKILLed appender's OPEN rows
refuse another client's append (EIO) until the operator fences the dead session
with `efs-mgmt raft-session fence UUID`; then the append succeeds. The fence is
the only release: nothing expires the session.

Mount A appends 2 records and fsyncs (published), appends 2 more (unpublished:
the idle publication needs 1 s) and is SIGKILLed. Mount B's append must then:
  - fail with EIO after more than LOW_S (it waited behind the dead owner; an
    instant EIO is another failure) and before the product deadline plus one
    attempt's own RPC bound: the deadline is read from efs_fuse_write
    (`stats_now_ms() + 30000`, write.c:368); the reserve loop checks it only
    before each attempt, so an in-flight RPC may run past it by at most
    EFS_IO_TIMEOUT_MS (include/efs/common.h:75, 30000). Measured 25.5 to 25.7 s;
  - leave `append-foreign-open ino=... holder=UUID epoch=E shard=S holders=1` in
    B's mount log (the cause and the holder, K155).
`efs-mgmt raft-append-holders NODE:PORT INO` must name the same holder (A's log
uuid is only the oracle); the operator fence takes the uuid from that query, must
exit 0, and the query then lists no holder. The file size then counts A's 4 records, and B's append lands at offset 4 records. Whole file read back: A's published
records are intact, A's unpublished ranges are holes (zeros: the fence retires
them FENCED_HOLE; the bytes died with the client), B's record follows, size
5 records. Three loopback daemons, about 30 s; make test-long. Runbook:
docs/how-it-works/failure-routes.md, section `append-foreign-open`.
"""
import errno, os, re, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, MGMT, fuse_ok  # noqa: E402

REC = 4096
LOW_S = 5.0  # well above a live owner's publication (about 1.2 s) and any instant refusal
src = (Path(__file__).resolve().parents[1] / 'src/client/efs_fuse/write.c').read_text()
DEADLINE_S = int(re.search(r'int efs_fuse_write\(.*?stats_now_ms\(\) \+ (\d+)', src, re.S).group(1)) / 1000
ATTEMPT_S = int(re.search(r'#define EFS_IO_TIMEOUT_MS\s+(\d+)',
                          (Path(__file__).resolve().parents[1] / 'include/efs/common.h').read_text()).group(1)) / 1000


def body(who, i):
    return (f'{who}{i:06d}'.encode() * 600)[:REC]


def main():
    if not fuse_ok():
        print('k129 dead appender: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k129d-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        a, b = Mount(c, 1, 'A'), Mount(c, 1, 'B')
        a_uuid = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
        fda = os.open(a.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        for i in range(2):
            os.write(fda, body('A', i))
        os.fsync(fda)
        for i in range(2, 4):
            os.write(fda, body('A', i))
        a.closing = True
        a.p.kill(); a.p.wait()
        try:  # the runbook's check for a dead client: its mount point answers ENOTCONN
            os.stat(a.path)
            raise AssertionError('A is killed but its mount point still answers')
        except OSError as e:
            assert e.errno == errno.ENOTCONN, e
        fdb = os.open(b.path / 'f', os.O_WRONLY | os.O_APPEND)
        t = time.time()
        try:
            os.write(fdb, body('B', 0))
            raise AssertionError('B appended behind a dead appender with no fence')
        except OSError as e:
            assert e.errno == errno.EIO, e
        refused = time.time() - t
        assert LOW_S < refused < DEADLINE_S + ATTEMPT_S, f'B refused after {refused:.1f} s, want {LOW_S}..{DEADLINE_S + ATTEMPT_S} s'
        m = re.search(r'append-foreign-open ino=(\d+) len=%d rc=\S+ holder=([0-9a-f]{32}) epoch=(\d+) shard=(\d+) holders=1' % REC, b.text())
        assert m, 'cause line missing or without the holder: ' + b.text()[-2000:]
        ino = os.stat(b.path / 'f').st_ino
        assert int(m.group(1)) == ino, (m.group(1), ino)
        # K155: the operator needs no log of the dead client: the waiter's line and the
        # server's own query name the holder; A's log uuid only checks that they are right.
        assert m.group(2) == a_uuid, ('waiter line names', m.group(2), 'A is', a_uuid)
        q = subprocess.run([str(MGMT), 'raft-append-holders', c.ep(1), str(ino)], env=env,
                           capture_output=True, text=True, timeout=120)
        assert q.returncode == 0, ('raft-append-holders', q.stdout, q.stderr)
        h = re.search(r'holder uuid=([0-9a-f]{32}) epoch=(\d+) shard=(\d+) rows=(\d+) first_off=(\d+) seq=(\d+)', q.stdout)
        assert h and h.group(1) == a_uuid and h.group(2) == m.group(3) and h.group(3) == m.group(4), q.stdout
        # A's two unpublished records are the OPEN rows: the first starts after the two published ones.
        assert int(h.group(3)) == ino & 0xFFF, ('shard', h.group(3), 'inode shard', ino & 0xFFF)
        assert int(h.group(4)) == 2 and 'open_rows=2' in q.stdout, ('rows', q.stdout)
        assert int(h.group(5)) == 2 * REC, ('first_off', h.group(5), 'want', 2 * REC)
        assert int(h.group(6)) >= 3, ('seq', h.group(6))  # the third append of A's session at the earliest
        assert 'holders=1 more=0' in q.stdout, q.stdout
        # a follower answers NOT_PRIMARY with the leader's hint and the command follows it
        for node in (2, 3):
            f = subprocess.run([str(MGMT), 'raft-append-holders', c.ep(node), str(ino)], env=env,
                               capture_output=True, text=True, timeout=120)
            assert f.returncode == 0 and 'holder uuid=' + a_uuid in f.stdout, ('node', node, f.stdout, f.stderr)
        uuid = h.group(1)  # from the query, as the runbook says
        rc = subprocess.run([str(MGMT), 'raft-session', c.ep(1), 'fence', uuid], env=env,
                            capture_output=True, text=True, timeout=120)
        assert rc.returncode == 0, ('fence', rc.stdout, rc.stderr)
        q = subprocess.run([str(MGMT), 'raft-append-holders', c.ep(1), str(ino)], env=env,
                           capture_output=True, text=True, timeout=120)
        assert q.returncode == 0 and 'holders=0 more=0 open_rows=0' in q.stdout, ('after the fence', q.stdout, q.stderr)
        size = os.stat(b.path / 'f').st_size  # the fence keeps A's ranges in the size as holes
        assert size == 4 * REC, f'size after the fence {size}, want {4 * REC}'
        t = time.time()
        os.write(fdb, body('B', 1))
        os.close(fdb)
        data = (b.path / 'f').read_bytes()
        want = body('A', 0) + body('A', 1) + bytes(2 * REC) + body('B', 1)
        assert len(data) == len(want), f'size {len(data)}, want {len(want)}'
        for n in range(5):
            assert data[n * REC:(n + 1) * REC] == want[n * REC:(n + 1) * REC], f'record slot {n} differs'
        print(f'k129 dead appender: PASS (B refused with EIO after {refused:.1f} s; after the fence B appended in {time.time() - t:.2f} s)')
        return 0
    finally:
        c.stop_all()
        import shutil
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
