#!/usr/bin/env python3
"""Run a k33 script with daemon ports from a private range of 100: 18700-18799 (K184 on intel1), or from EFS_PORT_BASE.
usage (from the tree under test): run.py SCRIPT [ARGS...]"""
import os, runpy, socket, sys
sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k


BASE = int(os.environ.get('EFS_PORT_BASE', 18700))


def free_ports(n):
    out = []
    for p in range(BASE, BASE + 100):
        with socket.socket() as s:
            try: s.bind(('127.0.0.1', p))
            except OSError: continue
        out.append(p)
        if len(out) == n: return out
    raise AssertionError(f'no free port in {BASE}-{BASE + 99}')


k.free_ports = free_ports
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
