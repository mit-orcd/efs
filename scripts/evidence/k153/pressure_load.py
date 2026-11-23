#!/usr/bin/env python3
"""K153 load: THREADS writers, 1 MiB pwrite each, against a mount whose client
buffer budget is 32 MiB, so writers outrun the drain and wait on pressure.
usage: pressure_load.py MOUNT SECONDS FUSE_PID OUT.json
Reports per-write latency p50/p99/max (ms), errors, bytes and the efs-fuse
process CPU seconds (utime+stime from /proc) over the run."""
import json, os, sys, threading, time
mnt, secs, pid, out = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
THREADS, WRITE, WRAP = 4, 1 << 20, 128 << 20
def cpu():
    f = open('/proc/%d/stat' % pid).read().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')
lat, errs, nbytes = [], [], [0]
lock = threading.Lock()
def writer(i):
    fd = os.open('%s/k153-%d' % (mnt, i), os.O_CREAT | os.O_WRONLY, 0o644)
    buf = os.urandom(WRITE); off = 0; mine = []; e = 0; b = 0
    end = time.monotonic() + secs
    while time.monotonic() < end:
        t = time.monotonic()
        try:
            os.pwrite(fd, buf, off); b += WRITE
        except OSError as x:
            e += 1; errs.append(x.errno)
        mine.append((time.monotonic() - t) * 1000)
        off = (off + WRITE) % WRAP
    os.close(fd)
    with lock:
        lat.extend(mine); nbytes[0] += b
c0 = cpu(); t0 = time.monotonic()
ts = [threading.Thread(target=writer, args=(i,)) for i in range(THREADS)]
[t.start() for t in ts]; [t.join() for t in ts]
wall = time.monotonic() - t0; c1 = cpu()
lat.sort(); n = len(lat)
q = lambda p: lat[min(n - 1, int(p * n))]
json.dump({'writes': n, 'errors': len(errs), 'mib_s': nbytes[0] / wall / 1048576,
           'p50_ms': q(.5), 'p99_ms': q(.99), 'max_ms': lat[-1],
           'client_cpu_s': c1 - c0, 'wall_s': wall}, open(out, 'w'))
print(open(out).read())
