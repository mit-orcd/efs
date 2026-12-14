#!/usr/bin/env python3
# K388: cells of the byte-range turn. Needs hold.py, proto.py, proto2.py, proto3.py and K388_TURN=1 (or no turn).
# fable: B's O_APPEND write() of 2 MiB is held before its second request while A pwrite()s 1 MiB where that request
# goes (A's fstat() size). disjoint / strided: two mounts pwrite() 2 MiB calls at once, never overlapping (halves of
# the file / every other call), 24 each into a new file: no wait and no probe is wanted.
import os, sys, shutil, threading, time
from pathlib import Path
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)
c, hold, work, env, Mount, aligned, start, MIB = (ns[k] for k in
                                                  ('c', 'hold', 'work', 'env', 'Mount', 'aligned', 'start', 'MIB'))


def counts():
    logs = [Path(f).read_text(errors='replace') for f in c.mount_logs]
    return [sum(s.count('K388 ' + k) for s in logs) for k in ('wait ', 'probe-fsync', 'probe-failed')]


mounts = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        ns['k33_daemons'].place_leaders(c, to, groups=(g,))
    size = 4 * MIB
    mounts = [Mount(c, 1, 'a-1', env=env), Mount(c, 2, 'a-2', env=dict(env, K388_HOLD=hold, K388_HOLD_OFF=str(size + MIB))),
              Mount(c, 3, 'a-3', env=env)]
    A, B, C = mounts
    for n, cell in enumerate(sys.argv[1:] or ['disjoint', 'strided', 'fable']):
        name = f'f{n}'
        (A.path / name).write_bytes(b'x' * size if cell == 'fable' else b'')
        before = counts()
        afd = os.open(A.path / name, os.O_WRONLY)
        if cell == 'fable':
            bfd = os.open(B.path / name, os.O_WRONLY | os.O_APPEND)
            os.fsync(afd)
            wb, b_out = start(lambda: os.write(bfd, aligned(b'c', 2 * MIB)))
            t0 = time.monotonic()
            while not Path(hold + '.held').exists() and time.monotonic() - t0 < 30:
                time.sleep(0.01)
            assert Path(hold + '.held').exists(), 'the second request never came'
            at = os.fstat(afd).st_size
            wa, a_out = start(lambda: os.pwrite(afd, aligned(b'a', MIB), at))
            wa.join(3)
            waited = wa.is_alive()
            Path(hold + '.go').touch()
            wa.join(60)
            wb.join(60)
            os.fsync(bfd)
            os.fsync(afd)
            os.close(bfd)
            data = (C.path / name).read_bytes()
            says = (f'A at {at}; A waited {waited}; size {len(data)}; B bytes {data.count(b"c")}; '
                    f'A bytes {data.count(b"a")} of {MIB}; first B byte {data.find(b"c")}')
        else:
            bfd = os.open(B.path / name, os.O_WRONLY)
            gate = threading.Barrier(2)

            def calls(fd, byte, who):
                buf = aligned(byte, 2 * MIB)
                gate.wait()
                for k in range(24):
                    os.pwrite(fd, buf, (k if cell == 'disjoint' else 2 * k + who) * 2 * MIB + (64 * MIB * who if cell == 'disjoint' else 0))

            ws = [start(lambda fd=fd, b=b, w=w: calls(fd, b, w)) for w, (fd, b) in enumerate(((afd, b'a'), (bfd, b'c')))]
            for th, _ in ws:
                th.join(200)
            os.fsync(afd)
            os.fsync(bfd)
            os.close(bfd)
            data = (C.path / name).read_bytes()
            says = f'errors {[o for _, o in ws if o and o[0][0] not in (None,)]}; A bytes {data.count(b"a")}, B bytes {data.count(b"c")} of {48 * MIB}'
        os.close(afd)
        after = counts()
        print(f'CELL {cell}: {says}; waits {after[0] - before[0]}, probes {after[1] - before[1]}, '
              f'failed {after[2] - before[2]}', flush=True)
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
