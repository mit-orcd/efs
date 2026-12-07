#!/usr/bin/env python3
"""Local receipt and verdict checks for the opt-in low-cache POSIX gate."""
from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / 'live'))
import posix_low_cache as gate


def good_report(profile='combined-low'):
    caps = dict(gate.DEFAULT, **gate.PROFILES[profile])
    mount_settings = {
        f'{n}-{when}': {'pid': index + 1, 'start_ticks': 123, 'values': caps}
        for index, n in enumerate(gate.MOUNTS) for when in ('before', 'after')
    }
    hot = mount_settings['fixture-hot-before']
    proof = dict(pid=hot['pid'], start_ticks=hot['start_ticks'], start=12, end=87)
    return dict(mount_settings=mount_settings, pressure_source=proof, suites={name: {'PASS': count} for name, count in gate.COUNTS.items()},
                failed_steps=[], bad_settings=[], closure=True, background_complete=True,
                background_failed=False, pressure=dict(rows_evicted=3, tabs_dropped=0, body_pressure=1))


class DriverTests(unittest.TestCase):
    def test_effective_limits_require_valid_complete_settings(self):
        text = '\n'.join(f'{k}\t{v}\t-\tenvironment\tnumeric tunable'
                         for k, v in dict(gate.DEFAULT, **gate.PROFILES['combined-low']).items())
        self.assertEqual(gate.settings(text), dict(gate.DEFAULT, **gate.PROFILES['combined-low']))
        with self.assertRaises(ValueError):
            gate.settings(text.split('\n', 1)[1])
        with self.assertRaises(ValueError):
            gate.settings(text + '\n' + text.splitlines()[0])
        report = good_report()
        report['bad_settings'] = ['persist-verify-after: meta=256 instead of 16']
        self.assertEqual(gate.verdict('combined-low', report)[0], 'INCOMPLETE')

    def test_pressure_requires_the_body_limit_and_real_eviction(self):
        report = good_report()
        report['pressure'] = gate.pressure(
            'stage-evict: pass cand=7 evicted=0 requeued=7\n'
            '2026-12-04T20:00:01.001Z stage-evict: tabs bytes=17MB cand=8 dropped=2 pinned=0\n'
            '2026-12-04T20:00:01.100Z dcache-pressure live=1 reserved=1 backing=2 limit=100663296 request=1 failed=metadata\n'
            'dcache-pressure live=1 reserved=2 backing=2 limit=101 request=1 failed=body\n',
            dict(gate.DEFAULT, **gate.DATA_LOW))
        self.assertEqual(gate.pressure(
            '2026-12-04T20:00:01.200Z dcache-pressure live=1 reserved=1 backing=2 '
            'limit=100663296 request=1 failed=high-water\n', dict(gate.DEFAULT, **gate.DATA_LOW))['body_pressure'], 1)
        self.assertEqual(report['pressure'], {'rows_evicted': 0, 'tabs_dropped': 2,
                                              'body_pressure': 0, 'other_pressure': 2})
        metadata = good_report('metadata-low')
        metadata['pressure'] = report['pressure']
        self.assertEqual(gate.verdict('metadata-low', metadata)[0], 'PASS')
        self.assertEqual(gate.verdict('combined-low', report)[0], 'INCOMPLETE')
        metadata['pressure']['tabs_dropped'] = 0
        self.assertEqual(gate.verdict('metadata-low', metadata)[0], 'INCOMPLETE')
        baseline = good_report('default')
        baseline['pressure'] = metadata['pressure']
        self.assertEqual(gate.verdict('default', baseline)[0], 'PASS')
        baseline['mount_settings']['root-cold-after']['start_ticks'] += 1
        self.assertEqual(gate.verdict('default', baseline)[0], 'INCOMPLETE')

    def test_suite_requires_completion_unique_names_and_original_denominator(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'result.tsv'
            header = 'test\tresult\tdetail\n'
            path.write_text(header + 'case-a\tFAIL\toriginal failure\n')
            with self.assertRaises(ValueError):
                gate.suite_rows(path, 1)
            with path.open('a') as out:
                out.write('# complete\n')
            self.assertEqual(gate.suite_rows(path, 1), {'FAIL': 1})
            with self.assertRaises(ValueError):
                gate.suite_rows(path, 2)
            path.write_text(header + 'case-a\tPASS\t\ncase-a\tPASS\t\n# complete\n')
            with self.assertRaises(ValueError):
                gate.suite_rows(path, 2)
            root = path.with_suffix('.json')
            root.write_text(json.dumps({'complete': True, 'rows': [{'case': 'acl', 'result': 'NOTRUN'}]}))
            self.assertEqual(gate.suite_rows(root, 1), {'NOTRUN': 1})

    def test_precedence_failure_incomplete_and_closure(self):
        report = good_report()
        self.assertEqual(gate.verdict('combined-low', report)[0], 'PASS')
        report['suites'].pop('peer')
        self.assertEqual(gate.verdict('combined-low', report)[0], 'INCOMPLETE')
        report['suites']['root'] = {'PASS': 55, 'SKIP': 4}
        self.assertEqual(gate.verdict('combined-low', report)[0], 'INCOMPLETE')
        report['suites']['basic-a'] = {'PASS': 223, 'FAIL': 1}
        self.assertEqual(gate.verdict('combined-low', report)[0], 'FAIL')
        self.assertEqual(gate.verdict('default', dict(good_report('default'), closure=False))[0], 'FAIL')
        self.assertEqual(gate.verdict('default', dict(good_report('default'), background_failed=True))[0], 'FAIL')

    def test_composed_receipts_preserve_a_strict_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            report = good_report()
            for suite, selected in gate.COUNTS.items():
                rows = [dict(case=f'{suite}-{i}', result='PASS', detail='', seconds=.01)
                        for i in range(selected)]
                if suite == 'root':
                    rows[0].update(result='FAIL', detail='non-owner creation succeeded')
                if suite == 'identity':
                    rows[-1].update(result='NOTRUN', detail='POSIX ACL unsupported errno=95')
                if suite in ('root', 'identity'):
                    name = path / f'{suite}.json'
                    payload = dict(complete=True, rows=rows)
                    if suite == 'identity':
                        payload['selected'] = selected
                    else:
                        payload.update(legacy=29, additional=33, counts={'PASS': 61, 'FAIL': 1})
                    name.write_text(json.dumps(payload))
                else:
                    name = path / f'{suite}.tsv'
                    lines = [f'# {suite} host=fixture', 'test\tresult\tdetail']
                    lines.extend(f'{row["case"]}\t{row["result"]}\t{row["detail"]}' for row in rows)
                    lines.extend([f'# summary pass={selected} fail=0 skip=0 total={selected}', '# complete'])
                    name.write_text('\n'.join(lines) + '\n')
                report['suites'][suite] = gate.suite_rows(name, selected)
            self.assertEqual(sum(sum(counts.values()) for counts in report['suites'].values()), 665)
            self.assertEqual(gate.verdict('combined-low', report)[0], 'FAIL')
            report['suites']['root'] = {'PASS': 62}
            self.assertEqual(gate.verdict('combined-low', report)[0], 'INCOMPLETE')
            report['suites']['identity'] = {'PASS': 29}
            self.assertEqual(gate.verdict('combined-low', report)[0], 'PASS')
            report['pressure_source']['pid'] += 1
            self.assertEqual(gate.verdict('combined-low', report)[0], 'INCOMPLETE')

    def test_resources_are_scoped_by_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'owned'
            proc = Path(tmp) / 'proc'
            proc.mkdir()
            (proc / 'mounts').write_text(f'efs {work}/a fuse rw 0 0\nefs {work}-other/b fuse rw 0 0\n')
            child = proc / '55555'
            child.mkdir()
            (child / 'cmdline').write_bytes(f'efs-fuse\0{work}/a\0'.encode())
            (child / 'stat').write_text('55555 (fake) S ' + '0 ' * 18 + '123')
            self.assertEqual(gate.remaining_resources(work, proc), ([str(work / 'a')], [55555]))


if __name__ == '__main__':
    unittest.main()
