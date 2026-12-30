#!/usr/bin/env python3
"""K395: a member at its connection cap still takes another member's connection (accept path, one real efsd).

The cap is the product's own: declared client connections are held until the daemon closes a new one. Then:
  A  a dial with the member bit and a HEARTBEAT is served;            B  the same without the bit is closed;
  C  a member dial whose declaration arrives in two pieces is served;
  D  a silent dial is closed, and a member dial behind it is served;
  E  a first request no member sends, on a member-pool connection, logs one line with its type (logged only, for now);
  F  the member pool is bounded (40 for one peer): the next member dial is closed, and one freed place takes it;
  G  member connections made under the cap take no ordinary place: the cap is reached at the same client count;
  H  after every close, the same counts are reached again;
  I  a member-pool connection that declares and then asks nothing is closed after the heartbeat silence bound, 30 s
     (TCP; after an RDMA upgrade no such bound applies).
Needs EFS_STORE_ROOT and a descriptor limit of 5,000. Run: python3 tests/test_k395_member_allowance.py"""
import os, resource, socket, struct, subprocess, sys, tempfile, time
from pathlib import Path
import k33_daemons as k

HEARTBEAT, HEARTBEAT_ACK, LIST_NODES, CLIENT_HELLO, CLIENT_HELLO_REPLY = 0, 1, 12, 165, 166
VERSION = 32   # EFS_PROTOCOL_VERSION
POOL = 40
fails = 0


def check(ok, what):
    global fails
    print(f'{"ok  " if ok else "FAIL"} {what}', flush=True)
    fails += not ok


def frame(kind, body=b''):
    return struct.pack('!IB', len(body) + 1, kind) + body


def hello(member):
    return frame(CLIENT_HELLO, b'EFSP' + struct.pack('=IQQ', VERSION, 1 if member else 0, 0))


def reply(s):
    """The next frame's type, or None when the daemon closed the connection."""
    try:
        head = s.recv(5, socket.MSG_WAITALL)
        if len(head) != 5:
            return None
        n, kind = struct.unpack('!IB', head)
        if n > 1:
            s.recv(n - 1, socket.MSG_WAITALL)
        return kind
    except OSError:
        return None


def dial(addr, member, pieces=False):
    """A declared connection, or None."""
    s = socket.create_connection(addr, timeout=10)
    try:
        data = hello(member)
        if pieces:
            s.sendall(data[:3])
            time.sleep(0.01)
            data = data[3:]
        s.sendall(data)
    except OSError:
        s.close()
        return None
    if reply(s) != CLIENT_HELLO_REPLY:
        s.close()
        return None
    return s


def served(s):
    if not s:
        return False
    try:
        s.sendall(frame(HEARTBEAT))
    except OSError:
        return False
    return reply(s) == HEARTBEAT_ACK


def fill(addr, member=False, limit=6000):
    held = []
    while len(held) < limit:
        s = dial(addr, member)
        if not s:
            break
        held.append(s)
    return held


def close(held):
    for s in held:
        s.close()
    held.clear()
    time.sleep(1)   # the handlers end on the daemon's side


def main():
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if sys.platform != 'linux' or (hard != resource.RLIM_INFINITY and hard < 5000):
        print('NOTRUN: needs Linux and a descriptor limit of 5000')
        return 77
    resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
    print(f'REC kernel {os.uname().release}', flush=True)
    work = Path(tempfile.mkdtemp(prefix='k395a-'))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'k395a', (1,), env)
    try:
        c.start(1)
        c.wait_log(1, r'listening on')
        host, port = c.ep(1).rsplit(':', 1)
        addr = (host, int(port))
        clients = fill(addr)
        cap = len(clients)
        print(f'REC client connections held at the cap: {cap}', flush=True)
        check(cap >= 64, 'the cap was reached')

        m = dial(addr, True)
        check(served(m), 'A at the cap, a member dial and its heartbeat are served')
        check(dial(addr, False) is None, 'B at the cap, a client dial is closed')
        p = dial(addr, True, pieces=True)
        check(served(p), 'C a member declaration in two pieces is served')

        silent = socket.create_connection(addr, timeout=10)
        t0 = time.monotonic()
        behind = dial(addr, True)
        t_behind = time.monotonic() - t0
        check(served(behind) and t_behind < 1, f'D a member dial behind a silent one is served ({t_behind * 1000:.0f} ms)')
        try:
            gone = silent.recv(1) == b''
        except ConnectionResetError:
            gone = True
        except socket.timeout:
            gone = False
        check(gone, f'D the silent dial is closed ({(time.monotonic() - t0) * 1000:.0f} ms)')
        silent.close()

        u = dial(addr, True)
        if u:
            u.sendall(frame(LIST_NODES))
            reply(u)
        time.sleep(0.5)
        lines = [l for l in (c.dir / 'n1.log').read_text(errors='replace').splitlines()
                 if f'unlisted request type={LIST_NODES}' in l]
        check(u is not None and len(lines) == 1, f'E one line names the unlisted type ({len(lines)})')

        pool = [s for s in (m, p, behind, u) if s]
        pool += fill(addr, member=True, limit=200)
        check(len(pool) == POOL, f'F the member pool holds {len(pool)}, wanted {POOL}')
        if pool:
            pool.pop().close()
            time.sleep(1)
            check(served(dial(addr, True)), 'F one freed place takes the next member')
        close(pool)
        close(clients)

        members = [s for s in (dial(addr, True) for _ in range(10)) if s]
        check(len(members) == 10 and all(map(served, members)), 'G ten member connections under the cap')
        clients = fill(addr)
        check(len(clients) == cap, f'G the cap is reached at {len(clients)} clients, as before ({cap})')
        close(clients)
        close(members)

        clients = fill(addr)
        again = fill(addr, member=True, limit=200)
        check((len(clients), len(again)) == (cap, POOL), f'H after all closes: {len(clients)} and {len(again)}')
        close(again)
        close(clients)
        quiet = dial(addr, True)
        check(quiet is not None, 'I a member declares')
        if quiet:
            quiet.settimeout(45)
            t0 = time.monotonic()
            try:
                eof = quiet.recv(1) == b''
            except ConnectionResetError:
                eof = True
            except OSError:
                eof = False
            took = time.monotonic() - t0
            check(eof and 28 <= took <= 35, f'I the silent member connection is closed at 30 s ({took:.1f} s)')
    finally:
        c.stop_all()
    print(f'{"FAIL" if fails else "PASS"} k395 member allowance', flush=True)
    if not fails:
        subprocess.run(['rm', '-rf', str(work)])
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
