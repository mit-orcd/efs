#!/usr/bin/env python3
"""Which transport each mounted test uses when EFS_TRANSPORT=rdma is set outside. Static reading of the sources;
nothing is run. Usage (repo root): python3 scripts/evidence/tests_transport/table.py
Writes docs/status/2026-12/tests-transport-20261228.md from page.md (the prose) and the tables."""
import ast, re, sys
from pathlib import Path

root = Path.cwd()
budget = []
for line in (root / 'tests/budgets.tsv').read_text().splitlines():
    if line and not line.startswith(('#', 'command\t')):
        budget += re.findall(r'tests/[\w./-]+\.(?:py|sh)', line.split('\t')[0])
listed = sorted(set(budget))
hand = sorted(str(p.relative_to(root)) for d in ('tests/live', 'tests/posix') for p in (root / d).glob('*')
              if p.suffix in ('.py', '.sh'))
local = {p.stem: p for d in ('tests', 'tests/live', 'tests/posix') for p in (root / d).glob('*.py')}
# "Mounted": the source (or a helper it imports) mounts or needs a FUSE mount. tests/posix runs against a given mount.
MOUNT = re.compile(r'fusermount|/dev/fuse|\bfuse_ok\(|\bMount\(|scripts/client\.sh|client\.sh|ismount\(|/proc/mounts')
# "Starts a cluster": the harness class, an efsd launch, or the cluster scripts. A word "efsd" alone is not enough.
CLUSTER = re.compile(r"\bCluster\(|\bEFSD\b|/\s*['\"]efsd['\"]|\./efsd\b|['\"/]efsd['\"]\s*,|server\.sh|cluster\.sh|\.start\(\d")

def code(path):
    """Source without comments and docstrings."""
    text = path.read_text(errors='replace')
    if path.suffix != '.py':
        return '\n'.join('' if l.lstrip().startswith('#') else l for l in text.split('\n'))
    tree = ast.parse(text)
    lines = text.split('\n')
    for n in ast.walk(tree):
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            for i in range(n.lineno - 1, n.end_lineno):
                lines[i] = ''
    return '\n'.join('' if l.lstrip().startswith('#') else l for l in lines)

def settings(path):
    """(line, kind) for every place this file sets EFS_TRANSPORT: 'tcp', 'rdma', 'default-tcp', 'other', 'drop'."""
    out = []
    if path.suffix != '.py':
        for i, l in enumerate(code(path).split('\n'), 1):
            m = re.search(r'\bEFS_TRANSPORT=[\'"]?(tcp|rdma)\b', l)
            if m:
                out.append((i, m[1]))
        return out
    def value(n, v):
        if isinstance(v, ast.Constant):
            out.append((n.lineno, v.value if v.value in ('tcp', 'rdma') else 'other'))
        else:
            out.append((n.lineno, 'other'))
    for n in ast.walk(ast.parse(path.read_text(errors='replace'))):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Subscript) and getattr(t.slice, 'value', None) == 'EFS_TRANSPORT':
                    value(n, n.value)
        elif isinstance(n, ast.keyword) and n.arg == 'EFS_TRANSPORT':
            value(n.value, n.value)
        elif isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if getattr(k, 'value', None) == 'EFS_TRANSPORT':
                    value(k, v)
    for i, l in enumerate(code(path).split('\n'), 1):
        m = re.search(r'setenv\(\\?"EFS_TRANSPORT\\?",\s*\\?"(tcp|rdma)|(?:export |; )EFS_TRANSPORT=(tcp|rdma)', l)
        if m:
            out.append((i, m[1] or m[2]))
        if 'EFS_TEST_TRANSPORT' in l or re.search(r'add_argument\(.--transport', l):
            out.append((i, 'own'))
        if re.search(r'startswith\(.*[\'"]EFS_(TRANSPORT)?[\'"]', l):
            out.append((i, 'drop'))
    return sorted(set(out))

def imports(path, seen):
    if path.suffix != '.py':
        return seen
    for n in ast.walk(ast.parse(path.read_text(errors='replace'))):
        if isinstance(n, ast.ImportFrom) and {a.name for a in n.names} <= {'wait', 'lane'}:
            continue   # only a polling helper is borrowed, not that test's cluster
        names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) else []
        for m in names:
            p = local.get((m or '').split('.')[-1])
            if p and p.stem != 'k33_daemons' and p not in seen:
                seen.add(p)
                imports(p, seen)
    return seen

# Read by hand: these only check strings or refusals, no daemon of theirs runs with the transport.
STUBS = {'test_candidate_run.py', 'test_destructive_guards.py', 'test_fixture_interrupt.py',
         'live/concurrent_extend_eof.py', 'live/exclusive_create_visibility.py'}  # run on a mount they are given
# Something here really starts a daemon or a mount.
LAUNCH = re.compile(r'\bCluster\(|\bMount\(|\bEFSD\b|Popen\([^)]*efsd|\./efsd\b|[\'"/]efsd[\'"]\s*[,)]|server\.sh|cluster\.sh|\.start\(\d')
every_of = {}

def verdict(rel):
    path = root / rel
    body = code(path)
    helpers = set() if rel.startswith('tests/posix/') else imports(path, set())
    every = body + ''.join(code(p) for p in helpers)
    mounted = bool(MOUNT.search(every)) or rel.startswith('tests/posix/')
    cluster = bool(CLUSTER.search(every)) or (path.suffix == '.sh' and bool(re.search(r'\befsd\b', every)))
    found = [(rel, i, k) for i, k in settings(path)]
    if not found:
        found = [(str(p.relative_to(root)), i, k) for p in sorted(helpers) for i, k in settings(p)]
    cluster = cluster or any(f == rel and k in ('tcp', 'rdma', 'own') for f, _, k in found)  # it names a transport for something
    every_of[rel] = every
    return mounted, cluster, found, body

# A reason for TCP that the source itself gives (read by hand; a docstring that only says "TCP" is not one).
WHY = {
    'live/raft_read_freshness.py': 'cuts the leader off with TCP relays',
    'test_mount_silent_member.py': 'the silent member accepts TCP connections and never answers',
    'live/server_shutdown.py': 'sends partial TCP frames',
    'test_transport_select.py': 'tests the transport selection itself',
    'test_soak_transport.py': 'tests soak.py\'s --transport switch (no real cluster)',
}

rows = []
for rel in sorted(set(listed + hand)):
    if not (root / rel).exists():
        continue
    mounted, cluster, found, body = verdict(rel)
    if not (mounted or cluster):
        continue
    kinds = {k for _, _, k in found}
    where = ', '.join(f'{f.removeprefix("tests/")}:{i}' for f, i, k in found)
    if not cluster:
        v = 'starts no cluster'
    elif 'own' in kinds:
        v = 'own switch'
    elif 'tcp' in kinds:
        v = 'forces TCP'
    elif 'rdma' in kinds:
        v = 'forces RDMA'
    elif 'drop' in kinds and 'run_transport(' not in body:
        v = 'drops it (auto)'
    elif 'run_transport(' in body or rel.endswith('.sh') or (re.search(r'os\.environ', every_of[rel]) and LAUNCH.search(every_of[rel])):
        v = 'follows'
    else:
        v = 'not determined'
    if rel.removeprefix('tests/') in STUBS:
        v = 'starts no cluster'
    rows.append((v, rel, 'list' if rel in listed else 'hand', 'mount' if mounted else '-', where, WHY.get(rel.removeprefix('tests/'), '')))
ORDER = ['follows', 'forces TCP', 'own switch', 'drops it (auto)', 'forces RDMA', 'not determined', 'starts no cluster']
def name(r):
    n = r[1].removeprefix('tests/')
    # the forcing line, when it is in another file, names that file
    where = [w for w in r[4].split(', ') if w]
    if r[0] == 'forces TCP' and where:
        f, i = where[0].rsplit(':', 1)
        n += f':{i}' if f == n else f' (via {f}:{i})'
    return f'`{n}`' + ('' if r[2] == 'list' else ' \\*') + ('' if r[3] == 'mount' else ' †')

PAGE = Path(__file__).with_name('page.md').read_text()
count = ['| With `EFS_TRANSPORT=rdma` set outside | in `budgets.tsv` | run by hand |', '|---|---|---|']
body = []
for v in ORDER:
    got = [r for r in sorted(rows) if r[0] == v]
    count.append(f'| {v} | {sum(r[2] == "list" for r in got)} | {sum(r[2] == "hand" for r in got)} |')
    if v == 'forces TCP':
        body += [f'## {v}: with a reason in the source', '', '| Test | Reason |', '|---|---|']
        body += [f'| {name(r)} | {r[5]} |' for r in got if r[5]]
        body += ['', f'## {v}: no reason in the source', '', ', '.join(name(r) for r in got if not r[5]) + '.', '']
    else:
        body += [f'## {v}', '', ', '.join(name(r) for r in got) + '.', '']
out = PAGE.replace('@TCP@', str(sum(r[0] == 'forces TCP' for r in rows))).replace('@COUNTS@', '\n'.join(count)).replace('@TABLES@', '\n'.join(body).rstrip())
(root / 'docs/status/2026-12/tests-transport-20261228.md').write_text(out + ('' if out.endswith('\n') else '\n'))
