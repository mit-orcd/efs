#!/usr/bin/env python3
"""K395, the shape of run r12: every client place of a member carries an upload that is refused after 400 ms and sent
again 50 ms later, and a leader dials. One efsd built with a cap of 128 (tests/faults/efsd-cap128); no mount.

The dial declares as a member and sends one Raft frame and waits for the transport reply. The frame is empty, which
the host refuses before its inbox: this shows the accept path and a free handler, not the inbox.
Red without the member allowance: every dial is closed. Green: each of 20 dials is answered inside 1 s while the 128
connections stay busy. Needs EFS_STORE_ROOT. Run: python3 tests/test_k395_busy_uploads.py"""
import os, socket, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons as k

PUT_CHUNK, PUT_CHUNK_REPLY, CLIENT_HELLO, CLIENT_HELLO_REPLY, RAFT, RAFT_REPLY = 6, 7, 165, 166, 93, 94
VERSION = 35   # EFS_PROTOCOL_VERSION
CAP, HOLD_MS, PAUSE_S, DIALS = 128, 400, 0.05, 20
fails = 0


def check(ok, what):
    global fails
    print(f'{"ok  " if ok else "FAIL"} {what}', flush=True)
    fails += not ok


def frame(kind, body=b''):
    return struct.pack('!IB', len(body) + 1, kind) + body


def recv(s):
    """(type, body) of the next frame, or (None, b'') when the daemon closed the connection."""
    try:
        head = s.recv(5, socket.MSG_WAITALL)
        if len(head) != 5:
            return None, b''
        n, kind = struct.unpack('!IB', head)
        return kind, s.recv(n - 1, socket.MSG_WAITALL) if n > 1 else b''
    except OSError:
        return None, b''


def declare(addr, features, cluster):
    """(socket, the member's cluster), or (None, 0) when the dial was closed."""
    try:
        s = socket.create_connection(addr, timeout=10)
        s.sendall(frame(CLIENT_HELLO, b'EFSP' + struct.pack('=IQQ', VERSION, features, cluster)))
    except OSError:
        return None, 0
    kind, body = recv(s)
    if kind != CLIENT_HELLO_REPLY:
        s.close()
        return None, 0
    return s, struct.unpack('=iIQ', body)[2]


def main():
    if sys.platform != 'linux':
        print('NOTRUN: needs Linux')
        return 77
    k.EFSD = k.root / 'tests/faults/efsd-cap128'
    work = Path(tempfile.mkdtemp(prefix='k395b-'))
    hold = work / 'hold'
    hold.write_text(f'{HOLD_MS}\n')
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env['EFS_FAULT_PUT_BUSY_FILE'] = str(hold)
    c = k.Cluster(work, 'k395b', (1,), env)
    stop, held, sent, closed, spans = threading.Event(), [], [0], [0], []

    def upload(s):
        while not stop.is_set():
            t0 = time.monotonic()
            try:
                s.sendall(frame(PUT_CHUNK, bytes(64)))
            except OSError:
                closed[0] += 1
                return
            if recv(s)[0] != PUT_CHUNK_REPLY:
                closed[0] += 1
                return
            spans.append(time.monotonic() - t0)
            sent[0] += 1
            time.sleep(PAUSE_S)

    try:
        c.start(1)
        c.wait_log(1, r'listening on')
        host, port = c.ep(1).rsplit(':', 1)
        addr = (host, int(port))
        s, cluster = declare(addr, 0, 0)
        check(cluster != 0, 'the daemon names its cluster')
        s.close()
        time.sleep(1)
        threads = []
        for _ in range(CAP):
            s, _ = declare(addr, 0, cluster)
            if not s:
                break
            held.append(s)
            threads.append(threading.Thread(target=upload, args=(s,)))
            threads[-1].start()
        check(len(held) == CAP, f'{len(held)} client places taken')
        check(declare(addr, 0, cluster)[0] is None, 'one more client dial is closed')
        time.sleep(1)
        before, served, worst = sent[0], 0, 0.0
        for _ in range(DIALS):
            t0 = time.monotonic()
            s, _ = declare(addr, 1, cluster)
            if s:
                try:
                    s.sendall(frame(RAFT))
                    if recv(s)[0] == RAFT_REPLY:
                        served += 1
                        worst = max(worst, time.monotonic() - t0)
                except OSError:
                    pass
                s.close()
            time.sleep(0.1)
        print(f'REC uploads answered while dialling: {sent[0] - before}; closed client connections: {closed[0]}; '
              f'shortest upload {min(spans, default=0) * 1000:.0f} ms', flush=True)
        check(closed[0] == 0 and sent[0] - before >= CAP, 'the client connections stayed busy')
        check(spans and min(spans) >= HOLD_MS / 1000, f'each upload was refused after {HOLD_MS} ms')
        check(served == DIALS and worst < 1,
              f"the leader's dial and Raft frame were answered {served} of {DIALS} times, slowest {worst * 1000:.0f} ms")
    finally:
        stop.set()
        for s in held:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        c.stop_all()
    print(f'{"FAIL" if fails else "PASS"} k395 busy uploads', flush=True)
    if not fails:
        subprocess.run(['rm', '-rf', str(work)])
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
