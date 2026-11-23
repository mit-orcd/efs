#!/usr/bin/env python3
"""K153 zero-budget load: one writer, one 1 MiB pwrite, on a mount whose client body budget is 0.
usage: zero_load.py MOUNT FUSE_PID OUT.json
Reports the errno and wall time of the write and the efs-fuse CPU seconds (utime+stime) it cost."""
import json, os, sys, time
mnt, pid, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
def cpu():
    f = open('/proc/%d/stat' % pid).read().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')
fd = os.open('%s/k153-zero' % mnt, os.O_CREAT | os.O_WRONLY, 0o644)
c0 = cpu(); t0 = time.monotonic(); err = 0
try: os.pwrite(fd, os.urandom(1 << 20), 0)
except OSError as x: err = x.errno
wall = time.monotonic() - t0; c1 = cpu()
json.dump({'errno': err, 'wall_s': wall, 'client_cpu_s': c1 - c0}, open(out, 'w'))
print(open(out).read())
