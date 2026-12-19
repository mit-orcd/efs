#!/usr/bin/env python3
"""GUARD (not a gate yet): K205 Item-shaped cell, fsync variant; on devel it passes 3 of 3 on an idle physical host, on 442c86344 it did not go red (see the K205 row).
 two writer threads on one mount; each loops 1 MiB pwrite() then fsync() on
the file. Member STOP (default 3) gets SIGSTOP for HOLD s (40) after BASE s (5); then SIGCONT. Per write: pwrite return
and errno; per fsync(): return (0 or errno) and duration. Each writer stops after MAXW (300) writes (count bound: the store
is a log, so the bytes written must fit the quota). PASS: every fsync() returns 0 and every pwrite() returns 1 MiB.
Expected on devel (stated before the run): fsync() returns 0 for every call; a call started during the stop may take
up to the stop's length, and none returns EIO. Read-back on a second mount: the last good write per slot matches."""
import os, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

MB = 1 << 20
STOP = int(os.environ.get('K205_STOP', 3))
HOLD = float(os.environ.get('K205_HOLD', 40))
BASE = float(os.environ.get('K205_BASE', 5))
MAXW = int(os.environ.get('K205_MAXW', 300))
RING = 32


def writer(name, fd, slot, log, buf):
    for i in range(MAXW):
        off = (2 * (i % RING) + slot) * MB
        t = time.monotonic()
        try:
            n, err = os.pwrite(fd, buf, off), 0
        except OSError as e:
            n, err = -1, e.errno
        tw = time.monotonic() - t
        t = time.monotonic()
        try:
            os.fsync(fd)
            frc = 0
        except OSError as e:
            frc = e.errno
        log.append((name, off, n, err, tw, t, frc, time.monotonic() - t))


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k205fs-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota=os.environ.get('K205_QUOTA', '4G'))
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, STOP, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'writer')
        other = k.Mount(c, 2, 'reader')
        path = m.path / 'item'
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        log = []
        bufs = [k.payload('item %d' % s, MB) for s in (0, 1)]
        ths = [threading.Thread(target=writer, args=('w%d' % s, fd, s, log, bufs[s])) for s in (0, 1)]
        t0 = time.monotonic()
        for t in ths:
            t.start()
        time.sleep(BASE)
        t_stop = time.monotonic()
        c.procs[STOP].send_signal(signal.SIGSTOP)
        try:
            time.sleep(HOLD)
        finally:
            c.procs[STOP].send_signal(signal.SIGCONT)
        for t in ths:
            t.join(timeout=300 * k.SLOW)
            assert not t.is_alive(), 'a writer did not finish'
        fsync_bad = [e for e in log if e[6]]
        write_bad = [e for e in log if e[3] or e[2] != MB]
        for name in ('w0', 'w1'):
            mine = [e for e in log if e[0] == name]
            fl = max(mine, key=lambda e: e[7])
            print('%s: %d writes, %d pwrite errors, %d fsync errors, longest fsync %.2f s (started at +%.1f s)' % (
                name, len(mine), sum(1 for e in mine if e[3] or e[2] != MB), sum(1 for e in mine if e[6]),
                fl[7], fl[5] - t_stop), flush=True)
        inside = sum(1 for e in log if t_stop <= e[5] < t_stop + HOLD)
        print('calls started inside the %.0f s stop window: %d of %d' % (HOLD, inside, len(log)), flush=True)
        for e in fsync_bad[:10]:
            print('  fsync error: %s off %d returned errno %d after %.2f s' % (e[0], e[1], e[6], e[7]), flush=True)
        for e in write_bad[:10]:
            print('  pwrite error: %s off %d returned %d errno %d' % (e[0], e[1], e[2], e[3]), flush=True)
        ok = True
        rfd = os.open(other.path / 'item', os.O_RDONLY)
        for slot in (0, 1):
            good = [e for e in log if e[0] == 'w%d' % slot and not e[3] and not e[6]]
            if good and os.pread(rfd, MB, good[-1][1]) != bufs[slot]:
                ok = False
                print('  read-back mismatch at off %d (writer %d)' % (good[-1][1], slot), flush=True)
        os.close(rfd)
        os.close(fd)
        if fsync_bad or write_bad or not ok:
            print('K205 item fsync cell FAIL (%d fsync, %d pwrite)' % (len(fsync_bad), len(write_bad)), flush=True)
            return 1
        print('K205 item fsync cell PASS', flush=True)
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
