#!/usr/bin/env python3
"""K211: a pwrite() on a file another live mount appends to, with its publication held between PREPARE and apply.

Three fault-build efsd on loopback, mounts A and B on two members, mount C reads. For each hold point a new file of
256 KiB: B opens it O_APPEND, A pwrite()s 512 KiB 1 MiB past the end and fsync()s (chunks of both metadata groups,
so the publication is a staged transaction); it parks
(EFS_FAULT_PUB_BARRIER) after its PREPAREs ("prepare", undecided) or after its commit ("commit", decided, no stage
applied). B then write()s 64 bytes. B's reservation would start at the old size, inside the bytes the publication
claims, and its bound would keep the commit from ever applying (the stuck state: both fsync() EIO after 30 s). So the
reservation is refused while the publication is held: the test releases the hold once a member has logged an aborted
transaction, and requires every write(), fsync() and close() to succeed and B's record to lie after A's bytes.

Without the rule B's write() returns while the publication is held, and the test fails there.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, re, shutil, sys, tempfile, threading, time, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, MGMT, FUSE, SLOW, Mount, fuse_ok  # noqa: E402

for b in (EFSD, MGMT, FUSE):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K211 append beside: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

KIB = 1024
BASE = 256 * KIB
FAR = BASE + 1024 * KIB  # A's offset: past the size, so its publication claims past B's start
ABORTED = re.compile(r'applied txn-decide coord=\d+ dec=2 rc=0')

work = Path(tempfile.mkdtemp(prefix='efs-k211-', dir=os.environ.get('TMPDIR')))
barrier = work / 'pub-barrier'
ready = work / 'pub-barrier.ready'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
env['EFS_RAFT_DBG'] = '1'  # the apply lines that show the refused reservation
env['EFS_FAULT_PUB_BARRIER'] = str(barrier)


def wait_for(what, cond, seconds=12):
    end = time.monotonic() + seconds * SLOW
    while not cond():
        assert time.monotonic() < end, f'{what} not seen within {seconds} s'
        time.sleep(0.01)


def started(fn):
    """fn() on a thread; out holds its result or the OSError."""
    out = []

    def run():
        try:
            out.append(fn())
        except OSError as e:
            out.append(e)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, out


def finished(who, call):
    t, out = call
    t.join(40 * SLOW)
    assert not t.is_alive(), f'{who} did not return'
    assert not isinstance(out[0], OSError), f'{who}: {out[0]}'
    return out[0]


def one(c, A, B, C, stage):
    path = A.path / stage
    base = bytes(range(256)) * (BASE // 256)
    fa = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    assert os.pwrite(fa, base, 0) == BASE
    os.fsync(fa)
    fb = os.open(B.path / stage, os.O_WRONLY | os.O_APPEND)

    def aborts():
        return sum(len(ABORTED.findall(c.log(i))) for i in (1, 2, 3))
    before = aborts()
    barrier.write_text(stage + '\n')
    a_bytes, b_bytes = b'A' * (512 * KIB), b'B' * 64
    write_returned = threading.Event()

    def write_then_sync():
        count = os.pwrite(fa, a_bytes, FAR)
        write_returned.set()
        assert count == len(a_bytes)
        os.fsync(fa)
        return count

    a_write = started(write_then_sync)
    wait_for(f'A\'s publication parked at {stage}', ready.exists)
    # Both mounts already have the file open. The shared write itself must
    # wait for its publication, and fsync still owes the decided set.
    assert not write_returned.is_set(), f'A returned before its publication at {stage}'
    b_write = started(lambda: os.write(fb, b_bytes))
    wait_for('a refused reservation, or B\'s return', lambda: b_write[1] or aborts() > before)
    held = ready.exists()
    assert not b_write[1], f'B\'s write() returned while A\'s publication was held at {stage}: {b_write[1]}'
    assert held, f'the hold at {stage} ran out before the refusal'
    barrier.unlink()
    assert finished('A pwrite() then fsync()', a_write) == len(a_bytes)
    assert finished('B write()', b_write) == 64
    finished('B fsync()', started(lambda: os.fsync(fb)))
    os.close(fb)
    os.close(fa)
    want = base + bytes(FAR - BASE) + a_bytes + b_bytes
    got = (C.path / stage).read_bytes()
    assert got == want, f'{stage}: read {len(got)} bytes, want {len(want)}; first difference at ' \
        f'{next((i for i, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))}'
    print(f'[k211] held at {stage}: B refused until release, both fsync() 0, B after A', flush=True)


t0 = time.time()
c = None
mounts = []
try:
    c = Cluster(work, 'c', [1, 2, 3], env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    for i in (1, 2, 3):
        c.wait_log(i, r'formed: 3 members', timeout=60)
    mounts = [Mount(c, i, f'mnt{i}', env=env) for i in (1, 2, 3)]
    for stage in ('prepare', 'commit'):
        one(c, *mounts, stage)
    print(f'K211 append beside a held publication: PASS ({int(time.time() - t0)} s)')
except BaseException:
    traceback.print_exc()
    for m in mounts:  # the stuck state: flushes never end, so no clean unmount
        m.closing = True
        m.p.kill()
    raise
finally:
    if barrier.exists():
        barrier.unlink()
    for m in mounts:
        m.closing = True
        m.close()
    if c:
        c.stop_all()
shutil.rmtree(work, ignore_errors=True)  # reached on a pass only: a failed run keeps its logs
