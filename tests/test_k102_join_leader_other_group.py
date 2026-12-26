#!/usr/bin/env python3
"""K102 join red 1 (K545): a member that leads group B with group A halted for a stored row must not keep B unwritable.

Three loopback efsd, both groups led by member 1. One inode row of group A is made undecodable in member 1's store
alone (member 1 stopped), member 1 is started again, given B's lead, and asked for that row: A halts on member 1.
For BOUND_S every member is then asked for a CREATE, a GETATTR, a LOOKUP and a READDIR in group B.
PASS: each of those twelve is answered within the bound: status 0, or a refusal naming another member that answers 0.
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
    # A malformed row is that group's trouble alone: the store read it and its checksum held. Member 1 keeps B's lead
    # and answers B itself, at once and past low_capacity's 2 s dwell.
    own = []
    for when in (0, 3):
        time.sleep(when)
        for op, args in (('getattr', (ino[b],)), ('lookup', (ino[b], 'x')), ('readdir', (ino[b],)),
                         ('create', (ino[b], f'own{when}', 0o100644))):
            st, primary, _ = t.call(1, op, *args)
            if st != 0:
                own.append((f'+{when}s', op, st, primary))
        if t.c.leader_placement(2)[b] != t.c.node_id(1):
            own.append((f'+{when}s', 'member 1 no longer leads B'))
    print(f'member 1 itself, group B after A halted: {own or "all status 0, still leads"}')
    want = {}
    for i in (1, 2, 3):
        want[(i, 'create')] = ('create', lambda n: (ino[b], f'y{n}', 0o100644))
        want[(i, 'getattr')] = ('getattr', lambda n: (ino[b],))
        want[(i, 'lookup')] = ('lookup', lambda n: (ino[b], 'x'))
        want[(i, 'readdir')] = ('readdir', lambda n: (ino[b],))
    _, ok = t.sample(want, BOUND_S)
    print(f'group B leader before the calls: node {lead} (member 1 is node {t.c.node_id(1)}), after: node '
          f'{t.c.leader_placement(2)[b]}')
    missing = sorted(set(want) - ok) + own
    print('PASS' if not missing else f'FAIL never answered within {BOUND_S:.0f} s: {missing}',
          'test_k102_join_leader_other_group')
    sys.exit(1 if missing else 0)
finally:
    t.stop()
