#!/usr/bin/env python3
"""Run the candidate run plan once on one built host tree and print a per-row verdict table.

  python3 scripts/candidate_run.py --list [--rows K1,K2 | --groups G,OT]
  python3 scripts/candidate_run.py --dry --src SRC --faults FAULTS --sha SHA --dir DIR [--transport rdma ...]
  python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp [--groups OT,Ha]
  python3 scripts/candidate_run.py --combine DIR [DIR ...]

One DIR is one attempt on one host: it must be empty or absent, outside Git, and there is no resume, rerun or merge. A
second attempt is a new DIR; --combine reads the results.tsv of each (all must exist and carry the same commit) and prints
one table: per check FAIL if any attempt failed it, else PASS if any passed it, else NOTRUN; a row is PASS only when no
attempt anywhere failed any of its checks, and every attempt is listed.
Each group of scripts/candidate_groups.tsv runs once in SRC with a ceiling (timeout_s): on a
timeout or interrupt the group and every process it started are killed (SIGTERM, then SIGKILL) and it is a FAIL
TIMEOUT or NOTRUN. Group verdict: a `VERDICT <name> FAIL` line is FAIL whatever the exit code; exit 0 PASS, exit 3 or 77
NOTRUN, other exits FAIL; a NOTRUN verdict line, or a `proof` the output does not show, is NOTRUN. G (make test-all through
scripts/make_test_summary.sh) answers each recipe test of a row from this run's own timings.tsv and summary.txt (stale
ones are deleted first); --make-test DIR is used only when G is not run here and DIR/commit names --sha (the
operator's word). Q cells answer each row from the gates it names in run.json. Trees must carry the candidate's build
identity. results.tsv, results.md and SHA256SUMS are rewritten after every group and on interrupt. Exit 0 when no row is FAIL.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
FIELDS = ('SRC', 'FAULTS', 'SHA', 'DIR', 'RDMA_DEV', 'RDMA_IP')
GROUP_HEAD = 'group\tstatus\trc\twall_s\tlog\tverdict\tnote\n'
RANK = {'PASS': 0, 'NOTRUN': 1, 'FAIL': 2}
FAIL_LINE = re.compile(r'(?m)^VERDICT\s+\S+\s+FAIL\b.*')
NOTRUN_LINE = re.compile(r'(?m)^(?:VERDICT\s+\S+\s+NOTRUN\b|NOTRUN\b|[\w .-]{1,60}: NOTRUN\b).*')
SUBLOGS = ('OT', 'OR', 'SIT', 'SIR')  # shortcut: only the own-run batches keep per-command logs under DIR/<group>/; upgrade if another group needs it
CELL = re.compile(r'Q\d[TR]')


def table(path):
    """Rows of a TSV as dicts; '#' lines and blank lines are skipped, the first other line is the header."""
    lines = [l for l in Path(path).read_text().splitlines() if l.strip() and not l.startswith('#')]
    head = lines[0].split('\t')
    return [dict(zip(head, l.split('\t'))) for l in lines[1:]]


def worst(vs):
    return max(vs, key=RANK.get, default='NOTRUN')


def expand(cmd, a):
    for k in FIELDS:
        cmd = cmd.replace('{' + k + '}', str(getattr(a, k.lower()) or ''))
    return cmd


# ---- answering rows ----------------------------------------------------------------------------------

def make_test_results(d, sha):
    """((command, seconds, rc) lines, failed commands, NOTRUN commands, OVERBUDGET commands) or (None, reason)."""
    d = Path(d)
    if not ((d / 'commit').is_file() and (d / 'commit').read_text().strip() == sha):
        return None, f'make test result in {d} is not for commit {sha[:12]}'
    if not ((d / 'timings.tsv').is_file() and (d / 'summary.txt').is_file()):
        return None, f'no timings.tsv and summary.txt in {d}'
    timed = [l.split('\t') for l in (d / 'timings.tsv').read_text().splitlines()[1:] if l.count('\t') >= 3]
    rest = [l.split('\t') for l in (d / 'summary.txt').read_text().splitlines()[1:]]
    return ([(c, float(sec), int(rc)) for _, sec, rc, c, *_ in timed], [f[2] for f in rest if len(f) > 2 and f[0].isdigit()],
            [f[2] for f in rest if f[0] == 'NOTRUN' and len(f) > 2], [f[4] for f in rest if f[0] == 'OVERBUDGET' and len(f) > 4]), ''


def test_check(t, mt):
    if mt[0] is None:
        return t, 'NOTRUN', f'{t}: {mt[1]}', 0.0
    timed, failed, notrun, over = mt[0]
    pat = re.compile(rf'(?<![\w]){re.escape(t)}(?![\w])')
    hit = [x for x in timed if pat.search(x[0])]
    sec = sum(x[1] for x in hit)
    if any(x[2] for x in hit) or any(pat.search(c) for c in failed):  # a failure listed in summary.txt counts even without a timing line
        return t, 'FAIL', f'{t} failed in the make test result', sec
    if any(pat.search(c) for c in notrun):
        return t, 'NOTRUN', f'{t}: NOTRUN in the make test result', sec
    if not hit:
        return t, 'NOTRUN', f'{t}: not in the make test result', 0.0
    return t, 'PASS', f'{t} ok' + (' (OVERBUDGET)' if any(pat.search(c) for c in over) else ''), sec


def gates_for(spec, cell):
    """Gate names a plan row's gates cell asks of one Q cell."""
    for item in spec.split(';'):
        cells, _, gates = item.partition('=')
        if cells == '*' or cell in cells.split('+'):
            return gates.split('+')
    return []


def checks(r, groups, mt, out, a):
    """[(key, verdict, reason, seconds)] of one plan row from this directory's groups."""
    res = []
    for g in (x for x in r['groups'].split(',') if x != '-'):
        rec = groups.get(g)
        gr = a.groups_all[g]
        sec = float(rec['wall_s']) if rec else 0.0
        if g == 'G':
            res += [test_check(t, mt) for t in r['tests'].split(',') if t != '-']
        elif rec is None:
            tr = gr['transport']
            res.append((g, 'NOTRUN', f'{g} needs a {tr} host' if tr not in ('any', a.transport) else f'{g} not run', 0.0))
        elif CELL.fullmatch(g):
            run = out / 'logs' / f'{g}.run.json'
            seen = {x['gate']: x['verdict'] for x in json.loads(run.read_text()).get('gates', [])} if run.is_file() else None
            if rec['status'] == 'timeout' or rec['note'].startswith('not shown'):
                res.append((g, rec['verdict'], f'{g} {rec["note"]}', sec))
            elif seen is None:
                res.append((g, 'FAIL' if rec['status'] == 'done' else 'NOTRUN', f'{g} rc {rec["rc"]}, no run.json', sec))
            else:
                res += [(f'{g}/{x}', seen.get(x, 'NOTRUN'), f'{g} gate {x} {seen.get(x, "absent")}', sec)
                        for x in (gates_for(r['gates'], g) if r['gates'] != '-' else [])] or [(g, 'NOTRUN', f'{g}: no gate named for {r["row"]}', 0.0)]
        else:
            res.append((g, rec['verdict'], f'{g} {rec["note"]}', sec))
    return res


def row_result(r, groups, mt, out, a):
    if r['tier'] == 'c' or r['groups'] == '-':
        return 'NOTRUN', 'no command asserts this row', 0.0, []
    cs = checks(r, groups, mt, out, a)
    if not cs:
        return 'NOTRUN', 'no evidence: the row names no check this run can answer', 0.0, []
    v = worst(c[1] for c in cs)
    shown = [c for c in cs if c[1] == v]
    return v, '; '.join(c[2] for c in shown), sum(c[3] for c in cs), cs


# ---- running -----------------------------------------------------------------------------------------

def descendants(pid):
    """pid and every process below it, by parent links (tests and qualify start their own sessions, so a process group misses them)."""
    ps = subprocess.run(['ps', '-A', '-o', 'pid=,ppid='], capture_output=True, text=True).stdout.split('\n')
    kids = {}
    for line in ps:
        f = line.split()
        if len(f) == 2:
            kids.setdefault(int(f[1]), []).append(int(f[0]))
    out, todo = [], [pid]
    while todo:
        out.append(todo.pop())
        todo += kids.get(out[-1], [])
    return out


def kill_tree(p):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in descendants(p.pid):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        try:
            p.wait(timeout=10 if sig == signal.SIGTERM else 30)
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def rdma_shown(out, g, dev):
    """Q?R: some gate's result.json records the --rdma-dev device as present on this host."""
    for f in (out / g.lower() / 'o' / 'gates').glob('*/result.json'):
        env = json.loads(f.read_text()).get('host_env', {}).get('rdma', {})
        if env.get('device') == dev and env.get('present'):
            return True
    return False


def outcome(g, gr, rc, status, text, out, a):
    """(verdict, note) of one finished group."""
    if status == 'timeout':
        return 'FAIL', f'TIMEOUT after {gr["timeout_s"]} s'
    if status == 'interrupted':
        return 'NOTRUN', 'interrupted'
    fail = FAIL_LINE.search(text)
    if rc not in (0, 3, 77):
        return 'FAIL', f'rc {rc}' + (' (command not found)' if rc == 127 else '')
    if fail:
        return 'FAIL', f'rc {rc} but {fail.group(0)[:100]!r}'
    if rc in (3, 77) and not CELL.fullmatch(g):  # 3: NOTRUN of make_test_summary.sh, qualify.py and v1; 77: soak.py's skip. A Q cell's gates decide.
        return 'NOTRUN', f'exit {rc} (NOTRUN)'
    if NOTRUN_LINE.search(text) and not CELL.fullmatch(g):
        return 'NOTRUN', 'a NOTRUN verdict line, exit 0'
    proof = gr['proof']
    if proof == '@host_env':
        if not rdma_shown(out, g, a.rdma_dev):
            return 'NOTRUN', f'not shown to be rdma: no gate result.json records {a.rdma_dev} as present'
    elif proof != '-' and not re.search(proof, text):
        return 'NOTRUN', f'not shown to be {gr["transport"]}: the output never matches {proof!r}'
    return 'PASS', f'rc {rc}'


def run_group(g, a, out):
    gr = a.groups_all[g]
    log = out / 'logs' / f'{g}.log'
    tr = gr['transport'] if gr['transport'] != 'any' else a.transport
    env = dict(os.environ, EFS_TRANSPORT=tr, RDMA_DEV=a.rdma_dev or '', RDMA_IP=a.rdma_ip or '')
    if tr == 'rdma':
        env['EFS_RDMA_DEV'] = a.rdma_dev
    if g == 'G':  # stale results never answer this run
        for n in ('timings.tsv', 'summary.txt'):
            (Path(a.src) / n).unlink(missing_ok=True)
    t0, status, rc = time.time(), 'done', 0
    with log.open('w') as f:
        p = subprocess.Popen(['bash', '-c', expand(gr['command'], a)], cwd=a.src, env=env, stdout=f,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(timeout=int(gr['timeout_s']))
        except subprocess.TimeoutExpired:
            kill_tree(p)
            status, rc = 'timeout', -9
        except KeyboardInterrupt:
            kill_tree(p)
            status, rc = 'interrupted', -2
    if g == 'G':
        (out / 'make-test').mkdir()
        for n in ('timings.tsv', 'summary.txt'):
            if (Path(a.src) / n).is_file():
                shutil.copy(Path(a.src) / n, out / 'make-test' / n)
        (out / 'make-test' / 'commit').write_text(a.sha + '\n')
    if CELL.fullmatch(g) and (out / g.lower() / 'o' / 'run.json').is_file():
        shutil.copy(out / g.lower() / 'o' / 'run.json', out / 'logs' / f'{g}.run.json')
    text = log.read_text(errors='replace')
    if g in SUBLOGS:
        text += ''.join(f.read_text(errors='replace') for f in sorted((out / g.lower()).rglob('*.log')))
    verdict, note = outcome(g, gr, rc, status, text, out, a)
    return dict(group=g, status=status, rc=rc, wall_s=f'{time.time() - t0:.1f}', log=f'logs/{g}.log', verdict=verdict, note=note)


def emit(rows, groups, a, out):
    """Evaluate every selected row now; write the files unless out is None."""
    mt = (make_test_results(out / 'make-test', a.sha) if 'G' in groups else make_test_results(a.make_test, a.sha) if a.make_test
          else (None, 'no make test result (G not run here)'))
    if 'G' in groups and mt[0] is None:
        mt = (None, f'G {groups["G"]["status"]}, rc {groups["G"]["rc"]}: no result')
    res = [(r['row'], *row_result(r, groups, mt, out, a), r['groups']) for r in rows]
    md = [f'Candidate `{a.sha}`, host {socket.gethostname()}', '', '| row | verdict | reason | wall |', '| --- | --- | --- | ---: |'] + [
        f'| {row} | {v} | {why} | {sec:.0f} s |' for row, v, why, sec, _, _ in res]
    count = {v: sum(1 for x in res if x[1] == v) for v in RANK}
    md += ['', ', '.join(f'{k} {n}' for k, n in count.items())]
    if out is not None:
        (out / 'results.tsv').write_text('row\tverdict\treason\twall_s\tgroups\tsha\thost\tchecks\n' + ''.join(
            f'{row}\t{v}\t{why}\t{sec:.1f}\t{g}\t{a.sha}\t{socket.gethostname()}\t{",".join(f"{c[0]}:{c[1]}" for c in cs)}\n'
            for row, v, why, sec, cs, g in res))
        (out / 'results.md').write_text('\n'.join(md) + '\n')
        keep = [out / n for n in ('groups.tsv', 'results.tsv', 'results.md')] + sorted(
            p for sub in ('logs', 'make-test') for p in (out / sub).rglob('*') if p.is_file())  # logs and results, not the sub-drivers' stores
        (out / 'SHA256SUMS').write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}\n'
                                                for p in keep if p.is_file()))
    return md, count


def combine(dirs):
    """The table of several attempts (one directory each): the worst verdict of each check, every attempt listed."""
    runs = []
    for d in dirs:
        f = Path(d) / 'results.tsv'
        if not f.is_file():
            sys.exit(f'candidate_run: {d} has no results.tsv; nothing written')
        runs.append((Path(d), table(f)))
    shas = {r['sha'] for _, rows in runs for r in rows}
    if len(shas) != 1:
        sys.exit(f'candidate_run: the directories carry different commits ({", ".join(sorted(s[:12] for s in shas))}); nothing written')
    keys, attempts = {}, {}
    for d, rows in runs:
        for r in rows:
            attempts.setdefault(r['row'], []).append(f'{r["host"]} {d.name}: {r["verdict"]}')
            for c in filter(None, r['checks'].split(',')):
                k, _, v = c.rpartition(':')
                keys.setdefault(r['row'], {}).setdefault(k, []).append(v)
            if not r['checks']:  # a row with no checks (no command, no evidence) keeps its own verdict
                keys.setdefault(r['row'], {}).setdefault('row', []).append(r['verdict'])
    out = [f'Candidate `{shas.pop()}`', '', '| row | verdict | attempts |', '| --- | --- | --- |']
    for row in sorted(keys):
        per = [('FAIL' if 'FAIL' in v else 'PASS' if 'PASS' in v else 'NOTRUN') for v in keys[row].values()]
        out.append(f'| {row} | {worst(per)} | {"; ".join(attempts[row])} |')
    return '\n'.join(out)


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
    p.add_argument('--combine', nargs='+', metavar='DIR', help='print the table of several finished attempts')
    p.add_argument('--transport', choices=('tcp', 'rdma'), default='tcp', help='what this host can run')
    p.add_argument('--src')
    p.add_argument('--faults')
    p.add_argument('--sha')
    p.add_argument('--dir')
    p.add_argument('--rdma-dev')
    p.add_argument('--rdma-ip')
    p.add_argument('--make-test', help='a directory with timings.tsv, summary.txt and commit (the candidate) of a make test-all run')
    a = p.parse_args(argv)
    if a.combine:
        print(combine(a.combine))
        return 0
    plan = table(a.plan)
    a.groups_all = {g['group']: g for g in table(a.groups_file)}
    rows, groups = select(plan, a)
    if a.list:
        for r in rows:
            print('\t'.join(r[k] for k in ('row', 'tier', 'groups', 'transport', 'members', 'wall_min')))
        for g in groups:
            x = a.groups_all[g]
            print(f'GROUP {g}\t{x["transport"]}\t{x["wall_min"]} min\tceiling {x["timeout_s"]} s ({x["ceiling_src"]})\t{x["command"]}')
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
    if out.exists() and any(out.iterdir()):
        p.error(f'--dir {out} is not empty: one directory is one attempt; use a new one and --combine')
    todo = [g for g in groups if not a.groups_all[g]['command'].startswith('@') and a.groups_all[g]['transport'] in ('any', a.transport)]
    done = {}
    if a.dry:
        for g in groups:
            print(f'{g}\t{"run" if g in todo else "NOTRUN (needs " + a.groups_all[g]["transport"] + ")"}\tceiling {a.groups_all[g]["timeout_s"]} s\t{expand(a.groups_all[g]["command"], a)}')
        print('\n'.join(emit(rows, done, a, None)[0]))
        return 0
    for t in (a.src, a.faults):
        if not Path(t).is_dir():
            p.error(f'{t} is not a directory')
    q = importlib.util.module_from_spec(importlib.util.spec_from_file_location('qualify', HERE / 'qualify.py'))
    q.__spec__.loader.exec_module(q)
    for t in (a.src, a.faults):  # the identity gate of scripts/qualify.py
        exe = Path(t) / 'efsd'
        if not exe.is_file():
            sys.exit(f'candidate_run: {exe} is missing: build the tree first')
        verdict, why = q.candidate_mismatch(q.identity_key(subprocess.run([str(exe), '--version'], capture_output=True, text=True, timeout=30).stdout), a.sha)
        if verdict:
            sys.exit(f'candidate_run: {t}: {why}')
    (out / 'logs').mkdir(parents=True, exist_ok=True)
    (out / 'groups.tsv').write_text(GROUP_HEAD)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    try:
        for g in todo:  # once each; a failed group is not retried
            rec = done[g] = run_group(g, a, out)
            with (out / 'groups.tsv').open('a') as f:
                f.write('\t'.join(str(rec[k]) for k in GROUP_HEAD.split()) + '\n')
            emit(rows, done, a, out)
            if rec['status'] == 'interrupted':
                break
    except KeyboardInterrupt:
        pass
    finally:
        md, count = emit(rows, done, a, out)
    print('\n'.join(md))
    return 1 if count['FAIL'] else 0


if __name__ == '__main__':
    sys.exit(main())
