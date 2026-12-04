#!/usr/bin/env python3
"""txnbatch piece 3: link(2) by transaction on three loopback members, with a mount.

Usage: python3 scripts/evidence/txnbatch/link_batch.py [TREE]   (TREE: a built tree, default this checkout)
N (default 50) sets the calls per case, RACE (default 40) the names of the link race.

Node 1 leads both raft groups; one mount on node 1. Two directories whose inodes are in different raft groups
(efs_raft_shard_group: the inode shard's parity) are picked from fresh directories at the mount's root (only the root's
children are spread over both groups). Each directory gets 2N files, made in it: a LOCAL directory's new inodes are on
its own shard, so they are in its group (checked). Each case times N link(2) calls one at a time and prints the
median, p10 and p90 in microseconds:
  L1  a file linked into the directory in its own inode's group (the transaction touches one group)
  L2  a file linked into the directory in the other group (two groups)
mkdir is timed as a control. Every link is checked: the new name has the source's inode and st_nlink is 2.
Race: RACE pairs of files; a mount on node 1 and a mount on node 2 link two different files to the same new name at
once. Exactly one call returns 0 and the other -1 EEXIST; the name holds the winner's inode, whose st_nlink is 2, and
the loser's st_nlink stays 1. Afterwards every name is used again: the new name and both files are unlinked, then the
name is linked once more and unlinked (each call returns 0), so no PREPARE of the losing transaction stays in the way
(a held intent answers BUSY). Exit 0 when every check holds."""
import errno, os, statistics, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

N = int(os.environ.get('N', '50'))
RACE = int(os.environ.get('RACE', '40'))


def summary(label, xs):
    xs = sorted(xs)
    q = statistics.quantiles(xs, n=10)
    print('%s: n=%d median=%.0f us p10=%.0f p90=%.0f' % (label, len(xs), statistics.median(xs), q[0], q[-1]), flush=True)


def group(p):
    return 0 if os.stat(p).st_ino & 1 else 2


def timed_links(pairs):
    out = []
    for a, b in pairs:
        t0 = time.perf_counter()
        os.link(a, b)
        out.append((time.perf_counter() - t0) * 1e6)
    return out


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-txnbatch-ln-', dir=os.environ.get('TMPDIR')))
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
        dirs = {0: None, 2: None}
        for i in range(64):
            p = m.path / ('ln-d%d' % i)
            p.mkdir()
            dirs[group(p)] = dirs[group(p)] or p
            if all(dirs.values()):
                break
        # a LOCAL directory's new inodes are on its own shard, so each directory's files are in its group
        files = {0: [], 2: []}
        for g in (0, 2):
            for i in range(2 * N):
                f = dirs[g] / ('f%d' % i)
                f.write_bytes(b'f')
                assert group(f) == g, ('a file made in a group %d directory is in the other group' % g, f)
                files[g].append(f)
        print('directories: group 0 ino %d, group 2 ino %d' % (os.stat(dirs[0]).st_ino, os.stat(dirs[2]).st_ino), flush=True)
        # alternate the files' groups so both directories take part in each case
        one = [(f, dirs[g] / ('l1-%s' % f.name)) for g in (0, 2) for f in files[g][:N // 2]]
        two = [(f, dirs[2 - g] / ('l2-%s' % f.name)) for g in (0, 2) for f in files[g][N // 2:N]]
        summary('L1 link a file into a directory of its own group (one group)', timed_links(one))
        summary('L2 link a file into a directory of the other group (two groups)', timed_links(two))
        for a, b in one + two:
            sa, sb = os.stat(a), os.stat(b)
            ok = ok and sa.st_ino == sb.st_ino and sb.st_nlink == 2

        e = m.path / 'ln-mk'
        e.mkdir()
        mk = []
        for i in range(N):
            t0 = time.perf_counter()
            os.mkdir(e / ('m%d' % i))
            mk.append((time.perf_counter() - t0) * 1e6)
        summary('mkdir', mk)

        m2 = k.Mount(c, 2, 'm2')
        dst = dirs[2]
        dst2 = m2.path / dst.name
        bad = 0
        pool = files[0][N:] + files[2][N:]
        for i in range(RACE):
            fa, fb = pool[2 * i], pool[2 * i + 1]
            res, gate = {}, threading.Barrier(2)

            def go(a, b, key):
                gate.wait()
                try:
                    os.link(a, b)
                    res[key] = 0
                except OSError as x:
                    res[key] = x.errno
            ts = [threading.Thread(target=go, args=(fa, dst / ('r%d' % i), 'a')),
                  threading.Thread(target=go, args=(m2.path / fb.relative_to(m.path), dst2 / ('r%d' % i), 'b'))]
            for t in ts:
                t.start()
            for t in ts:
                t.join(60)
            okr = sorted(res.values()) == [0, errno.EEXIST]
            if okr:
                win, lose = (fa, fb) if res['a'] == 0 else (fb, fa)
                sn = os.stat(dst / ('r%d' % i))
                okr = sn.st_ino == os.stat(win).st_ino and os.stat(win).st_nlink == 2 and os.stat(lose).st_nlink == 1
            if not okr:
                print('FAIL race %d: %r' % (i, res))
                bad += 1
        print('race: %d names, %d bad' % (RACE, bad), flush=True)
        after_bad = 0
        for i in range(RACE):
            fa, fb = pool[2 * i], pool[2 * i + 1]
            try:
                os.unlink(dst / ('r%d' % i))
                os.link(fa, dst / ('r%d' % i))
                os.unlink(dst / ('r%d' % i))
                os.unlink(fa)
                os.unlink(fb)
            except OSError as x:
                print('FAIL after the race %d: %s' % (i, x))
                after_bad += 1
        left = sorted(n for n in os.listdir(dst) if n.startswith('r'))
        print('after the race: %d calls failed, names left %r' % (after_bad, left), flush=True)
        ok = ok and not bad and not after_bad and not left
        if not ok:
            print('FAIL: a linked name, its inode or a link count is wrong')
    finally:
        c.stop_all()
    print('RESULT', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


sys.exit(main())
