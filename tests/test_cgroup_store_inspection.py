"""The evidence guard retries disappearance, never other inspection failures."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

spec = importlib.util.spec_from_file_location('inspection', Path(__file__).resolve().parents[1] / 'scripts/evidence/cgroup-budget/store_inspection.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class Inspection(unittest.TestCase):
    def check(self, responses):
        calls = []
        def run(*args, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(**responses.pop(0))
        result = module.inspect_store('/owned/run', run=run, clock=lambda: 0)
        self.assertTrue(all(x['timeout'] <= 4 for x in calls))
        return result, len(calls)

    def test_disappearing_then_success(self):
        r,n = self.check([self.error(), dict(returncode=0, stdout='70385664\t/owned/run\n', stderr='')])
        self.assertTrue(r['ok']); self.assertEqual(n, 2); self.assertEqual(r['bytes'], 70385664)

    @staticmethod
    def error(message="du: cannot access '/owned/run/control.stop': No such file or directory\n"):
        return dict(returncode=1, stdout='1\t/owned/run\n', stderr=message)

    def test_persistent_disappearance_refused(self):
        r,n = self.check([self.error() for _ in range(3)])
        self.assertFalse(r['ok']); self.assertEqual(n, 3)

    def test_other_errors_refused(self):
        for msg in ["du: cannot access '/owned/run/a': Permission denied\n", "du: cannot access '/foreign/a': No such file or directory\n", "du: cannot access '/owned/run/../a': No such file or directory\n", '']:
            r,n = self.check([self.error(msg)]); self.assertFalse(r['ok']); self.assertEqual(n, 1)

    def test_large_size_not_hidden(self):
        r,n = self.check([dict(returncode=0, stdout='6442450944\t/owned/run\n', stderr='')])
        self.assertTrue(r['ok']); self.assertEqual(r['bytes'], 6*1024**3)

    def test_total_deadline(self):
        ticks = iter([0, 1, 5])
        with self.assertRaises(TimeoutError):
            module.inspect_store('/owned/run', run=lambda *a, **k: SimpleNamespace(**self.error()), clock=lambda: next(ticks))

    def test_bad_success_output_refused(self):
        r,n = self.check([dict(returncode=0, stdout='garbage', stderr='')]); self.assertFalse(r['ok'])

if __name__ == '__main__': unittest.main()
