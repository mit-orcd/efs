#!/usr/bin/env python3
"""K171: writers waiting for cache room hold their FUSE workers; what does another process on the mount see?

    python3 parked_workers.py <built tree> [<writers> [<window s>]]       (default 64 writers, 60 s); EFS_K171_MAX_THREADS=N sets the mount's libfuse max_threads

Three loopback daemons, two mounts (the tree's tests/k33_daemons.py; TCP). The first mount has the smallest write
cache (EFS_DCACHE_HARD_BYTES 32 MiB) and every fragment PUT is answered after 8 s, so uploads progress and each
writer's write() waits for room. <writers> threads each write 128 KiB pieces to their own file (40 pieces); one more
thread, the prober, stat()s and reads (open, read, close) one small file after another that the second mount made
(none of them is in the first mount's caches), 20 per second at most. Printed: the prober's calls before the
writers began, and during the window: how many calls it made and the longest and median stat() and open()+read();
and the writers' results (pieces written, errno, longest write()). After the window the PUT delay goes and the
writers finish. Works under $TMPDIR (deleted); needs /dev/fuse, fusermount3, built efsd, efs-mgmt, efs-fuse.
"""
import errno, os, shutil, statistics, sys, tempfile, threading, time
from pathlib import Path

PIECE, PIECES, CACHE = 128 * 1024, 40, 32 << 20


def main():
    tree = Path(sys.argv[1]).resolve()
    writers = int(sys.argv[2]) if len(sys.argv) > 2 else 64
    window = float(sys.argv[3]) if len(sys.argv) > 3 else 60
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    work = Path(tempfile.mkdtemp(prefix='efs-k171-parked-', dir=os.environ.get('TMPDIR')))
    if os.environ.get('EFS_K171_MAX_THREADS'):  # a wrapper that adds -o max_threads=N after the mount's own options
        wrap = work / 'efs-fuse-wrap'
        wrap.write_text('#!/bin/sh\nexec %s "$@" -o max_threads=%s\n' % (k.FUSE, os.environ['EFS_K171_MAX_THREADS']))
        wrap.chmod(0o755)
        k.FUSE = wrap
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    faults = [work / f'fault-n{i}' for i in (1, 2, 3)]

    def slow(on):
        for f in faults:
            if on:
                tmp = f.with_suffix('.tmp')
                tmp.write_text('slow:8000 put\n')
                tmp.rename(f)
            else:
                f.unlink(missing_ok=True)

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i - 1])})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'mnt', env={**c.env, 'EFS_DCACHE_HARD_BYTES': str(CACHE)})
        other = k.Mount(c, 2, 'other', env=c.env)
        probe = other.path / 'probe'
        probe.mkdir()
        for i in range(400):
            (probe / f'p{i}').write_bytes(b'p' * 4096)
        fds = [os.open(m.path / f'w{i}', os.O_WRONLY | os.O_CREAT, 0o644) for i in range(writers)]
        stop = threading.Event()
        samples, results = [], []
        cur = [None]  # start of the prober's call in flight

        def prober():
            for i in range(400):
                if stop.is_set():
                    break
                t = cur[0] = time.monotonic()
                os.stat(m.path / 'probe' / f'p{i}')
                t1 = time.monotonic()
                fd = os.open(m.path / 'probe' / f'p{i}', os.O_RDONLY)
                data = os.read(fd, 4096)
                os.close(fd)
                t2 = time.monotonic()
                assert len(data) == 4096
                samples.append((t, t1 - t, t2 - t1))
                cur[0] = None
                time.sleep(0.05)

        def writer(fd, n):
            done, err, longest = 0, None, 0.0
            for j in range(PIECES):
                began = time.monotonic()
                try:
                    os.pwrite(fd, bytes(PIECE), j * PIECE)
                    done += 1
                except OSError as e:
                    err = errno.errorcode.get(e.errno, e.errno)
                    break
                finally:
                    longest = max(longest, time.monotonic() - began)
            results.append((done, err, longest, time.monotonic()))

        def mount_proc():  # threads and resident MiB of the first mount's efs-fuse
            f = dict(l.split(':', 1) for l in Path(f'/proc/{m.p.pid}/status').read_text().splitlines() if ':' in l)
            return int(f['Threads']), int(f['VmRSS'].split()[0]) / 1024

        pt = threading.Thread(target=prober)
        pt.start()
        time.sleep(3)
        quiet = [s for s in samples]
        proc0 = mount_proc()
        slow(True)
        t0 = time.monotonic()
        wts = [threading.Thread(target=writer, args=(fd, n)) for n, fd in enumerate(fds)]
        for t in wts:
            t.start()
        for tick in range(int(window // 20)):  # live lines: a stalled prober never ends its call
            time.sleep(20)
            age = time.monotonic() - cur[0] if cur[0] else 0.0
            fails = [r for r in results if r[1]]
            print(f'{20 * (tick + 1)} s: {len([x for x in samples if x[0] >= t0])} probes finished, call in flight for {age:.1f} s; '
                  f'writers: {len(fails)} failed {sorted({r[1] for r in fails})}, {len(results) - len(fails)} finished', flush=True)
        proc1 = mount_proc()
        stop.set()
        during = [s for s in samples if s[0] >= t0]
        slow(False)
        pt.join(120)
        for t in wts:
            t.join()
        print(f'before the writers: {len(quiet)} probes, longest stat {max(s[1] for s in quiet):.3f} s, '
              f'longest open+read {max(s[2] for s in quiet):.3f} s', flush=True)
        if during:
            print(f'{writers} writers, {window:g} s window: {len(during)} probes, stat longest '
                  f'{max(s[1] for s in during):.2f} s median {statistics.median(s[1] for s in during):.3f} s; '
                  f'open+read longest {max(s[2] for s in during):.2f} s median '
                  f'{statistics.median(s[2] for s in during):.3f} s', flush=True)
        else:
            print(f'{writers} writers, {window:g} s window: no probe finished', flush=True)
        print(f'efs-fuse of the first mount: threads {proc0[0]} before, {proc1[0]} at the end of the window; '
              f'VmRSS {proc0[1]:.0f} MiB before, {proc1[1]:.0f} MiB at the end', flush=True)
        step = 20
        rows = []
        for lo in range(0, int(window) + step, step):
            part = [x for x in samples if lo <= x[0] - t0 < lo + step]
            if part:
                rows.append(f'{lo}-{lo + step} s: {len(part)} probes, longest stat {max(x[1] for x in part):.2f} s, '
                            f'open+read {max(x[2] for x in part):.2f} s')
        print('prober over time (probe start, from the first write): ' + '; '.join(rows), flush=True)
        fails = sorted((r[3] - t0, r[1]) for r in results if r[1])
        if fails:
            print(f'writers that failed: {len(fails)}; first at {fails[0][0]:.1f} s ({fails[0][1]}), '
                  f'last at {fails[-1][0]:.1f} s ({fails[-1][1]})', flush=True)
        ok = [r for r in results if r[1] is None]
        errs = sorted({r[1] for r in results if r[1]})
        print(f'writers: {len(ok)} of {writers} wrote all {PIECES} pieces; errno {errs or "none"}; longest write() '
              f'{max(r[2] for r in results):.1f} s', flush=True)
        for fd in fds:
            os.close(fd)
        for mount in (m, other):
            mount.close()
    finally:
        slow(False)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
