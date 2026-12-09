#!/usr/bin/env python3
"""K263 step 2 (c): what the two-mount case h sees of the revision tag. usage: fence_removed.py WORK [ROUNDS]

Two things keep a mount from reading old bytes after another mount's write: the K236 recall, which drops its view of the
file, and the revision tag. Case h cannot tell whether the second is there while the first is. This copies the tree twice
into WORK (a new directory on disk), removes the recall's drop from both, makes the tag of the second copy epoch-only,
builds each and runs h (default 40 rounds). Expected: the first copy PASS, the second FAIL. Run it from a built tree;
stores go where paired_cases.py puts them (check that against AGENTS.md before running on a test host)."""
import os, shutil, subprocess, sys
from pathlib import Path

tree = Path(__file__).resolve().parents[3]
work = Path(sys.argv[1])
rounds = sys.argv[2] if len(sys.argv) > 2 else '40'
FENCE = [('src/client/efs_fuse/delegation.c', '    efs_client_map_opened(f->ino);\n', '    ;\n')]
EPOCH_ONLY = [('src/client/read.c', 't->revision == k->revision && end <= t->size', 'end <= t->size'),
              ('src/client/read.c', 'same = ok && row->revision == k.revision;', 'same = ok;')]

got = {}
for name, edits in (('revision', FENCE), ('epoch-only', FENCE + EPOCH_ONLY)):
    copy = work / name
    shutil.copytree(tree, copy, symlinks=True, ignore=shutil.ignore_patterns('.git', 'graphify-out'))
    for rel, old, new in edits:
        s = (copy / rel).read_text()
        assert s.count(old) == 1, (rel, old)
        (copy / rel).write_text(s.replace(old, new))
    with open(work / (name + '.build.log'), 'w') as log:
        subprocess.run(['make', '-j16', 'all', 'tests/faults/efsd'], cwd=copy, stdout=log, stderr=log, check=True)
    p = subprocess.run([sys.executable, 'scripts/evidence/k263/paired_cases.py', 'h'], cwd=copy, capture_output=True,
                       text=True, env=dict(os.environ, EFS_K263_H_ROUNDS=rounds))
    (work / (name + '.h.log')).write_text(p.stdout + p.stderr)
    got[name] = p.returncode
    bad = [line for line in p.stdout.splitlines() if line.startswith('BAD')]
    print('%s: rc=%d, failed checks %d%s' % (name, p.returncode, len(bad), ', first: ' + bad[0] if bad else ''))
    for line in p.stdout.splitlines():
        if line.startswith(('h ', 'RESULT')):
            print('  ' + line)

ok = got['revision'] == 0 and got['epoch-only'] != 0 and 'BAD h ' in (work / 'epoch-only.h.log').read_text()
print('fence removed: the revision tag alone keeps h exact, an epoch-only tag does not:', 'PASS' if ok else 'FAIL')
sys.exit(not ok)
