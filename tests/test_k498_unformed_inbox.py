#!/usr/bin/env python3
"""K498: a seed that has proposed nothing hands raft no message.

1. One efsd on an empty store (an unformed seed). The test speaks the daemon protocol to it as member 2: a pre-vote
   and a vote request for term 1 of group 0. The seed must cast no vote: its group-0 term stays 0. It says so in one
   line, which is also how the test knows the frames were taken in; without the fix the term moves to 1 instead.
2. Three members form; then the seed's store is replaced by an empty directory and the members start in each order:
   the empty seed first, last, and restarted while the others elect (member 2 down as well, then back). The old
   members' frames reach it and it logs no vote and no pre-vote.
3. A member with an empty directory joins again: refused, and it logs no vote and no pre-vote.
"""
import os, re, socket, struct, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, HOST, mgmt  # noqa: E402

PROTOCOL = 27  # EFS_PROTOCOL_VERSION
CLIENT_HELLO, RAFT, VOTE_REQ, PREVOTE_REQ = 165, 93, 1, 8
DROPPED = 'takes no raft message'
VOTED = re.compile(r'raft: group=\d+ (pre)?vote (granted|refused)')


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
    c.wait_log(1, r'raft-host: up ')
    with socket.create_connection((HOST, int(c.ep(1).rsplit(':', 1)[1])), timeout=30) as s:
        _, rep = call(s, CLIENT_HELLO, b'EFSP' + struct.pack('=IQQ', PROTOCOL, 1, 0))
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


def leader(c, ids):
    """Wait until members ids name one of themselves as group 0's leader."""
    end = time.monotonic() + 60
    while True:
        seen = {(re.search(r'leaders.* group0=node(\d+)', mgmt(c.env, 'raft-status', c.ep(i))[1]) or [0, '0'])[1]
                for i in ids}
        if len(seen) == 1 and int(min(seen)) in ids:
            return
        assert time.monotonic() < end, (ids, seen)
        time.sleep(0.1)


def silent(c, what):
    # a member of the old cluster has reached us: its frame arrived, or K398 refused its declaration
    c.wait_log(1, DROPPED + '|' + VOTED.pattern + '|refused declaration of another cluster')
    said = VOTED.search(c.last_run(1))
    assert not said, f'{what}: the empty seed answered: {c.last_run(1)[said.start():][:300]}'
    rc, out = mgmt(c.env, 'raft-status', c.ep(1))
    assert rc == 0 and re.search(r'\bterm=0\b', out), f'{what}: {out}'
    print(f'K498 {what}: ok', flush=True)


c = Cluster(work, 'k498-three', [1, 2, 3], env)
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for i in (1, 2, 3):
        c.stop(i)
    (c.dir / 'n1').rename(c.dir / 'n1.aside')

    c.init_cluster(1, c.dir / 'n1')  # K498: since the one-time step, an emptied server is a seed only by this mistake
    c.start(1)                       # the empty seed first
    c.start(2, join=1)
    c.start(3, join=1)
    leader(c, (2, 3))
    silent(c, 'empty seed first')
    for i in (1, 2, 3):
        c.stop(i)

    c.start(2, join=1)               # the empty seed last
    c.start(3, join=1)
    leader(c, (2, 3))
    c.start(1)
    silent(c, 'empty seed last')
    for i in (1, 2, 3):
        c.stop(i)

    c.start(1)                       # restarted while the others elect; with 2 down, 3 asks only the seed
    c.start(3, join=1)
    silent(c, 'empty seed beside one member')
    c.stop(1)
    c.start(2, join=1)
    c.start(1)
    leader(c, (2, 3))
    silent(c, 'empty seed restarted during the election')

    c.stop(2)
    (c.dir / 'n2').rename(c.dir / 'n2.aside')
    (c.dir / 'n2').mkdir()
    p = subprocess.run([str(EFSD), '--join', c.ep(3), '--listen', c.ep(2), str(c.dir / 'n2'),
                        '--quota', '1G', '--discovery-port', '0'], capture_output=True, text=True, env=env, timeout=60)
    out = p.stdout + p.stderr
    assert p.returncode == 1 and 'refused' in out, out[-800:]
    assert not VOTED.search(out), out[-800:]
    print('K498 empty joiner: ok')
finally:
    c.stop_all()
