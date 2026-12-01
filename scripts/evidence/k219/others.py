#!/usr/bin/env python3
"""K219: the other transactions that decide after their PREPAREs, each held past the 5 s transaction scan.

From the root of a built tree (tests/faults/efsd, efs-fuse):
    python3 scripts/evidence/k219/others.py truncate|unlink|reserve|batch|lane [runs] [first]
Each run: a fresh three-member cluster on loopback TCP, member 1 leads both groups and alone has the hold hook (a FIFO,
armed after the setup). The call under test runs on mount A:
  truncate  ftruncate() of a 16 MiB file to 4,096 bytes; held after its marks, before the TRUNCATE entry.
  unlink    unlink() of a 16 MiB file; held after its marks, before the UNLINK entry.
  reserve   write() of 4,096 bytes on an O_APPEND descriptor after four writers' appends, then fsync(); held after the
            reservation's PREPAREs, before its DECIDE.
  batch     the same call; held before the DECIDE of a batched append transaction (a pruning step).
  lane      pwrite() of 4,096 bytes at 8 MiB of a 4,096-byte file, then fsync(); held after the new lane's bootstrap
            PREPAREs, before its DECIDE.
The hold ends when a member has logged a recovery ABORT, or after 13 s. Printed per run: whether the hold was reached,
each call's errno and time, what a fresh mount then reads, the recoveries, member 1's refusal lines and mount A's error
lines; after an errno the program makes the same calls once more and the file is read again. Exit 0 when every run
reached its end; an errno is a result, not a failure of the script.
"""
import collections, errno, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402

kind = sys.argv[1]
runs = int(sys.argv[2]) if len(sys.argv) > 2 else 10
first = int(sys.argv[3]) if len(sys.argv) > 3 else 1
HOOK = {'truncate': 'EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE', 'unlink': 'EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE',
        'reserve': 'EFS_FAULT_RESERVE_HOLD_DECIDE_FILE', 'batch': 'EFS_FAULT_BATCH_HOLD_DECIDE_FILE',
        'lane': 'EFS_FAULT_LANE_HOLD_DECIDE_FILE'}[kind]
assert fuse_ok()
REC = 4096
BIG = 16 << 20
FAR = 8 << 20
APPEND = kind in ('reserve', 'batch')


def one(n):
    work = Path(tempfile.mkdtemp(prefix='efs-k219o-', dir=os.environ.get('TMPDIR')))
    gate = work / 'gate'
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env[HOOK] = str(gate)
    c, mounts, held_fd = None, [], None
    try:
        c = Cluster(work, 'c', [1, 2, 3], env)
        c.start(1)
        del c.env[HOOK]
        c.start(2, join=1)
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        place_leaders(c, 1)
        a = Mount(c, 2, 'mntA')
        mounts.append(a)
        path = a.path / 'f.dat'
        body = (bytes(range(256)) * 4096) * (BIG >> 20)
        rec = b'a' * REC
        head = b''
        if kind in ('truncate', 'unlink'):
            with open(path, 'wb') as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
        elif APPEND:
            path.write_bytes(b'')

            def seed(i):  # as tests/test_k148_dead_coordinator.py
                fd = os.open(path, os.O_WRONLY | os.O_APPEND)
                for _ in range(8):
                    assert os.write(fd, bytes([65 + i]) * REC) == REC
                os.fsync(fd)
                os.close(fd)
            seeds = [threading.Thread(target=seed, args=(i,), daemon=True) for i in range(4)]
            [t.start() for t in seeds]
            [t.join(timeout=120) for t in seeds]
            head = path.read_bytes()
            assert len(head) == 32 * REC, 'seed writers: size %d' % len(head)
        else:
            path.write_bytes(rec)
        fd = None
        if kind != 'unlink':
            fd = os.open(path, os.O_WRONLY | (os.O_APPEND if APPEND else 0))

        def wr():
            assert (os.write(fd, rec) if APPEND else os.pwrite(fd, rec, FAR)) == REC
        calls = {'truncate': [('ftruncate()', lambda: os.ftruncate(fd, REC))],
                 'unlink': [('unlink()', lambda: os.unlink(path))]}.get(
                     kind, [('write()', wr), ('fsync()', lambda: os.fsync(fd))])

        def attempt():
            """The calls in order up to the first errno, on a thread: out gets (name, '0' or errno, seconds)."""
            out = []

            def body_():
                for name, fn in calls:
                    start = time.monotonic()
                    try:
                        fn()
                        out.append((name, '0', time.monotonic() - start))
                    except OSError as e:
                        out.append((name, errno.errorcode.get(e.errno, str(e.errno)), time.monotonic() - start))
                        return
            t = threading.Thread(target=body_, daemon=True)
            t.start()
            return t, out

        def stored(mount):
            r = Mount(c, 3, mount)  # a mount that has cached nothing
            mounts.append(r)
            p = r.path / 'f.dat'
            if not p.exists():
                return 'no such file'
            data = p.read_bytes()
            if kind == 'truncate':
                what = 'the first 4096 exact' if data[:REC] == body[:REC] else 'the first 4096 DIFFER'
            elif kind == 'unlink':
                what = 'bytes exact' if data == body else 'bytes DIFFER'
            elif APPEND:
                what = 'new record x%d, earlier records %s' % (data.count(rec),
                                                              'exact' if data[:len(head)] == head else 'DIFFER')
            else:
                what = 'first record %s, record at 8 MiB %s' % (
                    'exact' if data[:REC] == rec else 'DIFFERS',
                    'exact' if data[FAR:FAR + REC] == rec else 'absent')
            return 'size %d, %s' % (len(data), what)

        def said(out):
            return ', '.join('%s %s after %.2f s' % o for o in out)

        marks = {i: len(c.log(i)) for i in (1, 2, 3)}
        seen = len(a.text())
        os.mkfifo(gate)
        held_fd = os.open(gate, os.O_RDWR)
        t, out = attempt()
        end = time.monotonic() + 30
        while HOOK + ' held' not in c.log(1)[marks[1]:] and t.is_alive() and time.monotonic() < end:
            time.sleep(0.005)
        reached = HOOK + ' held' in c.log(1)[marks[1]:]
        note = 'hold NOT reached'
        if reached:
            began = time.monotonic()
            note = 'held, no recovery ABORT seen'
            while time.monotonic() < began + 13:
                if any(re.search(r'txn-recover [^\n]*-> ABORT', c.log(i)[marks[i]:]) for i in (1, 2, 3)):
                    note = 'held, recovery ABORT seen'
                    break
                time.sleep(0.01)
            if not t.is_alive():
                note += ', the calls had returned while held'
            note += ', released after %.2f s' % (time.monotonic() - began)
        os.unlink(gate)  # a later pass must not hold again
        os.write(held_fd, b'x' * 64)
        t.join(timeout=120)
        assert not t.is_alive(), 'calls still running after 120 s: ' + said(out)
        errs = [o for o in out if o[1] != '0']
        print('run %2d %s: %s; %s; stored: %s' % (n, kind, note, said(out), stored('mntR')), flush=True)
        recov = []
        for i in (1, 2, 3):
            recov += ['n%d %s' % (i, m) for m in re.findall(
                r'txn-recover shard=\d+ coord=\d+ parts=\d+ age=[0-9.]+s -> \w+(?: \(resolved\))? pin_only=\d',
                c.log(i)[marks[i]:])]
        mine = re.findall(r'(?:report resolve ino=\d+ rc=-?\d+ why=\S+|txn-commit coord=\d+ parts=\d+ decide rc=-?\d+|'
                          r'truncate not applied ino=\d+ rc=-?\d+|truncate refused[^\n]*|unlink[^\n]*rc=-?\d+[^\n]*|'
                          r'append[a-z-]*[^\n]*rc=-?\d+[^\n]*)', c.log(1)[marks[1]:])
        log = a.text()[seen:]
        print('        recoveries logged: %s' % (recov or 'none'), flush=True)
        print('        member 1: %s' % (mine[:6] or 'no refusal line'), flush=True)
        print('        mount A: %s; %s' % (dict(collections.Counter(re.findall(r'\breport-[a-z-]+', log))) or
                                           'no report- line',
                                           re.findall(r'[^\n]*efs_rc=-?\d+[^\n]*', log) or 'no efs_rc line'), flush=True)
        if errs:
            t, again = attempt()
            t.join(timeout=120)
            assert not t.is_alive(), 'the second attempt still running after 120 s'
            print('        the same calls again: %s; stored: %s' % (said(again), stored('mntS')), flush=True)
        if fd is not None:
            try:
                os.close(fd)
            except OSError as e:
                print('        close() %s' % errno.errorcode.get(e.errno, e.errno), flush=True)
    finally:
        if held_fd is not None:
            gate.unlink(missing_ok=True)
            os.write(held_fd, b'x' * 64)
        for m in mounts:
            m.close()
        if c:
            c.stop_all()
        if held_fd is not None:
            os.close(held_fd)
        if os.environ.get('EFS_K219_KEEP'):
            print('  kept', work, flush=True)
        else:
            shutil.rmtree(work, ignore_errors=True)


bad = 0
for n in range(first, first + runs):
    try:
        one(n)
    except Exception as e:  # the run did not reach its end: say so and go on
        bad += 1
        print('run %2d NOT COMPLETED: %s' % (n, str(e)[:600]), flush=True)
print('%s: %d of %d runs reached their end' % (kind, runs - bad, runs))
sys.exit(1 if bad else 0)
