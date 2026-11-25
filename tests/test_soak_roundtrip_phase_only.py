"""Native controls and injected operation delays; never starts an EFS fixture."""
import ast
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/soak'))
from roundtrip_phase_only import Collector, Summary, CASE, PHASES, MAX_RECORDS, NAME_COUNT
spec = importlib.util.spec_from_file_location('posix_suite', ROOT/'tests/posix/posix_suite.py')
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)


BASELINE = '@test\ndef names_crazy_roundtrip(d):\n    for n in CRAZY_NAMES:\n        p = os.path.join(d, n)\n        wr(p, b"data")\n        eq(rd(p), b"data", "crazy name %r content" % n)\n    listed = set(os.listdir(d))\n    eq(listed, set(CRAZY_NAMES), "all crazy names listed")\n    for n in CRAZY_NAMES:\n        os.unlink(os.path.join(d, n))\n    # The daemon\'s readdir hides the kernel\'s silly-rename artifacts\n    # (.fuse_hidden<hex> = a file unlinked while still open), so a leftover\n    # here is a REAL leaked dentry, not a transient kernel artifact.\n    eq(os.listdir(d), [], "all crazy names removed: leftover %r" % os.listdir(d))\n\n'


def event(name, stamp=1, worker=42, pid=42, case=CASE):
    return ('test=%s event=%s pid=%d worker=%d mono_ns=%d' %
            (case, name, pid, worker, stamp)).encode()


class RoundtripPhaseTests(unittest.TestCase):
    def assert_single_case(self, result):
        lines = result.read_text().splitlines()
        rows = [line.split('\t') for line in lines
                if not line.startswith('#') and line != 'test\tresult\tdetail']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], CASE)
        self.assertEqual([line for line in lines if line.startswith('# select\t')],
                         ['# select\t' + CASE])
        self.assertIn('# complete', lines)

    def test_original_operations_and_gate(self):
        class Strip(ast.NodeTransformer):
            def visit_Expr(self, node):
                if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == '_deep_phase':
                    return None
                return self.generic_visit(node)
        tree = ast.parse((ROOT/'tests/posix/posix_suite.py').read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == CASE)
        self.assertEqual(ast.dump(Strip().visit(fn)), ast.dump(ast.parse(BASELINE).body[0]))
        self.assertFalse(hasattr(suite.names_crazy_roundtrip, '_posix_timeout'))

    def test_native_equivalence_and_complete_order(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {}, clear=True):
            suite.names_crazy_roundtrip(d)
            self.assertEqual(os.listdir(d), [])
            self.assertEqual(len(suite.CRAZY_NAMES), NAME_COUNT)
            summary = Summary()
            summary.add(event('spawned', pid=9))
            def emit(name, worker=0, test_name=CASE):
                summary.add(event(name, time.monotonic_ns(), case=test_name))
            with patch.object(suite, '_deep_phase', emit):
                emit('worker-entry')
                self.assertEqual(suite.invoke(suite.names_crazy_roundtrip, d), ('PASS', ''))
            r = summary.result()
            self.assertEqual([x['event'] for x in r['records']], ['spawned'] + list(PHASES))
            self.assertEqual(len(r['intervals']), len(PHASES)-1)
            self.assertEqual(r['missing_phase_count'], 0)
            self.assertEqual(os.listdir(d), [])

    def test_injected_delays_discriminate_regions(self):
        for target, phase in [('wr', 'write-close-00'), ('listdir', 'listdir'),
                              ('rd', 'read-check-00'), ('unlink', 'unlink-00')]:
            with self.subTest(target=target), tempfile.TemporaryDirectory() as d:
                s = Summary(); s.add(event('spawned', pid=9))
                owner = suite.os if target in ('listdir', 'unlink') else suite
                original = getattr(owner, target)
                first = True
                def delayed(*args, **kwargs):
                    nonlocal first
                    if first:
                        first = False
                        time.sleep(.03)
                    return original(*args, **kwargs)
                def emit(name, **kwargs):
                    s.add(event(name, time.monotonic_ns()))
                with patch.object(suite, '_deep_phase', emit), patch.object(owner, target, delayed):
                    suite.names_crazy_roundtrip(d)
                intervals = {r['start']: r['duration_ns'] for r in s.result()['intervals']}
                self.assertGreaterEqual(intervals[phase], 25_000_000)

    def test_faults_preserve_assertions_and_missing_successors(self):
        for target, phase, kwargs in [
                ('wr', 'write-close-00', dict(side_effect=OSError('injected'))),
                ('rd', 'read-check-00', dict(return_value=b'wrong')),
                ('listdir', 'listdir-check', dict(return_value=[])),
                ('unlink', 'unlink-00', dict(side_effect=OSError('injected')))]:
            with self.subTest(target=target), tempfile.TemporaryDirectory() as d:
                s = Summary(); s.add(event('spawned', pid=9))
                def emit(name, **kw):
                    s.add(event(name, time.monotonic_ns()))
                owner = suite.os if target in ('listdir', 'unlink') else suite
                with patch.object(suite, '_deep_phase', emit), patch.object(owner, target, **kwargs):
                    with self.assertRaises(OSError if target in ('wr', 'unlink') else suite.Fail):
                        suite.names_crazy_roundtrip(d)
                r = s.result()
                self.assertEqual(r['records'][-1]['event'], phase)
                self.assertFalse(any(x['start']==phase for x in r['intervals']))
                self.assertIn('not proof', r['interpretation'])

    def test_bounds_foreign_identity_order_and_privacy(self):
        s = Summary()
        s.add(event('create', case='dir_deep_nesting'))
        self.assertEqual(s.ignored_other_case, 1)
        for data in [b'x'*513, event('write-close-30'), event('write-close-00', pid=43), b'raw secret']:
            s.add(data)
        self.assertEqual(s.invalid, 4)
        s.add(event('spawned', pid=9)); s.add(event('write-close-00', 3)); s.add(event('listdir', 2))
        self.assertFalse(s.result()['phase_order_valid'])
        self.assertEqual(s.result()['intervals'], [])
        for _ in range(300): s.add(event('write-close-00'))
        self.assertEqual(len(s.records), MAX_RECORDS)
        self.assertGreater(s.overflow, 0)
        self.assertNotIn('secret', str(s.result()))
        self.assertTrue(all(set(r)=={'event','pid','worker','mono_ns'} for r in s.records))

    def test_injected_write_stall_keeps_original_deadline(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {}, clear=True):
            root = Path(d)
            source = (ROOT/'tests/posix/posix_suite.py').read_text()
            # A disposable copy adds a stall inside the actual worker operation.
            # No production hook, EFS fixture, extended budget or private capture.
            needle = 'def wr(path, data):\n'
            self.assertEqual(source.count(needle), 1)
            injected = root/'posix_suite.py'
            injected.write_text(source.replace(needle, needle+'    time.sleep(30)\n'))
            mount = root/'native'; mount.mkdir()
            result = root/'result.tsv'
            with Collector() as c:
                started = time.monotonic()
                p = subprocess.run([sys.executable, str(injected), str(mount),
                    '--filter', CASE, '--jobs', '1', '--results', str(result)],
                    env=c.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
                elapsed = time.monotonic()-started
            self.assertEqual(p.returncode, 1)
            self.assert_single_case(result)
            self.assertIn(CASE+'\tFAIL\ttimeout after 15s', result.read_text())
            self.assertGreaterEqual(elapsed, 15)
            self.assertLess(elapsed, 25)
            r = c.result()
            self.assertIsNotNone(r['worker'])
            self.assertTrue(r['phase_order_valid'])
            self.assertEqual(r['records'][-1]['event'], 'write-close-00')
            self.assertFalse(any(x['start']=='write-close-00' for x in r['intervals']))
            self.assertFalse(Path(c.address).exists())
            self.assertEqual(list(mount.iterdir()), [])
            print('injected original-deadline timeout: %.3fs, last=write-close-00' % elapsed)

    def test_native_real_runner_original_deadline_and_socket(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {}, clear=True):
            result = Path(d)/'result.tsv'
            mount = Path(d)/'native'; mount.mkdir()
            with Collector() as c:
                p = subprocess.run([sys.executable, str(ROOT/'tests/posix/posix_suite.py'),
                    str(mount), '--filter', CASE, '--jobs', '1', '--results', str(result)],
                    env=c.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
            self.assertEqual(p.returncode, 0)
            self.assert_single_case(result)
            self.assertIn(CASE+'\tPASS\t', result.read_text())
            r = c.result()
            self.assertEqual(r['mode'], 'roundtrip-phase-only')
            self.assertIsNotNone(r['worker'])
            self.assertTrue(r['phase_order_valid'])
            self.assertFalse(r['receive_limit_reached'])
            self.assertIsNone(r['collector_error'])
            self.assertFalse(Path(c.address).exists())
            self.assertEqual(list(mount.iterdir()), [])
            # Best-effort delivery must not silently qualify an incomplete capture.
            self.assertEqual(r['received_datagrams'], len(PHASES) + 1)
            self.assertEqual(r['missing_phase_count'], 0)
            self.assertEqual(r['invalid_datagrams'], 0)
            self.assertEqual(r['overflow_records'], 0)
            self.assertEqual(r['ignored_other_case_datagrams'], 0)
            self.assertEqual(len(r['intervals']), len(PHASES) - 1)
            print('native control:', {k:r[k] for k in ('received_datagrams','missing_phase_count','invalid_datagrams','overflow_records')})


if __name__ == '__main__':
    unittest.main()
