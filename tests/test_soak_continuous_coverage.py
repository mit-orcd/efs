"""Coverage ring retains cumulative failures and refuses ambiguous restart."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/soak'))
from continuous_coverage import CoverageStop, INTERVAL, SLOTS, run_suite, save, step


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = dict(source='a' * 40, start=100)
        save(self.root / 'lease.json', dict(allow_write=True, valid_until=10**12))
        self.calls = 0

    def runner(self, cmd):
        self.calls += 1
        Path(cmd[-1]).write_text('# select\tok\n# select\tbad\n'
            'test\tresult\tdetail\nok\tPASS\t\nbad\tFAIL\tassertion\n# complete\n')
        self.assertEqual(cmd[-6:-2], ['--suite', 'all', '--jobs', '1'])
        return 1

    def test_ring_denominators_and_restart(self):
        for i in range(SLOTS + 5):
            state = step(self.root, self.manifest, 100 + i * INTERVAL, self.runner)
        self.assertEqual(state['totals'], {'PASS': SLOTS + 5, 'FAIL': SLOTS + 5})
        self.assertEqual(state['failures']['bad']['count'], SLOTS + 5)
        self.assertEqual(len(list(self.root.glob('coverage-??.json'))), SLOTS)
        self.assertFalse(list(self.root.glob('*.tsv*')))
        step(self.root, self.manifest, 100 + (SLOTS + 4) * INTERVAL, self.runner)
        self.assertEqual(self.calls, SLOTS + 5)
        self.assertEqual(state['last_receipt']['cases'], {'ok': 'PASS', 'bad': 'FAIL'})

    def test_safety_missed_rounds_and_drain(self):
        (self.root / 'lease.json').unlink()
        state = step(self.root, self.manifest, 100 + 4 * INTERVAL, self.runner)
        self.assertEqual(state['missed_rounds'], 4)
        self.assertEqual(state['safety_notrun'], 1)
        self.assertEqual(state['rounds'], 0)
        (self.root / 'drain.request').touch()
        self.assertEqual(step(self.root, self.manifest, 100 + 5 * INTERVAL,
                              self.runner)['state'], 'DRAINED')
        self.assertEqual(self.calls, 0)

    def test_timeout_halts_and_interrupted_does_not_relaunch(self):
        state = step(self.root, self.manifest, 100, lambda cmd: None)
        self.assertEqual(state['state'], 'HALTED_TIMEOUT')
        step(self.root, self.manifest, 100 + INTERVAL, self.runner)
        self.assertEqual(self.calls, 0)
        state['state'] = 'RUNNING'
        save(self.root / 'coverage-state.json', state)
        state = step(self.root, self.manifest, 100 + INTERVAL, self.runner)
        self.assertEqual(state['state'], 'HALTED_INTERRUPTED')
        self.assertEqual(self.calls, 0)

    def test_partial_results_and_revision_change_fail_closed(self):
        def partial(cmd):
            Path(cmd[-1]).write_text('# select\tok\ntest\tresult\tdetail\nok\tPASS\t\n')
            return 0
        state = step(self.root, self.manifest, 100, partial)
        self.assertEqual(state['state'], 'HALTED_HARNESS')
        self.assertFalse(state['totals'])
        with self.assertRaises(ValueError):
            step(self.root, dict(self.manifest, source='b' * 40), 100, self.runner)

    def test_real_timeout_reaps_child(self):
        self.assertIsNone(run_suite([sys.executable, '-c', 'import time; time.sleep(30)'], timeout=.05))

    def test_authorization_refuses_before_spawn(self):
        marker = self.root / 'must-not-exist'
        with self.assertRaises(CoverageStop):
            run_suite([sys.executable, '-c',
                       'from pathlib import Path; Path(%r).touch()' % str(marker)],
                      allow_continue=lambda: False)
        self.assertFalse(marker.exists())

    def test_authorization_revocation_and_exception_reap_child(self):
        for throws in (False, True):
            with self.subTest(throws=throws):
                marker = self.root / ('pid-%s' % throws)
                child = ('import os,time; from pathlib import Path; '
                         'p=Path(%r);p.with_suffix(".tmp").write_text(str(os.getpid())); '
                         'p.with_suffix(".tmp").replace(p);time.sleep(30)' % str(marker))
                def allowed():
                    if marker.exists():
                        if throws:
                            raise ValueError('unreadable lease')
                        return False
                    return True
                started = time.monotonic()
                with self.assertRaises(ValueError if throws else CoverageStop):
                    run_suite([sys.executable, '-c', child], timeout=3,
                              allow_continue=allowed)
                self.assertLess(time.monotonic()-started, 3)
                self.assertTrue(marker.exists())
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(marker.read_text()), 0)

    def test_authorized_wait_preserves_deadline_and_success(self):
        self.assertEqual(run_suite([sys.executable, '-c', 'pass'], timeout=3,
                                   allow_continue=lambda: True), 0)
        started = time.monotonic()
        self.assertIsNone(run_suite([sys.executable, '-c', 'import time; time.sleep(30)'],
                                    timeout=.05, allow_continue=lambda: True))
        self.assertLess(time.monotonic()-started, 2)

    def test_service_stop_reaps_active_suite(self):
        marker = self.root / 'child.pid'
        child = ('import os,time; from pathlib import Path; '
                 'p=Path(%r);p.with_suffix(".tmp").write_text(str(os.getpid())); '
                 'p.with_suffix(".tmp").replace(p); time.sleep(30)' % str(marker))
        code = ('import sys; sys.path.insert(0,%r); '
                'from continuous_coverage import run_suite; run_suite(%r)' %
                (sys.path[0], [sys.executable, '-c', child]))
        parent = subprocess.Popen([sys.executable, '-c', code], stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 3
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(marker.exists())
            pid = int(marker.read_text())
            parent.terminate()
            parent.wait(timeout=5)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
        finally:
            if parent.poll() is None:
                parent.terminate()
                parent.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
