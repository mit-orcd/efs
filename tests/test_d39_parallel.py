#!/usr/bin/env python3
"""D39 bounded workers preserve case selection, traces, checks and failures."""
import contextlib
import io
import multiprocessing
import os
import unittest
from unittest.mock import patch

import test_d39_model as D
import d39_model as M


def trace_case(case):
    seed, n = case
    selected, events, checks = [], [], []
    step, note, check = M.Cluster.step, M.Monitor.note, M.Monitor.check
    def record_step(c, t):
        selected.append((c.seq, t.node_id, t.name, t.stage))
        return step(c, t)
    def record_note(m, *args):
        result = note(m, *args)
        events.append(repr(m.events[-1]))
        return result
    def record_check(m):
        checks.append(m.c.seq)
        return check(m)
    with patch.object(M.Frame, '_ids', 0), patch.object(M.Op, '_ids', 0), \
            patch.object(M.Cluster, 'step', record_step), \
            patch.object(M.Monitor, 'note', record_note), \
            patch.object(M.Monitor, 'check', record_check):
        # A small independent fixture; the real D39 gate retains its full defaults.
        counters = M.random_search(seed, n, steps=30)
    return selected, events, checks, counters


def identity_case(case):
    return case, os.getpid()


def failed_case(case):
    raise RuntimeError('injected child failure')


def crashed_case(case):
    os._exit(7)


class Parallel(unittest.TestCase):
    def test_exact_serial_parallel_model_equivalence(self):
        cases = [(0, 3), (1, 4)]
        expected = [trace_case(case) for case in cases]
        self.assertEqual(D.collect_cases(cases, 3, trace_case), expected)
        self.assertTrue(all(result[0] and result[1] and result[2] for result in expected))

    def test_bounded_children_and_order(self):
        cases = list(range(12))
        results = D.collect_cases(cases, 3, identity_case)
        self.assertEqual([case for case, _ in results], cases)
        pids = {pid for _, pid in results}
        self.assertNotIn(os.getpid(), pids)
        self.assertLessEqual(len(pids), 3)
        self.assertFalse(pids & {p.pid for p in multiprocessing.active_children()})

    def test_outer_slot_cap_bounds_actual_children(self):
        for cap in ('1', '2'):
            with patch.dict(os.environ, {'EFS_TEST_JOBS': cap}):
                self.assertEqual(D.effective_workers(3), int(cap))
                with patch.object(D, 'ProcessPoolExecutor', wraps=D.ProcessPoolExecutor) as pool:
                    results = D.collect_cases(list(range(12)), 3, identity_case)
                pool.assert_called_once_with(max_workers=int(cap))
            self.assertLessEqual(len({pid for _, pid in results}), int(cap))
            self.assertTrue(all(pid != os.getpid() for _, pid in results))
        with patch.dict(os.environ, clear=True):
            self.assertEqual(D.effective_workers(3), 3)

    def test_invalid_outer_slot_cap_fails_closed(self):
        for cap in ('0', '-1', 'invalid', ''):
            with patch.dict(os.environ, {'EFS_TEST_JOBS': cap}):
                with self.assertRaises((ValueError, AssertionError)):
                    D.collect_cases([0], 3, identity_case)
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(D.main(['--workers', '3', '-k', 'no_such_test']), 1)
                self.assertIn('FAIL D39 worker pool', output.getvalue())

    def test_child_exception_and_crash_propagate_and_reap(self):
        before = {p.pid for p in multiprocessing.active_children()}
        for runner in (failed_case, crashed_case):
            with self.assertRaises(Exception):
                D.collect_cases([0], 3, runner)
            self.assertEqual({p.pid for p in multiprocessing.active_children()}, before)
        with patch.object(D, 'parallel_tests', side_effect=RuntimeError('child failed')), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(D.main(['--workers', '3', '-k', 'no_such_test']), 1)
        self.assertIn('FAIL D39 worker pool', output.getvalue())

    def test_dispatch_union_and_missing_duplicate_refusal(self):
        visited = []
        def collect(cases, workers):
            self.assertEqual(workers, 3)
            visited.extend(cases)
            return [dict(case=case, output='', error=None, seconds=0,
                         totals=dict(runs=3, faults=0, ops=0, restarts=0,
                                     handoffs=0, stale=0, busy=0)) for case in cases]
        def run(shard):
            visited.clear()
            with patch.object(D, 'SHARD', shard), patch.object(D, 'SEEDS', 30), \
                    patch.object(D, 'collect_cases', collect), \
                    contextlib.redirect_stdout(io.StringIO()):
                selected = D.selected_tests(None)
                self.assertEqual(D.parallel_tests(selected, 3), (len(selected), 0))
            self.assertEqual(len(visited), len(set(visited)))
            return list(visited)
        # Selection and non-divisible seed bounds remain identical for both
        # execution paths, including empty random slices and unmatched -k.
        for seeds in (0, 2, 7):
            for selector in ('random_interleavings', 'neg_', 'growth', 'no_such_test'):
                shard_cases = []
                with patch.object(D, 'SEEDS', seeds):
                    for shard in ((0, 1), (0, 3), (1, 3), (2, 3)):
                        visited.clear()
                        with patch.object(D, 'SHARD', shard), \
                                patch.object(D, 'collect_cases', collect), \
                                contextlib.redirect_stdout(io.StringIO()):
                            selected = D.selected_tests(selector)
                            self.assertEqual(D.parallel_tests(selected, 3), (len(selected), 0))
                        if shard[1] == 1:
                            serial_cases = list(visited)
                        else:
                            shard_cases.extend(visited)
                self.assertCountEqual(shard_cases, serial_cases)
        expected = run((0, 1))
        combined = [case for i in range(3) for case in run((i, 3))]
        self.assertCountEqual(combined, expected)
        random_idx = D.TESTS.index(D.random_interleavings)
        self.assertEqual(sorted(seed for idx, seed in combined if idx == random_idx), list(range(30)))
        ordinary = [idx for idx, seed in combined if seed is None]
        self.assertEqual(len(ordinary), len(D.TESTS)-1)
        self.assertEqual(sum(D.TESTS[idx].__name__.startswith('neg_') for idx in ordinary),
                         sum(fn.__name__.startswith('neg_') for fn in D.TESTS))
        with patch.object(D, 'SHARD', (0, 1)):
            selected = D.selected_tests('random_interleavings')
            valid = collect([(random_idx, seed) for seed in range(30)], 3)
            for bad in (valid[:-1], valid+[valid[0]]):
                with patch.object(D, 'collect_cases', return_value=bad), self.assertRaises(AssertionError):
                    D.parallel_tests(selected, 3)
        def bad_test():
            raise AssertionError('injected model failure')
        with patch.object(D, 'TESTS', [bad_test]):
            self.assertIn('injected model failure', D.execute_case((0, None))['error'])


if __name__ == '__main__':
    unittest.main()
