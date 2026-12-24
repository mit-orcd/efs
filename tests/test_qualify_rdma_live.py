#!/usr/bin/env python3
"""Live qualification gates select RDMA from the cluster description (Task BS).

Hardware-free: the driver's gate is run against a fake runner. The RDMA runs on
a real HCA are NOTRUN here; see docs/status/2026-10/rdma-qualification-driver-20261031.md.
"""
import importlib.util
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('qualify', root / 'scripts/qualify.py')
Q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(Q)


class G:
    def __init__(self, device_rc=0):
        self.cmds, self.fixture, self.commands, self.device_rc = [], {}, [{}], device_rc

    def run(self, label, host, cmd, deadline=None):
        self.cmds.append((label, cmd))
        return (self.device_rc if label == 'rdma-device' else 0), 'ok'


def run(build, cluster, device_rc=0):
    q = SimpleNamespace(cluster=cluster, fixture=dict(Q.DEFAULT_FIXTURE),
                        private=dict(host='h', root='/r', port_base=18700),
                        source=lambda host: '/src', runid='x')
    g = G(device_rc)
    g.gate = SimpleNamespace(name='t')
    live_dir = Q.live_dir
    Q.live_dir = lambda q, g: '/w'
    try:
        verdict = Q.live_gate(build, rdma=True)(q, g)
    finally:
        Q.live_dir = live_dir
    return verdict, g


for build in (Q.b_append, Q.b_k269, Q.b_k14, Q.b_gc, Q.b_ao):
    (verdict, _), g = run(build, dict(transport='tcp'))
    text = ' '.join(c for _, c in g.cmds)
    assert verdict == Q.PASS and g.fixture['transport'] == 'tcp', build
    assert 'rdma' not in text.lower() and 'rdma_dev' not in g.fixture, (build, text)
    (verdict, _), g = run(build, dict(transport='rdma', rdma_dev='mlx5_0'))
    text = ' '.join(c for _, c in g.cmds)
    assert verdict == Q.PASS and g.fixture['transport'] == 'rdma' and g.fixture['rdma_dev'] == 'mlx5_0', build
    assert 'export EFS_RDMA_DEV=mlx5_0 &&' in text and ('rdma' in text.replace('EFS_RDMA_DEV', '')), (build, text)
    # no device named / device absent is NOTRUN, never a silent TCP run
    assert run(build, dict(transport='rdma'))[0][0] == Q.NOTRUN
    assert run(build, dict(transport='rdma', rdma_dev='mlx5_0'), device_rc=1)[0][0] == Q.NOTRUN

# harnesses that do not take a transport stay TCP and are labelled so, even on an RDMA cluster
q = SimpleNamespace(cluster=dict(transport='rdma', rdma_dev='mlx5_0'), fixture=dict(Q.DEFAULT_FIXTURE),
                    private=dict(host='h', root='/r', port_base=18700), source=lambda h: '/src', runid='x')
g = G(); g.gate = SimpleNamespace(name='t')
Q.live_dir, saved = (lambda q, g: '/w'), Q.live_dir
try:
    assert Q.live_gate(Q.b_k13)(q, g)[0] == Q.PASS
finally:
    Q.live_dir = saved
assert g.fixture['transport'] == 'tcp' and 'EFS_RDMA_DEV' not in ' '.join(c for _, c in g.cmds)

table = {x.name: x for x in Q.gates(Q.default_plugins({}, []))}
assert 'ao-readdir' in table
# the gate table hands the cluster's transport to K269, not only the builder
q = SimpleNamespace(cluster=dict(transport='rdma', rdma_dev='mlx5_0'), fixture=dict(Q.DEFAULT_FIXTURE),
                    private=dict(host='h', root='/r', port_base=18700), source=lambda h: '/src', runid='x')
g = G(); g.gate = SimpleNamespace(name='t')
Q.live_dir, saved = (lambda q, g: '/w'), Q.live_dir
try:
    assert table['k269-getattr-reuse'].fn(q, g)[0] == Q.PASS
finally:
    Q.live_dir = saved
assert g.fixture['transport'] == 'rdma' and 'EFS_TRANSPORT=rdma' in ' '.join(c for _, c in g.cmds), g.cmds

# K31: with every member on the mounts' host the write is proven on port_rcv_data, and port_xmit_data is NOTRUN by name
mounts = [dict(host='h', path='/a'), dict(host='h', path='/b')]
for member_hosts, one in ((('h', 'h', 'h'), True), (('h', 'i', 'h'), False)):
    q = SimpleNamespace(cluster=dict(transport='rdma', rdma_dev='mlx5_0', nodes=[dict(host=x) for x in member_hosts]),
                        mount=lambda i: mounts[i], source=lambda h: '/src')
    g = G()
    verdict, reason = Q.g_k31_rdma_mount(q, g)
    assert verdict == Q.PASS and ('--one-host' in g.cmds[0][1]) == one, (member_hosts, g.cmds)
    assert ('port_xmit_data check NOTRUN' in reason) == one, reason
# K31 one-host counter, figures measured on node9901 (port_rcv_data over the transfer, over an equal idle time)
spec = importlib.util.spec_from_file_location('k31', root / 'tests/k31_rdma_mount_cell.py')
K = importlib.util.module_from_spec(spec)
spec.loader.exec_module(K)
for moved, idle, want in (
        (112713840, 14249, 'PASS'), (71857076, 292976, 'PASS'),                      # RDMA mounts: write, read
        (7531028, 22623, 'FAIL'), (1160492, 239939, 'FAIL'), (7357612, 11163, 'FAIL'),  # TCP mounts, RDMA members
        (451189252, 81037242, 'NOTRUN')):                                            # seven more transfers on the port
    assert K.judge(moved, idle) == want, (moved, idle, want)

# a PASS record carries what FAIL and NOTRUN carry: bytes, the scaled idle sample and the seconds, for write and read
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / 'd').mkdir()
    size, samples = K.ONE_HOST_SIZE, []
    for _ in ('write', 'read'):
        samples += [{'1': 0}, {'1': 1000}, {'1': 1000 + size}]  # idle start, idle end, transfer end
    K.measure_port_data, K.time.sleep = lambda *a: samples.pop(0), lambda s: None
    seen = K.one_host_transfer(None, tmp, tmp, 'd')
assert set(seen) == {'write', 'read'} and not samples, (seen, samples)
for v in seen.values():
    assert set(v) == {'bytes', 'idle_bytes', 'seconds'} and v['bytes'] == size, v
    assert abs(v['idle_bytes'] - 1000 * v['seconds'] / K.IDLE_SECONDS) <= 4, v  # scaled to the transfer's time

for script in ('scripts/evidence/k14/k14_atomic_cluster.sh',):
    assert subprocess.run(['bash', '-n', str(root / script)]).returncode == 0, script
print('PASS test_qualify_rdma_live (RDMA gates run in part 5 on an RDMA host)')
