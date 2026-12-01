#!/usr/bin/env python3
"""K189 and K148: a rename() whose member stalls between PREPARE and COMMIT while another mount uses the file it replaces.

From the root of a built tree (tests/faults/efsd, efs-fuse):
    python3 scripts/evidence/k189/split.py brief|lag|brief-race|lag-race|stop|kill [runs] [first]
Each run: a fresh three-member cluster on loopback TCP. D is a directory and F a file in it whose inode belongs to the
other metadata group. Member 2 (X) leads D's group, member 1 (Y) leads F's, the group that coordinates the rename.
Mount A rename()s D/s onto D/F; X holds that transaction after its PREPAREs, before its DECIDE
(EFS_FAULT_NAME_HOLD_PREPARED_FILE). Mount B has D/F open; Y refuses B's size report because F is under the rename's
pin (a mount's report runs on the member it is sent to, the lowest node id first).
  brief   B pwrite()s and fsync()s during the hold; once Y refused a report X gets SIGSTOP, and SIGCONT plus the
          release as soon as Y applied the report or refused four more (a stall of under 2 s where the report recovers
          the transaction early: a tree with the K148 change).
  lag     no signal: X's apply of F's group is held (EFS_FAULT_GROUP_APPLY_FILE), Y's 5 s scan aborts the held
          transaction, the rename is released, and X's apply is let go once X logged the refused COMMIT.
  stop    as brief, X resumed only when B's fsync() has returned.
  kill    as brief with SIGKILL.
After an errno from A's rename() (and no success of a competing call), A makes the same call once more. brief and lag:
when A's calls are done, a third mount calls rename("D/s", "D/G"), which must fail ENOENT if A's rename applied.
brief-race and lag-race: the third mount makes that call beside A's, once X runs again: at most one may succeed.
Printed per run: what each call returned and after how long, the report's time on Y, every recovery the members
logged (its age is the transaction's; "early" is an ABORT under 5 s old), X's refused-decision lines, mount A's error
lines, and the names and bytes a fresh mount then reads. Exit 0 when every run reached its end; an errno is a result.
"""
import collections, datetime, errno, os, re, shutil, signal, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402

case = sys.argv[1]
runs = int(sys.argv[2]) if len(sys.argv) > 2 else 10
first = int(sys.argv[3]) if len(sys.argv) > 3 else 1
base, race = case.split('-')[0], case.endswith('-race')
assert case in ('brief', 'lag', 'brief-race', 'lag-race', 'stop', 'kill') and fuse_ok()
HOOK = 'EFS_FAULT_NAME_HOLD_PREPARED_FILE'
BODY = b'B' * 4096
Y, X = 1, 2


def call(out, fn):
    """fn() on a thread: out gets ('0' or the errno name, when it returned)."""
    def body():
        try:
            fn()
            out.append(('0', time.monotonic()))
        except OSError as e:
            out.append((errno.errorcode.get(e.errno, str(e.errno)), time.monotonic()))
    t = threading.Thread(target=body, daemon=True)
    t.start()
    return t


def until(what, test, seconds=60):
    end = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < end, 'not seen: ' + what
        time.sleep(0.005)


def release(path):
    """Open the held FIFO for writing and close it; nothing to do when no member is blocked on it."""
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))
    except OSError as e:
        assert e.errno in (errno.ENXIO, errno.ENOENT), e


def one(n):
    work = Path(tempfile.mkdtemp(prefix='efs-k189-', dir=os.environ.get('TMPDIR')))
    gate, held, lagged = work / 'gate', work / 'held', work / 'lagged'
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env[HOOK] = str(gate)
    c, mounts, stopped, fb = None, [], None, -1
    try:
        c = Cluster(work, 'c', [1, 2, 3], env)
        c.start(1)
        c.start(2, join=1, extra_env={'EFS_FAULT_GROUP_APPLY_FILE': str(lagged)})
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        place_leaders(c, 1)
        a = Mount(c, 3, 'mntA')
        mounts.append(a)
        (a.path / 'D').mkdir()
        d_odd = (a.path / 'D').stat().st_ino & 1
        # F: created under a directory of the other parity (a file's inode is on its directory's shard), moved into D.
        for k in range(16):
            other = a.path / ('e%d' % k)
            other.mkdir()
            (other / 'F').write_bytes(b'A' * 100)
            ino = (other / 'F').stat().st_ino
            if ino & 1 != d_odd:
                os.rename(other / 'F', a.path / 'D' / 'F')
                break
        else:
            raise AssertionError('no file of the other group in 16 directories')
        assert (a.path / 'D' / 'F').stat().st_ino == ino
        (a.path / 'D' / 's').write_bytes(b'S')
        gx, gy = (0, 2) if d_odd else (2, 0)  # an odd shard is group 0's, an even one group 2's
        place_leaders(c, Y, groups=(gy,))
        place_leaders(c, X, groups=(gx,))
        placed = c.leader_placement(Y)
        assert placed[gx] == c.node_id(X) and placed[gy] == c.node_id(Y), placed
        # No member leads both groups, so a report runs on the member the mount sends it to (the lowest node id first,
        # member 1), and only the leader of F's group meets the refusal at its own apply wait: Y is member 1.
        b = Mount(c, Y, 'mntB')
        mounts.append(b)
        fb = os.open(b.path / 'D' / 'F', os.O_RDWR)
        assert os.fstat(fb).st_ino == ino
        third = base in ('brief', 'lag')
        if third:
            other_mount = Mount(c, 3, 'mntC')
            mounts.append(other_mount)
        os.mkfifo(gate)
        marks = {i: len(c.log(i)) for i in (1, 2, 3)}
        seen = len(a.text())
        ra, rw, rb = [], [], []
        called = time.monotonic()
        ta = call(ra, lambda: os.rename(a.path / 'D' / 's', a.path / 'D' / 'F'))
        until('X holding the rename', lambda: HOOK + ' held' in c.log(X)[marks[X]:] or not ta.is_alive())
        assert ta.is_alive(), 'rename() ended unheld: %r' % ra
        held_at = time.monotonic()

        def write_b():
            assert os.pwrite(fb, BODY, 0) == len(BODY)
            rw.append(time.monotonic())
            os.fsync(fb)
        tb = call(rb, write_b)
        applied = r'report-receipt [^\n]* ino=%d [^\n]*rc=0 ' % ino
        rc3, tc = [], None

        def second_name():
            nonlocal tc
            if race:
                tc = call(rc3, lambda: os.rename(other_mount.path / 'D' / 's', other_mount.path / 'D' / 'G'))
        if base == 'lag':
            lagged.write_text('%d\n' % gy)
            until('Y\'s scan aborting the held rename', lambda: re.search(r'txn-recover [^\n]*-> ABORT',
                  c.log(Y)[marks[Y]:]) or not ta.is_alive(), 30)
            os.rename(gate, held)  # a resent rename() is not held again
            cut_at = resumed_at = time.monotonic()
            release(held)
            until('X logging the refused COMMIT', lambda: re.search(r'decide rc=-7', c.log(X)[marks[X]:]) or
                  not ta.is_alive(), 30)
            lagged.unlink()
            second_name()
        else:
            # The signal waits for Y's refusal of B's size report: the chunk is then stored on all three members, so
            # nothing B still has to do needs X's disk.
            refused = r'report-receipt [^\n]* ino=%d [^\n]*rc=-13 ' % ino
            until('Y refusing B\'s report', lambda: re.search(refused, c.log(Y)[marks[Y]:]) or not tb.is_alive())
            assert tb.is_alive(), 'B ended before Y refused its report: %r' % rb
            os.rename(gate, held)
            if case != 'kill':
                os.kill(c.procs[X].pid, signal.SIGSTOP)
                stopped = c.procs[X].pid
            else:
                c.expect_exit(X)
                c.procs[X].kill()
            cut_at = time.monotonic()
            if base == 'brief':
                count = lambda: len(re.findall(refused, c.log(Y)[marks[Y]:]))
                before = count()
                until('Y applying or refusing B\'s report', lambda: re.search(applied, c.log(Y)[marks[Y]:]) or
                      count() >= before + 4 or not tb.is_alive(), 120)
            else:
                tb.join(timeout=120)
                assert not tb.is_alive(), 'B still in pwrite()/fsync() after 120 s'
            if stopped:
                os.kill(stopped, signal.SIGCONT)
                stopped = None
            release(held)
            resumed_at = time.monotonic()
            second_name()
        tb.join(timeout=120)
        assert not tb.is_alive(), 'B still in pwrite()/fsync() after 120 s'
        ta.join(timeout=120)
        assert not ta.is_alive(), 'A still in rename() after 120 s'
        if tc:
            tc.join(timeout=120)
            assert not tc.is_alive(), 'the third mount still in rename() after 120 s'
        recov, early = [], 0
        for i in (1, 2, 3):
            for line in re.findall(r'txn-recover [^\n]*', c.log(i)[marks[i]:]):
                recov.append('n%d %s' % (i, line))
                m = re.search(r'age=([0-9.]+)s -> ABORT', line)
                early += bool(m and float(m.group(1)) < 5.0)
        # the report's time on Y, from the logs: the first attempt's end less its length, to the applied one's end
        got = re.findall(r'(\S+)Z report-receipt [^\n]* ino=%d [^\n]*rc=(-?\d+) [^\n]*ms=(\d+)' % ino, c.log(Y)[marks[Y]:])
        stamp = lambda t: datetime.datetime.fromisoformat(t).timestamp()
        done = [t for t, code, _ in got if code == '0']
        report = '%.2f s' % (stamp(done[0]) - stamp(got[0][0]) + int(got[0][2]) / 1000) if done else 'never applied'
        back = os.pread(fb, 8192, 0)
        r = Mount(c, 3, 'mntR')  # a mount that has cached nothing
        mounts.append(r)
        names = sorted(p.name for p in (r.path / 'D').iterdir())
        data = (r.path / 'D' / 'F').read_bytes()
        said = a.text()[seen:]
        print('run %2d %s: X group %d, signal %.3f s after the hold, X %s %.3f s after it; report %s; B pwrite() %s, '
              'fsync() %s %.3f s after the signal; A rename() %s %.3f s after it; early %d' %
              (n, case, gx, cut_at - held_at, 'released' if case == 'kill' else 'resumed', resumed_at - cut_at, report,
               'full' if rw else 'failed', rb[0][0], rb[0][1] - cut_at, ra[0][0], ra[0][1] - cut_at, early), flush=True)
        print('        rename() was in the call %.2f s' % (ra[0][1] - called), flush=True)
        print('        D holds %s; D/F reads %r (%d bytes); B descriptor: %d bytes, written range %s' %
              (names, data[:8], len(data), len(back), 'exact' if back[:len(BODY)] == BODY else 'DIFFERS'),
              flush=True)
        if tc:
            print('        third mount rename(D/s, D/G): %s %.3f s after X ran again; D/G reads %r' %
                  (rc3[0][0], rc3[0][1] - resumed_at,
                   (r.path / 'D' / 'G').read_bytes()[:8] if 'G' in names else None), flush=True)
        print('        recoveries: %s' % (recov or 'none'), flush=True)
        served = collections.Counter('n%d rc=%s phase=%s' % ((i,) + m) for i in (1, 2, 3) for m in re.findall(
            r'report-receipt [^\n]* ino=%d [^\n]*how=ran rc=(-?\d+) [^\n]*phase=(\S+)' % ino, c.log(i)[marks[i]:]))
        print('        reports of F by member: %s' % (dict(served) or 'none'), flush=True)
        print('        X: %s' % (re.findall(r'[^\n]*(?:decide rc=-?\d+|inode-rpc-error)[^\n]*',
                                              c.log(X)[marks[X]:]) or 'no refused line'), flush=True)
        print('        mount A: %s' % (re.findall(r'[^\n]*(?:efs_rc=-?\d+|rename)[^\n]*', said)[:6] or 'no line'), flush=True)
        if ra[0][0] != '0' and not (rc3 and rc3[0][0] == '0'):  # what a program that makes the same call once more gets
            rr = []
            start = time.monotonic()
            t = call(rr, lambda: os.rename(a.path / 'D' / 's', a.path / 'D' / 'F'))
            t.join(timeout=120)
            assert not t.is_alive(), 'the second rename() still running after 120 s'
            r2 = Mount(c, 3, 'mntS')
            mounts.append(r2)
            print('        the same rename() again: %s after %.2f s; D holds %s; D/F reads %r' %
                  (rr[0][0], rr[0][1] - start, sorted(p.name for p in (r2.path / 'D').iterdir()),
                   (r2.path / 'D' / 'F').read_bytes()[:8]), flush=True)
        if third and not race:
            r3, start = [], time.monotonic()
            t = call(r3, lambda: os.rename(other_mount.path / 'D' / 's', other_mount.path / 'D' / 'G'))
            t.join(timeout=120)
            assert not t.is_alive(), 'the third mount still in rename() after 120 s'
            r4 = Mount(c, 3, 'mntT')
            mounts.append(r4)
            print('        then a third mount\'s rename(D/s, D/G): %s after %.2f s; D holds %s; D/F reads %r' %
                  (r3[0][0], r3[0][1] - start, sorted(p.name for p in (r4.path / 'D').iterdir()),
                   (r4.path / 'D' / 'F').read_bytes()[:8]), flush=True)
    finally:
        if stopped:
            os.kill(stopped, signal.SIGCONT)
        release(held)
        release(gate)
        if fb >= 0:
            try:
                os.close(fb)
            except OSError as e:
                print('  run %d: close() %s' % (n, errno.errorcode.get(e.errno, e.errno)), flush=True)
        for m in mounts:
            m.close()
        if c:
            c.stop_all()
        if os.environ.get('EFS_K189_KEEP'):
            print('  kept', work, flush=True)
        else:
            shutil.rmtree(work, ignore_errors=True)


bad = 0
for n in range(first, first + runs):
    try:
        one(n)
    except Exception as e:  # a run that did not reach its end: named, and the series goes on
        bad += 1
        print('run %2d %s: NOT FINISHED: %s' % (n, case, str(e)[:1500]), flush=True)
sys.exit(1 if bad else 0)
