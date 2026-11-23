#!/usr/bin/env python3
"""K163: the mgmt submit path (`sess_rpc`, shared by `raft-session fence`) follows a
NOT_PRIMARY hint that names a dead member back to the seed instead of failing IO.

A stub seed speaks the protocol declaration, LIST_NODES and RAFT_MKFS. Its first
RAFT_MKFS answer is NOT_PRIMARY with a hint naming member 3, which LIST_NODES places
on a closed port (the SIGKILLed leader before an election). `efs-mgmt commands-policy
NODE:PORT get` goes through the same `sess_rpc` as the fence stages.

  1. stale hint, then the seed admits: exit 0 (devel: rc=-1 EFS_ERR_IO, the fence
     phase=participant-floor failure of the K54 gate);
  2. the seed answers the stale hint every time: 8 attempts (4 requests, each stale hint
     costs the request and the failed dial), rc=-15 NOT_PRIMARY (bounded as before; the barrier above retries NOT_PRIMARY inside its own deadline);
  3. the seed itself is closed: rc=-1 at once, one connection (fail closed, not a loop).

Usage: test_k163_stale_hint.py [TREE]
"""
import ctypes, re, socket, struct, subprocess, sys, threading
from pathlib import Path

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
CLIENT_HELLO, CLIENT_HELLO_REPLY, LIST_NODES, LIST_NODES_REPLY, MKFS, MKFS_REPLY = 165, 166, 12, 13, 95, 96
NOT_PRIMARY = -15
VERSION = 6  # EFS_PROTOCOL_VERSION


class Node(ctypes.Structure):  # struct efs_node (include/efs/common.h)
    _fields_ = [('id', ctypes.c_uint32), ('addr', ctypes.c_char * 64), ('port', ctypes.c_uint16),
                ('storage_path', ctypes.c_char * 4096), ('quota', ctypes.c_uint64),
                ('used', ctypes.c_uint64), ('token', ctypes.c_uint64),
                ('down_until_ms', ctypes.c_uint64), ('hb_fail_streak', ctypes.c_uint32)]


class NodeList(ctypes.Structure):  # struct efs_msg_list_nodes_reply, EFS_MAX_NODES 16
    _fields_ = [('node_count', ctypes.c_uint32), ('nodes', Node * 16)]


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


class Seed:
    """Answers MKFS with NOT_PRIMARY hint=2 for the first `stale` requests, then OK."""

    def __init__(self, dead_port, stale):
        self.dead_port, self.stale, self.mkfs = dead_port, stale, 0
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

    def serve(self, conn):
        with conn:
            while True:
                head = exact(conn, 5)
                if not head:
                    return
                n, typ = struct.unpack('>IB', head)
                exact(conn, n - 1)
                if typ == CLIENT_HELLO:
                    body, rt = struct.pack('=iI', 0, VERSION), CLIENT_HELLO_REPLY
                elif typ == LIST_NODES:
                    nl = NodeList()
                    nl.node_count = 1
                    nl.nodes[0].id, nl.nodes[0].addr, nl.nodes[0].port = 3, b'127.0.0.1', self.dead_port
                    body, rt = bytes(nl), LIST_NODES_REPLY
                elif typ == MKFS:
                    self.mkfs += 1
                    stale = self.mkfs <= self.stale
                    body = struct.pack('=iiQQQ', NOT_PRIMARY if stale else 0, 2 if stale else -1, 7, 3, 1)
                    rt = MKFS_REPLY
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


def main():
    dead = closed_port()
    seed = Seed(dead, stale=1)
    exit_code, rc = policy(seed.port)
    assert (exit_code, rc) == (0, 0), ('a hint naming a dead member must fall back to the seed', exit_code, rc)
    assert seed.mkfs == 2, seed.mkfs
    seed.close()
    print('K163 (1): stale hint to a dead member, the seed admits on the retry: rc=0 PASS', flush=True)

    seed = Seed(dead, stale=10**6)
    exit_code, rc = policy(seed.port)
    assert (exit_code, rc) == (1, NOT_PRIMARY), (exit_code, rc)
    assert seed.mkfs == 4, ('8 attempts: a request and a failed dial per stale hint', seed.mkfs)
    seed.close()
    print('K163 (2): the seed keeps naming the dead member: 8 attempts (4 requests), rc=-15 PASS', flush=True)

    exit_code, rc = policy(closed_port())
    assert (exit_code, rc) == (1, -1), ('a closed seed stays EFS_ERR_IO', exit_code, rc)
    print('K163 (3): the seed itself unreachable: rc=-1, fail closed PASS', flush=True)
    print('K163 stale leader hint: the mgmt submit follows the election back to the seed PASS')


if __name__ == '__main__':
    main()
