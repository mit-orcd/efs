#!/usr/bin/env python3
"""K102 join red 3 (K545): an EIO that one member's apply computes from rows must not stop the other group.

Three loopback efsd, a directory with a symlink in group A, a directory in group B. Member 3 is stopped, the symlink
is unlinked on members 1 and 2 (status 0: the entry is in the log) and the symlink's inode row is deleted from member
3's store. Member 3 starts again with its apply of A held (EFS_FAULT_GROUP_APPLY_FILE), takes B's lead, and the hold is
lifted: its apply of the unlink resolves a directory entry without a row (EFS_ERR_IO, lookup.c I9; the orphan repair
declines a symlink, namespace.c:226; the log says "apply unlink rc=-1").
PASS: then every member answers a GETATTR and a CREATE in group B (its own status 0, or a refusal naming a member that
answers 0). Group A's GETATTR is printed for all three and not judged.
At b626d8c634 member 3 latches APPLY_IO for A, stays B's leader and refuses B's CREATEs naming no one, so no member
gets one through. The damage is to one member's rows; the leader's request path reads the rows before it proposes, so
a broken row is needed. No mount. NOTRUN states exit 2.
"""
import os, re, sys, tempfile, time
from pathlib import Path
import k102_cluster as h

ALL = (1, 2, 3)


t = h.Three('k102c')
try:
    h.k.place_leaders(t.c, 1)   # raft-unlink sends its victim lookup to member 1 and follows no hint
    dirs = t.one_per_group()
    a, b = 0, 2
    d, dirb = dirs[a], dirs[b]
    out = t.call(1, 'create', d, 's', 0o120777, 'target')[2]
    link = int(re.search(r'ino=(\d+)', out).group(1))
    assert link and t.group(link) == a, (d, out)
    end = time.monotonic() + 30 * h.k.SLOW
    while t.applied(3)[a][1] < t.applied(1)[a][0]:
        assert time.monotonic() < end, 'member 3 did not apply the symlink'
        time.sleep(0.2)
    t.c.stop(3)
    end = time.monotonic() + 30 * h.k.SLOW
    while True:
        st, _, out = t.call(1, 'unlink', d, 's')
        if st == 0:
            break
        if time.monotonic() > end:
            print(f'NOTRUN: the unlink did not commit: {out}')
            sys.exit(2)
        time.sleep(0.2)
    t.damage('drop', 3, link)
    # member 3 comes back holding its apply of A, takes B's lead, and only then meets its broken row
    hold = Path(tempfile.mkdtemp(prefix='efs-k102c-hold-', dir=os.environ.get('TMPDIR'))) / 'group'
    hold.write_text(f'{a}\n')
    t.restart(3, extra_env={'EFS_FAULT_GROUP_APPLY_FILE': str(hold)})
    t.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    h.k.place_leaders(t.c, 3, groups=(b,))
    if not t.read_at(3, dirb) or t.c.leader_placement(1)[b] != t.c.node_id(3):
        print('NOTRUN: member 3 does not lead and serve group B before the entry is applied')
        sys.exit(2)
    hold.write_text('')
    end = time.monotonic() + 15 * h.k.SLOW
    while time.monotonic() < end and 'apply fails with an I/O error' not in t.c.last_run(3):
        time.sleep(0.2)
    c, ap = t.applied(3)[a]
    lines = t.c.last_run(3).count('apply fails with an I/O error')
    print(f'member 3 group {a}: commit={c} applied={ap}; "apply fails with an I/O error" lines: {lines}')
    if not lines and ap >= t.applied(1)[a][0]:
        print('NOTRUN: member 3 applied the unlink cleanly')
        sys.exit(2)
    want = {}
    for i in (1, 2, 3):
        want[(i, 'getattr A')] = ('getattr', lambda n: (d,))
        want[(i, 'getattr B')] = ('getattr', lambda n: (dirb,))
        want[(i, 'create B')] = ('create', lambda n: (dirb, f'after{n}', 0o100644))
    _, ok = t.sample(want, 10)
    print(f'group B leader afterwards: node {t.c.leader_placement(1)[b]} (member 3 is node {t.c.node_id(3)})')
    missing = sorted(k for k in set(want) - ok if k[1] != 'getattr A')   # A's own reads are printed, not judged
    print('PASS' if not missing else f'FAIL never answered within 10 s: {missing}', 'test_k102_join_row_eio')
    sys.exit(1 if missing else 0)
finally:
    t.stop()
