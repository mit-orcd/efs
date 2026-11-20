import importlib.util
from pathlib import Path
import unittest
spec = importlib.util.spec_from_file_location('retry_tracker', Path(__file__).resolve().parents[1] / 'scripts/soak/retry_tracker.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class RetryTrackerTest(unittest.TestCase):
    def test_success_clears_retry_and_later_slot_reuse_is_new(self):
        t = m.RetryTracker()
        self.assertEqual(t.complete(0, 10, 2, 'attributes', 'ENODATA'), (False, False, True))
        self.assertEqual(t.complete(0, 10, 2, 'attributes'), (True, False, False))
        self.assertEqual(t.complete(0, 110, 2, 'namespace'), (False, False, False))

    def test_repeated_failure_gets_only_one_retry(self):
        t = m.RetryTracker()
        t.complete(0, 10, 2, 'attributes', 'ENODATA')
        self.assertEqual(t.complete(0, 10, 2, 'attributes', 'ENODATA'), (True, True, False))

    def test_different_failure_on_retry_does_not_loop(self):
        t = m.RetryTracker(); t.complete(0, 10, 2, 'attributes', 'ENODATA')
        self.assertEqual(t.complete(0, 10, 2, 'attributes', 'EIO'), (True, False, False))

    def test_workers_are_independent(self):
        t = m.RetryTracker(); t.complete(0, 10, 2, 'attributes', 'ENODATA')
        self.assertEqual(t.complete(1, 10, 2, 'attributes'), (False, False, False))
        self.assertEqual(t.complete(0, 10, 2, 'attributes'), (True, False, False))

if __name__ == '__main__': unittest.main()
