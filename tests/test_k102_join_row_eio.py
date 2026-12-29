#!/usr/bin/env python3
"""K102 join red 3 (K545): a member whose apply meets broken rows of one group counts as a failed store as a whole.

Three loopback efsd, a directory with a symlink in group A, a directory in group B. Member 3 is stopped, the symlink
is unlinked on members 1 and 2 (status 0: the entry is in the log) and the symlink's inode row is deleted from member
3's store. Member 3 starts again with its apply of A held (EFS_FAULT_GROUP_APPLY_FILE), takes B's lead, and the hold is
lifted: its apply of the unlink resolves a directory entry without a row (EFS_ERR_IO, lookup.c I9; the orphan repair
declines a symlink, namespace.c:226; the log says "apply unlink rc=-1").
The groups share one KV store, so rows of A found broken mean that store cannot be trusted for B either (ruled Dec 24
after review; the earlier form of this cell wanted member 3 to keep serving B, and that expectation is gone).
PASS: member 3 gives up both leads and B has another leader; members 1 and 2 answer GETATTR and CREATE in B; with
member 2 stopped, creates still commit in both groups (member 3 goes on storing and acknowledging log entries); and
member 3's log line names group, index and the way back. No mount. NOTRUN states exit 2.
With the argument "rebuild" the member is then brought back with `efsd --rebuild-kv` (K548). "wal" is the same for a
member whose KV WAL barrier fails (EFS_FAULT_KV_WAL_FAIL_FILE); no row is damaged there.
"""
import os, re, sys, tempfile, time
from pathlib import Path
import k102_cluster as h

ALL = (1, 2, 3)
REBUILD, WAL = sys.argv[1:] == ['rebuild'], sys.argv[1:] == ['wal']


def wal_arm():
    """Member 3 alone runs with the WAL hook; the flag makes its next barrier fail."""
    flag = Path(tempfile.mkdtemp(prefix='efs-k102w-', dir=os.environ.get('TMPDIR'))) / 'fail'
    f = t.fill(dirs)
    t.c.stop(3)
    t.restart(3, extra_env={'EFS_FAULT_KV_WAL_FAIL_FILE': str(flag)})
    t.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    flag.write_text('')
    end, n = time.monotonic() + 30 * h.k.SLOW, 0
    while 'KV store failed' not in t.c.last_run(3):
        if time.monotonic() > end:
            print('NOTRUN: no WAL barrier of member 3 failed'); return 2
        f.append(t.make(1, dirs[0], f'w{n}'))
        n += 1
        time.sleep(0.05)
    flag.unlink()
    bad = t.rebuild(3, dirs, f)
    print(f'FAIL {bad}' if bad else 'PASS', 'test_k102_join_row_eio wal')
    return 1 if bad else 0


if REBUILD or WAL:
    h.cut_logs()
t = h.Three('k102c')
try:
    h.k.place_leaders(t.c, 1)   # raft-unlink sends its victim lookup to member 1 and follows no hint
    dirs = t.one_per_group()
    if WAL:
        sys.exit(wal_arm())
    a, b = 0, 2
    d, dirb = dirs[a], dirs[b]
    filled = t.fill(dirs) if REBUILD else []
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
    me, end = t.c.node_id(3), time.monotonic() + 15 * h.k.SLOW
    while True:
        lead = t.c.leader_placement(1)
        if lead.get(a) not in (None, me) and lead.get(b) not in (None, me):
            break
        if time.monotonic() > end:
            break
        time.sleep(0.2)
    print(f'leaders afterwards: {lead} (member 3 is node {me})')
    bad = [f'group {g} leader is {lead.get(g)}' for g in (a, b) if lead.get(g) in (None, me)]
    want = {}
    for i in (1, 2):
        want[(i, 'getattr B')] = ('getattr', lambda n: (dirb,))
        want[(i, 'create B')] = ('create', lambda n: (dirb, f'after{n}', 0o100644))
    _, ok = t.sample(want, 10)
    bad += [f'never answered within 10 s: {k}' for k in sorted(set(want) - ok)]
    t.c.stop(2)   # one healthy member left: a commit now needs member 3's acknowledgement
    for g in (a, b):
        try:
            t.make(1, dirs[g], f'quorum{g}')
        except AssertionError as e:
            bad.append(f'group {g}: no create with member 2 stopped: {e}')
    said = [l for l in t.c.last_run(3).splitlines() if 'inconsistent rows' in l]
    print(said[:1])
    if not said or not all(w in said[0] for w in (f'group={a}', 'index=', 'efsd --rebuild-kv')):
        bad.append('the log line does not name group, index and the way back')
    if REBUILD and not bad:
        t.restart(2)
        hold.write_text('')
        bad = t.rebuild(3, dirs, [dirs[a], dirs[b], *filled], gone=[link])
    print(f'FAIL {bad}' if bad else 'PASS', 'test_k102_join_row_eio', *sys.argv[1:])
    sys.exit(1 if bad else 0)
finally:
    t.stop()
