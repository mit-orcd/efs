#!/usr/bin/env python3
"""Live check: a refused full-chunk PUT must stay retryable.

Three efsd members (the EFS_FAULTS build, tests/faults/efsd) on loopback. Every
member refuses fragment PUTs (EFS_FAULT_DEST_FILE, `refuse put`) while the file
exists. One mount writes a 128 KiB file (one full chunk) and fsyncs: the PUT is
refused, fsync must fail. The fault is removed, the same mount fsyncs again and
closes. A fresh mount on another member must then read the exact bytes.
Prints PASS/FAIL and exits 1 on FAIL. Needs /dev/fuse, make test-bins.
Run from the repo root: TMPDIR=<dir> python3 scripts/evidence/hc/put_refused_full_retry.py
"""
import os, sys, tempfile, threading
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, EFSD, Mount, fuse_ok, payload  # noqa: E402

if not EFSD.exists() or not fuse_ok():
    sys.exit('NOTRUN: efsd or fuse missing')
work = Path(tempfile.mkdtemp(prefix='efs-hc-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
fault = work / 'dest-fault'
c = Cluster(work, 'hc', [1, 2, 3], env)
fx = {'EFS_FAULT_DEST_FILE': str(fault)}
verdict = 'FAIL'
mode = sys.argv[1] if len(sys.argv) > 1 else 'fsync'   # fsync | unmount
HOLD_S = 3.0
try:
    c.start(1, extra_env=fx)
    c.start(2, join=1, extra_env=fx)
    c.start(3, join=1, extra_env=fx)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    reclaim = mode == 'reclaim'
    # reclaim: a 1 MiB cache limit makes the background reclaim flush (the
    # have_only=0 path) meet the refusal while 4 MiB are written.
    a = Mount(c, 1, 'mnt-a', env=dict(c.env, EFS_DCACHE_BYTES='1048576') if reclaim else None)
    data = payload('hc-full', (4096 if reclaim else 128) * 1024)
    fault.write_text('refuse put\n')
    fd = os.open(a.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    assert os.write(fd, data) == len(data)
    first = second = 'skipped'
    if mode in ('fsync', 'reclaim'):
        try:
            os.fsync(fd)
            first = 'ok'
        except OSError as e:
            first = f'errno {e.errno}'
        fault.unlink()
        try:
            os.fsync(fd)
            second = 'ok'
        except OSError as e:
            second = f'errno {e.errno}'
        os.close(fd)
        a.close()
    else:
        # unmount: the final flush (efs_dcache_flush_all, have_only=0) meets
        # the refusal; the fault ends HOLD_S later, while the unmount retries.
        try:
            os.close(fd)   # the per-inode flush meets the refusal: EIO expected
        except OSError as e:
            first = f'close errno {e.errno}'
        threading.Timer(HOLD_S, lambda: fault.unlink()).start()
        a.close()
    b = Mount(c, 2, 'mnt-b')
    try:
        got = (b.path / 'f').read_bytes()
    except OSError as e:
        got = f'read errno {e.errno}'.encode()
    ok = got == data
    print(f'fsync under refusal: {first}; fsync after restore: {second}; '
          f'read back {"exact" if ok else f"WRONG ({len(got)} B, nonzero {sum(1 for x in got if x)})"}')
    verdict = 'PASS' if ok else 'FAIL'
    b.close()
finally:
    c.stop_all()
print(verdict)
sys.exit(0 if verdict == 'PASS' else 1)
