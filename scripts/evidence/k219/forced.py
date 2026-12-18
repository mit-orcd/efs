#!/usr/bin/env python3
"""K219: a member stalls between the PREPAREs and the DECIDE of its transaction.

From the root of a built tree (tests/faults/efsd, efs-fuse):
    python3 scripts/evidence/k219/forced.py append|plain [runs] [first] [stop|control|scan|hold]
Each run: a fresh three-member cluster on loopback TCP, member 1 leads both groups, mounts A and B of one file. Only
member 1 gets the park hook, so a member that takes over parks nothing.
  append: four writers have appended to the file, then A reopens it O_APPEND, write()s one record and fsync()s;
          member 1's barrier retirement parks after its PREPAREs (EFS_FAULT_RETIRE_PARK).
  plain:  A pwrite()s 16 MiB and fsync()s; member 1's publication parks after its PREPAREs (EFS_FAULT_TXN_BARRIER).
Parked, then S seconds (0.6 to 2.0 over the runs):
  stop:    mount B pwrite()s 4 KiB, member 1 gets SIGSTOP, B fsync()s, SIGCONT after S and the park ends at once.
  control: as stop with no SIGSTOP and no SIGCONT.
  scan:    no B call. SIGSTOP, SIGCONT after S, and the park ends when member 2 or 3 has logged a recovery ABORT (the
           5 s transaction scan of a new leader) or 13 s after it began (the hooks let go at 15 s).
  hold:    no SIGSTOP and no B call; the park ends when any member has logged a recovery ABORT, or at 13 s.
Nothing is asked of member 1 while it is parked: a leader transfer or a raft-status request waits for the park to end.
A run whose park lasted 5 s or more also meets the 5 s transaction scan: its line says so. Printed per run: what each
fsync() returned and after how long, the bytes read back through a fresh mount, the recoveries the members logged and
member 1's lines for the refused transaction, and mount A's report- and efs_rc lines; after an errno in
append, A appends the record once more and the file is read again.

Strict exit (Codex 500/501). Calls: A write() of 4096 bytes (append) or pwrite() of 16 MiB (plain), fsync(), close();
B pwrite() of 4096 at 32 MiB, fsync(), close(); then a fresh mount reads the file whole. A member that stalls between the
PREPAREs and the DECIDE of a transaction must not change what the callers were told: POSIX (and Linux on xfs) returns the
full count, fsync() 0 and close() 0, and the file holds each acknowledged byte exactly once: append = 32 seed records plus A's
record once = 135,168 bytes (scan and hold; stop and control add B's 4 KiB at 32 MiB: 33,558,528 bytes) with the earlier
131,072 bytes unchanged and A's record x1; plain = A's 16 MiB exact. Every
run is judged and the script exits 1 when any run did not reach its end OR had a bad outcome: an errno on A's or B's
fsync() or on a close(), a short count, a size other than the expected one, A's record absent or present twice,
earlier records changed, B's bytes absent, or (scan and hold) no recovery ABORT logged by any member inside the
park window (the case's premise: NOTRUN counts as a failure here, never a pass). The ABORT is matched by shard and coord
as the member logs them: the park line does not name the transaction id, so the same-transaction correlation is by the
recovery line of a non-parked member after the park began (a transaction id on the park line is owed by the code). The
1 MiB short write needs a reservation injection and is not asked of this driver. The retry that follows an errno in append
is printed as before and never makes the run pass: the errno itself already failed the run.
"""
import collections, errno, os, re, shutil, signal, sys, tempfile, threading, time, traceback
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402

shape = sys.argv[1]
runs = int(sys.argv[2]) if len(sys.argv) > 2 else 10
first = int(sys.argv[3]) if len(sys.argv) > 3 else 1
case = sys.argv[4] if len(sys.argv) > 4 else 'stop'
assert shape in ('append', 'plain') and case in ('stop', 'control', 'scan', 'hold') and fuse_ok()
HOOK = 'EFS_FAULT_RETIRE_PARK' if shape == 'append' else 'EFS_FAULT_TXN_BARRIER'
REC = 4096
BIG = 16 << 20
FAR = 32 << 20


def call(out, fn):
    """fn() on a thread: out gets ('0' or the errno name, seconds)."""
    def body():
        start = time.monotonic()
        try:
            fn()
            out.append(('0', time.monotonic() - start))
        except OSError as e:
            out.append((errno.errorcode.get(e.errno, str(e.errno)), time.monotonic() - start))
        except AssertionError as e:   # a short count is a bad outcome, reported as such
            out.append(('SHORT', time.monotonic() - start))
    t = threading.Thread(target=body, daemon=True)
    t.start()
    return t


def one(n, stop_s):
    work = Path(tempfile.mkdtemp(prefix='efs-k219-', dir=os.environ.get('TMPDIR')))
    park = work / 'park'
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env[HOOK] = str(park)
    c, mounts, stopped = None, [], None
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
        b = Mount(c, 3, 'mntB')
        mounts.append(b)
        name = 'f.dat'
        (a.path / name).write_bytes(b'')
        if shape == 'append':
            def seed(i):  # as tests/test_k148_dead_coordinator.py: four writers leave four lanes' barriers
                fd = os.open(a.path / name, os.O_WRONLY | os.O_APPEND)
                for _ in range(8):
                    assert os.write(fd, bytes([65 + i]) * REC) == REC
                os.fsync(fd)
                os.close(fd)
            seeds = [[] for _ in range(4)]
            for t in [call(seeds[i], lambda i=i: seed(i)) for i in range(4)]:
                t.join(timeout=120)
            assert all(o and o[0][0] == '0' for o in seeds), 'seed writers: %r' % seeds
            head = (a.path / name).read_bytes()
            assert len(head) == 32 * REC, len(head)
        fb = os.open(b.path / name, os.O_RDWR)
        fa = os.open(a.path / name, os.O_WRONLY | (os.O_APPEND if shape == 'append' else 0))
        if shape == 'append':
            body_a = b'a' * REC
            park.write_text('armed\n')
        else:
            body_a = (bytes(range(256)) * 4096) * (BIG >> 20)
            park.write_text('prepare')

        def write_a():
            if shape == 'append':
                assert os.write(fa, body_a) == len(body_a)
            else:
                assert os.pwrite(fa, body_a, 0) == len(body_a)
            os.fsync(fa)
        ra, rb = [], []
        ta = call(ra, write_a)
        ready = Path(str(park) + '.ready')
        end = time.monotonic() + 60
        while not ready.exists():
            assert time.monotonic() < end and ta.is_alive(), 'nothing parked: A ' + repr(ra)
            time.sleep(0.005)
        parked_at = time.monotonic()
        body_b = b'B' * REC
        alone = case in ('scan', 'hold')  # no second call
        marks = {i: len(c.log(i)) for i in (1, 2, 3)}
        seen = len(a.text())
        stop_at = time.monotonic()
        if case in ('stop', 'scan'):
            os.kill(c.procs[1].pid, signal.SIGSTOP)
            stopped = c.procs[1].pid
        def write_b():   # on a thread: on devel B's pwrite waits for the parked publication (this thread must still end the park)
            assert os.pwrite(fb, body_b, FAR) == REC, 'short pwrite'
            os.fsync(fb)
        tb = call(rb, write_b) if not alone else None
        time.sleep(max(0.0, stop_s - (time.monotonic() - stop_at)))  # the forced stall's length, the case's parameter
        if stopped:
            os.kill(stopped, signal.SIGCONT)
            stopped = None
        note = ''
        if alone:
            who = (1, 2, 3)   # scan: the 5 s scan of the parked member's own recovery or of a new leader (devel: member 1 itself, no election)
            note = 'no recovery ABORT seen on member %s' % ' or '.join(map(str, who))
            while time.monotonic() < parked_at + 13:
                if any(re.search(r'txn-recover [^\n]*-> ABORT', c.log(i)[marks[i]:]) for i in who):
                    note = 'recovery ABORT seen %.2f s after the park began' % (time.monotonic() - parked_at)
                    break
                time.sleep(0.01)
        park.unlink()
        parked = time.monotonic() - parked_at
        x = [i for i in (1, 2, 3) if 'K148 fault: retirement parked' in c.log(i)] if shape == 'append' else \
            [i for i in (1, 2, 3) if 'pid=%d ' % c.procs[i].pid in ready.read_text()]
        assert x == [1], 'parked on member %r' % x
        for t, mount in ((ta, 'A'), (tb, 'B')):
            if t:
                t.join(timeout=120)
                assert not t.is_alive(), mount + ' fsync() still running after 120 s'
        problems = []
        for f in (fa, fb):
            try:
                os.close(f)
            except OSError as e:
                problems.append('close() %s' % errno.errorcode.get(e.errno, e.errno))
                print('  run %d: close() %s' % (n, errno.errorcode.get(e.errno, e.errno)), flush=True)
        r = Mount(c, 3, 'mntR')  # a mount that has cached nothing
        mounts.append(r)
        data = (r.path / name).read_bytes()
        if shape == 'append':
            a_back = 'A record x%d, earlier records %s' % (
                data.count(body_a), 'exact' if data[:len(head)] == head else 'DIFFER')
        else:
            a_back = 'A bytes exact' if data[:BIG] == body_a else 'A bytes differ'
        b_back = 'B not written' if alone else \
            'B bytes exact' if data[FAR:FAR + REC] == body_b else 'B bytes absent'
        recov = []
        for i in (1, 2, 3):
            recov += ['n%d %s' % (i, m) for m in re.findall(
                r'txn-recover shard=\d+ coord=\d+ parts=\d+ age=[0-9.]+s -> \w+(?: \(resolved\))? pin_only=\d',
                c.log(i)[marks[i]:])]
        mine = c.log(1)[marks[1]:]
        why = re.findall(r'report resolve ino=\d+ rc=-?\d+ why=\S+', mine)
        fail = re.findall(r'txn-commit coord=\d+ parts=\d+ decide rc=-?\d+', mine)
        second = 'not issued' if tb is None else '%s after %.2f s' % (rb[0][0], rb[0][1])
        print('run %2d %s %.2f s, parked %.2f s%s: A fsync() %s after %.2f s; B fsync() %s; size %d, %s, %s' %
              (n, case, stop_s, parked, ' (5 s scan too)' if parked >= 5 else '', ra[0][0], ra[0][1],
               second, len(data), a_back, b_back), flush=True)
        if note:
            print('        %s' % note, flush=True)
        if ra[0][0] != '0':
            problems.append('A fsync() returned %s' % ra[0][0])
        if tb is not None and rb[0][0] != '0':
            problems.append('B fsync() returned %s' % rb[0][0])
        if shape == 'append':
            want_len = 33 * REC if alone else FAR + REC   # B's pwrite at 32 MiB extends the file in stop and control
            if len(data) != want_len or data.count(body_a) != 1 or data[:33 * REC] != head + body_a:
                problems.append('file %d bytes (want %d), A record x%d (want 1), first 33 records %s' % (
                    len(data), want_len, data.count(body_a), 'exact' if data[:33 * REC] == head + body_a else 'DIFFER'))
        elif data[:BIG] != body_a:
            problems.append('A bytes differ')
        if not alone and data[FAR:FAR + REC] != body_b:
            problems.append('B bytes absent')
        if alone and not note.startswith('recovery ABORT seen'):
            problems.append('premise not produced: ' + note)
        print('        recoveries logged: %s' % (recov or 'none'), flush=True)
        print('        member 1: %s' % ((why + fail) or 'no refused report line'), flush=True)
        said = a.text()[seen:]
        print('        mount A: %s; %s' % (dict(collections.Counter(re.findall(r'\breport-[a-z-]+', said))) or 'no report- line',
              re.findall(r'[^\n]*efs_rc=-?\d+[^\n]*', said) or 'no efs_rc line'), flush=True)
        if shape == 'append' and ra[0][0] != '0':  # what a program that writes its record again after the errno gets
            rr = []

            def again():
                fd = os.open(a.path / name, os.O_WRONLY | os.O_APPEND)
                assert os.write(fd, body_a) == len(body_a)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            t = call(rr, again)
            t.join(timeout=120)
            assert not t.is_alive(), 'the second write()+fsync() still running after 120 s'
            s = Mount(c, 3, 'mntS')
            mounts.append(s)
            data = (s.path / name).read_bytes()
            print('        A writes the record again: %s; size %d, A record x%d' %
                  (rr[0][0], len(data), data.count(body_a)), flush=True)
        if problems:
            raise AssertionError('BAD OUTCOME: ' + '; '.join(problems))
    finally:
        if stopped:
            os.kill(stopped, signal.SIGCONT)
        park.unlink(missing_ok=True)
        for m in mounts:
            m.close()
        if c:
            c.stop_all()
        if os.environ.get('EFS_K219_KEEP'):
            print('  kept', work, flush=True)
        else:
            shutil.rmtree(work, ignore_errors=True)


bad = 0
for n in range(first, first + runs):
    try:
        one(n, 0.6 + 1.4 * ((n - 1) % 10) / 9)
    except Exception as e:  # the run did not reach its end: say so and go on
        bad += 1
        print('run %2d NOT COMPLETED: %s' % (n, str(e)[:600]), flush=True)
        traceback.print_exc(limit=-3)
print('%s %s: %d of %d runs reached their end' % (shape, case, runs - bad, runs))
sys.exit(1 if bad else 0)
