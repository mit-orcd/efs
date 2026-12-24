"""Run the task-gd append scorer with deterministic host receipts and no SSH."""
import ast
import contextlib
import hashlib
import io
import json
import runpy
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parents[1] / 'scripts/evidence/task-gd'
with patch.object(sys, 'path', [str(HERE), *sys.path]):
    import gd_lib


class AppendVerdict(unittest.TestCase):
    def score(self, case, writer=None, image=None):
        losses = [] if case in ('clean', 'zero') else [11, 22, 33, 44]
        failed = [[1, 2], [3, 4], [], []] if losses else [[], [], [], []]
        if case == 'peer':
            failed[3].append(failed[0].pop())
        receipts, writers = {}, {}
        for w in range(4):
            seq = [s for s in range(500) if s not in failed[w]]
            missing = case == 'open' and w == 3
            if missing:
                seq = []
            receipts[str(w)] = dict(acked=len(seq), acked_seq=seq, failed=failed[w],
                nerr=len(failed[w]), errors=[[s, 5] for s in failed[w]], max_write_s=0.1, fsync_s=0.2,
                fsync=None if missing else 0, closed=not missing, complete=not missing,
                exceptions=[['open', 'denied']] if missing else [])
            if seq:
                writers[str(w)] = dict(seqs=seq, dup=0, distinct=len(seq))
        if writer is not None:
            receipts['3'] = writer
        if case in ('fsync', 'closed'):
            receipts['1'][case] = None
        if case == 'partition':
            receipts['0']['acked_seq'][1] = 0
        total = sum(v['acked'] for v in receipts.values())

        def log(m):
            if m['host'] != ('B' if case == 'host' else 'A'):
                return ''
            lines = [f'append-reserve fault ino=9 seq={s} lost-reply=1\n'
                     f'append-abandon ino=9 seq={s} len=4096 rc=0 retired=1' for s in losses]
            if case == 'timeout':
                lines.append('inode-rpc: retry type=67 attempt=1 why=recv timeout')
            return '\n'.join(lines)

        reads = iter(range(4))

        def ssh(host, cmd, stdin=None, timeout=None):
            if timeout == 3600:
                start = 0 if host == 'A' else 2
                return 0, json.dumps({str(i): receipts[str(i)] for i in range(start, start+2)}), ''
            if timeout == 1800:
                n = next(reads)
                view = dict(size=total * 4096, holes=0, nbad=0, disorder=0, writers=writers,
                            sha256=('b' if case == 'diverge' and n == 3 else 'a') * 64)
                if image is not None:  # what the real reader says about a made-up file
                    view = self.read(image)
                return int(case == 'read' and n == 3), json.dumps(view), ''
            return 0, '', ''

        control = Mock()
        for action in ('client_stop', 'stop_cluster', 'start_cluster', 'client_start'):
            getattr(control, action).return_value = (0, '')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            cl = out / 'cluster.json'
            cl.write_text(json.dumps(dict(mounts=[dict(host=h, path='/mock') for h in 'AB'])))
            argv = ['k15_append.py', '--cluster', str(cl), '--out', tmp, '--source', 'mock',
                    '--records', '2000', '--cold']
            if case != 'clean':
                argv.append('--lost-reply')
            with patch.multiple(gd_lib, ssh=ssh, client_log=log, collect=Mock(), use=Mock(),
                                control=lambda cl: (control, None)), patch.object(sys, 'argv', argv), \
                    patch.object(sys, 'path', sys.path[:]), contextlib.redirect_stdout(io.StringIO()), \
                    self.assertRaises(SystemExit) as exit_status:
                runpy.run_path(str(HERE / 'k15_append.py'), run_name='__main__')
            result = json.loads((out / 'result.json').read_text())
            self.assertEqual(len(result['summary']['views']), 4)
            return result['verdict'], exit_status.exception.code, result['reason']

    @staticmethod
    def writer_code(name='WRITE'):
        tree = ast.parse((HERE / 'k15_append.py').read_text())
        return next(ast.literal_eval(node.value) for node in tree.body
                    if isinstance(node, ast.Assign) and node.targets[0].id == name)

    def read(self, records):
        rec_def = next(n for n in ast.parse(self.writer_code()).body
                       if isinstance(n, ast.FunctionDef) and n.name == 'rec')
        ns = {'hashlib': hashlib}
        exec(compile(ast.Module([rec_def], []), 'rec', 'exec'), ns)
        buf = io.StringIO()
        with tempfile.NamedTemporaryFile() as f:
            f.write(b''.join(ns['rec'](w, s) for w, s in records))
            f.flush()
            with contextlib.redirect_stdout(buf), patch.object(sys, 'argv', ['-', f.name]), \
                    warnings.catch_warnings():
                warnings.simplefilter('ignore', ResourceWarning)  # the reader is a one-shot script
                exec(self.writer_code('READ'), {})
        return json.loads(buf.getvalue())

    def test_by_set(self):
        # 'four': writer 0 failed 1 and 2, writer 1 failed 3 and 4.
        gone = {(0, 1), (0, 2), (1, 3), (1, 4)}
        good = [(w, s) for s in range(500) for w in range(4) if (w, s) not in gone]
        i, j = good.index((2, 10)), good.index((2, 11))
        swapped = list(good)
        swapped[i], swapped[j] = swapped[j], swapped[i]
        for name, image, word in [
                ('lost', good[:i] + good[i + 1:], 'records missing [10]'),
                ('doubled', good[:i] + [good[i]] + good[i:], '1 duplicated'),
                ('swapped', swapped, '1 out of order'),
                ('never written', good + [(2, 500)], 'never written [500]')]:
            with self.subTest(name=name):
                verdict, _, reason = self.score('four', image=image)
                self.assertEqual(verdict, 'FAIL')
                self.assertIn(word, reason)
        # A record whose write() failed may be there; it is named either way.
        k = good.index((0, 3))
        verdict, _, reason = self.score('four', image=good[:k] + [(0, 2)] + good[k:])
        self.assertEqual(verdict, 'PASS', reason)
        self.assertIn('w0 s1 absent, w0 s2 present', reason)

    def test_writer_receipt(self):
        # Run the actual embedded writer without invoking the controller.
        code = self.writer_code()
        for fault in ('open', 'write', 'fsync', 'close', None):
            with self.subTest(fault=fault):
                fake = Mock(O_APPEND=1, O_WRONLY=2)
                fake.write.return_value = 4095 if fault == 'write' else 4096
                if fault and fault != 'write':
                    getattr(fake, fault).side_effect = OSError(5, fault)
                buf = io.StringIO()
                with patch.dict(sys.modules, {'os': fake}), contextlib.redirect_stdout(buf), \
                        patch.object(sys, 'argv', ['-', 'unused', '3', '1', '2']):
                    exec(code, {})
                row = json.loads(buf.getvalue())['3']
                self.assertEqual(row['complete'], fault is None)
                if fault:
                    self.assertEqual(row['exceptions'][0][0], fault)
                else:
                    self.assertEqual(row['acked_seq'], [0, 1])
                    self.assertEqual(row['fsync'], 0)
                    self.assertTrue(row['closed'])

    def timed_writer(self, elapsed, wall):
        code = self.writer_code()
        fake = Mock(O_APPEND=1, O_WRONLY=2)
        fake.write.return_value = 4096
        clock = Mock()
        # One slow call, then 499 instantaneous calls.
        clock.monotonic.side_effect = [0.0] + [elapsed] * 1001  # the last two: fsync()
        clock.time.side_effect = [0.0] + [wall] * 999
        buf = io.StringIO()
        with patch.dict(sys.modules, {'os': fake, 'time': clock}), contextlib.redirect_stdout(buf), \
                patch.object(sys, 'argv', ['-', 'unused', '3', '1', '500']):
            exec(code, {})
        row = json.loads(buf.getvalue())['3']
        self.assertTrue(row['complete'])
        self.assertEqual(row['acked_seq'], list(range(500)))
        return row

    def test_strict_bound(self):
        for elapsed, wall, expected in [(29.9996, 29.9996, 'PASS'), (30., 30., 'FAIL'),
                                        (30.0004, 30.0004, 'FAIL'), (30.0004, -4., 'FAIL'),
                                        (29.9996, 90., 'PASS')]:
            with self.subTest(elapsed=elapsed, wall=wall):
                row = self.timed_writer(elapsed, wall)
                self.assertEqual(self.score('clean', row)[0], expected)
                self.assertEqual(row['max_write_s'], elapsed)

    def test_invalid_duration(self):
        row = self.timed_writer(1., 1.)
        for value in (-1., float('nan'), float('inf'), False, None):
            with self.subTest(value=value):
                row['max_write_s'] = value
                self.assertEqual(self.score('clean', row)[0], 'FAIL')
        del row['max_write_s']
        self.assertEqual(self.score('clean', row)[0], 'FAIL')
        row = self.timed_writer(1., 1.)
        for value in (30., None):
            with self.subTest(fsync_s=value):
                row['fsync_s'] = value
                self.assertEqual(self.score('clean', row)[0], 'FAIL')

    def test_missing_writer(self):
        self.assertEqual(self.score('open')[:2], ('FAIL', 1))

    def test_four_losses(self):
        verdict, rc, reason = self.score('four')
        self.assertEqual((verdict, rc), ('PASS', 0))
        self.assertIn('w0 s1 absent', reason)
        self.assertIn('(bound 30 s)', reason)

    def test_failures(self):
        for case in ('peer', 'host', 'zero', 'timeout', 'closed', 'fsync', 'partition', 'diverge', 'read'):
            with self.subTest(case=case):
                self.assertEqual(self.score(case)[:2], ('FAIL', 1))

    def test_clean(self):
        self.assertEqual(self.score('clean')[:2], ('PASS', 0))


if __name__ == '__main__':
    unittest.main()
