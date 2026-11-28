#!/usr/bin/env python3
"""K192: a burst of mknod() calls for new regular files succeeds; mknod() never answers ENOMEM for it.

Three private TCP members, tests/faults/efsd with no fault or hold armed (`make tests/faults/efsd efs-fuse`), one new
FUSE mount (so a new client) per case, calls with no pause between them. Every call must succeed, and the directory
must then list exactly the names made, each of the type made.

  one    one thread, 600 mknod() of new regular files
  eight  8 threads, 600 mknod() between them
  other  8 threads, 200 each of mkdir(), symlink() and link()

usage: test_k192_mknod_burst.py [one] [eight] [other]   (default: all). Prints one line per case and call.
Exit 0: PASS. In `make test-long`.
"""
import errno
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import threading
import time
import k33_daemons as k

MKNODS, OTHERS = 600, 200  # both past the client's 128 pending-create slots
BURST_S = 25  # under the test's 30 s budget row; a hung burst ends the run


def burst(calls, threads, call):
    """call(n) for n in range(calls) on `threads` threads; a thread stops at its first error.
    Returns (succeeded names, errno names, seconds)."""
    done, failed = [], []

    def run(first):
        for n in range(first, calls, threads):
            try:
                call(n)
            except OSError as e:
                failed.append(errno.errorcode.get(e.errno, str(e.errno)))
                return
            done.append(n)

    begun = time.monotonic()
    workers = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(threads)]
    for w in workers:
        w.start()
    for w in workers:  # one deadline for all of them
        w.join(max(0, begun + BURST_S - time.monotonic()))
    assert not any(w.is_alive() for w in workers), f'the burst did not end within {BURST_S} s'
    return done, failed, time.monotonic() - begun


def run_case(case, m, problems):
    def one_burst(name, calls, threads, call, is_type):
        d = m.path / f'{case}-{name}'
        d.mkdir()
        done, failed, took = burst(calls, threads, lambda n: call(d, n))
        line = f'K192 {case} {name}: {len(done)} of {calls} succeeded, errors {sorted(failed)}, {took:.2f}s'
        print(line, flush=True)
        if len(done) != calls:
            problems.append(line)
        listed = set(os.listdir(d))
        missing = [n for n in done if f'f{n}' not in listed]
        assert not missing, f'{case} {name}: succeeded but not listed: {missing[:5]}'
        if not failed:
            assert len(listed) == calls, f'{case} {name}: {len(listed)} names listed'
        for n in done[::37]:
            assert is_type(os.lstat(d / f'f{n}').st_mode), f'{case} {name}: wrong type f{n}'

    def mknod(d, n):
        os.mknod(d / f'f{n}', stat.S_IFREG | 0o644)

    if case == 'one':
        one_burst('mknod', MKNODS, 1, mknod, stat.S_ISREG)
    elif case == 'eight':
        one_burst('mknod', MKNODS, 8, mknod, stat.S_ISREG)
    else:
        for i in range(8):  # one link source per thread: 8 threads linking one file serialize on its row
            (m.path / f'source{i}').write_bytes(b'')
        one_burst('mkdir', OTHERS, 8, lambda d, n: os.mkdir(d / f'f{n}'), stat.S_ISDIR)
        one_burst('symlink', OTHERS, 8, lambda d, n: os.symlink('target', d / f'f{n}'), stat.S_ISLNK)
        one_burst('link', OTHERS, 8, lambda d, n: os.link(m.path / f'source{n % 8}', d / f'f{n}'), stat.S_ISREG)


def main(argv):
    cases = argv or ['one', 'eight', 'other']
    assert set(cases) <= {'one', 'eight', 'other'}, __doc__
    work = Path(tempfile.mkdtemp(prefix='efs-k192-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    problems = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        for case in cases:
            m = k.Mount(c, 1, case)
            try:
                run_case(case, m, problems)
            finally:
                m.close()
        c.check_alive()
    except BaseException:
        print(f'K192 work {work}', flush=True)
        raise
    finally:
        c.stop_all()
    if problems:
        print(f'K192 work {work}', flush=True)
        print('K192 FAIL:\n  ' + '\n  '.join(problems))
        return 1
    shutil.rmtree(work)
    print('K192 PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
