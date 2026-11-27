#!/usr/bin/env python3
"""`in_range.py BASE tests/test_x.py [args]`: run an unchanged daemon test with its member ports taken
from BASE upwards (a shared host with an agreed private port range) instead of the OS's free ports."""
import itertools, os, runpy, sys
sys.path.insert(0, os.path.abspath('tests'))
import k33_daemons  # noqa: E402

ports = itertools.count(int(sys.argv[1]))
k33_daemons.free_port = lambda: next(ports)
k33_daemons.free_ports = lambda n: [next(ports) for _ in range(n)]
sys.argv = sys.argv[2:]
sys.path.insert(0, os.path.abspath('scripts'))
runpy.run_path(sys.argv[0], run_name='__main__')
