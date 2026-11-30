#!/usr/bin/env python3
"""K171: mutants the mounted tests/test_k171_halted_leader_abandon.py must fail on.

Each is applied to a copy of this tree, efs-fuse is rebuilt there and the test must fail with the named line. Needs a
built tree (`make tests/faults/efsd efs-fuse efs-mgmt`), /dev/fuse and fusermount3; about 3 minutes in all."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[3]
SOURCE = 'src/client/efs_fuse/append.c'
MUTANTS = {
    'owed: the worker never sends': (
        'int take = o->used && !o->busy && !g_owed.stop;', 'int take = 0;', 'abandon answered after None'),
    'writer abandon goes on past its scope end': (
        'while (stats_now_ms() < until && !efs_wait_over(&w)) {', 'while (stats_now_ms() < until) {',
        'abandon calls that sent nothing'),
}
if not (root / 'efs-fuse').exists() or not os.access('/dev/fuse', os.R_OK | os.W_OK):
    sys.exit('needs a built tree and /dev/fuse')
survivors = 0
with tempfile.TemporaryDirectory(prefix='efs-k171h-mut-') as d:
    tree = Path(d) / 'tree'
    shutil.copytree(root, tree, symlinks=True,
                    ignore=shutil.ignore_patterns('.git', 'results', 'docs', 'graphify-out', 'artifacts'))
    source = (tree / SOURCE).read_text()
    for name, (old, new, line) in MUTANTS.items():
        assert source.count(old) == 1, f'{name}: pattern found {source.count(old)} times'
        (tree / SOURCE).write_text(source.replace(old, new))
        subprocess.run(['make', '-j8', 'efs-fuse'], cwd=tree, check=True, stdout=subprocess.DEVNULL)
        r = subprocess.run([sys.executable, 'tests/test_k171_halted_leader_abandon.py'], cwd=tree,
                           capture_output=True, text=True, timeout=240)
        killed = r.returncode != 0 and line in r.stderr and 'SETUP' not in r.stderr
        survivors += not killed
        print(f'{"KILLED " if killed else "SURVIVED"} {name}', flush=True)
        if not killed:
            print(r.stdout[-3000:], r.stderr[-3000:])
sys.exit(1 if survivors else 0)
