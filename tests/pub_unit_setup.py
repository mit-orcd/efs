"""Bounded topology setup for the forwarded-publication regression.

A formed membership does not imply that a leadership-transfer target has
matched the leader's tail. BUSY is a valid setup response, not a failed
publication. No workload operation or correctness assertion is retried.
"""
import re
import time


def leaders_on(cluster, mgmt, target, timeout_s, groups=(0, 2),
               clock=time.monotonic, sleep=time.sleep):
    """Establish the stopping-leader fixture before admitting any workload."""
    deadline = clock() + timeout_s
    by_id = {cluster.node_id(i): i for i in cluster.ports}
    assert target in by_id, ('target is not a fixture member', target)
    attempts = []
    place = cluster.leader_placement(1)
    while any(place.get(g) != target for g in groups) and clock() < deadline:
        for group in groups:
            leader = place.get(group)
            if leader == target or leader not in by_id:
                continue
            rc, out = mgmt(cluster.env, 'raft-step-down', cluster.ep(by_id[leader]),
                           str(group), str(target))
            attempts.append(out.strip())
            if rc:
                status = re.search(r'\brc=(-?\d+)\b', out)
                assert status and int(status[1]) in (-13, -15), out
        sleep(min(0.2, max(0, deadline - clock())))
        place = cluster.leader_placement(1)
    assert all(place.get(g) == target for g in groups), \
        f'leaders did not move to {target} in {timeout_s}s: {place}; requests={attempts}'
    return place


def split_leaders(cluster, mgmt, timeout_s, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + timeout_s
    attempts = []
    place = cluster.leader_placement(1)
    while place[0] == place[2] and clock() < deadline:
        by_id = {cluster.node_id(i): i for i in (1, 2, 3)}
        target = next(n for n in sorted(by_id) if n != place[0])
        rc, out = mgmt(cluster.env, 'raft-step-down', cluster.ep(by_id[place[2]]),
                       '2', str(target))
        attempts.append(out.strip())
        if rc:
            status = re.search(r'\brc=(-?\d+)\b', out)
            # BUSY: catch-up/configuration/persistence not ready. NOT_PRIMARY:
            # leadership changed since the read; observe the new placement.
            assert status and int(status[1]) in (-13, -15), out
        sleep(min(0.5, max(0, deadline - clock())))
        place = cluster.leader_placement(1)
    assert place[0] != place[2], f'leaders did not separate in {timeout_s}s: {place}; requests={attempts}'
    return place


def batch_groups(ino, chunks=8):
    """Commands per metadata group of one REPORT unit of `chunks` chunks (efs_kv_lane_shard, efs_raft_shard_group), the
    chunk-0 group first. A group's batch is a TXN_BATCH, the only entry EFS_FAULT_FWD_TXN_STALE answers, when it holds
    two or more commands (one is sent as a plain PREPARE); the inode pin is one command of the inode shard's group."""
    stride = 2 * (((ino * 2654435761) & 0xFFFFFFFF) & 0x7FF) + 1
    n = {0: 0, 2: 0}
    for sh in [(ino + ci * stride) & 0xFFF for ci in range(chunks)] + [ino & 0xFFF]:
        n[0 if sh & 1 else 2] += 1
    first = 0 if (ino & 0xFFF) & 1 else 2
    return first, n


def forwardable(path):
    """Create the empty file; its path when both groups' batches are TXN_BATCHes (else None)."""
    path.write_bytes(b'')
    return path if min(batch_groups(path.stat().st_ino)[1].values()) >= 2 else None
