#!/usr/bin/env python3
"""K379C (host-run, not wired): after ftruncate() and fsync() return 0, the dropped fragments are deleted whichever member leads.

From the root of a built tree (tests/faults/efsd, efs-fuse, efs-mgmt): python3 scripts/evidence/k379/truncate_drain.py
Four loopback members (tests/k33_daemons.py). Arm `split`: group 0 leader on member 1, which hosts only group 0 (the K379 condition: the leader does not host both
metadata groups). Arm `control`: group 0 leader on member 2, which hosts both groups; group 2 leader on member 3.
Mount A on member 3 writes 8 MiB (64 chunks), fsync()s, then ftruncate(0) and fsync(). Fragment files (all stores, metadata
excluded) are counted before the write and polled until they return to the pre-write count or BOUND_S passes.
POSIX terms: ftruncate(2) and fsync(2) returned 0, so the old data is gone from the file; the stores must return the space
within BOUND_S. Pass: control drains and split drains within BOUND_S (exit 0, PASS). Exit 1: split does not drain (the K379
defect). Exit 2: the cell is broken (control does not drain, or a step-down or placement fails outright). Exit 77: NOTRUN
(no FUSE, or only one arm was run: a one-arm run is never a PASS).
Usage: truncate_drain.py [split|control] (no argument: both arms, split last). Running one arm prints NOTRUN."""
import errno, os, re, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

BOUND_S = 60 * k.SLOW
QUOTA = os.environ.get('K379_QUOTA', '6G')
SIZE = int(os.environ.get('K379_MIB', '8')) << 20   # the K379 reproducer wrote about 98,000 fragments (about 4 GiB)


class CellBroken(Exception):
    """The cell could not run its arm (placement or write failed): exit 2, not an AssertionError traceback."""


def place(c, group, target, timeout=30):
    """Move one group's leader to member `target`: the operator transfer as k33_daemons.place_leaders does it (a BUSY
    reply is retried, any other error stops the cell, a successful transfer is polled until it shows)."""
    by_id = {c.node_id(i): i for i in c.ports}
    wanted = c.node_id(target)
    stop = time.monotonic() + timeout * k.SLOW
    while True:
        placement = c.leader_placement(1)
        if placement[group] == wanted:
            return
        rc, out = k.mgmt(c.env, 'raft-step-down', c.ep(by_id[placement[group]]), str(group), str(wanted))
        if rc != 0:
            if not re.search(r'\brc=-13\b', out):
                raise CellBroken(f'step-down group {group} to member {target}: {out.strip()[-300:]}')
            if time.monotonic() >= stop:
                raise CellBroken(f'group {group}: transfer stayed BUSY: {out.strip()[-200:]}')
            time.sleep(0.1)
            continue
        while time.monotonic() < stop:
            if c.leader_placement(1)[group] == wanted:
                return
            time.sleep(0.1)
        raise CellBroken(f'group {group} did not move to member {target}')


def total(c):
    return sum(k.fragments(c.dir / f'n{i}') for i in (1, 2, 3, 4))


def arm(name):
    work = Path(tempfile.mkdtemp(prefix='efs-k379-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, name, (1, 2, 3, 4), env)
    m = None
    fd = None
    try:
        for i in (1, 2, 3, 4):
            c.start(i, join=None if i == 1 else 1, quota=QUOTA)   # the default 1 GiB quota is below the 4 GiB file
        for i in (1, 2, 3, 4):
            c.wait_log(i, r'raft-host: formed: 4 members')
        c.wait_members([1, 2, 3, 4], 4)
        # Four members (k33_daemons.voters_ok): group 0 is hosted by members 1-3, group 2 by members 2-4. The file's inode
        # group is its shard's parity (odd shard: group 0; even: group 2; efs_kv_anchor_shard). split: that group's leader
        # is the member hosting only that group (1 for group 0, 4 for group 2); control: member 2, which hosts both.
        m = k.Mount(c, 3, 'a')
        path = m.path / 'f.dat'
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        ino = os.fstat(fd).st_ino
        group, one_group = (0, 1) if ino & 1 else (2, 4)
        place(c, group, one_group if name == 'split' else 2)
        p = c.leader_placement(1)
        print(f'{name}: file ino {ino} (group {group}), leaders {p} (node ids; member 1 = {c.node_id(1)})', flush=True)
        base = total(c)
        # one write() of 4 GiB returns short; write 16 MiB pieces until SIZE bytes are stored
        piece = b'k379' * ((16 << 20) // 4)
        done = 0
        while done < SIZE:
            n = os.write(fd, piece[:min(len(piece), SIZE - done)])
            assert n > 0, 'write returned 0'
            done += n
        os.fsync(fd)
        grown = total(c)
        os.ftruncate(fd, 0)
        os.fsync(fd)
        t0 = time.monotonic()
        drained = None
        while time.monotonic() - t0 < BOUND_S:
            now = total(c)
            if now <= base:
                drained = time.monotonic() - t0
                break
            time.sleep(0.5)
        os.close(fd)
        fd = None
        left = total(c)
        print(f'{name}: fragments before {base}, after write {grown}, after truncate {left}; '
              f'drained in {drained:.1f} s' if drained is not None else
              f'{name}: fragments before {base}, after write {grown}, after truncate {left}; NOT drained in {BOUND_S:.0f} s',
              flush=True)
        return drained is not None
    finally:
        if fd is not None:
            os.close(fd)
        if m:
            m.close()
        c.stop_all()


def main(which):
    if not k.fuse_ok():
        print('K379C: NOTRUN (no FUSE): not a pass'); return 77
    if set(which) != {'split', 'control'}:
        print('K379C: NOTRUN (one arm only): not a pass', flush=True); return 77
    results = {}
    try:
        for w in which:
            results[w] = arm(w)
    except CellBroken as e:
        print(f'K379C: cell broken, not a pass: {e}', flush=True); return 2
    if not results['control']:
        print('K379C: control arm did not drain: the cell is broken, not a pass', flush=True); return 2
    if not results['split']:
        print('K379C FAIL: the split-leader truncate did not drain within the bound', flush=True); return 1
    print('K379C: PASS', flush=True)
    return 0


if __name__ == '__main__':
    arg = sys.argv[1:] or ['control', 'split']
    sys.exit(main(arg))
