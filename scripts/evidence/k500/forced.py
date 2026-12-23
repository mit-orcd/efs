#!/usr/bin/env python3
"""K500 forced two-mount arm (hooks, not natural behaviour): a whole object's record built after a second flush of the
same part moved the entry's base to another mount's row.

Both mounts hold the file open for write, so every write() is stored and reported before it returns.
A: pwrite X at 0, then at 4096, with its REPORTs deferred (scratch hook). The second write's flush has fetched row R0
and is held before its upload.
B: pwrite Y over the whole 128 KiB part: row RB.
A: the held flush goes on: object O1, built on R0, holds both ranges and is uploaded after RB; it stays unreported.
A: pwrite X at 12288: the flush fetches RB, the entry's base moves to RB, and it holds before its PUT.
   Before the hold the flushing thread sends a REPORT of O1 (scratch hook of forced_print.py).
C reads. Then the held flush is failed (so A's next object is not built from the RB it fetched), A fsync()s, C reads.
usage: forced.py [chain]   (tree built with make EFS_FAULTS=1 all tests/faults/efsd, after forced_print.py)"""
import os, re, sys, tempfile, threading, time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402

X, Y = b'\xa1' * 512, b'\xb1' * 512
AT_X, AT_Y, X2, PART = (0, 4096), (512, 8192, 65536), 12288, 128 * 1024


def say(text):
    print(f'{time.strftime("%H:%M:%S")} {text}', flush=True)


def call_thread(call, result):
    def run():
        try:
            call()
            result.append(0)
        except OSError as e:
            result.append(e.errno)
    t = threading.Thread(target=run)
    t.start()
    return t


def arm(work, hold, phase):
    fifo = work / f'{phase}-{len(list(work.glob("*.fifo")))}.fifo'
    os.mkfifo(fifo)
    hold.write_text(f'{phase} 0 {fifo}\n')
    return fifo


def held(fifo, mount):
    end = time.time() + 20
    while not Path(f'{fifo}.ready').exists():
        if time.time() > end:
            print('\n'.join(x[:200] for x in mount.logp.read_text(errors='replace').splitlines()[-12:]))
            raise SystemExit(f'NOTRUN: nothing reached the hold {fifo.name}')
        time.sleep(0.02)


def release(fifo, byte):
    fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
    os.write(fd, byte)
    os.close(fd)


def read_y(reader, label):
    fd = os.open(reader.path / 'f', os.O_RDONLY)
    data = os.pread(fd, PART, 0)
    os.close(fd)
    found = ['present' if data[o:o + 512] == Y else 'LOST(%s)' % data[o:o + 1].hex() for o in AT_Y]
    say(f'{label}: B bytes at 512 {found[0]}, at 8192 {found[1]}, at 65536 {found[2]}; A bytes at 0 {"present" if data[:512] == X else "absent"}, '
        f'at 4096 {"present" if data[4096:4608] == X else "absent"}')


work = Path(tempfile.mkdtemp(prefix='efs-k500f-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
hold = work / 'u1-hold'
c = k.Cluster(work, 'c', [1, 2, 3], env)
try:
    c.start(1, join=None)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    a = k.Mount(c, 2, 'a', env=dict(env, EFS_FAULT_BG_REPORT_HOLD='1', EFS_FAULT_U1_HOLD=str(hold)))
    b = k.Mount(c, 3, 'b')
    r = k.Mount(c, 1, 'r')
    with open(a.path / 'f', 'wb') as f:
        f.write(bytes(128 * 1024))
        f.flush()
        os.fsync(f.fileno())
    fb = os.open(b.path / 'f', os.O_WRONLY)  # both mounts hold the file open from here on: no write delegation
    fa = os.open(a.path / 'f', os.O_WRONLY)
    Path(f'{hold}.defer').touch()  # forced_print.py: A sends no REPORT from here on, but the triggered one
    say(f'A pwrite at {AT_X[0]}: {os.pwrite(fa, X, AT_X[0])}')
    if sys.argv[1:] == ['chain']:  # one mount's own chain: B writes nothing
        os.pwrite(fa, X, AT_X[1])  # two ranges: O1 is a whole object, not a span
        Path(f'{hold}.report').touch()  # O1's REPORT goes after the next flush took its base, before its PUT
        got = []
        fifo = arm(work, hold, 'detached')
        t = call_thread(lambda: os.pwrite(fa, X, X2), got)
        held(fifo, a)
        Path(f'{hold}.defer').unlink()
        release(fifo, b'K')
        t.join(60)
        os.fsync(fa)
        fd = os.open(r.path / 'f', os.O_RDONLY)
        data = os.pread(fd, PART, 0)
        os.close(fd)
        third = data[X2:X2 + 512] == X
        log = a.logp.read_text(errors='replace')
        say(f'CHAIN A pwrite at {X2}: third {"present" if third else "LOST"}, errno={got}, fsync 0; report-stale lines {log.count("report-stale:")}; bytes at 0 '
            f'{"present" if data[:512] == X else "LOST"}, at 4096 {"present" if data[4096:4608] == X else "LOST"}')
        for line in log.splitlines():
            if 'k500 ' in line:
                print('  A:', line[:200])
        os.close(fa)
        os.close(fb)
        raise SystemExit(0)
    # O1 is built on R0, and its upload is admitted only after B's row: an object admitted before that row's image is
    # refused by the server whatever base its record carries (publish.c late_image()).
    early = []
    fifo = arm(work, hold, 'detached')
    t = call_thread(lambda: os.pwrite(fa, X, AT_X[1]), early)
    held(fifo, a)
    say(f'B pwrite of the part: {os.pwrite(fb, Y[:1] * PART, 0)}, fsync: {os.fsync(fb) or 0}')
    release(fifo, b'K')
    t.join(60)
    say(f'A pwrite at {AT_X[1]} (fetched R0, uploaded after B): errno={early}')
    second = []
    Path(f'{hold}.report').touch()  # forced_print.py: the flush sends the REPORT of O1 after it moved the base
    fifo = arm(work, hold, 'detached')
    t = call_thread(lambda: os.pwrite(fa, X, X2), second)
    held(fifo, a)
    Path(f'{hold}.defer').unlink()
    say(f'REPORT sent from the held flush; A pwrite at {X2} still held={t.is_alive()}')
    read_y(r, 'after the REPORT of O1')
    release(fifo, b'L')
    t.join(60)
    say(f'A pwrite at {X2}: errno={second}')
    third = []
    call_thread(lambda: os.fsync(fa), third).join(60)
    say(f'A fsync errno={third}')
    os.close(fa)
    os.close(fb)
    read_y(r, 'at the end')
    for line in a.logp.read_text(errors='replace').splitlines():
        if re.search(r'k500 |u1-held|u1-released|report-stale|dcache-flush-fail', line):
            print('  A:', line[:200])
finally:
    try:
        c.stop_all()
    except AssertionError as e:
        say(f'stop_all: {str(e)[:160]}')
