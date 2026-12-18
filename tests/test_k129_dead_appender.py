#!/usr/bin/env python3
"""K129 and D74: dead-exclusive open and in-flight foreign append reservations.

The killed mount leaves two published records and two OPEN reservations. A new
peer open waits for recovery. On a second file the peer already has a descriptor
when a short-lived raft-append client reserves the same two ranges and exits
before publishing. Its write waits for the old reservations. Run these waits
concurrently with the production no-progress bound and check each independently.
"""
import errno, os, re, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, MGMT, cached, fuse_ok  # noqa: E402

REC = 4096
LOW_S = 5.0  # well above a live owner's publication (about 1.2 s) and any instant refusal
ATTEMPT_S = int(re.search(r'#define EFS_IO_TIMEOUT_MS\s+(\d+)',
                          (Path(__file__).resolve().parents[1] / 'include/efs/common.h').read_text()).group(1)) / 1000
DEADLINE_S = ATTEMPT_S  # K171: a write() has no total; B (the attempt bound) without progress ends it


def body(who, i):
    return (f'{who}{i:06d}'.encode() * 600)[:REC]


def refused(operation, *args):
    start = time.monotonic()
    try:
        operation(*args)
    except OSError as exc:
        assert exc.errno == errno.EIO, exc
    else:
        raise AssertionError(f'{operation.__name__} succeeded before recovery')
    elapsed = time.monotonic() - start
    assert LOW_S < elapsed < DEADLINE_S + ATTEMPT_S, elapsed
    return elapsed


def main():
    if not fuse_ok():
        print('k129 dead appender: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k129d-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    fda = None
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        a, b = Mount(c, 1, 'A'), Mount(c, 1, 'B')
        a_uuid, a_epoch = re.search(r'session uuid=([0-9a-f]{32}) epoch=(\d+)', a.text()).groups()
        reserve_uuid = uuid4().hex
        reserved = cached(os.open(b.path / 'reserved', os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644))
        ino = os.fstat(reserved).st_ino
        for i in range(2):
            assert os.write(reserved, body('A', i)) == REC
        os.fsync(reserved)
        # Members 2 and 3: at least one is a follower, so the command's leader redirect runs every time.
        for node, end in ((2, 3 * REC), (3, 4 * REC)):
            q = subprocess.run([str(MGMT), 'raft-append', c.ep(node), str(ino), str(REC)],
                               env=dict(env, EFS_MGMT_SESSION=reserve_uuid), check=True,
                               capture_output=True, text=True, timeout=120)
            assert 'status=0 ' in q.stdout and f'size={end}' in q.stdout, q.stdout
        fda = cached(os.open(a.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644))
        dead_ino = os.fstat(fda).st_ino
        for i in range(2):
            os.write(fda, body('A', i))
        os.fsync(fda)
        for i in range(2, 4):
            os.write(fda, body('A', i))
        a.closing = True
        a.p.kill(); a.p.wait()
        dead_fd, fda = fda, None   # the dead appender's own descriptor would keep its mount busy (Mount.close() refuses it)
        try:
            os.close(dead_fd)      # ENOTCONN on a dead FUSE mount: the descriptor is gone either way
        except OSError:
            pass
        try:  # the runbook's check for a dead client: its mount point answers ENOTCONN
            os.stat(a.path)
            raise AssertionError('A is killed but its mount point still answers')
        except OSError as e:
            assert e.errno == errno.ENOTCONN, e
        with ThreadPoolExecutor(2) as pool:
            opener = pool.submit(refused, os.open, b.path / 'f', os.O_WRONLY | os.O_APPEND)
            writer = pool.submit(refused, os.write, reserved, body('B', 0))
            open_wait = opener.result()
            write_wait = writer.result()
        m = re.search(r'append-foreign-open ino=(\d+) len=%d rc=\S+ holder=([0-9a-f]{32}) epoch=(\d+) shard=(\d+) holders=1' % REC, b.text())
        assert m, 'cause line missing or without the holder: ' + b.text()[-2000:]
        assert int(m.group(1)) == ino, (m.group(1), ino)
        # K155: the operator needs no log of the dead client: the waiter's line and the
        # server's query name the holder; the test session identity checks both.
        assert m.group(2) == reserve_uuid, (m.group(2), reserve_uuid)
        q = subprocess.run([str(MGMT), 'raft-append-holders', c.ep(1), str(ino)], env=env,
                           capture_output=True, text=True, timeout=120)
        assert q.returncode == 0, ('raft-append-holders', q.stdout, q.stderr)
        h = re.search(r'holder uuid=([0-9a-f]{32}) epoch=(\d+) shard=(\d+) rows=(\d+) first_off=(\d+) seq=(\d+)', q.stdout)
        assert h and h.group(1) == reserve_uuid and h.group(2) == m.group(3) and h.group(3) == m.group(4), q.stdout
        # The two in-flight reservations are the OPEN rows: the first starts after the two published ones.
        assert int(h.group(3)) == ino & 0xFFF, ('shard', h.group(3), 'inode shard', ino & 0xFFF)
        assert int(h.group(4)) == 2 and 'open_rows=2' in q.stdout, ('rows', q.stdout)
        assert int(h.group(5)) == 2 * REC, ('first_off', h.group(5), 'want', 2 * REC)
        assert int(h.group(6)) >= 3, ('seq', h.group(6))  # management operation identities are monotonic
        assert 'holders=1 more=0' in q.stdout, q.stdout
        # a follower answers NOT_PRIMARY with the leader's hint and the command follows it
        for node in (2, 3):
            f = subprocess.run([str(MGMT), 'raft-append-holders', c.ep(node), str(ino)], env=env,
                               capture_output=True, text=True, timeout=120)
            assert f.returncode == 0 and 'holder uuid=' + reserve_uuid in f.stdout, ('node', node, f.stdout, f.stderr)
        uuid = h.group(1)  # from the query, as the runbook says
        rc = subprocess.run([str(MGMT), 'raft-session', c.ep(1), 'fence', uuid], env=env,
                            capture_output=True, text=True, timeout=120)
        assert rc.returncode == 0, ('fence', rc.stdout, rc.stderr)
        q = subprocess.run([str(MGMT), 'raft-append-holders', c.ep(1), str(ino)], env=env,
                           capture_output=True, text=True, timeout=120)
        assert q.returncode == 0 and 'holders=0 more=0 open_rows=0' in q.stdout, ('after the fence', q.stdout, q.stderr)
        assert os.fstat(reserved).st_size == 2 * REC
        assert os.write(reserved, body('B', 1)) == REC
        os.fsync(reserved)
        assert os.pread(reserved, 4 * REC, 0) == body('A', 0) + body('A', 1) + body('B', 1)
        os.close(reserved)

        q = subprocess.run([str(MGMT), 'raft-append-holders', c.ep(1), str(dead_ino)],
                           env=env, check=True, capture_output=True, text=True, timeout=120)
        dead = re.search(r'holder uuid=([0-9a-f]{32}) epoch=(\d+) shard=(\d+) rows=(\d+) first_off=(\d+) seq=(\d+)', q.stdout)
        assert dead and dead.groups()[:2] == (a_uuid, a_epoch), q.stdout
        assert tuple(map(int, dead.groups()[2:5])) == (dead_ino & 0xfff, 2, 2 * REC), q.stdout
        assert int(dead[6]) >= 3 and 'holders=1 more=0 open_rows=2' in q.stdout, q.stdout
        subprocess.run([str(MGMT), 'raft-session', c.ep(1), 'fence', dead[1]], check=True, env=env, timeout=120)
        fdb = os.open(b.path / 'f', os.O_WRONLY | os.O_APPEND)
        size = os.stat(b.path / 'f').st_size  # the fence releases A's unpublished ranges (K191)
        assert size == 2 * REC, f'size after the fence {size}, want {2 * REC}'
        t = time.time()
        os.write(fdb, body('B', 1))
        os.close(fdb)
        data = (b.path / 'f').read_bytes()
        want = body('A', 0) + body('A', 1) + body('B', 1)
        assert len(data) == len(want), f'size {len(data)}, want {len(want)}'
        for n in range(3):
            assert data[n * REC:(n + 1) * REC] == want[n * REC:(n + 1) * REC], f'record slot {n} differs'
        print(f'k129 dead appender: PASS (open refused in {open_wait:.1f} s, append refused in {write_wait:.1f} s; after the fence B appended in {time.time() - t:.2f} s)')
        return 0
    finally:
        if fda is not None:
            try:
                os.close(fda)
            except OSError:
                pass
        c.stop_all()
        import shutil
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
