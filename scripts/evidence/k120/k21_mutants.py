#!/usr/bin/env python3
"""K21 mutants of efs_fuse_flock_ino (src/client/efs_fuse/plock_init.c): each must make tests/test_k21_flock_admission.py
fail on a Linux build tree (libefs.a, tests/faults/efsd, tests/faults/flock-client built; EFS_FUSE_PREFIX in the environment if fuse3 needs it).
Usage: python3 scripts/evidence/k120/k21_mutants.py   (exit 0: clean passes, every mutant killed; the source is restored)"""
import os, subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = root / 'src/client/efs_fuse/plock_init.c'
orig = src.read_text()
prefix = os.environ.get('EFS_FUSE_PREFIX')
M = {
 'no wait for a refused admission': [("if(rc!=EFS_ERR_BUSY || !windowed || !efs_client_busy_retry_take())break;", "break;")],
 'no time to wait (the limit is already past)': [("uint64_t limit=stats_now_ms()+EFS_FLOCK_ADMISSION_MS;", "uint64_t limit=stats_now_ms();")],
 'every BUSY of a NB request is waited for, not only the window': [("if(rc!=EFS_ERR_BUSY || !windowed || !efs_client_busy_retry_take())break;", "if(rc!=EFS_ERR_BUSY || !windowed)break;")],
}
def build():
    cmd = ['make', '-j8'] + (['EFS_FUSE_PREFIX=' + prefix] if prefix else []) + ['tests/faults/flock-client']
    subprocess.run(cmd, cwd=root, check=True, capture_output=True)
def run():
    try:
        return subprocess.run([sys.executable, str(root / 'tests/test_k21_flock_admission.py')], capture_output=True, timeout=120).returncode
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
