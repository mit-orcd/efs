#!/usr/bin/env python3
"""K129 dead-appender mutants: python3 scripts/evidence/k129/mutants.py TREE OUTDIR

Each mutant is applied alone to TREE (a built EFS source tree with
EFS_FUSE_PREFIX set if the host needs it), `make tests/faults/efsd efs-fuse` is
rebuilt, tests/test_k129_dead_appender.py must FAIL with the message named here,
and the tree is restored. Logs go to OUTDIR; the exit code is 0 only when every
mutant was killed by its own check (a mutant failing elsewhere does not count)
and the unmutated tree passes at the end. EXPECTED SURVIVORS (kind 'survive')
are fence-side mutants the test cannot see: B's offset is max(phys,
cur.watermark) (src/meta/meta_apply/append.c:826) and a retired range reads as
zeros however it is retired, so the byte and size read-back is the same; a
survivor that is killed is reported and fails the run (update the page then).
The rewound watermark survives too (the reviewer expected it killed): the fence
retires every row, the last resolve deletes the cursor, and B's offset comes from
phys. Page: docs/status/2026-11/k129-dead-appender-20261120.md.
"""
import subprocess, sys
from pathlib import Path

tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
RET = ('    if(rc==EFS_OK)rc=efs_meta_collect_append_completion(&capture,ino,offset,\n'
       '                                      EFS_META_APPEND_FENCED_HOLE,finish_batch,&c);\n'
       '    if(rc==EFS_OK && c.mutations)rc=finish_refusal(&c,finish_execute(&c,t,ops,ctx),wait);\n'
       '    finish_free(&c);return rc;\n}\n\n/* Eight deletes')
AP, MA = 'src/meta/append_plan.c', 'src/meta/meta_apply/append.c'
BASE = '    if (hole)\n        row.base_size = max_u64(row.base_size, rsv.off + rsv.len);\n'
# (name, kind, file, old, new, regex the failing test output must match[, shell command of a fast
# unit test that compiles itself: run instead of the end-to-end test, no daemon rebuild])
UB = 'python3 tests/test_append_reserve_budget.py'
UC = 'make tests/test_append_cleanup >/dev/null 2>&1 && ./tests/test_append_cleanup'
CA = 'src/client/efs_fuse/append.c'
MUTANTS = [
    ('foreign-ignored', 'kill', MA, '    return scan.foreign;', '    return 0;',
     r'AssertionError: B appended behind a dead appender with no fence'),
    ('fence-no-retire', 'kill', AP, RET, RET.replace('    if(rc==EFS_OK)rc=', '    if(0)rc=', 1),
     r"AssertionError: \('fence'"),
    ('no-cause-line', 'kill', 'src/client/efs_fuse/append.c', '    if (foreign && (rc != EFS_OK || ns < len) && !efs_client_session_fenced()) {',
     '    if (0) {', r'AssertionError: cause line missing'),
    ('holder-uuid-zeroed', 'kill', MA, '            memcpy(x->uuid,r.uuid,EFS_OPID_UUID_LEN);x->epoch=r.epoch;',
     '            memset(x->uuid,0,EFS_OPID_UUID_LEN);x->epoch=r.epoch;', r'AssertionError: cause line missing or without the holder'),
    ('holder-first-off-shifted', 'kill', MA, 'x->rows=1;x->first_off=r.off;', 'x->rows=1;x->first_off=r.off+8;',
     r"AssertionError: \('first_off'"),
    ('cause-flag-sticky', 'kill', CA, "            foreign = 0; /* K129: only the last refusal counts: an ordinary BUSY after a FOREIGN_OPEN means the owner published */\n", '', r'ssertion', UB),
    ('holder-counts-self', 'kill', CA, "                if (!memcmp(holder.h[i].uuid, q.id.client_uuid, EFS_OPID_UUID_LEN)) continue; /* the caller itself */\n", '', r'ssertion', UB),
    ('holder-h0-last', 'kill', CA, '                if (!h0) h0 = &holder.h[i];', '                h0 = &holder.h[i];', r'ssertion', UB),
    ('holder-query-under-lock', 'kill', CA, '        if (held) { efs_buf_pressure_unlock(append_mu(ino)); held = 0; }\n        struct efs_msg_append_holders_reply holder;',
     '        struct efs_msg_append_holders_reply holder;', r'ssertion', UB),
    ('holder-deadline-not-restored', 'kill', CA, 'efs_client_rpc_append_holders(g_client.export_id, ino, out);\n    efs_client_rpc_set_deadline_ms(saved);',
     'efs_client_rpc_append_holders(g_client.export_id, ino, out);\n    (void)saved;', r'ssertion', UB),
    ('holder-epoch-ignored', 'kill', MA, ' || p->h[i].epoch!=r.epoch))i++;', '))i++;', r'ssertion', UC),
    ('watermark-rewound', 'survive', MA, BASE, BASE + '    if (hole) cur.watermark = rsv.off;\n', ''),
    ('retire-as-completed', 'survive', AP, RET, RET.replace('FENCED_HOLE', 'COMPLETED', 1), ''),
    ('hole-zero', 'survive', MA, '    hole = (outcome != EFS_META_APPEND_COMPLETED);', '    hole = 0;', ''),
    ('base-size-not-extended', 'survive', MA, BASE, BASE.replace('if (hole)', 'if (0)', 1), ''),
    ('frontier-halved', 'survive', MA, '                    cur.frontier = scan.r[i].off + scan.r[i].len;',
     '                    cur.frontier = scan.r[i].off + scan.r[i].len / 2;', ''),
]


def sh(*a, log):
    with open(log, 'w') as f:
        return subprocess.run(a, cwd=tree, stdout=f, stderr=subprocess.STDOUT).returncode


import re
bad = 0
for name, kind, rel, old, new, msg, *unit in MUTANTS:
    p = tree / rel
    orig = p.read_text()
    assert orig.count(old) == 1, (name, 'pattern not unique')
    try:
        p.write_text(orig.replace(old, new))
        if unit:
            rc = sh('sh', '-c', unit[0], log=out / f'{name}.log')
        else:
            assert sh('make', '-j16', 'tests/faults/efsd', 'efs-fuse', log=out / f'{name}-build.log') == 0, name
            rc = sh('timeout', '300', 'python3', 'tests/test_k129_dead_appender.py', log=out / f'{name}.log')
    finally:
        p.write_text(orig)
    tail = (out / f'{name}.log').read_text()[-3000:]
    ok = (rc != 0 and re.search(msg, tail) is not None) if kind == 'kill' else rc == 0
    print(f'{name} [{kind}]: test rc={rc} {"as expected" if ok else "UNEXPECTED"}', flush=True)
    bad += not ok
assert sh('make', '-j16', 'tests/faults/efsd', 'efs-fuse', log=out / 'restore-build.log') == 0
rc = sh('timeout', '300', 'python3', 'tests/test_k129_dead_appender.py', log=out / 'restored.log')
print(f'unmutated: test rc={rc}')
sys.exit(1 if bad or rc else 0)
