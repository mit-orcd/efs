#!/usr/bin/env python3
"""many.py DIR PROCS TOTAL: PROCS processes, each in its own directory under DIR, create TOTAL files between
them: open(O_CREAT|O_EXCL), pwrite 4 KiB, fsync, close. Prints open() and fsync() in ms and files a second.
many.py DIR big: one writer, 1 MiB pwrite in turn over a 4 GiB file, no fsync, until killed."""
import multiprocessing, os, sys, time


def small(path, n, go, q):
    os.mkdir(path)
    buf, opens, syncs = os.urandom(4096), [], []
    go.wait()
    for i in range(n):
        t0 = time.monotonic()
        fd = os.open(os.path.join(path, 'f%06d' % i), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        t1 = time.monotonic()
        assert os.pwrite(fd, buf, 0) == 4096
        t2 = time.monotonic()
        os.fsync(fd)
        t3 = time.monotonic()
        os.close(fd)
        opens.append((t1 - t0) * 1000)
        syncs.append((t3 - t2) * 1000)
    q.put((opens, syncs))


def main():
    d = sys.argv[1]
    if sys.argv[2] == 'big':
        buf = os.urandom(1 << 20)
        fd = os.open(os.path.join(d, 'big'), os.O_CREAT | os.O_WRONLY, 0o644)
        i = 0
        while True:
            assert os.pwrite(fd, buf, (i % 4096) << 20) == 1 << 20
            i += 1
    procs, total = int(sys.argv[2]), int(sys.argv[3])
    ctx = multiprocessing.get_context('fork')
    go, q = ctx.Barrier(procs + 1), ctx.Queue()
    ps = [ctx.Process(target=small, args=(os.path.join(d, 'p%02d' % i), total // procs, go, q)) for i in range(procs)]
    for p in ps:
        p.start()
    go.wait()
    t0 = time.monotonic()
    got = [q.get(timeout=900) for _ in ps]
    wall = time.monotonic() - t0
    for p in ps:
        p.join()
        assert p.exitcode == 0
    for name, k in (('open', 0), ('fsync', 1)):
        v = sorted(x for g in got for x in g[k])
        print('many procs=%d %s n=%d median_ms=%.3f mean_ms=%.3f p99_ms=%.3f'
              % (procs, name, len(v), v[len(v) // 2], sum(v) / len(v), v[len(v) * 99 // 100]))
    print('many procs=%d files_per_s=%.0f' % (procs, len(v) / wall))


main()
