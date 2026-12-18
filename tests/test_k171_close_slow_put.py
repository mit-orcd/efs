#!/usr/bin/env python3
"""K171: close() of a file whose held-unit flush outlasts 8 s succeeds while its PUTs are being acknowledged.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1. Descriptor A
writes 96 KiB across the first two chunks (both partial, so the reclaim thread leaves them to close). Every
member then answers a fragment PUT only after K171_SLOW_MS (10000: EFS_FAULT_DEST_FILE `slow:<ms> put`). A is
closed; once node 1 logs a PUT at the slow hook (that flush is in flight), descriptor B writes the same range,
so the close's REPORT holds the unit and flushes it again. The two chunks' PUTs run side by side (a pool worker and a pooled
connection per job, a server thread per connection), so each flush is one delay: more than the 8 s, and two of
them fit close's 30 s. One chunk would not do: a write inside one chunk registers no unit (`unit_range`).
Fixed build (no argument): close succeeds, and `CLOSE-PROF report_ms` (EFS_RPC_PROF) shows a flush inside the
REPORT; without one the held-unit leg was not reached and the run fails as a setup failure.
With the argument `devel` (the control, on a build without the fix): close must return EIO with
`report-sync-fail ... stage=held-unit-flush ... rc=-13`.

With the argument `guard`: only node 3 is slow (120000 ms), so two acknowledgements arrive at once and close
succeeds after the 2 s drain with a degraded stripe. A guard for both builds, not a reproducer of K171.
From the daemons' start on, the run has one bound (180 s times the harness's slow factor): a hung call is a failure.
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse. K171_KEEP=1 keeps the work directory.
Run by hand on a Linux host: not yet in make test-long."""
import errno
import os
import re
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
BOUND_S = 180
MODE = ' '.join(sys.argv[1:])
GUARD, DEVEL = MODE == 'guard', MODE == 'devel'


def set_fault(path, line):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(line + '\n')
    tmp.rename(path)


def run(c, faults):
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    m = k.Mount(c, 1, 'mnt', env={**c.env, 'EFS_RPC_PROF': '1'})
    path = m.path / 'f'
    a = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    b = os.open(path, os.O_WRONLY)
    # K236: a mount asks for a file's cache rights with its third data operation. Without them write() commits
    # inside the call and close() has nothing left to upload: two reads first, so A's write is cached.
    warm = os.open(path, os.O_RDONLY)
    for _ in range(2):
        os.pread(warm, 1, 0)
    os.close(warm)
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

    th = threading.Thread(target=close_a, daemon=True)
    th.start()
    want = first
    if not GUARD:
        # The hook logs before it sleeps, and a flush steals every dirty chunk before its first PUT.
        c.wait_log(1, r'EFS_FAULT_DEST_FILE slow:\d+ put')
        assert th.is_alive(), f'setup: close ended before the second write ({result})'
        t0 = time.monotonic()
        assert os.pwrite(b, second, OFF) == LEN
        print(f'second write took {time.monotonic() - t0:.2f} s', flush=True)
        want = second
    th.join()
    print(f'close: errno={result["errno"]} after {result["s"]:.1f} s', flush=True)
    lines = [s for s in m.text().splitlines() if 'report-sync-fail' in s or 'dcache-flush-fail' in s]
    print('\n'.join(lines), flush=True)
    for f in faults.values():
        if f.exists():
            f.unlink()
    if DEVEL:
        assert result['errno'] == errno.EIO, f'control: close returned errno {result["errno"]}, not EIO'
        assert any('stage=held-unit-flush' in x and 'rc=-13' in x for x in lines), \
            'control: EIO without the held-unit-flush rc=-13 line'
        print('K171 close slow PUT (devel control): PASS', flush=True)
        return
    assert result['errno'] == 0, f'close failed with errno {result["errno"]}'
    assert not lines, 'a flush failed behind a successful close'
    if not GUARD:
        report = [int(x) for x in re.findall(r'CLOSE-PROF .* report_ms=(\d+)', m.text())]
        print(f'close report_ms={report}', flush=True)
        assert report and max(report) >= 0.8 * SLOW_MS, \
            'setup: the held-unit leg was not reached (no PUT delay inside the REPORT)'
    os.close(b)
    other = k.Mount(c, 2, 'other')
    got = (other.path / 'f').read_bytes()
    assert got == bytes(OFF) + want, f'second mount read {len(got)} bytes, not the written ones'
    print(f'K171 close slow PUT{" (guard)" if GUARD else ""}: PASS', flush=True)


def main():
    if MODE not in ('', 'guard', 'devel'):
        sys.exit('usage: test_k171_close_slow_put.py [guard|devel]')
    for b in (k.EFSD, k.MGMT):
        if not b.exists():
            sys.exit(f'{b} missing: run make first')
    if not k.fuse_ok():
        print('K171 close slow PUT: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse): not a pass, exit 77')
        sys.exit(77)
    work = Path(tempfile.mkdtemp(prefix='efs-k171-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    faults = {i: work / f'fault-n{i}' for i in (1, 2, 3)}
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed = []

    def body():
        try:
            run(c, faults)
        except BaseException as e:
            failed.append(e)

    ok = False
    try:
        th = threading.Thread(target=body, daemon=True)  # daemon: a call hung in the mount cannot keep us alive
        th.start()
        th.join(BOUND_S * k.SLOW)
        assert not th.is_alive(), f'hung: no result within {BOUND_S * k.SLOW} s'
        if failed:
            raise failed[0]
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
