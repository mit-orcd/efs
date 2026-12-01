#!/usr/bin/env python3
"""Run rewrite_patch.py in a tree from before tests/k33_daemons.py read EFS_EVIDENCE_PORTS, its daemons on 19600 to
19699 only. Copy this file to the root of that built tree and rewrite_patch.py to its scripts/evidence/k225/, then:
python3 old_tree_ports.py. Build there: make EFS_GIT_ID=<commit> efsd efs-fuse efs-mgmt tests/faults/efsd"""
import errno, runpy, socket, sys
sys.path.insert(0, 'tests')
import k33_daemons as k
PORTS = iter(range(19600, 19700))


def free_port(host=k.HOST, udp=False):
    for port in PORTS:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError as e:
                if e.errno != errno.EADDRINUSE:
                    raise
                continue
            return port
    raise AssertionError('no free port in 19600..19699')


k.free_port = free_port
runpy.run_path('scripts/evidence/k225/rewrite_patch.py', run_name='__main__')
