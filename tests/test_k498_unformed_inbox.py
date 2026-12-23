#!/usr/bin/env python3
"""K498: a seed that has proposed nothing hands raft no message.

One efsd on an empty store (an unformed seed). The test speaks the daemon protocol to it as member 2: a pre-vote and
a vote request for term 1 of group 0. The seed must cast no vote: its group-0 term stays 0. It says so in one line,
which is also how the test knows the frames were taken in; without the fix the term moves to 1 instead.
"""
import os, re, socket, struct, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, HOST, mgmt  # noqa: E402

PROTO = int(re.search(r'#define EFS_PROTOCOL_VERSION (\d+)u',
                      (Path(__file__).resolve().parent.parent / 'include/efs/protocol.h').read_text()).group(1))
CLIENT_HELLO, RAFT, VOTE_REQ, PREVOTE_REQ = 165, 93, 1, 8
DROPPED = 'takes no raft message'


def call(sock, kind, payload):
    sock.sendall(struct.pack('>IB', 1 + len(payload), kind) + payload)
    head = sock.recv(5, socket.MSG_WAITALL)
    n, rkind = struct.unpack('>IB', head)
    return rkind, sock.recv(n - 1, socket.MSG_WAITALL) if n > 1 else b''


def frame(kind):  # include/efs/wire.h: from raft id 1 (member 2) to raft id 0, term 1, empty log
    return struct.pack('>4B2i8QI', kind, 0, 0, 0, 1, 0, 1, 7, 0, 0, 0, 0, 0, 0, 0)


work = Path(tempfile.mkdtemp(prefix='efs-k498-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k498', [1], env)
try:
    c.start(1)
    with socket.create_connection((HOST, int(c.ep(1).rsplit(':', 1)[1])), timeout=30) as s:
        _, rep = call(s, CLIENT_HELLO, b'EFSP' + struct.pack('=IQ', PROTO, 1))
        assert struct.unpack('=i', rep[:4])[0] == 0, rep
        for kind in (PREVOTE_REQ, VOTE_REQ):
            call(s, RAFT, frame(kind))
    end = time.monotonic() + 30
    while True:
        rc, out = mgmt(c.env, 'raft-status', c.ep(1))
        term = re.search(r'\bterm=(\d+)', out)
        log = c.log(1)
        if (term and term.group(1) != '0') or DROPPED in log or time.monotonic() > end:
            break
        time.sleep(0.05)
    assert rc == 0 and term, out
    assert term.group(1) == '0', f'the unformed seed cast a vote: {out}'
    assert DROPPED in log, 'no line says the frames were dropped'
    print('K498 unformed inbox: ok')
finally:
    c.stop_all()
