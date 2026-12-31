#!/usr/bin/env python3
"""K163: a NOT_PRIMARY hint that names a dead member is definite non-admission, and the
session fence waits out the election inside its existing 15 s deadline instead of failing.

A stub seed speaks the protocol declaration, LIST_NODES and RAFT_MKFS. A stale answer is
NOT_PRIMARY with a hint naming member 3, which LIST_NODES places on a port that refuses
connections (the SIGKILLed leader before an election).

  1. `efs-mgmt commands-policy` (one sess_rpc, no deadline): a stale hint ends rc=-15 NOT_PRIMARY after
     ONE request (devel: rc=-1 EFS_ERR_IO), no loop and no pause added; a second call is admitted;
  2. a seed that is itself closed stays rc=-1;
  3. `efs-mgmt raft-session fence`: the first request of each kind (BEGIN, the ssh GET, STORAGE_FENCE,
     the bitmap read, FENCE_LOC, ACK, FINISH, the final GET) is answered with the stale hint; the fence completes rc=0
     (devel: fails at BEGIN, status 3);
  4. BEGIN answered BUSY once is retried (a repeat BEGIN is safe in every state): the fence completes.

Usage: test_k163_stale_hint.py [TREE]
"""
import ctypes, re, socket, struct, subprocess, sys, threading
from pathlib import Path

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
CLIENT_HELLO, CLIENT_HELLO_REPLY, LIST_NODES, LIST_NODES_REPLY, MKFS, MKFS_REPLY = 165, 166, 12, 13, 95, 96
NOT_PRIMARY = -15
VERSION = 35  # EFS_PROTOCOL_VERSION


class Node(ctypes.Structure):  # struct efs_node (include/efs/common.h)
    _fields_ = [('id', ctypes.c_uint32), ('addr', ctypes.c_char * 64), ('port', ctypes.c_uint16),
                ('storage_path', ctypes.c_char * 4096), ('quota', ctypes.c_uint64),
                ('used', ctypes.c_uint64), ('token', ctypes.c_uint64),
                ('down_until_ms', ctypes.c_uint64), ('hb_fail_streak', ctypes.c_uint32)]


class NodeList(ctypes.Structure):  # struct efs_msg_list_nodes_reply, EFS_MAX_NODES 16
    _fields_ = [('node_count', ctypes.c_uint32), ('nodes', Node * 16), ('mode', ctypes.c_uint32)]


def exact(sock, n):
    b = b''
    while len(b) < n:
        part = sock.recv(n - len(b))
        if not part:
            return None
        b += part
    return b


def closed_port():
    """A port that refuses connections and stays ours: bound, never listening, held
    open for the whole test so no other test's bind(0) can take it."""
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    HELD.append(s)
    return s.getsockname()[1]


HELD = []


BUSY = -13
CMD_SESSION, SESS_BEGIN, SESS_FINISH, SESS_STORAGE_FENCE = 9, 3, 6, 18
SESS_FENCE_LOC, SESS_ACK = 4, 5
SESSION_BITS = 4096


class Seed:
    """Stub seed. `stale` MKFS requests answer NOT_PRIMARY hint=2 (commands-policy mode); with
    `fence` set it plays the session fence: the first request of each kind is stale, BEGIN is
    BUSY once when `busy_begin`; shard 1 is touched so FENCE_LOC and ACK run."""

    def __init__(self, dead_port, stale=0, fence=False, busy_begin=False, peers=None, always_np=None, list_limit=None):
        self.dead_port, self.stale, self.fence, self.busy_begin = dead_port, stale, fence, busy_begin
        self.list_limit, self.lists = list_limit, 0
        self.peers, self.always_np = peers, always_np  # peers: [(id, port)] LIST_NODES; always_np: hint of every answer
        self.mkfs, self.seen, self.finished = 0, set(), False
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        self.stop = False
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while not self.stop:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(conn,), daemon=True).start()

    def answer(self, req):
        """(rc, hint, salt) for one RAFT_MKFS request."""
        self.mkfs += 1
        if self.always_np is not None:
            return NOT_PRIMARY, self.always_np, 0
        if not self.fence:
            stale = self.mkfs <= self.stale
            return (NOT_PRIMARY, 2, 0) if stale else (0, -1, 0)
        if req[1] != CMD_SESSION:  # cleanup probe: nothing left to clean
            return 0, -1, 0
        sub = req[2]
        shard = struct.unpack('>I', req[19:23])[0] if sub == 0 else 0
        # the final GET (after FINISH) is its own kind: it is answered stale once too
        kind = (sub, shard >= SESSION_BITS, sub == 0 and self.finished)
        first = kind not in self.seen
        self.seen.add(kind)
        if self.busy_begin and sub == SESS_BEGIN and first:
            return BUSY, -1, 0
        if first:
            return NOT_PRIMARY, 2, 0
        if sub == SESS_FINISH:
            self.finished = True
        if sub == 0 and shard < SESSION_BITS:
            return 0, -1, 1 | ((1 if self.finished else 2) << 32)
        if sub == 0 and shard == SESSION_BITS:
            return 0, -1, 0x2  # one touched shard: FENCE_LOC and ACK run
        return 0, -1, 0

    def serve(self, conn):
        with conn:
            while True:
                head = exact(conn, 5)
                if not head:
                    return
                n, typ = struct.unpack('>IB', head)
                req = exact(conn, n - 1)
                if typ == CLIENT_HELLO:
                    body, rt = struct.pack('=iIQ', 0, VERSION, 0), CLIENT_HELLO_REPLY
                elif typ == LIST_NODES:
                    self.lists += 1
                    if self.list_limit is not None and self.lists > self.list_limit:
                        return  # a LIST_NODES that fails
                    nl = NodeList()
                    peers = self.peers or [(3, self.dead_port)]
                    nl.node_count = len(peers)
                    for k, (nid, nport) in enumerate(peers):
                        nl.nodes[k].id, nl.nodes[k].addr, nl.nodes[k].port = nid, b'127.0.0.1', nport
                    body, rt = bytes(nl), LIST_NODES_REPLY
                elif typ == MKFS:
                    rc, hint, salt = self.answer(req)
                    body, rt = struct.pack('=iiQQQ', rc, hint, 7, salt, 1), MKFS_REPLY
                else:
                    return
                conn.sendall(struct.pack('>IB', len(body) + 1, rt) + body)

    def close(self):
        self.stop = True
        self.srv.close()


def policy(port):
    r = subprocess.run([str(root / 'efs-mgmt'), 'commands-policy', f'127.0.0.1:{port}', 'get'],
                       capture_output=True, text=True, timeout=60)
    m = re.search(r'commands-policy rc=(-?\d+)', r.stdout)
    assert m, (r.stdout, r.stderr)
    return r.returncode, int(m.group(1))


def fence(port):
    r = subprocess.run([str(root / 'efs-mgmt'), 'raft-session', f'127.0.0.1:{port}', 'fence', '11' * 16],
                       capture_output=True, text=True, timeout=120)
    m = re.search(r'incomplete: phase=(\S+) epoch=\d+ rc=(-?\d+)', r.stderr)
    return r.returncode, (m.group(1), int(m.group(2))) if m else None, r.stdout


def main():
    dead = closed_port()
    seed = Seed(dead, stale=1)
    assert policy(seed.port) == (1, NOT_PRIMARY), 'a hint naming a dead member is NOT_PRIMARY, not IO'
    assert seed.mkfs == 1, ('one request, no loop in sess_rpc', seed.mkfs)
    assert policy(seed.port) == (0, 0), 'the next call, from the seed, is admitted'
    seed.close()
    print('K163 (1): stale hint to a dead member: rc=-15 after one request, then admitted PASS', flush=True)

    assert policy(closed_port()) == (1, -1), 'a closed seed stays EFS_ERR_IO'
    print('K163 (2): the seed itself unreachable: rc=-1, fail closed PASS', flush=True)

    # placement, not an election: a seed that is not a dual host names the lowest dual host (member 2,
    # down) for ever; the call goes on to the next member by id and a live one serves it
    alt = Seed(dead)
    seed = Seed(dead, always_np=1)
    seed.peers = [(1, seed.port), (2, dead), (3, alt.port)]
    assert policy(seed.port) == (0, 0) and seed.mkfs == 1 and alt.mkfs == 1, 'a hint naming a down member moves on to the next member'
    seed.close(); alt.close()
    print('K163 (3a): hint names a down member for good: the next member serves PASS', flush=True)
    # a rotated member that hints the dead one too (dual hosts 2 and 7, member 2 down): 7 is reached, and
    # the list is not in id order
    x, y = Seed(dead, always_np=1), Seed(dead)
    seed = Seed(dead, always_np=1)
    seed.peers = [(7, y.port), (3, x.port), (2, dead), (1, seed.port)]
    assert policy(seed.port) == (0, 0) and (seed.mkfs, x.mkfs, y.mkfs) == (1, 1, 1), (seed.mkfs, x.mkfs, y.mkfs)
    seed.close(); x.close(); y.close()
    print('K163 (3b): a rotated member that also hints the dead one: the call reaches the next dual host PASS', flush=True)
    # no member left: ends NOT_PRIMARY after one request; a failing LIST_NODES keeps its own rc (IO)
    seed = Seed(dead, always_np=1)
    seed.peers = [(1, seed.port), (2, dead)]
    assert policy(seed.port) == (1, NOT_PRIMARY) and seed.mkfs == 1
    seed.close()
    seed = Seed(dead, always_np=1, list_limit=1)
    seed.peers = [(1, seed.port), (2, dead), (3, seed.port + 1)]
    assert policy(seed.port) == (1, -1) and seed.mkfs == 1, 'a failing LIST_NODES is IO, not NOT_PRIMARY'
    seed.close()
    print('K163 (3c): no member left ends NOT_PRIMARY; a failing LIST_NODES keeps its rc PASS', flush=True)

    seed = Seed(dead, fence=True)
    code, fail, out = fence(seed.port)
    assert code == 0 and 'status=0 rc=0' in out, ('the fence waits out the stale hints', code, fail, out)
    seed.close()
    print('K163 (3): fence completes through a stale hint at every phase PASS', flush=True)

    seed = Seed(dead, fence=True, busy_begin=True)
    code, fail, out = fence(seed.port)
    assert code == 0 and 'status=0 rc=0' in out, ('BEGIN BUSY is retried in the same deadline', code, fail, out)
    seed.close()
    print('K163 (4): BEGIN answered BUSY is retried once, the fence completes PASS', flush=True)
    print('K163 stale leader hint: the fence follows the election inside its deadline PASS')


if __name__ == '__main__':
    main()
