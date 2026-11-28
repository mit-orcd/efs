#!/usr/bin/env python3
"""K110 (D42 F23 as amended): the final fsync after sequential SIGKILLs.

Three nodes, one mount. A file is written without fsync and every node's
durability barrier covers it. One member is SIGKILLed and restarted, then a second
is: each came back with a new PUT verifier, so before K110 the client counted
both nodes' fragments of the file lost (`LLD`) and the fsync failed with EIO.
Each restarted node now reports its predecessor's last completed barrier in
its COMMIT reply, and the client counts the fragments that barrier covered
durable. The fsync must succeed with no degraded mark, and the client must say
how many fragments the barrier history proved.

Before the first member restarts, a second file is written while it is down
(Task EY's DML stripes: one member's fragment missing, one covered by a
barrier, one durable) and the second member
is killed after the barrier: its fsync, and a later one, succeed too.
A fragment acknowledged after the barrier stays lost; that rule is checked on
the units (tests/test_data_commit.c, tests/test_store_durability.c) and with a
daemon crash in tests/test_k36_recovery.py step 4.
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, re, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, MGMT, Mount, fuse_ok, mgmt, payload  # noqa: E402

for b in (EFSD, MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K110 barrier history: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
work = Path(tempfile.mkdtemp(prefix='efs-k110-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
# More than one 128 KiB stripe: both restarted members must prove fragments.
# Large throughput fixtures only add data syncs to this history test.
SIZE = 128 * 1024 + 5
t0 = time.time()


def synced(c, i):
    """(fragments still unsynced, MiB acknowledged) summed over node i's roots."""
    rc, out = mgmt(c.env, 'sync-status', c.ep(i))
    unsynced = sum(int(n) for n in re.findall(r'unsynced=[\d.]+ MiB \((\d+) fragments', out))
    acked = sum(float(n) for n in re.findall(r'of ([\d.]+) MiB acked', out))
    return unsynced, acked


def wait_barrier(c, ids, timeout=60):
    """Every node acknowledged the file and a barrier made it durable."""
    end, last = time.time() + timeout, None
    while time.time() < end:
        last = {i: synced(c, i) for i in ids}
        if all(u == 0 and a > 0.0 for u, a in last.values()):
            return
        time.sleep(0.02)
    raise AssertionError(f'no barrier covered the file: {last}')


def verified(c, i, timeout=120):
    c.wait_log(i, r'recovery: verified in \d+ ms', timeout=timeout)


def up(c, i, timeout=90):
    c.wait_log(i, rf'raft-host: up raft_id={i - 1} n=3 formed', timeout=timeout)


c = Cluster(work, 'k110', [1, 2, 3], env)
fw = fx = None
try:
    c.start(1)
    # Avoid spending the join retry interval racing the seed's first listen.
    c.wait_log(1, r'node 1 listening on ')
    c.start(2, join=1)
    c.start(3, join=1)
    # The topology is fixed. Once both joiners registered, request the normal
    # operator form-now path rather than waiting the seed's quiet second.
    for i in (2, 3):
        c.wait_log(1, r'membership: joining store .* at %s waits for formation' % re.escape(c.ep(i)))
    rc, reply = mgmt(c.env, 'raft-mkfs', c.ep(1))
    print(reply, flush=True)
    # NOT_PRIMARY is expected before the first election; the formed logs
    # below are the hand-off. Every other command failure is an error.
    assert rc == 0 or re.search(r'raft-mkfs rc=-15\b', reply), reply
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    # Keep the already elected metadata leader as the survivor. The history
    # cases require two changed verifiers, not a leader transfer or heartbeat
    # aggregation before setup. Raft IDs are node IDs minus one in this cluster.
    end = time.monotonic() + 30
    while time.monotonic() < end:
        rc, status = mgmt(c.env, 'raft-status', c.ep(1))
        assert rc == 0, status
        m = re.search(r'group 2 hosted=1 role=\w+ leader=(-?\d+)', status)
        assert m, status
        if 0 <= int(m.group(1)) < 3:
            survivor = int(m.group(1)) + 1
            break
        c.check_alive()
    else:
        raise AssertionError('no metadata leader: ' + status)
    first, second = sorted(set((1, 2, 3)) - {survivor}, reverse=True)
    print('K110 roles: survivor=%d restarted=%d,%d' % (survivor, first, second), flush=True)
    # Keep both metadata groups on the survivor before creating data. The
    # history oracle needs two changed PUT verifiers, not a metadata election.
    while time.monotonic() < end:
        rc, status = mgmt(c.env, 'raft-status', c.ep(1))
        assert rc == 0, status
        g0 = re.search(r'group 0 hosted=1 role=\w+ leader=(-?\d+)', status)
        assert g0, status
        leader = int(g0.group(1))
        if leader == survivor - 1:
            break
        if 0 <= leader < 3:
            rc, reply = mgmt(c.env, 'raft-step-down', c.ep(leader + 1), '0', str(survivor))
            # BUSY means the target is catching up; NOT_PRIMARY means that
            # the local view has not yet observed the accepted transfer.
            assert rc == 0 or re.search(r'\brc=-(13|15)\b', reply), reply
        c.check_alive()
    else:
        raise AssertionError('group 0 did not move to survivor: ' + status)
    a = Mount(c, survivor, 'mnt-a')
    data = payload('W', SIZE)
    fw = open(a.path / 'W', 'wb+')
    fw.write(data)
    fw.flush()
    os.close(os.dup(fw.fileno()))  # FUSE FLUSH drains PUTs without fsync/COMMIT
    wait_barrier(c, (1, 2, 3))
    # Share the two restarts between W's LLD case and X's DML case.
    # W is covered on all three members before either restart. X is written
    # with the first member absent, then covered on the second before restart.
    c.stop(first, sig=signal.SIGKILL)
    before_x = a.logp.read_text().count('\n')
    data2 = payload('X', SIZE)
    fx = open(a.path / 'X', 'wb+')
    fx.write(data2)
    fx.flush()
    os.close(os.dup(fx.fileno()))  # keep the original descriptor, drain writes
    x_tail = ''.join(a.logp.read_text().splitlines(True)[before_x:])
    assert 'published degraded for rebuild on return' in x_tail, x_tail[-2000:]
    c.restart(first)
    up(c, first)
    verified(c, first)
    wait_barrier(c, (survivor, second))
    c.stop(second, sig=signal.SIGKILL)
    c.restart(second)
    up(c, second)
    verified(c, second)
    old = a.logp.read_text().count('\n')
    os.fsync(fw.fileno())   # OSError (EIO) before K110: two nodes' fragments were lost
    tail = ''.join(a.logp.read_text().splitlines(True)[old:])
    m = re.search(r'fsync: restarted members: (\d+) fragments proven by their barrier history, '
                  r'(\d+) lost', tail)
    assert m, ('the client did not count the barrier history', tail[-2000:])
    proven, lost = int(m.group(1)), int(m.group(2))
    assert proven >= 2 and lost == 0, (proven, lost, tail[-2000:])
    assert 'marked degraded' not in tail, ('a covered fragment was marked, not proven', tail[-2000:])
    assert (a.path / 'W').read_bytes() == data
    # X's missing fragment is covered by its publication's degraded mark;
    # the second member's fragment is proven by history. Both fsyncs succeed.
    old = a.logp.read_text().count('\n')
    for _ in range(2):   # the later fsync of the same stripes too, every member back
        os.fsync(fx.fileno())
    tail = ''.join(a.logp.read_text().splitlines(True)[old:])
    m2 = re.search(r'fsync: restarted members: (\d+) fragments proven by their barrier history, '
                   r'(\d+) lost', tail)
    assert m2 and int(m2.group(1)) >= 1 and int(m2.group(2)) == 0, (m2, tail[-2000:])
    assert 'need 2' not in tail, tail[-2000:]
    assert (a.path / 'X').read_bytes() == data2
    print(f'K110 barrier history: fsync after SIGKILL of node {first} then node {second} proves {proven} '
          f'fragments from the restarted members\' barriers (none lost, no degraded mark) '
          f'PASS ({time.time() - t0:.1f} s)')
finally:
    try:
        for f in (fw, fx):
            if f is not None:
                f.close()
    finally:
        # End the disposable fixture after the data assertions. Client/session
        # drain and orderly store shutdown are separate tests; neither is
        # needed to establish the history replies already checked above.
        for mount in list(c.mounts):
            mount.closing = True
            if mount.p.poll() is None:
                mount.p.kill()
            mount.p.wait()
            mount.close()
        for i in list(c.procs):
            c.stop(i, sig=signal.SIGKILL)
        c.stop_all()
