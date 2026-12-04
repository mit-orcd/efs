#!/usr/bin/env python3
"""txnbatch piece 1: unlink by transaction on three loopback members, with a mount.

Usage: python3 scripts/evidence/txnbatch/unlink_batch.py [TREE]   (TREE: a built tree, default this checkout)
N (default 200) and RACE (default 40) set the counts.

1. Latency: N files with two links each (nlink 2, so every unlink(2) takes host_unlink_txn); unlink(2) of the first
   name, timed one at a time from mount 1 (node 1 leads both groups). Then N mkdir(2) in a fresh directory on the same
   cluster, timed the same way, also split by the child's group (same as the parent: one entry; other: a transaction).
   Prints the median, p10 and p90 in microseconds.
2. Refusal race: RACE files with two links; both mounts (node 1 and node 2) unlink the same name at once. Exactly one
   call returns 0 and the other ENOENT; the second link stays with nlink 1. The members' logs count the refused unlink
   transactions (unlink-txn ... rc=<error>; BUSY and STALE lines are limited to 20 a second, so a lower bound). Afterwards every name is created again, the second link unlinked and the new
   name unlinked: each returns 0, and no refused unlink transaction is logged after the race (nothing stays prepared).
Exit 0 when every check holds."""
import errno, os, re, statistics, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

N = int(os.environ.get('N', '200'))
RACE = int(os.environ.get('RACE', '40'))
REFUSED = re.compile(r'unlink-txn parent=\d+ name=\S+ rc=-\d+')


def timed(fn, paths):
    out = []
    for p in paths:
        t0 = time.perf_counter()
        fn(p)
        out.append((time.perf_counter() - t0) * 1e6)
    return out


def summary(label, xs):
    if len(xs) < 2:
        print('%s: n=%d' % (label, len(xs)), flush=True)
        return
    xs = sorted(xs)
    q = statistics.quantiles(xs, n=10)
    print('%s: n=%d median=%.0f us p10=%.0f p90=%.0f' % (label, len(xs), statistics.median(xs), q[0], q[-1]), flush=True)


def busy(c):
    return sum(len(REFUSED.findall(c.log(i))) for i in (1, 2, 3))


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-txnbatch-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = True
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        print('leaders', k.place_leaders(c, 1, groups=(0, 2), timeout=15), flush=True)
        m = k.Mount(c, 1, 'mnt')
        m2 = k.Mount(c, 2, 'm2')
        d = m.path / 'bench'
        d.mkdir()
        for i in range(N):
            (d / ('f%d' % i)).write_bytes(b'x')
            os.link(d / ('f%d' % i), d / ('l%d' % i))
        summary('unlink nlink=2 (transaction)', timed(os.unlink, [d / ('f%d' % i) for i in range(N)]))
        left = [os.stat(d / ('l%d' % i)).st_nlink for i in range(N)]
        if left != [1] * N or any((d / ('f%d' % i)).exists() for i in range(N)):
            print('FAIL: an unlinked name stayed or a second link lost its count')
            ok = False
        e = m.path / 'mk'
        e.mkdir()
        mk = timed(os.mkdir, [e / ('m%d' % i) for i in range(N)])
        summary('mkdir', mk)
        # the child's group is its inode's parity (efs_raft_shard_group): the same group as the parent is one entry,
        # the other group is a transaction
        same = [(os.stat(e / ('m%d' % i)).st_ino & 1) == (os.stat(e).st_ino & 1) for i in range(N)]
        summary('mkdir child in the parent group (one entry)', [x for x, y in zip(mk, same) if y])
        summary('mkdir child in the other group (transaction)', [x for x, y in zip(mk, same) if not y])

        r = m.path / 'race'
        r.mkdir()
        for i in range(RACE):
            (r / ('n%d' % i)).write_bytes(b'y')
            os.link(r / ('n%d' % i), r / ('k%d' % i))
        before = busy(c)
        bad = 0
        for i in range(RACE):
            res, gate = {}, threading.Barrier(2)

            def go(mount, key):
                gate.wait()
                try:
                    os.unlink(mount.path / 'race' / ('n%d' % i))
                    res[key] = 0
                except OSError as x:
                    res[key] = x.errno
            ts = [threading.Thread(target=go, args=(mm, key)) for mm, key in ((m, 1), (m2, 2))]
            for t in ts:
                t.start()
            for t in ts:
                t.join(60)
            if sorted(res.values()) != [0, errno.ENOENT] or os.stat(r / ('k%d' % i)).st_nlink != 1:
                print('FAIL race %d: %r nlink=%d' % (i, res, os.stat(r / ('k%d' % i)).st_nlink))
                bad += 1
        refused = busy(c) - before
        print('race: %d names, %d bad, at least %d refused unlink transactions logged' % (RACE, bad, refused), flush=True)
        after = busy(c)
        for i in range(RACE):
            (r / ('n%d' % i)).write_bytes(b'z')
            os.unlink(m2.path / 'race' / ('k%d' % i))
            os.unlink(r / ('n%d' % i))
        late = busy(c) - after
        left = sorted(os.listdir(r))
        print('after the race: %d refused unlink transactions logged, names left %r' % (late, left), flush=True)
        ok = ok and not bad and not late and not left
    finally:
        c.stop_all()
    print('RESULT', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


sys.exit(main())
