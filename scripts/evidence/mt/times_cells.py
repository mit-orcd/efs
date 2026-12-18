#!/usr/bin/env python3
"""Host-run driver (not in a make target): red on devel until the mtime fix lands, so wiring it would turn test-long red.
MT: st_mtime cases of K374, K376, K377 on two mounts (RED on devel until the times fix; K382 is not in this file).
Devel results (nuc, Dec 17, one run each, rc 1): K374 FAIL: A's fstat st_mtime moved 1.111 s with no write (A's own read-only fstat).
K377 FAIL: utimensat to 2030 then write(): st_mtime 1893456000 is not now (+95,881,535 s). K376 FAIL: ftruncate() on a mount whose
process clock is +1 h: st_mtime and st_ctime +3600 s from now.

Three loopback members (tests/k33_daemons.py), mounts A (member 1) and B (member 2). Each case prints `MT <row> PASS|FAIL ...`;
the exit is 1 when any case failed, 77 without FUSE (NOTRUN is never a pass). The comparisons are to the host clock of this
machine, which every member and mount shares, with a 60 s tolerance: a program-visible error is hours or years, not seconds.
No duration is an oracle; the 1.1 s pauses only make two reads of the wall clock distinguishable.

K374  write() of 64 KiB to a new file on A, no fsync(), no close(). fstat(A) gives st_mtime T. B then stat()s the file (which makes A publish).
      POSIX: st_mtime is set by the write() and a value once returned never changes without another write()/truncate()/utimensat():
      A's fstat() after B's look must still be T (exactly) and B's stat() must show T. Observed on devel: both move to the time of B's look.
K377  utimensat(f, 2030-01-01) then write() of 4 KiB, fstat(). POSIX/Linux on xfs: the write sets st_mtime to now (the explicit time
      is overwritten): mtime within 60 s of now, never 2030. Observed on devel: the future time stays.
K376  mount A runs with a process clock +1 h (LD_PRELOAD shim on clock_gettime/time/gettimeofday; no host clock change).
      ftruncate(fd, 8192) on A: st_mtime/st_ctime must be a member's time (within 60 s of now), not +1 h; then B write()+fsync(): st_mtime
      advances to now (within 60 s) and is not left at A's +1 h. Observed on devel (by source): the client's clock is stored.
"""
import os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))   # host-run driver: red on devel until the times fix lands (Dec 17)
import k33_daemons as k  # noqa: E402

SHIM = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <sys/time.h>
#include <time.h>
static long off(void) { const char *s = getenv("MT_CLOCK_OFFSET_S"); return s ? atol(s) : 0; }
int clock_gettime(clockid_t c, struct timespec *t) {
    int (*real)(clockid_t, struct timespec *) = dlsym(RTLD_NEXT, "clock_gettime");
    int rc = real(c, t);
    if (!rc && c == CLOCK_REALTIME) t->tv_sec += off();
    return rc;
}
int gettimeofday(struct timeval *tv, void *tz) {
    int (*real)(struct timeval *, void *) = dlsym(RTLD_NEXT, "gettimeofday");
    int rc = real(tv, tz);
    if (!rc && tv) tv->tv_sec += off();
    return rc;
}
time_t time(time_t *p) {
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    if (p) *p = t.tv_sec;
    return t.tv_sec;
}
'''
TOL_NS = 60 * 10**9
FUTURE = 1893456000  # 2030-01-01


def near_now(ns):
    return abs(ns - time.time_ns()) < TOL_NS


def main():
    if not k.fuse_ok():
        print('MT NOTRUN: needs FUSE: not a pass')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-mt-', dir=os.environ.get('TMPDIR')))
    (work / 'clock.c').write_text(SHIM)
    subprocess.run(['cc', '-shared', '-fPIC', '-O1', '-o', str(work / 'clock.so'), str(work / 'clock.c'), '-ldl'], check=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed = []

    def verdict(row, fn):
        try:
            fn()
            print(f'MT {row} PASS', flush=True)
        except AssertionError as e:
            failed.append(row)
            print(f'MT {row} FAIL {e}', flush=True)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        ahead = k.Mount(c, 1, 'ahead', env=dict(c.env, LD_PRELOAD=str(work / 'clock.so'), MT_CLOCK_OFFSET_S='3600'))

        def k374():
            fd = os.open(a.path / 'k374', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
            try:
                assert os.write(fd, bytes(64 << 10)) == 64 << 10
                t = os.fstat(fd).st_mtime_ns
                time.sleep(1.1)
                seen = os.stat(b.path / 'k374').st_mtime_ns   # B's look makes A publish
                after = os.fstat(fd).st_mtime_ns
                assert after == t, f"A's fstat st_mtime moved {t} -> {after} (+{(after - t) / 1e9:.3f} s) with no write"
                assert seen == t, f"B's stat st_mtime {seen} is not the write's {t} ({(seen - t) / 1e9:+.3f} s)"
            finally:
                os.close(fd)

        def k377():
            p = a.path / 'k377'
            fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
            try:
                os.utime(p, (FUTURE, FUTURE))
                assert os.write(fd, bytes(4096)) == 4096
                os.fsync(fd)
                m = os.fstat(fd).st_mtime_ns
                assert near_now(m), f'after utimensat(2030) and write(): st_mtime {m / 1e9:.0f} is not now ({(m - time.time_ns()) / 1e9:+.0f} s)'
            finally:
                os.close(fd)

        def k376():
            p = ahead.path / 'k376'
            fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
            try:
                os.ftruncate(fd, 8192)
                st = os.fstat(fd)
                assert near_now(st.st_mtime_ns) and near_now(st.st_ctime_ns), \
                    f'ftruncate() on a mount whose clock is +1 h: st_mtime {(st.st_mtime_ns - time.time_ns()) / 1e9:+.0f} s, ' \
                    f'st_ctime {(st.st_ctime_ns - time.time_ns()) / 1e9:+.0f} s from now'
                fb = os.open(b.path / 'k376', os.O_WRONLY)
                try:
                    assert os.write(fb, bytes(4096)) == 4096
                    os.fsync(fb)
                finally:
                    os.close(fb)
                m = os.stat(b.path / 'k376').st_mtime_ns
                assert near_now(m), f"B's write() after it: st_mtime {(m - time.time_ns()) / 1e9:+.0f} s from now (left at the other mount's clock)"
            finally:
                os.close(fd)
        verdict('K374', k374)
        verdict('K377', k377)
        verdict('K376', k376)
    finally:
        c.stop_all()
    print('MT FAIL ' + ' '.join(failed) if failed else 'MT PASS', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
