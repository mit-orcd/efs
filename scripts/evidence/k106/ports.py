#!/usr/bin/env python3
"""Run a tests/k33_daemons.py live test with its daemon ports taken from K106_PORTS (default 18800-18899).

K106_LEADERS=N makes the test's place_leaders put both groups on logical node N instead of the node it asked for
(an investigation variant: the stopped member then leads no group, so only data waits sit on it).

Usage: ports.py tests/test_xxx.py [args]"""
import os, runpy, socket, sys
from pathlib import Path

test = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(test.parent))
import k33_daemons as k  # noqa: E402

lo, hi = map(int, os.environ.get('K106_PORTS', '18800-18899').split('-'))
ports = iter(range(lo, hi + 1))


def free_port(host=k.HOST, udp=False):
    for p in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, p))
            except OSError:
                continue
            return p
    raise SystemExit(f'no free port left in {lo}-{hi}')


k.free_port = free_port
if leaders := os.environ.get('K106_LEADERS'):
    place = k.place_leaders
    k.place_leaders = lambda c, target, **kw: place(c, int(leaders), **kw)
sys.argv = sys.argv[1:]
runpy.run_path(str(test), run_name='__main__')
