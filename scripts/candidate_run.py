#!/usr/bin/env python3
"""Run the candidate run plan on one built host tree and print a per-row verdict table.

Plan: scripts/candidate_plan.tsv (one line per FIXED or VERIFY row) and scripts/candidate_groups.tsv (the run
groups, their commands and ceilings); docs/status/2026-11/candidate-run-driver-20261124.md says what each group's
exit code means.
  python3 scripts/candidate_run.py --list [--rows K1,K2 | --groups G,OT]
  python3 scripts/candidate_run.py --dry --src SRC --faults FAULTS --sha SHA --dir DIR [--transport rdma ...]
  python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp [--groups OT,Ha]
A group runs in SRC under its own process group and ceiling (timeout_s; a hung group is killed and recorded FAIL
TIMEOUT). Every attempt is appended to DIR/groups.tsv with the candidate commit and keeps its log
(DIR/logs/GROUP.N.log); --rerun adds an attempt and never erases an earlier one. A row answered by a group that
failed once and passed on a rerun says so. Group verdicts: exit 0 PASS, exit 3 or 77 NOTRUN, any other exit FAIL; a
NOTRUN line in the output makes a group NOTRUN whatever its exit code; a group with a `proof` regex is NOTRUN
unless its log matches it. Group G (make test-all through scripts/make_test_summary.sh) answers each recipe test of
a row from this run's own timings.tsv (stale files are removed first; a failed G makes the recipe rows NOTRUN);
--make-test DIR is used only when G was not run here and DIR/commit equals --sha. The Q cells answer each row from
the verdict of the qualify gates the row names (run.json), not from the exit code. Trees must carry the candidate's
build identity; a groups.tsv of another commit stops a resume or --merge. A row with no evidence is NOTRUN. Another
host's FAIL (--merge DIR) is never overridden by a local PASS. results.tsv, results.md and SHA256SUMS (logs and
results only) are rewritten after every group and on interrupt. Exit 0 when no row is FAIL.
"""
import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import json

HERE = Path(__file__).resolve().parent
FIELDS = ('SRC', 'FAULTS', 'SHA', 'DIR', 'RDMA_DEV', 'RDMA_IP')
ATTEMPT_HEAD = 'group\tattempt\tsha\tstatus\trc\twall_s\tlog\tverdict\tnote\n'
RANK = {'PASS': 0, 'NOTRUN': 1, 'FAIL': 2}
SCAN_SUBLOGS = ('OT', 'OR', 'SIT', 'SIR')  # own-run batches: their per-command logs sit under DIR/<group>/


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


def worst(vs):
    return max(vs, key=RANK.get)


def qualify_module():
    spec = importlib.util.spec_from_file_location('qualify', HERE / 'qualify.py')
    q = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(q)
    return q


def identity_error(tree, sha, q):
    """Why the build under tree is not the candidate (the identity gate of scripts/qualify.py), or ''."""
    exe = Path(tree) / 'efsd'
    if not exe.is_file():
        return f'{exe} is missing: build the tree first'
    r = subprocess.run([str(exe), '--version'], capture_output=True, text=True, timeout=30)
    verdict, why = q.candidate_mismatch(q.identity_key(r.stdout), sha)
    return f'{tree}: {why}' if verdict else ''


# ---- reading results ----------------------------------------------------------------------------------

def read_attempts(d):
    p = Path(d) / 'groups.tsv'
    return table(p) if p.is_file() else []


def latest(attempts):
    out = {}
    for r in attempts:  # file order is attempt order
        out[r['group']] = r
    return out


def make_test_results(d, sha):
    """(lines of timings.tsv as (command, seconds, rc), NOTRUN commands) or (None, reason)."""
    d = Path(d)
    if not ((d / 'commit').is_file() and (d / 'commit').read_text().strip() == sha):
        return None, f'make test result in {d} is not for commit {sha[:12]}'
    t, s = d / 'timings.tsv', d / 'summary.txt'
    if not (t.is_file() and s.is_file()):
        return None, f'no timings.tsv and summary.txt in {d}'
    timed = [l.split('\t') for l in t.read_text().splitlines()[1:] if l.count('\t') >= 3]
    notrun = [l.split('\t')[2] for l in s.read_text().splitlines() if l.startswith('NOTRUN\t')]
    return ([(c, float(sec), int(rc)) for _, sec, rc, c, *_ in timed], notrun), ''


def test_verdict(t, mt):
    if mt[0] is None:
        return 'NOTRUN', f'{t}: {mt[1]}', 0.0
    timed, notrun = mt[0]
    pat = re.compile(rf'(?<![\w]){re.escape(t)}(?![\w])')
    hit = [x for x in timed if pat.search(x[0])]
    sec = sum(x[1] for x in hit)
    if any(pat.search(n) for n in notrun):
        return 'NOTRUN', f'{t}: NOTRUN in the make test result', sec
    if not hit:
        return 'NOTRUN', f'{t}: not in the make test result', 0.0
    fail = [x for x in hit if x[2] != 0]
    return ('FAIL', f'{t} rc {fail[0][2]}', sec) if fail else ('PASS', f'{t} ok', sec)


def gate_verdicts(d, g, n):
    """{gate: verdict} of one Q cell attempt from its copied run.json, or None."""
    p = Path(d) / 'logs' / f'{g}.{n}.run.json'
    if not p.is_file():
        return None
    return {x['gate']: x['verdict'] for x in json.loads(p.read_text()).get('gates', [])}


def gates_for(spec, cell):
    """Gate names a plan row's gates cell asks of one Q cell."""
    for item in spec.split(';'):
        cells, _, gates = item.partition('=')
        if cells == '*' or cell in cells.split('+'):
            return gates.split('+')
    return []


class Sources:
    """Own directory first, then --merge directories: every source's attempts, read once."""

    def __init__(self, a):
        self.dirs = [Path(a.dir)] + [Path(m) for m in a.merge]
        self.a = a
        self.refresh()

    def refresh(self):
        self.att = [(d, read_attempts(d)) for d in self.dirs]
        for d, rows in self.att:
            for r in rows:
                if r['sha'] != self.a.sha:
                    sys.exit(f'candidate_run: {d}/groups.tsv has {r["group"]} for commit {r["sha"][:12]}, not {self.a.sha[:12]}')

    def of(self, g):
        """[(dir, latest attempt, all attempts)] of the sources that ran group g."""
        out = []
        for d, rows in self.att:
            mine = [r for r in rows if r['group'] == g]
            if mine:
                out.append((d, mine[-1], mine))
        return out


def group_state(g, src, a):
    """(verdict, reason, seconds) of a plain group over all sources."""
    seen = src.of(g)
    if not seen:
        tr = a.groups_all[g]['transport']
        return ('NOTRUN', f'{g} needs a {tr} host', 0.0) if tr not in ('any', a.transport) else ('NOTRUN', f'{g} not run', 0.0)
    best = worst([x[1]['verdict'] for x in seen])
    why = '; '.join(f'{x[1]["note"] or x[1]["verdict"]}' + (f' ({os.path.basename(str(x[0]))})' if len(seen) > 1 else '') for x in seen
                    if x[1]['verdict'] == best)
    older = [r for _, _, rows in seen for r in rows[:-1] if r['verdict'] == 'FAIL']
    other_fail = best == 'FAIL' and any(x[1]['verdict'] == 'PASS' for x in seen)
    if best == 'PASS' and older:
        why = f'RERUN: passed on attempt {seen[0][1]["attempt"]} after FAIL on attempt {older[0]["attempt"]} ({older[0]["note"]})'
    if other_fail:
        why += '; another source passed'
    return best, f'{g} {why}', sum(float(x[1]['wall_s']) for x in seen)


def scan_verdict(word, src, a):
    """LOG: does any run directory name `word`? Needs at least one scanned group log."""
    files, hits, bad = [], [], []
    for d in src.dirs:
        if not d.is_dir():
            continue
        for f in sorted(p for p in d.rglob('*') if p.is_file() and p.name not in ('groups.tsv', 'results.tsv', 'results.md', 'SHA256SUMS')):
            if re.fullmatch(r'LOG\.\d+\.log', f.name):
                continue
            files.append(f)
            try:
                with f.open('rb') as fh:
                    if any(word.encode() in line for line in fh):
                        hits.append(str(f.relative_to(d)))
            except OSError as e:
                bad.append(f'{f}: {e.strerror}')
    if bad:
        return 'NOTRUN', f'scan error: {bad[0]}', 0.0
    if not any(f.name.endswith('.log') for f in files):
        return 'NOTRUN', 'no group log to scan', 0.0
    if hits:
        return 'FAIL', f'{word} in {", ".join(hits[:3])} (each sighting must be explained)', 0.0
    return 'PASS', f'no {word} in {len(files)} files', 0.0


def make_test_for(src, a):
    """The recipe result the rows are answered from: this run's own G, else --make-test, else another source's G."""
    for d, last, _ in src.of('G'):
        if d == src.dirs[0]:
            if last['status'] != 'done':
                return None, f'G {last["status"]} (attempt {last["attempt"]})'
            mt = make_test_results(d / 'make-test', a.sha)
            return (mt if mt[0] is not None else (None, f'G rc {last["rc"]}: ' + mt[1]))
    if a.make_test:
        return make_test_results(a.make_test, a.sha)
    for d, last, _ in src.of('G'):
        mt = make_test_results(d / 'make-test', a.sha)
        if mt[0] is not None:
            return mt
    return None, 'no make test result (G not run here)'


def row_verdict(r, src, mt, a):
    """(verdict, reason, seconds) of one plan row."""
    if r['tier'] == 'c' or r['groups'] == '-':
        return 'NOTRUN', 'no command asserts this row', 0.0
    seen = []  # one (verdict, reason, seconds) per group, recipe test and gate
    for g in r['groups'].split(','):
        gr = a.groups_all[g]
        if g == 'G':
            seen += [test_verdict(t, mt) for t in ('' if r['tests'] == '-' else r['tests']).split(',') if t]
        elif gr['command'].startswith('@scan '):
            seen.append(scan_verdict(gr['command'].split()[1], src, a))
        elif re.fullmatch(r'Q\d[TR]', g):
            seen += cell_verdicts(r, g, src, a)
        else:
            seen.append(group_state(g, src, a))
    if not seen:
        return 'NOTRUN', 'no evidence: the row names no check this run can answer', 0.0
    bad = [s for s in seen if s[0] == worst([x[0] for x in seen])] if worst([x[0] for x in seen]) != 'PASS' else []
    sec = sum(s[2] for s in seen)
    return (bad[0][0], '; '.join(s[1] for s in bad), sec) if bad else ('PASS', '; '.join(s[1] for s in seen), sec)


def cell_verdicts(r, g, src, a):
    gates = gates_for(r['gates'], g) if r['gates'] != '-' else []
    seen = src.of(g)
    if not seen:
        return [group_state(g, src, a)]
    out = []
    for d, last, rows in seen:
        v = gate_verdicts(d, g, last['attempt'])
        if last['status'] == 'timeout':
            out.append(('FAIL', f'{g} TIMEOUT', float(last['wall_s'])))
        elif v is None:
            out.append(('FAIL' if last['status'] == 'done' else 'NOTRUN', f'{g} rc {last["rc"]}, no run.json ({last["status"]})', float(last['wall_s'])))
        elif not gates:
            out.append(('NOTRUN', f'{g}: the plan names no gate for this row', 0.0))
        else:
            out += [(v.get(x, 'NOTRUN'), f'{g} gate {x} {v.get(x, "absent")}', float(last['wall_s'])) for x in gates]
    return out


# ---- running ------------------------------------------------------------------------------------------

def kill_group(p):
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 30)):
        try:
            os.killpg(p.pid, sig)
            p.wait(timeout=wait)
            return
        except ProcessLookupError:
            return
        except subprocess.TimeoutExpired:
            continue


def outcome(g, gr, rc, status, text, sub_text, a):
    """(verdict, note) of one finished group attempt."""
    if status == 'timeout':
        return 'FAIL', f'TIMEOUT after {gr["timeout_s"]} s'
    if status == 'interrupted':
        return 'NOTRUN', 'interrupted'
    if rc in (3, 77):  # 3: the NOTRUN convention of make_test_summary.sh, qualify.py and v1; 77: scripts/soak.py's skip
        return 'NOTRUN', f'exit {rc} (NOTRUN)'
    if rc != 0:
        return 'FAIL', f'rc {rc}' + (' (command not found)' if rc == 127 else '')
    if re.search(r'\bNOTRUN\b', text + sub_text):
        return 'NOTRUN', 'a NOTRUN line in the output, exit 0'
    if gr['proof'] != '-' and not re.search(gr['proof'], text):
        return 'NOTRUN', f'exit 0 but the log never matches {gr["proof"]!r}: not shown to be {gr["transport"]}'
    return 'PASS', 'rc 0'


def run_group(g, a, out, n):
    gr = a.groups_all[g]
    log = out / 'logs' / f'{g}.{n}.log'
    tr = gr['transport'] if gr['transport'] != 'any' else a.transport
    env = dict(os.environ, EFS_TRANSPORT=tr, RDMA_DEV=a.rdma_dev or '', RDMA_IP=a.rdma_ip or '')
    if tr == 'rdma':
        env['EFS_RDMA_DEV'] = a.rdma_dev
    if g == 'G':  # stale results must never answer this run
        for f in (Path(a.src) / 'timings.tsv', Path(a.src) / 'summary.txt'):
            f.unlink(missing_ok=True)
        shutil.rmtree(out / 'make-test', ignore_errors=True)
    t0, status, rc = time.time(), 'done', 0
    with log.open('w') as f:
        p = subprocess.Popen(['bash', '-c', expand(gr['command'], a)], cwd=a.src, env=env, stdout=f,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(timeout=int(gr['timeout_s']))
        except subprocess.TimeoutExpired:
            kill_group(p)
            status, rc = 'timeout', -9
        except KeyboardInterrupt:
            kill_group(p)
            status, rc = 'interrupted', -2
    if g == 'G':
        (out / 'make-test').mkdir(exist_ok=True)
        for name in ('timings.tsv', 'summary.txt'):
            if (Path(a.src) / name).is_file():
                shutil.copy(Path(a.src) / name, out / 'make-test' / name)
                shutil.copy(Path(a.src) / name, out / 'logs' / f'G.{n}.{name}')
        (out / 'make-test' / 'commit').write_text(a.sha + '\n')
    if re.fullmatch(r'Q\d[TR]', g) and (out / g.lower() / 'o' / 'run.json').is_file():
        shutil.copy(out / g.lower() / 'o' / 'run.json', out / 'logs' / f'{g}.{n}.run.json')
    text = log.read_text(errors='replace')
    sub = ''
    if g in SCAN_SUBLOGS:  # shortcut: only the own-run batches have per-command logs; upgrade if another group needs it
        sub = ''.join(f.read_text(errors='replace') for f in sorted((out / g.lower()).rglob('*.log')))
    verdict, note = outcome(g, gr, rc, status, text, sub, a)
    return dict(group=g, attempt=n, sha=a.sha, status=status, rc=rc, wall_s=f'{time.time() - t0:.1f}',
                log=f'logs/{g}.{n}.log', verdict=verdict, note=note)


def write_sums(out):
    keep = [out / n for n in ('groups.tsv', 'results.tsv', 'results.md')] + sorted(
        p for sub in ('logs', 'make-test') for p in (out / sub).rglob('*') if p.is_file())
    (out / 'SHA256SUMS').write_text(''.join(
        f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}\n' for p in keep if p.is_file()))


def emit(rows, src, a, out):
    """Evaluate every selected row now and (unless dry) write the files; returns the result list."""
    src.refresh()
    mt = make_test_for(src, a)
    res = [(r['row'], *row_verdict(r, src, mt, a), r['groups']) for r in rows]
    md = [f'Candidate `{a.sha}`', '', '| row | verdict | reason | wall |', '| --- | --- | --- | ---: |'] + [
        f'| {row} | {v} | {why} | {sec:.0f} s |' for row, v, why, sec, _ in res]
    count = {v: sum(1 for x in res if x[1] == v) for v in ('PASS', 'FAIL', 'NOTRUN')}
    md += ['', ', '.join(f'{k} {n}' for k, n in count.items())]
    if out is not None:
        (out / 'results.tsv').write_text('row\tverdict\treason\twall_s\tgroups\tsha\n' + ''.join(
            f'{row}\t{v}\t{why}\t{sec:.1f}\t{g}\t{a.sha}\n' for row, v, why, sec, g in res))
        (out / 'results.md').write_text('\n'.join(md) + '\n')
        write_sums(out)
    return res, md, count


def select(plan, a):
    rows = {x for x in (a.rows or '').split(',') if x}
    groups = {x for x in (a.groups or '').split(',') if x}
    unknown = (rows - {r['row'] for r in plan}) | (groups - set(a.groups_all))
    if unknown:
        sys.exit(f'candidate_run: not in the plan: {", ".join(sorted(unknown))}')
    keep = [r for r in plan if (not rows and not groups) or r['row'] in rows or groups & set(r['groups'].split(','))]
    need = {g for r in keep for g in r['groups'].split(',') if g in a.groups_all}
    return keep, [g for g in a.groups_all if g in need]  # groups in file (run) order


def inside_git(path):
    p = Path(path).resolve()
    while not p.exists():
        p = p.parent
    return subprocess.run(['git', '-C', str(p), 'rev-parse', '--is-inside-work-tree'], capture_output=True).returncode == 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--plan', default=str(HERE / 'candidate_plan.tsv'))
    p.add_argument('--groups-file', default=str(HERE / 'candidate_groups.tsv'))
    p.add_argument('--rows', help='comma list of K rows')
    p.add_argument('--groups', help='comma list of run groups')
    p.add_argument('--list', action='store_true')
    p.add_argument('--dry', action='store_true')
    p.add_argument('--rerun', action='store_true', help='run selected finished groups again as a new attempt')
    p.add_argument('--transport', choices=('tcp', 'rdma'), default='tcp', help='what this host can run')
    p.add_argument('--src')
    p.add_argument('--faults')
    p.add_argument('--sha')
    p.add_argument('--dir')
    p.add_argument('--rdma-dev')
    p.add_argument('--rdma-ip')
    p.add_argument('--make-test', help='a directory with timings.tsv, summary.txt and commit (the candidate) of a make test-all run')
    p.add_argument('--merge', action='append', default=[], help="artifact directory of another host's run")
    a = p.parse_args(argv)
    plan, a.groups_all = load(a.plan, a.groups_file)
    rows, groups = select(plan, a)
    if a.list:
        for r in rows:
            print('\t'.join(r[k] for k in ('row', 'tier', 'groups', 'transport', 'members', 'wall_min')))
        for g in groups:
            x = a.groups_all[g]
            print(f'GROUP {g}\t{x["transport"]}\t{x["wall_min"]} min\tceiling {x["timeout_s"]} s\t{x["command"]}')
        return 0
    missing = [k for k in ('src', 'faults', 'sha', 'dir') if not getattr(a, k)]
    if missing:
        p.error('needs --' + ', --'.join(missing))
    if not re.fullmatch(r'[0-9a-f]{9,40}', a.sha):
        p.error('--sha must be 9 to 40 lowercase hexadecimal digits')
    if a.transport == 'rdma' and not (a.rdma_dev and a.rdma_ip):
        p.error('--transport rdma needs --rdma-dev and --rdma-ip')
    if inside_git(a.dir):
        p.error(f'--dir {a.dir} is inside a Git tree: raw artifacts stay outside Git')
    out = Path(a.dir)
    if not a.dry:
        for t in (a.src, a.faults):
            if not Path(t).is_dir():
                p.error(f'{t} is not a directory')
        q = qualify_module()
        bad = [e for e in (identity_error(a.src, a.sha, q), identity_error(a.faults, a.sha, q)) if e]
        if bad:
            sys.exit('candidate_run: ' + '; '.join(bad))
        (out / 'logs').mkdir(parents=True, exist_ok=True)
    src = Sources(a)
    mine = latest(src.att[0][1])
    todo = [g for g in groups if not a.groups_all[g]['command'].startswith('@') and (a.rerun and g in groups or g not in mine
            or mine[g]['status'] == 'interrupted') and a.groups_all[g]['transport'] in ('any', a.transport)]
    if a.dry:
        for g in groups:
            state = 'run' if g in todo else 'done' if g in mine else 'evaluated by the driver' if a.groups_all[g]['command'].startswith('@') \
                else f'NOTRUN (needs {a.groups_all[g]["transport"]})'
            print(f'{g}\t{state}\tceiling {a.groups_all[g]["timeout_s"]} s\t{expand(a.groups_all[g]["command"], a)}')
    else:
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
        try:
            for g in todo:  # one pass: a failed group is not retried unless --rerun names it
                n = 1 + max([int(r['attempt']) for r in read_attempts(out) if r['group'] == g] or [0])
                rec = run_group(g, a, out, n)
                with (out / 'groups.tsv').open('a') as f:
                    if (out / 'groups.tsv').stat().st_size == 0:
                        f.write(ATTEMPT_HEAD)
                    f.write('\t'.join(str(rec[k]) for k in ATTEMPT_HEAD.split()) + '\n')
                emit(rows, src, a, out)
                if rec['status'] == 'interrupted':
                    break
        except KeyboardInterrupt:
            pass
        finally:
            res, md, count = emit(rows, src, a, out)
        print('\n'.join(md))
        return 1 if count['FAIL'] else 0
    res, md, count = emit(rows, src, a, None)
    print('\n'.join(md))
    return 0


if __name__ == '__main__':
    sys.exit(main())
