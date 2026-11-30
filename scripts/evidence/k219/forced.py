#!/usr/bin/env python3
"""K219: a member stalls between the PREPAREs and the DECIDE of its transaction while another mount's report waits.

From the root of a built tree (tests/faults/efsd, efs-fuse):  python3 scripts/evidence/k219/forced.py append|plain [runs] [first]
Each run: a fresh three-member cluster on loopback TCP, member 1 leads both groups, mounts A and B of one file.
  append: A reopens an O_APPEND file, write()s one record and fsync()s; member 1's barrier retirement parks after its
          PREPAREs (EFS_FAULT_RETIRE_PARK).
  plain:  A pwrite()s 16 MiB and fsync()s; member 1's publication parks after its PREPAREs (EFS_FAULT_TXN_BARRIER).
Parked: both groups' leadership moves to member 2 (member 1 alive, so mount B learns it), B pwrite()s 4 KiB, member 1
gets SIGSTOP, B fsync()s (its report goes to member 2), after S seconds (0.6 to 2.0 over the runs) SIGCONT and the
park is released. Printed per run: what each fsync() returned and after how long, the bytes read back, the recoveries
member 2 logged, and member 1's line for the refused report. Exit 0 when every run reached its end; an errno is a
result, not a failure of the script.
"""
import errno, os, re, shutil, signal, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402

shape = sys.argv[1]
runs = int(sys.argv[2]) if len(sys.argv) > 2 else 10
first = int(sys.argv[3]) if len(sys.argv) > 3 else 1
assert shape in ('append', 'plain') and fuse_ok()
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
    t = threading.Thread(target=body, daemon=True)
    t.start()
    return t


def one(n, stop_s):
    work = Path(tempfile.mkdtemp(prefix='efs-k219-', dir=os.environ.get('TMPDIR')))
    park = work / 'park'
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_FAULT_RETIRE_PARK' if shape == 'append' else 'EFS_FAULT_TXN_BARRIER'] = str(park)
    c, mounts, stopped = None, [], None
    try:
        c = Cluster(work, 'c', [1, 2, 3], env)
        c.start(1)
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
            fd = os.open(a.path / name, os.O_WRONLY | os.O_APPEND)
            for i in range(8):
                os.write(fd, bytes([65 + i]) * REC)
            os.fsync(fd)
            os.close(fd)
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
        if shape == 'append':
            x = [i for i in (1, 2, 3) if 'K148 fault: retirement parked' in c.log(i)]
        else:
            pid = int(re.search(r'pid=(\d+)', ready.read_text())[1])
            x = [i for i in (1, 2, 3) if c.procs[i].pid == pid]
        assert x == [1], 'parked on member %r' % x
        place_leaders(c, 2)
        warm = os.open(b.path / 'warm.dat', os.O_WRONLY | os.O_CREAT, 0o600)  # B learns the new leaders
        os.write(warm, b'w' * REC)
        os.fsync(warm)
        os.close(warm)
        body_b = b'B' * REC
        assert os.pwrite(fb, body_b, FAR) == REC
        marks = {i: len(c.log(i)) for i in (1, 2, 3)}
        os.kill(c.procs[1].pid, signal.SIGSTOP)
        stopped = c.procs[1].pid
        tb = call(rb, lambda: os.fsync(fb))
        time.sleep(stop_s)  # the forced stall's length, the case's parameter
        os.kill(stopped, signal.SIGCONT)
        stopped = None
        park.unlink()
        for t, who in ((ta, 'A'), (tb, 'B')):
            t.join(timeout=120)
            assert not t.is_alive(), who + ' fsync() still running after 120 s'
        for f in (fa, fb):
            try:
                os.close(f)
            except OSError as e:
                print('  run %d: close() %s' % (n, errno.errorcode.get(e.errno, e.errno)), flush=True)
        r = Mount(c, 3, 'mntR')  # a mount that has cached nothing
        mounts.append(r)
        data = (r.path / name).read_bytes()
        if shape == 'append':
            head = b''.join(bytes([65 + i]) * REC for i in range(8))
            a_back = 'A record once' if data[:len(head)] == head and data.count(body_a) == 1 else \
                'A record x%d, head %s' % (data.count(body_a) // 1, data[:len(head)] == head)
        else:
            a_back = 'A bytes exact' if data[:BIG] == body_a else 'A bytes differ'
        b_back = 'B bytes exact' if data[FAR:FAR + REC] == body_b else 'B bytes absent'
        recov = []
        for i in (1, 2, 3):
            recov += ['n%d %s' % (i, m) for m in re.findall(
                r'txn-recover shard=\d+ coord=\d+ parts=\d+ age=[0-9.]+s -> \w+(?: \(resolved\))? pin_only=\d',
                c.log(i)[marks[i]:])]
        why = re.findall(r'report resolve ino=\d+ rc=-?\d+ why=\S+', c.log(1)[marks[1]:])
        fail = re.findall(r'txn-commit coord=\d+ parts=\d+ decide rc=-?\d+', c.log(1)[marks[1]:])
        print('run %2d stop %.2f s: A fsync() %s after %.2f s; B fsync() %s after %.2f s; size %d, %s, %s' %
              (n, stop_s, ra[0][0], ra[0][1], rb[0][0], rb[0][1], len(data), a_back, b_back), flush=True)
        print('        recoveries logged: %s' % (recov or 'none'), flush=True)
        print('        member 1: %s' % ((why + fail) or 'no refused report line'), flush=True)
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
print('%s: %d of %d runs reached their end' % (shape, runs - bad, runs))
sys.exit(1 if bad else 0)
