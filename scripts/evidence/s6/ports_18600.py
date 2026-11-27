#!/usr/bin/env python3
"""ports_18600.py TEST: run a tests/k33_daemons.py test, from the tree's root, with its TCP ports taken from 18600 to
18699 (a shared host's private range) instead of ephemeral ones. The test file is run unchanged."""
import itertools, runpy, socket, sys

sys.path.insert(0, 'tests')
import k33_daemons as k  # noqa: E402

port = itertools.count(18600)


def free_port(host=k.HOST, udp=False):
    for p in port:
        if p > 18699:
            sys.exit('ports 18600 to 18699 used up')
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, p))
            except OSError:
                continue
        return p


k.free_port = free_port
runpy.run_path(sys.argv[1], run_name='__main__')
