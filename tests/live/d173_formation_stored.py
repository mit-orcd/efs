"""D173. Start and restart 20 clusters on fcstor012. Run efs-mgmt on fstor007.

Start 'members' first, then 'observe'. The observer reports the three node
ids only after a single poll sees stored records and the same two leaders.
The server side then stops its three processes and reads all six keys.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys

from d173_formation_sample import formation, ready, wait_for

MEMBER = 'fcstor012'
OBSERVER = 'fstor007-mgmt'
CONTROL = 24279
BASE = 24218
TRIALS = 20


def observe(work, mgmt, stored):
    address = socket.gethostbyname(MEMBER)
    with socket.create_connection((address, CONTROL), timeout=30) as conn:
        conn.settimeout(240)
        for trial in range(TRIALS):
            base = BASE + trial * 3
            endpoints = [f'{address}:{base + i}' for i in range(3)]
            for restart in ([False, True] if stored else [False]):
                if conn.recv(1) != bytes([2 * trial + restart]):
                    raise RuntimeError('unexpected trial number')
                view = work / f'trial-{trial + 1:02d}-{"restart" if restart else "start"}'
                view.mkdir()
                nodes = wait_for([], 'all three member reports',
                                 lambda: ready(mgmt, endpoints, view, stored=stored))
                conn.sendall(''.join(nodes).encode())
                print(view, 'members', nodes, flush=True)


def members(work, args, stored):
    address = socket.gethostbyname(MEMBER)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.settimeout(240)
        listener.bind((address, CONTROL))
        listener.listen(1)
        print('waiting for observer', flush=True)
        conn, peer = listener.accept()
    with conn, (work / 'members.tsv').open('x') as rows:
        if peer[0] != socket.gethostbyname(OBSERVER):
            raise ValueError('unexpected observer host')
        conn.settimeout(150)

        def observed(base, restart):
            conn.sendall(bytes([2 * ((base - BASE) // 3) + restart]))
            nodes = conn.recv(3, socket.MSG_WAITALL).decode()
            if sorted(nodes) != list('123'):
                raise ValueError(f'incomplete views: {nodes}')
            return nodes

        print('trial\trestart\tnodes\tfirst\tsecond\tthird', file=rows)
        missing = restarts = 0
        for trial in range(TRIALS):
            base = BASE + trial * 3
            first = work / f'trial-{trial + 1:02d}'
            for restart in ([False, True] if stored else [False]):
                out = first / 'restart' if restart else first
                nodes, masks = formation(args, out, base, host=address, observer=observed, restart=restart)
                print(trial + 1, int(restart), nodes, *masks, sep='\t', file=rows, flush=True)
                print(out, nodes, masks, flush=True)
                if masks != [3, 3, 3]:
                    missing += 1
                    if stored:
                        raise RuntimeError('missing membership after positive report')
                elif stored:
                    for i in (1, 2, 3):
                        if (out / f'n{i}.log').read_text().count('formation_complete=1, both membership records stored') != 1:
                            raise RuntimeError(f'expected one positive report from n{i}')
                    restarts += int(restart)
        print(f'{missing}/{TRIALS} missing, {restarts} restarts checked', flush=True)
        if missing:
            raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('side', choices=('members', 'observe'))
    parser.add_argument('--leaders-only', action='store_true', help='stop at the old observation and do not restart')
    args = parser.parse_args()
    if os.geteuid() == 0 or any(k.startswith('EFS_FAULT_') for k in os.environ):
        parser.error('use the normal login user and no test hooks')
    local = args.side == 'members'
    if socket.gethostname().split('.')[0] != (MEMBER if local else OBSERVER):
        parser.error('use fcstor012 for members and fstor007 for the observer')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from store_root import store_root
    root = Path(store_root() if local else os.environ['EFS_STORE_ROOT']).resolve(strict=True)
    prefix = r'/data1/\d\d' if local else r'/data1/efs/runs'
    if not re.fullmatch(prefix + r'/astra102-[^/]+/stores', str(root)):
        parser.error('use this run’s own store directory')
    work = root / 'formation'
    work.mkdir()
    os.environ.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1', TMPDIR=str(work))
    args.heartbeat = False
    args.server_tree = Path.cwd()
    args.binary = 'efsd-meta'
    args.reader = args.server_tree / 'formation-read'
    mgmt = args.server_tree / 'efs-mgmt'
    for path in ([args.server_tree / args.binary, args.reader] if local else [mgmt]):
        print(path, hashlib.sha256(path.read_bytes()).hexdigest(), flush=True)

    def interrupted(signum, frame):
        raise InterruptedError(f'signal {signum}')
    signal.signal(signal.SIGTERM, interrupted)
    if local:
        listeners = subprocess.check_output(['ss', '-ltnH'], text=True)
        for row in listeners.splitlines():
            port = int(row.split()[3].rsplit(':', 1)[-1])
            if BASE <= port <= CONTROL:
                raise RuntimeError(f'port {port} in use')
        members(work, args, not args.leaders_only)
    else:
        observe(work, mgmt, not args.leaders_only)


if __name__ == '__main__':
    main()
