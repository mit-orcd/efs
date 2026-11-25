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
 ('scratch room ignores the parity reserve', 'src/client/bufpool.c', ' + EFS_CHUNK_SIZE + BUF_PARITY_RESERVE <= ', ' + EFS_CHUNK_SIZE <= ', 'wake'),
 ('copies take the parity headroom', 'src/client/bufpool.c', 'limit = limit > BUF_PARITY_RESERVE ? limit - BUF_PARITY_RESERVE : 0;', '(void)0;', 'reserve'),
 ('scratch flag never cleared by reset', 'src/client/bufpool.c', '        t_pressure_waiter->scratch = 0;\n', '', 'wake'),
 ('no retry for a lone writer', 'src/client/bufpool.c', 'w->changed = published || w->foreign || retry;', 'w->changed = published || w->foreign;', 'transient'),
 ('retry never limited', 'src/client/bufpool.c', 'int retry = !published && !w->foreign && !w->idle && scratch_room_locked();', 'int retry = !published && !w->foreign && scratch_room_locked();', 'failput'),
 ('unpublished pass retries at once', 'src/client/bufpool.c', 'w->changed = published || w->foreign || retry;', 'w->changed = 1;', 'failput'),
 ('published pass waits', 'src/client/bufpool.c', 'w->changed = published || w->foreign || retry;', 'w->changed = w->foreign;', 'partial'),
 ('own events counted as foreign', 'src/client/bufpool.c', '            if (w != t_pressure_waiter)\n                w->foreign = 1;', '            w->foreign = 1;', 'wake'),
 ('reserve not capped by the headroom', 'src/client/bufpool.c', 'return room < BUF_PARITY_RESERVE ? room : BUF_PARITY_RESERVE;', 'return BUF_PARITY_RESERVE;', 'small2'),
 ('a BUSY REPORT replaces the cut NOMEM', 'src/client/efs_fuse/append.c', '(rc == EFS_OK || rr != EFS_ERR_BUSY)', '1', 'reportbusy'),
 ('a REPORT error is dropped', 'src/client/efs_fuse/append.c', 'if (rr != EFS_OK && (rc == EFS_OK || rr != EFS_ERR_BUSY)) rc = rr;', '', 'reporterr'),
 ('malloc failure at the slab counts as a refusal', 'src/client/bufpool.c', '            malloc_failed = 1;\n            goto out;', '            goto out;', 'malloc'),
 ('malloc failure on the heap counts as a refusal', 'src/client/bufpool.c', '        else\n            malloc_failed = 1;', '', 'malloc'),
 ('another thread\'s refusal counts', 'src/client/bufpool.c', 'speculative_in != 1 && t_drain)', 'speculative_in != 1)', 'mask'),
 ('a prefetch refusal counts', 'src/client/bufpool.c', 'if (!p && !malloc_failed && speculative_in != 1 && t_drain)', 'if (!p && !malloc_failed && (speculative_in || 1) && t_drain)', 'wake'),
 ('the cut keeps trying instead of waiting', 'src/client/efs_fuse/write.c', '                efs_buf_pressure_scratch();\n                break;', '                efs_buf_pressure_scratch();\n                continue;', 'deadline'),
 ('scratch room wakes every waiter, asked or not', 'src/client/bufpool.c', '(w->scratch && scratch_room_locked())', '(scratch_room_locked())', 'wake'),
 ('a cut cohort is not reported', 'src/client/efs_fuse/append.c', 'if (rc == EFS_OK || rc == EFS_ERR_NOMEM) {', 'if (rc == EFS_OK) {', 'partial'),
 ('every NOMEM waits (a malloc failure too)', 'src/client/efs_fuse/write.c', 'efs_buf_alloc_refusals() != refused', '(refused || 1)', 'malloc'),
 ('no wait: the NOMEM maps to ENOMEM again', 'src/client/efs_fuse/write.c', 'efs_buf_alloc_refusals() != refused', '(refused && 0)', 'scenario'),
 ('budget refusals not counted', 'src/client/bufpool.c', '        g_alloc_refusals++;', '        (void)0;', 'scenario'),
 ('scratch never registered', 'src/client/efs_fuse/write.c', '                efs_buf_pressure_scratch();\n', '', 'late'),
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
        # A mutant that does not build or hangs is not a test verdict: only an assertion counts.
        killed = rc != 0 and "Assertion `" in (r.stderr.decode(errors='replace') if rc > 0 else '')
        print('%-52s %s (%s rc=%d) %s' % (name, 'KILLED' if killed else 'SURVIVED' if rc == 0 else 'NOT-A-KILL', mode, rc, why))
        bad += not killed
sys.exit(1 if bad else 0)
