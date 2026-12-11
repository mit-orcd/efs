#!/usr/bin/env python3
"""K268: what the poll before a forward's receive costs. forward_latency.py <built tree> [requests 10000]

Six members on one host, member 2 leading both metadata groups. One connection to member 5, which hosts neither, sends
F_GETLK one at a time: member 5 forwards every one (host_inode_rpc_peer) and no Raft entry is committed. Prints one
JSON line: client-side p50/p99/mean in microseconds. Needs `make tests/faults/efsd efs-mgmt` in the tree and
EFS_STORE_ROOT. Compare two trees by alternating runs on an idle host."""
import json, os, shutil, socket, struct, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
count = int(sys.argv[2]) if len(sys.argv) > 2 else 10000
sys.path[:0] = [str(tree / 'tests'), str(tree / 'tests/live')]
import query_rpc  # noqa: E402
from k33_daemons import Cluster, place_leaders, voters_ok  # noqa: E402

ids = (1, 2, 3, 4, 5, 6)
work = Path(tempfile.mkdtemp(prefix='efs-k268-lat-'))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = Cluster(work, 'c', ids, env)
try:
    for n in ids:
        c.start(n, join=None if n == 1 else 1)
        if n == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
        if n > 3:
            c.wait_log(n, r'raft-host: up raft_id=%d n=%d formed' % (n - 1, n), timeout=60)
    c.wait_members(ids, 6, timeout=120)
    c.wait_voters(ids, lambda i, v: voters_ok(i, v, 6), timeout=90)
    place_leaders(c, 2, groups=(0,))
    place_leaders(c, 2, groups=(2,))
    host, port = c.ep(5).rsplit(':', 1)
    body = struct.pack('=I4xQI4xQQQ20x', 1, 1, 32 | 16 | 2, 1, 0, 1)   # F_GETLK on the root inode
    frame = struct.pack('!IB', len(body) + 1, 85) + body
    took = []
    with socket.create_connection((host, int(port)), 60) as sock:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        query_rpc.declare(sock)
        for i in range(count + 500):
            start = time.perf_counter_ns()
            sock.sendall(frame)
            reply = query_rpc.receive(sock, struct.unpack('!I', query_rpc.receive(sock, 4))[0])
            end = time.perf_counter_ns()
            assert reply[:2] == bytes([86, 0]), (i, reply[:2])
            if i >= 500:   # warm-up
                took.append((end - start) / 1000)
    assert c.leader_placement(1) == {0: 2, 2: 2}, 'a leader moved during the run'
    took.sort()
    print(json.dumps({'tree': tree.name, 'requests': len(took), 'p50_us': round(took[len(took) // 2], 1),
                      'p99_us': round(took[len(took) * 99 // 100], 1), 'mean_us': round(sum(took) / len(took), 1)}), flush=True)
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
