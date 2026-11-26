#!/usr/bin/env python3
"""K171: close() of a file whose held-unit flush outlasts 8 s succeeds while its PUTs are being acknowledged.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1. Descriptor A
writes 96 KiB across the first two chunks (both partial, so the reclaim thread leaves them to close). Every
member then answers a fragment PUT only after K171_SLOW_MS (10000: EFS_FAULT_DEST_FILE `slow:<ms> put`). A is
closed; K171_REWRITE_S (3) later, while that flush waits, descriptor B writes the same range, so the close's
REPORT holds the unit and flushes it again. That second flush alone outlasts 8 s and fits close's 30 s.
devel: close returns EIO, `report-sync-fail ... stage=held-unit-flush ... rc=-13`. Fixed: close succeeds.
A close shorter than two PUT delays did not reach the held-unit leg: that fails as a setup failure.

With the argument `guard`: only node 3 is slow (120000 ms), so two acknowledgements arrive at once and close
succeeds after the 2 s drain with a degraded stripe. A guard for both builds, not a reproducer of K171.
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse. K171_KEEP=1 keeps the work directory.
Run by hand on a Linux host: not yet in make test-long."""
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

OFF, LEN = 80 * 1024, 96 * 1024
SLOW_MS = int(os.environ.get('K171_SLOW_MS', 10000))
REWRITE_S = float(os.environ.get('K171_REWRITE_S', 3))
GUARD = sys.argv[1:] == ['guard']


def set_fault(path, line):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(line + '\n')
    tmp.rename(path)


def main():
    for b in (k.EFSD, k.MGMT):
        if not b.exists():
            sys.exit(f'{b} missing: run make first')
    if not k.fuse_ok():
        print('K171 close slow PUT: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
        return
    work = Path(tempfile.mkdtemp(prefix='efs-k171-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    faults = {i: work / f'fault-n{i}' for i in (1, 2, 3)}
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = False
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'mnt')
        path = m.path / 'f'
        a = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        b = os.open(path, os.O_WRONLY)
        for i in ((3,) if GUARD else (1, 2, 3)):
            set_fault(faults[i], f'slow:{120000 if GUARD else SLOW_MS} put')
        first, second = os.urandom(LEN), os.urandom(LEN)
        assert os.pwrite(a, first, OFF) == LEN
        result = {}

        def close_a():
            t0 = time.monotonic()
            try:
                os.close(a)
                result['errno'] = 0
            except OSError as e:
                result['errno'] = e.errno
            result['s'] = time.monotonic() - t0

        th = threading.Thread(target=close_a)
        th.start()
        want = first
        if not GUARD:
            time.sleep(REWRITE_S)  # inside the first PUT delay: the second write must meet a flush in flight
            assert th.is_alive(), f'setup: close ended before the second write ({result})'
            t0 = time.monotonic()
            assert os.pwrite(b, second, OFF) == LEN
            print(f'second write took {time.monotonic() - t0:.2f} s', flush=True)
            want = second
        th.join(timeout=60 * k.SLOW)
        assert not th.is_alive(), 'close did not return'
        print(f'close: errno={result["errno"]} after {result["s"]:.1f} s', flush=True)
        lines = [s for s in m.text().splitlines() if 'report-sync-fail' in s or 'dcache-flush-fail' in s]
        print('\n'.join(lines), flush=True)
        for f in faults.values():
            if f.exists():
                f.unlink()
        assert result['errno'] == 0, f'close failed with errno {result["errno"]}'
        assert not lines, 'a flush failed behind a successful close'
        if not GUARD:
            assert result['s'] >= 1.8 * SLOW_MS / 1000, \
                f'setup: the held-unit leg was not reached (close took {result["s"]:.1f} s, one PUT delay)'
        os.close(b)
        other = k.Mount(c, 2, 'other')
        got = (other.path / 'f').read_bytes()
        assert got == bytes(OFF) + want, f'second mount read {len(got)} bytes, not the written ones'
        print(f'K171 close slow PUT{" (guard)" if GUARD else ""}: PASS', flush=True)
        ok = True
    finally:
        for f in faults.values():
            if f.exists():
                f.unlink()
        c.stop_all()
        if ok and not os.environ.get('K171_KEEP'):
            shutil.rmtree(work)
        else:
            print(f'kept {work}', file=sys.stderr)


main()
