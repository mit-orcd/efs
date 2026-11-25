#!/usr/bin/env python3
"""scripts/candidate_run.py: the plan covers every FIXED or VERIFY K row exactly once and names only commands
and tests that exist in the tree; the driver's verdicts (pass, fail, missing command, resume, recipe tests)
with stub commands."""
import contextlib
import importlib.util
import io
import subprocess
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


def qualify_gates(root):
    """Gate names of the loopback-3 topology, from `qualify.py plan`."""
    out = subprocess.run([sys.executable, str(root / 'scripts/qualify.py'), 'plan', '--matrix', str(root / 'scripts/qualify_matrix.json'),
                          '--topology', 'loopback-3'], capture_output=True, text=True).stdout
    return set(re.search(r'gates \(\d+\): (.*)', out)[1].split(', '))


def plan_errors(root, plan, groups, gate_names=None):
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
        if r['tier'] == 'a' and r['groups'] == 'G' and r['tests'] == '-':
            errors.append(f'{r["row"]}: tier a with only G and no recipe test has no evidence')
        cells = [g for g in r['groups'].split(',') if re.fullmatch(r'Q\d[TR]', g)]
        if cells and r['gates'] == '-':
            errors.append(f'{r["row"]}: Q cells but no gates')
        if gate_names is not None and r['gates'] != '-':
            for item in r['gates'].split(';'):
                errors += [f'{r["row"]}: gate {x} is not a qualify gate' for x in item.partition('=')[2].split('+') if x not in gate_names]
    for g in gr.values():
        for path in re.findall(r'(?<![\w/])((?:scripts|tests)/[\w./-]+\.(?:py|sh|cmds))', g['command']):
            if not (root / path).is_file():
                errors.append(f'group {g["group"]}: {path} does not exist')
    return errors


class Plan(unittest.TestCase):
    def test_tree(self):
        self.assertEqual(plan_errors(ROOT, ROOT / 'scripts/candidate_plan.tsv', ROOT / 'scripts/candidate_groups.tsv', qualify_gates(ROOT)), [])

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
            (d / 'g.tsv').write_text('group\ttransport\tmembers\twall_min\ttimeout_s\tproof\tcommand\nG\ttcp\t3\t1\t9\t-\ttrue\nX\ttcp\t3\t1\t9\t-\tpython3 scripts/nope.py\n')
            head = 'row\ttier\tgroups\ttests\tgates\ttransport\tmembers\twall_min\n'
            (d / 'p.tsv').write_text(head + 'K001\tb\tG\ttest_a\t-\ttcp\t3\t1\n')
            self.assertEqual(plan_errors(d, d / 'p.tsv', d / 'g.tsv'),
                             ['K002: no plan line', 'group X: scripts/nope.py does not exist'])
            (d / 'p.tsv').write_text(head + 'K001\ta\tG\t-\t-\ttcp\t3\t1\nK002\ta\tQ3T\t-\t-\ttcp\t3\t1\n')
            self.assertEqual(plan_errors(d, d / 'p.tsv', d / 'g.tsv')[:2],
                             ['K001: tier a with only G and no recipe test has no evidence', 'K002: group Q3T is not in the groups file'])
            (d / 'p.tsv').write_text(head + 'K001\tb\tG\ttest_a\t-\ttcp\t3\t1\nK001\tb\tG\ttest_a\t-\ttcp\t3\t1\nK002\ta\tZ\t-\t-\ttcp\t3\t1\n'
                                     'K003\tb\tG\ttest_gone\t-\ttcp\t3\t1\n')
            errs = plan_errors(d, d / 'p.tsv', d / 'g.tsv')
            for want in ('K001: 2 plan lines', 'K002: group Z is not in the groups file', 'K003: test test_gone not in the tree'):
                self.assertIn(want, errs)




SHA = 'a' * 40
GROUPS = [  # group, transport, timeout_s, proof, command
    ('G', 'tcp', 30, '-', 'cp {DIR}/mt/timings.tsv {DIR}/mt/summary.txt .'),
    ('OK', 'tcp', 30, '-', 'echo x >> {DIR}/count'),
    ('BAD', 'tcp', 30, '-', 'echo run >> {DIR}/badcount; echo boom; exit 4'),
    ('GONE', 'tcp', 30, '-', 'no-such-command-s6'),
    ('NR', 'tcp', 30, '-', 'echo "NOTRUN: no fuse"'),
    ('NR3', 'tcp', 30, '-', 'exit 3'),
    ('HANG', 'tcp', 1, '-', 'sleep 60'),
    ('RD', 'rdma', 30, '-', 'true'),
    ('PR', 'tcp', 30, 'rdma-seen', 'echo tcp only'),
    ('FLAKY', 'tcp', 30, '-', 'n=$(cat {DIR}/flaky 2>/dev/null | wc -l); echo x >> {DIR}/flaky; [ "$n" -ge 1 ]'),
    ('Q3T', 'tcp', 30, '-', 'mkdir -p {DIR}/q3t/o; echo \'{"gates":[{"gate":"g1","verdict":"PASS"},{"gate":"g2","verdict":"NOTRUN"}]}\' > {DIR}/q3t/o/run.json; exit 3'),
    ('LOG', 'any', 60, '-', '@scan candidate-gone'),
]
PLAN = [  # row, tier, groups, tests, gates
    ('K001', 'a', 'OK', '-', '-'), ('K002', 'a', 'BAD', '-', '-'), ('K003', 'a', 'GONE', '-', '-'), ('K004', 'a', 'RD', '-', '-'),
    ('K005', 'a', 'OK,BAD', '-', '-'), ('K006', 'c', '-', '-', '-'), ('K007', 'b', 'G', 'test_raft,test_bad,test_slow', '-'),
    ('K008', 'b', 'G', 'test_missing', '-'), ('K009', 'a', 'NR', '-', '-'), ('K010', 'a', 'NR3', '-', '-'), ('K011', 'a', 'HANG', '-', '-'),
    ('K012', 'a', 'Q3T', '-', '*=g1'), ('K013', 'a', 'Q3T', '-', '*=g1+g2'), ('K014', 'a', 'PR', '-', '-'), ('K015', 'a', 'FLAKY', '-', '-'),
    ('K016', 'a', 'LOG', '-', '-'), ('K017', 'a', 'G', '-', '-'), ('K018', 'b', 'G', 'test_raft', '-'),
]


class Driver(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(prefix='efs-candidate-run-')
        self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name)
        self.src = self.d / 'src'
        self.src.mkdir()
        self.stub_efsd(SHA)
        (self.d / 'groups.tsv').write_text('group\ttransport\tmembers\twall_min\ttimeout_s\tproof\tcommand\n' + ''.join(
            f'{g}\t{t}\t3\t1\t{to}\t{pr}\t{c}\n' for g, t, to, pr, c in GROUPS))
        (self.d / 'plan.tsv').write_text('row\ttier\tgroups\ttests\tgates\ttransport\tmembers\twall_min\n' + ''.join(
            '\t'.join(r) + '\ttcp\t3\t1\n' for r in PLAN))
        self.mt = self.d / 'out' / 'mt'
        self.out = self.d / 'out'
        self.fixture(self.d / 'mtsrc', SHA)

    def stub_efsd(self, sha):
        (self.src / 'efsd').write_text(f'#!/bin/sh\necho "efsd {sha} (branch main)"\n')
        (self.src / 'efsd').chmod(0o755)

    def fixture(self, mt, sha):
        """A make test result: test_raft passes (test_raft_store is another test), test_bad fails, test_slow is NOTRUN."""
        mt.mkdir(exist_ok=True)
        (mt / 'timings.tsv').write_text('index\tseconds\trc\tcommand\tbudget\n0\t2.0\t0\t./tests/test_raft\t\n'
                                        '1\t3.0\t1\tpython3 tests/test_bad.py\t\n2\t1.0\t0\t./tests/test_raft_store\t\n')
        (mt / 'summary.txt').write_text('TOTAL 3 FAIL 1 NOTRUN 1 STATUS FAIL (6s)\n1\t1\tpython3 tests/test_bad.py\tx\t\n'
                                        'NOTRUN\t5\tpython3 tests/test_slow.py\tno rdma\n')
        (mt / 'commit').write_text(sha + '\n')

    def go(self, *extra, sha=SHA, out=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = cr.main(['--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--src', str(self.src),
                          '--faults', str(self.src), '--sha', sha, '--dir', str(out or self.out), *extra])
        return rc, buf.getvalue()

    def prepare(self):
        """G's command copies this fixture into the tree, as make_test_summary.sh would."""
        self.out.mkdir(exist_ok=True)
        self.fixture(self.out / 'mt', SHA)

    def verdicts(self, out=None):
        return {r['row']: r for r in cr.table((out or self.out) / 'results.tsv')}

    def test_verdicts_resume_rerun(self):
        self.prepare()
        rc, text = self.go()
        self.assertEqual(rc, 1)
        v = self.verdicts()
        want = dict(K001='PASS', K002='FAIL', K003='FAIL', K004='NOTRUN', K005='FAIL', K006='NOTRUN', K007='FAIL', K008='NOTRUN',
                    K009='NOTRUN', K010='NOTRUN', K011='FAIL', K012='PASS', K013='NOTRUN', K014='NOTRUN', K015='FAIL', K016='PASS',
                    K017='NOTRUN', K018='PASS')
        self.assertEqual({k: x['verdict'] for k, x in v.items()}, want)
        why = {k: x['reason'] for k, x in v.items()}
        self.assertIn('rc 4', why['K002'])
        self.assertIn('command not found', why['K003'])
        self.assertIn('needs a rdma host', why['K004'])
        self.assertIn('no command', why['K006'])
        self.assertIn('test_bad rc 1', why['K007'])  # test_raft passes; test_raft_store is a different test
        self.assertIn('not in the make test result', why['K008'])
        self.assertIn('NOTRUN line', why['K009'])
        self.assertIn('exit 3', why['K010'])
        self.assertIn('TIMEOUT', why['K011'])
        self.assertIn('gate g2 NOTRUN', why['K013'])  # exit 3 of the Q cell does not decide; its own gates do
        self.assertIn('never matches', why['K014'])
        self.assertIn('no evidence', why['K017'])
        self.assertEqual((self.out / 'count').read_text(), 'x\n')
        sums = (self.out / 'SHA256SUMS').read_text()
        self.assertIn('logs/OK.1.log', sums)
        self.assertNotIn('q3t/o', sums)
        self.assertIn(SHA, (self.out / 'results.md').read_text())
        self.go()  # resume: nothing runs again, a failed group is not retried
        self.assertEqual((self.out / 'badcount').read_text(), 'run\n')
        self.assertEqual((self.out / 'count').read_text(), 'x\n')
        self.go('--rerun', '--groups', 'BAD,FLAKY')  # a rerun adds an attempt and keeps the first
        self.assertEqual((self.out / 'badcount').read_text(), 'run\nrun\n')
        att = [(r['group'], r['attempt'], r['verdict']) for r in cr.table(self.out / 'groups.tsv') if r['group'] in ('BAD', 'FLAKY')]
        self.assertEqual(att, [('BAD', '1', 'FAIL'), ('FLAKY', '1', 'FAIL'), ('BAD', '2', 'FAIL'), ('FLAKY', '2', 'PASS')])
        self.assertTrue((self.out / 'logs/BAD.1.log').is_file() and (self.out / 'logs/BAD.2.log').is_file())
        v = self.verdicts()
        self.assertEqual(v['K015']['verdict'], 'PASS')
        self.assertIn('RERUN: passed on attempt 2 after FAIL on attempt 1', v['K015']['reason'])

    def test_log_scan(self):
        self.out.mkdir()
        self.go('--rows', 'K016')
        self.assertIn('no group log', self.verdicts()['K016']['reason'])  # nothing to scan is not a pass
        self.go('--rows', 'K001,K016')
        self.assertEqual(self.verdicts()['K016']['verdict'], 'PASS')
        (self.out / 'logs' / 'OK.1.log').write_text('candidate-gone x\n')
        self.go('--rows', 'K016')
        self.assertEqual(self.verdicts()['K016']['verdict'], 'FAIL')

    def test_stale_and_failed_g(self):
        """A failed G leaves the recipe rows NOTRUN; a stale timings.tsv in the tree never answers."""
        self.fixture(self.src, SHA)  # stale files in the tree: G's command below produces nothing
        lines = (self.d / 'groups.tsv').read_text().replace('cp {DIR}/mt/timings.tsv {DIR}/mt/summary.txt .', 'exit 2')
        (self.d / 'groups.tsv').write_text(lines)
        self.go('--rows', 'K007,K018')
        v = self.verdicts()
        self.assertEqual((v['K007']['verdict'], v['K018']['verdict']), ('NOTRUN', 'NOTRUN'))
        self.assertIn('G rc 2', v['K018']['reason'])
        self.assertFalse((self.src / 'timings.tsv').exists())

    def test_make_test_dir_needs_the_commit(self):
        mt = self.d / 'given'
        self.fixture(mt, SHA)
        self.assertIn('| K018 | PASS |', self.go('--dry', '--rows', 'K018', '--make-test', str(mt))[1])
        self.fixture(mt, 'b' * 40)
        self.assertIn('| K018 | NOTRUN | test_raft: make test result in', self.go('--dry', '--rows', 'K018', '--make-test', str(mt))[1])

    def test_commit_identity_and_arguments(self):
        self.prepare()
        self.go('--rows', 'K001')
        with self.assertRaises(SystemExit):  # another commit: no resume across commits
            self.go('--rows', 'K001', sha='c' * 40)
        self.stub_efsd('b' * 40)
        with self.assertRaises(SystemExit):  # the tree is not the candidate
            self.go('--rows', 'K001', out=self.d / 'other')
        with self.assertRaises(SystemExit):  # inside a Git tree
            self.go('--dry', out=ROOT / 'no-such-dir')
        with self.assertRaises(SystemExit):
            self.go('--rows', 'K001', '--transport', 'rdma')

    def test_merge_keeps_a_foreign_fail(self):
        self.prepare()
        other = self.d / 'other'
        other.mkdir()
        (other / 'groups.tsv').write_text(cr.ATTEMPT_HEAD + f'OK\t1\t{SHA}\tdone\t1\t1.0\tlogs/OK.1.log\tFAIL\trc 1\n')
        self.go('--rows', 'K001', '--merge', str(other))
        v = self.verdicts()['K001']
        self.assertEqual(v['verdict'], 'FAIL')
        self.assertIn('another source passed', v['reason'])
        (other / 'groups.tsv').write_text((other / 'groups.tsv').read_text().replace(SHA, 'd' * 40))
        with self.assertRaises(SystemExit):  # another host's run of another commit
            self.go('--rows', 'K001', '--merge', str(other))

    def test_dry_and_list_run_nothing(self):
        self.assertEqual(self.go('--dry')[0], 0)
        self.assertFalse(self.out.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cr.main(['--list', '--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--rows', 'K002']), 0)


if __name__ == '__main__':
    unittest.main()
