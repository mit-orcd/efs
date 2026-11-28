#!/usr/bin/env python3
"""K170 open paths: one-line changes to the room wait and its callers, each against the one mode of
tests/test_k170_open_flush.py that must fail on an assertion. A build failure is not a kill. Run
from the tree root:

  python3 scripts/evidence/k170/open_flush_mutants.py
"""
import os, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import csrc

text = csrc.module('efs_fuse')
M = [  # name, old, new, mode
 ('no need: every free re-runs', '            efs_buf_pressure_need(UINT64_MAX, 0);\n', '', 'noise'),
 ('never armed', '            efs_buf_pressure_scratch_arm();\n        }\n        uint64_t done', '        }\n        uint64_t done', 'unit:release'),
 ('no idle verdict', '        efs_buf_pressure_scratch(efs_dcache_puts_done() != done);\n        int wait_rc', '        int wait_rc', 'transient'),
 ('fence ignored', 'if (efs_client_session_fenced()) { rc = EFS_ERR_FENCED; break; }', '', 'fence'),
 ('no pressure scope', 'int outer = efs_buf_pressure_alloc_scope(1);\n    uint64_t started', 'int outer = efs_buf_pressure_alloc_scope(0);\n    uint64_t started', 'unit:release'),
 ('unit errno', 'return rc == EFS_ERR_AGAIN ? -EAGAIN : fuse_stat_errno(rc);\n    }\n}', 'return fuse_stat_errno(rc);\n    }\n}', 'unit:deadline'),
 ('burst errno', 'return rc == EFS_ERR_AGAIN ? -EAGAIN : fuse_stat_errno(rc);\n    }\n    off_t', 'return fuse_stat_errno(rc);\n    }\n    off_t', 'burst:deadline'),
 ('reserve errno', '(rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN || rc == EFS_OK)', '(rc == EFS_ERR_BUSY || rc == EFS_OK)', 'reserve:deadline'),
 ('sync does not wait', 'fuse_fsync_run(0, datasync, fi, 1)', 'fuse_fsync_run(0, datasync, fi, 0)', 'sync:release'),
 ('fsync waits too', 'return fuse_fsync_run(ino, isdatasync, fi, 0);', 'return fuse_fsync_run(ino, isdatasync, fi, 1);', 'fsync'),
 ('burst does not wait', 'int rc = efs_append_flush_report_write(ino);\n    efs_open_append_burst_published', 'int rc = efs_append_flush_report(NULL, ino);\n    efs_open_append_burst_published', 'burst:release'),
 ('late deadline stays BUSY', '        if (rc == EFS_ERR_BUSY && efs_client_rpc_past_deadline())\n            rc = EFS_ERR_AGAIN;\n', '', 'late'),
 ('waiter never removed', 'pthread_cleanup_pop(1);\n    return rc;\n}\n\n/* Background', 'pthread_cleanup_pop(0);\n    return rc;\n}\n\n/* Background', 'unit:release'),
]
bad = 0
with tempfile.TemporaryDirectory(prefix='efs-k170-open-mutants-') as d:
    p = Path(d) / 'efs_fuse.c'
    for name, old, new, mode in M:
        assert text.count(old) == 1, (name, text.count(old))
        p.write_text(text.replace(old, new))
        r = subprocess.run([sys.executable, str(root / 'tests/test_k170_open_flush.py')],
                           env=dict(os.environ, EFS_FUSE_SOURCE=str(p), K170_MODES=mode),
                           capture_output=True, text=True, timeout=200)
        # killed: the harness built, ran the mode, and the mode failed
        killed = r.returncode != 0 and 'K170 open flush FAIL' in r.stderr
        bad += not killed
        print('%-34s %s (%s)' % (name, 'KILLED' if killed else 'NOT KILLED', mode))
print('mutants %d not killed %d' % (len(M), bad))
raise SystemExit(bool(bad))
