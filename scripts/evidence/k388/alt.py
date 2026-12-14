#!/usr/bin/env python3
# K388 A4: waits and rates. Needs proto.py and proto2.py; K388_TURN=1 K388_NAME=virt for a turn arm, K388_POLL_MS=P
# to probe only when the other mount waits. Run from the tree root. "alternate": A and B append 4 KiB strictly in
# turn, 300 each. "busy": A pwrite()s 2 MiB back to back past EOF for 10 s while B appends 4 KiB in a loop.
import os, sys, shutil, threading, time
from pathlib import Path
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)
c, work, env, Mount, aligned, MIB = (ns[k] for k in ('c', 'work', 'env', 'Mount', 'aligned', 'MIB'))


def stats(ts):
    ts = sorted(ts)
    return f'n={len(ts)} median {ts[len(ts) // 2] * 1000:.2f} p95 {ts[int(len(ts) * .95)] * 1000:.2f} max {ts[-1] * 1000:.1f} ms'


def timed(out, fn):
    t = time.monotonic()
    fn()
    out.append(time.monotonic() - t)


mounts = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        ns['k33_daemons'].place_leaders(c, to, groups=(g,))
    mounts = [Mount(c, 1, 'a-1', env=env), Mount(c, 2, 'a-2', env=env)]
    A, B = mounts
    (A.path / 'alt').write_bytes(b'')
    fds = [os.open(m.path / 'alt', os.O_WRONLY | os.O_APPEND) for m in (A, B)]
    took = []
    t0 = time.monotonic()
    for i in range(600):
        timed(took, lambda: os.write(fds[i & 1], b'ab'[i & 1:(i & 1) + 1] * 4096))
    rate = 600 / (time.monotonic() - t0)
    for fd in fds:
        os.close(fd)
    data = (B.path / 'alt').read_bytes()
    torn = sum(data[i:i + 4096] != data[i:i + 1] * 4096 for i in range(0, len(data), 4096))
    print(f'ALTERNATE {rate:.0f} appends/s; {stats(took)}; size {len(data)} of {600 * 4096}, records torn {torn}', flush=True)

    (A.path / 'busy').write_bytes(b'')
    afd = os.open(A.path / 'busy', os.O_WRONLY)
    bfd = os.open(B.path / 'busy', os.O_WRONLY | os.O_APPEND)
    stop = time.monotonic() + 10
    a_took, b_took = [], []

    def writer():
        buf, off = aligned(b'a', 2 * MIB), 0
        while time.monotonic() < stop:
            timed(a_took, lambda: os.pwrite(afd, buf, off))
            off = (off + 2 * MIB) if off < 256 * MIB else 0

    th = threading.Thread(target=writer)
    th.start()
    time.sleep(0.5)
    while time.monotonic() < stop:
        timed(b_took, lambda: os.write(bfd, b'c' * 4096))
    th.join()
    os.close(afd)
    os.close(bfd)
    print(f'BUSY B append: {stats(b_took)}', flush=True)
    print(f'BUSY A 2 MiB pwrite: {stats(a_took)}', flush=True)
    for f in c.mount_logs:
        s = Path(f).read_text(errors='replace')
        print(Path(f).name, {k: s.count('K388 ' + k) for k in ('take', 'probe-fsync', 'probe-failed')})
finally:
    for m in mounts:
        m.closing = True
        try:
            m.close()
        except Exception as e:
            print('close', e)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
