"""Execute seven_filter with inert suite children and local TSV fixtures only."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

script = Path(__file__).with_name('seven_filter.py')
program = compile(script.read_bytes(), str(script), 'exec')
TEST = 'truncate_big_ftruncate_honest'


def capture(case):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        args = NS(work=root, filter=TEST, leader=1, split=False, timeout_s='30')
        cluster = NS(dir=root, node_id=lambda i: i, leader_placement=lambda _: {0: 1, 2: 1})
        waits = []

        def main(body, verdicts, clusters):
            if case == 'unavailable':
                return 3
            try:
                if case == 'harness':
                    raise OSError('fixture setup failed')
                body()
            except OSError:
                verdicts.row('harness', False, 'raised')
            return 0 if verdicts.ok and all(verdicts.ok) else 1

        def verdicts():
            ok = []
            return NS(ok=ok, row=lambda name, result, detail: ok.append(result))

        def spawn(argv, **kwargs):
            path = Path(argv[-1])
            label = path.stem
            fault = case if label == 'm6' else 'good'
            if case == 'mixed' and label == 'm2':
                fault = 'fail'
            if fault == 'spawn':
                raise OSError('launch failed')
            status, detail, rc = {
                'fail': ('FAIL', 'read\tEIO', 1), 'timeout': ('FAIL', 'timeout after 30s', 1),
                'skip': ('SKIP', 'unsupported', 0), 'notrun': ('NOTRUN', 'missing', 1),
                'badexit': ('PASS', '', 1), 'signal': ('PASS', '', -9),
                'mixed': ('PASS', '', 124), 'wrongexit': ('FAIL', 'bad', 0),
            }.get(fault, ('PASS', '', 0))
            name = TEST + ('_other' if fault == 'prefix' else '')
            line = f'{name}\t{status}\t{detail}\n'
            if fault == 'duplicate':
                line *= 2
            if fault == 'malformed':
                line = TEST + '\tPASS\n'
            counts = ' '.join(f'{s}={int(s == status.lower())}' for s in ('pass','fail','skip','notrun'))
            text = (f'# posix-suite host=stub mnt={argv[2]} 2026-12-17T05:00:00Z\n# suite=all\n'
                    f'# select\t{name}\ntest\tresult\tdetail\n{line}'
                    f'# summary {counts} total=1 dur=0.1\n# complete\n')
            if fault == 'unterminated':
                text = text[:-1]
            if fault == 'partial':
                text = text.replace('# complete\n', '')
            if fault == 'summary':
                text = text.replace('pass=1', 'pass=0')
            if fault == 'multiple':
                text = text.replace('# select', '# select\tother\n# select')
            if fault != 'missing':
                path.write_text(text)
            return NS(wait=lambda: waits.append(label) or rc)

        common = NS(ROOT=root, parse=lambda *_: args, base_env=lambda _: {}, cluster=lambda *_: cluster,
                    form=lambda *a, **k: None, place_leaders=lambda *a, **k: None,
                    Mount=lambda c, i, label: NS(path=root / label), Verdicts=verdicts, main=main)
        clock = NS(time=lambda: -1, monotonic=lambda: len(waits) / 4)
        output = io.StringIO()
        with patch.dict(sys.modules, common=common, time=clock,
                        subprocess=NS(Popen=spawn, DEVNULL=-3, STDOUT=-2)), \
                patch.object(sys, 'path', sys.path.copy()), redirect_stdout(output):
            try:
                exec(program, {'__file__': str(script)})
            except SystemExit as exc:
                return exc.code, json.loads(output.getvalue().splitlines()[-1]), waits


class Seven(unittest.TestCase):
    def test_recorded(self):
        for case, result in [('good', 'PASS'), ('fail', 'FAIL read\tEIO'), ('timeout', 'FAIL timeout after 30s')]:
            with self.subTest(case=case):
                code, row, waits = capture(case)
                self.assertEqual(code, 0)
                self.assertEqual(row['results'], ['PASS'] * 6 + [result])
                self.assertEqual(row['verdict'], result.split()[0])
                self.assertEqual(row['seconds'], 1.75)
                self.assertEqual(row['children'][-1]['exit'], int(case != 'good'))
                self.assertEqual(len(waits), 7)

    def test_harness(self):
        for case, expected in [('harness', 1), ('unavailable', 3)]:
            with self.subTest(case=case):
                code, row, waits = capture(case)
                self.assertEqual((code, row['verdict'], waits), (expected, 'INCOMPLETE', []))

    def test_incomplete(self):
        for case in ('prefix duplicate malformed missing badexit signal wrongexit partial summary multiple '
                     'skip notrun mixed spawn unterminated').split():
            with self.subTest(case=case):
                code, row, waits = capture(case)
                self.assertNotEqual(code, 0)
                self.assertEqual(row['verdict'], 'INCOMPLETE')
                self.assertEqual(len(row['children']), 7)
                self.assertEqual(len(waits), 6 if case == 'spawn' else 7)
                self.assertNotEqual(row['results'][-1], 'PASS')
                if case == 'mixed':
                    self.assertEqual(row['results'][2], 'FAIL read\tEIO')
                    self.assertEqual(row['children'][-1]['exit'], 124)


if __name__ == '__main__':
    unittest.main()
