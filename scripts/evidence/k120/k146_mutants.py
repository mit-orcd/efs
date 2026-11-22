#!/usr/bin/env python3
"""K146 mutants of open_flock_release_drain and the retry worker's selection (src/client/efs_fuse/open.c): each must make tests/test_k146_flock_release_retry.py
fail on a Linux build tree (libefs.a, tests/faults/efsd, tests/faults/flock-client built; EFS_FUSE_PREFIX in the environment if fuse3 needs it).
Usage: python3 scripts/evidence/k120/k146_mutants.py   (exit 0: clean passes, every mutant killed; the source is restored)"""
import os, subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = root / 'src/client/efs_fuse/open.c'
orig = src.read_text()
prefix = os.environ.get('EFS_FUSE_PREFIX')
M = {
 'no drain before an acquire': [("int rc=(op&EFS_FLOCK_FCNTL)?EFS_OK:open_flock_release_drain(r,owner);", "int rc=EFS_OK;")],
 'drain skips the pending release (wrong filter)': [("!w->release_after || w->request.owner==owner) {w=w->next;continue;}", "1) {w=w->next;continue;}")],
 'drain only the acquirer\'s own ledger': [("open_wait_barrier(r,w->request.owner,0,0,UINT64_MAX,0);\n        /* BUSY", "open_wait_barrier(r,owner,0,0,UINT64_MAX,0);\n        /* BUSY")],
 'retry worker ignores rows that only have a pending flock release': [("if ((r->close_pending || r->wait_pending) && open_retry_better(r, selected))", "if (r->close_pending && open_retry_better(r, selected))")],
}
def build():
    cmd = ['make', '-j8'] + (['EFS_FUSE_PREFIX=' + prefix] if prefix else []) + ['tests/faults/flock-client']
    subprocess.run(cmd, cwd=root, check=True, capture_output=True)
def run():
    try:
        return subprocess.run([sys.executable, str(root / 'tests/test_k146_flock_release_retry.py')], capture_output=True, timeout=120).returncode
    except subprocess.TimeoutExpired:
        return 'timeout'
bad = 0
try:
    build(); rc = run(); print('clean:', rc); bad += rc != 0
    for name, edits in M.items():
        t = orig
        for a, b in edits:
            assert t.count(a) == 1, name
            t = t.replace(a, b)
        src.write_text(t); build(); rc = run()
        print('mutant', name, '->', rc, 'KILLED' if rc != 0 else 'SURVIVED'); bad += rc == 0
finally:
    src.write_text(orig); build()
sys.exit(1 if bad else 0)
