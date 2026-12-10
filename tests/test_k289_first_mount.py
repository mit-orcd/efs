#!/usr/bin/env python3
"""K289: a mount right after formation can reach a member the formation notice has not reached yet.

Node 1 (the first voter a new mount asks) answers commands as unformed (EFS_FAULT_UNFORMED_FILE) while node 2
leads both groups: the mount and its first file calls must succeed. With every member answering so, the mount
fails and still says "cluster not formed". Needs make EFS_FAULTS=1 all and FUSE."""
import os, shutil, tempfile
from pathlib import Path
import k33_daemons as k

work = Path(tempfile.mkdtemp(prefix='efs-k289-'))
gates = {i: work / f'unformed-{i}' for i in (1, 2, 3)}
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'cluster', [1, 2, 3], env)
try:
    for i in gates:
        c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_UNFORMED_FILE': str(gates[i])})
    c.wait_members([1, 2, 3], 3)
    k.place_leaders(c, 2)

    gates[1].touch()
    m = k.Mount(c, 2, 'one')
    data = os.urandom(3 << 20)
    (m.path / 'f').write_bytes(data)
    assert (m.path / 'f').read_bytes() == data
    m.close()
    print('PASS mount and file calls with one member unformed')

    for g in gates.values():
        g.touch()
    try:
        k.Mount(c, 2, 'all')
    except AssertionError as e:
        assert 'cluster not formed (run efs-mgmt raft-mkfs)' in str(e), e
    else:
        raise AssertionError('mounted although every member answered unformed')
    print('PASS every member unformed: the mount says cluster not formed')
finally:
    for g in gates.values():
        g.unlink(missing_ok=True)
    c.stop_all()
    shutil.rmtree(c.dir.resolve(), ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
