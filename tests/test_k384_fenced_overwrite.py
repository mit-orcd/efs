#!/usr/bin/env python3
"""K384 test gap: an fsynced overwrite of a published chunk survives writer SIGKILL once fenced.

Writer A (member 1) writes a 128 KiB file and fsyncs it (published). It overwrites the first 4 KiB
and calls fsync(); the fsync must return 0. A is SIGKILLed. The operator reads A's rights holder
(raft-rights-holder) and fences its session (raft-session fence), as docs/how-it-works operations
describe for a dead client. A fresh mount on member 3 then reads the 4 KiB range.

Verdict: NEW bytes = PASS. OLD bytes after fsync() returned 0 = FAIL (loss). No bytes within the
deadline = FAIL. The time from the fence's return to the first successful read is printed and must
be within FENCE_READ_S (D150 expects about 0.12 s; the bound is looser to allow for mount startup).
Plain build: uses the tree's efs-fuse and efsd, no EFS_FAULT hooks.
"""
import os, re, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import (Cluster, EFSD, FUSE, MGMT, SLOW, Mount, fuse_ok, mgmt)  # noqa: E402

CHUNK = 128 * 1024
OLD = b'o' * CHUNK
NEW = b'N' * 4096 + b'o' * (CHUNK - 4096)
FENCE_READ_S = 2.0 * SLOW
READ_DEADLINE_S = 60 * SLOW

for b in (EFSD, MGMT, FUSE):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K384 fenced overwrite: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

work = Path(tempfile.mkdtemp(prefix='efs-k384-fence-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = Cluster(work, 'c', (1, 2, 3), env)
a = m = None
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'a')
    path = a.path / 'f.dat'
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    os.write(fd, OLD)
    os.fsync(fd)
    assert os.pwrite(fd, NEW[:4096], 0) == 4096
    os.fsync(fd)  # must return 0: the overwrite is the thing under test
    a.closing = True
    a.p.send_signal(signal.SIGKILL)
    assert a.p.wait(timeout=30 * SLOW) == -signal.SIGKILL
    try:
        os.close(fd)
    except OSError:
        pass

    # operator: find the dead client's session on the file, then fence it (operations: raft-rights-holder, raft-session fence)
    rc, rights = mgmt(c.env, 'raft-rights-holder', c.ep(1), '4097')
    owner = re.search(r'owner uuid=([0-9a-f]{32}) epoch=\d+', rights)
    assert rc == 0 and owner, rights
    fence_rc, fence_out = mgmt(c.env, 'raft-session', c.ep(1), 'fence', owner[1])
    assert fence_rc == 0, fence_out
    t_fenced = time.monotonic()

    m = Mount(c, 3, 'r')
    deadline = t_fenced + READ_DEADLINE_S
    got, first_ok, last_err = None, None, None
    while time.monotonic() < deadline:
        try:
            got = (m.path / 'f.dat').read_bytes()
            first_ok = time.monotonic() - t_fenced
            break
        except OSError as exc:
            last_err = exc
            time.sleep(0.05)
    print(f'fence: {fence_out.strip()[:200]}')
    print(f'first successful read {first_ok if first_ok is None else round(first_ok, 3)} s after the fence')
    assert got is not None, f'no bytes within {READ_DEADLINE_S:.0f} s of the fence: {last_err!r}'
    assert first_ok <= FENCE_READ_S, f'first read {first_ok:.2f}s after fence, bound {FENCE_READ_S:.2f}s'
    if got[:4096] == OLD[:4096]:
        raise AssertionError('loss: fsync() returned 0 for the overwrite and the old bytes are read back')
    assert got[:4096] == NEW[:4096], f'neither old nor new bytes: {got[:16]!r}'
    print('PASS: the fenced fresh mount reads the new bytes')
finally:
    for mm in (m, a):
        if mm is not None:
            try:
                mm.close()
            except Exception:
                pass
    c.stop_all()
