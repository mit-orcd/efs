#!/usr/bin/env python3
"""K150 mutants: one source mutation at a time on a scratch copy of the tree (argv[1], already built with
`make`), rebuild the apply-level tests, and require that at least one of them fails. Prints one line per
mutant; exit 1 if any mutant survives. Run on a gate host: scripts/evidence/k150/mutants.py /tmp/tree"""
import subprocess, sys, shutil, os
tree = sys.argv[1]
TESTS = ['tests/test_session', 'tests/test_txn', 'tests/test_session_fence_guard']
M = [
 ('probe ignores the floor', 'src/meta/meta_apply/init.c', 'if(id->seq<=(wait?fw:fo)) {', 'if(0&&id->seq<=(wait?fw:fo)) {'),
 ('opid_item records a covered seq', 'src/meta/meta_apply/init.c', 'if(q->id.seq<=fo)return 0;', ''),
 ('REDUCE resolve writes a covered put', 'src/meta/txn.c', '        if (frc > 0)', '        if (0 && frc > 0)'),
 ('lease edge replay ignores the shard floor', 'src/meta/session.c', 'if(q->id.seq<=window.floor || q->id.seq<=shard_floor)return EFS_ERR_STALE;', 'if(q->id.seq<=window.floor)return EFS_ERR_STALE;', 0),
 ('collect deletes a window holding a reply above the ack', 'src/meta/session.c', 'if (w.ncache || w.bitmap)', 'if (0)'),
 ('collect lowers the floor', 'src/meta/session.c', '        if (f > fop)\n            fop = f;', '        fop = f;'),
 ('collect ignores the epoch', 'src/meta/session.c', 'if (loc.established != epoch || epoch < loc.reject_below)', 'if (0)'),
 ('row of another length is read as floor 0', 'src/meta/session.c', 'if (vlen != EFS_SESS_LOCAL_VAL)', 'if (vlen < 8)'),
]
bad = 0
# Equivalent, not claimed: lock_complete's own floor branch is unreachable, lock_receipt_probe answers STALE for
# a covered seq first in the same apply (src/meta/lock.c).
for name, f, a, b, *cnt in M:
    p = os.path.join(tree, f)
    src = open(p).read()
    if a not in src:
        print('MUTANT SOURCE MISSING', name); bad += 1; continue
    open(p, 'w').write(src.replace(a, b) if cnt == [0] else src.replace(a, b, 1))
    try:
        rc = subprocess.run(['make', '-j16'] + TESTS, cwd=tree, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        killed = rc != 0
        for t in TESTS:
            if not killed and subprocess.run(['./' + t], cwd=tree, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300).returncode:
                killed = True
        print(('killed  ' if killed else 'SURVIVED'), name)
        bad += 0 if killed else 1
    finally:
        open(p, 'w').write(src)
subprocess.run(['make', '-j16'] + TESTS, cwd=tree, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
sys.exit(1 if bad else 0)
