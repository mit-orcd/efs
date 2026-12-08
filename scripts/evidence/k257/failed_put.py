#!/usr/bin/env python3
"""K257 gate: one upload of a multi-batch fsync()/close() fails. usage: failed_put.py TREE WORK fsync|close [ROUNDS]

TREE is an EFS_FAULTS=1 build (`make EFS_FAULTS=1 all efsd`), patched by probe.py to print the chunks each flush took.
Mount A stores 96 chunks (V0), rewrites 4 KiB at the start of each (V1), holds chunk 2's upload and releases it failed.
Mount B then rewrites the same ranges (V2) and fsync()s. No read() after that may return V1, on either mount, after A's
close() and unmount, or on a new mount. Every byte read must be one of the three versions. Prints per class what the two
mounts returned right after the failure (the failed one; 0..31 the first batch; 32 and up the later ones)."""
import errno, os, random, re, sys, tempfile, threading, time
from pathlib import Path

# K257_HELD: the chunk whose upload fails; K257_WAIT: seconds it is held first (0: fails with others in flight).
CS, PART = 128 * 1024, 4096
N, HELD, WAIT = (int(os.environ.get(k, d)) for k, d in (('K257_N', 96), ('K257_HELD', 2), ('K257_WAIT', 1)))
tree, work, how = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
rounds = int(sys.argv[4]) if len(sys.argv) > 4 else 1
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
k33_daemons.FUSE, k33_daemons.EFSD = tree / 'efs-fuse', tree / 'efsd'
from k33_daemons import Cluster, Mount  # noqa: E402

BASE = [random.Random(i).randbytes(CS) for i in range(N)]
NEW = {v: [random.Random(1000 * v + i).randbytes(PART) for i in range(N)] for v in (1, 2)}


def call(f, *a):
    try:
        f(*a)
        return 'OK'
    except OSError as e:
        return errno.errorcode[e.errno]


def classes(fd, what):
    """version of every chunk's first 4 KiB; the rest of the chunk must be V0"""
    out = []
    for i in range(N):
        got = os.pread(fd, CS, i * CS)
        assert len(got) == CS and got[PART:] == BASE[i][PART:], (what, 'WRONG BYTE: tail', i, len(got))
        v = [k for k, p in ((0, BASE[i][:PART]), (1, NEW[1][i]), (2, NEW[2][i])) if got[:PART] == p]
        assert v, (what, 'WRONG BYTE: head', i)
        out.append(v[0])
    return out


def summary(v):
    c = lambda s: ','.join('V%d:%d' % (k, s.count(k)) for k in sorted(set(s)))
    return 'held=V%d first32[%s] later[%s]' % (v[HELD], c([x for i, x in enumerate(v[:32]) if i != HELD]),
                                          c([x for i, x in enumerate(v) if i >= 32 and i != HELD]))


def read_file(path, what):
    fd = os.open(path, os.O_RDONLY)
    try:
        return classes(fd, what)
    finally:
        os.close(fd)


work.mkdir(parents=True)
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'c', [1, 2, 3], env)
bad = 0
try:
    c.start(1, quota='8G'); c.start(2, join=1, quota='8G'); c.start(3, join=1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    b = Mount(c, 2, 'b')
    for r in range(rounds):
        hold, fifo = work / ('hold%d' % r), work / ('fifo%d' % r)
        a = Mount(c, 1, 'a%d' % r, env=dict(env, EFS_FAULT_U1_HOLD=str(hold)))
        name = 'f%d' % r
        fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
        for i in range(N):
            assert os.pwrite(fd, BASE[i], i * CS) == CS
        os.fsync(fd)
        ino = os.fstat(fd).st_ino
        os.mkfifo(fifo)
        for i in range(N):
            assert os.pwrite(fd, NEW[1][i], i * CS) == PART
        hold.write_text('put %d %s %d\n' % (HELD, fifo, ino))
        before = len(a.text())
        res = []
        t = threading.Thread(target=lambda: res.append(call(os.fsync if how == 'fsync' else os.close, fd)))
        t.start()
        ready, end = Path(str(fifo) + '.ready'), time.monotonic() + 10
        while not ready.exists() and time.monotonic() < end:
            time.sleep(0.002)
        assert ready.exists(), 'the upload of chunk 2 was never held'
        time.sleep(WAIT)  # the injected slow upload: everything else that can go, goes
        early = not t.is_alive()
        w = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        os.write(w, b'L')
        t.join(60)
        assert not t.is_alive(), how + ' did not return'
        os.close(w)
        flushes = re.findall(r'k257 flush chunks=(\d+)', a.text()[before:])
        # B looks at once (even rounds) or writes without looking first (odd rounds)
        b_now = summary(read_file(b.path / name, 'B after failure')) if r % 2 == 0 else '-'
        a_now = summary(classes(fd, 'A after failure')) if how == 'fsync' else '-'
        bfd = os.open(b.path / name, os.O_RDWR)
        for i in range(N):
            assert os.pwrite(bfd, NEW[2][i], i * CS) == PART
        b_sync = call(os.fsync, bfd)
        os.close(bfd)
        seen = {}
        again = closed = '-'
        if how == 'fsync':
            seen['A held fd'] = classes(fd, 'A held fd')
        seen['A new fd'] = read_file(a.path / name, 'A new fd')
        if how == 'fsync':
            again, closed = call(os.fsync, fd), call(os.close, fd)
        a.close()
        seen['B after A unmount'] = read_file(b.path / name, 'B after A unmount')
        n = Mount(c, 3, 'new%d' % r)
        seen['new mount'] = read_file(n.path / name, 'new mount')
        n.close()
        stale = {k: summary(v) for k, v in seen.items() if v != [2] * N}
        bad += bool(stale) or b_sync != 'OK'
        print('round %d %s=%s early=%s flush-chunks=%s | after failure: B %s ; A %s | B fsync=%s, A fsync again=%s '
              'close=%s | after B: %s' % (r, how, res[0], early, ','.join(flushes) or '-', b_now, a_now, b_sync, again,
                                          closed, stale or 'V2 everywhere'), flush=True)
finally:
    c.stop_all()
print('RESULT', 'FAIL' if bad else 'PASS', 'bad rounds', bad)
sys.exit(1 if bad else 0)
