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
Usage (tree built with `make all`): scripts/evidence/k185/gate_ports.py scripts/evidence/k225/older_range.py [N]
One line per run with the monotonic ms of each return, then a total per case."""
import os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount, root

k33_daemons.EFSD, k33_daemons.FUSE = root / 'efsd', root / 'efs-fuse'
CS, SMALL, AT = 128 * 1024, 4096, 8192
N = int(sys.argv[1]) if len(sys.argv) > 1 else 20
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


def one(a, b, case, i):
    name = f'{case}{i}'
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
    print(f'RUN {case} {i} A={ra} B={rb} ' + ' '.join(f'{k}={v}' for k, v in ev), flush=True)
    return ra, rb, ev


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    a, b = Mount(c, 1, 'mnta'), Mount(c, 2, 'mntb')
    for case in ('before', 'after', 'window', 'chunks', 'partial'):
        res = [one(a, b, case, i) for i in range(2 if case == 'window' else N)]
        if case == 'window':
            print('TOTAL window: see the RUN lines (B.sees.D is the monotonic ms B first read A\'s bytes, no fsync() by A)', flush=True)
        elif case in ('chunks', 'partial'):
            seen = sorted({(r[0], r[1]) for r in res})
            print(f'TOTAL {case}: regions read (A mount, B mount) over {N} runs: {seen}', flush=True)
        else:
            want = 'E' if case == 'before' else 'D'
            lost = sum(1 for r in res if r[0] != want or r[1] != want)
            print(f'TOTAL {case}: {N - lost} of {N} read {want} on both mounts, {lost} did not', flush=True)
finally:
    c.stop_all()
    if sys.exc_info()[0] is None:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
