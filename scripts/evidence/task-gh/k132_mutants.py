#!/usr/bin/env python3
"""K132 mutants: each applied alone to a copy of the built branch tree; exit codes of the tests that must catch it.

usage: k132_mutants.py TREE WORKDIR OUTFILE      (on the test host; TMPDIR set by the caller)
columns: atomic = ./tests/test_append_transaction (atomic_owner_guard), owner = tests/test_append_owner_guard.py
"""
import shutil, subprocess, sys
from pathlib import Path
tree, work, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
AP = 'src/meta/append_plan.c'; RH = 'src/server/raft_host.c'
MUT = {
 # the guard exemption applies to every image, not only the unchanged session row
 'atomic-exempts-every-image': (AP, 'int guarded=owner && rc==EFS_ERR_BUSY;', 'int guarded=rc==EFS_ERR_BUSY;'),
 # the version is bumped although a guard stands
 'atomic-bumps-under-guard': (AP, '    if(guarded)return EFS_OK; /* unchanged', '    if(0)return EFS_OK; /* unchanged'),
 # an exclusive intent on the row no longer refuses the entry
 'atomic-ignores-exclusive': (AP, '    int rc=efs_txn_key_busy(c->kv,im->key,im->klen);\n    if(rc!=EFS_OK)return rc;\n    rc=efs_txn_key_guarded(c->kv,im->key,im->klen);\n    int guarded',
                                  '    int rc=owner?EFS_OK:efs_txn_key_busy(c->kv,im->key,im->klen);\n    if(rc!=EFS_OK)return rc;\n    rc=efs_txn_key_guarded(c->kv,im->key,im->klen);\n    int guarded'),
 # the exemption is gone (today's behaviour): the new unit case must fail
 'atomic-exemption-removed': (AP, 'int guarded=owner && rc==EFS_ERR_BUSY;', 'int guarded=0;'),
 # review R1: the exact-bytes part of the predicate dropped (equivalent: the image is the row)
 'R1-owner-without-memcmp': (AP, '''        im->expected_len!=EFS_TXN_ABSENT && im->expected_len==im->new_len &&
        !memcmp(im->expected,im->value,im->new_len);''', '''        im->expected_len!=EFS_TXN_ABSENT && im->expected_len==im->new_len;'''),
 # review R4: a standing guard hides an exclusive intent on the row
 'R4-guard-hides-exclusive': (AP, '    int rc=efs_txn_key_busy(c->kv,im->key,im->klen);\n    if(rc!=EFS_OK)return rc;',
                                  '    int rc=efs_txn_key_busy(c->kv,im->key,im->klen);\n    if(rc!=EFS_OK && !(owner && efs_txn_key_guarded(c->kv,im->key,im->klen)==EFS_ERR_BUSY))return rc;'),
 # utimens owner image back to exclusive
 'mtime-exclusive': (RH, '    if (host_owner_row_unchanged(image->key', '    if (0 && host_owner_row_unchanged(image->key'),
 # a changing session row routed as a guard
 'owner-changed-as-guard': (RH, 'en && en != EFS_TXN_ABSENT && en == vn && !memcmp(expected, value, vn);', 'en && en != EFS_TXN_ABSENT && en == vn;'),
}
for name, (f, a, b) in MUT.items():
    d = work / name
    if d.exists(): shutil.rmtree(d)
    subprocess.run(['cp', '-a', str(tree), str(d)], check=True)
    p = d / f; s = p.read_text(); assert a in s, (name, f); p.write_text(s.replace(a, b, 1))
    r = subprocess.run('make -j8 tests/test_append_transaction >build.log 2>&1', shell=True, cwd=d)
    atomic = 'build' if r.returncode else subprocess.run('./tests/test_append_transaction >atomic.out 2>&1', shell=True, cwd=d, timeout=900).returncode
    owner = subprocess.run('python3 tests/test_append_owner_guard.py >owner.out 2>&1', shell=True, cwd=d, timeout=60).returncode
    line = f'{name} atomic={atomic} owner={owner}'
    print(line, flush=True); open(out, 'a').write(line + '\n')
