#!/usr/bin/env python3
"""K171 step 3: a throwaway patch that shows the step 3 unit cases can pass. It is NOT the production change.

    mkdir <copy> && git archive <commit with the red cases> src include tests | tar -x -C <copy>
    python3 scripts/evidence/k171/step3_cases_can_pass.py <copy> totals
    python3 scripts/evidence/k171/step3_cases_can_pass.py <copy> rest
    (cd <copy> && python3 tests/test_write_budget.py)   # and the others named on the K171 page, section 47

`totals` removes only the 30 s totals (test_write_budget.py then fails on the errno); `rest` adds the errno
conversion, the proposed REPORT rule and an end of the append reservation loop. Edits <copy> in place; refuses a
tree whose lines moved, and a git work tree.
"""
import pathlib
import sys

root, stage = pathlib.Path(sys.argv[1]), sys.argv[2]
assert stage in ('totals', 'rest'), stage
assert not (root / '.git').exists(), 'give a throwaway copy, not a work tree'


def sub(f, old, new, count=1):
    p = root / f
    s = p.read_text()
    assert s.count(old) == count, (f, old, s.count(old))
    p.write_text(s.replace(old, new))


W, A, C = 'src/client/efs_fuse/write.c', 'src/client/efs_fuse/append.c', 'src/client/write.c'
if stage == 'totals':
    total = ('    uint64_t deadline = stats_now_ms() + 30000;\n'
             '    if (previous && previous < deadline)\n        deadline = previous;\n')
    sub(W, total, '    uint64_t deadline = previous;\n', 2)
    sub(A, total, '    uint64_t deadline = previous;\n', 2)
else:
    done = '    rc = efs_fuse_sync_write_result(rc, fi);\n'
    sub(W, done, done + '    if (rc == -EAGAIN && !(fi && (fi->flags & O_NONBLOCK)))\n        rc = -EIO;\n', 2)
    loop = '    for (int attempt = 0; ; attempt++) {\n        if (sync) {'
    sub(C, loop, '    int long_round = 0;\n    uint64_t spared = 0;\n' + loop)
    end = '            if ((applied ? own_wait_expired(applied)\n'
    sub(C, end, '            if (applied && long_round && spared != applied->seen_ms + 1 && own_wait_expired(applied)) {\n'
                '                spared = applied->seen_ms + 1; long_round = 0;\n'
                '            } else\n' + end)
    took = '                t_replay_ms += report_mono_ms() - t0;\n            }\n            report_snapshot_lock'
    sub(C, took, '                long_round = report_mono_ms() - t0 >= EFS_WAIT_B_MS;\n' + took)
    rounds = '        for (int attempt = 0; attempt < 400; attempt++) {\n'
    sub(A, rounds, '        uint64_t moved = stats_now_ms();\n' + rounds +
        '            if (!efs_client_rpc_deadline_ms() && stats_now_ms() - moved >= EFS_WAIT_B_MS)'
        ' { rc = EFS_ERR_BUSY; break; }\n')
    turn = 'if (slot == -1) { attempt--; continue; }'
    sub(A, turn, 'if (slot == -1) { moved = stats_now_ms(); attempt--; continue; }',
        (root / A).read_text().count(turn))
