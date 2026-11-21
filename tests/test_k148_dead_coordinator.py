#!/usr/bin/env python3
"""K148: a REPORT retried after its coordinator was SIGKILLed between the
PREPAREs and the DECIDE of its barrier-retirement transaction must not wait
for the 5 s recovery age gate.

Three tests/faults/efsd daemons on loopback (tests/k33_daemons.py), one
efs-fuse mount. One writer appends 4 KiB records to an O_APPEND file and
fsyncs every FSYNC_EVERY records. EFS_FAULT_RETIRE_PARK (a file, armed
here) parks the next barrier retirement after its PREPAREs, before its
DECIDE, creating <file>.ready. The test SIGKILLs the parked coordinator and
disarms, then keeps writing. On the base the retried REPORT meets the dead
coordinator's intents and answers BUSY until `txn-recover ... -> ABORT` at
age >= 5 s; on the fixed branch the retry resolves them at once (a
transaction older than one election timeout whose issuer the group leader
hears nothing from).

Asserts: every write and fsync succeeds; the slowest fsync after the kill is
within BOUND_S (A11, 3 s per leader change); no recovery-scan resolution at
age >= 4 s; the record set is exact. Skipped (NOTRUN, exit 0) without
/dev/fuse, fusermount3 or efs-fuse. EFS_K148_KEEP=1 keeps the work directory.
"""
import os, re, shutil, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / 'live'))
from k33_daemons import Cluster, EFSD, MGMT, Mount, fuse_ok  # noqa: E402
from append_failover import REC, body, verify  # noqa: E402

for b in (EFSD, MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K148 dead coordinator: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
FSYNC_EVERY = 4
BOUND_S = 3.0
t0 = time.time()
work = Path(tempfile.mkdtemp(prefix='efs-k148-', dir=os.environ.get('TMPDIR')))
park = work / 'retire-park'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
env['EFS_TRANSPORT'] = 'tcp'
c = mnt = None
acked, errors, fsyncs = [], [], []   # fsyncs: (wall start, seconds)
stop = threading.Event()


def writer(path):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    seq = 0
    while not stop.is_set():
        try:
            if os.write(fd, body(0, seq)) == REC:
                acked.append(seq)
            else:
                errors.append(f'short write seq={seq}')
        except OSError as e:
            errors.append(f'write seq={seq} errno={e.errno}')
        seq += 1
        if seq % FSYNC_EVERY == 0:
            b, w = time.monotonic(), time.time()
            try:
                os.fsync(fd)
            except OSError as e:
                errors.append(f'fsync seq={seq} errno={e.errno}')
            fsyncs.append((w, time.monotonic() - b))
    try:
        os.fsync(fd)
        os.close(fd)
    except OSError as e:
        errors.append(f'final fsync errno={e.errno}')


try:
    c = Cluster(work, 'c', [1, 2, 3], env)
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    mnt = Mount(c, 3, 'mnt')
    path = mnt.path / 'append.dat'
    path.write_bytes(b'')
    park.write_text('armed\n')
    wt = threading.Thread(target=writer, args=(str(path),), daemon=True)
    wt.start()
    ready = Path(str(park) + '.ready')
    end = time.time() + 60
    while time.time() < end and not ready.exists():
        time.sleep(0.02)
    assert ready.exists(), 'no barrier retirement parked after its PREPAREs'
    coord = next(i for i in (1, 2, 3) if 'K148 fault: retirement parked' in c.log(i))
    c.expect_exit(coord)
    kp = c.procs[coord]
    os.kill(kp.pid, signal.SIGKILL)
    kp.wait(timeout=30)
    c.procs.pop(coord)
    t_kill = time.time()
    park.unlink()
    print(f'[k148] node {coord} SIGKILLed between PREPARE and DECIDE', flush=True)
    end = time.time() + 120   # three fsyncs after the kill; the base's first one takes 7 s
    while time.time() < end and sum(1 for w, d in fsyncs if w + d >= t_kill) < 3:
        time.sleep(0.05)
    stop.set()
    wt.join(timeout=120)
    assert not wt.is_alive(), 'writer still running'
    assert not errors, f'writer errors: {errors[:5]}'
    after = [d for w, d in fsyncs if w + d >= t_kill]
    slow = max(after, default=0)
    assert after and slow <= BOUND_S, f'slowest fsync across the kill {slow:.2f} s > {BOUND_S} s'
    gate = [(i, l) for i in (1, 2, 3) if i != coord for l in c.log(i).splitlines()
            if (m := re.search(r'txn-recover .*age=([0-9.]+)s -> ', l)) and float(m.group(1)) >= 4.0]
    assert not gate, f'intents reached the recovery age gate: {gate[:3]}'
    ok, summary = verify(path, {0: acked}, {})
    assert ok, f'record set: {summary}'
    print(f'K148 dead coordinator: PASS, slowest fsync across the kill {slow:.2f} s '
          f'(bound {BOUND_S} s), {len(acked)} records exact ({time.time() - t0:.1f} s)')
finally:
    stop.set()
    park.unlink(missing_ok=True)
    if mnt:
        mnt.close()
    if c:
        c.stop_all()
    if os.environ.get('EFS_K148_KEEP'):
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
