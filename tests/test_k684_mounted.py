#!/usr/bin/env python3
"""K684, mounted: a read() of stored bytes waits for a metadata server that is slow with the file's size.

usage: test_k684_mounted.py [TREE]   (TREE: built with make efsd efs-fuse efs-mgmt tests/faults/efsd)

Three loopback members. The members hold every size request after its row read while the gate exists
(EFS_FAULT_STAT_LANES_HOLD_FILE, the fault build); fragments and everything else are served. Mount w writes the files,
mount r reads. "alone": only r has the file open. "shared": w also holds it open for writing. Cases per kind:
  "cached": r has read the file once before, so the read() starts on the path that answers from the read cache.
  back    the answer is 20 s late: read() returns the bytes.
  never   no answer: read() fails with EIO after about 30 s (D64).
Each case prints how many requests were held: a case in which none was held is not a result (FAIL)."""
import errno
import hashlib
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import k33_daemons as k

here = Path(__file__).resolve().parent
tree = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent).resolve()
k.EFSD, k.FUSE, k.MGMT = tree / 'tests/faults/efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
if not k.EFSD.exists() or not k.fuse_ok():
    print('NOTRUN: K684 mounted cell needs FUSE and make efsd efs-fuse efs-mgmt tests/faults/efsd')
    raise SystemExit(0)

SIZE = 128 * 1024 * 12
work = Path(tempfile.mkdtemp(prefix='efs-k684m-', dir=os.environ.get('TMPDIR')))
stores = Path(tempfile.mkdtemp(prefix='efs-k684m-n-', dir=os.environ.get('EFS_STORE_ROOT') or work))
gate = str(work / 'gate')
env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp')
k.HOST = env.get('EFS_TEST_HOST', k.HOST)
c = k.Cluster(work, 'c', [1, 2, 3], env)
# open() first, then wait for a line: the hold starts after the open, so only the read() meets it.
READER = r'''
import os, sys, time, hashlib
fd = os.open(sys.argv[1], os.O_RDONLY)
if sys.argv[3] == 'cached':
    os.pread(fd, int(sys.argv[2]), 0)
print('open', flush=True); sys.stdin.readline(); start = time.monotonic()
try:
    out = hashlib.sha256(os.pread(fd, int(sys.argv[2]), 0)).hexdigest()
except OSError as e:
    out = 'errno %d' % e.errno
print(out, '%.1f' % (time.monotonic() - start), flush=True)
'''


def held():
    return sum(c.log(i).count('EFS_FAULT_STAT_LANES_HOLD_FILE held') for i in (1, 2, 3))


def release():
    if os.path.exists(gate):
        fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK)
        os.unlink(gate)
        os.close(fd)


def main():
    red, mounts = [], []
    try:
        for i in (1, 2, 3):
            c.start(i, join=1 if i > 1 else None, store=str(stores / ('n%d' % i)),
                    extra_env={'EFS_FAULT_STAT_LANES_HOLD_FILE': gate})
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        w = k.Mount(c, 1, 'w', env=env)
        mounts = [w]
        data = {}
        for n in ('alone-back', 'alone-never', 'shared-back', 'shared-never', 'cached-back'):
            data[n] = os.urandom(SIZE)
            with open(w.path / n, 'wb') as f:
                f.write(data[n])
                os.fsync(f.fileno())
        r = k.Mount(c, 2, 'r', env=env)
        mounts.append(r)
        for n in data:
            other = os.open(w.path / n, os.O_RDWR) if n.startswith('shared') else None
            if other is not None:
                os.pwrite(other, data[n][:4096], 0)
                os.fsync(other)
            p = subprocess.Popen([sys.executable, '-c', READER, str(r.path / n), str(SIZE), n.split('-')[0]], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True, **k.NO_COPY)
            assert p.stdout.readline().strip() == 'open'
            time.sleep(3)  # past what the open left cached
            before = held()
            os.mkfifo(gate)
            p.stdin.write('\n')
            p.stdin.flush()
            if n.endswith('back'):
                time.sleep(20)
                release()
            try:
                out = p.communicate(timeout=90)[0].split()
            finally:
                release()
            what, took = ' '.join(out[:-1]), float(out[-1])
            if n.endswith('back'):
                ok = what == hashlib.sha256(data[n]).hexdigest() and 19 <= took < 45
            else:
                ok = what == 'errno %d' % errno.EIO and 28 <= took < 60
            count = held() - before
            ok = ok and count > 0
            print('%s: %s after %.1f s, %d requests held: %s' % (n, what[:16], took, count, 'PASS' if ok else 'FAIL'),
                  flush=True)
            if not ok:
                red.append(n)
            if other is not None:
                os.close(other)
            time.sleep(3)
    finally:
        release()
        for m in reversed(mounts):
            m.close()
        c.stop_all()
    print('K684 mounted: ' + ('FAIL ' + ', '.join(red) if red else 'PASS'))
    return 1 if red else 0


if __name__ == '__main__':
    raise SystemExit(main())
