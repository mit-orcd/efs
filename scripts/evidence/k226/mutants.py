#!/usr/bin/env python3
"""K226 member-side mutants of src/meta/lock.c: python3 scripts/evidence/k226/mutants.py, from the root of a throwaway
copy of the tree on Linux. Each mutant edits lock.c, builds and runs tests/test_lock, restores the file.
KILLED = the test failed; BUILD = it did not compile (not counted)."""
import os, subprocess, sys
from pathlib import Path
F = Path('src/meta/lock.c')
M = {
 'written record takes the request number (a late older request lowers a later lock)':
   [('req->type, pseq) != EFS_OK)', 'req->type, req->order.seq) != EFS_OK)')],
 'grant merges own records of another number (B1: a release skips the old bytes)':
   [('a.recs[i].type == req->type && a.recs[i].order.seq == req->order.seq) {', 'a.recs[i].type == req->type) {'),
    ('if (r->type == req->type && keep_exact && r->order.seq == req->order.seq)', 'if (r->type == req->type && keep_exact)')],
}
bad = 0
orig = F.read_text()
for name, edits in M.items():
    s = orig
    for old, new in edits:
        assert s.count(old) == 1, (name, old)
        s = s.replace(old, new)
    try:
        F.write_text(s)
        b = subprocess.run(['make', '-s', '-B', f'-j{os.cpu_count()}', 'tests/test_lock'], capture_output=True, text=True)
        r = None if b.returncode else subprocess.run(['./tests/test_lock'], capture_output=True, text=True, timeout=300)
    finally:
        F.write_text(orig)
    v = 'BUILD' if r is None else 'KILLED' if r.returncode else 'SURVIVED'
    bad += v != 'KILLED'
    print(f'{v:8} {name}')
sys.exit(1 if bad else 0)
