"""Restart a copy of an interrupted formation and 20 new three-member clusters."""
import argparse
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time

from d173_formation_sample import formation, ready, wait_for


def restart(args, trial, base, rows):
    out = trial / 'restart'
    endpoints = [f'127.0.0.1:{base + i}' for i in range(3)]
    times = []

    def check(port, again):
        assert port == base and again
        nodes = wait_for([], 'both stored records on all three members',
                         lambda: ready(args.server_tree / 'efs-mgmt', endpoints, out, stored=True))
        times.append((time.monotonic_ns() - start) / 1e9)
        return nodes

    start = time.monotonic_ns()
    nodes, masks = formation(args, out, base, observer=check, restart=True)
    print(trial.name, ''.join(nodes), *masks, f'{times[0]:.6f}', sep='\t', file=rows, flush=True)
    print(trial.name, masks, times[0], flush=True)
    if masks != [3, 3, 3]:
        raise RuntimeError('a stopped member lacks a record')


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from store_root import store_root
    root = Path(store_root())
    if (os.geteuid() == 0 or socket.gethostname().split('.')[0] != 'fcstor012' or
            not re.fullmatch('/data1/09/astra102-[^/]+/stores', str(root)) or
            any(k.startswith('EFS_FAULT_') for k in os.environ)):
        raise SystemExit('use a fresh private run as the login user on fcstor012 without test hooks')
    os.environ.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    args = argparse.Namespace(server_tree=Path.cwd(), binary='efsd-meta',
                              heartbeat=False, reader=Path.cwd() / 'formation-read')
    copied = root / 'copied'
    stores = [copied / f'n{i}/mdraft/kv' for i in (1, 2, 3)]
    if subprocess.check_output([args.reader, *stores], text=True).split() != ['1', '1', '1']:
        raise SystemExit('expected only group 0 on all three copies')
    for line in subprocess.check_output(['ss', '-ltnH'], text=True).splitlines():
        port = int(line.split()[3].rsplit(':', 1)[-1])
        if 24200 <= port <= 24202 or 24220 <= port <= 24279:
            raise SystemExit(f'port {port} in use')

    def interrupted(signum, frame):
        raise InterruptedError(f'signal {signum}')
    signal.signal(signal.SIGTERM, interrupted)
    with (root / 'restarts.tsv').open('x') as rows:
        print('trial\tnodes\tm1\tm2\tm3\tseconds', file=rows)
        restart(args, copied, 24200, rows)
        with (root / 'leaders.tsv').open('x') as leaders:
            print('trial\tnodes\tm1\tm2\tm3', file=leaders)
            for i in range(20):
                trial = root / f'trial-{i+1:02d}'
                base = 24220 + 3 * i
                nodes, masks = formation(args, trial, base)
                print(trial.name, ''.join(nodes), *masks, sep='\t', file=leaders, flush=True)
                restart(args, trial, base, rows)


if __name__ == '__main__':
    main()
