#!/usr/bin/env python3
"""K152: two forwarded TXN_BATCHes of one fsync, each answered STALE after it applied, fail closed.

The REPORT runs on the member that leads neither group, so it forwards both groups' PREPARE batches.
EFS_FAULT_FWD_TXN_STALE is armed on both leaders: round 1 of the REPORT loop is refused by the first
batch's leader (the unit is aborted, nothing published), round 2 resends the same retained records
against an unchanged host view and is refused by the other leader. Two STALE rounds that send the same
records against the same pulled state are the constant refusal the REPORT loop's no-progress exit ends
(K122), so the first fsync returns EIO. The test proves the EIO is the clean abort of two refused units and nothing worse:
  - the mount logged report-no-progress and both leaders fired the fault;
  - both units were aborted whole: member 1's log shows two DECIDE ABORT (and RETIRE) and no DECIDE COMMIT between the
    two refusals, and right after the EIO every member holds no intent or stage and 0 or all 8 chunk rows (never a
    half-applied unit, which the later publication would heal);
  - the records are retained: the mount republishes them at once (a third REPORT reaches the server, after two
    `report-stale retained=8` lines) and nothing reaches the recovery scan;
  - after the next fsync (no fault armed) succeeds, every member holds no intent and no staged publication,
    exactly the file's 8 chunk rows, and the members' key spaces are equal;
  - a second mount, on another member, reads the exact bytes.
The fault answers STALE for a batch the leader applied OK; without the hook no path produces that (a
lost reply is a transport error, an apply wait that times out is BUSY, which resets the no-progress
compare), so this EIO is the designed fail-closed result, not a lost write.
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, re, shutil, sys, tempfile, time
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


def held(c, nodes):
    """Per member and group: how many chunk rows, exclusive intents and staged publications it holds."""
    out = {}
    for i in nodes:
        for g in (0, 2):
            d = kv_digest(c, i, g)
            if d:
                out[i, g] = tuple(d['kinds'].get(k, (0, ''))[0] for k in (KIND_CHUNK, KIND_INTENT, KIND_PUB_STAGE))
    return out


c = Cluster(work, 'c', [1, 2, 3], env)
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    ids = [c.node_id(i) for i in (1, 2, 3)]
    # A REPORT runs on member 1 (the lowest id), so member 1 must lead neither group: it forwards both batches.
    place_leaders(c, 2, groups=(0,))
    place = place_leaders(c, 3, groups=(2,))
    assert place == {0: ids[1], 2: ids[2]}, f'leaders are not on members 2 and 3: {place}'
    via, other = 1, 2
    m = Mount(c, via, 'mnt')
    m2 = Mount(c, other, 'mnt2')
    d = m.path / 'd'
    d.mkdir()
    name = next(n for n in (forwardable(d / f'f{k}') for k in range(256)) if n)
    assert c.leader_placement(1) == place, f'leaders moved: {place} -> {c.leader_placement(1)}'
    data = payload('f', SIZE)
    members = [1, 2, 3]
    assert_replicas_identical(c)
    for nid in ids:
        (flags / f'stale-{nid}').write_text('1\n')
    f = open(name, 'r+b')
    f.write(data)
    f.flush()
    try:
        os.fsync(f.fileno())
        raise AssertionError(f'fsync succeeded; place {place} ids {ids} ino {name.stat().st_ino}')
    except OSError as e:
        assert e.errno == 5, f'fsync failed with {e}, want EIO'
    fired = [i for i in (1, 2, 3) if 'fault: EFS_FAULT_FWD_TXN_STALE' in c.log(i)]
    assert len(fired) == 2 and via not in fired, f'the hook must fire on both leaders: {fired}; place {place}'
    assert 'report-no-progress' in m.text(), 'EIO without the no-progress exit:\n' + m.text()[-2000:]
    # Whole-unit abort, before anything heals it: a unit that committed on one group only would show 4 chunk
    # rows on a member, and leave intents or stages until the recovery scan.
    now = held(c, members)
    assert all(v[1] == 0 and v[2] == 0 for v in now.values()), f'intents or stages left: {now}'
    assert all(sum(now[i, g][0] for g in (0, 2)) in (0, 8) for i in members), f'half-applied unit: {now}'
    n1 = c.log(1)
    n1 = n1[n1.index('raft-host: report count=8'):]   # from the first REPORT of the file on
    ev = [m_.group(1) for m_ in re.finditer(r'applied txn-decide coord=\d+ dec=(\d)', n1)]
    assert ev[:2] == ['2', '2'], f'the two refused units were not both aborted before anything else: {ev}'
    stale = re.findall(r'report-stale: .* retained=(\d+)', m.text())
    assert stale[:2] == ['8', '8'], f'the records were not retained: {stale}'
    assert n1.count('raft-host: report count=8') >= 3, 'no third REPORT: the retained records were not republished'
    for nid in ids:
        (flags / f'stale-{nid}').unlink(missing_ok=True)
    os.fsync(f.fileno())   # the records are retained: no fault armed, the REPORT publishes
    f.close()
    assert name.read_bytes() == data, 'first mount reads other bytes'
    assert (m2.path / 'd' / name.name).read_bytes() == data, 'second mount reads other bytes'
    assert_replicas_identical(c)
    final = held(c, members)
    assert all(v[1] == 0 and v[2] == 0 for v in final.values()), f'intents or stages left: {final}'
    assert all(sum(final[i, g][0] for g in (0, 2)) == 8 for i in members), f'not exactly the 8 chunk rows: {final}'
    rec = [ln for i in (1, 2, 3) for ln in c.log(i).splitlines() if re.search(r'txn-recover .*-> ABORT', ln)]
    assert not rec, 'undecided PREPAREs reached the recovery scan:\n' + '\n'.join(rec[:5])
    print('first fsync EIO (both leaders fired, report-no-progress), next fsync OK, second mount exact, '
          'no intent or stage and exactly 8 chunk rows on every member PASS')
finally:
    for mt in list(c.mounts):
        mt.close()
    c.stop_all()
    if sys.exc_info()[0] is not None or os.environ.get('EFS_K152_KEEP'):
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
print(f'K152 double stale: PASS ({time.time() - t0:.1f} s)')
