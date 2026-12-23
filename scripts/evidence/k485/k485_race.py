#!/usr/bin/env python3
"""k485_race.py MOUNT_DIR BUILD: drive the k485_hold.py holds. O_DIRECT, 4 chunks, old bytes 'A', new 'B'."""
import mmap, os, sys, threading, time
CS, N, H = 128 * 1024, 4, '/tmp/k485hold'
def buf(c):
    m = mmap.mmap(-1, N * CS); m.write(c * (N * CS)); return m
def mark(p): open(p, 'w').close()
def drop(p):
    for x in (p, p + '.in'):
        if os.path.exists(x): os.unlink(x)
def wait(p):
    for _ in range(20000):
        if os.path.exists(p): return
        time.sleep(0.001)
    sys.exit('never reached ' + p)
os.makedirs(H, exist_ok=True); drop(H + '/report'); drop(H + '/read')
fd = os.open(sys.argv[1] + '/race-' + sys.argv[2], os.O_RDWR | os.O_CREAT | os.O_DIRECT, 0o644)
out = []
def read(tag):
    r = buf(b'.'); os.preadv(fd, [r], 0)
    out.append('%s old=%d new=%d' % (tag, r[:].count(b'A'), r[:].count(b'B')))
def read_b(tag, new, n=N * CS):
    r = mmap.mmap(-1, n); r.write(b'.' * n); os.preadv(fd, [r], 0)
    out.append('%s old=%d new=%d' % (tag, r[:].count(b'B' if new == b'A' else b'A'), r[:].count(new)))
os.pwrite(fd, buf(b'A'), 0); os.fsync(fd)
mark(H + '/report')
os.pwrite(fd, buf(b'B'), 0)
f = threading.Thread(target=os.fsync, args=(fd,)); f.start()
wait(H + '/report.in')            # the PUT landed, its REPORT not sent
time.sleep(0.5)                    # the mapping is no longer fresh: the next read() pulls
read('R1 before commit:')
mark(H + '/read')
time.sleep(0.5)
r2 = threading.Thread(target=read, args=('R2 rows taken before commit, body looked for after:',)); r2.start()
wait(H + '/read.in')
drop(H + '/report'); f.join()      # REPORT accepted, fsync() returned
drop(H + '/read'); r2.join()
read('R3 started after fsync() returned, at once:')
time.sleep(1)
read('R4 one second later:')
# the row only: pulled before the commit, no read() in flight across it
mark(H + '/report')
os.pwrite(fd, buf(b'A'), 0)
g = threading.Thread(target=os.fsync, args=(fd,)); g.start()
wait(H + '/report.in')
time.sleep(0.5)
t5 = time.monotonic(); read_b('R5 one part, before commit:', b'A', CS); t5b = time.monotonic()
drop(H + '/report'); g.join(); tg = time.monotonic()
out.append('  R5 took %.0f ms; fsync() returned %.0f ms after R5 began' % ((t5b - t5) * 1000, (tg - t5) * 1000))
read_b('R6 one part, after fsync() returned, row pulled before it:', b'A', CS)
time.sleep(1)
read_b('R7 one part, one second later:', b'A', CS)
for line in out:
    print(sys.argv[2], line, flush=True)
