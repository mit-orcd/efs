#!/usr/bin/env python3
"""K129 round 3 mutants: each applied alone to a copy of the built branch tree; prints which tests fail.

usage: k129_mutants_r3.py TREE WORKDIR OUTFILE      (on the test host; TMPDIR set by the caller)
Per mutant: exit codes of ./tests/test_txn (unit, exact-value guard) and tests/test_append_owner_guard.py (routing).
"""
import shutil, subprocess, sys
from pathlib import Path

tree, work, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
MUT = {
    # the owner image goes back to an exclusive exact-value intent
    'owner-image-exclusive': ('src/server/raft_host.c',
        'if(im->klen>2 && im->key[2]==EFS_KV_KIND_SESS_LOCAL && im->op==EFS_TXN_PUT &&',
        'if(0 && im->klen>2 && im->key[2]==EFS_KV_KIND_SESS_LOCAL && im->op==EFS_TXN_PUT &&'),
    # every PUT of a session row is a guard, also a real update
    'update-routed-as-guard': ('src/server/raft_host.c',
        'im->expected_len==im->new_len && !memcmp(im->expected,im->value,im->new_len)) {',
        'im->expected_len==im->new_len) {'),
    # the guard accepts a row that differs from the expected bytes
    'guard-ignores-value': ('src/meta/txn.c',
        '    if (rc == EFS_ERR_NOT_FOUND || (rc == EFS_OK && (bl != en || memcmp(buf, expected, en))))\n        return EFS_ERR_STALE;',
        '    if (rc == EFS_ERR_NOT_FOUND)\n        return EFS_ERR_STALE;'),
    # the guard ignores another transaction's exclusive intent
    'guard-ignores-intent': ('src/meta/txn.c',
        '        if (!same_txid(have.bytes, t))\n            return EFS_ERR_BUSY;\n    } else if (rc != EFS_ERR_NOT_FOUND) {\n        return rc;\n    }\n    rc = reduces_pending(kv, key, klen, t);\n    if (rc != EFS_OK)\n        return rc;\n    bl = VAL_MAX;',
        '    } else if (rc != EFS_ERR_NOT_FOUND) {\n        return rc;\n    }\n    rc = reduces_pending(kv, key, klen, t);\n    if (rc != EFS_OK)\n        return rc;\n    bl = VAL_MAX;'),
    # the guard record is not written: a fence would not wait for the holders
    'guard-not-recorded': ('src/meta/txn.c',
        '    be64(packed + 16 + pn, ver);\n    return efs_kv_put(kv, gk, gl, packed, (uint32_t)(16 + pn + 8));\n}\n\nint efs_txn_prepare_guard(',
        '    be64(packed + 16 + pn, ver);\n    return EFS_OK;\n}\n\nint efs_txn_prepare_guard('),
    # the session fence no longer waits for guard holders
    'fence-ignores-guards': ('src/meta/session.c',
        '    if(rc==EFS_OK)rc=efs_txn_key_guarded(kv,key,klen);\n',
        '    if(0)rc=efs_txn_key_guarded(kv,key,klen);\n'),
}
for name, (f, a, b) in MUT.items():
    d = work / name
    if d.exists():
        shutil.rmtree(d)
    subprocess.run(['cp', '-a', str(tree), str(d)], check=True)
    p = d / f
    s = p.read_text()
    assert a in s, (name, f)
    p.write_text(s.replace(a, b, 1))
    r = subprocess.run('make -j8 tests/test_txn tests/test_session_fence_guard >build.log 2>&1', shell=True, cwd=d)
    rcs = ['build' if r.returncode else None, None, None]
    if not r.returncode:
        rcs[0] = subprocess.run('./tests/test_txn >txn.out 2>&1', shell=True, cwd=d, timeout=600).returncode
    if not r.returncode:
        rcs[2] = subprocess.run('./tests/test_session_fence_guard >fence.out 2>&1', shell=True, cwd=d, timeout=60).returncode
    rcs[1] = subprocess.run('python3 tests/test_append_owner_guard.py >owner.out 2>&1', shell=True, cwd=d, timeout=60).returncode
    line = f'{name} test_txn={rcs[0]} owner_guard={rcs[1]} fence_guard={rcs[2]}'
    print(line, flush=True)
    with open(out, 'a') as o:
        o.write(line + '\n')
