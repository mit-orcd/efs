#!/usr/bin/env python3
"""P3-G measurement accounting: resets and cumulative percentiles fail closed."""
import importlib.util
from pathlib import Path
import unittest
p = Path(__file__).resolve().parents[1]/'scripts/evidence/measurement/stage3_round_phases.py'
spec = importlib.util.spec_from_file_location('round_phases', p)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class Phases(unittest.TestCase):
    def test_interval(self):
        r = m.summarize(['write-phase-prof mono_us=1 arc_fallback=0 persist=2/20/12/15/15/15',
                         'write-phase-prof mono_us=2 arc_fallback=0 persist=4/100/60/31/63/63 commit_apply=1/90/90/127/127/127'])
        self.assertEqual(r['phases']['persist']['interval_mean_us'], 40)
        self.assertEqual(r['phases']['commit_apply']['interval_n'], 1)
        self.assertIsNone(r['handoff_latency_us'])
        self.assertIsNone(r['interval_quantiles_us'])
        self.assertEqual(r['phases']['persist']['cumulative_quantile_upper_us'], [31,63,63])
    def test_reset(self):
        a = 'write-phase-prof mono_us=1 arc_fallback=0 persist=2/20/12/15/15/15'
        for b in [a, 'write-phase-prof mono_us=2 arc_fallback=0 persist=1/10/10/15/15/15',
                  'write-phase-prof mono_us=2 arc_fallback=0']:
            with self.assertRaises(ValueError): m.summarize([a,b])
    def test_bounds(self):
        with self.assertRaises(ValueError): m.summarize(['']*17)
        self.assertEqual(m.summarize([])['verdict'], 'NOTRUN')
    def test_single(self):
        r=m.summarize(['write-phase-prof mono_us=1 arc_fallback=0 persist=2/20/12/15/15/15'])
        self.assertNotIn('interval_mean_us',r['phases']['persist'])

if __name__ == '__main__': unittest.main()
