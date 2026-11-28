#!/usr/bin/env python3
"""K191 live: a write() that fails because its append reservation could only go out at the end of its deadline leaves
the file as it was.

One healthy cluster. Mount A write()s one chunk with O_APPEND while the member cannot complete that file's appends
(EFS_FAULT_APPEND_HOLD_FILE): its publications are answered BUSY and sent again. A second write() on the same descriptor
a second later publishes the first before it reserves, so it waits. The test removes the hold LEFT_S before that
write()'s 30 s deadline, which is the forced condition: the appender reaches its reservation with too little time left
for an answer. The second reservation reply A gets is dropped (EFS_FAULT_APPEND_LOSE_EVERY=2, at most 1), so if that
reservation is sent it has no answer and is abandoned. Wanted: the second write() fails EAGAIN, A sends no reservation
for it, and another mount reads the first chunk and nothing else. With the reservation sent (the build before K191): EIO,
the server resolves it as a hole, and the file grows by NULs.

The one wait on a clock is the forced condition itself. A "SETUP:" failure means that state was not made and says
nothing about the product. Needs `make tests/faults/symlink-replay-client tests/faults/efsd efs-mgmt`; skipped (NOTRUN,
exit 0) without them, /dev/fuse or fusermount3.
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

# The held publication is re-sent every 0.8 s (the RPC layer's longest BUSY pause) and the appender reaches its gate
# 0.1 s after the answer (the publication handoff): removing the hold 1.05 s early leaves 0.15 to 0.95 s at the gate in
# every phase of that schedule.
HEAD, BODY, WRITE_S, LEFT_S = 128 * 1024, 64 * 1024, 30.0, 1.05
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
    began = time.monotonic()
    th.start()
    time.sleep(max(0, began + WRITE_S - LEFT_S - time.monotonic()))
    assert not answer, f'SETUP: the second write() answered before the release: {answer}'
    hold.unlink()
    th.join(30)
    assert answer, 'write() did not answer 30 s after the release'
    got, seconds = answer[0]
    bad = []
    print(f'write() answered {got} after {seconds:.2f} s', flush=True)
    if got != 'EAGAIN':
        bad.append(f'write() answered {got} after {seconds:.2f} s, want EAGAIN')
    late = re.findall(r'append-late ino=\d+ len=\d+ left_ms=(\d+) sent=(\d)', A.text())
    print(f'append-late (left_ms, sent): {late}', flush=True)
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
    if sent or holes:
        bad.append(f'A sent {sent} reservation(s) and the server made {holes} hole(s), want none')
    # Not vacuous: the write() reached its reservation with time left and refused it for that reason.
    if not any(int(ms) > 0 and flag == '0' for ms, flag in late):
        bad.append(('' if bad else 'SETUP: ') + f'no "append-late ... sent=0" line with time left (lines: {late})')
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
