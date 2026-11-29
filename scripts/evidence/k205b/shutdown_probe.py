#!/usr/bin/env python3
"""python3 shutdown_probe.py <built tree> [runs]: build shutdown_probe.c against the tree's libefs.a and run its
three modes against one private efsd (a fresh one per run). K205B_PORTS=<first>-<last> bounds the listener.
Linux with RDMA (EFS_TRANSPORT=rdma, EFS_RDMA_DEV)."""
import os, socket, subprocess, sys, tempfile
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
runs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402

if os.environ.get('K205B_PORTS'):
    first, last = (int(x) for x in os.environ['K205B_PORTS'].split('-'))
    pool = iter(range(first, last + 1))

    def free_port(host=k33_daemons.HOST, udp=False):
        for port in pool:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((host, port))
                except OSError:
                    continue
            return port
        raise AssertionError('K205B_PORTS exhausted')

    k33_daemons.free_port = free_port

with tempfile.TemporaryDirectory(prefix='efs-k205b-probe-', dir=os.environ.get('TMPDIR')) as d:
    exe = Path(d) / 'probe'
    subprocess.run(['cc', '-std=gnu11', '-O2', '-D_GNU_SOURCE', '-I' + str(tree / 'include'),
                    str(Path(__file__).resolve().parent / 'shutdown_probe.c'), str(tree / 'libefs.a'),
                    '-o', str(exe), '-lpthread', '-lm', '-ldl', '-libverbs'], check=True)
    n = 0
    for r in range(runs):
        for mode in ('none', 'during', 'before'):
            n += 1
            c = k33_daemons.Cluster(Path(d), f's{n}', [1], dict(os.environ))
            try:
                c.start(1)
                c.wait_members([1], 1, timeout=60)
                p = subprocess.run([str(exe), str(c.ports[1]), str(c.procs[1].pid), mode],
                                   capture_output=True, text=True, timeout=60)
                said = [x for x in p.stdout.splitlines() if x.startswith('probe ')]
                print(f'run {r + 1} rc={p.returncode}', said[0] if said else (p.stdout + p.stderr)[-800:], flush=True)
            finally:
                if c.procs.get(1):
                    c.procs[1].send_signal(18)  # SIGCONT, if the probe died with the member stopped
                c.stop_all()
