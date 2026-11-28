#!/usr/bin/env python3
"""Assigned own-run ports never escape the block, including exhaustion."""
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import k33_daemons as kd

ROOT = Path(__file__).resolve().parents[1]


class AssignedPorts(unittest.TestCase):
    def test_allocate_and_exhaust_without_fallback(self):
        with patch.dict(os.environ, EFS_TEST_PORT_RANGE='18600-18602'):
            ports = kd.free_ports(3)
            self.assertEqual(ports, [18600, 18601, 18602])
            held = []
            try:
                for port in ports:
                    sock = socket.socket()
                    sock.bind(('127.0.0.1', port))
                    held.append(sock)
                with self.assertRaisesRegex(RuntimeError, 'exhausted'):
                    kd.free_port()
            finally:
                for sock in held:
                    sock.close()
            self.assertEqual(kd.free_ports(3), ports)

    def test_invalid_ranges_fail_closed(self):
        for spec in ('', '0-0', '17000-17001', '16999-18000', '18601-18600', 'a-b'):
            with self.subTest(spec=spec), patch.dict(os.environ, EFS_TEST_PORT_RANGE=spec):
                with self.assertRaises(ValueError):
                    kd.free_ports(1)
        with patch.dict(os.environ, EFS_TEST_PORT_RANGE='18600-18601'):
            with self.assertRaises(ValueError):
                kd.free_ports(3)

    def test_batch_explicit_bases_and_dynamic_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            commands = root / 'ports.cmds'
            commands.write_text('ports\t1\tprintf "%s\\n" 19500 19520 19560 19580 19600 "$EFS_TEST_PORT_RANGE"\n')
            env = dict(os.environ, TMPDIR=tmp, EFS_OWN_PORT_BASE='18600', RDMA_DEV='rxe0', RDMA_IP='127.0.0.1')
            p = subprocess.run(['bash', str(ROOT / 'scripts/evidence/x6/run_cmds.sh'),
                                str(ROOT), str(ROOT), str(root / 'out'), 'ports', 'rdma', str(commands)],
                               env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            log = (root / 'out/ports/ports-1.log').read_text()
            self.assertEqual(log.splitlines()[:6],
                             ['18600', '18620', '18660', '18680', '18600', '18600-18699'])
            # Mapping must be simultaneous even if the new block overlaps
            # the command files' old literals.
            p = subprocess.run(['bash', str(ROOT / 'scripts/evidence/x6/run_cmds.sh'),
                                str(ROOT), str(ROOT), str(root / 'overlap'), 'ports', 'rdma', str(commands)],
                               env=dict(env, EFS_OWN_PORT_BASE='19520'), capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            log = (root / 'overlap/ports/ports-1.log').read_text()
            self.assertEqual(log.splitlines()[:6],
                             ['19520', '19540', '19580', '19600', '19520', '19520-19619'])
            for base in ('17000', '65500', 'garbage'):
                p = subprocess.run(['bash', str(ROOT / 'scripts/evidence/x6/run_cmds.sh'),
                                    str(ROOT), str(ROOT), str(root / 'invalid'), 'ports', 'rdma', str(commands)],
                                   env=dict(env, EFS_OWN_PORT_BASE=base), capture_output=True, text=True)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertFalse((root / 'invalid').exists())

    def test_restricted_tcp_refused_before_any_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            commands = root / 'tcp.cmds'
            marker = root / 'started'
            commands.write_text('k13-port\t1\ttouch ' + str(marker) + '; echo 19540\n')
            clean = {k: v for k, v in os.environ.items()
                     if k not in ('EFS_OWN_PORT_BASE', 'EFS_TEST_PORT_RANGE')}
            for key, value in [('EFS_OWN_PORT_BASE', '18600'), ('EFS_TEST_PORT_RANGE', '18600-18699'),
                               ('EFS_OWN_PORT_BASE', ''), ('EFS_TEST_PORT_RANGE', '')]:
                with self.subTest(key=key, value=value):
                    p = subprocess.run(['bash', str(ROOT / 'scripts/evidence/x6/run_cmds.sh'),
                                        str(ROOT), str(ROOT), str(root / 'out'), 'ports', 'tcp', str(commands)],
                                       env=dict(clean, TMPDIR=tmp, **{key: value}), capture_output=True, text=True)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                    self.assertIn('TCP mapping is not supported', p.stderr)
                    self.assertFalse(marker.exists())
                    self.assertFalse((root / 'out').exists())


if __name__ == '__main__':
    unittest.main()
