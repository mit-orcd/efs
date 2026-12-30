#!/usr/bin/env python3
"""K559, mounted: a read() of stored bytes waits for members that are only silent. Three loopback members, TCP or RDMA.

usage: test_k559_mounted.py [TREE]   (TREE: built with make efsd efs-fuse efs-mgmt tests/faults/efsd)

Members 1 and 2 hold their replies to fragment GETs of the chunks named in the hold file (the fault build), so two
fragments of those chunks are silent while metadata answers. Files have HEAD chunks that are never held. Cases:
  back      silent for 20 s: read() returns the bytes.
  never     silent: read() fails with EIO after about 30 s, and the mount's log says "not reached".
  signal    silent for 20 s, SIGUSR1 with a handler every 5 s, SA_RESTART on and off: the whole read(), no EINTR.
  kill      kill -9 ends the waiting reader.
  crowd     80 processes wait in read(); another file is read meanwhile.
  ahead     a sequential reader joins a read-ahead whose reply is held for 20 s: bytes.
  one-down  one member stopped (SIGSTOP), nothing held: read() returns the bytes."""
import errno
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import k33_daemons as k

here = Path(__file__).resolve().parent
tree = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent).resolve()
k.EFSD, k.FUSE, k.MGMT = tree / 'tests/faults/efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
if not k.EFSD.exists() or not k.fuse_ok():
    print('NOTRUN: K559 mounted cell needs FUSE and make efsd efs-fuse efs-mgmt tests/faults/efsd')
    raise SystemExit(0)

CS, HEAD, CHUNKS = 128 * 1024, 4, 12
work = Path(tempfile.mkdtemp(prefix='efs-k559m-', dir=os.environ.get('TMPDIR')))
stores = Path(tempfile.mkdtemp(prefix='efs-k559m-n-', dir=os.environ.get('EFS_STORE_ROOT') or work))
hold = work / 'hold'
env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp')
k.HOST = env.get('EFS_TEST_HOST', k.HOST)
c = k.Cluster(work, 'c', [1, 2, 3], env)
# A child that read()s [from, to) of a file and says how it ended.
READER = r'''
import os, sys, time, hashlib
fd = os.open(sys.argv[1], os.O_RDONLY); start = time.monotonic()
try:
    got = os.pread(fd, int(sys.argv[3]) - int(sys.argv[2]), int(sys.argv[2])); out = hashlib.sha256(got).hexdigest()
except OSError as e:
    out = 'errno %d' % e.errno
print(out, '%.1f' % (time.monotonic() - start), flush=True)
'''
# The same through libc's own pread(): os.pread() retries EINTR by itself and would hide it.
SIGNALLED = r'''
import ctypes, os, signal, sys, time, hashlib
seen = []
signal.signal(signal.SIGUSR1, lambda *_: seen.append(1))
signal.siginterrupt(signal.SIGUSR1, sys.argv[4] == 'eintr')
libc = ctypes.CDLL(None, use_errno=True)
libc.pread.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_long]
libc.pread.restype = ctypes.c_ssize_t
fd = os.open(sys.argv[1], os.O_RDONLY); lo, n = int(sys.argv[2]), int(sys.argv[3]) - int(sys.argv[2])
buf = ctypes.create_string_buffer(n); start = time.monotonic()
got = libc.pread(fd, buf, n, lo); e = ctypes.get_errno()
out = 'errno %d' % e if got < 0 else hashlib.sha256(buf.raw[:got]).hexdigest() if seen else 'no signal'
print(out, '%.1f' % (time.monotonic() - start), flush=True)
'''


def holding(on):
    if on:
        hold.with_suffix('.new').write_text(' * \n %s \n' % ' '.join(map(str, range(HEAD, CHUNKS))))
        hold.with_suffix('.new').rename(hold)
    else:
        hold.unlink(missing_ok=True)


def reader(path, lo=HEAD * CS, hi=CHUNKS * CS):
    return subprocess.Popen([sys.executable, '-c', READER, str(path), str(lo), str(hi)], stdout=subprocess.PIPE,
                            text=True, **k.NO_COPY)


def ended(p, limit=90):
    out = p.communicate(timeout=limit)[0].split()
    what = ' '.join(out[:-1]) or 'exit %d' % p.returncode
    return what, float(out[-1]) if out else 0.0


def main():
    import hashlib
    red, mounts = [], []
    only = os.environ.get('K559_CASES', '').split()

    def cell(name):
        return not only or name in only

    def case(name, ok, told):
        print('%s: %s: %s' % (name, told, 'PASS' if ok else 'FAIL'), flush=True)
        if not ok:
            red.append(name)
    try:
        for i in (1, 2, 3):
            fault = {'EFS_FAULT_GET_LOG': str(work / ('gets%d' % i)), 'EFS_FAULT_GET_HOLD_FILE': str(hold)} if i < 3 else {}
            c.start(i, join=1 if i > 1 else None, store=str(stores / ('n%d' % i)), extra_env=fault)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        w = k.Mount(c, 1, 'w', env=env)
        names = ['back', 'never', 'kill', 'ahead', 'one-down', 'healthy', 'signal-restart', 'signal-eintr'] + ['crowd%d' % n for n in range(80)]
        data = {n: os.urandom(CS * CHUNKS) for n in names[:8]}
        crowd = os.urandom(CS * CHUNKS)
        for n in names:
            with open(w.path / n, 'wb') as f:
                f.write(data.get(n, crowd))
                os.fsync(f.fileno())
        b = k.Mount(c, 2, 'r', env=env)
        mounts = [w, b]
        want = lambda n: hashlib.sha256(data[n][HEAD * CS:]).hexdigest()

        if cell('back'):
            holding(True)
            p = reader(b.path / 'back')
            time.sleep(20)
            holding(False)
            what, took = ended(p)
            case('back', what == want('back') and 19 <= took < 45, '%s after %.1f s' % (what[:16], took))

        if cell('never'):
            holding(True)
            what, took = ended(reader(b.path / 'never'))
            case('never', what == 'errno %d' % errno.EIO and 28 <= took < 60 and 'read not reached' in b.text(),
                 '%s after %.1f s' % (what, took))

        if cell('signal'):
            for how in ('restart', 'eintr'):
                # (a file of its own each: the first read leaves bytes in the client's read cache)
                holding(True)
                q = subprocess.Popen([sys.executable, '-c', SIGNALLED, str(b.path / ('signal-' + how)), str(HEAD * CS),
                                      str(CHUNKS * CS), how], stdout=subprocess.PIPE, text=True, **k.NO_COPY)
                for _ in range(3):
                    time.sleep(5)
                    if q.poll() is None:
                        q.send_signal(signal.SIGUSR1)
                time.sleep(5)
                holding(False)
                what, took = ended(q)
                case('signal-' + how, what == want('signal-' + how) and 19 <= took < 45,
                     '%s after %.1f s' % (what[:16], took))

        if cell('kill'):
            holding(True)
            p = reader(b.path / 'kill')
            time.sleep(8)
            waiting = p.poll() is None
            p.kill()
            sent = time.monotonic()
            p.wait(timeout=60)
            holding(False)
            case('kill', waiting and time.monotonic() - sent < 10,
                 'waiting=%s, gone %.1f s after kill -9' % (waiting, time.monotonic() - sent))

        if cell('crowd'):
            holding(True)
            ps = [reader(b.path / ('crowd%d' % n)) for n in range(80)]
            time.sleep(4)
            what, took = ended(reader(b.path / 'healthy', 0, HEAD * CS))
            waiting = sum(p.poll() is None for p in ps)
            case('crowd', what == hashlib.sha256(data['healthy'][:HEAD * CS]).hexdigest() and took < 15 and waiting == 80,
                 'healthy file in %.1f s with %d of 80 waiting' % (took, waiting))
            holding(False)
            ends = [ended(p)[0] for p in ps]
            good = hashlib.sha256(crowd[HEAD * CS:]).hexdigest()
            case('crowd-back', all(e == good for e in ends), '%d of 80 got the bytes' % sum(e == good for e in ends))

        if cell('ahead'):
            holding(True)
            timer = threading.Timer(20, holding, [False])
            timer.start()
            start, got = time.monotonic(), b''
            fd = os.open(b.path / 'ahead', os.O_RDONLY)
            try:
                while len(got) < CS * CHUNKS:
                    piece = os.pread(fd, CS, len(got))
                    assert piece, 'short at %d' % len(got)
                    got += piece
                case('ahead', got == data['ahead'], 'sequential read in %.1f s' % (time.monotonic() - start))
            except OSError as e:
                case('ahead', False, 'errno %d after %.1f s' % (e.errno, time.monotonic() - start))
            finally:
                os.close(fd)
                timer.cancel()
                holding(False)

        if cell('one-down'):
            os.kill(c.procs[3].pid, signal.SIGSTOP)
            try:
                what, took = ended(reader(b.path / 'one-down', 0, CS * CHUNKS))
            finally:
                os.kill(c.procs[3].pid, signal.SIGCONT)
            case('one-down', what == hashlib.sha256(data['one-down']).hexdigest() and took < 30,
                 '%s after %.1f s' % (what[:16], took))
    finally:
        holding(False)
        for m in reversed(mounts):
            m.close()
        c.stop_all()
    print('K559 mounted: ' + ('FAIL ' + ', '.join(red) if red else 'PASS'))
    return 1 if red else 0


if __name__ == '__main__':
    raise SystemExit(main())
