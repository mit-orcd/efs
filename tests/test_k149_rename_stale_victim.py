#!/usr/bin/env python3
"""K149: a rename must not act on a victim row older than the ReadIndex of the victim's group.

Three TCP loopback members (tests/k33_daemons.py, the EFS_FAULTS efsd), one mount. Directory d is in group A (led by
node 3), directory d2 and the victim's inode are in group B (led by node 1). The victim `v` has two links: d/v and d2/w.
The caller looks at it (nlink 2), then node 3 stalls its apply of group B (EFS_FAULT_GROUP_APPLY_FILE) and d2/w is
unlinked through group B alone, so node 3 holds a victim row with nlink 2 while the real row has nlink 1. The raw
`raft-rename s over v` (tuple nlink 2) goes to node 3, the leader of d's group:
  * order of the fix: the handler ReadIndexes group B first; node 3 cannot apply it, so the request is refused with no
    effect (it never reaches the row read);
  * order of devel: the handler reads the stale row (the tuple matches), and is held right after the read
    (EFS_FAULT_RENAME_HOLD_VICTIM_FILE). The test lets node 3 catch up, releases the hold, and devel then applies the delta
    to the real row: nlink 0 and an ORPHAN marker (txn.c fold_reduce, res_add_put) with no content guard, status 0.
The test requires: the rename with the stale tuple does not return 0, `v` and `s` are intact, and after the member caught up
the same request returns EFS_INODE_RPC_MOVED (16); then the fresh tuple is applied. NOTRUN without FUSE."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
import test_k126_victim as kv  # noqa: E402
import test_k121_late_entry as le  # noqa: E402

HOOK = 'EFS_FAULT_RENAME_HOLD_VICTIM_FILE'
PAYLOAD = b'V' * 70000


def session(group, seq):
    """A raw-tool session uuid (EFS_MGMT_SESSION) whose shard is in `group`: the handler's session admission then
    reads a group node 3 still applies, not the stalled one (efs_kv_session_shard: FNV-1a over the 16 bytes)."""
    for i in range(4096):
        u = bytes([1 + seq, 0x49, 0x4b, 0x14, 9] + [0] * 9) + i.to_bytes(2, 'big')
        h = 2166136261
        for b in u:
            h = ((h ^ b) * 16777619) & 0xFFFFFFFF
        if (0 if (h & 0xFFF) & 1 else 2) == group:
            return u.hex()
    raise AssertionError('no session uuid')


def main():
    if not k.fuse_ok():
        print('K149 rename stale victim: NOTRUN (FUSE unavailable)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k149-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    hold, gate = work / 'apply-hold', work / 'victim-gate'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = False
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1,
                    extra_env={'EFS_FAULT_GROUP_APPLY_FILE': str(hold), HOOK: str(gate)} if n == 3 else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'ma')
        d, d2 = m.path / 'd', m.path / 'd2'
        d.mkdir()
        grp = lambda ino: 0 if ino & 1 else 2   # efs_raft_shard_group(efs_kv_inode_shard(ino))
        ga = grp(d.stat().st_ino)
        gb = 2 - ga
        for i in range(32):                      # a directory in group B
            d2 = m.path / f'd2-{i}'
            d2.mkdir()
            if grp(d2.stat().st_ino) == gb:
                break
        else:
            raise AssertionError('no directory in the victim group')
        (d2 / 'w').write_bytes(PAYLOAD)          # a file's inode is in its directory's group: d2/w is in B
        assert grp((d2 / 'w').stat().st_ino) == gb
        vname = 'v'
        os.link(d2 / 'w', d / vname)             # d/v: dentry in A, inode in B
        for i in range(64):
            (d / f's{i}').write_bytes(b'S')
            if grp((d / f's{i}').stat().st_ino) == ga:
                sname = f's{i}'
                break
        else:
            raise AssertionError('no source in the directory group')
        k.place_leaders(c, 3, groups=(ga,), timeout=15)
        k.place_leaders(c, 1, groups=(gb,), timeout=15)
        dino = d.stat().st_ino
        t = kv.lookup(c, 3, dino, vname)
        assert t['nlink'] == 2 and grp(t['ino']) == gb, t
        tup = f"{t['ino']},{t['gen']},{t['rev']},{t['size']},{t['nlink']}"

        hold.write_text(str(gb))                 # node 3 stops applying group B
        os.unlink(d2 / 'w')                      # group B alone: node 3 keeps nlink 2
        pos = k.kv_position(c, 1, gb)
        assert k.kv_position(c, 3, gb)[0] < pos[1], 'node 3 did not lag in group B'
        os.mkfifo(gate)
        held0 = le.count(c, HOOK + ' held')
        res = {}

        def rename(key):
            res[key] = kv.mgmt(c, 3, 'raft-rename', c.ep(3), str(dino), sname, str(dino), vname,
                               env={'EFS_MGMT_VICTIM': tup, 'EFS_MGMT_SESSION': session(ga, 0)})
        th = threading.Thread(target=rename, args=('stale',), daemon=True)
        th.start()
        end = time.monotonic() + le.DEADLINE
        while th.is_alive() and le.count(c, HOOK + ' held') == held0 and time.monotonic() < end:
            time.sleep(0.05)
        reached = le.count(c, HOOK + ' held') > held0
        if reached:                              # devel order: the stale row was read and the handler is held
            hold.unlink()
            le.wait_until('node 3 applied group B',
                          lambda: k.kv_position(c, 3, gb)[0] >= k.kv_position(c, 1, gb)[1])
            le.release(c, gate)
        th.join(timeout=le.DEADLINE)
        assert not th.is_alive(), 'the rename never returned'
        if not reached:
            os.unlink(gate)
            hold.unlink()
            le.wait_until('node 3 applied group B',
                          lambda: k.kv_position(c, 3, gb)[0] >= k.kv_position(c, 1, gb)[1])
        out = res['stale']
        print('stale-row rename:', 'held after the row read' if reached else 'refused before the row read', '|', out.strip(), flush=True)
        assert kv.status(out) != 0, f'rename acted on a victim row older than the ReadIndex of its group: {out.strip()}'
        now = kv.lookup(c, 1, dino, vname)
        assert now['ino'] == t['ino'] and now['nlink'] == 1, now
        assert (d / vname).read_bytes() == PAYLOAD and (d / sname).read_bytes() == b'S'
        out = kv.mgmt(c, 3, 'raft-rename', c.ep(3), str(dino), sname, str(dino), vname,
                      env={'EFS_MGMT_VICTIM': tup, 'EFS_MGMT_SESSION': session(ga, 1)})
        assert kv.status(out) == 16, f'after catch-up the stale tuple must be MOVED: {out.strip()}'
        assert (d / vname).read_bytes() == PAYLOAD and (d / sname).read_bytes() == b'S'
        now = kv.lookup(c, 1, dino, vname)
        out = kv.mgmt(c, 3, 'raft-rename', c.ep(3), str(dino), sname, str(dino), vname,
                      env={'EFS_MGMT_VICTIM': f"{now['ino']},{now['gen']},{now['rev']},{now['size']},{now['nlink']}",
                           'EFS_MGMT_SESSION': session(ga, 2)})
        assert kv.status(out) == 0 and (d / vname).read_bytes() == b'S' and not (d / sname).exists(), out
        m.close()
        k.assert_replicas_identical(c)
        ok = True
        print('K149 rename stale victim: PASS')
        return 0
    finally:
        c.stop_all()
        if ok:
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print('kept', work, flush=True)


if __name__ == '__main__':
    sys.exit(main())
