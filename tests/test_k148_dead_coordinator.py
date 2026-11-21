#!/usr/bin/env python3
"""K148: a REPORT retried after its coordinator was SIGKILLed between the
PREPAREs and the DECIDE of its barrier-retirement transaction must not wait
for the 5 s recovery age gate.

Three tests/faults/efsd daemons on loopback (tests/k33_daemons.py), one
efs-fuse mount. Four writers append 8 records each to one O_APPEND file,
fsync and close, so four lanes' barriers remain and no reservation is open.
EFS_FAULT_RETIRE_PARK (a file, armed here) parks the next barrier retirement
after its PREPAREs, before its DECIDE, creating <file>.ready. A reopened
descriptor writes one record and fsyncs; its REPORT parks. The test SIGKILLs
the parked coordinator and disarms. On the base the retried REPORT meets the
dead coordinator's intents and answers BUSY until the recovery scan aborts
them at age 5 s or more (8 to 10 s fsync); on the fixed branch the retry
resolves them as soon as the group leader has heard nothing from the issuer
for an election timeout (0.7 to 1.9 s over ten runs).

Asserts: no write or fsync fails; the fsync across the kill is within
BOUND_S (A11, 3 s per leader change); no recovery-scan resolution at age 4 s
or more; the record set is exact. Skipped (NOTRUN, exit 0) without /dev/fuse,
fusermount3 or efs-fuse. EFS_K148_KEEP=1 keeps the work directory.
"""
import multiprocessing as mp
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
WRITERS = 4
PER = 8
BOUND_S = 3.0
t0 = time.time()
work = Path(tempfile.mkdtemp(prefix='efs-k148-', dir=os.environ.get('TMPDIR')))
park = work / 'retire-park'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
env['EFS_TRANSPORT'] = 'tcp'
env['EFS_FAULT_RETIRE_PARK'] = str(park)
c = mnt = None


def writer(index, path, q):
    # appends, fsyncs and closes: no reservation of this writer stays open, its lane's barrier does
    acked, errors = [], []
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND)
        for seq in range(PER):
            if os.write(fd, body(index, seq)) != REC:
                errors.append(f'short write seq={seq}')
            acked.append(seq)
        os.fsync(fd)
        os.close(fd)
    except OSError as e:
        errors.append(f'errno={e.errno}')
    q.put(dict(writer=index, acked=acked, errors=errors))


def refsync(path, out):
    # a reopened descriptor's fsync REPORTs a file with no open reservation: it ends in the barrier retirement
    b, w = time.monotonic(), time.time()
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND)
        os.write(fd, body(WRITERS, 0))
        os.fsync(fd)
        os.close(fd)
    except OSError as e:
        out.append(f'refsync errno={e.errno}')
    out.append(time.monotonic() - b)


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
    ctx = mp.get_context('fork')
    q = ctx.Queue()
    procs = [ctx.Process(target=writer, args=(i, str(path), q)) for i in range(WRITERS)]
    for p in procs:
        p.start()
    results = [q.get(timeout=120) for _ in procs]
    for p in procs:
        p.join(timeout=60)
    errors = [e for r in results for e in r['errors']]
    assert not errors, f'writer errors: {errors[:5]}'
    park.write_text('armed\n')
    out = []
    wt = threading.Thread(target=refsync, args=(str(path), out), daemon=True)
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
    park.unlink()
    print(f'[k148] node {coord} SIGKILLed between PREPARE and DECIDE', flush=True)
    wt.join(timeout=120)
    assert not wt.is_alive(), 'fsync still running'
    assert len(out) == 1, f'refsync: {out}'
    slow = out[0]
    assert slow <= BOUND_S, f'fsync across the kill took {slow:.2f} s > {BOUND_S} s'
    acked = {r['writer']: r['acked'] for r in results}
    acked[WRITERS] = [0]
    gate = [(i, l) for i in (1, 2, 3) if i != coord for l in c.log(i).splitlines()
            if (m := re.search(r'txn-recover .*age=([0-9.]+)s -> ', l)) and float(m.group(1)) >= 4.0]
    assert not gate, f'intents reached the recovery age gate: {gate[:3]}'
    ok, summary = verify(path, acked, {})
    assert ok, f'record set: {summary}'
    print(f'K148 dead coordinator: PASS, slowest fsync across the kill {slow:.2f} s '
          f'(bound {BOUND_S} s), {sum(map(len, acked.values()))} records exact ({time.time() - t0:.1f} s)')
finally:
    park.unlink(missing_ok=True)
    if mnt:
        mnt.close()
    if c:
        c.stop_all()
    if os.environ.get('EFS_K148_KEEP'):
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
