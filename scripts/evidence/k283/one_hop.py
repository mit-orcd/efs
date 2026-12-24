#!/usr/bin/env python3
"""K283: a RESOLVE batch a member forwarded is refused by a member that does not lead its group, not forwarded on.

Three loopback daemons, group 2 led by member 2. A TXN_BATCH of two RESOLVEs (an unknown transaction, ABORT), marked
as a member's forward (HOST_SUBMIT_FORWARDED), goes to member 3: it must answer NOT_PRIMARY, name member 2 and append
nothing. The same bytes to member 2 are applied (a log index comes back).
Run: python3 scripts/evidence/k283/one_hop.py   (needs efs-mgmt and tests/faults/efsd)
"""
import os, socket, struct, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

NOT_PRIMARY, GROUP = -15, 2


def exact(s, n):
    b = b''
    while len(b) < n:
        got = s.recv(n - len(b))
        assert got, 'disconnected'
        b += got
    return b


def rpc(s, tag, body):
    s.sendall(struct.pack('!IB', 1 + len(body), tag) + body)
    n, = struct.unpack('!I', exact(s, 4))
    got = exact(s, n)
    return got[0], got[1:]


work = Path(tempfile.mkdtemp(prefix='efs-k283-hop-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 2, groups=(GROUP,), timeout=15)
    txid = os.urandom(16)
    cmds = [bytes([7]) + txid + struct.pack('>IB', shard, 2) for shard in (2, 4)]  # even shards: group 2
    batch = bytes([88, 7]) + struct.pack('>H', 2) + b''.join(struct.pack('>H', len(x)) + x for x in cmds)
    answers = []
    for member in (3, 2):
        with socket.create_connection((k.HOST, c.ports[member]), timeout=10) as s:
            tag, body = rpc(s, 165, struct.pack('@4sIQQ', b'EFSP', 27, 2, 0))
            assert tag == 166 and struct.unpack('@iI', body)[0] == 0, (tag, body)
            tag, body = rpc(s, 95, bytes([GROUP | 0x80]) + batch)
            assert tag == 96, (tag, body)
            rc, hint, index, _, _ = struct.unpack('=iiQQQ', body)
            answers.append((rc, hint, index))
            print('forwarded batch to member %d: rc=%d leader_hint=%d index=%d' % (member, rc, hint, index), flush=True)
    follower, leader = answers
    assert follower[0] == NOT_PRIMARY and follower[1] == c.node_id(2) - 1 and follower[2] == 0, answers
    assert leader[0] != NOT_PRIMARY and leader[2] > 0, answers
    print('K283 one hop PASS')
finally:
    c.stop_all()
