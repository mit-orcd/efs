#!/usr/bin/env python3
"""K153 no-pressure load: THREADS O_APPEND writers (128 KiB records) for SECONDS,
then THREADS readers over the files just written. Default client budget, so no
write waits on pressure. usage: plain_load.py MOUNT SECONDS FUSE_PID OUT.json
Reports MiB/s and efs-fuse CPU seconds per phase (utime+stime from /proc)."""
import json, os, sys, threading, time
mnt, secs, pid, out = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
THREADS, REC = 4, 128 << 10
def cpu():
    f = open('/proc/%d/stat' % pid).read().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')
def phase(fn):
    c0, t0 = cpu(), time.monotonic(); total = [0]; lock = threading.Lock()
    def run(i):
        n = fn(i)
        with lock: total[0] += n
    ts = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    [t.start() for t in ts]; [t.join() for t in ts]
    wall = time.monotonic() - t0
    return {'mib_s': total[0] / wall / 1048576, 'cpu_s': cpu() - c0, 'mib': total[0] / 1048576, 'wall_s': wall}
def append(i):
    fd = os.open('%s/plain-%d' % (mnt, i), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o644)
    buf = os.urandom(REC); n = 0; end = time.monotonic() + secs
    while time.monotonic() < end:
        os.write(fd, buf); n += REC
    os.close(fd); return n
def read(i):
    fd = os.open('%s/plain-%d' % (mnt, i), os.O_RDONLY); n = 0
    while True:
        b = os.pread(fd, 1 << 20, n)
        if not b: break
        n += len(b)
    os.close(fd); return n
r = {'append': phase(append)}
r['read'] = phase(read)
json.dump(r, open(out, 'w')); print(json.dumps(r))
