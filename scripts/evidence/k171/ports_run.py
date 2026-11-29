#!/usr/bin/env python3
"""ports_run.py FIRST-LAST TEST [ARGS]: run a cluster test with its daemons on ports FIRST to LAST only."""
import itertools, runpy, socket, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons  # noqa: E402

first, last = map(int, sys.argv[1].split('-'))
PORTS = itertools.count(first)


def free_port(host=k33_daemons.HOST, udp=False):
    for port in PORTS:
        assert port <= last, f'no free port left in {first}..{last}'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port


k33_daemons.free_port = free_port
sys.argv = sys.argv[2:]
sys.path.insert(0, str(Path(sys.argv[0]).resolve().parent))
runpy.run_path(sys.argv[0], run_name='__main__')
