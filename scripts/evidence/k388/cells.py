#!/usr/bin/env python3
# K388 B1: another mount's ftruncate() and overwrite of the same range inside the file, while A's pwrite() is held
# between its two requests. Needs hold.py (and proto.py, proto2.py with K388_TURN=1 for the turn arm). "xfs DIR"
# runs the same two pairs as races on a local file system, 300 rounds, unforced.
import os, sys, shutil, threading, time
from pathlib import Path
MIB = 1 << 20
if sys.argv[1:2] == ['xfs']:
    p = Path(sys.argv[2]) / 'k388race'
    mixed = odd = 0
    for i in range(300):
        for other in ('overwrite', 'truncate'):
            p.write_bytes(b'x' * (2 * MIB))
            a, b = os.open(p, os.O_WRONLY), os.open(p, os.O_WRONLY)
            ths = [threading.Thread(target=os.pwrite, args=(a, b'a' * (2 * MIB), 0)),
                   threading.Thread(target=os.pwrite, args=(b, b'c' * (2 * MIB), 0)) if other == 'overwrite'
                   else threading.Thread(target=os.ftruncate, args=(b, 0))]
            for t in ths[::1 if i % 2 else -1]:
                t.start()
            for t in ths:
                t.join()
            d = p.read_bytes()
            if other == 'overwrite':
                mixed += d.count(d[:1]) != 2 * MIB
            else:
                odd += len(d) not in (0, 2 * MIB)
            os.close(a)
            os.close(b)
    p.unlink()
    print(f'XFS overwrite mixed {mixed} of 300; truncate other than 0 or 2 MiB {odd} of 300')
    sys.exit()
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)
c, hold, work, env, Mount, aligned, start = (ns[k] for k in ('c', 'hold', 'work', 'env', 'Mount', 'aligned', 'start'))
mounts = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        ns['k33_daemons'].place_leaders(c, to, groups=(g,))
    mounts = [Mount(c, 1, 'a-1', env=dict(env, K388_HOLD=hold, K388_HOLD_OFF=str(5 * MIB))),
              Mount(c, 2, 'a-2', env=env), Mount(c, 3, 'a-3', env=env)]
    A, B, C = mounts
    for n, cell in enumerate(sys.argv[1:] or ['overwrite', 'truncate']):
        for s in ('.go', '.held'):
            Path(hold + s).unlink(missing_ok=True)
        name = f'f{n}'
        (A.path / name).write_bytes(b'x' * (8 * MIB))
        bfd = os.open(B.path / name, os.O_WRONLY)
        afd = os.open(A.path / name, os.O_WRONLY)
        os.fsync(afd)
        os.fstat(bfd)
        wa, a_out = start(lambda: os.pwrite(afd, aligned(b'a', 2 * MIB), 4 * MIB))
        t0 = time.monotonic()
        while not Path(hold + '.held').exists() and time.monotonic() - t0 < 30:
            time.sleep(0.01)
        assert Path(hold + '.held').exists(), 'the second request never came'
        wb, b_out = start((lambda: os.pwrite(bfd, aligned(b'c', 2 * MIB), 4 * MIB)) if cell == 'overwrite'
                          else (lambda: os.ftruncate(bfd, 0)))
        wb.join(3)
        waited = wb.is_alive()
        Path(hold + '.go').touch()
        wa.join(60)
        wb.join(60)
        os.fsync(bfd)
        os.fsync(afd)
        os.close(afd)
        os.close(bfd)
        data = (C.path / name).read_bytes()
        if cell == 'overwrite':
            seen = f'first MiB {bytes(sorted(set(data[4 * MIB:5 * MIB])))}, second MiB {bytes(sorted(set(data[5 * MIB:6 * MIB])))}'
        else:
            seen = f'size {len(data)}; nonzero bytes {len(data) - data.count(0)}'
        print(f'CELL {cell}: B waited {waited}; A {a_out} B {b_out}; {seen}', flush=True)
finally:
    Path(hold + '.go').touch()
    for m in mounts:
        m.closing = True
        try:
            m.close()
        except Exception as e:
            print('close', e)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
