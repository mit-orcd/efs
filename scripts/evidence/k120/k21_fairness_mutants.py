#!/usr/bin/env python3
"""K21 mutants of the retry worker's priority for a pending flock release (src/client/efs_fuse/open.c): each must make
tests/test_k21_retry_fairness.py fail. Runs anywhere the test compiles (it extracts the real functions).
Usage: python3 scripts/evidence/k120/k21_fairness_mutants.py   (exit 0: clean passes, every mutant killed; the source is restored)"""
import subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = root / 'src/client/efs_fuse/open.c'
orig = src.read_text()
M = {
 'priority recomputed from the scheduled release at every pass (the round-2 code: the row stays first for good)': [
   ("    if (!r->wait_pending) r->urgent = 0; /* nothing left to resend: no first visit owed */\n", "    r->urgent = 0;\n"),
   ("            if(w->sequence<order)order=w->sequence;\n", "            if(w->sequence<order)order=w->sequence;\n            if(w->release_after)r->urgent=1;\n"),
   ("        selected->urgent = 0;\n", "")],
 'priority never consumed by the worker': [("        selected->urgent = 0;\n", "")],
 'the token survives the last resend (wait_pending 0 clears nothing)': [("    if (!r->wait_pending) r->urgent = 0; /* nothing left to resend: no first visit owed */\n", "")],
 'no first visit (urgent not compared)': [("    if (r->urgent != s->urgent) return r->urgent;\n", "")],
 'armed for every owed release, proven at once or not': [("    if(fresh && rc!=EFS_OK)open_release_arm(r);\n    return rc;\n}\n\n/* flock(LOCK_UN)", "    open_release_arm(r);\n    return rc;\n}\n\n/* flock(LOCK_UN)")],
}
def run():
    return subprocess.run([sys.executable, str(root / 'tests/test_k21_retry_fairness.py')], capture_output=True, timeout=60).returncode
bad = 0
try:
    rc = run(); print('clean:', rc); bad += rc != 0
    for name, edits in M.items():
        t = orig
        for a, b in edits:
            assert t.count(a) == 1, (name, a)
            t = t.replace(a, b)
        src.write_text(t); rc = run()
        print('mutant', name, '->', rc, 'KILLED' if rc != 0 else 'SURVIVED'); bad += rc == 0
finally:
    src.write_text(orig)
sys.exit(1 if bad else 0)
