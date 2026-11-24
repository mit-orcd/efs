#!/usr/bin/env python3
"""scripts/candidate_run.py: the plan covers every FIXED or VERIFY K row exactly once and names only commands
and tests that exist in the tree; the driver's verdicts (pass, fail, missing command, resume, recipe tests)
with stub commands."""
import contextlib
import importlib.util
import io
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


reg = module('check_k_register', 'scripts/check_k_register.py')
cr = module('candidate_run', 'scripts/candidate_run.py')


def test_exists(name, root, makefile):
    """A recipe test name (test_x) is a file under tests/ or a binary the Makefile builds."""
    return any((root / d / f'{name}{e}').is_file() for d in ('tests', 'tests/faults', 'tests/live') for e in ('.py', '.c')) \
        or re.search(rf'tests/{re.escape(name)}(?![\w.])', makefile) is not None


def plan_errors(root, plan, groups):
    """Why the plan and group files do not match the tree under root (a list of messages)."""
    errors = []
    rows, gr = cr.load(plan, groups)
    _, krows = reg.read_rows(root / 'docs/status/k')
    owed = {f'K{n:03d}' for n, v in krows.items() if v[2] in ('FIXED', 'VERIFY')}
    count = {}
    for r in rows:
        count[r['row']] = count.get(r['row'], 0) + 1
    errors += [f'{k}: no plan line' for k in sorted(owed - set(count))]
    errors += [f'{k}: {n} plan lines' for k, n in sorted(count.items()) if n > 1]
    errors += [f'{k}: plan line for a row with no file' for k in sorted(set(count) - {f'K{n:03d}' for n in krows})]
    makefile = (root / 'Makefile').read_text()
    for r in rows:
        if r['tier'] not in ('a', 'b', 'c'):
            errors.append(f'{r["row"]}: tier {r["tier"]}')
        for g in filter(None, r['groups'].replace('-', '').split(',')):
            if g not in gr:
                errors.append(f'{r["row"]}: group {g} is not in the groups file')
        errors += [f'{r["row"]}: test {t} not in the tree'
                   for t in r['tests'].split(',') if t != '-' and not test_exists(t, root, makefile)]
        if r['tier'] == 'b' and r['tests'] == '-':
            errors.append(f'{r["row"]}: tier b names no test')
    for g in gr.values():
        for path in re.findall(r'(?<![\w/])((?:scripts|tests)/[\w./-]+\.(?:py|sh|cmds))', g['command']):
            if not (root / path).is_file():
                errors.append(f'group {g["group"]}: {path} does not exist')
    return errors


class Plan(unittest.TestCase):
    def test_tree(self):
        self.assertEqual(plan_errors(ROOT, ROOT / 'scripts/candidate_plan.tsv', ROOT / 'scripts/candidate_groups.tsv'), [])

    def test_negative_controls(self):
        with tempfile.TemporaryDirectory(prefix='efs-candidate-plan-') as d:
            d = Path(d)
            (d / 'docs/status/k').mkdir(parents=True)
            for n, st in ((1, 'FIXED'), (2, 'VERIFY'), (3, 'CLOSED')):
                (d / f'docs/status/k/K00{n}.md').write_text(
                    f'# K{n}: t\n\n- State: {st}\n- Blocks alpha: no\n- Kind: k\n\n'
                    + ('## Summary\n\n' + ''.join(f'- {x}: y\n' for x in reg.SUMMARY) + '\n' if st == 'VERIFY' else '') + '## Item\n\nx\n')
            (d / 'Makefile').write_text('')
            (d / 'tests').mkdir()
            (d / 'tests/test_a.py').write_text('')
            (d / 'g.tsv').write_text('group\ttransport\tmembers\twall_min\tcommand\nG\ttcp\t3\t1\ttrue\nX\ttcp\t3\t1\tpython3 scripts/nope.py\n')
            head = 'row\ttier\tgroups\ttests\ttransport\tmembers\twall_min\n'
            (d / 'p.tsv').write_text(head + 'K001\tb\tG\ttest_a\ttcp\t3\t1\n')
            self.assertEqual(plan_errors(d, d / 'p.tsv', d / 'g.tsv'),
                             ['K002: no plan line', 'group X: scripts/nope.py does not exist'])
            (d / 'p.tsv').write_text(head + 'K001\tb\tG\ttest_a\ttcp\t3\t1\nK001\tb\tG\ttest_a\ttcp\t3\t1\nK002\ta\tZ\t-\ttcp\t3\t1\n'
                                     'K003\tb\tG\ttest_gone\ttcp\t3\t1\n')
            errs = plan_errors(d, d / 'p.tsv', d / 'g.tsv')
            for want in ('K001: 2 plan lines', 'K002: group Z is not in the groups file', 'K003: test test_gone not in the tree'):
                self.assertIn(want, errs)


class Driver(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(prefix='efs-candidate-run-')
        self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name)
        (self.d / 'src').mkdir()
        (self.d / 'groups.tsv').write_text(
            'group\ttransport\tmembers\twall_min\tcommand\n'
            'G\ttcp\t3\t1\tcp {SHA}/timings.tsv {SHA}/summary.txt .\n'
            'OK\ttcp\t3\t1\techo x >> {DIR}/count\n'
            'BAD\ttcp\t3\t1\techo boom; exit 3\n'
            'GONE\ttcp\t3\t1\tno-such-command-s6\n'
            'RD\trdma\t3\t1\ttrue\n')
        (self.d / 'plan.tsv').write_text(
            'row\ttier\tgroups\ttests\ttransport\tmembers\twall_min\n'
            'K001\ta\tOK\t-\ttcp\t3\t1\nK002\ta\tBAD\t-\ttcp\t3\t1\nK003\ta\tGONE\t-\ttcp\t3\t1\n'
            'K004\ta\tRD\t-\trdma\t3\t1\nK005\ta\tOK,BAD\t-\ttcp\t3\t1\nK006\tc\t-\t-\ttcp\t0\t0\n'
            'K007\tb\tG\ttest_raft,test_bad,test_slow\ttcp\t3\t1\nK008\tb\tG\ttest_missing\ttcp\t3\t1\n')
        mt = self.d / 'mt'
        mt.mkdir()
        (mt / 'timings.tsv').write_text('index\tseconds\trc\tcommand\tbudget\n0\t2.0\t0\t./tests/test_raft\t\n'
                                        '1\t3.0\t1\tpython3 tests/test_bad.py\t\n2\t1.0\t0\t./tests/test_raft_store\t\n')
        (mt / 'summary.txt').write_text('TOTAL 3 FAIL 1 NOTRUN 1 STATUS FAIL (6s)\n1\t1\tpython3 tests/test_bad.py\tx\t\n'
                                        'NOTRUN\t5\tpython3 tests/test_slow.py\tno rdma\n')
        self.out = self.d / 'out'

    def run_driver(self, *extra):
        with contextlib.redirect_stdout(io.StringIO()):
            return cr.main(['--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--src', str(self.d / 'src'),
                        '--faults', str(self.d / 'src'), '--sha', str(self.d / 'mt'), '--dir', str(self.out), *extra])

    def verdicts(self):
        return {r['row']: r for r in cr.table(self.out / 'results.tsv')}

    def test_verdicts_and_resume(self):
        self.assertEqual(self.run_driver(), 1)  # a FAIL row makes the exit status 1
        v = self.verdicts()
        self.assertEqual({k: x['verdict'] for k, x in v.items()},
                         dict(K001='PASS', K002='FAIL', K003='FAIL', K004='NOTRUN', K005='FAIL', K006='NOTRUN',
                              K007='FAIL', K008='NOTRUN'))
        self.assertIn('rc 3', v['K002']['reason'])
        self.assertIn('rc 127', v['K003']['reason'])  # missing command
        self.assertIn('needs a rdma host', v['K004']['reason'])
        self.assertIn('no command', v['K006']['reason'])
        self.assertIn('test_bad rc 1', v['K007']['reason'])  # test_raft passes; test_raft_store is a different test
        self.assertIn('not in the make test result', v['K008']['reason'])
        self.assertEqual((self.out / 'count').read_text(), 'x\n')  # OK ran once for K001 and K005
        self.assertTrue((self.out / 'SHA256SUMS').is_file())
        self.assertIn('| K001 | PASS |', (self.out / 'results.md').read_text())
        (self.out / 'count').unlink()
        self.run_driver()  # resume: finished groups do not run again, failed ones are not retried
        self.assertFalse((self.out / 'count').exists())
        self.run_driver('--rerun', '--groups', 'OK')
        self.assertEqual((self.out / 'count').read_text(), 'x\n')

    def test_dry_and_list_run_nothing(self):
        self.assertEqual(self.run_driver('--dry'), 0)
        self.assertFalse(self.out.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cr.main(['--list', '--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--rows', 'K002']), 0)


if __name__ == '__main__':
    unittest.main()
