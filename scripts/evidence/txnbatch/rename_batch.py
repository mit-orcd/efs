#!/usr/bin/env python3
"""txnbatch piece 2: rename(2) by transaction on three loopback members, with a mount.

Usage: python3 scripts/evidence/txnbatch/rename_batch.py [TREE]   (TREE: a built tree, default this checkout)
N (default 50) sets the calls per case, RACE (default 40) the names of the refusal race.

Node 1 leads both raft groups; one mount on node 1. Two directories whose inodes are in different raft groups
(efs_raft_shard_group: the inode shard's parity) are picked from fresh directories made at the mount's root (only the
root's children are spread over both groups, efs_kv_mkdir_shard; nested directories stay in their parent's group). Each case times N
rename(2) calls one at a time and prints the median, p10 and p90 in microseconds:
  A  a file renamed within one directory
  B  a file renamed from the group-0 directory into the group-2 directory
  D  as B, over an existing one-link file (POSIX replace: the target's inode goes away)
  E  a directory renamed from one directory into another three levels below the mount (d1/d2/d3)
Every case checks the result: the old name is gone, the new name has the moved inode, a replaced target is gone.
Refusal race: RACE files in the group-0 directory; a mount on node 1 and a mount on node 2 rename the same name at
once, to two different names in the group-2 directory. Exactly one call returns 0 and the other ENOENT; the winner's
name holds the inode, the loser's name does not exist. Afterwards every name is used again (the winner renamed back,
the loser's name created, both unlinked, the source unlinked): each call returns 0 and both directories are left
without these names, so no PREPARE of the losing transaction stays in the way (a held intent answers BUSY).
The handler logs no line for a refused rename, so refusals are not counted.
Exit 0 when every check holds."""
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


def timed_renames(pairs):
    out = []
    for a, b in pairs:
        t0 = time.perf_counter()
        os.rename(a, b)
        out.append((time.perf_counter() - t0) * 1e6)
    return out


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-txnbatch-rn-', dir=os.environ.get('TMPDIR')))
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
        base = m.path / 'rn'
        base.mkdir()
        dirs = {0: None, 2: None}
        for i in range(64):
            p = m.path / ('rn-d%d' % i)
            p.mkdir()
            dirs[group(p)] = dirs[group(p)] or p
            if all(dirs.values()):
                break
        src, dst = dirs[0], dirs[2]
        print('source dir group 0 ino %d, destination dir group 2 ino %d' % (os.stat(src).st_ino, os.stat(dst).st_ino), flush=True)

        for i in range(N):
            (src / ('a%d' % i)).write_bytes(b'a')
        ino = [os.stat(src / ('a%d' % i)).st_ino for i in range(N)]
        summary('A rename file, same directory', timed_renames([(src / ('a%d' % i), src / ('b%d' % i)) for i in range(N)]))
        ok = ok and all(not (src / ('a%d' % i)).exists() and os.stat(src / ('b%d' % i)).st_ino == ino[i] for i in range(N))

        summary('B rename file, across directories (two groups)',
                timed_renames([(src / ('b%d' % i), dst / ('c%d' % i)) for i in range(N)]))
        ok = ok and all(not (src / ('b%d' % i)).exists() and os.stat(dst / ('c%d' % i)).st_ino == ino[i] for i in range(N))

        for i in range(N):
            (src / ('e%d' % i)).write_bytes(b'e')
        ino = [os.stat(src / ('e%d' % i)).st_ino for i in range(N)]
        old = [os.stat(dst / ('c%d' % i)).st_ino for i in range(N)]
        summary('D rename file over an existing one-link file, across directories',
                timed_renames([(src / ('e%d' % i), dst / ('c%d' % i)) for i in range(N)]))
        ok = ok and all(not (src / ('e%d' % i)).exists() and os.stat(dst / ('c%d' % i)).st_ino == ino[i] for i in range(N))
        ok = ok and not set(old) & {os.stat(dst / ('c%d' % i)).st_ino for i in range(N)}

        deep = dst / 'd1' / 'd2' / 'd3'
        deep.mkdir(parents=True)
        for i in range(N):
            (src / ('s%d' % i)).mkdir()
        dino = [os.stat(src / ('s%d' % i)).st_ino for i in range(N)]
        summary('E rename directory into a directory three levels down',
                timed_renames([(src / ('s%d' % i), deep / ('t%d' % i)) for i in range(N)]))
        ok = ok and all(not (src / ('s%d' % i)).exists() and os.stat(deep / ('t%d' % i)).st_ino == dino[i] for i in range(N))

        e = base / 'mk'
        e.mkdir()
        mk = []
        for i in range(N):
            t0 = time.perf_counter()
            os.mkdir(e / ('m%d' % i))
            mk.append((time.perf_counter() - t0) * 1e6)
        summary('mkdir', mk)

        m2 = k.Mount(c, 2, 'm2')
        src2, dst2 = m2.path / src.name, m2.path / dst.name
        bad = 0
        for i in range(RACE):
            (src / ('r%d' % i)).write_bytes(b'r')
        rino = [os.stat(src / ('r%d' % i)).st_ino for i in range(RACE)]
        for i in range(RACE):
            res, gate = {}, threading.Barrier(2)

            def go(a, b, key):
                gate.wait()
                try:
                    os.rename(a, b)
                    res[key] = 0
                except OSError as x:
                    res[key] = x.errno
            ts = [threading.Thread(target=go, args=(src / ('r%d' % i), dst / ('x%d' % i), 'x')),
                  threading.Thread(target=go, args=(src2 / ('r%d' % i), dst2 / ('y%d' % i), 'y'))]
            for t in ts:
                t.start()
            for t in ts:
                t.join(60)
            win = [key for key, v in res.items() if v == 0]
            okr = sorted(res.values()) == [0, errno.ENOENT] and not (src / ('r%d' % i)).exists()
            if okr:
                lose = 'y' if win == ['x'] else 'x'
                okr = os.stat(dst / ('%s%d' % (win[0], i))).st_ino == rino[i] and not (dst / ('%s%d' % (lose, i))).exists()
            if not okr:
                print('FAIL race %d: %r' % (i, res))
                bad += 1
        print('race: %d names, %d bad' % (RACE, bad), flush=True)
        after_bad = 0
        for i in range(RACE):
            try:
                w = 'x' if (dst / ('x%d' % i)).exists() else 'y'
                lose = 'y' if w == 'x' else 'x'
                os.rename(dst / ('%s%d' % (w, i)), src / ('r%d' % i))
                (dst / ('%s%d' % (lose, i))).write_bytes(b'l')
                os.unlink(dst / ('%s%d' % (lose, i)))
                os.unlink(src / ('r%d' % i))
            except OSError as x:
                print('FAIL after the race %d: %s' % (i, x))
                after_bad += 1
        left = sorted(n for n in os.listdir(dst) if n[0] in 'xy') + sorted(n for n in os.listdir(src) if n[0] == 'r')
        print('after the race: %d calls failed, names left %r' % (after_bad, left), flush=True)
        ok = ok and not bad and not after_bad and not left
        if not ok:
            print('FAIL: a renamed name, its inode or a replaced target is wrong')
    finally:
        c.stop_all()
    print('RESULT', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


sys.exit(main())
