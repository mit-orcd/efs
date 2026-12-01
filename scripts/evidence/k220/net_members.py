#!/usr/bin/env python3
"""python3 net_members.py <built tree> <address> <work dir> <longest seconds>

K220: three members on this host that listen on <address>, for a client on another host. Group 0 is led by member 1 and
group 2 by member 2 (as write_rate.py wants). Writes <work dir>/ready.json (the endpoint of member 1, the leaders),
then runs until <work dir>/stop exists or <longest seconds> have passed, stops the members and writes done.json (the
leaders at the end, whether every member log names the transport asked for). EFS_TRANSPORT and EFS_EVIDENCE_PORTS=lo-hi
are required, EFS_RDMA_DEV with rdma. Build first: make all.
"""
import json, os, sys, time
from pathlib import Path

tree, ADDR, WORK, LONGEST = Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3]).resolve(), float(sys.argv[4])
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, place_leaders  # noqa: E402
k33_daemons.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build

TRANSPORT = os.environ['EFS_TRANSPORT']
assert TRANSPORT in ('tcp', 'rdma') and 'EFS_EVIDENCE_PORTS' in os.environ
WORK.mkdir(parents=True)
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(WORK, 'c', [1, 2, 3], env, hosts={i: ADDR for i in (1, 2, 3)})
done = {}
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='32G')
    c.wait_members((1, 2, 3), 3, timeout=120)
    assert all(c.node_id(i) == i for i in (1, 2, 3))
    place_leaders(c, 1, groups=(0,))
    place_leaders(c, 2, groups=(2,))
    ready = {'endpoint': c.ep(1), 'leaders': c.leader_placement(1), 'transport': TRANSPORT}
    (WORK / 'ready.tmp').write_text(json.dumps(ready))
    (WORK / 'ready.tmp').rename(WORK / 'ready.json')
    print('READY', ready, flush=True)
    end = time.monotonic() + LONGEST
    while not (WORK / 'stop').exists() and time.monotonic() < end:
        c.check_alive()
        time.sleep(0.5)
    done['stopped_by'] = 'stop file' if (WORK / 'stop').exists() else 'deadline'
    done['leaders'] = c.leader_placement(1)
finally:
    c.stop_all()
    want = 'transport tcp (EFS_TRANSPORT=tcp)' if TRANSPORT == 'tcp' else 'transport rdma: rdma on'
    done['transport_in_every_log'] = all(want in c.log(i) for i in (1, 2, 3))
    (WORK / 'done.json').write_text(json.dumps(done))
    print('DONE', done, flush=True)
