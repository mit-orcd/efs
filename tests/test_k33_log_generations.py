#!/usr/bin/env python3
"""K33: owned daemon log reads skip history and preserve full-log semantics."""
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import k33_daemons as k


@contextmanager
def log_reads(path):
    """Measure logical read bytes at the text API, independently of buffering."""
    original_open = Path.open
    reads = []

    def open_with_counting(file, *args, **kwargs):
        stream = original_open(file, *args, **kwargs)
        if file == path:
            original_read = stream.read

            def read(*args):
                offset = stream.tell()
                reads.append((offset, max(0, os.fstat(stream.fileno()).st_size - offset)))
                return original_read(*args)

            stream.read = read
        return stream

    with patch.object(Path, 'open', open_with_counting):
        yield reads


class LogGenerationsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stand_in = patch.object(k, 'store_root')  # the launches below start no daemon
        stand_in.start()
        self.addCleanup(stand_in.stop)
        no_janitor = patch.object(k, 'guard')
        no_janitor.start()
        self.addCleanup(no_janitor.stop)
        self.cluster = k.Cluster(Path(tmp.name), 'cluster', [], dict(os.environ))
        self.cluster.ports = {1: 17000, 2: 17001}  # Launch stand-ins never bind.
        self.path = self.cluster.dir / 'n1.log'
        self.addCleanup(self.cluster.stop_all)

    def launch(self, i=1):
        popen = subprocess.Popen

        def log_child(argv, **kwargs):
            return popen([sys.executable, '-c', 'import sys; print("current", file=sys.stderr)'],
                         **kwargs)

        with patch.object(k.subprocess, 'Popen', side_effect=log_child):
            self.cluster.restart(i)
        self.assertEqual(self.cluster.wait_exit(i), 0)

    def append(self, data):
        with self.path.open('ab') as log:
            log.write(data)

    def check_parity(self):
        self.assertEqual(self.cluster.last_run(1), self.cluster.log(1).rsplit('==== start', 1)[-1])

    def test_owned_restart_reads_only_current_generation(self):
        self.path.write_bytes(b'==== start ancient\r\n' + b'old only\r\n' * 100000)
        self.launch()
        self.append(b'prior generation\n\xe2')  # An incomplete UTF-8 sequence across the launch boundary.
        offset = self.path.stat().st_size
        self.launch()
        expected = self.cluster.log(1).rsplit('==== start', 1)[-1]
        self.assertIn('current\n', expected)
        self.assertNotIn('prior generation', expected)
        current_size = self.path.stat().st_size - offset
        with log_reads(self.path) as reads:
            for _ in range(10):
                self.assertEqual(self.cluster.last_run(1), expected)
            self.assertEqual(reads, [(offset, current_size)] * 10)

        with log_reads(self.path) as reads:
            self.cluster.wait_log(1, 'old only', run=False, count=2)
            self.assertIn('prior generation', self.cluster.log(1))
            self.assertEqual(reads, [(0, offset + current_size)] * 2)

        (self.cluster.dir / 'n2.log').write_text('==== start other\nother node tail\n')
        with self.assertRaises(AssertionError) as failure:
            self.cluster.wait_log(1, 'old only', timeout=0)
        self.assertEqual(str(failure.exception),
                         "node 1: 'old only' not seen\n" + expected +
                         '\n-- node 2 (not running):\nother\nother node tail')

    def test_later_literal_markers_and_partial_unicode(self):
        self.path.write_bytes(b'==== start old\n')
        self.launch()
        self.append(b'output ==== start earlier\r\n==== sta')
        self.check_parity()
        self.append(b'rt latest\r\nmalformed: \xff\rcut: \xe2\x82')
        self.check_parity()
        self.append(b'\xac\r\n')
        self.check_parity()
        text = self.cluster.last_run(1)
        self.assertTrue(text.startswith(' latest\nmalformed: '))
        self.assertTrue(text.endswith('\n'))
        self.assertNotIn('\r', text)

    def test_truncated_regrown_replaced_and_missing_logs(self):
        history = b'==== start old\n' + b'history\n' * 100
        self.path.write_bytes(history)
        self.launch()
        original = self.path.read_bytes()
        self.path.write_bytes(b'==== start short\r\nshort file\r')
        self.assertEqual(self.cluster.last_run(1), ' short\nshort file\n')
        self.path.write_bytes(b'==== start rewritten\n' + b'longer\n' * len(original))
        self.check_parity()

        replacement = self.path.with_suffix('.replacement')
        replacement.write_bytes(original + b'new file\n')
        replacement.replace(self.path)
        replacement_size = self.path.stat().st_size
        with log_reads(self.path) as reads:
            self.assertTrue(self.cluster.last_run(1).endswith('new file\n'))
            self.assertEqual(reads, [(0, replacement_size)])
        self.launch()
        with log_reads(self.path) as reads:
            self.check_parity()
            self.assertEqual(reads[0][0], replacement_size)

        self.path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.cluster.last_run(1)

    def test_other_decoders_keep_full_file_semantics(self):
        self.path.write_bytes(b'old file\n')
        self.launch()
        self.append(b'caf\xe9\r\n')
        original_open = Path.open

        def latin1_open(path, *args, **kwargs):
            return original_open(path, *args, **dict(kwargs, encoding='latin-1'))

        with patch.object(Path, 'open', latin1_open), log_reads(self.path) as reads:
            self.assertTrue(self.cluster.last_run(1).endswith('caf\N{LATIN SMALL LETTER E WITH ACUTE}\n'))
            self.assertEqual(reads, [(0, self.path.stat().st_size)])

    def test_constructed_fixture_without_tracking(self):
        fixture = k.Cluster.__new__(k.Cluster)
        fixture.dir = self.cluster.dir
        self.path.write_bytes(b'without a marker\r\n')
        self.assertEqual(fixture.last_run(1), 'without a marker\n')
        self.path.write_bytes(b'==== start at zero\r')
        self.assertEqual(fixture.last_run(1), ' at zero\n')

    def test_constructed_fixture_starts_tracking_on_launch(self):
        fixture = object.__new__(k.Cluster)
        fixture.dir = self.cluster.dir
        fixture.env = {}
        fixture.hosts = {}
        fixture.ports = {1: 17000}
        fixture.disc_port = 0
        fixture.expected = set()
        fixture.procs = {}
        fixture._wd = True  # This fixture has no real process to watch.
        self.path.write_bytes(b'==== start old\nold record\n')
        offset = self.path.stat().st_size
        with patch.object(k.subprocess, 'Popen') as popen, patch.object(k.Cluster, 'init_cluster'):
            self.assertIs(fixture.start(1), popen.return_value)
            popen.assert_called_once()
        self.append(b'new record\n')
        expected = fixture.log(1).rsplit('==== start', 1)[-1]
        self.assertTrue(expected.endswith('new record\n'))
        with log_reads(self.path) as reads:
            self.assertEqual(fixture.last_run(1), expected)
            self.assertEqual(reads, [(offset, self.path.stat().st_size - offset)])


if __name__ == '__main__':
    unittest.main()
