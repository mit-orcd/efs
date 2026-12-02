#!/usr/bin/env python3
"""K191 live: a write() whose append reservation has no answer fails EIO and leaves the file as it was.

One healthy cluster. Mount A write()s one chunk with O_APPEND while the member cannot complete that file's appends
(EFS_FAULT_APPEND_HOLD_FILE): its publications are answered BUSY and sent again. A second write() on the same descriptor
publishes the first before it reserves, so it waits; the test removes the hold HELD_S later. The second reservation reply
A gets is dropped (EFS_FAULT_APPEND_LOSE_EVERY=2, at most 1). Wanted: the second write() fails EIO after one sent
reservation, which A abandons, and another mount reads the first chunk and no NUL bytes.

K191's rule itself, that a call with under 1 s of its own time left sends no reservation, has no mounted way since K171:
a write() has no total. test_append_reserve_budget.py holds it with a caller's deadline.

A "SETUP:" failure means the forced state was not made and says nothing about the product. Needs
`make tests/faults/symlink-replay-client tests/faults/efsd efs-mgmt`; skipped (NOTRUN, exit 0) without them, /dev/fuse
or fusermount3.
"""
import errno, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok  # noqa: E402

k.FUSE = k.root / 'tests/faults/symlink-replay-client'  # the client with the RPC fault hooks
for binary in (EFSD, MGMT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K191 late reserve: NOTRUN (needs /dev/fuse, fusermount3 and tests/faults/symlink-replay-client)')
    sys.exit(0)

HEAD, BODY, HELD_S = 128 * 1024, 64 * 1024, 5.0
work = Path(tempfile.mkdtemp(prefix='efs-k191-', dir=os.environ.get('TMPDIR')))
hold = work / 'hold'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_APPEND_HOLD_FILE=str(hold))


def late_append(c):
    A = Mount(c, 1, 'a', env=dict(env, EFS_FAULT_APPEND_LOSE_EVERY='2', EFS_FAULT_APPEND_LOSE_MAX='1'))
    x = A.path / 'x'
    x.touch()
    head, body = b'h' * HEAD, b'b' * BODY
    a = os.open(x, os.O_WRONLY | os.O_APPEND)
    hold.write_text(str(os.fstat(a).st_ino))
    assert os.write(a, head) == HEAD, 'SETUP: short first append'
    # The idle publication of the first append runs once, is refused and gives up; the next write() publishes it.
    A.wait_log(r'append-idle-publish ino=\d+ rc=-?\d+ retained', timeout=15)
    answer = []

    def append():
        t = time.monotonic()
        try:
            answer.append((os.write(a, body), time.monotonic() - t))
        except OSError as e:
            answer.append((errno.errorcode.get(e.errno, str(e.errno)), time.monotonic() - t))
    th = threading.Thread(target=append, daemon=True)
    th.start()
    time.sleep(HELD_S)
    assert not answer, f'SETUP: the second write() answered before the release: {answer}'
    hold.unlink()
    th.join(30)
    assert answer, 'write() did not answer 30 s after the release'
    got, seconds = answer[0]
    bad = []
    print(f'write() answered {got} after {seconds:.2f} s', flush=True)
    if got != 'EIO':
        bad.append(f'write() answered {got} after {seconds:.2f} s, want EIO')
    try:
        os.close(a)
    except OSError as e:
        bad.append(f'close(): {errno.errorcode.get(e.errno, e.errno)}')
    B = Mount(c, 2, 'b', env=env)  # a second client: only what the cluster holds
    data = (B.path / 'x').read_bytes()
    zeros = [(m.start(), len(m.group())) for m in re.finditer(rb'\x00+', data)]
    print(f'another mount reads {len(data)} bytes, NUL runs (offset, length) {zeros}', flush=True)
    if data != head:
        bad.append(f'after the failed write() the file is {len(data)} bytes with NUL runs {zeros}, want {HEAD} bytes')
    sent = len(re.findall(r'append-reserve fault ', A.text()))
    holes = len(re.findall(r'append-abandon .*retired=1', A.text()))
    if sent != 1 or holes != 1:
        bad.append(('' if sent else 'SETUP: ') + f'A lost {sent} reservation replies and abandoned {holes}, want 1 and 1')
    B.close()
    A.close()
    return bad


c = Cluster(work, 'k191', [1, 2, 3], env)
try:
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
    except Exception as e:
        raise AssertionError(f'SETUP: cluster: {e!r}') from e
    bad = late_append(c)
finally:
    hold.unlink(missing_ok=True)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, 'K191 late reserve FAIL:\n' + '\n'.join(bad)
print('K191 late reserve: PASS')
