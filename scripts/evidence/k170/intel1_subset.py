#!/usr/bin/env python3
"""Run from a built tree holding cmds.all (`make -n test-all`, comment lines dropped).

  intel1_subset.py RELATED OUTDIR

Writes OUTDIR/unit.txt and OUTDIR/daemon.txt: the commands whose tests/budgets.tsv component is client/*
or that name a test of RELATED (one path or name per line). A command is "daemon" when its script, a module
it imports or a script it names, followed to any depth, reaches the daemon harness. Over-counting only
makes a command run alone."""
import re, sys
from pathlib import Path

related = {l.strip().split('/')[-1] for l in open(sys.argv[1]) if l.strip()}
out = Path(sys.argv[2])
rows = [l.rstrip('\n').split('\t') for l in open('tests/budgets.tsv') if not l.startswith('#')]
client = {r[0].strip() for r in rows if len(r) > 5 and any(c.startswith('client/') for c in r[5].split(','))}
scripts = {}
for top in ('tests', 'scripts'):
    for q in Path(top).rglob('*.py'):
        scripts.setdefault(q.name, []).append(q)
# compiles snippets that name efsd; starts no daemon
NOT_DAEMON = {'test_faults_env_ignored.py'}
STARTS = re.compile(r"Popen\([^\n]*(efsd|EFSD|efs_fuse|efs-fuse|FUSE)|cluster\.sh|'efsd'|/ 'efsd'|\['\./efsd")


def daemon(path, seen):
    if path in seen or path.name in NOT_DAEMON:
        return False
    seen.add(path)
    if path.name == 'k33_daemons.py':
        return True
    text = path.read_text(errors='replace')
    if STARTS.search(text):
        return True
    named = {m + '.py' for m in re.findall(r'^\s*(?:from|import) +([A-Za-z0-9_]+)', text, re.M)}
    if re.search(r'subprocess|runpy|execv|importlib', text):
        named |= set(re.findall(r'([A-Za-z0-9_]+\.py)\b', text))
    return any(daemon(q, seen) for n in named for q in scripts.get(n, []))


cmds, cur = [], ''
for line in open('cmds.all').read().split('\n'):
    cur += ('\n' if cur else '') + line
    if not line.endswith('\\'):
        if cur.strip():
            cmds.append(cur)
        cur = ''
split = {'unit': [], 'daemon': []}
for c in cmds:
    if not (any(re.search(r'\b%s\b' % n, c) for n in related) or c.split('\n')[0].strip() in client):
        continue
    files = [Path(s) for s in re.findall(r'(?:tests|scripts)/[A-Za-z0-9_/-]+\.py', c)]
    split['daemon' if any(f.exists() and daemon(f, set()) for f in files) else 'unit'].append(c)
for name, got in split.items():
    (out / (name + '.txt')).write_text(''.join(c + '\n' for c in got))
    print('%s commands %d' % (name, len(got)))
