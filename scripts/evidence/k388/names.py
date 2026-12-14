#!/usr/bin/env python3
# K388 A1: can the probe name the file? Needs hold.py, proto.py and proto2.py. Run from the tree root with
# K388_TURN=1 K388_NAME=scan|virt|xattr. In each cell A's pwrite() is held between its two requests while B appends
# 4 KiB; clean means B waited and A's bytes and B's record are both intact.
import os, sys, tempfile, shutil, threading, time
from pathlib import Path
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)  # the cluster, mount and helper code of anchor.py
c, hold, work, env, Mount, MIB, aligned, start = (ns[k] for k in ('c', 'hold', 'work', 'env', 'Mount', 'MIB', 'aligned', 'start'))
mounts = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        ns['k33_daemons'].place_leaders(c, to, groups=(g,))
    mounts = [Mount(c, 1, 'a-1', env=dict(env, K388_HOLD=hold, K388_HOLD_OFF=str(5 * MIB))),
              Mount(c, 2, 'a-2', env=env)]
    A, B = mounts
    for n, cell in enumerate(sys.argv[1:] or ['root', 'depth', 'unlinked', 'renamed', 'mode000']):
        for s in ('.go', '.held'):
            Path(hold + s).unlink(missing_ok=True)
        rel = f'd{n}/e/f/g/file' if cell == 'depth' else f'f{n}'
        (A.path / rel).parent.mkdir(parents=True, exist_ok=True)
        (A.path / rel).write_bytes(b'')
        bfd = os.open(B.path / rel, os.O_WRONLY | os.O_APPEND)
        os.write(bfd, b'b' * 4096)
        os.fsync(bfd)
        afd = os.open(A.path / rel, os.O_WRONLY)
        rfd = os.open(B.path / rel, os.O_RDONLY)
        os.fstat(afd)
        if cell == 'unlinked':
            os.unlink(A.path / rel)
        if cell == 'renamed':
            (A.path / 'moved').mkdir(exist_ok=True)
            os.rename(A.path / rel, A.path / 'moved' / f'g{n}')
        if cell == 'mode000':
            os.chmod(A.path / rel, 0)
        wa, a_out = start(lambda: os.pwrite(afd, aligned(b'a', 2 * MIB), 4 * MIB))
        t0 = time.monotonic()
        while not Path(hold + '.held').exists() and time.monotonic() - t0 < 30:
            time.sleep(0.01)
        assert Path(hold + '.held').exists(), 'the second request never came'
        wb, b_out = start(lambda: os.write(bfd, b'c' * 4096))
        wb.join(3)
        waited = wb.is_alive()
        Path(hold + '.go').touch()
        wa.join(60)
        wb.join(60)
        os.fsync(bfd)
        data = os.pread(rfd, 7 * MIB, 0)
        wrong = 2 * MIB - data[4 * MIB:6 * MIB].count(b'a')
        clean = waited and not wrong and data.count(b'c') == 4096 and len(data) == 6 * MIB + 4096
        print(f'CELL {cell}: {"clean" if clean else "BAD"}; B waited {waited}; A {a_out} B {b_out}; size {len(data)}; '
              f'A bytes wrong {wrong}; B record at {data.find(b"c")}', flush=True)
        for fd in (afd, bfd, rfd):
            os.close(fd)
    for f in c.mount_logs:
        s = Path(f).read_text(errors='replace')
        print(Path(f).name, {k: s.count('K388 ' + k) for k in ('take', 'probe-fsync', 'probe-failed')})
        for line in [x for x in s.splitlines() if 'probe-failed' in x][:6]:
            print('  ', line[:200])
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
