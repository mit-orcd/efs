"""Native controls only: no EFS fixture, service, mount or product binary."""
import ast
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts/soak'))
from mtime_phase_only import Collector, Summary, CASE, PHASES, MAX_RECORDS
spec = importlib.util.spec_from_file_location('posix_suite', ROOT/'tests/posix/posix_suite.py')
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)

BASELINE = '''@test
def mtime_monotonic_many_writes(d):
    """st_mtime_ns must not go backwards across many overwrites."""
    p = os.path.join(d, "f")
    wr(p, b"x")
    last = os.stat(p).st_mtime_ns
    for i in range(80):
        with open(p, "ab") as f:
            f.write(b"y")
        now = os.stat(p).st_mtime_ns
        if now < last:
            raise Fail("mtime went backwards at write %d (%s < %s)" %
                       (i, now, last))
        last = now
'''


def event(name, stamp=1, pid=42, worker=42, case=CASE):
    return ('test=%s event=%s pid=%d worker=%d mono_ns=%d' %
            (case, name, pid, worker, stamp)).encode()


def recording(summary):
    summary.add(event('spawned', pid=9))
    def emit(name, worker=0, test_name=CASE):
        summary.add(event(name, time.monotonic_ns(), case=test_name))
    return emit


class MtimeTests(unittest.TestCase):
    def test_original_operations_and_gate(self):
        class Strip(ast.NodeTransformer):
            def visit_Expr(self, node):
                if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == '_deep_phase':
                    return None
                return self.generic_visit(node)
        tree = ast.parse((ROOT/'tests/posix/posix_suite.py').read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == CASE)
        self.assertEqual(ast.dump(Strip().visit(fn)), ast.dump(ast.parse(BASELINE).body[0]))
        self.assertFalse(hasattr(suite.mtime_monotonic_many_writes, '_posix_timeout'))

    def test_native_complete_order_and_disabled_observer(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {}, clear=True):
            suite.mtime_monotonic_many_writes(d)
            self.assertEqual((Path(d)/'f').read_bytes(), b'x'+b'y'*80)
            s = Summary(); emit = recording(s)
            with patch.object(suite, '_deep_phase', emit):
                emit('worker-entry')
                self.assertEqual(suite.invoke(suite.mtime_monotonic_many_writes, d), ('PASS', ''))
            r = s.result()
            self.assertEqual([x['event'] for x in r['records']], ['spawned']+list(PHASES))
            self.assertEqual(r['missing_phase_count'], 0)
            for op in ('open', 'write', 'context-close', 'stat', 'check'):
                self.assertEqual(r['timings'][op]['count'], 80)
            self.assertEqual((Path(d)/'f').read_bytes(), b'x'+b'y'*80)

    def test_discriminates_open_write_exit_stat_and_initial(self):
        for target in ('open', 'write', 'context-close', 'stat', 'initial-write-close', 'initial-stat', 'setup'):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as d:
                s = Summary(); emit = recording(s)
                original_open, original_stat = open, os.stat
                first = True
                def delay(op):
                    nonlocal first
                    if op == target and first:
                        first = False
                        time.sleep(.025)
                class File:
                    def __init__(self, file): self.file = file
                    def __enter__(self): return self
                    def write(self, data):
                        delay('write')
                        return self.file.write(data)
                    def __exit__(self, *args):
                        delay('context-close')
                        return self.file.__exit__(*args)
                def opening(path, mode):
                    delay('initial-write-close' if mode == 'wb' else 'open')
                    file = original_open(path, mode)
                    return file if mode == 'wb' else File(file)
                nstat = 0
                def statting(*args, **kwargs):
                    nonlocal nstat
                    # invoke's mkdir may stat too; only the fixture file counts.
                    if str(args[0]).endswith('/f'):
                        delay('initial-stat' if nstat == 0 else 'stat')
                        nstat += 1
                    return original_stat(*args, **kwargs)
                original_makedirs = os.makedirs
                def mkdir(*args, **kwargs):
                    delay('setup')
                    return original_makedirs(*args, **kwargs)
                with patch.object(suite, '_deep_phase', emit), patch.object(suite, 'open', opening, create=True), patch.object(suite.os, 'stat', statting), patch.object(suite.os, 'makedirs', mkdir):
                    self.assertEqual(suite.invoke(suite.mtime_monotonic_many_writes, d), ('PASS', ''))
                self.assertFalse(first)
                self.assertGreaterEqual(s.result()['timings'][target]['max_ns'], 20_000_000)

    def test_backward_assertion_and_close_exception_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            class Stat:
                def __init__(self, n): self.st_mtime_ns = n
            with patch.object(suite.os, 'stat', side_effect=[Stat(2), Stat(1)]):
                with self.assertRaisesRegex(suite.Fail, 'mtime went backwards at write 0'):
                    suite.mtime_monotonic_many_writes(d)
            class File:
                def __enter__(self): return self
                def write(self, data): return 1
                def __exit__(self, *args): raise OSError('injected close failure')
            original_open = open
            def opening(path, mode):
                return original_open(path, mode) if mode == 'wb' else File()
            s = Summary()
            with patch.object(suite, 'open', side_effect=opening, create=True), patch.object(suite, '_deep_phase', recording(s)):
                with self.assertRaisesRegex(OSError, 'injected close failure'):
                    suite.mtime_monotonic_many_writes(d)
            self.assertEqual(s.records[-1]['event'], 'context-close-00')
            self.assertEqual(s.result()['timings']['context-close']['count'], 0)

    def test_bounds_missing_pairs_identity_and_privacy(self):
        s = Summary(); s.add(event('spawned', pid=9))
        s.add(event('open-00', 2)); s.add(event('context-close-00', 3))
        self.assertEqual(s.result()['timings']['open']['count'], 0)
        self.assertEqual(s.result()['timings']['context-close']['count'], 0)
        s.add(event('stat-00', 4, worker=43, pid=43))
        self.assertIsNone(s.result()['worker'])
        self.assertEqual(s.result()['intervals'], [])
        for data in (b'x'*513, b'raw secret', event('open-80'), event('stat-00', pid=43)):
            s.add(data)
        self.assertEqual(s.invalid, 4)
        for _ in range(600): s.add(event('open-00'))
        self.assertEqual(len(s.records), MAX_RECORDS)
        self.assertGreater(s.overflow, 0)
        self.assertNotIn('secret', str(s.result()))
        self.assertFalse(s.result()['phase_order_valid'])

    def test_real_runner_success_and_original_close_timeout(self):
        for stalled in (False, True):
            with self.subTest(stalled=stalled), tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {}, clear=True):
                root = Path(d); mount = root/'native'; mount.mkdir()
                script = ROOT/'tests/posix/posix_suite.py'
                if stalled:
                    source = script.read_text()
                    needle = '            _deep_phase("context-close-%02d" % i, test_name="mtime_monotonic_many_writes")\n'
                    self.assertEqual(source.count(needle), 1)
                    script = root/'posix_suite.py'
                    script.write_text(source.replace(needle, needle+'            time.sleep(30)\n'))
                result = root/'result.tsv'
                with Collector() as c:
                    start = time.monotonic()
                    p = subprocess.run([sys.executable, str(script), str(mount), '--filter', CASE,
                        '--jobs', '1', '--results', str(result)], env=c.env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
                    elapsed = time.monotonic()-start
                self.assertEqual(p.returncode, int(stalled))
                expected = 'FAIL\ttimeout after 15s' if stalled else 'PASS\t'
                self.assertIn(CASE+'\t'+expected, result.read_text())
                r = c.result()
                self.assertIsNotNone(r['worker'])
                self.assertTrue(r['phase_order_valid'])
                self.assertIsNone(r['collector_error'])
                self.assertFalse(r['receive_limit_reached'])
                self.assertEqual(list(mount.iterdir()), [])
                self.assertFalse(Path(c.address).exists())
                if stalled:
                    self.assertGreaterEqual(elapsed, 15)
                    self.assertLess(elapsed, 25)
                    self.assertEqual(r['records'][-1]['event'], 'context-close-00')
                    self.assertEqual(r['timings']['context-close']['count'], 0)
                print('native stalled=%s elapsed=%.3fs received=%s missing=%s cleanup=empty' %
                      (stalled, elapsed, r['received_datagrams'], r['missing_phase_count']))


if __name__ == '__main__':
    unittest.main()
