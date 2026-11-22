#!/usr/bin/env python3
"""K153 mutants: each one-line edit of the pressure wake must fail a named test.
usage: python3 scripts/evidence/k153/pressure_mutants.py   (from the repository root)
Copies src/ include/ tests/ to a temp tree, applies one mutation, runs the test,
and requires a non-zero exit (a lost wake ends at the test's deadline)."""
import shutil, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
M = [  # (name, file, old, new, test)
 ('drop reset (spin)', 'src/client/efs_fuse/write.c', '        efs_buf_pressure_reset();\n', '', 'test_pressure_signals.py'),
 ('drop fence check', 'src/client/efs_fuse/write.c', '        if (efs_client_session_fenced()) return -EIO;\n', '', 'test_pressure_signals.py'),
 ('drop read unpin progress', 'src/client/read.c', 'if (e->pins > 0 && --e->pins == 0)\n        efs_buf_pressure_progress();', 'if (e->pins > 0) --e->pins;', 'test_pressure_signals.py'),
 ('drop dcache pin progress', 'src/client/write.c', '    /* Bodyless committed entries can now release their metadata charge. */\n    efs_buf_pressure_progress();\n', '', 'test_pressure_signals.py'),
 ('drop commit signal', 'src/client/write.c', '    if (hit)\n        efs_buf_pressure_progress_metadata();\n    return hit;', '    return hit;', 'test_pressure_signals.py'),
 ('drop fence signal', 'src/client/inode_rpc.c', "    efs_buf_pressure_progress(); /* writers waiting on pressure re-check the fence */\n", '', 'test_pressure_signals.py'),
 ('wake without room filter', 'src/client/bufpool.c', '(!w->need_set || room_for_locked(w->bytes, w->metadata))', '1', 'test_pressure_signals.py'),
 ('count not raised before arming', 'src/client/bufpool.c', '    __atomic_fetch_add(&g_pressure_nwaiters, 1, __ATOMIC_SEQ_CST);\n', '', 'test_pressure_signals.py'),
 ('drop broadcast', 'src/client/bufpool.c', 'if (wake && !g_pressure_error)\n        pthread_cond_broadcast(&g_pressure_cv);\n}\nvoid efs_buf_pressure_begin', '(void)wake;\n}\nvoid efs_buf_pressure_begin', 'test_pressure_notifications.py'),
 ('unreserve notifies before the decrement', 'src/client/bufpool.c', '        g_reserved -= t_credit_owner->body;\n        t_credit_owner->body = 0;\n        g_meta_reserved -= t_credit_owner->metadata;\n        t_credit_owner->metadata = 0;\n        if (held) pressure_changed_locked(0);', '        if (held) pressure_changed_locked(0);\n        g_reserved -= t_credit_owner->body;\n        t_credit_owner->body = 0;\n        g_meta_reserved -= t_credit_owner->metadata;\n        t_credit_owner->metadata = 0;', 'test_pressure_signals.py'),
 ('drop loop-top trims', 'src/client/efs_fuse/write.c', '        efs_rdcache_trim();\n        efs_dcache_trim_metadata();\n        if (!early_drain) {', '        if (!early_drain) {', 'test_pressure_signals.py'),
 ('commit signal wakes every waiter', 'src/client/bufpool.c', '(!w->need_set || !room_for_locked(0, w->metadata))', '(1)', 'test_pressure_signals.py'),
 ('drop both seq_cst fences', 'src/client/bufpool.c', '    __atomic_thread_fence(__ATOMIC_SEQ_CST);\n    return __atomic_load_n', '    return __atomic_load_n', 'test_pressure_signals.py'),
]
bad = 0
for name, f, old, new, test in M:
    with tempfile.TemporaryDirectory(prefix='efs-k153-mut-') as d:
        for part in ('src', 'include', 'tests'):
            shutil.copytree(root / part, Path(d) / part)
        p = Path(d) / f; t = p.read_text()
        if old not in t:
            print('NOMATCH', name); bad += 1; continue
        p.write_text(t.replace(old, new, 1))
        r = subprocess.run([sys.executable, str(Path(d) / 'tests' / test)], capture_output=True, timeout=300)
        why = (r.stderr.decode(errors='replace').strip().splitlines() or [''])[-1][:70]
        print('%-42s %s (%s rc=%d) %s' % (name, 'KILLED' if r.returncode else 'SURVIVED', test, r.returncode, why))
        bad += r.returncode == 0
sys.exit(1 if bad else 0)
