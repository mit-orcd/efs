#!/usr/bin/env python3
"""K102 join red 1 (K545): a member that leads group B with group A halted for a stored row must not keep B unwritable.

Three loopback efsd, both groups led by member 1. One inode row of group A is made undecodable in member 1's store
alone (member 1 stopped), member 1 is started again, given B's lead, and asked for that row: A halts on member 1.
For BOUND_S every member is then asked for a CREATE, a GETATTR, a LOOKUP and a READDIR in group B.
PASS: each of those twelve is answered with status 0 at least once within the bound.
At b626d8c634 member 1 stays B's leader and refuses every CREATE sent to it (status NOT_PRIMARY, no leader named).
Reads at member 1 are answered and B's leader does not move; CREATEs at members 2 and 3 succeed only some of the time,
and their refusals name member 1. d051859e2379 passes.
No mount. NOTRUN states exit 2.
"""
import sys, time
import k102_cluster as h

BOUND_S = 10.0   # an election is at most 1 s here (election ticks x 5 ms, twice over); 10 s is ten of them

t = h.Three('k102a')
try:
    ino = t.one_per_group()
    h.k.place_leaders(t.c, 1)
    groups = t.group(ino[0]), t.group(ino[2])
    assert groups == (0, 2), groups
    a, b = 0, 2
    t.make(1, ino[b], 'x')   # a name under the B directory, made while all is sound
    t.c.stop(1)
    t.damage('garble', 1, ino[a])
    t.restart(1)
    t.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    h.k.place_leaders(t.c, 1, groups=(b,))
    if not t.read_at(1, ino[b]):
        print('NOTRUN: member 1 did not answer for group B before the damage was touched'); sys.exit(2)
    t.call(1, 'getattr', ino[a])
    try:
        t.c.wait_log(1, rf'group={a} INCOMPATIBLE', timeout=20)
    except AssertionError:
        print('NOTRUN: group A did not halt on member 1'); sys.exit(2)
    lead = t.c.leader_placement(2)[b]
    t0, seen, ok, n = time.monotonic(), {}, set(), 0
    want = {(i, op) for i in (1, 2, 3) for op in ('create', 'getattr', 'lookup', 'readdir')}
    while ok != want and time.monotonic() - t0 < BOUND_S * h.k.SLOW:
        for i, op in sorted(want):
            n += 1
            args = {'getattr': (ino[b],), 'lookup': (ino[b], 'x'), 'readdir': (ino[b],),
                    'create': (ino[b], f'y{n}', 0o100644)}[op]
            st, primary, _ = t.call(i, op, *args)
            seen.setdefault((i, op), {}).setdefault((st, primary), 0)
            seen[(i, op)][(st, primary)] += 1
            if st == 0:
                ok.add((i, op))
        time.sleep(0.2)
    for (i, op), v in sorted(seen.items()):
        print(f'member {i} {op:8s} (status, primary) -> times: {v}')
    print(f'group B leader before the calls: node {lead} (member 1 is node {t.c.node_id(1)}), after: node '
          f'{t.c.leader_placement(2)[b]}')
    missing = sorted(want - ok)
    print('PASS' if not missing else f'FAIL never answered within {BOUND_S:.0f} s: {missing}',
          'test_k102_join_leader_other_group')
    sys.exit(1 if missing else 0)
finally:
    t.stop()
