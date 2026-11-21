#!/usr/bin/env python3
import fcntl
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('gate', Path(__file__).resolve().parents[1] / 'scripts/soak/closure_gate.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class ClosureGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.manifest = dict(source='a' * 40, remote_root='/data1/efs/evidence/mac-continuous-test', mode='continuous', end=None)
        (self.root / 'run.json').write_text(json.dumps(self.manifest))
        self.calls = []

    def remote(self, host, root):
        self.calls.append((host, root))

    def receipt(self, **changes):
        value = dict(self.manifest, leases_revoked={'efs1': True, 'efs2': False}, safe_after=200)
        value.update(changes)
        (self.root / 'monitor-complete.json').write_text(json.dumps(value))

    def test_wait_expiry_and_repeat(self):
        self.assertEqual(gate.step(self.root, self.remote, 100)['state'], 'WAIT_MONITOR')
        self.assertTrue((self.root / 'monitor.stop').exists())
        self.receipt()
        self.assertEqual(gate.step(self.root, self.remote, 199)['state'], 'WAIT_EXPIRY')
        for _ in range(2):
            result = gate.step(self.root, self.remote, 200)
            self.assertEqual(result['state'], 'READY')
            self.assertFalse(result['fixture_closed'])

    def test_receipt_before_monitor_exit(self):
        self.receipt()
        with (self.root / 'monitor.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(gate.step(self.root, self.remote, 201)['state'], 'WAIT_MONITOR')
        self.assertEqual(gate.step(self.root, self.remote, 201)['state'], 'READY')

    def test_remote_failure_never_ready(self):
        self.receipt()
        def failed(host, root):
            if host == 'efs2':
                raise TimeoutError()
        self.assertEqual(gate.step(self.root, failed, 201)['state'], 'WAIT_DRAIN_REQUEST')

    def test_bad_receipts_refused(self):
        for changes in ({'source': 'b'*40}, {'remote_root': '/other'},
                        {'safe_after': float('nan')}, {'safe_after': True},
                        {'leases_revoked': {'efs1': 1, 'efs2': True}}):
            self.receipt(**changes)
            with self.assertRaises(ValueError):
                gate.step(self.root, self.remote, 201)

    def test_invalid_identity_before_remote_action(self):
        self.manifest['remote_root'] += '; touch /tmp/foreign'
        (self.root / 'run.json').write_text(json.dumps(self.manifest))
        with self.assertRaises(ValueError):
            gate.step(self.root, self.remote, 201)
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
