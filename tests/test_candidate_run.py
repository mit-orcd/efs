#!/usr/bin/env python3
"""scripts/candidate_run.py: the plan covers every FIXED or VERIFY K row exactly once and names only commands
and tests that exist in the tree; the driver's verdicts (pass, fail, missing command, timeout, interrupt, recipe tests, combine)
with stub commands. Nothing waits out the wall clock: a group with a 1 s ceiling reaches it when its command says so
(Driver.go), and the efsd stub is written once per commit (macOS assesses every new executable at its first run)."""
import argparse
import contextlib
import functools
import importlib.util
import io
import json
import signal
from unittest import mock
import os
import runpy
import subprocess
from pathlib import Path
from types import SimpleNamespace
import re
import select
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


def setUpModule():
    global STUBS
    STUBS = tempfile.TemporaryDirectory(prefix='efs-candidate-stubs-')
    unittest.addModuleCleanup(STUBS.cleanup)


PIN = (Path(__file__).resolve().parents[1] / 'scripts/deps/libfuse.version').read_text().strip()


def efsd_stub(sha):
    exe = Path(STUBS.name) / sha
    if not exe.exists():
        exe.write_text(f'#!/bin/sh\necho "efsd {sha} (branch main)"\n')
        exe.chmod(0o755)
    return exe


def rdma_line(prog, dev='mlx5_0', how='rdma'):
    return f'2026-11-26T00:00:00 {prog}: transport {how}: rdma on {dev} (TCP carries setup)\n'


def cell_tree(root, files=()):
    """What qualify.py leaves of a cell whose cluster (2 members, 1 mount) ran on rdma; files {path: text} change it."""
    base = {'cluster.json': '{"nodes": [{"id": 1}, {"id": 2}], "mounts": [{"path": "/w/loopback/mnt-a"}]}',
            'loopback/efsd-n1.log': rdma_line('efsd'), 'loopback/efsd-n2.log': rdma_line('efsd'),
            'loopback/efs-fuse-mnt-a.log': rdma_line('efs-fuse'), 'gates/g1/result.json': '{}'}
    for name, text in dict(base, **dict(files)).items():
        if text is not None:
            f = Path(root) / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
    return Path(root)


def test_exists(name, root, makefile):
    """A recipe test name (test_x) is a file under tests/ or a binary the Makefile builds."""
    return any((root / d / f'{name}{e}').is_file() for d in ('tests', 'tests/faults', 'tests/live') for e in ('.py', '.c')) \
        or re.search(rf'tests/{re.escape(name)}(?![\w.])', makefile) is not None


@functools.lru_cache(maxsize=None)  # this and recorded_heads: one tree per run, several callers, a 30 s budget row
def qualify_gates(root):
    """{cell: gate names of its loopback topology}, from `qualify.py plan`."""
    out = {}
    for n in '369':
        said = subprocess.run([sys.executable, str(root / 'scripts/qualify.py'), 'plan', '--matrix', str(root / 'scripts/qualify_matrix.json'),
                               '--topology', f'loopback-{n}'], capture_output=True, text=True).stdout
        names = set(re.search(r'gates \(\d+\): (.*)', said)[1].split(', '))
        out.update({f'Q{n}T': names, f'Q{n}R': names})
    return out


@functools.lru_cache(maxsize=None)
def recorded_heads(root):
    """The first lines make_test_summary.sh would keep in timings.tsv: `make -n test-all`, commands joined over a final
    backslash, first line cut at 150. Only lines that run a test: a build line of an unbuilt binary cannot stand for it."""
    env = {k: v for k, v in os.environ.items() if k not in ('MAKEFLAGS', 'MFLAGS', 'MAKELEVEL')}
    out = subprocess.run(['make', '-n', 'test-all'], cwd=root, env=env, capture_output=True, text=True, check=True).stdout
    heads, more = [], False
    for line in out.split('\n'):
        if line.startswith(('make', 'echo', '#')):
            continue
        if not more and (line.startswith(('python3 ', './tests/', 'set -e; ')) or '=' in line.split(' ', 1)[0]):
            heads.append(line[:150])
        more = line.endswith('\\')
    return heads


def plan_errors(root, plan, groups, gate_names=None, heads=None):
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
        if heads is not None:
            errors += [f'{r["row"]}: test {t} is in no recorded command line of make test-all' for t in r['tests'].split(',')
                       if t != '-' and not any(cr.head_pattern(t).search(h) for h in heads)]
        if r['tier'] == 'b' and r['tests'] == '-':
            errors.append(f'{r["row"]}: tier b names no test')
        if r['tier'] == 'a' and r['groups'] == 'G' and r['tests'] == '-':
            errors.append(f'{r["row"]}: tier a with only G and no recipe test has no evidence')
        errors += cr.unanswered([r])
        for g in r['groups'].split(','):
            if g in cr.SUBLOGS and g in gr:
                named = cr.gates_for(r.get('reps', '-'), g)
                have = batch_labels(root, gr[g]['command'])
                errors += [f'{r["row"]}: repetition {x} is not in {g}' for x in named if x not in ('*', '-') and x not in have]
        if gate_names is not None and r['gates'] != '-':
            for item in r['gates'].split(';'):
                cells, _, names = item.partition('=')
                for c in r['groups'].split(',') if cells == '*' else cells.split('+'):
                    if c in cr.SOAKS:  # a soak group asserts one thing by name: its memory verdict
                        have = None if cells == '*' else {'memory'}
                    else:
                        have = gate_names.get(c)
                        if have is None and cells != '*':
                            errors.append(f'{r["row"]}: gates name {c}, which is no cell')
                    if have is not None:
                        errors += [f'{r["row"]}: gate {x} is not a gate of {c}' for x in names.split('+') if x not in have]
    for g in gr.values():
        if bool(g.get('copy')) != bool(g.get('copy_s')):
            errors.append(f'group {g["group"]}: copy and copy_s go together')
        for path in re.findall(r'(?<![\w/])((?:scripts|tests)/[\w./-]+\.(?:py|sh|cmds))', f'{g["command"]} {g.get("copy", "")}'):
            if not (root / path).is_file():
                errors.append(f'group {g["group"]}: {path} does not exist')
    for g in (g for g in gr if g in cr.SUBLOGS):
        have = batch_labels(root, gr[g]['command'])
        errors += [f'group {g}: two command files have repetition {x}' for x in sorted(set(have)) if have.count(x) > 1]
    return errors


def batch_labels(root, command):
    """Repetition labels an own-run batch command runs: the command files own_runs.sh lists for the transport, or the one given."""
    words = command.split()
    if words[0].endswith('own_runs.sh'):
        names = re.search(rf'(?m)^\s*{words[-1]}\)\s+set -- (.*?);;', (root / words[0]).read_text())[1].split()
        dirs = ('scripts/evidence/task-ey/controller/h', 'scripts/evidence/x6', 'scripts/evidence/task-gh', 'scripts/evidence/task-gd/h')
        files = [next(root / d / f'{n}.cmds' for d in dirs if (root / d / f'{n}.cmds').is_file()) for n in names]
    else:
        files = [root / w for w in words if w.endswith('.cmds') and (root / w).is_file()]
    return [l.split('\t')[0] for f in files for l in f.read_text().splitlines() if l.strip() and not l.startswith('#')]


def check_plan():
    """Read-only docs gate; share the candidate test's validator without running workloads."""
    errors = plan_errors(ROOT, ROOT / 'scripts/candidate_plan.tsv',
                         ROOT / 'scripts/candidate_groups.tsv', qualify_gates(ROOT), recorded_heads(ROOT))
    for error in errors:
        print('FAIL candidate plan: ' + error)
    if not errors:
        print('PASS candidate plan')
    return bool(errors)


class Plan(unittest.TestCase):
    def test_docs_check_plan(self):
        recipe = subprocess.run(['make', '-n', 'docs-check'], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(recipe.returncode, 0, recipe.stderr)
        self.assertIn('python3 tests/test_candidate_run.py --check-plan', recipe.stdout.splitlines())
        with tempfile.TemporaryDirectory(prefix='efs-docs-plan-') as d:
            plan = Path(d) / 'scripts'
            plan.mkdir()
            lines = (ROOT / 'scripts/candidate_plan.tsv').read_text().splitlines(True)
            # One planned row of each state, read from the register: rows leave FIXED and VERIFY when a candidate passes.
            states = {p.stem: re.search(r'(?m)^- State: (\w+)', p.read_text())[1] for p in (ROOT / 'docs/status/k').glob('K*.md')}
            planned = sorted(l.split('\t')[0] for l in lines)
            for row in (next(k for k in planned if states.get(k) == s) for s in ('FIXED', 'VERIFY')):  # both must be diagnosed
                (plan / 'candidate_plan.tsv').write_text(''.join(l for l in lines if not l.startswith(row + '\t')))
                # Use the real tree for existence checks while replacing only the plan input.
                real = plan_errors
                with mock.patch.dict(check_plan.__globals__, {
                        'plan_errors': lambda root, p, g, *known: real(root, plan / p.name, g, *known)}), \
                        contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertTrue(check_plan())
                self.assertIn(row + ': no plan line', out.getvalue())

    def test_tree(self):
        self.assertEqual(plan_errors(ROOT, ROOT / 'scripts/candidate_plan.tsv', ROOT / 'scripts/candidate_groups.tsv', qualify_gates(ROOT),
                                     recorded_heads(ROOT)), [])
        unanswered = [(r['row'], g) for r in cr.table(ROOT / 'scripts/candidate_plan.tsv') for g in r['groups'].split(',')
                      if g in cr.SUBLOGS and cr.gates_for(r['reps'], g) == ['-']]
        self.assertEqual(unanswered, [])  # a new `-` needs a ruling

    def test_k43_rdma_copy_stays_out_of_the_candidate_tree(self):
        """The OR repetition runs a copy under $T that takes the batch's transport; a source line it cannot rewrite fails it."""
        command = (ROOT / 'scripts/evidence/task-gd/h/k43-rdma-variant.cmds').read_text().rstrip('\n').split('\t')[2]
        with tempfile.TemporaryDirectory(prefix='efs-k43-variant-') as d:
            d = Path(d)
            (d / 'bin').mkdir()
            (d / 'bin/python3').write_text('#!/bin/sh\necho "$PYTHONPATH $1" > "$T/ran"\n')
            (d / 'bin/python3').chmod(0o755)
            (d / 'src/tests').mkdir(parents=True)
            (d / 'src/tests/test_k43_coordinator_kill.py').write_text("env['EFS_TRANSPORT'] = 'other'\n")
            for src, ok in ((ROOT, True), (d / 'src', False)):
                t = d / f't{int(ok)}'
                t.mkdir()
                env = dict(os.environ, S=str(src), T=str(t), PATH=f'{d / "bin"}:{os.environ["PATH"]}')
                p = subprocess.run(['bash', '-c', command], cwd=src, env=env, capture_output=True, text=True)
                self.assertEqual((p.returncode == 0, (t / 'ran').exists()), (ok, ok), p.stderr)
                self.assertFalse((Path(src) / 'tests/test_k43_rdma_variant.py').exists())
            copy = (d / 't1/test_k43_rdma_variant.py').read_text()
            self.assertIn("env['EFS_TRANSPORT'] = os.environ['EFS_TRANSPORT']", copy)
            self.assertEqual((d / 't1/ran').read_text().split(), [f'{ROOT}/tests', str(d / 't1/test_k43_rdma_variant.py')])

    def test_gates_per_topology_and_recorded_heads(self):
        """A gate a cell's topology lacks (K178, K197) and a test timings.tsv cannot name (K031) are plan errors."""
        gates = qualify_gates(ROOT)
        self.assertIn('soak', gates['Q3R'])
        self.assertNotIn('soak', gates['Q9R'])
        with tempfile.TemporaryDirectory(prefix='efs-plan-gates-') as d:
            p = Path(d) / 'p.tsv'
            head = 'row\ttier\tgroups\ttests\tgates\treps\ttransport\tmembers\twall_min\n'
            line = 'K197\ta\tG,Q3R,Q9R\ttest_rdma_message\t{}\t-\trdma\t9\t80\n'
            for spec, want in (('*=identity+soak', ['K197: gate soak is not a gate of Q9R']),
                               ('Q3R=identity+soak;Q9R=identity', [])):
                p.write_text(head + line.format(spec))
                errs = plan_errors(ROOT, p, ROOT / 'scripts/candidate_groups.tsv', gates, ['./tests/test_rdma_message'])
                self.assertEqual([e for e in errs if e.startswith('K197: gate')], want, spec)
                self.assertFalse([e for e in errs if 'recorded command' in e], spec)
            errs = plan_errors(ROOT, p, ROOT / 'scripts/candidate_groups.tsv', gates, ['bin=$(mktemp efs-other); \\'])
            self.assertIn('K197: test test_rdma_message is in no recorded command line of make test-all', errs)
        # that command's recorded line does not name its test: the word the driver looks for instead is still there,
        # the command still runs that test, and a result recorded under the line answers the row
        said = subprocess.run(['make', '-n', 'test-rdma-message'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        self.assertTrue('efs-rdma-message' in said and 'tests/test_rdma_message.c' in said, said)
        [h] = [h for h in recorded_heads(ROOT) if cr.head_pattern('test_rdma_message').search(h)]
        self.assertNotIn('test_rdma_message', h)
        for mt, want in ((([(h, 1.0, 0)], [], [], []), 'PASS'), (([(h, 1.0, 1)], [], [], []), 'FAIL'),
                         (([(h, 1.0, 0)], [h], [], []), 'FAIL'), (([(h, 1.0, 0)], [], [h], []), 'NOTRUN')):
            self.assertEqual(cr.test_check('test_rdma_message', (mt, ''))[1], want, mt)

    def test_row_wall_and_reason_count_each_group_once(self):
        cs = [('Q6T/identity', 'SKIP', 'skipped in this attempt: X', 100.0), ('Q6T/soak', 'SKIP', 'skipped in this attempt: X', 100.0),
              ('OT/one', 'SKIP', 'one cut', 50.0), ('G/test_a', 'PASS', 'test_a ok', 2.0), ('G/test_b', 'PASS', 'test_b ok', 3.0)]
        with mock.patch.object(cr, 'checks', return_value=cs):
            v, why, wall, _ = cr.row_result({'row': 'K1', 'tier': 'a', 'groups': 'G,Q6T,OT'}, {}, None, None, None)
        self.assertEqual((v, why, wall), ('NOTRUN', 'skipped in this attempt: X; one cut', 155.0))

    def test_decoder_group(self):
        """DC runs every target at once under a ceiling that fits the longest one, and refuses a host with too few cores."""
        g = next(x for x in cr.table(ROOT / 'scripts/candidate_groups.tsv') if x['group'] == 'DC')
        targets = len(module('decoder_inputs', 'tests/test_decoder_inputs.py').TARGETS) + 1  # and `apply`
        self.assertIn(f'--jobs {targets} --out {{DIR}}/decoder', g['command'])  # the attempt's own directory, on local disk
        longest = int(re.search(r"'--extended-seconds', type=int, default=(\d+)", (ROOT / 'scripts/decoder_check.py').read_text())[1])
        self.assertGreaterEqual(int(g['timeout_s']), longest + 300)  # the per-target grace, the build and the sums
        self.assertEqual((int(g['copy_s']) > 0, 'copy_decoder.sh' in g['command']), (True, False), 'the copy has its own limit')

    def test_hg_fails_on_the_reclaim_series(self):
        """The Hg group's own command: the harness's verdict first, then the space series of a run that passed."""
        g = next(x for x in cr.table(ROOT / 'scripts/candidate_groups.tsv') if x['group'] == 'Hg')
        head = 's\tmember\tdata_bytes\tgc_pending\ttree_files\ttree_bytes\n'
        self.assertIn(head[:-1].replace('\t', '\\t'), (ROOT / 'scripts/evidence/k17/c1_one_host.py').read_text())

        def series(garbage, tree=lambda s: 1e9, end=3600, every=30, off=0):  # GENERATED: samples of 3 members, data = garbage + tree/2
            return head + ''.join(f'{s}\t{m}\t{int(garbage(s) + tree(s) / 2)}\t0\t10\t{int(tree(s))}\n'
                                  for s in range(every + off, end + 1, every) for m in (1, 2, 3))

        def lose(odd_to):  # a 60 s series with member 1's ticks 1980, 2100, ... up to `odd_to` lost: from 31 in the window
            return cut(series(lambda s: 1e9, every=60), lambda s, m: m == '1' and s in range(1980, odd_to + 1, 120))
        rise = lambda s: 1e9 * (1 + .105 * max(0, s - 1800) / 1800)  # noqa: E731

        def line(base, share):  # base at the middle of the last 30 min, changing by `share` of it over those 30 min
            return lambda s: base * (1 + share * (s - 2700) / 1800)

        def cut(text, drop):  # GENERATED: the series with drop(second, member) samples read as a gc-status that timed out
            rows = (x.split('\t') for x in text.splitlines()[1:])
            return head + ''.join('\t'.join(r[:2] + ['-', '-'] + r[4:] if drop(int(r[0]), r[1]) else r) + '\n' for r in rows)

        def step(at, tree=lambda s: 2e9, up=1.15, every=30):  # GENERATED: garbage 1 GB, `up` times that from second `at`
            text = series(lambda s: 1e9 * (up if s >= at else 1), tree)
            if every == 30:
                return text
            times = {str(s) for s in range(3600 - 43 * 83, 3601, 43)}  # the cadence of the recorded run, ending at the load's end
            return head + ''.join(f'{s}\t{m}\t{int(1e9 * (up if int(s) >= at else 1) + tree(int(s)) / 2)}\t0\t10\t{int(tree(int(s)))}\n'
                                  for s in sorted(times, key=int) for m in (1, 2, 3))
        flat = series(lambda s: 1e9)
        late = flat.replace('3600\t3\t1500000000', '3600\t3\t4400000000')  # member 3's last sample: garbage 3.9 GB, under the bound
        assert late != flat
        with tempfile.TemporaryDirectory() as d:
            k17 = Path(d) / 'faults/scripts/evidence/k17'
            k17.mkdir(parents=True)
            (k17 / 'space_series.py').write_text((ROOT / 'scripts/evidence/k17/space_series.py').read_text())
            (k17 / 'c1_one_host.py').write_text(
                'import os, shutil, sys\nfrom pathlib import Path\nout = Path(sys.argv[sys.argv.index("--work") + 1]) / "out"\n'
                'rc = int(os.environ["C1_RC"])\nif rc != 3:\n    out.mkdir(parents=True)\n    shutil.copy(os.environ["SERIES"], out / "space.tsv")\n'
                'print("VERDICT K17", {0: "PASS", 1: "FAIL", 3: "NOTRUN"}[rc])\nsys.exit(rc)\n')
            climb = lambda s: 2e8 + s * 5e5  # noqa: E731
            cases = (  # name, series, harness rc, group verdict, text that says why
                ('generated: flat', series(lambda s: 1e9 + (s % 120) * 1e6), 0, 'PASS', 'VERDICT reclaim FIXTURE'),
                ('generated: grows with the tree', series(climb, lambda s: 4 * climb(s)), 0, 'PASS', 'garbage 1.550 GB (+0.900)'),
                ('generated: 10.5 % up, tree 1.2 % up', series(line(1e9, .105), line(2e9, .012)), 0, 'PASS', 'VERDICT reclaim FIXTURE'),
                ('generated: over the bound', series(lambda s: 4.2e9 if s == 900 else 1e9), 0, 'FAIL', 'above 4.1 GB'),
                ('generated: ratio rising', series(climb, lambda s: 1e9 + s * 5e4), 0, 'FAIL', 'ratio rising'),
                ('generated: 10.5 % up, tree 0.9 % up', series(line(1e9, .105), line(2e9, .009)), 0, 'FAIL', 'while the tree did not grow'),
                ('generated: up, empty tree', series(climb, lambda s: 0), 0, 'FAIL', 'while the tree did not grow'),
                ('generated: cut short', series(lambda s: 1e9, end=3000), 0, 'NOTRUN', 'reclaim INCOMPLETE'),
                ('generated: sparse member, high at the end', cut(late, lambda s, m: m == '3' and 600 < s < 3590), 0, 'NOTRUN',
                 'member 3: 1 samples in the window (at least 20)'),
                ('generated: a gap', cut(flat, lambda s, m: m == '2' and 2400 <= s <= 2670), 0, 'NOTRUN', 'widest gap 330 s (at most 300)'),
                ('generated: a gap of 5 min', cut(flat, lambda s, m: m == '2' and 2400 <= s < 2670), 0, 'PASS', '9 dropped'),
                ('generated: 60 s, 20 samples', lose(3180), 0, 'PASS', '(20 in the last 30 min)'),
                ('generated: 60 s, 19 samples', lose(3300), 0, 'NOTRUN', '19 samples in the window (at least 20)'),
                ('generated: every round over 45 s', series(lambda s: 1e9, every=120), 0, 'NOTRUN', '16 samples in the window (at least 20)'),
                ('generated: no samples at the end', cut(flat, lambda s, m: m == '1' and s > 3390), 0, 'NOTRUN', '0 in its thinner 180 s end'),
                ('generated: one sample at the end', cut(flat, lambda s, m: m == '1' and s > 3420), 0, 'NOTRUN', '1 in its thinner 180 s end'),
                ('generated: no samples at the start', cut(flat, lambda s, m: m == '1' and 1800 <= s < 2010), 0, 'NOTRUN', '0 in its thinner 180 s end'),
                ('generated: round durations are shown', ''.join(x + ('\tround_s' if x.startswith('s\t') else '\t12.5') + '\n' for x in flat.splitlines()),
                 0, 'PASS', 'sampler rounds: median 12.5 s, longest 12.5 s'),
                ('generated: one low sample at the window start is no baseline', series(lambda s: 1e9 * (.85 if s == 1800 else 1), lambda s: 2e9), 0, 'PASS',
                 'VERDICT reclaim FIXTURE'),
                ('generated: a step, nothing in the last 120 s', ''.join(x + '\n' for x in step(3420).splitlines() if not x.split('\t')[0] in
                 ('3480', '3510', '3540', '3570', '3600')), 0, 'FAIL', 'before the window to last 120 s'),
                ('generated: a member never answered', cut(flat, lambda s, m: m == '3'), 0, 'NOTRUN',
                 'member 3: 0 samples used (0 in the last 30 min), 120 dropped'),
                ('generated: two members', head + ''.join(x + '\n' for x in flat.splitlines()[1:] if x.split('\t')[1] != '3'), 0, 'NOTRUN',
                 'members sampled 1,2, expected 1,2,3'),
                ('generated: another member in place of one', flat.replace('\t3\t1500000000', '\t4\t1500000000'), 0, 'NOTRUN',
                 'members sampled 1,2,4, expected 1,2,3'),
                ('generated: seven times, each six times', head + ''.join(f'{s}\t{m}\t1500000000\t0\t10\t1000000000\n' for s in range(1800, 3601, 300)
                 for m in (1, 2, 3) for _ in range(6)), 0, 'NOTRUN', '7 samples in the window (at least 20)'),
                ('generated: nothing up to the window start', cut(flat, lambda s, m: m == '1' and s <= 1800), 0,
                 'NOTRUN', 'none in the 300 s up to its start'),
                ('generated: 20 % step in the first 45 s of the window', step(1845, up=1.2), 0, 'FAIL', 'before the window to last 120 s'),
                ('generated: 10.5 % straight rise from the window start', series(rise, lambda s: 2e9), 0, 'FAIL', 'before the window to last 120 s'),
                ('generated: the same, 1 s rounds: reads 9.98 %, the stated limit (under about 10.6 % can pass)',
                 series(rise, lambda s: 2e9, every=60, off=1), 0, 'PASS', 'VERDICT reclaim FIXTURE'),
                ('generated: the same, 60 s cadence, 13 s rounds', series(rise, lambda s: 2e9, every=60, off=13), 0, 'FAIL', 'before the window to last 120 s'),
                ('generated: 20 % early step, 60 s cadence, 13 s rounds', series(lambda s: 1e9 * (1.2 if s >= 1845 else 1), lambda s: 2e9, every=60, off=13),
                 0, 'FAIL', 'before the window to last 120 s'),
                ('generated: a finding beside an uncovered member', cut(series(climb, lambda s: 1e9 + s * 5e4), lambda s, m: m == '3'),
                 0, 'FAIL', 'member 1 ratio rising'),
                ('generated: only an uncovered member climbs: not judged', head + ''.join(
                    x + '\n' for m, text in (('1', flat), ('2', flat), ('3', cut(series(climb), lambda s, m: 2000 <= s < 3000)))
                    for x in text.splitlines()[1:] if x.split('\t')[1] == m), 0, 'NOTRUN', 'member 3: '),
                ('generated: 15 % step in the last 3 min', step(3420), 0, 'FAIL', 'before the window to last 120 s'),
                ('generated: the same, 43 s cadence', step(3420, every=43), 0, 'FAIL', 'before the window to last 120 s'),
                ('generated: step in the last 100 s, 43 s cadence', step(3500, every=43), 0, 'FAIL', 'before the window to last 120 s'),
                ('generated: step in the last 60 s is not seen', step(3541), 0, 'PASS', 'VERDICT reclaim FIXTURE'),
                ('generated: late 10.5 % step, tree 0.9 % up', step(3420, up=1.105, tree=lambda s: 2e9 * (1.009 if s >= 3420 else 1)), 0, 'FAIL',
                 'GB (before the window to last 120 s) while the tree did not grow'),
                ('recorded: node9900, Nov 27', (ROOT / 'tests/k17_space_20261127.tsv').read_text(), 0, 'PASS', 'ratio 0.588 (-0.003)'),
                ('generated: harness failed', series(lambda s: 1e9), 1, 'FAIL', 'VERDICT K17 FAIL'),
                ('harness refused', '', 3, 'NOTRUN', 'VERDICT K17 NOTRUN'))
            for n, (name, text, c1, want, why) in enumerate(cases):
                (Path(d) / 'series.tsv').write_text(text)
                cmd = g['command'].replace('{FAULTS}', f'{d}/faults').replace('{DIR}', f'{d}/{n}')
                r = subprocess.run(['bash', '-c', cmd], capture_output=True, text=True,
                                   env=dict(os.environ, C1_RC=str(c1), SERIES=f'{d}/series.tsv'))
                self.assertEqual(r.returncode, {'PASS': 0, 'FAIL': 1, 'NOTRUN': 3}[want], name)  # the command alone says it too
                got, note = cr.outcome('Hg', g, r.returncode, 'done', r.stdout + r.stderr, Path(d))
                self.assertEqual(got, want, f'{name}: {note} {r.stderr}')
                self.assertIn(why, r.stdout + note, name)

    def test_hg_sampler_cadence(self):
        """space_series.each_tick over a stub clock: the stated cadence, and no tick run late or back to back."""
        ss = runpy.run_path(str(ROOT / 'scripts/evidence/k17/space_series.py'))

        def starts(rounds, every=60):
            now, left, got = [1000.0], list(rounds), []

            def wait(s):  # GENERATED clock: only waiting and the rounds move it
                now[0] += s
                return not left

            def sample(s):
                got.append(s)
                now[0] += left.pop(0)
            ss['each_tick'](every, SimpleNamespace(wait=wait), sample, lambda: now[0])
            return got
        self.assertEqual(starts([0] * 5), [60, 120, 180, 240, 300], 'N rounds, N samples at the cadence')
        self.assertEqual(starts([13, 45, 2]), [60, 120, 180], 'a round up to 45 s shifts nothing')
        self.assertEqual(starts([46, 0]), [60, 180], 'a longer one skips a tick')
        self.assertEqual(starts([5, 100, 5]), [60, 120, 240], 'missed ticks are skipped')

    def test_hg_harness_requires_every_refusal_to_converge(self):
        """The real c1_one_host.py over a stub cluster and workload (GENERATED lines): K17's criterion of Nov 27."""
        with tempfile.TemporaryDirectory() as d:
            v1, w125 = Path(d) / 'scripts/evidence/v1', Path(d) / 'scripts/evidence/w125'
            for p in (v1, w125, Path(d) / 'scripts/evidence/k17'):
                p.mkdir(parents=True)
            harness = Path(d) / 'scripts/evidence/k17/c1_one_host.py'
            harness.write_text((ROOT / 'scripts/evidence/k17/c1_one_host.py').read_text())
            harness.with_name('space_series.py').write_text((ROOT / 'scripts/evidence/k17/space_series.py').read_text())
            mgmt = Path(d) / 'mgmt'
            mgmt.write_text('#!/bin/sh\nsleep 0.1\necho data_usage_bytes=5 pending_estimate=2\n')  # three of these are the round
            mgmt.chmod(0o755)
            (v1 / 'k33_daemons.py').write_text(f'MGMT = "{mgmt}"\n')
            (w125 / 'w125_concurrent.py').write_text('import os, sys, time\nprint(" ".join(sys.argv))\nif "--writer-gone-fd" in sys.argv:  # B: EOF arrives, and the log is there by then\n    assert os.read(int(sys.argv[sys.argv.index("--writer-gone-fd") + 1]), 1) == b""\n    assert os.path.exists(sys.argv[sys.argv.index("--writer-done") + 1]); print("writer gone, log in place")\nif "--remote" in sys.argv and os.environ.get("SPACE"):  # until the sampler has written a round\n    t = os.path.dirname(sys.argv[sys.argv.index("--mismatch-dir") + 1]) + "/space.tsv"; end = time.time() + 20\n    while time.time() < end and not (os.path.exists(t) and open(t).read().count(chr(10)) >= 4): time.sleep(0.01)\nif "--remote" in sys.argv and os.environ.get("BAD"):\n    d = sys.argv[sys.argv.index("--mismatch-dir") + 1]\n    for i, n in enumerate(os.environ["BAD"].split()):\n        os.makedirs(f"{d}/{i}"); open(f"{d}/{i}/meta.json", "w").write(\'{"name": "%s"}\' % n)\nprint("final verified_bad=0 mismatch=0 errors=" + os.environ["ERRORS"])\n')
            (v1 / 'common.py').write_text(
                'import argparse, json, os\nfrom pathlib import Path\nROOT = Path(__file__).resolve().parents[3]\n'
                'LOGS = json.loads(os.environ["LOGS"])\n'
                'def parse(doc, extra):\n    p = argparse.ArgumentParser()\n    p.add_argument("--work", type=Path)\n    extra(p)\n'
                '    a = p.parse_args()\n    a.work.mkdir()\n    return a\n'
                'class Cluster:\n    def __init__(s, work): s.work = work\n    def ep(s, i): return ""\n    def log(s, i): return LOGS.get(f"n{i}", "")\n'
                'class Mount:\n    def __init__(s, c, node, name):\n        s.path, s.name, s.closed = c.work / name, name, False\n        s.path.mkdir()\n'
                '        if name == "fresh":\n            (s.path / "c1/w/dir").mkdir(parents=True); (s.path / "c1/w/f").write_bytes(b"settled")\n'
                '    def text(s): return LOGS.get(s.name, "") + (LOGS.get(s.name + " at unmount", "") if s.closed else "")\n'
                '    def close(s): s.closed = True\n'
                'class Verdicts:\n    def row(s, row, ok, why):\n        s.rc = int(not ok)\n        print("VERDICT", row, "PASS" if ok else "FAIL", why)\n'
                'def base_env(a): return dict(os.environ)\ndef cluster(a, *x): return Cluster(a.work)\ndef form(c, **kw): pass\n'
                'def main(body, v, clusters):\n    body()\n    return v.rc\n')
            stale = {'n1': 'raft-host: pub-stale why=authority ino=1\nraft-host: pub-stale why=image-base ino=2\n'
                           'raft-host: pub-stale why=authority ino=3\n'}
            figure = 'n1 3 (authority 2, image-base 1); n2 0; n3 0'
            cases = [('refusals that converged', stale, '0', 0, figure),
                     ('a worker error', {}, '1', 1, 'errors=1')]
            cases += [(f'{k} in a mount log', dict(stale, b=f'{k} ino=1\n'), '0', 1, f'{k}=1') for k in
                      ('publish-stalled', 'flush-meta', 'report-stuck', 'report-no-progress', 'report-loop', 'report-sync-fail',
                       'report-slot-timeout')]
            cases += [('written while unmounting', {'a at unmount': 'flush-meta stage=report\n'}, '0', 1, 'flush-meta=1'),
                      ('in a member log', {'n3': 'report-loop ino=1\n'}, '0', 1, 'report-loop=1')]
            for n, (name, logs, errors, rc, why) in enumerate(cases):
                r = subprocess.run([sys.executable, str(harness), '--work', f'{d}/w{n}', '--seconds', '0', '--b-delay', '0'],
                                   capture_output=True, text=True, env=dict(os.environ, LOGS=json.dumps(logs), ERRORS=errors))
                self.assertEqual(r.returncode, rc, f'{name}: {r.stdout}{r.stderr}')
                self.assertIn(why, r.stdout, name)
            # Force A's last write to begin only after B reaches its final pass.
            # FIFO hand-off orders events without a timer or a scheduling assumption.
            worker = w125 / 'w125_concurrent.py'
            original = worker.read_text()
            worker.write_text("import os, sys\n"
                              "if os.environ.get('LATE_WRITER'):\n"
                              "    fifo = os.environ['LATE_WRITER']\n"
                              "    if '--remote' in sys.argv:\n"
                              "        with open(fifo, 'w') as f: f.write('finish')\n"
                              "        assert '--writer-gone-fd' in sys.argv, 'final pass lacks writer barrier'\n"
                              "        fd = int(sys.argv[sys.argv.index('--writer-gone-fd') + 1])\n"
                              "        assert os.read(fd, 1) == b''\n"
                              "        assert open(fifo + '.last').read() == 'last write returned'\n"
                              "    else:\n"
                              "        with open(fifo) as f: assert f.read() == 'finish'\n"
                              "        with open(fifo + '.last', 'w') as f: f.write('last write returned')\n"
                              + original)
            fifo = Path(d) / 'late-writer'
            os.mkfifo(fifo)
            r = subprocess.run([sys.executable, str(harness), '--work', f'{d}/late', '--seconds', '0',
                                '--b-delay', '0', '--no-reread'], capture_output=True, text=True,
                               env=dict(os.environ, LOGS='{}', ERRORS='0', LATE_WRITER=str(fifo)))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            worker.write_text(original)
            for n, flag in enumerate(((), ('--no-reread',))):  # Both modes wait for the stopped writer; re-reading is independent
                w = Path(d) / f'r{n}'
                r = subprocess.run([sys.executable, str(harness), '--work', str(w), '--seconds', '0', '--b-delay', '0', *flag],
                                   capture_output=True, text=True, env=dict(os.environ, LOGS='{}', ERRORS='0'))
                a, b = (w / 'out/a.txt').read_text(), (w / 'out/b.txt').read_text()
                self.assertIn(f'--writes-log {w}/out/a.writes --mismatch-dir {w}/out/mismatch-a', a)
                self.assertEqual(f'--writer-done {w}/out/a.stopped --writer-gone-fd ' in b, True, b)
                self.assertEqual('writer gone, log in place' in b, True, b)
                self.assertEqual('--no-final-reread' in b, bool(flag), b)
                self.assertTrue((w / 'out/a.stopped').is_file())
                self.assertIn(f'B final re-read {"off" if flag else "on"}', r.stdout)
                self.assertIn('--save-cap 10000', a)
                self.assertIn('--save-cap 10000', b)
                self.assertFalse((w / 'fresh').exists(), 'no fresh mount without a mismatch')
            w = Path(d) / 'space'  # the sampler writes a round's rows with what the round took
            subprocess.run([sys.executable, str(harness), '--work', str(w), '--seconds', '0', '--b-delay', '0', '--sample-s', '0.02'],
                           capture_output=True, env=dict(os.environ, LOGS='{}', ERRORS='0', SPACE='1'), check=True)
            rows = [x.split('\t') for x in (w / 'out/space.tsv').read_text().splitlines()]
            self.assertEqual(rows[0], ['s', 'member', 'data_bytes', 'gc_pending', 'tree_files', 'tree_bytes', 'round_s'])
            self.assertEqual([r[1:4] for r in rows[1:4]], [[m, '5', '2'] for m in '123'])
            self.assertEqual([len(r) for r in rows[1:4]], [7, 7, 7])
            self.assertEqual(len({r[6] for r in rows[1:4]}), 1, 'one duration per round')
            self.assertGreaterEqual(float(rows[1][6]), 0.3)
            w = Path(d) / 'bad'  # every file with a saved read is read again from a fresh mount
            subprocess.run([sys.executable, str(harness), '--work', str(w), '--seconds', '0', '--b-delay', '0'],
                           capture_output=True, env=dict(os.environ, LOGS='{}', ERRORS='0', BAD='w/f w/lost w/dir'), check=True)
            self.assertEqual((w / 'out/settled/w/f').read_bytes(), b'settled')
            self.assertTrue((w / 'out/settled/w/lost.gone').is_file())
            self.assertIn('Is a directory', (w / 'out/settled/w/dir.error').read_text())

    def test_rdma_cell_needs_every_member_and_mount(self):
        tcp = '2026-11-26T00:00:00 efsd: transport tcp (EFS_TRANSPORT=tcp)\n'
        cases = (('all on rdma', {}, ''),
                 ('one member on tcp', {'loopback/efsd-n2.log': tcp}, 'efsd-n2.log: '),
                 ('a restart came up on tcp', {'loopback/efsd-n2.log': rdma_line('efsd') + tcp}, 'efsd-n2.log: '),
                 ('a member without a log', {'loopback/efsd-n2.log': None}, 'efsd-n2.log is missing'),
                 ('a member without a line', {'loopback/efsd-n2.log': 'quiet\n'}, 'efsd-n2.log has no transport line'),
                 ('the mount on tcp', {'loopback/efs-fuse-mnt-a.log': tcp.replace('efsd', 'efs-fuse')}, 'efs-fuse-mnt-a.log: '),
                 ('another device', {'loopback/efsd-n1.log': rdma_line('efsd', 'mlx5_01')}, 'efsd-n1.log: '),
                 ('auto is not rdma', {'loopback/efsd-n1.log': rdma_line('efsd', how='auto')}, 'efsd-n1.log: '),
                 ("the gate's own member on tcp", {'gates/g1/harness/run/n3.log': tcp}, 'n3.log: '),
                 ("the gate's own mount silent", {'gates/g1/harness/run/peer-fuse.log': ''}, 'peer-fuse.log has no transport line'),
                 ("qualify's command log is no member", {'gates/g1/07-tree-efs-fuse-end.log': 'version\n'}, ''),
                 ('a tcp gate', {'gates/g1/result.json': '{"fixture": {"transport": "tcp"}}'}, 'the gate runs on tcp'),
                 ('no cluster description', {'cluster.json': None}, 'no cluster.json'))
        for name, files, want in cases:
            with tempfile.TemporaryDirectory() as d:
                cell_tree(Path(d) / 'q3r/o', files)
                got = cr.cell_unshown(Path(d), 'Q3R', 'mlx5_0')('g1')
                self.assertTrue(want in got and bool(want) == bool(got), f'{name}: {got!r}')

    def test_rdma_repetition_needs_every_member_and_mount(self):
        ok = 'MEMBER-TRANSPORT n1.log ' + rdma_line('efsd').split(' ', 1)[1]
        mount = 'MEMBER-TRANSPORT mnt.log ' + rdma_line('efs-fuse').split(' ', 1)[1]
        self.assertEqual(cr.rep_unshown(ok + mount, 'mlx5_0'), '')
        for name, text in (('one member on tcp', ok + 'MEMBER-TRANSPORT n2.log efsd: transport tcp (EFS_TRANSPORT=tcp)\n'),
                           ('a member without a line', ok + 'MEMBER-TRANSPORT-NONE n2.log\n'),
                           ('the mount on tcp', ok + 'efs-fuse: transport tcp (EFS_TRANSPORT=tcp)\n'),
                           ('only a mount', mount), ('nothing', 'quiet\n'),
                           ('another device', ok.replace('mlx5_0', 'mlx5_1'))):
            self.assertTrue(cr.rep_unshown(text, 'mlx5_0'), name)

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
            (d / 'g2.tsv').write_text((d / 'g.tsv').read_text() + 'OT\ttcp\t3\t1\t9\tx\t-\tscripts/r.sh x.cmds\nQ3T\ttcp\t3\t1\t9\tx\t-\ttrue\nQ3R\trdma\t3\t1\t9\tx\t-\ttrue\n')
            (d / 'x.cmds').write_text('one\t2\ttrue\none\t1\ttrue\n')
            wide = head.replace('gates', 'gates\treps')
            (d / 'p.tsv').write_text(wide + 'K001\ta\tQ3T,Q3R\t-\tQ3T=g\t-\ttcp\t3\t1\nK002\ta\tOT\t-\t-\t-\ttcp\t3\t1\n')
            errs = plan_errors(d, d / 'p.tsv', d / 'g2.tsv')
            for want in ('K001: Q3R names no gate', 'K002: OT names no repetition', 'group OT: two command files have repetition one'):
                self.assertIn(want, errs)
            self.assertNotIn('K001: Q3T names no gate', errs)
            (d / 'p.tsv').write_text(wide + 'K002\ta\tOT\t-\t-\tOT=one+two\ttcp\t3\t1\n')
            self.assertIn('K002: repetition two is not in OT', plan_errors(d, d / 'p.tsv', d / 'g2.tsv'))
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
    ('HANG', 'tcp', 1, '-', 'sleep 60 & echo $! > {DIR}/child; setsid sleep 61 & echo $! >> {DIR}/child; echo cut > {DIR}/../cut; wait'),
    ('SR', 'rdma', 30, '@members', 'true'),
    ('Q3T', 'tcp', 30, '-', 'mkdir -p {DIR}/q3t/o; echo \'{"gates":[{"gate":"g1","verdict":"PASS"},{"gate":"g2","verdict":"NOTRUN"}]}\' > {DIR}/q3t/o/run.json; exit 3'),
    ('LAST', 'tcp', 30, '-', 'echo run >> {DIR}/lastcount'),
    ('Q3R', 'rdma', 30, '@members', 'mkdir -p {DIR}/q3r/o; cp -R {DIR}/../celltree/. {DIR}/q3r/o; echo \'{"gates":[{"gate":"g1","verdict":"PASS"}]}\' > {DIR}/q3r/o/run.json'),
    ('Q6R', 'rdma', 30, '@members', 'mkdir -p {DIR}/q6r/o; echo \'{"gates":[{"gate":"g1","verdict":"FAIL"},{"gate":"g2","verdict":"PASS"}]}\' > {DIR}/q6r/o/run.json'),
    ('Q6T', 'tcp', 30, '-', 'mkdir -p {DIR}/q6t/o; echo \'{"gates": [{"gate": \' > {DIR}/q6t/o/run.json'),
    ('OT', 'tcp', 1, '-', 'mkdir -p {DIR}/ot/x; printf "label\\ti\\trc\\tseconds\\nw\\t1\\t5\\t1\\n" > {DIR}/ot/x/results.tsv; echo cut > {DIR}/../cut; sleep 60'),
]
PLAN = [  # row, tier, groups, tests, gates
    ('K001', 'a', 'OK', '-', '-'), ('K002', 'a', 'BAD', '-', '-'), ('K003', 'a', 'GONE', '-', '-'), ('K004', 'a', 'SR', '-', '-'),
    ('K005', 'a', 'OK,BAD', '-', '-'), ('K006', 'c', '-', '-', '-'), ('K007', 'b', 'G', 'test_raft,test_bad,test_slow,test_lost', '-'),
    ('K008', 'b', 'G', 'test_missing', '-'), ('K009', 'a', 'NR', '-', '-'), ('K010', 'a', 'NR3', '-', '-'), ('K011', 'a', 'HANG', '-', '-'),
    ('K012', 'a', 'Q3T', '-', '*=g1'), ('K013', 'a', 'Q3T', '-', '*=g1+g2'), ('K015', 'a', 'FL', '-', '-'),
    ('K016', 'a', 'FP', '-', '-'), ('K017', 'a', 'G', '-', '-'), ('K018', 'b', 'G', 'test_raft', '-'), ('K019', 'a', 'Q3T', '-', '*=g3'),
    ('K020', 'b', 'G', 'test_over', '-'), ('K021', 'a', 'LAST', '-', '-'),
    ('K022', 'a', 'Q3T,Q3R', '-', '*=g1'), ('K023', 'a', 'OT', '-', '-'), ('K024', 'a', 'Q6T', '-', '*=g1'),
    ('K025', 'a', 'Q6R', '-', '*=g1+g2'), ('K027', 'a', 'HANG', '-', '-'),
]


class Driver(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(prefix='efs-candidate-run-')
        self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name)
        env = mock.patch.dict(os.environ, {'TMPDIR': ''})  # the driver's cleanup must never reach another test's processes
        env.start()
        self.addCleanup(env.stop)
        # a runner that starts this file in a shell's background leaves SIGINT ignored: the interrupt cases need Python's handler
        for s, h in ((signal.SIGINT, signal.default_int_handler), (signal.SIGTERM, signal.SIG_DFL),
                     (signal.SIGHUP, signal.SIG_DFL), (signal.SIGQUIT, signal.SIG_DFL)):  # nor the other stop requests ignored
            self.addCleanup(signal.signal, s, signal.signal(s, h))
        self.src = self.d / 'src'
        self.src.mkdir()
        self.stub_efsd(SHA)
        self.stub_fuse(PIN)
        (self.d / 'groups.tsv').write_text('group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\n' + ''.join(
            f'{g}\t{t}\t3\t1\t{to}\ttest\t{pr}\t{c}\n' for g, t, to, pr, c in GROUPS))
        (self.d / 'plan.tsv').write_text('row\ttier\tgroups\ttests\tgates\treps\ttransport\tmembers\twall_min\n' + ''.join(
            '\t'.join(r) + ('\tOT=*' if r[2] == 'OT' else '\t-') + '\ttcp\t3\t1\n' for r in PLAN))
        os.mkfifo(self.d / 'cut')
        # held open read-write: a command's write never blocks in open (macOS bash 3.2 gives up there when a child of it exits)
        self.cut = os.open(self.d / 'cut', os.O_RDWR)
        self.addCleanup(os.close, self.cut)
        cell_tree(self.d / 'celltree')
        self.fixture(self.d / 'mt', SHA)  # what G's command copies into the tree
        self.n = 0

    def stub_efsd(self, sha):
        (self.src / 'efsd').unlink(missing_ok=True)
        (self.src / 'efsd').symlink_to(efsd_stub(sha))

    def stub_fuse(self, libfuse, uring='no', where=None):
        exe = (where or self.src) / 'efs-fuse'
        exe.parent.mkdir(exist_ok=True)
        exe.write_text(f'#!/bin/sh\necho "efs-fuse {SHA} (branch main)"\necho "libfuse {libfuse} io_uring={uring}"\n')
        exe.chmod(0o755)

    def test_another_libfuse_is_refused(self):
        """Every measurement runs on the one pinned libfuse: nothing starts on another, or on none."""
        rc, text = self.go('--rows', 'K001')
        self.assertIn(f'efs-fuse: libfuse {PIN} io_uring=no', (self.out / 'logs/libfuse.log').read_text())
        for make, want in ((lambda: self.stub_fuse('3.18.2'), f'loads libfuse 3.18.2, not the pinned {PIN}'),
                           (lambda: self.stub_fuse(''), f'loads libfuse unknown, not the pinned {PIN}'),
                           (lambda: (self.src / 'efs-fuse').unlink(), 'efs-fuse is missing: build the tree first')):
            make()
            with self.assertRaises(SystemExit) as stop:
                self.go('--rows', 'K001')
            self.assertIn(want, str(stop.exception.code))
            self.assertFalse(self.d.joinpath(f'out{self.n}').exists())

    def test_trees_with_different_libfuse_builds_are_refused(self):
        """A tree built on a host with io_uring and one without differ: one measurement, one libfuse."""
        other = self.d / 'faults'
        self.stub_fuse(PIN, 'yes', other)
        (other / 'efsd').symlink_to(efsd_stub(SHA))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as stop:
            cr.main(['--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--src', str(self.src),
                     '--faults', str(other), '--sha', SHA, '--dir', str(self.d / 'outx'), '--rows', 'K001'])
        self.assertIn('load different libfuse builds', str(stop.exception.code))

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
        buf, real = io.StringIO(), cr.wait_group

        def wait(p, ceiling):  # a 1 s ceiling is hit when the command writes `cut` to the fifo; `end`: it did not hang
            if ceiling != 1:
                return real(p, ceiling)
            while not select.select([self.cut], [], [], 0.05)[0]:
                if p.poll() is not None:  # it ended without a word: no ceiling, and the assertions say so
                    return 'done', p.returncode
            if os.read(self.cut, 64) != b'cut\n':
                return real(p, 3600)
            return 'timeout', -9
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()), mock.patch.object(cr, 'wait_group', wait), \
                mock.patch.object(cr, 'foreign_efsd', lambda: []):  # one ps less per group boundary; its own test covers it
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
                    K009='NOTRUN', K010='NOTRUN', K011='FAIL', K012='PASS', K013='NOTRUN', K015='FAIL', K016='PASS',
                    K017='NOTRUN', K018='PASS', K019='NOTRUN', K020='PASS', K021='PASS', K022='NOTRUN', K023='FAIL', K024='FAIL', K025='NOTRUN', K027='FAIL')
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
        self.assertIn('a FAIL line', why['K015'])  # a FAIL verdict line wins over exit 0
        self.assertIn('no evidence', why['K017'])
        self.assertIn('(OVERBUDGET)', why['K020'])
        self.assertIn('w rep 1 rc 5', why['K023'])  # a failed repetition survives the timeout
        self.assertIn('malformed', why['K024'])  # a truncated run.json is a FAIL, not an exception
        self.assertIn('Q3R/g1:SKIP', v['K022']['checks'])  # a check this host does not run is written as SKIP
        self.assertEqual((self.out / 'complete').read_text(), 'complete\n')
        self.assertEqual((self.out / 'count').read_text(), 'run\n')
        sums = (self.out / 'SHA256SUMS').read_text()
        self.assertIn('logs/OK.log', sums)
        self.assertNotIn('q3t/o', sums)
        self.assertIn(SHA, (self.out / 'results.md').read_text())
        for pid in (self.out / 'child').read_text().split():  # the timeout killed what the group started, setsid or not
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid), 0)

    def test_groups_get_the_candidate_identity(self):
        """A group's make must not rebuild a tree under another identity."""
        lines = (self.d / 'groups.tsv').read_text().splitlines()
        cmd = 'echo "$EFS_GIT_ID $EFS_GIT_DESCRIBE $EFS_GIT_BRANCH" > {DIR}/ident'
        text = ''.join(('\t'.join(l.split('\t')[:-1] + [cmd]) if l.startswith('OK\t') else l) + '\n' for l in lines)
        self.go('--rows', 'K001', groups=text)
        self.assertEqual((self.out / 'ident').read_text(), f'{SHA} {SHA} candidate\n')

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

    def test_rdma_cell_in_the_driver(self):
        """An RDMA gate with one member on tcp is NOTRUN whatever run.json says; a gate that failed stays failed."""
        rdma = ('--transport', 'rdma', '--rdma-dev', 'mlx5_0', '--rdma-ip', '10.0.0.1')
        self.go('--rows', 'K022,K025', *rdma)
        v = self.verdicts()
        self.assertIn('Q3R/g1:PASS', v['K022']['checks'])
        self.assertEqual(v['K025']['verdict'], 'FAIL')
        self.assertIn('Q6R/g1:FAIL,Q6R/g2:NOTRUN', v['K025']['checks'])
        cell_tree(self.d / 'celltree', {'loopback/efsd-n2.log': 'efsd: transport tcp (EFS_TRANSPORT=tcp)\n'})
        self.go('--rows', 'K022', *rdma)
        v = self.verdicts()['K022']
        self.assertIn('Q3R/g1:NOTRUN', v['checks'])
        self.assertIn('efsd-n2.log', v['reason'])
        # the transport column decides, not the name: an rdma cell named ...T needs the proof too
        text = (self.d / 'groups.tsv').read_text()
        row = next(x for x in text.splitlines() if x.startswith('Q3R\t')).replace('Q3R', 'Q9T').replace('q3r', 'q9t')
        (self.d / 'plan.tsv').write_text((self.d / 'plan.tsv').read_text() + 'K026\ta\tQ9T\t-\t*=g1\t-\trdma\t3\t1\n')
        self.go('--rows', 'K026', *rdma, groups=text + row + '\n')
        self.assertIn('Q9T/g1:NOTRUN', self.verdicts()['K026']['checks'])

    def test_a_cell_cut_at_its_ceiling_fails(self):
        """The run.json of a cell that then hung says PASS: the ceiling wins."""
        text = (self.d / 'groups.tsv').read_text() + ('Q9T\ttcp\t3\t1\t1\ttest\t-\tmkdir -p {DIR}/q9t/o; '
            'echo \'{"gates":[{"gate":"g1","verdict":"PASS"}]}\' > {DIR}/q9t/o/run.json; echo cut > {DIR}/../cut; sleep 60\n')
        (self.d / 'plan.tsv').write_text((self.d / 'plan.tsv').read_text() + 'K026\ta\tQ9T\t-\t*=g1\t-\ttcp\t3\t1\n')
        self.assertEqual(self.go('--rows', 'K026', groups=text)[0], 1)
        v = self.verdicts()['K026']
        self.assertEqual((v['verdict'], v['reason']), ('FAIL', 'Q9T TIMEOUT'))

    def test_a_row_without_a_gate_or_repetition_is_refused(self):
        good = (self.d / 'plan.tsv').read_text()
        for line in ('K040\ta\tQ3T\t-\t-\t-', 'K040\ta\tOT\t-\t-\t-'):
            (self.d / 'plan.tsv').write_text(good + line + '\ttcp\t3\t1\n')
            with self.assertRaises(SystemExit):
                self.go('--dry')

    def test_decoder_output_is_sealed_and_copied(self):
        cmd = ('d={DIR}/decoder; mkdir -p $d/build $d/apply/corpus; echo obj > $d/build/o; echo seed > $d/apply/corpus/0a1b; echo log > $d/apply/run.log; '
               'echo [] > $d/summary.json; echo b > $d/build.log; cd $d && sha256sum summary.json build.log apply/run.log apply/corpus/0a1b > SHA256SUMS')
        groups = f'group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\nOK\ttcp\t3\t1\t30\ttest\t-\t{cmd}\n'
        self.assertEqual(self.go('--rows', 'K001', groups=groups)[0], 0)
        self.assertIn('  decoder/SHA256SUMS\n', (self.out / 'SHA256SUMS').read_text())
        copy = ['bash', str(ROOT / 'scripts/evidence/s6/copy_attempt.sh'), str(self.out)]
        r = subprocess.run([*copy, str(self.d / 'copy')], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.d / 'copy/decoder/apply/corpus/0a1b').is_file())
        self.assertFalse((self.d / 'copy/decoder/build').exists())
        cr.combine([self.d / 'copy'])
        for lost in ('decoder/apply/corpus/0a1b', 'decoder/summary.json', 'logs/OK.log'):  # a partial copy, then a changed one
            kept = (self.d / 'copy' / lost).read_bytes()
            (self.d / 'copy' / lost).unlink()
            with self.assertRaises(SystemExit, msg=lost):
                cr.combine([self.d / 'copy'])
            (self.d / 'copy' / lost).write_bytes(kept + b'x')
            with self.assertRaises(SystemExit, msg=lost):
                cr.combine([self.d / 'copy'])
            (self.d / 'copy' / lost).write_bytes(kept)
        cr.combine([self.d / 'copy'])
        (self.d / 'copy/complete').unlink()  # no marker: the driver may have written on, a listed file must still be there
        listed = self.d / 'copy/SHA256SUMS'
        listed.write_text(''.join(x for x in listed.read_text().splitlines(True) if not x.endswith('  complete\n')))
        (self.d / 'copy/logs/OK.log').write_text('written after the last sums\n')
        cr.combine([self.d / 'copy'], incomplete_ok=True)
        (self.d / 'copy/logs/OK.log').unlink()
        with self.assertRaises(SystemExit):
            cr.combine([self.d / 'copy'], incomplete_ok=True)
        (self.out / 'decoder/apply/corpus/0a1b').write_text('changed\n')
        self.assertNotEqual(subprocess.run([*copy, str(self.d / 'copy2')], capture_output=True).returncode, 0)

    def test_decoder_copy_runs_after_the_check_under_its_own_limit(self):
        """The real DC command, copy command and copy script through the driver, over a stub nproc and decoder check
        (GENERATED output). One case per outcome."""
        dc = next(x for x in cr.table(ROOT / 'scripts/candidate_groups.tsv') if x['group'] == 'DC')
        targets = len(module('decoder_inputs', 'tests/test_decoder_inputs.py').TARGETS) + 1
        (self.src / 'scripts/evidence').mkdir(parents=True, exist_ok=True)
        (self.src / 'scripts/evidence/s6').symlink_to(ROOT / 'scripts/evidence/s6')
        bin_ = self.d / 'bin'
        bin_.mkdir()
        # the check: writes build/, apply/run.log and its sums; BAD: a listed file that does not match; NOSUMS: no SHA256SUMS
        check = ('echo ran "$@"; for out; do :; done; mkdir -p "$out/build" "$out/apply"; echo o > "$out/build/o"; echo log > "$out/apply/run.log"; '
                 'cd "$out"; [ -n "$NOSUMS" ] || sha256sum apply/run.log > SHA256SUMS; '
                 '[ -z "$BAD" ] || echo "$BAD  apply/run.log" > SHA256SUMS; exit ${STUB_RC:-0}')
        head = 'group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\tcopy_s\tcopy\n'
        hang = f'echo cut > {self.d}/cut; sleep 60'
        cases = (  # name, cores, --copy-to, check env, copy command, copy limit, verdict, text of the note, copy ran
            ('too few cores', 2 * targets - 1, True, {}, dc['copy'], 30, 'NOTRUN', f'exit 77 (NOTRUN), VERDICT DC NOTRUN: 26', False),
            ('no destination', 2 * targets, False, {}, dc['copy'], 30, 'NOTRUN', 'no --copy-to', False),
            ('passed and copied', 2 * targets, True, {}, dc['copy'], 30, 'PASS', 'evidence copied and verified', True),
            ('passed, the copy fails', 2 * targets, True, {}, 'exit 1', 30, 'NOTRUN', 'evidence not copied: rc 1', True),
            ('passed, nothing to verify', 2 * targets, True, {'NOSUMS': '1'}, dc['copy'], 30, 'NOTRUN', 'evidence not copied: rc 1', True),
            ('passed, the copy hangs', 2 * targets, True, {}, hang, 1, 'NOTRUN', 'evidence not copied: TIMEOUT after 1 s', True),
            ('passed, the copy does not verify', 2 * targets, True, {'BAD': '0' * 64}, dc['copy'], 30, 'FAIL', 'does not verify', True),
            ('failed and copied', 2 * targets, True, {'STUB_RC': '1'}, dc['copy'], 30, 'FAIL', 'rc 1; evidence copied', True),
            ('failed, the copy fails', 2 * targets, True, {'STUB_RC': '1'}, 'exit 1', 30, 'FAIL', 'rc 1; evidence not copied', True),
            ('failed, the copy hangs', 2 * targets, True, {'STUB_RC': '1'}, hang, 1, 'FAIL', 'rc 1; evidence not copied: TIMEOUT', True))
        for n, (name, cores, to, env, copy, limit, verdict, why, ran) in enumerate(cases):
            for stub, body in (('nproc', f'echo {cores}'), ('python3', check)):
                (bin_ / stub).write_text(f'#!/bin/sh\n{body}\n')
                (bin_ / stub).chmod(0o755)
            dest = self.d / f'copy{n}'
            groups = head + '\t'.join(('DC', 'tcp', '1', '1', '40', 'test', '-', dc['command'], str(limit), copy)) + '\n'
            (self.d / 'plan.tsv').write_text('row\ttier\tgroups\ttests\tgates\treps\ttransport\tmembers\twall_min\nK001\ta\tDC\t-\t-\t-\ttcp\t3\t1\n')
            with mock.patch.dict(os.environ, dict(env, PATH=f'{bin_}{os.pathsep}{os.environ["PATH"]}')), \
                    mock.patch.object(cr, 'supervise', wraps=cr.supervise) as under:
                self.go('--rows', 'K001', *(['--copy-to', str(dest)] if to else []), groups=groups)
            self.assertEqual([c.args[1] for c in under.call_args_list], [40, limit] if ran else [40], f'{name}: each under its own limit')
            got = cr.table(self.out / 'groups.tsv')[0]
            self.assertEqual((got['verdict'], got['status']), (verdict, 'done'), f'{name}: {got["note"]}')
            self.assertIn(why, got['note'], name)
            self.assertEqual('evidence copy: ' in (self.out / 'logs/DC.log').read_text(), ran, name)
            if name == 'passed and copied':
                self.assertTrue((dest / 'decoder/apply/run.log').is_file())
                self.assertFalse((dest / 'decoder/build').exists())
        self.assertEqual(cr.with_copy('PASS', 'n', 'timeout', 0, 5)[0], 'NOTRUN', 'a copy cut at its limit is no copy, whatever it exits')

    def test_a_copy_without_a_destination_passes_nothing(self):
        head = 'group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\tcopy_s\tcopy\n'
        self.go('--rows', 'K001', groups=head + 'OK\ttcp\t3\t1\t30\ttest\t-\ttrue\t30\ttrue\n')
        v = self.verdicts()['K001']
        self.assertEqual(v['verdict'], 'NOTRUN')
        self.assertIn('no --copy-to', v['reason'])

    def test_copy_destination(self):
        groups = 'group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\nOK\ttcp\t3\t1\t30\ttest\t-\techo "to={COPY_TO}"\n'
        self.assertEqual(self.go('--rows', 'K001', '--copy-to', str(self.d / 'away'), groups=groups)[0], 0)
        self.assertIn(f'to={self.d / "away"}\n', (self.out / 'logs/OK.log').read_text())
        inside = self.d / 'inside'
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.d)  # outside Git: only the absolute-path rule refuses a relative destination
        subprocess.run(['git', 'init', '-q', str(self.d / 'repo')], check=True)  # a gate host runs from an archive, not a repository
        (self.d / 'used/decoder').mkdir(parents=True)  # an earlier copy: refused at start, not after the two-hour check
        for bad, out in ((str(self.d / 'used'), None), ('relative', None), (str(self.d / 'repo/away'), None), (str(inside / 'x'), inside), (str(inside), inside)):
            with self.assertRaises(SystemExit, msg=bad):
                self.go('--rows', 'K001', '--copy-to', bad, out=out, groups=groups)

    def test_a_group_without_a_judgeable_proof_is_refused(self):
        head = 'group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\n'
        for line, extra, why in (('SR\trdma\t-', (), 'rdma without'), ('OK\tany\t-', ('--transport', 'rdma'), 'rdma without'),
                                 ('OK\ttcp\t@member', (), 'unknown proof'), ('OK\trdma\t@members', (), 'no member proof exists')):
            g, t, proof = line.split('\t')
            err = io.StringIO()
            with self.assertRaises(SystemExit, msg=line), contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                (self.d / 'groups.tsv').write_text(head + f'{g}\t{t}\t3\t1\t30\ttest\t{proof}\ttrue\n')
                cr.main(['--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--list', *extra])
            self.assertIn(why, err.getvalue(), line)
        self.assertEqual(cr.unproven(argparse.Namespace(transport='rdma', groups_all={
            x['group']: x for x in cr.table(ROOT / 'scripts/candidate_groups.tsv')})), [])

    def test_rdma_soak_needs_every_member_and_mount(self):
        """GENERATED soak output as scripts/soak.py keeps it: o/result.json's schedule and o/logs."""
        g = next(x for x in cr.table(ROOT / 'scripts/candidate_groups.tsv') if x['group'] == 'SR')
        o = self.d / 'sr/o'
        schedule = [dict(at=1, kind='client', victim=0), dict(at=2, kind='add', victim=6), dict(at=3, kind='client', victim=0),
                    dict(at=4, kind='client', victim=1), dict(at=5, kind='clean', victim=2)]
        logs = [f'n{i}.log' for i in range(1, 7)] + [f'mnt-{x}.log' for x in ('0', '1', 'final-0', 'final-1', '0-r1', '0-r3', '1-r4')]
        (o / 'logs').mkdir(parents=True)
        (o / 'result.json').write_text(json.dumps(dict(verdict='PASS', schedule=schedule)))

        def line(name, dev='d0'):
            prog = 'efs-fuse' if name.startswith('mnt') else 'efsd'
            return f'==== start\n2026-11-24T10:00:00Z {prog}: transport rdma: rdma on {dev} (TCP carries setup)\nmore\n'
        for name in logs:
            (o / 'logs' / name).write_text(line(name))
        judge = lambda: cr.outcome('SR', g, 0, 'done', '', self.d, 'd0')  # noqa: E731
        self.assertEqual(judge()[0], 'PASS', judge()[1])
        for name in logs:  # each one missing, silent, or on tcp
            for text in (None, 'no line\n', line(name) + 'efsd: transport tcp (EFS_TRANSPORT=tcp)\n', line(name, 'd01')):
                (o / 'logs' / name).unlink() if text is None else (o / 'logs' / name).write_text(text)
                self.assertEqual(judge()[0], 'NOTRUN', f'{name}: {text!r}')
                (o / 'logs' / name).write_text(line(name))
        (o / 'logs/mnt-1-extra.log').write_text('no line\n')  # a log nothing planned is read too
        self.assertIn('mnt-1-extra.log has no transport line', judge()[1])
        (o / 'logs/mnt-1-extra.log').unlink()
        (o / 'result.json').unlink()
        self.assertIn('no result.json', judge()[1])
        self.assertEqual(cr.outcome('SK', dict(g, proof='-'), 0, 'done', '', self.d)[0], 'PASS')

    def test_soak_memory_verdict_decides_its_row(self):
        """K183 asks SK for its memory verdict: FAIL fails the row, none leaves it NOTRUN; a NOTRUN passes only when
        the run length is its only reason and a mount was compared with its cap (the coordinator's reading of D68)."""
        node = dict(role='node-1', verdict='NOTRUN', reason='trend not judged: restarted, 6 processes in the load window')
        capped = 'peak 175.9 MiB within cap 821.5 MiB; '
        mount = dict(role='client-0', peak_mib=175.9, cap_mib=821.5, verdict='NOTRUN',
                     reason=capped + 'trend not judged: 0.98 h in the load window, under 12 h')
        short = dict(verdict='NOTRUN', judged=[node, mount, dict(mount, reason=capped + 'trend not judged: no sample in the load window')])
        other = lambda **change: dict(verdict='NOTRUN', judged=[node, dict(mount, **change)])
        plan = {r['row']: r for r in cr.table(ROOT / 'scripts/candidate_plan.tsv')}
        a = argparse.Namespace(groups_all={g['group']: g for g in cr.table(ROOT / 'scripts/candidate_groups.tsv')},
                               transport='tcp', skip='', rdma_dev=None, make_test=None)
        (self.d / 'sk/o').mkdir(parents=True)
        judged = lambda row, rc: cr.checks(plan[row], {'SK': dict(status='done', verdict=rc, note='rc', wall_s='1')}, None, self.d, a)
        sk = lambda row, rc='PASS': next(v for k, v, *_ in judged(row, rc) if k == 'SK')
        self.assertEqual(sk('K183'), 'NOTRUN')  # no result.json
        for said, want in ((short, 'PASS'), (dict(verdict='NOTRUN'), 'NOTRUN'), (dict(verdict='NOTRUN', judged=[node]), 'NOTRUN'),
                           (other(reason='no cap: settings not read; trend not judged: 0.98 h in the load window, under 12 h', cap_mib=None), 'NOTRUN'),
                           (other(reason=capped + 'outside the bounded regions undecided, whole 0.1'), 'NOTRUN'),
                           (other(reason=capped + 'outside the bounded regions growing while the large mappings are growing: x'), 'NOTRUN'),
                           (other(reason=capped + 'trend not judged: samples in 3 of 60 blocks'), 'NOTRUN'),
                           (dict(verdict='NOTRUN', judged=[dict(node, reason='resident undecided, whole 0.4'), mount]), 'NOTRUN'),
                           ('text', 'NOTRUN'), ({}, 'NOTRUN'), (dict(verdict='FAIL'), 'FAIL'), (dict(verdict='PASS'), 'PASS')):
            (self.d / 'sk/o/result.json').write_text(json.dumps(dict(rss=said)))
            self.assertEqual(sk('K183'), want, said)
        self.assertEqual(sk('K183', 'FAIL'), 'FAIL')  # memory cannot rescue a failed soak
        (self.d / 'sk/o/result.json').write_text(json.dumps(dict(rss=short)))
        self.assertEqual(sk('K198'), 'PASS')  # the mount memory row asks too
        self.assertIn('under its cap', next(w for k, v, w, *_ in judged('K198', 'PASS') if k == 'SK'))
        (self.d / 'sk/o/result.json').write_text(json.dumps(dict(rss=dict(verdict='FAIL'))))
        self.assertEqual(sk('K198'), 'FAIL')
        self.assertEqual(sk('K015'), 'PASS')  # a row that does not ask is judged by the soak alone

    def batch(self, rows, command, timeout=30, proof='-', group='OT', transport='tcp'):
        """One own-run batch group and plan rows (row, reps) on it."""
        (self.d / 'plan.tsv').write_text('row\ttier\tgroups\ttests\tgates\treps\ttransport\tmembers\twall_min\n' + ''.join(
            f'{r}\ta\t{group}\t-\t-\t{group}={x}\t{transport}\t3\t1\n' for r, x in rows))
        return (f'group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\n'
                f'{group}\t{transport}\t3\t1\t{timeout}\ttest\t{proof}\t{command}\n')

    def fake_batch(self, owed, ran, logs=None, after='', group='OT'):
        """A script writing what run_cmds.sh writes: owed {label: reps}, ran [(label, i, rc)], logs {label-i: text}."""
        def tsv(head, rows):  # the text of a printf: literal backslash-t and backslash-n
            return ''.join('\\t'.join(map(str, r)) + '\\n' for r in [head, *rows])
        planned, results = tsv(('label', 'reps'), owed.items()), tsv(('label', 'i', 'rc', 'seconds'), [(*r, 1) for r in ran])
        body = ['set -e', f'd="$1/{group.lower()}/x"; mkdir -p "$d"', f'printf "{planned}" > "$d/planned.tsv"', f'printf "{results}" > "$d/results.tsv"']
        body += [f'echo "{text}" > "$d/{name}.log"' for name, text in (logs or {}).items()]
        (self.d / 'batch.sh').write_text('\n'.join(body + [after]) + '\n')
        return f'bash {self.d}/batch.sh {{DIR}}'

    def test_ceiling_leaves_only_the_cut_repetitions_notrun(self):
        """Tonight's OT: 100 repetitions owed, 92 ran with rc 0, then the ceiling."""
        owed = {'a': 79, 'b': 12, 'part': 3, 'none': 6}
        ran = [(k, i, 0) for k, n in (('a', 79), ('b', 12), ('part', 1)) for i in range(1, n + 1)]
        self.assertEqual((sum(owed.values()), len(ran)), (100, 92))
        cmd = self.fake_batch(owed, ran, after='echo cut > "$1/../cut"; sleep 60')
        groups = self.batch([('K001', 'a+b'), ('K002', 'part'), ('K003', 'none'), ('K004', 'a+none'), ('K005', '*'), ('K006', '-')], cmd, timeout=1)
        rc, text = self.go(groups=groups)
        v = self.verdicts()
        self.assertEqual({k: x['verdict'] for k, x in v.items()},
                         dict(K001='PASS', K002='NOTRUN', K003='NOTRUN', K004='NOTRUN', K005='NOTRUN', K006='NOTRUN'))
        self.assertEqual(rc, 1)  # a cut batch fails the run though no row is FAIL
        self.assertIn('CUT at the ceiling: OT: ', text)
        self.assertIn('cut: none: 0 of 6 repetitions ran; part: 1 of 3 repetitions ran', text)
        self.assertIn('92 ran, 8 did not', cr.table(self.out / 'groups.tsv')[0]['note'])
        self.assertIn('part: 1 of 3 repetitions ran', v['K002']['reason'])
        self.assertIn('OT/a:PASS,OT/none:NOTRUN', v['K004']['checks'])
        a = self.out
        verdicts = lambda *x, **k: [self.table_of(cr.combine(list(x), **k)[0])[r].split('|')[2].strip() for r in ('K001', 'K002', 'K005')]
        self.assertEqual(verdicts(a), ['PASS', 'NOTRUN', 'NOTRUN'])
        ignore = [f'{a}:OT']

        def second(ran_part, after='echo end > "$1/../cut"'):  # another attempt of the same plan
            self.fake_batch(owed, [x for x in ran if x[0] != 'part'] + [('part', i, 0) for i in range(1, ran_part + 1)]
                            + [('none', i, 0) for i in range(1, 7)], after=after)
            self.go(groups=groups)
            return self.out
        whole = second(3)
        self.assertEqual(verdicts(a, whole), ['PASS', 'NOTRUN', 'NOTRUN'])  # the cut stays until the operator ignores it
        self.assertEqual(verdicts(a, whole, ignore=ignore), ['PASS', 'PASS', 'PASS'])
        cut = second(2, after='echo cut > "$1/../cut"; sleep 60')  # that attempt did not run the whole label either
        self.assertEqual(verdicts(a, cut, ignore=ignore), ['PASS', 'NOTRUN', 'NOTRUN'])
        self.assertEqual(verdicts(a, cut, ignore=ignore + [f'{cut}:OT'])[1:], ['NOTRUN', 'NOTRUN'])

    def test_a_batch_the_driver_died_in_passes_nothing(self):
        cmd = self.fake_batch({'a': 1}, [('a', 1, 0)])
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])
        with mock.patch.object(cr, 'outcome', side_effect=RuntimeError('boom')), self.assertRaises(RuntimeError):
            self.go(groups=self.batch([('K001', 'a')], cmd))
        left = signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        self.assertEqual(left, mask)  # a blocked SIGTERM would be inherited by every process started after
        self.out = self.d / 'out1'
        v = self.verdicts()['K001']
        self.assertEqual(v['verdict'], 'NOTRUN', v['reason'])
        self.assertIn('started, no record', v['reason'])

    def test_a_row_fails_only_on_its_own_repetitions(self):
        cmd = self.fake_batch({'a': 1, 'b': 2, 'c': 1}, [('a', 1, 0), ('b', 1, 0), ('b', 2, 7), ('c', 1, 0)],
                              {'c-1': 'VERDICT K9 FAIL lost'}, after='exit 1')
        rc, text = self.go(groups=self.batch([('K001', 'a'), ('K002', 'a+b')], cmd))
        v = self.verdicts()
        self.assertEqual((v['K001']['verdict'], v['K002']['verdict'], rc), ('PASS', 'FAIL', 1))
        self.assertIn('b rep 2 rc 7', v['K002']['reason'])
        self.assertEqual(v['no row: OT/c']['verdict'], 'FAIL')  # c failed and no row names it
        self.assertNotIn('no row: OT/b', v)
        text, bad = cr.combine([self.out])
        self.assertTrue(bad)
        self.assertIn('| no row: OT/c | FAIL |', text)

    def test_a_failed_group_that_fails_no_row_gets_its_own_line(self):
        cmd = self.fake_batch({'a': 1}, [('a', 1, 0)], after='exit 2')
        rc, _ = self.go(groups=self.batch([('K001', 'a')], cmd))
        v = self.verdicts()
        self.assertEqual((v['K001']['verdict'], v['no row: OT']['verdict'], rc), ('PASS', 'FAIL', 1))
        self.assertIn('rc 2', v['no row: OT']['reason'])

    def test_a_failed_gate_that_no_row_names(self):
        self.go('--rows', 'K024', '--groups', 'Q6T')  # malformed run.json: K024 fails on g1, nothing is left over
        self.assertNotIn('no row:', (self.out / 'results.tsv').read_text())
        (self.d / 'plan.tsv').write_text((self.d / 'plan.tsv').read_text() + 'K030\ta\tQ6R\t-\t*=g2\t-\ttcp\t3\t1\n')
        rc, _ = self.go('--rows', 'K030', '--transport', 'rdma', '--rdma-dev', 'mlx5_0', '--rdma-ip', '10.0.0.1')  # Q6R: g1 FAIL, g2 PASS
        self.assertEqual((self.verdicts()['no row: Q6R/g1']['verdict'], rc), ('FAIL', 1))
        text, bad = cr.combine([self.out])
        self.assertEqual((bad, '| no row: Q6R/g1 | FAIL |' in text), (True, True))

    def test_a_dead_driver_keeps_a_failure_no_row_names(self):
        self.go('--rows', 'K001')
        self.base = self.out
        d = self.attempt('dead-batch', [('K023', 'NOTRUN', 'OT', 'OT/a:NOTRUN')], 'OT\tstarted\t\t0\tlogs/OT.log\tNOTRUN\tstarted, no record\n', complete='interrupted')
        x = d / 'ot' / 'x'
        x.mkdir(parents=True)
        (x / 'results.tsv').write_text('label\ti\trc\tseconds\nz\t1\t3\t1\n')
        text, bad = cr.combine([d], incomplete_ok=True)
        self.assertEqual((bad, '| no row: OT/z | FAIL |' in text, '| NOTRUN |' in self.table_of(text)['K023']), (True, True, True))

    def test_rdma_batch_proof_is_per_repetition(self):
        line = 'MEMBER-TRANSPORT n3.log efsd: transport rdma: rdma on mlx5_0 (TCP carries setup)'
        tcp = line + '\nMEMBER-TRANSPORT n4.log efsd: transport tcp (EFS_TRANSPORT=tcp)'
        cmd = self.fake_batch({'a': 1, 'b': 2, 'c': 1}, [('a', 1, 0), ('b', 1, 0), ('b', 2, 0), ('c', 1, 0)],
                              {'a-1': line, 'b-1': line, 'b-2': 'quiet', 'c-1': tcp}, group='OR')
        groups = self.batch([('K001', 'a'), ('K002', 'b'), ('K003', '*'), ('K004', 'c')], cmd, proof='@members', group='OR', transport='rdma')
        self.go('--transport', 'rdma', '--rdma-dev', 'mlx5_0', '--rdma-ip', '10.0.0.1', groups=groups)
        v = self.verdicts()
        self.assertEqual([v[k]['verdict'] for k in ('K001', 'K002', 'K003', 'K004')], ['PASS', 'NOTRUN', 'NOTRUN', 'NOTRUN'])
        self.assertIn('transport not shown by rep 2: no member start line', v['K002']['reason'])
        self.assertIn('transport tcp', v['K004']['reason'])
        self.assertEqual(cr.table(self.out / 'groups.tsv')[0]['verdict'], 'NOTRUN')

    def test_run_cmds_writes_what_it_owes_first(self):
        cmds = self.d / 'c.cmds'
        cmds.write_text('# note\nalpha\t2\ttrue\n\nbeta\t1\techo ran\n')
        run = [str(ROOT / 'scripts/evidence/x6/run_cmds.sh'), str(self.d), str(self.d), str(self.d / 'o'), 'n', 'tcp', str(cmds)]
        subprocess.run(['bash', *run], check=True, env=dict(os.environ, PLAN_ONLY='1'))
        self.assertEqual((self.d / 'o/n/planned.tsv').read_text(), 'label\treps\nalpha\t2\nbeta\t1\n')
        self.assertEqual(sorted(p.name for p in (self.d / 'o/n').iterdir()), ['planned.tsv'])

    def test_a_repetition_log_gets_the_members_transport_lines(self):
        """From logs kept under $T, and from the shared helper whose caller deletes its work directory: members and mounts."""
        line = 'efsd: transport rdma: rdma on d0 (TCP carries setup)'
        mount = line.replace('efsd', 'efs-fuse')
        (self.d / 'helper.py').write_text(
            'import shutil, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\nimport k33_daemons as k\n'
            'w = Path(sys.argv[2])\nc = k.Cluster(w, "c", [1, 2, 3], {})\n'
            f'for i in (1, 2) if sys.argv[3:] else (1, 2, 3): (c.dir / f"n{{i}}.log").write_text("2026 {line}\\n")\n'
            f'm = c.dir / "mnt.log"; m.write_text("2026 {mount}\\n"); c.mount_logs.append(m)\n'
            'if sys.argv[3:] == ["mute"]: (c.dir / "n3.log").write_text("died early\\n")\n'
            'try: c.stop_all()\nexcept AssertionError as e: print(e)  # an unshown member fails a real test; here the lines count\n'
            'shutil.rmtree(c.dir)\n')
        cmds = self.d / 'c.cmds'
        cmds.write_text(f'kept\t1\tmkdir $T/logs && echo "x {line}" > $T/logs/efsd-n1.log && echo "x {mount}" > $T/logs/fuse-peer.log\n'
                        f'deleted\t1\t{sys.executable} {self.d}/helper.py {ROOT}/tests $T\n'
                        f'mute\t1\t{sys.executable} {self.d}/helper.py {ROOT}/tests $T mute\n'
                        f'nolog\t1\t{sys.executable} {self.d}/helper.py {ROOT}/tests $T nolog\n'
                        f'tcpmount\t1\techo "x {line}" > $T/n1.log && echo "x efs-fuse: transport tcp (EFS_TRANSPORT=tcp)" > $T/mnt.log\n'
                        f'nomount\t1\techo "x {line}" > $T/n1.log && : > $T/mnt-0.log\n')
        subprocess.run(['bash', str(ROOT / 'scripts/evidence/x6/run_cmds.sh'), str(self.d), str(self.d), str(self.d / 'o'), 'n', 'rdma', str(cmds)],
                       check=True, capture_output=True, env=dict(os.environ, RDMA_DEV='d0', RDMA_IP='10.0.0.1', TMPDIR=str(self.d)))
        logs = {n: (self.d / f'o/n/{n}-1.log').read_text() for n in ('kept', 'deleted', 'mute', 'nolog', 'tcpmount', 'nomount')}
        self.assertEqual({n: not cr.rep_unshown(t, 'd0') for n, t in logs.items()},
                         dict(kept=True, deleted=True, mute=False, nolog=False, tcpmount=False, nomount=False), logs)
        for want in ('MEMBER-TRANSPORT n2.log efsd: transport rdma', 'MEMBER-TRANSPORT mnt.log efs-fuse: transport rdma'):
            self.assertIn(want, logs['deleted'])
        for name in ('mute', 'nolog'):  # a declared member without a transport line, or without a log at all
            self.assertIn('MEMBER-TRANSPORT-NONE n3.log', logs[name])
        self.assertIn('MEMBER-TRANSPORT fuse-peer.log efs-fuse: transport rdma', logs['kept'])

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

    def test_interrupt_while_the_group_starts(self):
        """Every stop request that arrives before the driver waits on the group still kills it and writes its record."""
        real = subprocess.Popen.__init__
        text = (self.d / 'groups.tsv').read_text().replace('echo run >> {DIR}/count', 'sleep 60')
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
            started = []

            def init(p, args, *x, **k):
                real(p, args, *x, **k)
                if k.get('start_new_session') and args[0] == 'bash':
                    started.append(p)
                    signal.raise_signal(sig)
            with mock.patch.object(subprocess.Popen, '__init__', init):
                self.assertEqual(self.go('--rows', 'K001', groups=text)[0], 1, sig.name)
            self.assertIn('interrupted', self.verdicts()['K001']['reason'], sig.name)
            self.assertIsNotNone(started[0].poll(), sig.name)

    def test_an_ignored_hangup_stops_nothing(self):
        self.addCleanup(signal.signal, signal.SIGHUP, signal.getsignal(signal.SIGHUP))
        signal.signal(signal.SIGHUP, signal.SIG_IGN)  # as under nohup
        # the group outlives one 0.2 s poll, where a pending request is looked for (Linux keeps a blocked ignored signal pending)
        text = (self.d / 'groups.tsv').read_text().replace('echo run >> {DIR}/count', f'kill -HUP {os.getpid()}; sleep 1')
        self.assertEqual(self.go('--rows', 'K001', groups=text)[0], 0, 'not an interrupted run')
        self.assertEqual(self.verdicts()['K001']['verdict'], 'PASS')

    def attempt(self, name, rows, groups='', complete='complete'):
        """A hand-made attempt directory (rows: row, verdict, groups, checks) with its sums, for the combine rules."""
        d = self.d / name
        d.mkdir()
        plan = cr.table(self.base / 'results.tsv')[0]['plan']
        (d / 'results.tsv').write_text('row\tverdict\treason\twall_s\tgroups\tsha\thost\tplan\tchecks\n' + ''.join(
            f'{r}\t{v}\tx\t1\t{g}\t{SHA}\t{name}\t{plan}\t{c}\n' for r, v, g, c in rows))
        (d / 'groups.tsv').write_text(cr.GROUP_HEAD + groups)
        if complete:
            (d / 'complete').write_text(complete + '\n')
        sums = ''.join(f'{__import__("hashlib").sha256((d / n).read_bytes()).hexdigest()}  {n}\n' for n in ('results.tsv', 'groups.tsv') + (('complete',) if complete else ()))
        (d / 'SHA256SUMS').write_text(sums)
        return d

    def table_of(self, text):
        return {l.split('|')[1].strip(): l for l in text.splitlines() if l.startswith('| K0')}

    def test_combine(self):
        self.go('--rows', 'K001,K004,K005,K022')
        self.base = a = self.out
        b = self.attempt('host-b', [('K001', 'NOTRUN', 'OK', 'OK:NOTRUN'), ('K004', 'PASS', 'SR', 'SR:PASS'), ('K022', 'PASS', 'Q3T,Q3R', 'Q3R/g1:PASS')],
                         'OK\tdone\t-2\t1.0\tlogs/OK.log\tNOTRUN\tinterrupted\n')
        text, bad = cr.combine([a, b])
        t = self.table_of(text)
        self.assertEqual((bad, 'NOTRUN' in t['K001'].split('|')[2]), (True, True))  # PASS on one host and NOTRUN on the other is NOTRUN
        self.assertIn('| PASS |', t['K004'])  # the tcp host did not write the rdma check
        self.assertIn('| PASS |', t['K022'])  # tcp attempt and rdma attempt together
        self.assertIn('| FAIL |', t['K005'])  # K005's BAD failed here
        text, _ = cr.combine([a, b], ignore=[f'{b}:OK'])  # the operator read the log of the interrupted group
        self.assertIn('| PASS |', self.table_of(text)['K001'])
        self.assertIn('ignored by operator', self.table_of(text)['K001'])
        self.assertIn('was NOTRUN (interrupted)', self.table_of(text)['K001'])
        text, bad = cr.combine([a, b], ignore=[f'{a}:BAD'])  # a FAIL cannot be ignored
        self.assertIn('| FAIL |', self.table_of(text)['K005'])
        self.assertIn('cannot be ignored', text)
        with self.assertRaises(SystemExit):
            cr.combine([a, b], ignore=[f'{b}:NOSUCH'])
        for bad_args in ([a, self.d / 'missing'], [a, a]):
            with self.assertRaises(SystemExit):
                cr.combine(bad_args)

    def test_combine_refusals(self):
        self.go('--rows', 'K001')
        self.base = a = self.out
        row = [('K001', 'PASS', 'OK', 'OK:PASS')]
        unfinished = self.attempt('unfinished', row, 'OK\tstarted\t\t0\tlogs/OK.log\tNOTRUN\tstarted, no record\n', complete='')
        with self.assertRaises(SystemExit):  # no finish marker
            cr.combine([a, unfinished])
        text, _ = cr.combine([a, unfinished], incomplete_ok=True)  # started with no record counts as NOTRUN, no pseudo-row
        self.assertIn('| NOTRUN |', self.table_of(text)['K001'])
        self.assertNotIn('group OK', text)
        failed = self.attempt('failed', row, 'OK\tdone\t1\t1.0\tlogs/OK.log\tFAIL\trc 1\n', complete='interrupted')
        self.assertIn('| FAIL |', self.table_of(cr.combine([a, failed], incomplete_ok=True)[0])['K001'])  # the FAIL recorded in groups.tsv counts
        (failed / 'results.tsv').write_text((failed / 'results.tsv').read_text().replace('PASS', 'FAIL'))
        with self.assertRaises(SystemExit):  # results.tsv no longer matches SHA256SUMS
            cr.combine([a, failed], incomplete_ok=True)
        other = self.attempt('other-plan', row)
        (other / 'results.tsv').write_text((other / 'results.tsv').read_text().replace(cr.table(a / 'results.tsv')[0]['plan'], 'f' * 16))
        (other / 'SHA256SUMS').write_text('')
        with self.assertRaises(SystemExit):
            cr.combine([a, other])

    def test_started_without_record(self):
        with mock.patch.object(cr, 'run_group', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                self.go('--rows', 'K001')
        self.out = self.d / 'out1'
        self.assertEqual(self.verdicts()['K001']['verdict'], 'NOTRUN')
        self.assertIn('started, no record', self.verdicts()['K001']['reason'])
        self.assertFalse((self.out / 'complete').exists())
        self.assertIn('started', (self.out / 'groups.tsv').read_text())

    def test_interrupted_cell_with_a_fail_line(self):
        text = (self.d / 'groups.tsv').read_text().replace('echo run >> {DIR}/lastcount', 'true').replace(
            'echo run >> {DIR}/count', 'true')
        text += f'Q9T\ttcp\t3\t1\t30\ttest\t-\techo "[2026-11-24T10:00:00.123+00:00] gate g1 FAIL boom"; kill -INT {os.getpid()}; sleep 30\n'
        (self.d / 'plan.tsv').write_text((self.d / 'plan.tsv').read_text() + 'K026\ta\tQ9T\t-\t*=g1\t-\ttcp\t3\t1\n')
        self.assertEqual(self.go('--rows', 'K026', groups=text)[0], 1)  # an interrupted attempt exits non-zero
        self.assertEqual(self.verdicts()['K026']['verdict'], 'FAIL')

    def test_skip_is_not_pass(self):
        self.go('--rows', 'K001')
        a = self.out
        self.base = a
        # a check every attempt skipped is NOTRUN; a SKIP next to a PASS counts for nothing
        only = self.attempt('only-skip', [('K001', 'NOTRUN', 'OK', 'OK:SKIP')])
        self.base = a
        self.assertIn('| NOTRUN |', self.table_of(cr.combine([only])[0])['K001'])
        self.assertIn('| PASS |', self.table_of(cr.combine([a, only])[0])['K001'])
        # --ignore leaves the check in place: ignoring the only attempt's NOTRUN does not make it PASS
        nr = self.attempt('nr', [('K001', 'NOTRUN', 'OK', 'OK:NOTRUN')], 'OK\tdone\t3\t1.0\tlogs/OK.log\tNOTRUN\tx\n')
        self.assertIn('| NOTRUN |', self.table_of(cr.combine([nr], ignore=[f'{nr}:OK'])[0])['K001'])
        # G not run here and no --make-test: its tests are SKIP, not written as absent
        self.go('--rows', 'K018', '--transport', 'rdma', '--rdma-dev', 'mlx5_0', '--rdma-ip', '10.0.0.1')  # G is a tcp group
        self.assertIn('G/test_raft:SKIP', self.verdicts()['K018']['checks'])
        self.assertEqual(self.verdicts()['K018']['verdict'], 'NOTRUN')

    def test_skip_leaves_groups_out(self):
        self.go('--rows', 'K001,K004', '--skip', 'OK')
        self.assertFalse((self.out / 'count').exists())  # OK never ran
        self.assertIn('OK:SKIP', self.verdicts()['K001']['checks'])
        self.assertIn('skipped in this attempt: OK', self.verdicts()['K001']['reason'])
        gr = {'timeout_s': 30, 'proof': '-', 'transport': 'tcp'}
        self.assertEqual(cr.outcome('K106', gr, 0, 'done', 'VERDICT K106 PASS 30 of 30\n', self.out), ('PASS', 'rc 0, VERDICT K106 PASS 30 of 30'))
        self.assertEqual(self.verdicts()['K001']['verdict'], 'NOTRUN')
        with self.assertRaises(SystemExit):
            self.go('--skip', 'NOSUCH')

    def test_signal_during_kill_keeps_the_record(self):
        # a second SIGINT while the tree is being killed must not lose the group's record or its FAIL
        real = cr.kill_tree
        def noisy(p):
            os.kill(os.getpid(), signal.SIGINT)  # ignored while killing
            real(p)
        with mock.patch.object(cr, 'kill_tree', noisy):
            self.go('--rows', 'K023', '--groups', 'OT')
        self.assertEqual(self.verdicts()['K023']['verdict'], 'FAIL')
        self.assertEqual((self.out / 'complete').read_text(), 'interrupted\n')  # the held stop request stopped the run after the record

    def test_wait_group_answers_at_the_ceiling(self):
        """The real wait: the other ceiling cases replace it. A group still running at its ceiling, and one that ended."""
        for command, ceiling, want in ((['sleep', '30'], 0, ('timeout', -9)), (['true'], 30, ('done', 0))):
            p = subprocess.Popen(command)
            try:
                self.assertEqual(cr.wait_group(p, ceiling), want)
            finally:
                p.kill()
                p.wait()

    def test_no_window_skips_the_kill_or_the_sweep(self):
        """Stop requests stay blocked from before a group starts until after its sweep; an error in the wait still kills."""
        seen, real = [], {n: getattr(cr, n) for n in ('wait_group', 'kill_tree', 'sweep')}
        text = (self.d / 'groups.tsv').read_text().replace('echo run >> {DIR}/count', 'sleep 60')

        def spy(name, then=None):
            def f(*x):
                seen.append((name, cr.STOPS <= signal.pthread_sigmask(signal.SIG_BLOCK, [])))
                return then(*x) if then else real[name](*x)
            return f

        def late(p, ceiling):  # the stop request lands as the ceiling is hit
            signal.raise_signal(signal.SIGTERM)
            seen.append(('still here', True))
            return 'timeout', -9
        with mock.patch.multiple(cr, wait_group=spy('wait_group', late), kill_tree=spy('kill_tree'), sweep=spy('sweep')):
            self.assertEqual(self.go('--rows', 'K001', groups=text)[0], 1)
        self.assertEqual(seen, [('wait_group', True), ('still here', True), ('kill_tree', True), ('sweep', True)])
        self.assertIn('OK\ttimeout', (self.out / 'groups.tsv').read_text())
        self.assertEqual((self.out / 'complete').read_text(), 'interrupted\n')
        started = []

        def broken(p, ceiling):
            started.append(p)
            raise OSError('wait broke')
        seen.clear()
        with mock.patch.multiple(cr, wait_group=broken, kill_tree=spy('kill_tree'), sweep=spy('sweep')), self.assertRaises(OSError):
            self.go('--rows', 'K001', groups=text)
        self.assertEqual(seen, [('kill_tree', True), ('sweep', True)])
        self.assertIsNotNone(started[0].poll())

    def test_stop_after_the_kill_keeps_a_timeout_fail(self):
        real = cr.kill_tree
        def late(p):
            real(p)
            os.kill(os.getpid(), signal.SIGTERM)  # lands just after kill_tree returns
        with mock.patch.object(cr, 'kill_tree', late):
            self.assertEqual(self.go('--rows', 'K027', '--groups', 'HANG')[0], 1)
        self.assertIn('HANG\ttimeout', (self.out / 'groups.tsv').read_text())
        self.assertEqual((self.out / 'complete').read_text(), 'interrupted\n')
        self.base = self.out
        self.assertIn('| FAIL |', self.table_of(cr.combine([self.out], incomplete_ok=True, ignore=[f'{self.out}:HANG'])[0])['K027'])

    def test_started_cell_and_lone_attempt(self):
        self.go('--rows', 'K022')
        a = self.out
        self.base = a
        self.assertIn('| NOTRUN |', self.table_of(cr.combine([a])[0])['K022'])  # the rdma half was never run
        d = self.attempt('cell', [('K022', 'NOTRUN', 'Q3T', 'Q3T/g1:NOTRUN,Q3T/g2:NOTRUN')], 'Q3T\tstarted\t\t0\tlogs/Q3T.log\tNOTRUN\tstarted, no record\n', complete='interrupted')
        (d / 'logs').mkdir()
        (d / 'logs' / 'Q3T.log').write_text('[2026-11-24T10:00:00.123+00:00] gate g1 FAIL boom\n')
        import hashlib
        (d / 'SHA256SUMS').write_text(''.join(f'{hashlib.sha256((d / n).read_bytes()).hexdigest()}  {n}\n' for n in ('results.tsv', 'groups.tsv', 'complete')))
        text, bad = cr.combine([d], incomplete_ok=True, ignore=[f'{d}:Q3T'])
        self.assertEqual((bad, '| FAIL |' in self.table_of(text)['K022']), (True, True))
        with self.assertRaises(SystemExit):  # a group that passed cannot be ignored
            cr.combine([a], ignore=[f'{a}:Q3T'])
        plan = self.d / 'plan.tsv'
        self.assertIn('K003 | NOTRUN | in no attempt', cr.combine([a], plan=plan)[0])

    def test_started_log_is_scanned(self):
        self.go('--rows', 'K001')
        a = self.out
        log = a.parent / 'dead' / 'logs'
        self.base = a
        d = self.attempt('dead', [('K015', 'NOTRUN', 'FL', 'FL:NOTRUN')], 'FL\tstarted\t\t0\tlogs/FL.log\tNOTRUN\tstarted, no record\n', complete='interrupted')
        (d / 'logs').mkdir()
        (d / 'logs' / 'FL.log').write_text('VERDICT K9 FAIL a readback differed\n')
        import hashlib
        (d / 'SHA256SUMS').write_text(''.join(f'{hashlib.sha256((d / n).read_bytes()).hexdigest()}  {n}\n' for n in ('results.tsv', 'groups.tsv', 'complete')))
        self.assertIn('| FAIL |', self.table_of(cr.combine([d], incomplete_ok=True, ignore=[f'{d}:FL'])[0])['K015'])  # unignorable

    def test_g_that_did_not_finish_is_not_a_pass(self):
        mt = self.d / 'mt'
        self.fixture(mt, SHA)
        res = cr.make_test_results(mt, SHA)
        self.assertEqual(cr.test_check('test_raft', res)[1], 'PASS')
        self.assertEqual(cr.test_check('test_raft', res, solid=False)[1], 'NOTRUN')
        self.assertEqual(cr.test_check('test_bad', res, solid=False)[1], 'FAIL')  # a failure in a partial result stays

    def test_wrong_shapes(self):
        for run in (None, [], {'gates': None}, {'gates': [{'gate': 'g'}, 3]}, {'gates': [{'verdict': 'PASS'}]}):
            self.assertIsNone(cr.gate_map(run))
        self.assertEqual(cr.gate_map({'gates': [{'gate': 'g'}]}), {'g': 'FAIL'})  # a gate without a verdict is a FAIL
        self.assertIsNone(cr.dig([], 'host_env'))

    def test_foreign_efsd_is_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / 'efsd'
            fake.symlink_to('/bin/sh')  # not sleep: a multi-call coreutils refuses to run under another name
            p = subprocess.Popen([str(fake), '-c', 'read x; :', '30'], stdin=subprocess.PIPE)
            try:
                line = cr.foreign_line('start')
            finally:
                p.kill(); p.wait(); p.stdin.close()
        # other tests' daemons may be running (make test-all): only this test's process is asserted on
        self.assertRegex(line, r'^FOREIGN start \d\d:\d\d:\d\d efsd processes: [1-9]\d* \| .*load ')
        self.assertRegex(line, rf'\| {p.pid} +\S+ {re.escape(str(fake))} -c read x; : 30 \|')
        self.assertNotIn(str(fake), cr.foreign_line('end'))

    def test_g_runs_without_a_transport_in_its_environment(self):
        groups = ('group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\n'
                  'G\ttcp\t3\t1\t30\ttest\t-\techo "T=${EFS_TRANSPORT-unset}" > {DIR}/g.env\n'
                  'OK\ttcp\t3\t1\t30\ttest\t-\techo "T=${EFS_TRANSPORT-unset}" > {DIR}/ok.env\n')
        with mock.patch.dict(os.environ, {'EFS_TRANSPORT': 'tcp'}):
            self.go('--rows', 'K001,K017', groups=groups)
        self.assertEqual((self.out / 'g.env').read_text(), 'T=unset\n')
        self.assertEqual((self.out / 'ok.env').read_text(), 'T=tcp\n')

    def test_leftovers_are_removed_after_a_kill(self):
        # a daemonized client (own session, outside the group's tree) and its mount, left by a group killed at its ceiling
        out = self.d.resolve() / 'left'
        fake = self.d / 'efs-fuse'
        fake.symlink_to('/bin/sh')
        daemon = ("import subprocess, sys; p = subprocess.Popen([sys.argv[1], '-c', 'while :; do sleep 0.2; done', sys.argv[2]], "
                  "start_new_session=True, stdin=-3, stdout=-3, stderr=-3); open(sys.argv[3], 'w').write(str(p.pid))")
        (self.d / 'daemon.py').write_text(daemon)
        bin_ = self.d / 'bin'
        bin_.mkdir()
        (bin_ / 'fusermount3').write_text(f'#!/bin/sh\necho "$@" >> {self.d}/umounts\n')
        (bin_ / 'fusermount3').chmod(0o755)
        mounts = self.d / 'mounts'
        mounts.write_text(f'efs-fuse {out}/hang/mnt fuse.efs-fuse rw 0 0\nefs-fuse /elsewhere/mnt fuse.efs-fuse rw 0 0\n'
                          f'/dev/x {out}/disk xfs rw 0 0\n')
        groups = ('group\ttransport\tmembers\twall_min\ttimeout_s\tceiling_src\tproof\tcommand\n'
                  f'HANG\ttcp\t3\t1\t1\ttest\t-\t{sys.executable} {self.d}/daemon.py {fake} {{DIR}}/hang/mnt {self.d}/pid; echo cut > {{DIR}}/../cut; sleep 60\n')
        bystander = subprocess.Popen([str(fake), '-c', 'read x; :', f'{out}/older'], stdin=subprocess.PIPE)  # there before the group: never touched
        real = cr.sweep
        try:
            with mock.patch.object(cr, 'sweep', lambda roots, before: real(roots, before, str(mounts))), \
                    mock.patch.dict(os.environ, {'PATH': f'{bin_}:{os.environ["PATH"]}', 'TMPDIR': ''}):
                self.go('--rows', 'K027', '--groups', 'HANG', out=out, groups=groups)
            pid = int((self.d / 'pid').read_text())
            log = (out / 'logs/HANG.log').read_text()
            self.assertIn(f'LEFTOVER killed pid {pid} ', log)
            self.assertFalse(cr.alive(pid))
            self.assertIsNone(bystander.poll())
            self.assertEqual((self.d / 'umounts').read_text(), f'-u {out}/hang/mnt\n')
            self.assertIn(f'LEFTOVER unmounted {out}/hang/mnt\n', log)
            self.assertNotIn(str(bystander.pid) + ' ', log.split('FOREIGN end')[0].split('LEFTOVER', 1)[1])
        finally:
            bystander.kill(); bystander.wait(); bystander.stdin.close()

    def test_the_d114_mount_directory_is_a_root(self):
        with mock.patch.dict(os.environ, {'TMPDIR': '/data1/efs/runs/r/tmp'}):
            self.assertEqual(cr.own_roots('/data1/efs/runs/r/a'), ['/data1/efs/runs/r/a', '/data1/efs/runs/r/tmp',
                                                                  '/data1/efs/mounts/r/a', '/data1/efs/mounts/r/tmp'])

    def test_tmp_itself_is_never_a_root(self):
        # literal paths: under /data1/efs/runs, where hosts put TMPDIR and so self.d, a root also has a mount directory
        for tmp in ('', '/tmp', '/tmp/', '/'):
            with mock.patch.dict(os.environ, {'TMPDIR': tmp}):
                self.assertEqual(cr.own_roots('/nowhere/out'), ['/nowhere/out'], tmp)
        with mock.patch.dict(os.environ, {'TMPDIR': '/nowhere/tmp'}):
            self.assertEqual(cr.own_roots('/nowhere/out'), ['/nowhere/out', '/nowhere/tmp'])

    def test_dry_and_list_run_nothing(self):
        self.assertEqual(self.go('--dry')[0], 0)
        self.assertFalse(self.out.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cr.main(['--list', '--plan', str(self.d / 'plan.tsv'), '--groups-file', str(self.d / 'groups.tsv'), '--rows', 'K002']), 0)


if __name__ == '__main__':
    if sys.argv[1:] == ['--check-plan']:
        raise SystemExit(check_plan())
    unittest.main()
