#!/usr/bin/env python3
"""Run the candidate run plan on one built host tree and print a per-row verdict table.

Plan: scripts/candidate_plan.tsv (one line per FIXED or VERIFY K row) and scripts/candidate_groups.tsv (the
run groups and their commands); docs/status/2026-11/candidate-run-plan-20261124.md says where they come from.
  python3 scripts/candidate_run.py --list [--rows K1,K2 | --groups G,OT]
  python3 scripts/candidate_run.py --dry --src SRC --faults FAULTS --sha SHA --dir DIR [--transport rdma ...]
  python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp [--groups OT,Ha]
A group runs once in SRC (bash -c, rc and wall time recorded in DIR/groups.tsv, log in DIR/logs/GROUP.log) and
answers every row that names it; a finished group is not rerun unless --rerun. A failed group is never retried and
no command gets a longer limit than it has itself. Group G (make test-all through scripts/make_test_summary.sh)
answers each recipe test of a row from its timings.tsv, so no test runs twice; --make-test DIR answers from an
existing result (timings.tsv, summary.txt) instead. A group of the other transport, or without a result, is
NOTRUN, and so is a row whose groups are not all PASS and none FAIL. --merge DIR reads the groups.tsv of another
host's run. Writes DIR/results.tsv, DIR/results.md and DIR/SHA256SUMS. Exit 0 when no row is FAIL.
"""
import argparse
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
FIELDS = ('SRC', 'FAULTS', 'SHA', 'DIR', 'RDMA_DEV', 'RDMA_IP')


def table(path):
    """Rows of a TSV as dicts; '#' lines and blank lines are skipped, the first other line is the header."""
    lines = [l for l in Path(path).read_text().splitlines() if l.strip() and not l.startswith('#')]
    head = lines[0].split('\t')
    return [dict(zip(head, l.split('\t'))) for l in lines[1:]]


def load(plan, groups):
    return table(plan), {g['group']: g for g in table(groups)}


def expand(cmd, a):
    for k in FIELDS:
        cmd = cmd.replace('{' + k + '}', str(getattr(a, k.lower()) or ''))
    return cmd


def make_test_results(d):
    """({command head: (seconds, rc)} lines of timings.tsv, notrun heads, summary line 1) or None."""
    t, s = Path(d) / 'timings.tsv', Path(d) / 'summary.txt'
    if not (t.is_file() and s.is_file()):
        return None
    timed = [l.split('\t') for l in t.read_text().splitlines()[1:] if l.count('\t') >= 3]
    notrun = [l.split('\t')[2] for l in s.read_text().splitlines() if l.startswith('NOTRUN\t')]
    return [(c, float(sec), int(rc)) for _, sec, rc, c, *_ in timed], notrun, s.read_text().splitlines()[0]


def group_verdict(g, done, a):
    """(PASS|FAIL|NOTRUN, reason, seconds) of a run group."""
    gr = a.groups_all[g]
    if g in done:
        rc, sec = int(done[g]['rc']), float(done[g]['wall_s'])
        return ('PASS', f'{g} ok', sec) if rc == 0 else ('FAIL', f'{g} rc {rc}, log {done[g]["log"]}', sec)
    if gr['transport'] not in ('any', a.transport):
        return 'NOTRUN', f'{g} needs a {gr["transport"]} host', 0.0
    return 'NOTRUN', f'{g} not run', 0.0


def row_verdict(r, done, mt, a):
    """(verdict, reason, seconds) of one plan row."""
    if r['tier'] == 'c' or r['groups'] == '-':
        return 'NOTRUN', 'no command asserts this row', 0.0
    seen = []  # (verdict, reason, seconds) per group and per recipe test
    for g in r['groups'].split(','):
        if g == 'G':
            for t in filter(None, ('' if r['tests'] == '-' else r['tests']).split(',')):
                seen.append(test_verdict(t, mt))
        else:
            seen.append(group_verdict(g, done, a))
    bad = [s for s in seen if s[0] == 'FAIL'] or [s for s in seen if s[0] == 'NOTRUN']
    return (bad[0][0], '; '.join(s[1] for s in bad), sum(s[2] for s in seen)) if bad else \
        ('PASS', ', '.join(s[1] for s in seen) or 'ok', sum(s[2] for s in seen))


def test_verdict(t, mt):
    if mt is None:
        return 'NOTRUN', f'{t}: no make test result', 0.0
    timed, notrun, _ = mt
    pat = re.compile(rf'(?<![\w]){re.escape(t)}(?![\w])')
    hit = [x for x in timed if pat.search(x[0])]
    if any(pat.search(n) for n in notrun):
        return 'NOTRUN', f'{t}: NOTRUN in the make test result', sum(x[1] for x in hit)
    if not hit:
        return 'NOTRUN', f'{t}: not in the make test result', 0.0
    fail = [x for x in hit if x[2] != 0]
    sec = sum(x[1] for x in hit)
    return ('FAIL', f'{t} rc {fail[0][2]}', sec) if fail else ('PASS', f'{t} ok', sec)


def select(plan, a):
    rows = {x for x in (a.rows or '').split(',') if x}
    groups = {x for x in (a.groups or '').split(',') if x}
    unknown = (rows - {r['row'] for r in plan}) | (groups - set(a.groups_all))
    if unknown:
        sys.exit(f'candidate_run: not in the plan: {", ".join(sorted(unknown))}')
    keep = [r for r in plan if (not rows and not groups) or r['row'] in rows
            or groups & set(r['groups'].split(','))]
    need = {g for r in keep for g in r['groups'].split(',') if g in a.groups_all}
    return keep, [g for g in a.groups_all if g in need]  # groups in file (run) order


def read_done(d):
    p = Path(d) / 'groups.tsv'
    return {r['group']: r for r in table(p)} if p.is_file() else {}


def write_sums(out):
    spec = importlib.util.spec_from_file_location('qualify', HERE / 'qualify.py')
    q = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(q)
    return q.write_sums(out)  # the qualify driver's own SHA256SUMS writer


def run_group(g, a, out):
    gr = a.groups_all[g]
    log = out / 'logs' / f'{g}.log'
    env = dict(os.environ, EFS_TRANSPORT=gr['transport'] if gr['transport'] != 'any' else a.transport,
               RDMA_DEV=a.rdma_dev or '', RDMA_IP=a.rdma_ip or '')
    t0 = time.time()
    with log.open('w') as f:
        rc = subprocess.run(['bash', '-c', expand(gr['command'], a)], cwd=a.src, env=env,
                            stdout=f, stderr=subprocess.STDOUT).returncode
    if g == 'G':  # keep the recipe result for resume and for the sums
        for n in ('timings.tsv', 'summary.txt'):
            if (Path(a.src) / n).is_file():
                shutil.copy(Path(a.src) / n, out / 'make-test' / n)
    return dict(group=g, rc=rc, wall_s=f'{time.time() - t0:.1f}', log=f'logs/{g}.log')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--plan', default=str(HERE / 'candidate_plan.tsv'))
    p.add_argument('--groups-file', default=str(HERE / 'candidate_groups.tsv'))
    p.add_argument('--rows', help='comma list of K rows')
    p.add_argument('--groups', help='comma list of run groups')
    p.add_argument('--list', action='store_true')
    p.add_argument('--dry', action='store_true')
    p.add_argument('--rerun', action='store_true', help='run finished groups again')
    p.add_argument('--transport', choices=('tcp', 'rdma'), default='tcp', help='what this host can run')
    p.add_argument('--src')
    p.add_argument('--faults')
    p.add_argument('--sha')
    p.add_argument('--dir')
    p.add_argument('--rdma-dev')
    p.add_argument('--rdma-ip')
    p.add_argument('--make-test', help='a directory with timings.tsv and summary.txt of a make test-all run')
    p.add_argument('--merge', action='append', default=[], help='artifact directory of another host\'s run')
    a = p.parse_args(argv)
    plan, a.groups_all = load(a.plan, a.groups_file)
    rows, groups = select(plan, a)
    if a.list:
        for r in rows:
            print('\t'.join(r[k] for k in ('row', 'tier', 'groups', 'transport', 'members', 'wall_min')))
        for g in groups:
            print(f'GROUP {g}\t{a.groups_all[g]["transport"]}\t{a.groups_all[g]["wall_min"]} min\t{a.groups_all[g]["command"]}')
        return 0
    missing = [k for k in ('src', 'faults', 'sha', 'dir') if not getattr(a, k)]
    if missing:
        p.error('needs --' + ', --'.join(missing))
    out = Path(a.dir)
    done = {}
    for d in a.merge:  # another host's results; this directory wins
        done.update(read_done(d))
    mine = read_done(out)
    done.update({g: v for g, v in mine.items() if not (a.rerun and g in groups)})
    runnable = [g for g in groups if g not in done and a.groups_all[g]['transport'] in ('any', a.transport)]
    if a.dry:
        for g in groups:
            state = 'done' if g in done else 'run' if g in runnable else f'NOTRUN (needs {a.groups_all[g]["transport"]})'
            print(f'{g}\t{state}\t{expand(a.groups_all[g]["command"], a)}')
    else:
        (out / 'logs').mkdir(parents=True, exist_ok=True)
        (out / 'make-test').mkdir(exist_ok=True)
        for g in runnable:  # one pass, no retry; the table is rewritten after each group so a kill loses nothing
            done[g] = mine[g] = run_group(g, a, out)
            (out / 'groups.tsv').write_text('group\trc\twall_s\tlog\n' + ''.join(
                f'{v["group"]}\t{v["rc"]}\t{v["wall_s"]}\t{v["log"]}\n' for v in mine.values()))
    mt = None
    for d in [a.make_test, out / 'make-test', *[Path(m) / 'make-test' for m in a.merge]]:
        mt = mt or (make_test_results(d) if d else None)
    res = [(r['row'], *row_verdict(r, done, mt, a), r['groups']) for r in rows]
    md = ['| row | verdict | reason | wall |', '| --- | --- | --- | ---: |'] + [
        f'| {row} | {v} | {why} | {sec:.0f} s |' for row, v, why, sec, _ in res]
    count = {v: sum(1 for x in res if x[1] == v) for v in ('PASS', 'FAIL', 'NOTRUN')}
    md.append('\n' + ', '.join(f'{k} {n}' for k, n in count.items()))
    print('\n'.join(md))
    if not a.dry and not a.list:
        (out / 'results.tsv').write_text('row\tverdict\treason\twall_s\tgroups\n' + ''.join(
            f'{row}\t{v}\t{why}\t{sec:.1f}\t{g}\n' for row, v, why, sec, g in res))
        (out / 'results.md').write_text('\n'.join(md) + '\n')
        write_sums(out)
    return 1 if count['FAIL'] else 0


if __name__ == '__main__':
    sys.exit(main())
