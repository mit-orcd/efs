#!/usr/bin/env python3
"""Run a k33 script with daemon ports from 18700-18799 (the K184 private range on intel1).
usage (from the tree under test): run.py SCRIPT [ARGS...]"""
import os, runpy, socket, sys
sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k


def free_ports(n):
    out = []
    for p in range(18700, 18800):
        with socket.socket() as s:
            try: s.bind(('127.0.0.1', p))
            except OSError: continue
        out.append(p)
        if len(out) == n: return out
    raise AssertionError('no free port in 18700-18799')


k.free_ports = free_ports
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
