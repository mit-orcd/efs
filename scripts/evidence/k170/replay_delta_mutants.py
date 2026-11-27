#!/usr/bin/env python3
"""K170 replay delta: single-line or single-condition changes, each against the one test that must
fail on an assertion. A build failure, a hang or any other error is not a kill. Run from the tree root:

  python3 scripts/evidence/k170/replay_delta_mutants.py
"""
import shutil, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
W = 'src/client/write.c'
B = 'src/client/bufpool.c'
A = 'src/client/efs_fuse/append.c'
ORDER = '''if (!f->error || (f->error == EFS_ERR_BUSY && rc != EFS_ERR_BUSY) ||
                (f->error == EFS_ERR_DRAIN_BUDGET && rc != EFS_ERR_DRAIN_BUDGET &&
                 rc != EFS_ERR_BUSY))'''
M = [  # name, file, old, new, test
 ('copy returns NOMEM', W, 'return alloc_rc;\n    }\n    memcpy(copy, e->data, len);\n    mutation = e->mutation;', 'return EFS_ERR_NOMEM + 0 * alloc_rc;\n    }\n    memcpy(copy, e->data, len);\n    mutation = e->mutation;', 'k170_replay_refusal'),
 ('merge base returns NOMEM', W, 'pthread_mutex_unlock(io);\n        return alloc_rc;\n    }\n    if (absent)', 'pthread_mutex_unlock(io);\n        return EFS_ERR_NOMEM + 0 * alloc_rc;\n    }\n    if (absent)', 'k170_replay_refusal'),
 ('no-body image returns NOMEM', W, '    if (!img)\n        return alloc_rc;', '    if (!img)\n        return EFS_ERR_NOMEM + 0 * alloc_rc;', 'k170_replay_refusal'),
 ('REPORT outside the scope', W, 'int outer_alloc = efs_buf_pressure_alloc_scope(1);\n    int rc = report_dirty_ino_complete', 'int outer_alloc = efs_buf_pressure_alloc_scope(0);\n    int rc = report_dirty_ino_complete', 'k170_replay_refusal'),
 ('thread ignores the scope', W, 'efs_buf_pressure_alloc_scope(f->pressure_alloc)', 'efs_buf_pressure_alloc_scope(efs_buf_pressure_alloc_active())', 'replay_fan_budget'),
 ('fan carries no scope', W, 'f.pressure_alloc = efs_buf_pressure_alloc_active();', 'f.pressure_alloc = 0 * efs_buf_pressure_alloc_active();', 'replay_fan_budget'),
 ('thread keeps the scope', W, 'efs_buf_pressure_alloc_scope(outer_alloc);\n    efs_client_rpc_set_deadline_ms(previous);', '(void)outer_alloc;\n    efs_client_rpc_set_deadline_ms(previous);', 'replay_fan_budget'),
 ('thread ignores the owner', W, 'efs_buf_pressure_behalf(f->owner)', 'efs_buf_pressure_behalf(NULL)', 'k170_replay_refusal'),
 ('fan carries no owner', W, 'f.owner = efs_buf_pressure_self();', 'f.owner = NULL;', 'k170_replay_refusal'),
 ('thread keeps the owner', W, '    efs_buf_pressure_behalf(outer);\n    efs_buf_pressure_alloc_scope', '    (void)outer;\n    efs_buf_pressure_alloc_scope', 'replay_fan_budget'),
 ('own frees counted foreign', B, 'w != t_pressure_waiter && w != t_pressure_owner', 'w != t_pressure_waiter', 'k170_replay_refusal'),
 ('first error wins', W, ORDER, 'if (!f->error)', 'replay_fan_budget'),
 ('last error wins', W, ORDER, 'if (rc)', 'replay_fan_budget'),
 ('REPORT cut replaces NOMEM', A, '(rr != EFS_ERR_BUSY && rr != EFS_ERR_DRAIN_BUDGET)', 'rr != EFS_ERR_BUSY', 'k170_replay_refusal'),
 ('the previous order: a returned BUSY replaces a cut, an earlier BUSY stays', W, ORDER,
  'if (!f->error || (f->error == EFS_ERR_DRAIN_BUDGET && rc != EFS_ERR_DRAIN_BUDGET))', 'replay_fan_budget'),
 ('returned BUSY overrides a cut', W, ''' &&
                 rc != EFS_ERR_BUSY))''', '))', 'replay_fan_budget'),
 ('an earlier BUSY hides a cut or error', W, '(f->error == EFS_ERR_BUSY && rc != EFS_ERR_BUSY) ||', '', 'replay_fan_budget'),
 ('deadline BUSY overrides a cut', W, 'if (!f->error) /* BUSY ranks lowest: see below */', 'if (!f->error || f->error == EFS_ERR_DRAIN_BUDGET)', 'replay_fan_budget'),
 ('deadline BUSY overrides a real error', W, 'if (!f->error) /* BUSY ranks lowest: see below */', 'if (1)', 'replay_fan_budget'),
 ('hop stale_repull_replay', W, 'error = replay_fan_run(rp, replayed);', 'error = replay_fan_run(rp, replayed);\n        if (error == -1000) error = EFS_ERR_NOMEM;', 'stale_recovery'),
 ('hop report_replay_snapshot', W, 'return stale_repull_replay(ds,only_ino,crecs,cseq,cn);', 'int h=stale_repull_replay(ds,only_ino,crecs,cseq,cn);return h==-1000?EFS_ERR_NOMEM:h;', 'report_resolved_retry'),
 ('hop send loop', W, '                    rc = replay_rc;\n                    break;', '                    rc = replay_rc == -1000 ? EFS_ERR_NOMEM : replay_rc;\n                    break;', 'k122_report_loop'),
 ('hop resolved replay', W, 'else rc=replay_rc;', 'else rc=replay_rc==-1000?EFS_ERR_NOMEM:replay_rc;', 'k122_report_loop'),
 ('hop resolved replay (block harness)', W, 'else rc=replay_rc;', 'else rc=replay_rc==-1000?EFS_ERR_NOMEM:replay_rc;', 'report_resolved_retry'),
 ('hop resolve: cut becomes transient', 'src/client/inode_rpc.c', 'return rc == EFS_ERR_NET || rc == EFS_ERR_BUSY ||', 'return rc == -1000 || rc == EFS_ERR_NET || rc == EFS_ERR_BUSY ||', 'w155_report_resolve'),
 ('hop report_dirty_ino_complete', W, '    if (rc == EFS_ERR_AGAIN)\n        rc = sync && wait_held ? EFS_ERR_BUSY : EFS_OK;', '    if (rc == -1000) rc = EFS_ERR_NOMEM;\n    if (rc == EFS_ERR_AGAIN)\n        rc = sync && wait_held ? EFS_ERR_BUSY : EFS_OK;', 'report_resolved_retry'),
 ('hop pressure wrapper', W, '    efs_buf_pressure_alloc_scope(outer_alloc);\n    return rc;\n}', '    efs_buf_pressure_alloc_scope(outer_alloc);\n    return rc == -1000 ? EFS_ERR_NOMEM : rc;\n}', 'report_resolved_retry'),
]


def run(tree, test):
    try:
        r = subprocess.run([sys.executable, str(tree / f'tests/test_{test}.py')], capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return -1, 'timeout'
    return r.returncode, r.stdout + r.stderr


bad = 0
with tempfile.TemporaryDirectory(prefix='efs-k170-replay-mut-') as d:
    tree = Path(d)
    for part in ('src', 'include', 'tests'):
        shutil.copytree(root / part, tree / part)
    for test in sorted({m[4] for m in M}):
        rc, out = run(tree, test)
        if rc:
            print('BASELINE FAILS', test, out[-600:])
            sys.exit(2)
        print('BASELINE PASS', test)
    for name, path, old, new, test in M:
        p = tree / path
        text = p.read_text()
        if text.count(old) != 1:
            print('NOMATCH', name)
            bad += 1
            continue
        p.write_text(text.replace(old, new))
        try:
            rc, out = run(tree, test)
        finally:
            p.write_text(text)
        killed = rc != 0 and 'Assertion' in out and ' error: ' not in out
        bad += not killed
        print('%-72s %s (%s rc=%d)' % (name, 'KILLED' if killed else 'SURVIVED' if rc == 0 else 'NOT-A-KILL', test, rc))
print('mutants', len(M), 'not killed', bad)
sys.exit(bool(bad))
