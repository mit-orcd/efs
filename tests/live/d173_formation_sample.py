"""D173. Observe automatic formation on three local servers without a mount.

One numbered data slot on fcstor012, TCP 127.0.0.1:24200-24259. Keep all
stores and logs under EFS_STORE_ROOT. Stop at the first agreed leader view.
Build d173_formation_read.c with the read-only D173 library even when running
an unmodified release. Use that release's own efs-mgmt and daemon.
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
import time


def view(text):
    """Match the original lifecycle test. Do not wait for the SALT record under test."""
    node = re.search(r'^node ([123]) root=1 ', text, re.M)
    leaders = dict(re.findall(r'group([02])=node([1-3])\b', text))
    if not node or set(leaders) != {'0', '2'}:
        return None
    for group in leaders:
        if not re.search(rf'group {group} hosted=1 .* voters=0x7 joint=0 retired=0', text):
            return None
    return node[1], leaders


def wait_for(processes, what, probe):
    end = time.monotonic() + 120
    while time.monotonic() < end:
        for process in processes:
            if process.poll() is not None:
                raise RuntimeError(f'pid {process.pid} exited {process.returncode} waiting for {what}')
        result = probe()
        if result:
            return result
        time.sleep(.2)
    raise TimeoutError(what)


def listening(port, host='127.0.0.1'):
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def ready(mgmt, endpoints, work, *, stored=False):
    views = []
    for order, endpoint in enumerate(endpoints, 1):
        before = time.time_ns()
        p = subprocess.run([mgmt, 'raft-status', endpoint], capture_output=True, text=True, timeout=10)
        with (work / 'views.log').open('a') as log:
            print(before, time.time_ns(), order, endpoint, p.returncode, file=log)
            print(p.stdout, p.stderr, file=log)
        member = view(p.stdout) if p.returncode == 0 else None
        if not member or (stored and not re.search(r'^ +formation_complete=1$', p.stdout, re.M)):
            return None
        views.append(member)
    if len({node for node, _ in views}) == 3 and all(v == views[0][1] for _, v in views):
        return [node for node, _ in views]
    return None


def stop(processes, work, metadata):
    for process in processes:
        if process.poll() is None:
            process.terminate()
    results = [p.wait(timeout=90) for p in processes]
    for order, (process, rc) in enumerate(zip(processes, results), 1):
        root = work / f'n{order}'
        if metadata:
            root /= 'mdraft'
        record = (root / 'log/efsd.exit').read_text().splitlines()
        required = {f'pid={process.pid}', 'outcome=orderly', 'rc=0'}
        if metadata:
            required.add('metadata_persist=done')
        else:
            required.update(('put_sync=done', 'reclaim_journal=done', 'usage_flush=done'))
        if rc or not required.issubset(record):
            raise RuntimeError(f'failed stop at {root}, exit {rc}, {record}')


def formation(args, work, base, *, host='127.0.0.1', observer=None, restart=False):
    work.mkdir()
    endpoints = [f'{host}:{base + i}' for i in range(3)]
    server = args.server_tree / args.binary
    metadata = args.binary == 'efsd-meta'
    options = ['--discovery-port', '0']
    if metadata:
        options.append('--metadata-only')
    for port in range(base, base + 3):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))

    processes = []
    try:
        for i, endpoint in enumerate(endpoints):
            root = (work.parent if restart else work) / f'n{i + 1}'
            if not restart:
                root.mkdir()
            with (work / f'n{i + 1}.log').open('x') as log:
                if i == 0 and not restart:
                    subprocess.run([server, '--init-cluster', endpoint, root, *options],
                                   stdout=log, stderr=subprocess.STDOUT, timeout=60, check=True)
                argv = [endpoint] if i == 0 else ['--join', endpoints[0], '--listen', endpoint]
                print(time.time_ns(), 'starting', endpoint, file=log, flush=True)
                processes.append(subprocess.Popen([server, *argv, root, *options],
                                                  stdout=log, stderr=subprocess.STDOUT))
            wait_for(processes, endpoint, lambda: listening(base + i, host))
        if observer:
            nodes = observer(base, restart)
        else:
            nodes = wait_for(processes, 'leaders and voters',
                             lambda: ready(args.server_tree / 'efs-mgmt', endpoints, work))
        if args.heartbeat:
            # The full server emits one gc-health record every 15 seconds.
            for order in (1, 2, 3):
                log = work / f'n{order}.log'
                def health():
                    lines = [line for line in log.read_text().splitlines() if ' gc-health: ' in line]
                    return lines[-1] if lines else None
                print('heartbeat', order, wait_for(processes, 'heartbeat', health), flush=True)
    finally:
        print(time.time_ns(), 'stopping', work, flush=True)
        stop(processes, work.parent if restart else work, metadata)

    store_dir = work.parent if restart else work
    stores = [store_dir / f'n{i}/mdraft/kv' for i in (1, 2, 3)]
    with (work / 'read.log').open('x') as log:
        result = subprocess.run([args.reader, *stores], stdout=subprocess.PIPE, stderr=log,
                                text=True, check=True, timeout=90)
        print(result.stdout, file=log)
    masks = [int(n) for n in result.stdout.split()]
    if len(masks) != 3 or any(m not in range(4) for m in masks):
        raise ValueError(result.stdout)
    return nodes, masks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-tree', required=True, type=Path)
    parser.add_argument('--binary', choices=['efsd', 'efsd-meta'], required=True)
    parser.add_argument('--reader', required=True, type=Path)
    parser.add_argument('--base', type=int, default=24200)
    parser.add_argument('--trials', type=int, default=20)
    parser.add_argument('--heartbeat', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.trials <= 20 or not 24200 <= args.base <= 24260 - 3 * args.trials:
        parser.error('use 1 to 20 trials fitting in ports 24200-24259')
    sys.dont_write_bytecode = True
    args.server_tree = args.server_tree.resolve(strict=True)
    args.reader = args.reader.resolve(strict=True)
    sys.path.insert(0, str(args.server_tree / 'tests'))
    from store_root import store_root
    root = Path(store_root())
    if not re.fullmatch(r'/data1/\d\d/.+', str(root)):
        parser.error('EFS_STORE_ROOT must be inside the assigned numbered data slot')
    if os.geteuid() == 0 or any(k.startswith('EFS_FAULT_') for k in os.environ):
        parser.error('requires the normal login user and no test-hook settings')
    work = root / f'formation-{args.binary}'
    work.mkdir()
    print('kept', work, flush=True)
    with (work / 'build.sha256').open('x') as builds:
        for path in (args.server_tree / args.binary, args.server_tree / 'efs-mgmt', args.reader):
            print(hashlib.sha256(path.read_bytes()).hexdigest(), path, file=builds)
    os.environ.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1', TMPDIR=str(work))

    def interrupted(signum, frame):
        raise InterruptedError(f'signal {signum}')
    signal.signal(signal.SIGTERM, interrupted)
    missing, complete = [0, 0, 0], 0
    with (work / 'members.tsv').open('x') as rows:
        print('trial\tstart_order\tnode_id\tgroup0\tgroup2\tpath', file=rows)
        for n in range(args.trials):
            trial = work / f'trial-{n + 1:02d}'
            nodes, masks = formation(args, trial, args.base + n * 3)
            for i, (node, mask) in enumerate(zip(nodes, masks)):
                complete += mask == 3
                missing[i] += not (mask & 2)
                print(n + 1, i + 1, node, mask & 1, mask >> 1, trial / f'n{i + 1}',
                      sep='\t', file=rows, flush=True)
            print(n + 1, 'masks (g0=1, g2=2)', masks, flush=True)
    with (work / 'summary.md').open('x') as report:
        for line in ('| Build | Formations | Members with both | Missing group 2 | First / second / third |',
                     '|---|---:|---:|---:|---|',
                     f'| {args.binary} | {args.trials} | {complete} | {sum(missing)} | '
                     f'{missing[0]} / {missing[1]} / {missing[2]} |'):
            print(line, file=report)
            print(line)
    if complete != 3 * args.trials:
        raise SystemExit('FAIL missing membership, see members.tsv')
    print('PASS both memberships on every stopped member')


if __name__ == '__main__':
    main()
