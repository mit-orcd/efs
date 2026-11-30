#!/usr/bin/env python3
"""Stage 2 readiness, read only: what tests/test_candidate_run.py --check-plan does not check between the K register,
candidate_plan.tsv, candidate_groups.tsv, the make recipes and the qualify matrix. One line per finding; nothing runs
but `make -n` and `qualify.py plan`. Usage: python3 scripts/evidence/s2r/plan_static.py (from any directory)."""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def recipe():
    """The commands of `make test-all` as scripts/make_test_summary.sh splits them (continuation lines joined), compile
    lines left out (the runner builds the binaries first, so its own `make -n` prints none)."""
    out = subprocess.run(['make', '-n', 'test-all'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    cmds, cur = [], ''
    for l in (x for x in out.split('\n') if not re.match(r'make|echo|#', x)):
        cur = cur + ('\n' if cur else '') + l
        if not l.endswith('\\'):
            cmds, cur = cmds + [cur], ''
    return [c for c in cmds if c.startswith(('python3 ', './tests/')) or '=' in c.split(' ', 1)[0]]


def mentions(t, text):
    return re.search(rf'(?<![\w]){re.escape(t)}(?![\w])', text)


def topology_gates(n):
    out = subprocess.run([sys.executable, 'scripts/qualify.py', 'plan', '--matrix', 'scripts/qualify_matrix.json',
                          '--topology', f'loopback-{n}'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return set(re.search(r'gates \(\d+\): (.*)', out)[1].split(', '))


def main():
    cr = module('candidate_run', 'scripts/candidate_run.py')
    reg = module('check_k_register', 'scripts/check_k_register.py')
    _, krows = reg.read_rows(ROOT / 'docs/status/k')
    state = {f'K{n:03d}': v[2] for n, v in krows.items()}
    plan = cr.table(ROOT / 'scripts/candidate_plan.tsv')
    groups = {g['group']: g for g in cr.table(ROOT / 'scripts/candidate_groups.tsv')}
    found = []
    say = lambda kind, text: found.append(f'{kind}\t{text}')

    owed = {k for k, s in state.items() if s in ('FIXED', 'VERIFY')}
    lines = [r['row'] for r in plan]
    for k in sorted(owed - set(lines)):
        say('NO-PLAN-LINE', f'{k} is {state[k]}')
    for k in sorted(set(lines) - owed):
        say('LINE-NOT-OWED', f'{k} has a plan line and is {state.get(k, "no row file")}')
    for k in sorted({k for k in lines if lines.count(k) > 1}):
        say('DUPLICATE', k)

    cmds_all = recipe()
    heads = [c.split('\n')[0][:150] for c in cmds_all]  # all timings.tsv and summary.txt keep of a command
    gates = {c: topology_gates(c[1]) for c in groups if cr.CELL.fullmatch(c)}
    tcp_only = {'k13-tickets', 'fragment-integrity', 'd5-expiry'}  # D60 question 3
    used = set()
    for r in plan:
        k, gs = r['row'], [g for g in r['groups'].split(',') if g != '-']
        tests = [t for t in r['tests'].split(',') if t != '-']
        used.update(gs)
        for t in tests:
            if not any(mentions(t, h) for h in heads):
                ran = [c.split('\n')[0][:80] for c in cmds_all if mentions(t, c)]
                say('TEST-UNSEEN-BY-G' if ran else 'TEST-NOT-IN-RECIPE', f'{k}: {t}' + (f' runs, but G records only {ran[0]!r}' if ran else ''))
        if tests and 'G' not in gs:
            say('TESTS-WITHOUT-G', f'{k}: tests {",".join(tests)} are answered only by G, groups are {r["groups"]}')
        if 'G' in gs and not tests:
            say('G-WITHOUT-TESTS', k)
        tier = 'c' if not gs else 'b' if gs == ['G'] else 'a'
        if r['tier'] != tier:
            say('TIER', f'{k}: tier {r["tier"]}, groups {r["groups"]} read as {tier}')
        have = [groups[g] for g in gs if g in groups]
        trs = {g['transport'] for g in have}
        want = dict(transport='either' if len(trs) > 1 else next(iter(trs), 'tcp'),
                    members=str(max((int(g['members']) for g in have), default=0)),
                    wall_min=str(max((int(g['wall_min']) for g in have), default=0)))
        for col, v in want.items():
            if r[col] != v:
                say('COLUMN', f'{k}: {col} {r[col]}, groups {r["groups"]} give {v}')
        for g in gs:
            if g in gates:
                named = cr.gates_for(r['gates'], g)
                for x in named:
                    if x not in gates[g]:
                        say('GATE-NOT-IN-TOPOLOGY', f'{k}: {g} gate {x}')
                    elif g.endswith('R') and x in tcp_only:
                        say('TCP-GATE-ON-RDMA-CELL', f'{k}: {g} gate {x}')
        for col, kinds in (('gates', lambda g: cr.CELL.fullmatch(g) or g in cr.SOAKS), ('reps', lambda g: g in cr.SUBLOGS)):
            for item in r[col].split(';'):
                for g in item.partition('=')[0].split('+'):
                    if g not in ('-', '*') and (g not in gs or not kinds(g)):
                        say('SPEC-FOR-ABSENT-GROUP', f'{k}: {col} names {g}, groups {r["groups"]}')
        named = set(re.findall(r'\b(test_[a-z0-9_]+)(?:\.py|\.c)?\b', next(
            (l for l in (ROOT / f'docs/status/k/{k}.md').read_text().splitlines() if l.startswith('- Reproducer:')), '')))
        for t in sorted(named - set(tests)):
            if 'G' in gs and any(mentions(t, h) for h in heads):  # names that are files in the recipe, not test functions
                say('ROW-TEST-NOT-IN-LINE', f'{k}: Reproducer names {t}, plan tests {r["tests"]}')
    load = module('memory_rule', 'scripts/soak/memory_rule.py').MIN_LOAD
    for r in plan:
        for g in r['groups'].split(','):
            if g in cr.SUBLOGS and cr.gates_for(r['reps'], g) == ['-']:
                say('NEVER-PASS', f'{r["row"]}: {g} is judged by no repetition, so its check is always NOTRUN')
            if g in cr.SOAKS and 'memory' in cr.gates_for(r['gates'], g):
                hours = float(re.search(r'--hours (\S+)', groups[g]['command'])[1])
                if hours * 3600 < load:
                    say('NEVER-PASS', f'{r["row"]}: {g} runs {hours:g} h and the memory trend needs {load / 3600:g} h, so it reads NOTRUN')
        if r['tier'] == 'c':
            say('NEVER-PASS', f'{r["row"]}: tier c, no command')
    for g in groups:
        if g not in used:
            say('GROUP-NO-ROW', f'{g} is named by no row: a run without --groups never starts it')
    for g, x in groups.items():
        text = f'{x["command"]} {x.get("copy", "")}'
        paths = set(re.findall(r'(?<![\w/])((?:scripts|tests)/[\w./-]+\.(?:py|sh|cmds|json))', text))
        for p in sorted(paths):
            if not (ROOT / p).is_file():
                say('GROUP-PATH-MISSING', f'{g}: {p}')
    cmds = sorted((ROOT / 'scripts/evidence').rglob('*.cmds'))
    own = (ROOT / 'scripts/evidence/x6/own_runs.sh').read_text()
    listed = set(re.findall(r'[\w-]+', ' '.join(re.findall(r'set -- (.*?);;', own)))) | {'tcp-h15'}
    for f in cmds:
        if f.stem not in listed:
            continue
        for p in sorted(set(re.findall(r'(?<![\w/.])((?:scripts|tests)/[\w./-]+\.(?:py|sh|json))', f.read_text()))):
            if not (ROOT / p).is_file():
                say('CMDS-PATH-MISSING', f'{f.relative_to(ROOT)}: {p}')
    print('\n'.join(found))
    count = {}
    for line in found:
        count[line.split('\t')[0]] = count.get(line.split('\t')[0], 0) + 1
    states = {s: sum(state[k] == s for k in owed) for s in ('FIXED', 'VERIFY')}
    print(f'# rows owed {len(owed)} ({states}), plan lines {len(plan)}, groups {len(groups)}, '
          f'test-all commands {len(cmds_all)}; findings {count or "none"}')


if __name__ == '__main__':
    main()
