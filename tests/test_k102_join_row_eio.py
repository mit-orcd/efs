#!/usr/bin/env python3
"""K102 join red 3 (K545): an EIO that apply computes from rows must not stop both groups on every member.

Three loopback efsd, a directory with a symlink in group A, a directory in group B. Member 3 is stopped, the symlink
is unlinked on members 1 and 2 (status 0: the entry is in the log), the symlink's inode row is deleted from member 3's
store and member 3 starts again: its apply of the unlink resolves a directory entry without a row (EFS_ERR_IO,
lookup.c I9; the orphan repair declines a symlink, namespace.c:226).
PASS: member 3 still answers a GETATTR and a CREATE in group B, which has no damaged row.
At b626d8c634 it latches APPLY_IO and no CREATE in B sent to it succeeds (its own GETATTR may still be forwarded). The rows are the same for every member that holds them, so
the same entry over the same damage does this on each.

Reaching this needs a row that is already broken: the leader's request path reads the rows before it proposes, so the
damage is made on a member that has yet to apply. No mount. NOTRUN (exit 2) when member 3 applied the entry cleanly.
"""
import re, sys, time
import k102_cluster as h

ALL = (1, 2, 3)


def answers(i, dirb):
    """(GETATTR answered, CREATE answered) at member i."""
    got = t.read_at(i, dirb, timeout=10)
    end = time.monotonic() + 10 * h.k.SLOW
    n = 0
    while time.monotonic() < end:
        n += 1
        if t.call(i, 'create', dirb, f'after{n}', 0o100644)[0] == 0:
            return got, True
        time.sleep(0.2)
    return got, False


t = h.Three('k102c')
try:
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
    t.restart(3)
    end = time.monotonic() + 15 * h.k.SLOW
    while time.monotonic() < end and 'apply fails with an I/O error' not in t.c.last_run(3):
        time.sleep(0.2)
    c, ap = t.applied(3)[a]
    lines = t.c.last_run(3).count('apply fails with an I/O error')
    print(f'member 3 group {a}: commit={c} applied={ap}; "apply fails with an I/O error" lines: {lines}')
    if not lines and ap >= t.applied(1)[a][0]:
        print('NOTRUN: member 3 applied the unlink cleanly')
        sys.exit(2)
    after = answers(3, dirb)
    print(f'member 3, group {b} (GETATTR, CREATE): {after}')
    print('PASS' if all(after) else 'FAIL', 'test_k102_join_row_eio')
    sys.exit(0 if all(after) else 1)
finally:
    t.stop()
