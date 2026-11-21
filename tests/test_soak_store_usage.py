"""A disappearing reclaim temporary file must not bypass store guards."""
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location('store_usage', Path(__file__).resolve().parents[1] / 'scripts/soak/store_usage.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class StoreUsageTest(unittest.TestCase):
    def test_partial_walk_is_discarded(self):
        runner = Mock(side_effect=[subprocess.CompletedProcess([], 1, '1 store', 'temporary file vanished'), subprocess.CompletedProcess([], 0, '7340032 store', '')])
        self.assertEqual(module.store_bytes('store', runner), 7 * 1024**3)
        self.assertEqual(runner.call_count, 2)

    def test_persistent_failure_refuses_partial_total(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 1, '1 store', 'permission denied'))
        with self.assertRaises(RuntimeError): module.store_bytes('store', runner)
        self.assertEqual(runner.call_count, 2)

    def test_timeout_remains_failure(self):
        runner = Mock(side_effect=subprocess.TimeoutExpired('du', 10))
        with self.assertRaises(subprocess.TimeoutExpired): module.store_bytes('store', runner)

    def test_malformed_success_refused(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, '', ''))
        with self.assertRaises(RuntimeError): module.store_bytes('store', runner)

if __name__ == '__main__': unittest.main()
