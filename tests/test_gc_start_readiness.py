#!/usr/bin/env python3
"""Exercise the live harness startup functions without launching a fixture."""
import ast
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, MagicMock

SOURCE = Path(__file__).parent / 'live/gc_reclamation.py'


class Options(SimpleNamespace):
    def __getattr__(self, name):
        return False


def functions(source):
    tree = ast.parse(source)
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                and node.name in ('start', 'serving', 'formed_status', 'restart_grace', 'recovery_fsync_ready')]
    namespace = {'re': re}
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(SOURCE), 'exec'), namespace)
    return namespace


class StartupReadiness(unittest.TestCase):
    def run_start(self, *, fresh=False, expiry=False, follower=False, prefer=False,
                  reports=None):
        ns = functions(SOURCE.read_text())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            processes = []
            def launch(*args, **kwargs):
                proc = Mock()
                proc.poll.return_value = None
                processes.append(proc)
                return proc
            subprocess = SimpleNamespace(Popen=launch, run=Mock())
            subprocess.run.side_effect = [SimpleNamespace(stdout=text) for text in
                                         (reports or [self.report()])]
            waits = []
            def wait(predicate, label, seconds):
                waits.append((label, seconds))
                # Simulate bounded polling: fixtures supply at most three probes.
                for _ in range(3):
                    if predicate():
                        return
                raise AssertionError(label + ' timed out')
            sleep = Mock()
            handles = []
            ns.update(os=SimpleNamespace(path=SimpleNamespace(join=os.path.join,exists=lambda p:True)),  # K498: stores already founded
                      a=Options(port=19000, storage_roots=1, fixture_quota='1G',
                                expiry=expiry, kv_wal_persistence_only=follower),
                      roots=[root / str(i) for i in range(4)],
                      joined=set() if fresh else {1, 2, 3}, source=root, work=root,
                      handles=handles, servers=[], env={}, subprocess=subprocess,
                      socket=SimpleNamespace(create_connection=MagicMock()),
                      time=SimpleNamespace(sleep=sleep), wait=wait, restart_grace=Mock(),
                      place_single_host=Mock())
            try:
                ns['start'](prefer_single_host=prefer)
            finally:
                for handle in handles:
                    handle.close()
            return waits, sleep.call_args_list, ns['restart_grace'].call_count

    @staticmethod
    def report(groups='2/2', members='4/4'):
        return '  leaders: '+groups+' groups on 2 distinct node(s); '+members+' members reported\n'

    @staticmethod
    def recovered(state='verified'):
        return ''.join('127.0.0.1:%d: window 10 ms / 1 MiB\n  root: async\n  recovery %s 1 ms\n' % (19000+i,state) for i in range(4))

    def test_ordinary_restart_uses_bounded_grace(self):
        waits, sleeps, calls = self.run_start()
        self.assertEqual(calls, 1)
        self.assertEqual(sleeps, [])

    def grace(self, reports, probe_seconds=0, recovery=None):
        ns = functions(SOURCE.read_text())
        now = [0.0]
        sleeps, timeouts = [], []
        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds
        def run(*args, **kwargs):
            timeouts.append(kwargs['timeout'])
            now[0] += min(probe_seconds, kwargs['timeout'])
            if args[0][1]=='sync-status':
                self.assertEqual(args[0][2:], ['127.0.0.1:'+str(19000+i) for i in range(4)])
                result = (0,self.recovered()) if recovery is None else recovery
            else:
                result = reports[min(len(timeouts)-1, len(reports)-1)]
            if isinstance(result, Exception):
                raise result
            return SimpleNamespace(returncode=result[0], stdout=result[1])
        import subprocess
        ns.update(time=SimpleNamespace(monotonic=lambda: now[0], sleep=sleep),
                  subprocess=SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired),
                  source=Path('/unused'), env={}, a=Options(port=19000), roots=range(4))
        ns['restart_grace']()
        return now[0], sleeps, timeouts

    def test_ready_returns_without_settling_sleep(self):
        elapsed, sleeps, timeouts = self.grace([(0, self.report())])
        self.assertEqual((elapsed, sleeps, timeouts), (0, [], [3,3]))

    def test_unproven_readiness_retains_original_grace(self):
        import subprocess
        for result in [(0, self.report('0/0')), (0, self.report('1/2')),
                       (0, self.report(members='3/4')), (1, self.report()),
                       OSError('unreachable'), subprocess.TimeoutExpired('status', 3)]:
            with self.subTest(result=result):
                elapsed, sleeps, timeouts = self.grace([result])
                self.assertEqual(elapsed, 3)
                self.assertTrue(all(0 < timeout <= 3 for timeout in timeouts))
                self.assertEqual(sum(sleeps), 3)

    def test_formed_but_unverified_roots_keep_original_grace(self):
        import subprocess
        verified=self.recovered()
        for recovery in [(0,self.recovered('running')), (0,self.recovered('none')),
                         (0,verified.replace('19003','19004')),
                         (0,verified.replace('  root: async','  root: async ERROR(barrier failure)',1)),
                         (0,verified.replace('  root: async','  root: async\n    recovery uncertain: fenced',1)),
                         (0,''), (1,verified), OSError('root probe failed'),
                         subprocess.TimeoutExpired('sync-status',3)]:
            with self.subTest(recovery=recovery):
                elapsed, sleeps, timeouts = self.grace([(0,self.report())], recovery=recovery)
                self.assertEqual(elapsed,3)
                self.assertEqual(sum(sleeps),3)
                self.assertTrue(all(0<timeout<=3 for timeout in timeouts))

    def test_both_probes_share_one_deadline(self):
        elapsed, sleeps, timeouts = self.grace([(0,self.report())], probe_seconds=2)
        self.assertEqual((elapsed,sleeps,timeouts),(3,[],[3,1]))
        elapsed, sleeps, timeouts = self.grace([(0,self.report())], probe_seconds=3)
        self.assertEqual((elapsed,sleeps,timeouts),(3,[],[3]))

    def test_probe_cost_uses_remaining_grace(self):
        elapsed, sleeps, timeouts = self.grace([(1, '')], probe_seconds=2)
        self.assertEqual(elapsed, 3)
        self.assertEqual(sleeps, [.25])
        self.assertEqual(timeouts, [3, .75])

    def test_becoming_ready_avoids_remaining_grace(self):
        elapsed, sleeps, _ = self.grace([(0, self.report('0/0')), (0, self.report())])
        self.assertEqual((elapsed, sleeps), (.25, [.25]))

    def test_fresh_preserves_formation_order(self):
        waits, sleeps, probes = self.run_start(fresh=True)
        self.assertEqual(probes, 0)
        self.assertEqual([call.args for call in sleeps], [(3,)])
        self.assertTrue(all('listening' in label for label, _ in waits))

    def test_expiry_keeps_existing_deadline(self):
        waits, sleeps, _ = self.run_start(expiry=True)
        self.assertEqual(waits[-1], ('restarted cluster serving', 60))
        self.assertEqual(sleeps, [])

    def test_preferred_restart_uses_checked_placement_without_fixed_sleep(self):
        waits, sleeps, probes = self.run_start(prefer=True)
        self.assertEqual(probes, 0)
        self.assertEqual(sleeps, [])
        self.assertEqual(len(waits),4)

    def test_intentional_placement_and_follower_waits_remain(self):
        waits, sleeps, probes = self.run_start(follower=True, prefer=True)
        self.assertEqual(probes, 0)
        self.assertEqual([call.args for call in sleeps], [(3,)])
        self.assertEqual([label for label, _ in waits],
                         ['node 1 listening', 'node 2 listening',
                          'node 4 listening', 'node 3 listening'])


if __name__ == '__main__':
    unittest.main()
