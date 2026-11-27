#!/usr/bin/env python3
"""gate_ports.py TEST [ARGS]: run a cluster test or harness with its daemons on 18900 to 18999 only."""
import itertools, runpy, socket, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons  # noqa: E402

PORTS = itertools.count(18900)


def free_port(host=k33_daemons.HOST, udp=False):
    for port in PORTS:
        assert port <= 18999, 'no free port left in 18900..18999'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port


k33_daemons.free_port = free_port
sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).resolve().parent))
runpy.run_path(sys.argv[0], run_name='__main__')
