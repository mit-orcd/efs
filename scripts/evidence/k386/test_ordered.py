"""Synthetic receipts from the current K122 driver with injected time and calls."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

import ordered

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import test_k386_writer_verdict as fixture

TARGET = dict(host='host-a', build='build-a', source='164e82ee9f16118315dde659b02fdcb7b23ae99d')


def encode(rows):
    return json.dumps(dict(unfiltered=True, attempts=rows)).encode()


def digest(rows):
    return hashlib.sha256(encode(rows)).hexdigest()


def evaluate(rows, mode, **overrides):
    args = dict(TARGET, mode=mode, first=1, last=len(rows), sha256=digest(rows))
    args.update(overrides)
    return ordered.check(encode(rows), **args)


class Ordered(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.outputs = {}
        for mode, label, count, chunks, limit in [('whole', 'whole', 250, 1, 1),
                                                   ('multi8', 'multi', 60, 8, 8)]:
            for failed in (False, True):
                driver = fixture.Verdict()
                data = fixture.image(1, count, fixture.CHUNK * chunks)
                rc = driver.drive(label, data, count=count, chunks=chunks,
                                  close_time=limit + (0.0004 if failed else 0))
                if rc != int(failed):
                    raise RuntimeError(driver.log)
                cls.outputs[mode, failed] = dict(output=driver.log, rc=rc)

    def rows(self, mode, pattern='PPP'):
        return [dict(TARGET, seq=i, run_id=f'run-{i}', command=ordered.BASE + ' ' + mode,
                     complete_log=True, **self.outputs[mode, flag == 'F'])
                for i, flag in enumerate(pattern, 1)]

    def test_real_success_and_recovery(self):
        for mode in ('whole', 'multi8'):
            rows = self.rows(mode)
            if mode == 'whole':
                rows[0]['command'] = ordered.BASE
            self.assertTrue(evaluate(rows, mode)['eligible'])
            result = evaluate(self.rows(mode, 'FPPP'), mode)
            self.assertTrue(result['eligible'])
            self.assertEqual([r['eligible'] for r in result['history']], [False, True, True, True])

    def test_filtered_false_credit(self):
        for mode in ('whole', 'multi8'):
            rows = self.rows(mode, 'PFPP')
            selected = [r for r in rows if r['rc'] == 0]
            # A success-only summary has three passes despite a failed middle launch.
            self.assertEqual(len(selected), 3)
            self.assertFalse(evaluate(rows, mode)['eligible'])
            with self.assertRaises(ValueError):
                evaluate(selected, mode, last=4)
            for i, row in enumerate(selected, 1):
                row['seq'] = i
            with self.assertRaisesRegex(ValueError, 'digest'):
                evaluate(selected, mode, sha256=digest(rows))

    def test_identity(self):
        for mode in ('whole', 'multi8'):
            for key, value in [('build', 'other'), ('source', '0'*40), ('host', 'other'),
                               ('command', ordered.BASE + (' whole' if mode == 'multi8' else ' multi8')),
                               ('seq', 3), ('run_id', 'run-1'), ('complete_log', False),
                               ('output', ''), ('rc', None), ('rc', False)]:
                with self.subTest(mode=mode, key=key):
                    rows = self.rows(mode)
                    rows[1][key] = value
                    with self.assertRaises(ValueError):
                        evaluate(rows, mode)

    def test_verdict(self):
        for mode, count, limit in [('whole', 250, 1), ('multi8', 60, 8)]:
            good = self.outputs[mode, False]['output']
            failed = self.outputs[mode, True]['output']
            self.assertIn(f'longest call {limit}.00s, bound {limit}.00s', failed)
            timing_fail = good.replace('timing only): PASS', 'timing only): FAIL')
            for output in ['NOTRUN: needs FUSE', 'SKIP', failed, timing_fail,
                           good.replace(f'min_acked={count}', 'min_acked=0'),
                           good.replace('EIO=0', 'EIO=1'), good.replace('check: PASS', 'check: FAIL'),
                           good.replace(f'(1, {count})', f'(1, {count+1})'),
                           good.replace('replicas identical: PASS', ''), good + good]:
                rows = self.rows(mode)
                rows[1]['output'] = output
                self.assertFalse(evaluate(rows, mode)['eligible'])
            rows = self.rows(mode)
            rows[1]['rc'] = 1
            self.assertFalse(evaluate(rows, mode)['eligible'])


if __name__ == '__main__':
    unittest.main()
