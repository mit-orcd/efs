#!/usr/bin/env python3
"""Before any part of the release gate starts: every row of part7-rows.tsv must name heads that are on the release head.
Stops (exit 1, each row named) when a row is PLACEHOLDER or OPEN (in its status or its text), when a branch or sha in its
'where' column is not an ancestor of the release head (git merge-base --is-ancestor), or when a status starts with 'none'.
Runs on the Mac, where the branches are. Exit 0 when every row is ready.
Usage: check_rows.py --release SHA [--rows FILE] [--repo DIR]   |   check_rows.py --self-check"""
import argparse, os, re, subprocess, sys, tempfile

BRANCH = re.compile(r'claude/[A-Za-z0-9._/-]+')
SHA = re.compile(r'\b(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b')
OPEN_WORDS = re.compile(r'\b(PLACEHOLDER|OPEN)\b')

def git(repo, *args):
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True)

def ancestor(repo, ref, release):
    if git(repo, 'rev-parse', '--verify', '-q', ref + '^{commit}').returncode != 0:
        return False, 'does not resolve'
    r = git(repo, 'merge-base', '--is-ancestor', ref, release)
    return r.returncode == 0, ('' if r.returncode == 0 else 'not an ancestor of the release head')

def check(rows_file, release, repo):
    stops = []
    lines = open(rows_file).read().splitlines()
    for n, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        f = line.split('\t') + [''] * 7
        row, status, where, text = f[0], f[1], f[2], ' '.join(f[2:4])
        why = []
        if OPEN_WORDS.search(status) or OPEN_WORDS.search(where):
            why.append('row is ' + (OPEN_WORDS.search(status) or OPEN_WORDS.search(where)).group(1))
        if status.strip().lower().startswith('none'):
            why.append('row has no cell (status none)')
        refs = sorted(set(BRANCH.findall(where)) | set(SHA.findall(where)))
        if not refs and re.search(r'\bdevel\b', status + ' ' + where):
            refs = ['devel']   # a row that runs on devel names devel: the release head must contain it
        if not refs:
            why.append('row names no branch or sha in its where column')
        for ref in refs:
            ok, msg = ancestor(repo, ref, release)
            if not ok:
                why.append(f'{ref} {msg}')
        if why:
            stops.append((row, n, why))
    for row, n, why in stops:
        print(f'STOP row {row} (line {n}): ' + '; '.join(why))
    print(f'PART 7 ROWS: {len(lines) - 1 - sum(1 for l in lines[1:] if not l.strip())} rows, {len(stops)} stop(s) against {release[:12]}')
    return 1 if stops else 0

def self_check(repo):
    head = git(repo, 'rev-parse', 'HEAD').stdout.strip()
    hdr = 'row\tstatus\twhere\tcommand\tred_before\tminutes\treason\n'
    good = 'GOOD\tlanded\t' + head + ' is the release head itself\tcmd\t-\t-\t-\n'
    bad = 'BAD\tPLACEHOLDER\tclaude/not-a-real-branch-xyz\tcmd\t-\t-\t-\n'
    with tempfile.TemporaryDirectory() as d:
        g = os.path.join(d, 'good.tsv'); b = os.path.join(d, 'bad.tsv')
        open(g, 'w').write(hdr + good); open(b, 'w').write(hdr + good + bad)
        import io, contextlib
        out1, out2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out1):
            r1 = check(g, head, repo)
        with contextlib.redirect_stdout(out2):
            r2 = check(b, head, repo)
    ok = r1 == 0 and r2 == 1 and 'STOP row BAD' in out2.getvalue() and 'STOP row GOOD' not in out2.getvalue()
    print('SELF-CHECK ' + ('PASS: one good row passes, one bad row stops and is named' if ok else 'FAIL'))
    return 0 if ok else 1

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--release'); ap.add_argument('--rows'); ap.add_argument('--repo', default='.')
    ap.add_argument('--self-check', action='store_true')
    a = ap.parse_args()
    repo = os.path.abspath(a.repo)
    if a.self_check:
        sys.exit(self_check(repo))
    if not a.release:
        ap.error('--release SHA is required')
    rows = a.rows or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'part7-rows.tsv')
    sys.exit(check(rows, a.release, repo))
