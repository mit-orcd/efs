#!/usr/bin/env python3
"""K225: does an older, unflushed range of one mount go over a newer whole write of another? No lost answer, no hold.

Three members, two mounts (release daemons), one 128 KiB chunk, file per run.
  before  A stores the chunk whole (fsync). A pwrite()s 4 KiB at 8192, no fsync. B reads the chunk, pwrite()s the whole
          chunk E, fsync() 0. A then fsync()s. Both mounts read: A's bytes or E's at 8192? (A's write returned first: E is
          the later write, so E must stay.)
  after   the same, but A writes its 4 KiB only after B's fsync() returned: A's bytes are the later write and must win.
  window  (the read cell) A pwrite()s 4 KiB, no fsync, and B only reads the file, polling: milliseconds until B reads A's
          bytes (0 to 100 s: "not in 100 s" means B read the old bytes the whole time).
  chunks  A's 4 KiB range is in chunk 1 and B's whole write in chunk 0 of the same two-chunk file (no overlap): both stay?
  partial both mounts write partial, overlapping ranges, neither whole: A writes [8192,12288), then B writes
          [10240,14336) and fsync()s, then A fsync()s. Who owns [8192,10240), [10240,12288) (the overlap), [12288,14336)?
Usage (tree built with `make all`): scripts/evidence/k185/gate_ports.py scripts/evidence/k225/older_range.py
    [N=20] [WINDOW_RUNS=2] [LEADERS=any|together|split]
Mount A is on logical member 1, mount B on member 2. together: both metadata leaders (groups 0 and 2) on member 1;
split: group 0 on member 1, group 2 on member 2; any: where the elections put them.
One line per run with the leaders, the monotonic ms of each return and the verdict (the whole file, read on both
mounts, against what POSIX requires), then wrong/total per case. Exit 1 if any run is wrong."""
import os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount, root

k33_daemons.EFSD, k33_daemons.FUSE = root / 'efsd', root / 'efs-fuse'
CS, SMALL, AT = 128 * 1024, 4096, 8192
N = int(sys.argv[1]) if len(sys.argv) > 1 else 20
WINDOW_RUNS = int(sys.argv[2]) if len(sys.argv) > 2 else 2
LEADERS = sys.argv[3] if len(sys.argv) > 3 else 'any'
assert LEADERS in ('any', 'together', 'split'), LEADERS
work = Path(tempfile.mkdtemp(prefix='efs-k225-older-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k225o', [1, 2, 3], env)
t0 = time.monotonic()


def ms():
    return round((time.monotonic() - t0) * 1000, 1)


def at(path):
    return (path.read_bytes()[AT:AT + SMALL][:1] or b'?').decode()


def regions(path, case):
    v = path.read_bytes()
    pick = ((0, 1), (CS + AT, CS + AT + SMALL)) if case == 'chunks' else ((AT, AT + 2048), (AT + 2048, AT + SMALL), (AT + SMALL, AT + SMALL + 2048))
    return ''.join((v[x:y][:1] or b'?').decode() for x, y in pick)


def leaders():
    """'g0=member g2=member' by logical member number, as raft-status has it now."""
    logical = {c.node_id(i): i for i in c.ports}
    led = c.leader_placement(1)
    return 'g0=m%d g2=m%d' % (logical[led[0]], logical[led[2]])


def expected(case):
    """The file POSIX requires: every write() applied in the order the calls returned."""
    v = bytearray(b'A' * CS)
    if case == 'before':
        v[:] = b'E' * CS
    elif case == 'after':
        v[:] = b'E' * CS
        v[AT:AT + SMALL] = b'D' * SMALL
    elif case == 'chunks':
        v = bytearray(b'E' * CS + b'A' * CS)
        v[CS + AT:CS + AT + SMALL] = b'D' * SMALL
    else:  # window, partial
        v[AT:AT + SMALL] = b'D' * SMALL
        if case == 'partial':
            v[AT + 2048:AT + 2048 + SMALL] = b'E' * SMALL
    return bytes(v)


def one(a, b, case, i):
    name = f'{case}{i}'
    led = leaders()
    fa = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
    assert os.pwrite(fa, b'A' * CS, 0) == CS
    os.fsync(fa)
    ev = []
    fb = os.open(b.path / name, os.O_RDWR)
    if case == 'before':
        assert os.pwrite(fa, b'D' * SMALL, AT) == SMALL
        ev.append(('A.pwrite.ret', ms()))
        assert len(os.pread(fb, CS, 0)) == CS
        ev.append(('B.read.ret', ms()))
        ev.append(('B.pwrite.start', ms()))
        assert os.pwrite(fb, b'E' * CS, 0) == CS
        ev.append(('B.pwrite.ret', ms()))
        os.fsync(fb)
        ev.append(('B.fsync.ret', ms()))
        os.fsync(fa)
        ev.append(('A.fsync.ret', ms()))
    elif case == 'after':
        assert len(os.pread(fb, CS, 0)) == CS
        assert os.pwrite(fb, b'E' * CS, 0) == CS
        os.fsync(fb)
        ev.append(('B.fsync.ret', ms()))
        assert os.pwrite(fa, b'D' * SMALL, AT) == SMALL
        ev.append(('A.pwrite.ret', ms()))
        os.fsync(fa)
        ev.append(('A.fsync.ret', ms()))
    elif case == 'chunks':
        assert os.pwrite(fa, b'A' * CS, CS) == CS
        os.fsync(fa)
        assert os.pwrite(fa, b'D' * SMALL, CS + AT) == SMALL
        ev.append(('A.pwrite.ret', ms()))
        assert len(os.pread(fb, CS, 0)) == CS
        assert os.pwrite(fb, b'E' * CS, 0) == CS
        os.fsync(fb)
        ev.append(('B.fsync.ret', ms()))
        os.fsync(fa)
        ev.append(('A.fsync.ret', ms()))
    elif case == 'partial':
        assert os.pwrite(fa, b'D' * SMALL, AT) == SMALL
        ev.append(('A.pwrite.ret', ms()))
        assert len(os.pread(fb, CS, 0)) == CS
        assert os.pwrite(fb, b'E' * SMALL, AT + 2048) == SMALL
        os.fsync(fb)
        ev.append(('B.fsync.ret', ms()))
        os.fsync(fa)
        ev.append(('A.fsync.ret', ms()))
    else:  # window
        assert os.pwrite(fa, b'D' * SMALL, AT) == SMALL
        w0 = time.monotonic()
        ev.append(('A.pwrite.ret', ms()))
        while at(b.path / name) != 'D':
            if time.monotonic() - w0 > 100:
                ev.append(('B.sees.D', 'not in 100 s'))
                break
            time.sleep(0.001)
        else:
            ev.append(('B.sees.D', ms()))
    os.close(fa), os.close(fb)
    time.sleep(0.3)  # no later flush may be pending when both mounts are read
    if case in ('chunks', 'partial'):
        ra, rb = regions(a.path / name, case), regions(b.path / name, case)
    else:
        ra, rb = at(a.path / name), at(b.path / name)
    want = expected(case)
    wrong = (a.path / name).read_bytes() != want or (b.path / name).read_bytes() != want
    wrong = wrong or ('B.sees.D', 'not in 100 s') in ev
    verdict = 'WRONG' if wrong else 'ok'
    times = ' '.join(f'{k}={v}' for k, v in ev)
    print(f'RUN {case} {i} {verdict} A={ra} B={rb} leaders[{led}] mountA=m1 mountB=m2 {times}', flush=True)
    return wrong, led


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    if LEADERS != 'any':
        k33_daemons.place_leaders(c, 1, groups=(0,))
        k33_daemons.place_leaders(c, 2 if LEADERS == 'split' else 1, groups=(2,))
    a, b = Mount(c, 1, 'mnta'), Mount(c, 2, 'mntb')
    bad = 0
    for case in ('before', 'after', 'window', 'chunks', 'partial'):
        res = [one(a, b, case, i) for i in range(WINDOW_RUNS if case == 'window' else N)]
        lost = sum(wrong for wrong, _ in res)
        bad += lost
        seen = ', '.join(sorted({led for _, led in res}))
        print(f'TOTAL {case} mode={LEADERS}: {lost} wrong of {len(res)}; leaders seen: {seen}', flush=True)
    print(f'RESULT mode={LEADERS}: {"FAIL" if bad else "PASS"} ({bad} wrong runs)', flush=True)
finally:
    c.stop_all()
    if sys.exc_info()[0] is None:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
sys.exit(1 if bad else 0)
