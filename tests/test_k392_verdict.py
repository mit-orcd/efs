"""Offline controls for the mounted K392 verdict. Never start a daemon or mount."""
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import test_k392_mounted as gate


class Verdict(unittest.TestCase):
    def exercise(self, fault):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'work'
            work.mkdir()
            logs = [work / (label + '.log') for label in ('a', 'b', 'fresh')]
            mounts = []
            error = OSError('original ' + fault)
            stopped = []
            scans = []
            read_text = Path.read_text

            def scan(path, **kwargs):
                if stopped:
                    scans.append(path)
                return read_text(path, **kwargs)

            def mount(cluster, node, label):
                path = work / label
                path.mkdir()
                log = logs[node - 1]
                log.write_text('reply-eio' if fault == 'early' and node == 1 else '')
                if label == 'fresh':
                    (path / 'own_chmod').write_bytes(b'x')
                m = Mock(path=path, logp=log)
                mounts.append(m)
                return m

            def stop():
                for m in mounts:
                    if not m.close.called:
                        m.close()
                if fault == 'early':
                    logs[0].write_text('')  # final scan alone would lose this veto
                if fault == 'late':
                    logs[2].write_text('reply-eio')
                if fault in ('missing', 'stat', 'read'):
                    logs[0].unlink()
                stopped.append(True)
                if fault == 'stop+read':
                    raise RuntimeError('secondary cleanup error')

            cluster = Mock()
            cluster.stop_all.side_effect = stop
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(out), patch.object(gate.os, 'getuid', return_value=501), \
                    patch.object(gate, 'fuse_ok', return_value=True), \
                    patch.object(gate.tempfile, 'mkdtemp', return_value=str(work)), \
                    patch.object(gate, 'Cluster', return_value=cluster), patch.object(gate, 'Mount', mount), \
                    patch.object(gate, 'cell', return_value=b'x'), patch.object(Path, 'read_text', scan), \
                    patch.object(Path, 'read_bytes', side_effect=error if 'read' in fault else None, return_value=b'x'), \
                    patch.object(gate, 'mode', side_effect=error if fault == 'stat' else None, return_value=0o755):
                if fault in ('read', 'stat', 'stop+read'):
                    with self.assertRaises(OSError) as caught:
                        gate.main(['own_chmod'])
                    self.assertIs(caught.exception, error)
                else:
                    self.assertEqual(gate.main(['own_chmod']), int(fault != 'clean'), out.getvalue())
            cluster.stop_all.assert_called_once()
            self.assertEqual(len(mounts), 3)
            for m in mounts:
                m.close.assert_called_once()
            self.assertEqual(work.exists(), fault != 'clean')
            self.assertEqual(scans, logs)
            if fault == 'stop+read':
                self.assertIn('secondary cleanup error', out.getvalue())
            if fault == 'missing':
                self.assertIn('a.log', out.getvalue())
                self.assertIn('unavailable', out.getvalue())

    def test_verdict(self):
        for fault in ('clean', 'early', 'late', 'missing', 'read', 'stat', 'stop+read'):
            with self.subTest(fault=fault):
                self.exercise(fault)


if __name__ == '__main__':
    unittest.main()
