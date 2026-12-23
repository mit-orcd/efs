#!/usr/bin/env python3
"""K168: a NOT_PRIMARY hint names a member the answering member believes is up, or no member.

Live, on a formed four-member cluster of private efsd processes. A SESSION_APPEND_NEXT step
needs a member that hosts both metadata groups of the shard; a member that does not answers
NOT_PRIMARY and names one. devel names the lowest such member, up or down.

  1. all up: some member answers NOT_PRIMARY with a hint that is a member id (>= 0, a live member);
  2. that member is SIGKILLed; after the heartbeat has marked it down (EFS_HB_DOWN_FAILS missed
     heartbeats of 2 s) no member's hint names it: every hint is another member or none, and never
     the zeroed hint 0 for a member that cannot answer (a request that needs a group no member leads);
  3. the member restarts and answers heartbeats again: it is named again, so the hint is a view,
     not a ban (the lowest hosting member, as before).

  4. a member that is SIGSTOPped (its port still accepts, no dial fails) stops being named once the heartbeat marks it.

Usage: test_k168_hint_down.py [TREE]   (needs a built efsd and libefs.a; a scratch host test)
"""
import os, signal, socket, struct, sys, tempfile, time
from pathlib import Path

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests/live'))
import ticket_put  # noqa: E402

CLIENT_HELLO, MKFS, MKFS_REPLY = 165, 95, 96
APPEND_NEXT = 38  # EFS_MD_REQ_SESSION_APPEND_NEXT
NOT_PRIMARY = -15


def exact(sock, n):
    b = b''
    while len(b) < n:
        part = sock.recv(n - len(b))
        if not part:
            raise ConnectionError('closed')
        b += part
    return b


def frame(typ, body):
    return struct.pack('>IB', len(body) + 1, typ) + body


def ask(port):
    """(rc, hint) of one APPEND_NEXT step (group 0, shard 1, epoch 1) sent to the member on port."""
    with socket.create_connection(('127.0.0.1', port), timeout=10) as s:
        s.sendall(frame(CLIENT_HELLO, b'EFSP' + struct.pack('=IQQ',27,2,0)))
        n, _ = struct.unpack('>IB', exact(s, 5))
        exact(s, n - 1)
        payload = bytes([0, APPEND_NEXT]) + b'\x11' * 16 + struct.pack('>II', 1, 1)
        s.sendall(frame(MKFS, payload))
        n, typ = struct.unpack('>IB', exact(s, 5))
        body = exact(s, n - 1)
        assert typ == MKFS_REPLY and len(body) == 32, (typ, len(body))
        rc, hint = struct.unpack('=ii', body[:8])
        return rc, hint


def hints(cluster, alive):
    out = {}
    for i in alive:
        try:
            out[i + 1] = ask(cluster.base + i)
        except (OSError, ConnectionError):
            out[i + 1] = None
    return out


def named(h):
    """Member ids (1-based) named by NOT_PRIMARY answers; -1 hints name nobody."""
    return {v[1] + 1 for v in h.values() if v and v[0] == NOT_PRIMARY and v[1] >= 0}


def source_rules():
    """Rule 2 (no hint says so explicitly, never node 1) on the forwards: the reply a failed forward leaves
    carries leader_hint -1, set where the zeroed reply is made. Text check; the live part cannot make every
    forward fail."""
    s = (root / 'src/server/raft_host.c').read_text()
    a = s.index('static int host_rpc_submit')
    assert 'rep->leader_hint = -1' in s[a:a + 1500], 'host_rpc_submit zeroes the reply with hint -1'
    b = s.index('static int host_remote_cmd_impl')
    assert 'rep->leader_hint = -1' in s[b:b + 600], 'host_remote_cmd_impl starts with hint -1'
    for site in ('host_hint_peer(h, need, 2)', 'host_hint_peer(h,groups,2)', 'host_hint_peer(h, groups, ng)',
                 'host_hint_peer(h,&group,1)'):
        assert site in s, ('a hint site names a member through host_hint_peer', site)
    assert 'leader_hint = host_fwd_leader_pick' not in s and 'leader_hint=host_pick_peer' not in s and 'peer=host_pick_peer(h,both,2,-1);pthread' not in s, 'a hint site still names an unchecked member'
    assert s.count('host_hint_leader(h, group)') >= 2, 'the retired-group hints forget a dead remembered leader'


def main():
    with tempfile.TemporaryDirectory(prefix='efs-k168-', dir=os.environ.get('TMPDIR')) as d:
        cluster = ticket_put.Cluster(root, Path(d), members=4, extra=['--quota', '1G'], env=os.environ)
        try:
            cluster.form()
            t0 = time.time()
            while True:  # the members must have a view of the group hosting before one can name another
                h = hints(cluster, range(4))
                names = named(h)
                if names or time.time() - t0 > 30:
                    break
                time.sleep(0.5)
            print('K168 all up: hints', h, flush=True)
            assert names, ('some member is not a dual host and names one', h)
            victim = min(names)
            p = cluster.procs.pop(victim - 1)
            p.send_signal(signal.SIGKILL)
            p.wait(timeout=60)
            alive = sorted(cluster.procs)
            t0, h = time.time(), {}
            while time.time() - t0 < 25:  # 3 missed heartbeats of 2 s, and the cycle that notices
                h = hints(cluster, alive)
                if victim not in named(h):
                    break
                time.sleep(1)
            print(f'K168 member {victim} killed: hints after {time.time() - t0:.0f} s', h, flush=True)
            assert victim not in named(h), ('a hint still names the member that is down', victim, h)
            for member, v in h.items():
                assert v is not None, ('a live member answered', member)
                # rule 2: no hint is the zeroed one: a hint of 0 names member 1, and is only valid
                # when member 1 is up and hosts both groups
                if v[0] == NOT_PRIMARY and v[1] == 0:
                    assert 0 in alive and hints(cluster, [0])[1][0] != NOT_PRIMARY, ('a zeroed hint names member 1', h)
            cluster.start(victim - 1)
            t0 = time.time()
            while time.time() - t0 < 25 and victim not in named(hints(cluster, sorted(cluster.procs))):
                time.sleep(1)
            h = hints(cluster, sorted(cluster.procs))
            print(f'K168 member {victim} back: hints after {time.time() - t0:.0f} s', h, flush=True)
            assert victim in named(h), ('the member is named again once it answers heartbeats', h)
            # 4. a member that is stopped, not killed: its port still accepts (the kernel backlog), so only the
            # heartbeat can mark it down; no dial fails
            stopped = cluster.procs[victim - 1]
            stopped.send_signal(signal.SIGSTOP)
            try:
                t0, h = time.time(), {}
                alive = sorted(set(cluster.procs) - {victim - 1})
                while time.time() - t0 < 40:
                    h = hints(cluster, alive)
                    if victim not in named(h):
                        break
                    time.sleep(1)
                print(f'K168 member {victim} stopped: hints after {time.time() - t0:.0f} s', h, flush=True)
                assert victim not in named(h), ('a hint names a member that is stopped', victim, h)
            finally:
                stopped.send_signal(signal.SIGCONT)
        finally:
            cluster.close()
    source_rules()
    print('K168 hint names a member that is up, or none PASS')


if __name__ == '__main__':
    main()
