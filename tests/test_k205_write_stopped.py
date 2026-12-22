#!/usr/bin/env python3
"""K205 mounted cell: one blocking write() of a known size while one of three members is stopped.
Member STOP (default 3, also the leader of groups 0 and 2) gets K205_SIG (stop = SIGSTOP, term = SIGTERM) before the
write and is brought back (SIGCONT, or restart) HOLD s (40) later. One os.write() of SIZE bytes (8 MiB) on a
mount of member 1; it runs in a thread so the resume is on a timer, never a longer wait. Recorded: return value or
errno, seconds, whether it returned before the member was back. Then fsync(), close(), and a read-back of every byte
through a mount of member 2.
POSIX: a blocking write() on a regular file returns the full count, or -1 with errno; a short count only with a reason
(signal, no space). Expected on devel (stated before the run): full count; it may block until the data is admitted;
no EIO, no EAGAIN, no short count because 30 s passed. FAIL: anything else, or a read-back that differs."""
import os, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SIZE = int(os.environ.get('K205_SIZE', 8 << 20))
STOP = int(os.environ.get('K205_STOP', 3))
HOLD = float(os.environ.get('K205_HOLD', 40))
SIG = os.environ.get('K205_SIG', 'stop')
assert SIG in ('stop', 'term')


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k205w-', dir=os.environ.get('TMPDIR')))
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
        data = k.payload('k205 write', SIZE)
        fd = os.open(m.path / 'item', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        if SIG == 'stop':
            c.procs[STOP].send_signal(signal.SIGSTOP)
        else:
            c.stop(STOP)
        res = {}

        def w():
            t = time.monotonic()
            try:
                res['n'], res['err'] = os.write(fd, data), 0
            except OSError as e:
                res['n'], res['err'] = -1, e.errno
            res['sec'] = time.monotonic() - t
            res['before_resume'] = 'back' not in res
        th = threading.Thread(target=w)
        th.start()
        th.join(timeout=HOLD)
        try:
            res['back'] = True
            if SIG == 'stop':
                c.procs[STOP].send_signal(signal.SIGCONT)
            else:
                c.restart(STOP, quota=os.environ.get('K205_QUOTA', '4G'))
        finally:
            th.join(timeout=300 * k.SLOW)
        assert not th.is_alive(), 'write() did not return after the member was back'
        print('write(%d bytes) returned %d errno %d after %.2f s (%s the member was back)' % (
            SIZE, res['n'], res['err'], res['sec'], 'before' if res['before_resume'] else 'after'), flush=True)
        ok = res['n'] == SIZE
        for what, f in (('fsync', lambda: os.fsync(fd)), ('close', lambda: os.close(fd))):
            t = time.monotonic()
            try:
                f()
                print('%s() returned 0 after %.2f s' % (what, time.monotonic() - t), flush=True)
            except OSError as e:
                ok = False
                print('%s() returned errno %d' % (what, e.errno), flush=True)
        got = (other.path / 'item').read_bytes()
        stored = min(res['n'], SIZE) if res['n'] > 0 else 0
        if got[:stored] != data[:stored] or (ok and got != data):
            ok = False
            print('read-back differs: %d bytes read, %d expected' % (len(got), SIZE), flush=True)
        else:
            print('read-back: %d bytes, %s' % (len(got), 'exact' if got == data else 'prefix of the returned count exact'), flush=True)
        print('K205 write-stopped cell (%s) %s' % (SIG, 'PASS' if ok else 'FAIL'), flush=True)
        return 0 if ok else 1
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
