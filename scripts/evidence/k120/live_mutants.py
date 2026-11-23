#!/usr/bin/env python3
"""K120 live mutants of host_lock_wait: each must make tests/test_k120_flock_resend.py fail on a Linux build tree.
Usage (build tree with libefs.a and the faults efsd built): python3 scripts/evidence/k120/live_mutants.py
Exit 0: the clean source passes every case and every mutant is killed by at least one. The source file is restored.
Not here: "the resend ignores the stored receipt" (host_lock_wait's receipt probes) survives a live run: the apply of a second
WAIT_GRANT under the same identity is idempotent, so the probe saves a proposal, it does not decide the outcome; that mutant
is killed by tests/test_u4_wait_join.py (scripts/evidence/k120/mutants.py)."""
import os, shutil, subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = root / 'src/server/raft_host.c'
orig = src.read_text()
CASES = ('parked', 'granted', 'leader')
M = {
 'no join: every resend appends its own waiter': [("    if (req->request.id.seq) {\n        for (w=h->wait_head;", "    if (0 && req->request.id.seq) {\n        for (w=h->wait_head;")],
 'old leader keeps its waiter': [("        int aborting=!__atomic_load_n(&h->running, __ATOMIC_ACQUIRE) || !host_is_leader(h, ig);\n        pthread_mutex_lock(&h->wait_mu);\n        if(aborting)w->abort=1;", "        int aborting=0;\n        pthread_mutex_lock(&h->wait_mu);\n        if(aborting)w->abort=1;")],
}
def run(case):
    try:
        return subprocess.run([sys.executable, str(root / 'tests/test_k120_flock_resend.py'), case], capture_output=True, timeout=100).returncode
    except subprocess.TimeoutExpired:
        return 'timeout'
def build():
    subprocess.run(['make', '-j16', 'tests/faults/efsd'], cwd=root, check=True, capture_output=True)
bad = 0
try:
    build()
    r = {c: run(c) for c in CASES}
    print('clean:', r); bad += any(v != 0 for v in r.values())
    for name, edits in M.items():
        t = orig
        for a, b in edits:
            assert t.count(a) == 1, name
            t = t.replace(a, b)
        src.write_text(t); build()
        r = {c: run(c) for c in CASES}
        print('mutant', name, '->', r, 'KILLED' if any(v != 0 for v in r.values()) else 'SURVIVED')
        bad += all(v == 0 for v in r.values())
finally:
    src.write_text(orig); build()
sys.exit(1 if bad else 0)
