"""Allocated-store guards discard raced walks and refuse unknown measurements."""
import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location('store_usage', Path(__file__).resolve().parents[1] / 'scripts/soak/store_usage.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class StoreUsageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efs-store-usage-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'store'
        self.root.mkdir()

    def complete(self, kib=7340032, root=None, stderr=''):
        return subprocess.CompletedProcess([], 0, '%d\t%s\0' % (kib, root or self.root), stderr)

    def vanished(self, path=None, partial=1):
        return subprocess.CompletedProcess([], 1, '%d\t%s\0' % (partial, self.root),
            'du: cannot access %s: No such file or directory\n' % shlex.quote(str(path or self.root / 'retired')))

    def test_two_raced_walks_then_fresh_complete_total(self):
        runner = Mock(side_effect=[self.vanished(), self.vanished(), self.complete()])
        self.assertEqual(module.store_bytes(self.root, runner), 7 * 1024**3)
        self.assertEqual(runner.call_count, 3)  # The original two-walk rule fails this case.
        for args, kwargs in runner.call_args_list:
            self.assertEqual(args[0], ['du', '-sk', '--null', '--', str(self.root)])
            self.assertEqual(kwargs['env']['LC_ALL'], 'C')
            self.assertLessEqual(kwargs['timeout'], 10)

    def test_enumeration_then_unlink_race_never_admits_partial(self):
        """Actual ENOENT after enumeration; model GNU diagnostics, use real du for the complete count."""
        (self.root / 'kept').write_bytes(b'x' * 8192)
        calls = []
        def runner(args, **kwargs):
            calls.append(args)
            if len(calls) <= 2:
                victim = self.root / ('retired-%d' % len(calls))
                victim.write_bytes(b'y' * 4096)
                enumerated = list(self.root.iterdir())
                self.assertIn(victim, enumerated)
                victim.unlink()
                with self.assertRaises(FileNotFoundError):
                    victim.stat()
                return self.vanished(victim, partial=0)
            if sys.platform.startswith('linux'):
                # Exercise the real GNU --null output/parser after the two
                # controlled enumeration/unlink failures, without adaptation.
                return subprocess.run(args, **kwargs)
            # macOS's native du supplies the independent complete count; only
            # its delimiter is adapted. This is not GNU-du integration proof.
            result = subprocess.run(['du', '-sk', str(self.root)], capture_output=True, text=True, check=True)
            return subprocess.CompletedProcess(args, 0, result.stdout.rstrip('\n') + '\0', '')
        measured = module.store_bytes(self.root, runner)
        actual = subprocess.check_output(['du', '-sk', str(self.root)], text=True)
        self.assertEqual(measured, int(actual.split()[0]) * 1024)
        self.assertGreater(measured, 0)
        self.assertEqual(len(calls), 3)

    def test_persistent_vanishing_is_bounded_and_refuses_partial(self):
        runner = Mock(return_value=self.vanished())
        with self.assertRaisesRegex(RuntimeError, 'four fresh walks'):
            module.store_bytes(self.root, runner)
        self.assertEqual(runner.call_count, 4)

    def test_unknown_mixed_permission_and_io_errors_are_not_retried(self):
        for error in ['permission denied', 'du: unexpected error',
                      self.vanished().stderr + "du: cannot read directory '/other': Permission denied\n",
                      "du: cannot read directory '%s': Input/output error\n" % self.root]:
            with self.subTest(error=error):
                runner = Mock(side_effect=[subprocess.CompletedProcess([], 1, '1', error), self.complete()])
                with self.assertRaises(RuntimeError):
                    module.store_bytes(self.root, runner)
                self.assertEqual(runner.call_count, 1)

    def test_unexpected_exit_code_and_empty_diagnostic_are_refused(self):
        for rc, stderr in [(2, self.vanished().stderr), (-9, self.vanished().stderr), (1, '')]:
            runner = Mock(return_value=subprocess.CompletedProcess([], rc, '0', stderr))
            with self.assertRaises(RuntimeError):
                module.store_bytes(self.root, runner)
            self.assertEqual(runner.call_count, 1)

    def test_root_or_outside_vanishing_is_not_retry_permission(self):
        for path in [self.root, self.base / 'other', self.root / '..' / 'other']:
            runner = Mock(return_value=self.vanished(path))
            with self.assertRaises(RuntimeError):
                module.store_bytes(self.root, runner)
            self.assertEqual(runner.call_count, 1)

    def test_timeout_remains_failure(self):
        runner = Mock(side_effect=subprocess.TimeoutExpired('du', 10))
        with self.assertRaises(subprocess.TimeoutExpired):
            module.store_bytes(self.root, runner)
        self.assertEqual(runner.call_count, 1)

    def test_missing_file_and_symlink_roots_are_refused_before_walk(self):
        missing = self.base / 'missing'
        file = self.base / 'file'; file.write_bytes(b'')
        link = self.base / 'link'; link.symlink_to(self.root, target_is_directory=True)
        for root in [missing, file, link]:
            runner = Mock(return_value=self.complete())
            with self.assertRaises((OSError, RuntimeError)):
                module.store_bytes(root, runner)
            runner.assert_not_called()

    def test_root_replacement_during_walk_is_not_a_new_store(self):
        def replace(*args, **kwargs):
            self.root.rename(self.base / 'old-store')
            self.root.mkdir()
            return self.complete(kib=0)
        runner = Mock(side_effect=replace)
        with self.assertRaisesRegex(RuntimeError, 'root changed'):
            module.store_bytes(self.root, runner)
        self.assertEqual(runner.call_count, 1)

    def test_disappearing_root_during_walk_fails(self):
        def remove(*args, **kwargs):
            self.root.rmdir()
            return self.vanished(self.root)
        runner = Mock(side_effect=remove)
        with self.assertRaises(FileNotFoundError):
            module.store_bytes(self.root, runner)
        self.assertEqual(runner.call_count, 1)

    def test_complete_result_requires_one_exact_root_and_no_stderr(self):
        for output, error in [('', ''), ('1 store', ''), ('1\t%s\0' % (self.base / 'other'), ''),
                              ('1\t%s\0junk' % self.root, ''), ('1\t%s\0' % self.root * 2, ''),
                              ('-1\t%s\0' % self.root, ''), ('1\t%s\0' % self.root, 'warning')]:
            runner = Mock(return_value=subprocess.CompletedProcess([], 0, output, error))
            with self.assertRaises(RuntimeError):
                module.store_bytes(self.root, runner)
            self.assertEqual(runner.call_count, 1)

    def test_root_with_whitespace_is_unambiguous(self):
        root = self.base / 'store with\tspace\nand newline'; root.mkdir()
        self.assertEqual(module.store_bytes(root, Mock(return_value=self.complete(12, root))), 12 * 1024)

    def test_original_twenty_second_total_budget_is_not_extended(self):
        class Clock:
            now = 0
            def __call__(self): return self.now
        clock = Clock(); timeouts = []
        def runner(*args, **kwargs):
            timeouts.append(kwargs['timeout'])
            clock.now += 12 if len(timeouts) == 1 else 8
            return self.vanished() if len(timeouts) == 1 else self.complete()
        with self.assertRaisesRegex(RuntimeError, 'exceeded 20 seconds'):
            module.store_bytes(self.root, runner, clock=clock)
        self.assertEqual(timeouts, [10, 8])


if __name__ == '__main__':
    unittest.main()
