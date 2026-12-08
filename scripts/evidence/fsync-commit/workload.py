#!/usr/bin/env python3
"""workload.py <dir> <threads> <files: own|one> <io KiB> <fsyncs per thread> <out.json>
Each thread: pwrite() then fsync(), sequential offsets inside its own 4 MiB
region of a preallocated, already fsynced file (an overwrite, no size change).
Writes the timed window (CLOCK_REALTIME) and st_ino of each file to out.json.
floor mode: workload.py --floor <dir on the store device>
"""
import ctypes, json, os, sys, threading, time

REGION = 4 << 20


def floor(d):
    libc = ctypes.CDLL(None, use_errno=True)
    path = os.path.join(d, 'floor')
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    os.pwrite(fd, os.urandom(REGION), 0)
    os.fsync(fd)
    buf = os.urandom(65536)
    for name, size, call in (('pwrite 4K + fdatasync', 4096, lambda: os.fdatasync(fd)),
                             ('pwrite 64K + fdatasync', 65536, lambda: os.fdatasync(fd)),
                             ('pwrite 64K + syncfs', 65536, lambda: libc.syncfs(fd))):
        t = []
        for i in range(1000):
            os.pwrite(fd, buf[:size], (i * size) % REGION)
            a = time.monotonic()
            call()
            t.append((time.monotonic() - a) * 1e6)
        t.sort()
        print('FLOOR %-24s n=1000 p50=%.0f p95=%.0f p99=%.0f us' % (name, t[500], t[950], t[990]))
    os.close(fd)
    os.unlink(path)


if sys.argv[1] == '--floor':
    floor(sys.argv[2])
    sys.exit(0)
d, threads, files, kib, calls, out = sys.argv[1:]
threads, size, calls = int(threads), int(kib) * 1024, int(calls)
names = ['%s/%s-%d' % (d, os.path.basename(out), 0 if files == 'one' else i) for i in range(threads)]
for n in set(names):
    fd = os.open(n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    for i in range(threads if files == 'one' else 1):
        os.pwrite(fd, os.urandom(REGION), i * REGION)
    os.fsync(fd)
    os.close(fd)
errors = []
start = threading.Barrier(threads + 1)


def run(i):
    fd = os.open(names[i], os.O_WRONLY)
    base = i * REGION if files == 'one' else 0
    data = os.urandom(size)
    start.wait()
    try:
        for k in range(calls):
            os.pwrite(fd, data, base + (k * size) % REGION)
            os.fsync(fd)
    except OSError as e:
        errors.append(repr(e))
    os.close(fd)


ts = [threading.Thread(target=run, args=(i,)) for i in range(threads)]
for t in ts:
    t.start()
t0 = time.time()
start.wait()
for t in ts:
    t.join()
t1 = time.time()
json.dump({'t0': t0, 't1': t1, 'errors': errors, 'calls': threads * calls,
           'files': {n: os.stat(n).st_ino for n in set(names)}}, open(out, 'w'))
print('ran %d fsync in %.2f s, errors=%d' % (threads * calls, t1 - t0, len(errors)))
