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
 ('scratch room ignores the parity reserve', 'src/client/bufpool.c', ' + EFS_CHUNK_SIZE + parity_reserve_locked() <= ', ' + EFS_CHUNK_SIZE <= ', 'wake'),
 ('copies take the parity headroom', 'src/client/bufpool.c', 'limit = limit > reserve ? limit - reserve : 0;', '(void)reserve;', 'reserve'),
 ('scratch flag never cleared by reset', 'src/client/bufpool.c', '        t_pressure_waiter->scratch = 0;\n', '', 'wake'),
 ('no retry for a lone writer', 'src/client/bufpool.c', 'w->changed = published || w->foreign || retry;', 'w->changed = published || w->foreign;', 'transient'),
 ('retry never limited', 'src/client/bufpool.c', 'int retry = !published && !w->foreign && !w->idle && scratch_room_locked();', 'int retry = !published && !w->foreign && scratch_room_locked();', 'failput2'),
 ('unpublished pass retries at once', 'src/client/bufpool.c', 'w->changed = published || w->foreign || retry;', 'w->changed = 1;', 'failput2'),
 ('published pass waits', 'src/client/bufpool.c', 'w->changed = published || w->foreign || retry;', 'w->changed = w->foreign;', 'partial'),
 ('own events counted as foreign', 'src/client/bufpool.c', '            if (w != t_pressure_waiter && w != t_pressure_owner)\n                w->foreign = 1;', '            w->foreign = 1;', 'wake'),
 ('reserve not capped by the headroom', 'src/client/bufpool.c', 'return room < BUF_PARITY_RESERVE ? room : BUF_PARITY_RESERVE;', 'return (room || 1) ? BUF_PARITY_RESERVE : 0;', 'small2'),
 ('a BUSY REPORT replaces the cut NOMEM', 'src/client/efs_fuse/append.c', '(rc == EFS_OK || (rr != EFS_ERR_BUSY && rr != EFS_ERR_DRAIN_BUDGET))', '1', 'reportbusy'),
 ('a REPORT error is dropped', 'src/client/efs_fuse/append.c', 'if (rr != EFS_OK && (rc == EFS_OK || (rr != EFS_ERR_BUSY && rr != EFS_ERR_DRAIN_BUDGET))) rc = rr;', '(void)rr;', 'reporterr'),
 ('malloc failure at the slab counts as a refusal', 'src/client/bufpool.c', '            malloc_failed = 1;\n            goto out;', '            goto out;', 'malloc'),
 ('malloc failure on the heap counts as a refusal', 'src/client/bufpool.c', '        else\n            malloc_failed = 1;', '', 'malloc'),
 ('the cut keeps trying instead of waiting', 'src/client/efs_fuse/write.c', 'done);\n                break;', 'done);\n                continue;', 'deadline'),
 ('scratch room wakes every waiter, asked or not', 'src/client/bufpool.c', '(w->scratch && scratch_room_locked())', '(scratch_room_locked())', 'wake'),
 ('a cut cohort is not reported', 'src/client/efs_fuse/append.c', 'if (rc == EFS_OK || rc == EFS_ERR_NOMEM || rc == EFS_ERR_DRAIN_BUDGET) {', 'if (rc == EFS_OK) {', 'partial'),
 ('every NOMEM waits (a malloc failure too)', 'src/client/efs_fuse/write.c', 'if (rc == EFS_ERR_DRAIN_BUDGET)', 'if (rc == EFS_ERR_DRAIN_BUDGET || rc == EFS_ERR_NOMEM)', 'malloc'),
 ('no wait: the NOMEM maps to ENOMEM again', 'src/client/efs_fuse/write.c', 'if (rc == EFS_ERR_DRAIN_BUDGET)', 'if (0 && rc == EFS_ERR_DRAIN_BUDGET)', 'scenario'),
 ('scratch never registered', 'src/client/efs_fuse/write.c', '                efs_buf_pressure_scratch(efs_dcache_puts_done() != done);\n', '                (void)done;\n', 'failput2'),
 ('scratch pass never armed', 'src/client/efs_fuse/write.c', '            efs_buf_pressure_scratch_arm();\n', '', 'late'),
 ('foreign flag never cleared by reset', 'src/client/bufpool.c', '        t_pressure_waiter->foreign = 0;\n', '', 'wake'),
 ('a stripe unlock is not a foreign event', 'src/client/bufpool.c', 'w->changed = wake = w->foreign = 1;', 'w->changed = wake = 1;', 'wake'),
 ('a NOMEM hides a storage error', 'src/client/write.c', '(p->rc == EFS_ERR_DRAIN_BUDGET &&\n                               rc != EFS_OK && rc != EFS_ERR_DRAIN_BUDGET)', '0', 'precedence'),
 ('a later error replaces the first', 'src/client/write.c', 'if (p->rc == EFS_OK || (p->rc == EFS_ERR_DRAIN_BUDGET', 'if (rc != EFS_OK || (p->rc == EFS_ERR_DRAIN_BUDGET', 'precedence'),
 ('completed PUTs not counted', 'src/client/write.c', '__atomic_add_fetch(&g_puts_done, 1, __ATOMIC_RELAXED);', '(void)0;', 'wake'),
 ('a malloc failure counts as a refusal', 'src/client/bufpool.c', '!malloc_failed && t_pressure_alloc', '(malloc_failed || 1) && t_pressure_alloc', 'malloc'),
 ('ordinary allocations tagged as pressure', 'src/client/bufpool.c', '!malloc_failed && t_pressure_alloc', '!malloc_failed && (t_pressure_alloc || 1)', 'wake'),
 ('budget refusal loses its origin', 'src/client/bufpool.c', '!malloc_failed && t_pressure_alloc', '!malloc_failed && (t_pressure_alloc && 0)', 'scenario'),
 ('queued origin not captured', 'src/client/write.c', 'jobs[i].pressure_alloc = efs_buf_pressure_alloc_active();', 'jobs[i].pressure_alloc = 0;', 'pool'),
 ('queued origin not installed', 'src/client/write.c', 'efs_buf_pressure_alloc_scope(job->pressure_alloc)', 'efs_buf_pressure_alloc_scope(0)', 'pool'),
 ('worker origin not restored', 'src/client/write.c', 'efs_buf_pressure_alloc_scope(alloc_previous);', '(void)alloc_previous;', 'pool'),
 ('flush origin not restored', 'src/client/write.c', 'efs_buf_pressure_alloc_scope(previous);', '(void)previous;', 'pool'),
 ('cohort budget masks true failure', 'src/client/write.c', 'p->rc == EFS_OK || (p->rc == EFS_ERR_DRAIN_BUDGET &&\n                               rc != EFS_OK && rc != EFS_ERR_DRAIN_BUDGET)', 'p->rc == EFS_OK', 'pool'),
 ('copy failure loses origin', 'src/client/write.c', 'pthread_mutex_unlock(io);\n        return alloc_rc;', 'pthread_mutex_unlock(io);\n        return EFS_ERR_NOMEM;', 'fence'),
 ('merge-base failure loses origin', 'src/client/write.c', 'put_win_close(ino);\n            return alloc_rc;', 'put_win_close(ino);\n            return EFS_ERR_NOMEM;', 'fence'),
 ('parity failure loses origin', 'src/client/write.c', 'if (!parity)\n        return alloc_rc;', 'if (!parity)\n        return EFS_ERR_NOMEM;', 'fold'),
]
def run(d, mode):
    r = subprocess.run([sys.executable, str(Path(d) / 'tests' / ({'pool':'test_put_pool_budget.py','fence':'test_writer_fence_merge.py','fold':'test_fold_observation.py'}.get(mode,'test_k170_drain_scratch.py')))], capture_output=True,
                       timeout=120, env=dict(os.environ, K170_MODES=mode, K170_BUDGET_MS='200'))
    return r.returncode, (r.stdout+r.stderr).decode(errors='replace')
modes = sorted({m[4] for m in M})
with tempfile.TemporaryDirectory(prefix='efs-k170-mut-') as d:   # a mutant run means nothing unless the unmutated tree passes
    for part in ('src', 'include', 'tests'):
        shutil.copytree(root / part, Path(d) / part)
    for mode in modes:
        rc, err = run(d, mode)
        if rc:
            print('BASELINE FAILS in mode', mode, err.strip()[-300:]); sys.exit(2)
bad = 0
for name, f, old, new, mode in M:
    with tempfile.TemporaryDirectory(prefix='efs-k170-mut-') as d:
        for part in ('src', 'include', 'tests'):
            shutil.copytree(root / part, Path(d) / part)
        p = Path(d) / f; t = p.read_text()
        if old not in t:
            print('NOMATCH', name); bad += 1; continue
        p.write_text(t.replace(old, new, 1))
        err = ''
        try:
            rc, err = run(d, mode)
            why = (err.strip().splitlines() or [''])[-1][:80]
        except subprocess.TimeoutExpired:
            rc, why = -1, 'timeout'
        # A mutant that does not build or hangs is not a test verdict: only an assertion counts.
        killed = rc != 0 and 'Assertion' in err
        print('%-52s %s (%s rc=%d) %s' % (name, 'KILLED' if killed else 'SURVIVED' if rc == 0 else 'NOT-A-KILL', mode, rc, why))
        bad += not killed
sys.exit(1 if bad else 0)
