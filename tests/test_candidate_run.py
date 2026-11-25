#!/usr/bin/env python3
"""scripts/candidate_run.py: the plan covers every FIXED or VERIFY K row exactly once and names only commands
and tests that exist in the tree; the driver's verdicts (pass, fail, missing command, timeout, interrupt, recipe tests, combine)
with stub commands."""
import contextlib
import importlib.util
import io
import os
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
    rows, gr = cr.table(plan), {g['group']: g for g in cr.table(groups)}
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
            (d / 'g.tsv').write_text('group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\nG\ttcp\t3\t1\t9\tx\t-\ttrue\nX\ttcp\t3\t1\t9\tx\t-\tpython3 scripts/nope.py\n')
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
    ('G', 'tcp', 30, '-', 'cp {DIR}/../mt/timings.tsv {DIR}/../mt/summary.txt .'),
    ('OK', 'tcp', 30, '-', 'echo run >> {DIR}/count'),
    ('BAD', 'tcp', 30, '-', 'echo run >> {DIR}/badcount; echo boom; exit 4'),
    ('GONE', 'tcp', 30, '-', 'no-such-command-s6'),
    ('NR', 'tcp', 30, '-', 'echo "NOTRUN: no fuse"'),
    ('NR3', 'tcp', 30, '-', 'exit 3'),
    ('FL', 'tcp', 30, '-', 'echo "VERDICT K9 FAIL a readback differed"'),
    ('FP', 'tcp', 30, '-', 'echo "VERDICT K9 PASS 0 FAIL lines"; echo "the word NOTRUN in prose is not a verdict"'),
    ('HANG', 'tcp', 1, '-', 'sleep 60 & echo $! > {DIR}/child; setsid sleep 61 & echo $! >> {DIR}/child; wait'),
    ('RD', 'rdma', 30, '-', 'true'),
    ('PR', 'tcp', 30, 'rdma-seen', 'echo tcp only'),
    ('Q3T', 'tcp', 30, '-', 'mkdir -p {DIR}/q3t/o; echo \'{"gates":[{"gate":"g1","verdict":"PASS"},{"gate":"g2","verdict":"NOTRUN"}]}\' > {DIR}/q3t/o/run.json; exit 3'),
    ('LAST', 'tcp', 30, '-', 'echo run >> {DIR}/lastcount'),
    ('Q3R', 'rdma', 30, '@host_env', 'mkdir -p {DIR}/q3r/o/gates/x; echo \'{"gates":[{"gate":"g1","verdict":"PASS"}]}\' > {DIR}/q3r/o/run.json; '
     'echo \'{"host_env":{"rdma":{"device":"mlx5_0","present":true}}}\' > {DIR}/q3r/o/gates/x/result.json'),
    ('Q6T', 'tcp', 30, '-', 'mkdir -p {DIR}/q6t/o; echo \'{"gates": [{"gate": \' > {DIR}/q6t/o/run.json'),
    ('OT', 'tcp', 1, '-', 'mkdir -p {DIR}/ot/x; printf "label\\ti\\trc\\tseconds\\nw\\t1\\t5\\t1\\n" > {DIR}/ot/x/results.tsv; sleep 60'),
]
PLAN = [  # row, tier, groups, tests, gates
    ('K001', 'a', 'OK', '-', '-'), ('K002', 'a', 'BAD', '-', '-'), ('K003', 'a', 'GONE', '-', '-'), ('K004', 'a', 'RD', '-', '-'),
    ('K005', 'a', 'OK,BAD', '-', '-'), ('K006', 'c', '-', '-', '-'), ('K007', 'b', 'G', 'test_raft,test_bad,test_slow,test_lost', '-'),
    ('K008', 'b', 'G', 'test_missing', '-'), ('K009', 'a', 'NR', '-', '-'), ('K010', 'a', 'NR3', '-', '-'), ('K011', 'a', 'HANG', '-', '-'),
    ('K012', 'a', 'Q3T', '-', '*=g1'), ('K013', 'a', 'Q3T', '-', '*=g1+g2'), ('K014', 'a', 'PR', '-', '-'), ('K015', 'a', 'FL', '-', '-'),
    ('K016', 'a', 'FP', '-', '-'), ('K017', 'a', 'G', '-', '-'), ('K018', 'b', 'G', 'test_raft', '-'), ('K019', 'a', 'Q3T', '-', '*=g3'),
    ('K020', 'b', 'G', 'test_over', '-'), ('K021', 'a', 'LAST', '-', '-'),
    ('K022', 'a', 'Q3T,Q3R', '-', '*=g1'), ('K023', 'a', 'OT', '-', '-'), ('K024', 'a', 'Q6T', '-', '*=g1'),
]


class Driver(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(prefix='efs-candidate-run-')
        self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name)
        self.src = self.d / 'src'
        self.src.mkdir()
        self.stub_efsd(SHA)
        (self.d / 'groups.tsv').write_text('group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\n' + ''.join(
            f'{g}\t{t}\t3\t1\t{to}\ttest\t{pr}\t{c}\n' for g, t, to, pr, c in GROUPS))
        (self.d / 'plan.tsv').write_text('row\ttier\tgroups\ttests\tgates\ttransport\tmembers\twall_min\n' + ''.join(
            '\t'.join(r) + '\ttcp\t3\t1\n' for r in PLAN))
        self.fixture(self.d / 'mt', SHA)  # what G's command copies into the tree
        self.n = 0

    def stub_efsd(self, sha):
        (self.src / 'efsd').write_text(f'#!/bin/sh\necho "efsd {sha} (branch main)"\n')
        (self.src / 'efsd').chmod(0o755)

    def fixture(self, mt, sha):
        """A make test result: test_raft passes (test_raft_store is another test), test_bad fails, test_slow is NOTRUN,
        test_lost failed without a timing line, test_over passed over budget."""
        mt.mkdir(exist_ok=True)
        (mt / 'timings.tsv').write_text('index\tseconds\trc\tcommand\tbudget\n0\t2.0\t0\t./tests/test_raft\t\n'
                                        '1\t3.0\t1\tpython3 tests/test_bad.py\t\n2\t1.0\t0\t./tests/test_raft_store\t\n'
                                        '3\t9.0\t0\tpython3 tests/test_over.py\t5\n')
        (mt / 'summary.txt').write_text('TOTAL 5 FAIL 2 NOTRUN 1 STATUS FAIL (6s)\n1\t1\tpython3 tests/test_bad.py\tx\t\n'
                                        '4\t1\tpython3 tests/test_lost.py\tx\t\nNOTRUN\t5\tpython3 tests/test_slow.py\tno rdma\n'
                                        'OVERBUDGET\t3\t9.0\t5\tpython3 tests/test_over.py\n')
        (mt / 'commit').write_text(sha + '\n')

    def go(self, *extra, sha=SHA, out=None, groups=None):
        if out is None:
            self.n += 1
            out = self.d / f'out{self.n}'
        if groups:
            (self.d / 'groups.tsv').write_text(groups)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = cr.main(['--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--src', str(self.src),
                          '--faults', str(self.src), '--sha', sha, '--dir', str(out), *extra])
        self.out = out
        return rc, buf.getvalue()

    def verdicts(self, out=None):
        return {r['row']: r for r in cr.table((out or self.out) / 'results.tsv')}

    def test_verdicts(self):
        rc, text = self.go()
        self.assertEqual(rc, 1)
        v = self.verdicts()
        want = dict(K001='PASS', K002='FAIL', K003='FAIL', K004='NOTRUN', K005='FAIL', K006='NOTRUN', K007='FAIL', K008='NOTRUN',
                    K009='NOTRUN', K010='NOTRUN', K011='FAIL', K012='PASS', K013='NOTRUN', K014='NOTRUN', K015='FAIL', K016='PASS',
                    K017='NOTRUN', K018='PASS', K019='NOTRUN', K020='PASS', K021='PASS', K022='NOTRUN', K023='FAIL', K024='FAIL')
        self.assertEqual({k: x['verdict'] for k, x in v.items()}, want)
        why = {k: x['reason'] for k, x in v.items()}
        self.assertIn('rc 4', why['K002'])
        self.assertIn('command not found', why['K003'])
        self.assertIn('needs a rdma host', why['K004'])
        self.assertIn('no command', why['K006'])
        self.assertIn('test_bad failed', why['K007'])
        self.assertIn('test_lost failed', why['K007'])  # a failure in summary.txt without a timing line is a FAIL
        self.assertIn('not in the make test result', why['K008'])
        self.assertIn('NOTRUN verdict line', why['K009'])
        self.assertIn('exit 3', why['K010'])
        self.assertIn('TIMEOUT', why['K011'])
        self.assertIn('gate g2 NOTRUN', why['K013'])  # exit 3 of the Q cell does not decide; its own gates do
        self.assertIn('gate g3 absent', why['K019'])  # a gate absent from run.json is NOTRUN
        self.assertIn('not shown to be tcp', why['K014'])
        self.assertIn('a FAIL line', why['K015'])  # a FAIL verdict line wins over exit 0
        self.assertIn('no evidence', why['K017'])
        self.assertIn('(OVERBUDGET)', why['K020'])
        self.assertIn('w rep 1 rc 5', why['K023'])  # a failed repetition survives the timeout
        self.assertIn('malformed', why['K024'])  # a truncated run.json is a FAIL, not an exception
        self.assertIn('Q3R/g1:NOTRUN', (self.out / 'results.tsv').read_text())  # a cell is keyed cell/gate whether or not it ran
        self.assertEqual((self.out / 'complete').read_text(), 'complete\n')
        self.assertEqual((self.out / 'count').read_text(), 'run\n')
        sums = (self.out / 'SHA256SUMS').read_text()
        self.assertIn('logs/OK.log', sums)
        self.assertNotIn('q3t/o', sums)
        self.assertIn(SHA, (self.out / 'results.md').read_text())
        for pid in (self.out / 'child').read_text().split():  # the timeout killed what the group started, setsid or not
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid), 0)

    def test_stale_and_failed_g(self):
        """A failed G leaves the recipe rows NOTRUN; stale files in the tree never answer."""
        self.fixture(self.src, SHA)
        text = (self.d / 'groups.tsv').read_text().replace('cp {DIR}/../mt/timings.tsv {DIR}/../mt/summary.txt .', 'exit 2')
        self.go('--rows', 'K007,K018', groups=text)
        v = self.verdicts()
        self.assertEqual((v['K007']['verdict'], v['K018']['verdict']), ('NOTRUN', 'NOTRUN'))
        self.assertIn('G done, rc 2', v['K018']['reason'])
        self.assertFalse((self.src / 'timings.tsv').exists())

    def test_make_test_dir_needs_the_commit(self):
        mt = self.d / 'given'
        self.fixture(mt, SHA)
        self.assertIn('| K018 | PASS |', self.go('--dry', '--rows', 'K018', '--make-test', str(mt))[1])
        self.fixture(mt, 'b' * 40)
        self.assertIn('| K018 | NOTRUN | test_raft: make test result in', self.go('--dry', '--rows', 'K018', '--make-test', str(mt))[1])

    def test_one_directory_one_attempt(self):
        self.go('--rows', 'K001')
        with self.assertRaises(SystemExit):  # not empty
            self.go('--rows', 'K001', out=self.out)
        self.stub_efsd('b' * 40)
        with self.assertRaises(SystemExit):  # the tree is not the candidate
            self.go('--rows', 'K001')
        subprocess.run(['git', 'init', '-q', str(self.d / 'repo')], check=True)
        with self.assertRaises(SystemExit):  # inside a Git tree
            self.go('--dry', out=self.d / 'repo' / 'x')
        with self.assertRaises(SystemExit):
            self.go('--rows', 'K001', '--transport', 'rdma')

    def test_rdma_cell_needs_its_device(self):
        """An RDMA cell whose gate results do not show the named device is NOTRUN whatever run.json says."""
        self.go('--rows', 'K022', '--transport', 'rdma', '--rdma-dev', 'mlx5_9', '--rdma-ip', '10.0.0.1')
        self.assertIn('Q3R/g1:NOTRUN', (self.out / 'results.tsv').read_text())
        self.go('--rows', 'K022', '--transport', 'rdma', '--rdma-dev', 'mlx5_0', '--rdma-ip', '10.0.0.1')
        self.assertIn('Q3R/g1:PASS', (self.out / 'results.tsv').read_text())

    def test_interrupt(self):
        text = (self.d / 'groups.tsv').read_text().replace('echo run >> {DIR}/count', f'kill -INT {os.getpid()}; sleep 30')
        self.go('--rows', 'K001,K021', groups=text)
        v = self.verdicts()
        self.assertEqual((v['K001']['verdict'], v['K021']['verdict']), ('NOTRUN', 'NOTRUN'))
        self.assertIn('interrupted', v['K001']['reason'])
        self.assertFalse((self.out / 'lastcount').exists())  # the later group did not run
        self.assertTrue((self.out / 'SHA256SUMS').is_file())
        self.assertEqual((self.out / 'complete').read_text(), 'interrupted\n')
        with self.assertRaises(SystemExit):  # an interrupted attempt is refused unless the caller says so
            cr.combine([self.out])
        cr.combine([self.out], incomplete_ok=True)

    def test_combine(self):
        self.go('--rows', 'K001,K004,K005,K022')
        a = self.out
        plan = cr.table(a / 'results.tsv')[0]['plan']
        b = self.d / 'host-b'
        b.mkdir()
        head = 'row\tverdict\treason\twall_s\tgroups\tsha\thost\tplan\tchecks\n'
        (b / 'results.tsv').write_text(head + f'K001\tFAIL\tOK rc 1\t1\tOK\t{SHA}\tb\t{plan}\tOK:FAIL\n'
                                       f'K004\tPASS\tRD ok\t1\tRD\t{SHA}\tb\t{plan}\tRD:PASS\n'
                                       f'K022\tNOTRUN\tx\t1\tQ3T,Q3R\t{SHA}\tb\t{plan}\tQ3T/g1:NOTRUN,Q3R/g1:PASS\n')
        (b / 'complete').write_text('complete\n')
        text, bad = cr.combine([a, b])
        t = {l.split('|')[1].strip(): l for l in text.splitlines() if l.startswith('| K0')}
        self.assertTrue(bad)
        self.assertIn('| FAIL |', t['K001'])  # FAIL on one host, PASS on the other
        self.assertIn('out1: PASS', t['K001'])
        self.assertIn('host-b: FAIL', t['K001'])
        self.assertIn('| PASS |', t['K004'])  # NOTRUN here, PASS there: the check is answered
        self.assertIn('| FAIL |', t['K005'])
        self.assertIn('| PASS |', t['K022'])  # tcp attempt and rdma attempt together
        for bad_args in ([a, self.d / 'missing'], [a, a]):
            with self.assertRaises(SystemExit):
                cr.combine(bad_args)
        (b / 'complete').unlink()
        with self.assertRaises(SystemExit):  # no finish marker
            cr.combine([a, b])
        (b / 'groups.tsv').write_text(cr.GROUP_HEAD + 'OK\tdone\t1\t1.0\tlogs/OK.log\tFAIL\trc 1\n')
        self.assertIn('group OK', cr.combine([a, b], incomplete_ok=True)[0])
        (b / 'complete').write_text('complete\n')
        for field, value in (('sha', 'd' * 40), ('plan', 'e' * 16)):
            (b / 'results.tsv').write_text((b / 'results.tsv').read_text().replace(SHA if field == 'sha' else plan, value))
            with self.assertRaises(SystemExit):
                cr.combine([a, b])

    def test_dry_and_list_run_nothing(self):
        self.assertEqual(self.go('--dry')[0], 0)
        self.assertFalse(self.out.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cr.main(['--list', '--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--rows', 'K002']), 0)


if __name__ == '__main__':
    unittest.main()
