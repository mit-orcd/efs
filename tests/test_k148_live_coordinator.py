#!/usr/bin/env python3
"""K148 (review B1): a LIVE coordinator's parked barrier retirement is not
aborted by the dead-issuer assist.

Same cluster and park hook as tests/test_k148_dead_coordinator.py, but the
parked coordinator is not killed. While it is parked (undecided, intents held
on the shards) a second writer's REPORT meets those intents and retries BUSY,
which runs the assist on every retry; the parked node acks in every group, so
it is never silent and nothing may be recovered. After at least RETRIES such
retries the park is released: both fsyncs must succeed, no daemon may log a
`txn-recover` resolution, and the record set is exact. (The partial-silence
case, one group quiet and one acking, is the unit test
tests/test_k148_peer_silent.py: this hook cannot cut one group's acks.)
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
EFS_K148_KEEP=1 keeps the work directory."""
import multiprocessing as mp
import os, re, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / 'live'))
from k33_daemons import Cluster, EFSD, MGMT, Mount, fuse_ok  # noqa: E402
from append_failover import REC, body, verify  # noqa: E402

for b in (EFSD, MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K148 live coordinator: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
WRITERS = 4
PER = 8
RETRIES = 4
SPAN_S = 0.6   # > HOST_DEAD_AGE_NS (500 ms)
t0 = time.time()
work = Path(tempfile.mkdtemp(prefix='efs-k148l-', dir=os.environ.get('TMPDIR')))
park = work / 'retire-park'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
env['EFS_TRANSPORT'] = 'tcp'
env['EFS_FAULT_RETIRE_PARK'] = str(park)
c = mnt = mnt2 = None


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


def refsync2(path, out):
    # a positional write past the last record (no append reservation of its own) and an fsync: its REPORT carries
    # chunk records, so it reaches the barrier retirement and meets the parked coordinator's intents (BUSY)
    b = time.monotonic()
    try:
        fd = os.open(path, os.O_WRONLY)
        os.pwrite(fd, body(WRITERS + 1, 0), (WRITERS * PER + 1) * REC)
        os.fsync(fd)
        os.close(fd)
    except OSError as e:
        out.append(f'refsync2 errno={e.errno}')
    out.append(time.monotonic() - b)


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
    mnt2 = Mount(c, 2, 'mnt2')   # a second client: one client serializes the REPORTs of a file itself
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
    out2 = []
    wt2 = threading.Thread(target=refsync2, args=(str(mnt2.path / 'append.dat'), out2), daemon=True)
    wt2.start()
    pat = re.compile(r'^(\S+) raft-host: report resolve ino=\d+ rc=-13 why=retire')

    def stamps():
        out = []
        for i in (1, 2, 3):
            for ln in c.log(i).splitlines():
                m = pat.match(ln)
                if m:
                    out.append(time.mktime(time.strptime(m.group(1)[:19], '%Y-%m-%dT%H:%M:%S')) +
                               float(m.group(1)[19:-1] or 0))
        return sorted(out)

    # the retries must outlast HOST_DEAD_AGE_NS (500 ms): from then on every one runs the assist on a record old enough
    end = time.time() + 60
    while time.time() < end:
        t = stamps()
        if len(t) >= RETRIES and t[-1] - t[0] >= SPAN_S:
            break
        time.sleep(0.05)
    t = stamps()
    retries = len(t)
    assert retries >= RETRIES and t[-1] - t[0] >= SPAN_S, \
        f'the second REPORT did not retry past the dead-age threshold ({retries} BUSY retries, span {(t[-1] - t[0]) if t else 0:.2f} s)'
    park.unlink()   # release the live coordinator: its DECIDE COMMIT must go through
    wt.join(timeout=120)
    wt2.join(timeout=120)
    assert not wt.is_alive() and not wt2.is_alive(), 'an fsync is still running'
    assert out == [out[0]] and isinstance(out[0], float), f'parked fsync: {out}'
    assert len(out2) == 1 and isinstance(out2[0], float), f'second fsync: {out2}'
    recovered = [l for i in (1, 2, 3) for l in c.log(i).splitlines() if re.search(r'txn-recover .*-> ', l)]
    assert not recovered, f'a live coordinator\'s transaction was resolved by recovery: {recovered[:3]}'
    acked = {r['writer']: r['acked'] for r in results}
    acked[WRITERS] = [0]
    acked[WRITERS + 1] = [0]
    ok, summary = verify(path, acked, {})
    assert ok, f'record set: {summary}'
    print(f'K148 live coordinator: PASS, {retries} BUSY retries over {t[-1] - t[0]:.1f} s met the parked intents, nothing recovered, '
          f'fsyncs {out[0]:.2f} s and {out2[0]:.2f} s, {sum(map(len, acked.values()))} records exact ({time.time() - t0:.1f} s)')
finally:
    park.unlink(missing_ok=True)
    for m in (mnt2, mnt):
        if m:
            m.close()
    if c:
        c.stop_all()
    if os.environ.get('EFS_K148_KEEP'):
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
