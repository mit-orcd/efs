"""Run a k33 script with daemon ports taken from 18900-18999 (the nuc rule). usage: ports.py SCRIPT"""
import os, runpy, socket, sys
sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k


def free_ports(n):
    out = []
    for p in range(18900, 19000):
        with socket.socket() as s:
            try: s.bind(('127.0.0.1', p))
            except OSError: continue
        out.append(p)
        if len(out) == n: return out
    raise AssertionError('no free port in 18900-18999')


k.free_ports = free_ports
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
