#!/usr/bin/env python3
"""K152: two forwarded TXN_BATCHes of one fsync, each answered STALE after it applied, fail closed.

The REPORT runs on the member that leads neither group, so it forwards both groups' PREPARE batches. The client
sends a REPORT to the member that last answered it (K395), so member 1 leads both groups while the file is created
and written, and both move away before the fsync(). If the REPORT did not run on member 1, the run is NOTRUN.
EFS_FAULT_FWD_TXN_STALE is armed on both leaders: round 1 of the REPORT loop is refused by the first
batch's leader (the unit is aborted, nothing published), round 2 resends the same retained records
against an unchanged host view and is refused by the other leader. Two STALE rounds that send the same
records against the same pulled state are the constant refusal the REPORT loop's no-progress exit ends
(K122), so the first fsync returns EIO. The test proves the EIO is the clean abort of two refused units and nothing worse:
  - the mount logged report-no-progress and both leaders fired the fault;
  - both units were aborted whole: member 1's log shows two DECIDE ABORT and no DECIDE COMMIT, and once every member
    applied both units' RETIRE (off the fsync path, so not yet at the EIO) every member holds no intent, no staged
    publication and no chunk row, with no third REPORT sent that could have healed a leftover, and no member has
    logged a cleanup of its own (the decision sweeper's `txn-sweep`, the recovery scan's `txn-recover`);
  - D86: records refused for good are discarded with the EIO (two `report-stale retained=8` lines, then
    `report-refused-discard`): the next fsync (no fault armed) returns 0 and sends nothing, and the file reads as
    stored (empty);
  - the same bytes written again publish, and after it every member holds no intent and no staged publication,
    exactly the file's 8 chunk rows, and the members' key spaces are equal;
  - nothing reaches the sweeper or the recovery scan up to the end either;
  - a second mount, on another member, reads the exact bytes.
The file is written by a separate process. Every close of a copy of its descriptor is a FUSE FLUSH, which sends a
REPORT: a test process holding it would republish from each efs-mgmt child it starts, in the middle of its own read.
The fault answers STALE for a batch the leader applied OK; without the hook no path produces that (a
lost reply is a transport error, an apply wait that times out is BUSY, which resets the no-progress
compare), so this EIO is the designed fail-closed result: no write() was reported durable and then lost.
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import (Cluster, EFSD, MGMT, SLOW, Mount, assert_replicas_identical, fuse_ok,  # noqa: E402
                         kv_digest, payload, place_leaders)
from pub_unit_setup import forwardable  # noqa: E402

for b in (EFSD, MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K152 double stale: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
SIZE = 1024 * 1024
KIND_CHUNK, KIND_INTENT, KIND_PUB_STAGE = 4, 8, 52
work = Path(tempfile.mkdtemp(prefix='efs-k152-', dir=os.environ.get('TMPDIR')))
flags = work / 'flags'
flags.mkdir()
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_FAULT_FWD_TXN_STALE'] = str(flags)
env['EFS_RAFT_DBG'] = '1'   # the daemons log every applied DECIDE and every REPORT
t0 = time.time()
# Writes stdin's bytes, then one fsync per line read, answering with its errno; holds the file until stdin ends.
WRITER = '''import os, sys
data = sys.stdin.buffer.read(int(sys.argv[2]))
f = open(sys.argv[1], 'r+b')
f.write(data)
f.flush()
print('written', flush=True)
while sys.stdin.buffer.readline():
    try:
        os.fsync(f.fileno())
        print(0, flush=True)
    except OSError as e:
        print(e.errno, flush=True)
f.close()
'''


def held(c, nodes):
    """Per member and group: how many chunk rows, exclusive intents and staged publications it holds."""
    out = {}
    for i in nodes:
        for g in (0, 2):
            d = kv_digest(c, i, g)
            if d:
                out[i, g] = tuple(d['kinds'].get(k, (0, ''))[0] for k in (KIND_CHUNK, KIND_INTENT, KIND_PUB_STAGE))
    return out


def retired(n):
    """Log pattern: n RETIREs applied, after the first DECIDE ABORT, at that decision's coordinator shard. A RETIRE
    is off the fsync path (the finisher proposes it) and each member applies it on its own. One shard covers every
    unit of one file: host_pub_unit_txn orders the participants so that the txid hash picks the inode shard as
    coordinator. Were that to change, the wait for n would time out."""
    return (r'applied txn-decide coord=(\d+) dec=2 '
            r'(?:(?:(?!applied txn-retire coord=\1 rc=0)[\s\S])*applied txn-retire coord=\1 rc=0){%d}' % n)


def server_cleanup(c, nodes):
    """Lines of a member cleaning up after a transaction by itself: the decision sweeper or the recovery scan. Either
    would hide what the abort or the commit left undone."""
    return [ln for i in nodes for ln in c.log(i).splitlines() if re.search(r'raft-host: txn-(sweep|recover) ', ln)]


def fsync(w):
    w.stdin.write(b'\n')
    w.stdin.flush()
    return int(w.stdout.readline())


c = Cluster(work, 'c', [1, 2, 3], env)
writer = None
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    ids = [c.node_id(i) for i in (1, 2, 3)]
    # A REPORT runs on member 1 (the lowest id), so member 1 must lead neither group: it forwards both batches.
    place_leaders(c, 1)   # member 1 answers the mounts' first requests
    via, other = 1, 2
    m = Mount(c, via, 'mnt')
    m2 = Mount(c, other, 'mnt2')
    d = m.path / 'd'
    d.mkdir()
    name = next(n for n in (forwardable(d / f'f{k}') for k in range(256)) if n)
    data = payload('f', SIZE)
    members = [1, 2, 3]
    assert_replicas_identical(c)
    for nid in ids:
        (flags / f'stale-{nid}').write_text('1\n')
    writer = subprocess.Popen([sys.executable, '-c', WRITER, str(name), str(SIZE)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE)
    writer.stdin.write(data)
    writer.stdin.flush()
    assert writer.stdout.readline() == b'written\n'
    place_leaders(c, 2, groups=(0,))
    place = place_leaders(c, 3, groups=(2,))
    assert place == {0: ids[1], 2: ids[2]}, f'leaders are not on members 2 and 3: {place}'
    got = fsync(writer)
    ran = [c.log(i).count('raft-host: report count=8') for i in members]
    if not ran[0] or any(ran[1:]):
        print(f'K152 double stale: NOTRUN (the REPORT did not stay on member 1: REPORTs per member {ran}, '
              f'fsync errno {got})')
        sys.exit(0)
    assert got == 5, f'first fsync returned errno {got}, want EIO; place {place} ids {ids} ino {name.stat().st_ino}'
    fired = [i for i in (1, 2, 3) if 'fault: EFS_FAULT_FWD_TXN_STALE' in c.log(i)]
    assert len(fired) == 2 and via not in fired, f'the hook must fire on both leaders: {fired}; place {place}'
    assert 'report-no-progress' in m.text(), 'EIO without the no-progress exit:\n' + m.text()[-2000:]
    # Whole-unit abort, before anything heals it: a unit that committed on one group only would show 4 chunk
    # rows on a member, and leave intents or stages until the recovery scan.
    for i in members:
        c.wait_log(i, retired(2), timeout=10)
    assert_replicas_identical(c)
    now = held(c, members)
    assert all(v[1] == 0 and v[2] == 0 for v in now.values()), f'intents or stages left: {now}'
    assert all(v[0] == 0 for v in now.values()), f'chunk rows from a refused unit: {now}'
    assert c.log(1).count('raft-host: report count=8') == 2, 'a third REPORT ran before the read'
    swept = server_cleanup(c, members)   # after the reads: the line precedes anything the sweeper changes
    assert not swept, 'the server cleaned up, not the abort:\n' + '\n'.join(swept[:5])
    n1 = c.log(1)
    n1 = n1[n1.index('raft-host: report count=8'):]   # from the first REPORT of the file on
    ev = [m_.group(1) for m_ in re.finditer(r'applied txn-decide coord=\d+ dec=(\d)', n1)]
    assert ev[:2] == ['2', '2'], f'the two refused units were not both aborted before anything else: {ev}'
    stale = re.findall(r'report-stale: .* retained=(\d+)', m.text())
    assert stale[:2] == ['8', '8'], f'the records were not retained between the rounds: {stale}'
    for nid in ids:
        (flags / f'stale-{nid}').unlink(missing_ok=True)
    assert 'report-refused-discard ino=' in m.text(), 'the refused records were not discarded (D86)'
    got = fsync(writer)   # nothing is left of the refused write
    assert got == 0, f'second fsync returned errno {got}'
    writer.stdin.close()
    assert writer.wait() == 0, f'writer exited {writer.returncode}'
    assert c.log(1).count('raft-host: report count=8') == 2, 'refused records were sent again (D86)'
    assert name.read_bytes() == b'' and (m2.path / 'd' / name.name).read_bytes() == b'', 'refused bytes are visible'
    with open(name, 'r+b') as f:   # the file still publishes
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    assert sum(c.log(i).count('raft-host: report count=8') for i in members) >= 3, 'the rewrite sent no REPORT'
    assert name.read_bytes() == data, 'first mount reads other bytes'
    assert (m2.path / 'd' / name.name).read_bytes() == data, 'second mount reads other bytes'
    for i in members:
        c.wait_log(i, retired(3), timeout=10)   # the third unit's pin goes with its RETIRE
    assert_replicas_identical(c)
    final = held(c, members)
    assert all(v[1] == 0 and v[2] == 0 for v in final.values()), f'intents or stages left: {final}'
    assert all(sum(final[i, g][0] for g in (0, 2)) == 8 for i in members), f'not exactly the 8 chunk rows: {final}'
    swept = server_cleanup(c, members)
    assert not swept, 'the server cleaned up by itself:\n' + '\n'.join(swept[:5])
    print('first fsync EIO (both leaders fired, report-no-progress), refused bytes discarded, rewrite exact on both mounts, '
          'no intent or stage and exactly 8 chunk rows on every member PASS')
finally:
    if writer and writer.poll() is None:
        writer.kill()
        writer.wait()
    for mt in list(c.mounts):
        mt.close()
    c.stop_all()
    if sys.exc_info()[0] is not None or os.environ.get('EFS_K152_KEEP'):
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
print(f'K152 double stale: PASS ({time.time() - t0:.1f} s)')
