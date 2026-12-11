#!/usr/bin/env python3
"""K268: the heartbeat cut of an inode forward still works through the new reply wait. inode_cut.py <built tree>

Six members, member 2 leading both metadata groups and then stopped (SIGSTOP). A GETATTR sent to member 5, which hosts
neither group, is forwarded to member 2; no member is stopping, so only the heartbeat cut (K204/K205) can end that
wait before 30 s. Prints the answer's status byte, the seconds it took and member 5's forward-cut lines. Needs
`make tests/faults/efsd efs-mgmt` in the tree and EFS_STORE_ROOT; EFS_TRANSPORT etc. as for the K268 test."""
import os, shutil, signal, socket, struct, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(tree / 'tests'), str(tree / 'tests/live')]
import k33_daemons as k  # noqa: E402
import query_rpc  # noqa: E402

env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
env['EFS_RAFT_DBG'] = '1'
k.HOST = env.get('EFS_TEST_HOST', k.HOST)
ids = (1, 2, 3, 4, 5, 6)
work = Path(tempfile.mkdtemp(prefix='efs-k268-cut-'))
c = k.Cluster(work, 'c', ids, env)
lost = None


def getattr_root():
    host, port = c.ep(5).rsplit(':', 1)
    body = struct.pack('=I4xQ', 1, 1)
    with socket.create_connection((host, int(port)), 60) as sock:
        query_rpc.declare(sock)
        sock.sendall(struct.pack('!IB', len(body) + 1, 47) + body)
        return query_rpc.receive(sock, struct.unpack('!I', query_rpc.receive(sock, 4))[0])[1]


try:
    for n in ids:
        c.start(n, join=None if n == 1 else 1)
        if n == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
        if n > 3:
            c.wait_log(n, r'raft-host: up raft_id=%d n=%d formed' % (n - 1, n), timeout=60)
    c.wait_members(ids, 6, timeout=120)
    c.wait_voters(ids, lambda i, v: k.voters_ok(i, v, 6), timeout=90)
    k.place_leaders(c, 2, groups=(0,))
    k.place_leaders(c, 2, groups=(2,))
    assert [getattr_root() for _ in range(3)] == [0, 0, 0]
    lost = c.procs.pop(2)
    lost.send_signal(signal.SIGSTOP)
    start = time.monotonic()
    status = getattr_root()
    took = time.monotonic() - start
    cuts = [x.split('raft-host: ')[1] for x in c.last_run(5).splitlines() if 'raft-host: forward-cut rpc=47 ' in x]
    print(f'{tree.name} {env["EFS_TRANSPORT"]} status={status} took={took:.2f} s cuts={cuts[:2]}', flush=True)
finally:
    if lost:
        lost.kill()
        lost.wait()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
