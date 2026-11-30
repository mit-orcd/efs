#!/usr/bin/env python3
"""gate_ports.py TEST [ARGS]: run a cluster test or harness with its daemons on 18900 to 18999 only (EFS_EVIDENCE_PORTS=LOW-HIGH: another range).
EFS_EVIDENCE_REUSE=1: a port that only has TIME_WAIT connections is free too (efsd binds with SO_REUSEADDR), for a
narrow range used by back-to-back runs."""
import itertools, os, runpy, socket, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons  # noqa: E402

LOW, HIGH = map(int, os.environ.get('EFS_EVIDENCE_PORTS', '18900-18999').split('-'))
PORTS = itertools.count(LOW)


def free_port(host=k33_daemons.HOST, udp=False):
    for port in PORTS:
        assert port <= HIGH, f'no free port left in {LOW}..{HIGH}'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            if os.environ.get('EFS_EVIDENCE_REUSE'):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port


k33_daemons.free_port = free_port
sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).resolve().parent))
runpy.run_path(sys.argv[0], run_name='__main__')
