#!/usr/bin/env python3
"""K102 join red 2 (K546): PUT_SEGMENT for a missing pack object must not hold its guard for a silent voter.

Three loopback efsd, leaders at member 1. Member 3 is SIGSTOPped: its connections stay open and it says nothing.
Member 1 is sent, for pack objects that do not exist (member 1 and member 2 both hold none: a majority):
  put1 X, then put2 X (same guard), put Y (another segment), delete X and delete Z (GC_SEGMENT_BATCH).
PASS: each is answered within BOUND_S. Member 2's answer already proves the absence, so nothing waits for member 3.
At b626d8c634 put1 waits out the 30 s receive timeout of its pooled connection to member 3 holding X's guard
exclusively. put Y, on another segment, pays only the ~2 s of a new dial; put2 X and delete X cannot pass X's guard
until put1 lets go, and delete Z waits behind delete X (accept takes the guard with the reclaim journal's mutex held).
d051859e2379 answers from member 1's store. No mount. NOTRUN states exit 2.
"""
import re, signal, socket, struct, subprocess, sys, threading, time
import k102_cluster as h

BOUND_S = 5.0
VERSION = int(re.search(r'define EFS_PROTOCOL_VERSION +(\d+)u', (h.ROOT / 'include/efs/protocol.h').read_text()).group(1))
HELLO = struct.pack('>IB', 25, 165) + b'EFSP' + struct.pack('=IQQ', VERSION, 2, 0)   # as tests/test_expiry_policy_live.py
PUT, PUT_REPLY, GCSEG, GCSEG_REPLY, GEOMETRY = 157, 158, 161, 162, 8192


def exact(s, n):
    b = b''
    while len(b) < n:
        part = s.recv(n - len(b))
        assert part, 'connection closed'
        b += part
    return b


def ask(port, kind, body):
    with socket.create_connection(('127.0.0.1', port), timeout=200) as s:
        s.sendall(HELLO)
        exact(s, struct.unpack('>I', exact(s, 4))[0])
        s.sendall(struct.pack('>IB', len(body) + 1, kind) + body)
        reply = exact(s, struct.unpack('>I', exact(s, 4))[0])
        return reply[0], reply[1:]


t = h.Three('k102b')
try:
    h.k.place_leaders(t.c, 1)
    port = t.c.ports[1]
    zsum = bytes.fromhex(subprocess.check_output([t.tool, 'sum', str(GEOMETRY // 2)], text=True).strip())

    def put(ident):
        return PUT, struct.pack('>BBBBIQQ', 0, 0, 0, 0, GEOMETRY, ident, 1) + zsum + bytes(GEOMETRY // 2)

    def delete(ident):
        return GCSEG, struct.pack('>BBBBIQQ', 0, 0, 0, 0, 1, ident, 1)

    X, Y, Z = 0x102001, 0x102002, 0x102003
    done, t0 = {}, [0.0]

    def run(name, after, msg):
        time.sleep(after)   # the order of arrival is what the case is about
        sent = time.monotonic()
        kind, body = ask(port, *msg)
        done[name] = (sent - t0[0], time.monotonic() - sent, kind, body[:12].hex())

    calls = [('put1 X', 0, put(X)), ('put2 X', 1, put(X)), ('put Y', 1, put(Y)),
             ('delete X', 1, delete(X)), ('delete Z', 2, delete(Z))]
    # leave member 1 exactly one pooled connection to member 3: put1 gets it, later asks dial and give up in ~2 s
    ask(port, *put(0x103000))
    t.c.procs[3].send_signal(signal.SIGSTOP)
    try:
        t0[0] = time.monotonic()
        threads = [threading.Thread(target=run, args=c, daemon=True) for c in calls]
        for th in threads:
            th.start()
        for th in threads:
            th.join(150 * h.k.SLOW)
    finally:
        t.c.procs[3].send_signal(signal.SIGCONT)
    for name, _, _ in calls:
        if name in done:
            sent, took, kind, body = done[name]
            print(f'{name:8s} sent at {sent:5.1f} s, answered after {took:6.1f} s (type {kind}, {body})')
        else:
            print(f'{name:8s} not answered in 150 s')
    if 'put1 X' in done and done['put1 X'][2] != PUT_REPLY:
        print('NOTRUN: member 1 did not answer PUT_SEGMENT with its reply')
        sys.exit(2)
    late = [n for n, _, _ in calls if n not in done or done[n][1] > BOUND_S * h.k.SLOW]
    print('PASS' if not late else f'FAIL later than {BOUND_S:.0f} s: {late}', 'test_k102_join_segment_guard')
    sys.exit(1 if late else 0)
finally:
    t.stop()
