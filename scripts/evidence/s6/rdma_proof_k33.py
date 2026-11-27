#!/usr/bin/env python3
"""rdma_proof_k33.py: tests/test_k33_payload.py (members and two mounts) as one repetition of the D63 per-member RDMA
proof check, run from the tree's root by scripts/evidence/x6/run_cmds.sh. TCP ports come from 18600 to 18699.
FORCE_TCP_NODE=N starts member N with EFS_TRANSPORT=tcp, FORCE_TCP_MOUNT=NAME the mounts of that name (mnt-b), to
see what refuses."""
import itertools, os, runpy, socket, sys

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


start = k.Cluster.start
forced = int(os.environ.get('FORCE_TCP_NODE') or 0)


def start_member(self, i, *args, **kw):
    if i == forced:
        kw['extra_env'] = {**(kw.get('extra_env') or {}), 'EFS_TRANSPORT': 'tcp'}
        print(f'[proof] member {i} forced to tcp', file=sys.stderr, flush=True)
    return start(self, i, *args, **kw)


mount, forced_mount = k.Mount.__init__, os.environ.get('FORCE_TCP_MOUNT')


def start_mount(self, c, node, name, env=None):
    if name == forced_mount:
        env = {**(env or c.env), 'EFS_TRANSPORT': 'tcp'}
        print(f'[proof] mount {name} forced to tcp', file=sys.stderr, flush=True)
    mount(self, c, node, name, env)


k.free_port, k.Cluster.start, k.Mount.__init__ = free_port, start_member, start_mount
runpy.run_path('tests/test_k33_payload.py', run_name='__main__')
