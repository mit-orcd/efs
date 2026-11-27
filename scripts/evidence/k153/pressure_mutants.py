#!/usr/bin/env python3
"""K153 mutants: each one-line edit of the pressure wake must fail a named test.
usage: python3 scripts/evidence/k153/pressure_mutants.py   (from the repository root)
Copies src/ include/ tests/ to a temp tree, applies one mutation, runs the test,
and requires a non-zero exit (a lost wake ends at the test's deadline)."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
M = [  # (name, file, old, new, test)
 ('drop reset (spin)', 'src/client/efs_fuse/write.c', '        efs_buf_pressure_reset();\n', '', 'test_pressure_signals.py'),
 ('drop fence check', 'src/client/efs_fuse/write.c', '        if (efs_client_session_fenced()) return -EIO;\n', '', 'test_pressure_signals.py'),
 ('drop read unpin progress', 'src/client/read.c', 'if (e->pins > 0 && --e->pins == 0)\n        efs_buf_pressure_progress();', 'if (e->pins > 0) --e->pins;', 'test_pressure_signals.py'),
 ('drop dcache pin progress', 'src/client/write.c', '    /* Bodyless committed entries can now release their metadata charge. */\n    efs_buf_pressure_progress();\n', '', 'test_pressure_signals.py'),
 ('drop commit signal', 'src/client/write.c', '    if (hit)\n        efs_buf_pressure_progress();\n    return hit;', '    return hit;', 'test_pressure_signals.py'),
 ('drop fence signal', 'src/client/inode_rpc.c', "    efs_buf_pressure_progress(); /* writers waiting on pressure re-check the fence */\n", '', 'test_pressure_signals.py'),
 ('wake without room filter', 'src/client/bufpool.c', '(!w->need_set || room_for_locked(w->bytes, w->metadata) ||', '(1 ||', 'test_pressure_signals.py'),
 ('count not raised before arming', 'src/client/bufpool.c', '    __atomic_fetch_add(&g_pressure_nwaiters, 1, __ATOMIC_SEQ_CST);\n', '', 'test_pressure_signals.py'),
 ('drop broadcast', 'src/client/bufpool.c', 'if (wake && !g_pressure_error)\n        pthread_cond_broadcast(&g_pressure_cv);\n}\nvoid efs_buf_pressure_begin', '(void)wake;\n}\nvoid efs_buf_pressure_begin', 'test_pressure_notifications.py'),
 ('unreserve notifies before the decrement', 'src/client/bufpool.c', '        g_reserved -= t_credit_owner->body;\n        t_credit_owner->body = 0;\n        g_meta_reserved -= t_credit_owner->metadata;\n        t_credit_owner->metadata = 0;\n        if (held) pressure_changed_locked(0);', '        if (held) pressure_changed_locked(0);\n        g_reserved -= t_credit_owner->body;\n        t_credit_owner->body = 0;\n        g_meta_reserved -= t_credit_owner->metadata;\n        t_credit_owner->metadata = 0;', 'test_pressure_signals.py'),
 ('drop loop-top trims', 'src/client/efs_fuse/write.c', '        efs_rdcache_trim();\n        efs_dcache_trim_metadata();\n        int reserve_skipped = early_drain;', '        int reserve_skipped = early_drain;', 'test_pressure_signals.py'),
 ('drop first_held clear after a drain', 'src/client/efs_fuse/write.c', '            first_held = 0; /* progress: a later return to it is not a full cycle */\n', '', 'test_pressure_contention.py'),
 ('drop pre-wait reserve in an early-drain pass', 'src/client/efs_fuse/write.c', '        if (reserve_skipped) {', '        if (0 && reserve_skipped) {', 'test_pressure_contention.py'),
 ('drop signaler fence (pressure_waiters)', 'src/client/bufpool.c', '    __atomic_thread_fence(__ATOMIC_SEQ_CST);\n    return __atomic_load_n', '    return __atomic_load_n', 'test_pressure_signals.py', 'kill-x86'),
 ('drop waiter fence (begin)', 'src/client/bufpool.c', '    __atomic_fetch_add(&g_pressure_nwaiters, 1, __ATOMIC_SEQ_CST);\n    __atomic_thread_fence(__ATOMIC_SEQ_CST);\n', '    __atomic_fetch_add(&g_pressure_nwaiters, 1, __ATOMIC_SEQ_CST);\n', 'test_pressure_signals.py', 'survive-x86'),
]
bad = 0
import platform
x86 = platform.machine() in ('x86_64', 'AMD64')
for name, f, old, new, test, *ex in M:
    ex = ex[0] if ex else 'kill'
    with tempfile.TemporaryDirectory(prefix='efs-k153-mut-') as d:
        for part in ('src', 'include', 'tests'):
            shutil.copytree(root / part, Path(d) / part)
        p = Path(d) / f; t = p.read_text()
        if old not in t:
            print('NOMATCH', name); bad += 1; continue
        p.write_text(t.replace(old, new, 1))
        r = subprocess.run([sys.executable, str(Path(d) / 'tests' / test)], capture_output=True, timeout=300,
                           env=dict(os.environ, PRESSURE_RACE_ROUNDS='4000000'))  # the heavy race runs here, not in the gate
        why = (r.stderr.decode(errors='replace').strip().splitlines() or [''])[-1][:70]
        verdict = 'KILLED' if r.returncode else 'SURVIVED'
        print('%-42s %s (%s rc=%d) %s' % (name, verdict, test, r.returncode, why))
        # kill-x86: only an x86-64 host can reorder the store; survive-x86: the fence is redundant there
        # (lock xadd orders it) and needed on ARM64/POWER, where this test cannot run it.
        want_killed = ex == 'kill' or (ex == 'kill-x86' and x86)
        if ex == 'survive-x86': continue
        if ex == 'kill-x86' and not x86: continue
        bad += (r.returncode == 0) == want_killed
sys.exit(1 if bad else 0)
