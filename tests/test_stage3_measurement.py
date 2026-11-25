#!/usr/bin/env python3
"""Source-bound fixture plus fail-closed accounting negative controls; no live gate."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('measurement', ROOT/'scripts/evidence/stage3/measurement.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Measurement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = m.produce()
        cls.rows = [json.loads(line) for line in cls.result['raw'].splitlines()]

    def reduce(self, rows):
        return m.reduce_stream(('\n'.join(json.dumps(r) for r in rows)+'\n').encode())

    def test_calls_are_not_commits(self):
        s = self.result['summary']
        self.assertEqual((s['calls'], s['accepted_proposals'], s['committed_entries']), (5, 4, 3))
        self.assertEqual(s['replica_apply_callbacks'], 9)
        self.assertEqual(s['refused_calls'], 1)
        self.assertEqual(s['accepted_without_observed_commit'], 1)
        self.assertIsNone(s['per_file_histogram'])
        self.assertIsNone(s['writer_blocked_rounds'])
        self.assertTrue(all(v == 'NOTRUN' for v in self.result['metadata']['live_gates'].values()))

    def test_producer_feeds_existing_analyzers(self):
        s = self.result['summary']
        self.assertEqual(s['p3j_model']['singleton_entries'], 2)
        self.assertEqual(s['p3j_model']['modeled_entries'], 1)
        self.assertEqual(s['phases']['phases']['persist']['interval_mean_us'], 20)
        self.assertEqual(s['phases']['phases']['commit_apply']['interval_mean_us'], 50)
        self.assertIsNone(s['phases']['handoff_latency_us'])
        self.assertIsNone(s['phases']['interval_quantiles_us'])

    def test_loss_every_record_and_trailing(self):
        for i in range(len(self.rows)):
            with self.subTest(removed=i), self.assertRaises(ValueError):
                self.reduce(self.rows[:i]+self.rows[i+1:])
        with self.assertRaises(ValueError):
            self.reduce(self.rows+self.rows[:1])

    def test_reordering_and_duplicate(self):
        rows = copy.deepcopy(self.rows)
        rows[1], rows[2] = rows[2], rows[1]
        with self.assertRaises(ValueError): self.reduce(rows)
        with self.assertRaises(ValueError): self.reduce(self.rows[:2]+self.rows[1:])

    def test_dropped_and_overflow(self):
        rows = copy.deepcopy(self.rows); rows[-1]['dropped'] = 1
        with self.assertRaises(ValueError): self.reduce(rows)
        with self.assertRaises(ValueError): m.reduce_stream(b' '*(m.LIMIT+1))

    def test_conflicting_commit_and_fabricated_proposal(self):
        for kind in ('apply', 'proposed'):
            rows = copy.deepcopy(self.rows)
            next(r for r in rows if r.get('kind') == kind)['term'] += 1
            with self.assertRaises(ValueError): self.reduce(rows)

    def test_window_boundary(self):
        rows = copy.deepcopy(self.rows)
        next(r for r in rows if r.get('control') == 'window_close')['window'] = 2
        with self.assertRaises(ValueError): self.reduce(rows)
        rows = copy.deepcopy(self.rows)
        next(r for r in rows if r.get('kind') == 'call')['kind'] = 'arrival'
        with self.assertRaises(ValueError): self.reduce(rows)

    def test_phase_reset(self):
        rows = copy.deepcopy(self.rows)
        phase = [r for r in rows if 'phase' in r]
        phase[1]['phase'] = phase[0]['phase']
        with self.assertRaises(ValueError): self.reduce(rows)

    def test_j_cohort_boundaries(self):
        row = dict(group=0, session='a', epoch=1, seq=1)
        for key, value in [('group', 1), ('session', 'b'), ('epoch', 2), ('seq', 1)]:
            other = dict(row, seq=2); other[key] = value
            self.assertEqual(m.windows.summarize(dict(mib=1, windows=[[row, other]]))['modeled_entries'], 2)
        self.assertEqual(m.windows.summarize(dict(mib=1, windows=[[row], [dict(row, seq=2)]]))['modeled_entries'], 2)
        self.assertEqual(m.windows.summarize(dict(mib=1, windows=[[dict(row, seq=i) for i in range(33)]]))['modeled_entries'], 2)


if __name__ == '__main__':
    unittest.main()
