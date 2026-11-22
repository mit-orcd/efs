"""Native controls and injected operation delays; never starts an EFS fixture."""
import errno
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
from names_phase_only import Collector, Summary, CASE, PHASES, MAX_RECORDS, NAME_COUNT
spec = importlib.util.spec_from_file_location('posix_suite', ROOT/'tests/posix/posix_suite.py')
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)


def event(name, stamp=1, worker=42, pid=42, case=CASE):
    return ('test=%s event=%s pid=%d worker=%d mono_ns=%d' %
            (case, name, pid, worker, stamp)).encode()


class NamesPhaseTests(unittest.TestCase):
    def test_native_equivalence_and_complete_order(self):
        self.assertEqual(len(suite.CRAZY_NAMES), NAME_COUNT)
        self.assertFalse(hasattr(suite.names_crazy_dirs, '_posix_timeout'))
        with tempfile.TemporaryDirectory() as d:
            # Disabled observer performs the same case and removes all payloads.
            with patch.dict(os.environ, {}, clear=True):
                suite.names_crazy_dirs(d)
            self.assertEqual(os.listdir(d), [])
            summary = Summary()
            summary.add(event('spawned', pid=9))
            def emit(name, worker=0, test_name=CASE):
                summary.add(event(name, time.monotonic_ns(), case=test_name))
            with patch.object(suite, '_deep_phase', emit):
                emit('worker-entry')
                self.assertEqual(suite.invoke(suite.names_crazy_dirs, d), ('PASS', ''))
            r = summary.result()
            self.assertEqual([x['event'] for x in r['records']], ['spawned'] + list(PHASES))
            self.assertEqual(len(r['intervals']), len(PHASES)-1)
            self.assertEqual(r['missing_phase_count'], 0)
            self.assertEqual(os.listdir(d), [])

    def test_injected_delays_discriminate_operation_regions(self):
        for target, phase in [('wr', 'write-close-00'), ('rd', 'read-close-00'),
                              ('rmdir_rideout_sillyrename', 'rmdir-retry-00')]:
            with self.subTest(target=target), tempfile.TemporaryDirectory() as d:
                s = Summary(); s.add(event('spawned', pid=9))
                original = getattr(suite, target)
                first = True
                def delayed(*args, **kwargs):
                    nonlocal first
                    if first:
                        first = False
                        time.sleep(.03)
                    return original(*args, **kwargs)
                def emit(name, **kwargs):
                    s.add(event(name, time.monotonic_ns()))
                with patch.object(suite, '_deep_phase', emit), patch.object(suite, target, delayed):
                    suite.names_crazy_dirs(d)
                intervals = {r['start']: r['duration_ns'] for r in s.result()['intervals']}
                self.assertGreaterEqual(intervals[phase], 25_000_000)
                self.assertEqual(os.listdir(d), [])

    def test_retry_semantics_and_missing_successor(self):
        s = Summary(); s.add(event('spawned', pid=9))
        with tempfile.TemporaryDirectory() as d:
            original = suite.os.rmdir
            count = 0
            def retry(path, *args, **kw):
                nonlocal count
                count += 1
                if count <= 3:
                    raise OSError(errno.ENOTEMPTY, 'injected')
                return original(path, *args, **kw)
            def emit(name, **kwargs):
                s.add(event(name, time.monotonic_ns()))
            with patch.object(suite, '_deep_phase', emit), patch.object(suite.os, 'rmdir', retry):
                suite.names_crazy_dirs(d)
            self.assertEqual(count, NAME_COUNT+3)
        interval = next(x for x in s.result()['intervals'] if x['start']=='rmdir-retry-00')
        self.assertGreaterEqual(interval['duration_ns'], 12_000_000)
        # A missing successor is not synthesized into a duration.
        s = Summary(); s.add(event('spawned', pid=9)); s.add(event('write-close-00', 2))
        self.assertEqual(s.result()['intervals'], [])
        self.assertIn('not proof', s.result()['interpretation'])

    def test_bounds_foreign_identity_order_and_privacy(self):
        s = Summary()
        s.add(event('create', case='dir_deep_nesting'))
        self.assertEqual(s.ignored_other_case, 1)
        for data in [b'x'*513, event('mkdir-30'), event('mkdir-00', pid=43), b'raw secret']:
            s.add(data)
        self.assertEqual(s.invalid, 4)
        s.add(event('spawned', pid=9)); s.add(event('mkdir-00', 3)); s.add(event('write-close-00', 2))
        self.assertFalse(s.result()['phase_order_valid'])
        self.assertEqual(s.result()['intervals'], [])
        for _ in range(300): s.add(event('mkdir-00'))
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
            self.assertIn(CASE+'\tPASS\t', result.read_text())
            r = c.result()
            self.assertEqual(r['mode'], 'names-phase-only')
            self.assertIsNotNone(r['worker'])
            self.assertTrue(r['phase_order_valid'])
            self.assertFalse(r['receive_limit_reached'])
            self.assertIsNone(r['collector_error'])
            self.assertFalse(Path(c.address).exists())
            self.assertEqual(list(mount.iterdir()), [])
            # Socket delivery is best effort, so completeness is recorded, not assumed.
            print('native control:', {k:r[k] for k in ('received_datagrams','missing_phase_count','invalid_datagrams','overflow_records')})


if __name__ == '__main__':
    unittest.main()
