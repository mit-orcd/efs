#!/usr/bin/env python3
"""K170 mutants: each edit of the drain-scratch fix must fail tests/test_k170_drain_scratch.py.
usage: python3 scripts/evidence/k170/drain_scratch_mutants.py   (from the repository root, on a Linux host)
Copies src/ include/ tests/ to a temp tree, applies one mutation, runs the test with one mode,
and requires a non-zero exit. Prints KILLED or SURVIVED per mutant; exits 1 if one survives."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
M = [  # (name, file, old, new, mode)
 ('scratch wake clause dropped', 'src/client/bufpool.c', ' ||\n                          (w->scratch && scratch_room_locked())', '', 'wake'),
 ('registration ignores room that exists', 'src/client/bufpool.c', '        if (scratch_room_locked())\n            t_pressure_waiter->changed = 1;\n', '', 'wake'),
 ('scratch room wakes every waiter, asked or not', 'src/client/bufpool.c', '(w->scratch && scratch_room_locked())', '(scratch_room_locked())', 'wake'),
 ('a cut cohort is not reported', 'src/client/efs_fuse/append.c', 'if (rc == EFS_OK || rc == EFS_ERR_NOMEM) {', 'if (rc == EFS_OK) {', 'partial'),
 ('every NOMEM waits (a malloc failure too)', 'src/client/efs_fuse/write.c', 'efs_buf_alloc_refusals() != refused', '1', 'malloc'),
 ('no wait: the NOMEM maps to ENOMEM again', 'src/client/efs_fuse/write.c', 'efs_buf_alloc_refusals() != refused', '0', 'scenario'),
 ('budget refusals not counted', 'src/client/bufpool.c', '        g_alloc_refusals++;', '        (void)0;', 'scenario'),
 ('scratch never registered', 'src/client/efs_fuse/write.c', '                efs_buf_pressure_scratch();\n', '', 'partial'),
]
bad = 0
for name, f, old, new, mode in M:
    with tempfile.TemporaryDirectory(prefix='efs-k170-mut-') as d:
        for part in ('src', 'include', 'tests'):
            shutil.copytree(root / part, Path(d) / part)
        p = Path(d) / f; t = p.read_text()
        if old not in t:
            print('NOMATCH', name); bad += 1; continue
        p.write_text(t.replace(old, new, 1))
        try:
            r = subprocess.run([sys.executable, str(Path(d) / 'tests' / 'test_k170_drain_scratch.py')], capture_output=True,
                               timeout=120, env=dict(os.environ, K170_MODES=mode))
            rc = r.returncode
            why = (r.stderr.decode(errors='replace').strip().splitlines() or [''])[-1][:80]
        except subprocess.TimeoutExpired:
            rc, why = -1, 'timeout'
        print('%-52s %s (%s rc=%d) %s' % (name, 'KILLED' if rc else 'SURVIVED', mode, rc, why))
        bad += rc == 0
sys.exit(1 if bad else 0)
