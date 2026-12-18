"""Exercise the K122 driver verdict without daemons, threads or mounted I/O."""
import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

DRIVER = Path(__file__).resolve().parents[1] / 'scripts/evidence/task-gb/same_chunk_writers.py'
CHUNK = 128 * 1024
BLOCK = 4096


def image(writer, iteration, size):
    word = writer.to_bytes(2, 'big') + bytes(2) + iteration.to_bytes(4, 'big')
    return word * (size // 8)


class Verdict(unittest.TestCase):
    def drive(self, mode, data, count=2, chunks=8, fault=None, elapsed=0.5, close_time=0.0):
        spec = importlib.util.spec_from_file_location('k122_driver', DRIVER)
        driver = importlib.util.module_from_spec(spec)
        cluster = Mock(mounts=[])
        cluster_mock = Mock(assert_replicas_identical=Mock())
        cluster_mock.Cluster.return_value = cluster
        cluster_mock.Mount.side_effect = lambda c, node, name: SimpleNamespace(path=Path(name))
        with patch.dict(sys.modules, {'k33_daemons': cluster_mock}), patch.object(sys, 'path', sys.path[:]):
            spec.loader.exec_module(driver)

        now = 0.0

        def write(fd, payload, offset):
            nonlocal now
            now += elapsed
            if fault == 'short' or (fault == 'base' and payload == b'0' * CHUNK):
                return len(payload) - 1
            if fault == 'exit' and fd == 1:
                raise SystemExit(2)
            return len(payload)

        self.closed = []

        def close(fd):
            nonlocal now
            self.closed.append(fd)
            if fd == 1:
                now += close_time
                if fault == 'close':
                    raise OSError(5, 'close failed')

        def thread(target, args):
            def start():
                if fault != 'missing' or args != (1,):
                    target(*args)
            return SimpleNamespace(start=start, join=lambda: None)

        driver.threading = SimpleNamespace(Thread=thread)
        driver.time = SimpleNamespace(monotonic=lambda: now)
        driver.tempfile = Mock()
        driver.tempfile.mkdtemp.return_value = 'unused'
        driver.subprocess = Mock()
        driver.os = Mock(environ={}, O_CREAT=1, O_WRONLY=2, pwrite=write, close=close)
        driver.os.open.side_effect = range(5)
        if fault == 'sync':
            driver.os.fsync.side_effect = OSError(5, 'sync')
        if fault == 'replica':
            cluster_mock.assert_replicas_identical.side_effect = AssertionError('mismatch')
        args = ['4', mode, '2', '--check', '--chunks', str(chunks),
                '--max-call', '8' if mode == 'multi' else '1']
        if count is not None:
            args.extend(['--count', str(count)])
        log = io.StringIO()
        with patch.object(Path, 'read_bytes', return_value=data), contextlib.redirect_stdout(log):
            rc = driver.main(args)
        self.log = log.getvalue()
        return rc

    def test_unissued_multi8(self):
        self.assertEqual(self.drive('multi', image(1, 61, 8 * CHUNK), count=60), 1, self.log)
        self.assertIn('min_acked=60', self.log)
        self.assertIn('final content check: FAIL', self.log)

    def test_shared_images(self):
        for mode, chunks in [('whole', 1), ('multi', 2), ('multi', 8), ('4k-same', 1)]:
            size = BLOCK if mode == '4k-same' else chunks * CHUNK
            tail = b'0' * (chunks * CHUNK - size)
            valid = image(3, 1, size) + tail
            for expected, data in [(0, valid), (1, image(0, 0, size) + tail),
                                   (1, image(4, 1, size) + tail), (1, valid[:-1]),
                                   (1, valid[:2] + b'x' + valid[3:]),
                                   (1, image(2, 2, BLOCK // 2) + valid[BLOCK // 2:])]:
                with self.subTest(mode=mode, chunks=chunks, prefix=data[:8]):
                    self.assertEqual(self.drive(mode, data, chunks=chunks), expected, self.log)

    def test_disjoint(self):
        data = b''.join(image(w, 1 + w % 2, BLOCK) for w in range(4)) + b'0' * (CHUNK - 4 * BLOCK)
        self.assertEqual(self.drive('4k-disjoint', data), 0)
        for bad in [data[:-1] + b'x', image(1, 1, BLOCK) + data[BLOCK:],
                    image(0, 2, 8) + data[8:], image(0, 3, BLOCK) + data[BLOCK:]]:
            self.assertEqual(self.drive('4k-disjoint', bad), 1)

    def test_completion(self):
        with self.assertRaisesRegex(RuntimeError, 'short base'):
            self.drive('4k-same', bytes(CHUNK), fault='base')
        for fault in ['short', 'exit', 'missing', 'sync', 'replica']:
            with self.subTest(fault=fault):
                self.assertEqual(self.drive('whole', image(0, 1, CHUNK), fault=fault), 1)
                self.assertIn('timing only): PASS', self.log)

    def test_close_bound(self):
        for mode, limit, size in [('multi', 8, CHUNK * 8), ('whole', 1, CHUNK)]:
            with self.subTest(mode=mode):
                data = image(2, 1, size)
                self.assertEqual(self.drive(mode, data, close_time=limit), 0)
                self.assertEqual(self.drive(mode, data, close_time=limit + 0.0004), 1, self.log)
                raw = (4.0 + (limit + 0.0004)) - 4.0
                self.assertIn(f'close writer=1 mount=mb seconds={raw!r}\n', self.log)
                self.assertIn(f'longest call {limit:.2f}s, bound {limit:.2f}s', self.log)
                self.assertIn('timing only): FAIL', self.log)
                self.assertIn('final content check: PASS', self.log)
                self.assertIn('replicas identical: PASS', self.log)

    def test_close_error(self):
        self.assertEqual(self.drive('whole', image(0, 1, CHUNK), fault='close'), 1)
        self.assertEqual(self.closed, [0, 1, 2, 3])
        self.assertIn('close writer=1 mount=mb', self.log)
        self.assertIn('close failed', self.log)

    def test_timing(self):
        for mode, limit, size in [('whole', 1, CHUNK), ('multi', 8, CHUNK * 8)]:
            data = image(2, 1, size)
            self.assertEqual(self.drive(mode, data, elapsed=limit), 0)
            self.assertEqual(self.drive(mode, data, elapsed=limit + 0.001), 1)
            self.assertIn('tag+pwrite+fsync writer=0 mount=ma seconds=', self.log)
        self.assertEqual(self.drive('whole', image(0, 4, CHUNK), count=None), 0)
        self.assertEqual(self.drive('own', b'', count=None), 0)


if __name__ == '__main__':
    unittest.main()
