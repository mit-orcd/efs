#!/usr/bin/env python3
"""H-e (K118): a fragment rebuild whose target is the node that leads the mark's group, on a real cluster.

3 members, one writer mount. EFS_FAULT_REBUILD_SAMPLE_HOLD keeps the rebuild passes from running.
  1. Node 3 is stopped and FILES large files are written and fsynced: every chunk is acknowledged on two
     fragments and carries a degraded mark (`Degraded chunks: N`, `Protection: DEGRADED`).
  2. Node 3 returns and both metadata groups' leadership is moved to node 3 (tests/k33_daemons.place_leaders,
     the operator transfer), so the rebuilding node is the target: dg_put_fragment takes its local branch
     (server_rebuild_put_parts), not the wire path.
  3. The hold is released. Node 3's own log must show `rebuilt ino=... on node <its id>` for every file
     with no `PUT failed` / `COMMIT refused`; every member reports `Degraded chunks: 0`, `Protection: full`;
     node 3's store holds the rebuilt fragments.
  4. Node 1 is stopped (one loss is the most 2+1 tolerates) and a cold mount through node 2 reads every file
     exactly: the data now needs node 3's rebuilt fragments.
Proves: the K118 local branch runs on a live cluster and its output is readable (the old test stubbed the callee).
Does not prove: the INVAL on a non-default chunk size (a mount uses the default size); a rebuild whose PUT is
refused by a fence (tests/test_rebuild_local_authority.py covers the refusals with stubs).
Needs the EFS_FAULTS daemon (tests/faults/efsd). Usage: local_rebuild.py --work EMPTY_DIR [--files 6]
"""
import os, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402
from k33_daemons import fragments  # noqa: E402

a = h.parse(__doc__, lambda p: p.add_argument('--files', type=int, default=6))
v = h.Verdicts()
env = h.base_env(a)
hold = a.work / 'rebuild.hold'
hold.write_text('')
env['EFS_FAULT_REBUILD_SAMPLE_HOLD'] = str(hold)
c = h.cluster(a, 'k118', [1, 2, 3], env)
SIZE = 3 << 20


def status(i):
    out = h.mgmt(env, 'status', c.ep(i))[1]
    ch = re.search(r'^Degraded chunks: (\d+) \(', out, re.M)
    pr = re.search(r'^Protection: (\w+)', out, re.M)
    return (int(ch.group(1)), pr.group(1)) if ch and pr else None


def wait(pred, what, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        got = {i: status(i) for i in (1, 2, 3)}
        if pred(got):
            return got
        time.sleep(0.5)
    raise AssertionError(f'{what}: {got}')


def body():
    h.form(c)
    m = h.Mount(c, 1, 'w')
    c.stop(3)
    for k in range(a.files):
        with open(m.path / f'f{k}', 'wb') as f:
            f.write(h.payload(f'f{k}', SIZE))
            f.flush()
            os.fsync(f.fileno())
    wait(lambda g: all(g[i] and g[i][0] >= 1 and g[i][1] == 'DEGRADED' for i in (1, 2)), 'degraded marks')
    before = fragments(c.dir / 'n3')
    c.restart(3)
    c.wait_log(3, r'raft-host: up raft_id=\d+ n=3 formed', timeout=60)
    c.wait_members([1, 2, 3], 3)
    placement = h.place_leaders(c, 3)
    led = placement == {0: c.node_id(3), 2: c.node_id(3)} or all(placement.get(g) == c.node_id(3) for g in (0, 2))
    m.close()
    hold.unlink()
    wait(lambda g: all(x == (0, 'full') for x in g.values()), 'rebuild to full')
    log3 = c.last_run(3)
    mine = re.findall(rf'raft-host: rebuilt ino=\d+ ci=\d+ gen=\w+ fragment=\d on node {c.node_id(3)} ', log3)
    failed = re.findall(r'rebuild ino=.*(?:PUT failed|COMMIT refused).*', log3)
    after = fragments(c.dir / 'n3')
    c.stop(1)
    d = h.Mount(c, 2, 'cold')
    bad = [k for k in range(a.files) if (d.path / f'f{k}').read_bytes() != h.payload(f'f{k}', SIZE)]
    d.close()
    ok = led and len(mine) >= a.files and not failed and after > before and not bad
    v.row('K118', ok, f'node 3 led groups {placement}; rebuilt locally {len(mine)} fragments (>= {a.files} files); '
                   f'failures {len(failed)}; node 3 fragments {before} -> {after}; cold reads with node 1 down: '
                   f'{a.files - len(bad)}/{a.files} exact')


sys.exit(h.main(body, v, [c]))
