#!/usr/bin/env python3
"""scripts/soak.py --transport (D63): tcp stays the default, rdma needs a device and an address, and an rdma run proves its
transport from every member's and mount's own start line. No cluster is started: the refusals, the member environment and the
proof are exercised against stand-ins."""
import argparse
import contextlib
import importlib.util
import io
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

if __name__ == '__main__' and os.environ.get('EFS_TRANSPORT') == 'rdma':
    print('test_soak_transport: NOTRUN (rdma asked; it tests soak.py --transport on stand-ins, no cluster)')
    raise SystemExit(0)
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('soak', ROOT / 'scripts/soak.py')
soak = importlib.util.module_from_spec(spec)
spec.loader.exec_module(soak)
LINE = '2026-11-25T18:21:32.668Z efsd: transport rdma: rdma on mlx5_0 (TCP carries setup)'  # as in a member log


class Transport(unittest.TestCase):
    def main(self, *args):
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            try:
                return soak.main(['--work', '/nonexistent/w', '--out', '/nonexistent/o', '--source', 'abc', *args])
            except SystemExit as e:
                return e.code

    def test_refusals(self):
        self.assertEqual(self.main('--transport', 'rdma'), 2)
        self.assertEqual(self.main('--transport', 'rdma', '--rdma-dev', 'mlx5_0'), 2)
        self.assertEqual(self.main('--rdma-dev', 'mlx5_0', '--rdma-ip', '10.0.0.1'), 2)  # tcp with rdma options

    def test_private_port_ranges(self):
        with mock.patch.object(soak, 'fuse_ok', return_value=False):
            for base in (18600, 18693, 19000, 19993):
                self.assertEqual(self.main('--port-base', str(base)), 77)
            for base in (17432, 18599, 18694, 18999, 19994):
                self.assertEqual(self.main('--port-base', str(base)), 2)

    def soak_with(self, transport, logs, mounts=()):
        s = object.__new__(soak.Soak)
        s.a = argparse.Namespace(transport=transport, rdma_dev='mlx5_0', rdma_ip='10.0.0.1')
        s.out = Path(tempfile.mkdtemp())
        s.mu = threading.RLock()
        s.work = s.out
        s.c = mock.Mock(last_run=lambda i: logs[i])
        return s

    def test_every_member_must_show_the_line(self):
        s = self.soak_with('rdma', {1: LINE, 2: '2026-11-25T18:21:32.668Z efsd: transport tcp (EFS_TRANSPORT=tcp)', 3: LINE})
        s.prove_transport(nodes=[1, 3])
        self.assertEqual((s.out / 'transport.txt').read_text(), f'node 1: {LINE}\nnode 3: {LINE}\n')
        with self.assertRaises(AssertionError) as e:
            s.prove_transport(nodes=[1, 2, 3])  # one member on tcp is enough to fail
        self.assertIn('node 2', str(e.exception))
        self.assertIn('node 2: MISSING', (s.out / 'transport.txt').read_text())
        wrong_dev = self.soak_with('rdma', {1: LINE.replace('mlx5_0', 'mlx5_1')})
        with self.assertRaises(AssertionError):
            wrong_dev.prove_transport(nodes=[1])
        mount = mock.Mock(logp=Path(s.out / 'mnt.log'))
        mount.path = Path('mnt-0')
        mount.logp.write_text('efs-fuse: transport rdma: rdma on mlx5_0 (TCP carries setup)\n')
        s.prove_transport(mounts=[mount])

    def test_tcp_proves_nothing_and_writes_nothing(self):
        s = self.soak_with('tcp', {1: 'efsd: transport tcp'})
        s.prove_transport(nodes=[1])
        self.assertFalse((s.out / 'transport.txt').exists())

    def test_member_environment(self):
        seen = {}

        def cluster(work, name, ids, env, *a):
            self.assertEqual(ids, [], 'reserve only the configured soak ports')
            seen.update(env)
            raise RuntimeError('stop')
        for transport, want in (('tcp', {'EFS_TRANSPORT': 'tcp'}), ('rdma', {'EFS_TRANSPORT': 'rdma', 'EFS_RDMA_DEV': 'mlx5_0'})):
            seen.clear()
            s = self.soak_with(transport, {})
            with mock.patch.dict(os.environ, {'EFS_TRANSPORT': 'rdma', 'EFS_RDMA_DEV': 'stale'}), mock.patch.object(soak, 'Cluster', cluster):
                with self.assertRaises(RuntimeError):
                    s.run()
            self.assertEqual({k: v for k, v in seen.items() if k.startswith('EFS_')}, want)  # inherited EFS_* never leak in


if __name__ == '__main__':
    unittest.main()
