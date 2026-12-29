#!/usr/bin/env python3
"""The raw errno of a blocking flock()/F_SETLKW that a signal interrupts while another mount holds the lock.

FUSE, 3 loopback members, two mounts, both metadata leaders on node 3. argv[1] `live` or `frozen` (node 3 gets SIGSTOP
before the signal). libc is called directly, so nothing retries or rewrites the errno. POSIX: EINTR.
Prints one `FLOCK {json}` line per call. Exit 0 when every errno is EINTR, else 1."""
import ctypes, errno, fcntl, json, os, signal, struct, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

libc = ctypes.CDLL(None, use_errno=True)


def raw(fd, kind):
    ctypes.set_errno(0)
    if kind == 'flock':
        r = libc.flock(fd, fcntl.LOCK_EX)
    else:
        lk = ctypes.create_string_buffer(struct.pack('hhqqi4x', fcntl.F_WRLCK, os.SEEK_SET, 0, 0, 0))
        r = libc.fcntl(fd, fcntl.F_SETLKW, lk)
    return 0 if r == 0 else errno.errorcode.get(ctypes.get_errno(), ctypes.get_errno())


def main(arm):
    work = Path(tempfile.mkdtemp(prefix='efs-flint-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    signal.signal(signal.SIGUSR1, lambda *a: None)
    signal.siginterrupt(signal.SIGUSR1, True)
    bad = 0
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='4G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'holder'), k.Mount(c, 2, 'waiter')
        for kind in ('flock', 'setlkw'):
            fa = os.open(a.path / kind, os.O_RDWR | os.O_CREAT, 0o644)
            assert raw(fa, kind) == 0
            fb = os.open(b.path / kind, os.O_RDWR)
            me = threading.main_thread().ident
            sent = {}

            def poke():
                time.sleep(2)
                if arm == 'frozen':
                    c.procs[3].send_signal(signal.SIGSTOP)
                    time.sleep(10)
                sent['t'] = time.monotonic()
                signal.pthread_kill(me, signal.SIGUSR1)
            th = threading.Thread(target=poke)
            th.start()
            got = raw(fb, kind)
            took = time.monotonic() - sent['t'] if 't' in sent else None
            th.join()
            if arm == 'frozen':
                c.procs[3].send_signal(signal.SIGCONT)
                k.place_leaders(c, 3, groups=(0, 2), timeout=60)
            print('FLOCK ' + json.dumps({'arm': arm, 'call': kind, 'errno': got,
                                         'seconds_after_signal': None if took is None else round(took, 2)}), flush=True)
            bad += got != 'EINTR'
            os.close(fb)
            os.close(fa)
        a.close()
        b.close()
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        c.stop_all()
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
