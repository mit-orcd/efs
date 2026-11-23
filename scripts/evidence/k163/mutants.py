#!/usr/bin/env python3
"""K163 mutants of the sess_rpc stale-hint fix (src/mgmt/efs_mgmt.c). Each mutant (efs_mgmt.c, session_revoke.c) must be
killed by tests/test_k163_stale_hint.py. Run on a build host in a scratch copy of the
tree, never in a checkout you want to keep: python3 mutants.py TREE (needs make, efs-mgmt
buildable with EFS_FUSE_PREFIX in the environment). Exit 0 when every mutant is killed."""
import subprocess, sys
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
FILES = {'m': tree / 'src/mgmt/efs_mgmt.c', 'r': tree / 'src/common/session_revoke.c'}
orig = {k: v.read_text() for k, v in FILES.items()}
GET = 'rc = sess_rpc_np(rpc, payload, 1 + 18 + 4, &r);\n    if (rc != EFS_OK)\n        goto out;\n    epoch'
# (file, anchor, replacement, occurrence)
MUTANTS = {
    'dead hint answers IO as before': ('m', 'out->rc=EFS_ERR_NOT_PRIMARY;\n            continue;', 'out->rc=EFS_ERR_IO;return out->rc;', 0),
    'the seed itself is treated as a hint': ('m', 'if(target_port==port && !strcmp(target,host)) {out->rc=EFS_ERR_IO;return out->rc;}', '', 0),
    'dead hint ends the call (no next member)': ('m', 'out->rc=EFS_ERR_NOT_PRIMARY;\n            continue;', 'out->rc=EFS_ERR_NOT_PRIMARY;return out->rc;', 0),
    'BEGIN plain sess_rpc': ('r', 'rc = sess_rpc_np(rpc, payload, 1 + 18, &r);', 'rc = sess_rpc(rpc, payload, 1 + 18, &r);', 0),
    'session GET plain sess_rpc': ('r', GET, GET.replace('sess_rpc_np', 'sess_rpc'), 0),
    'final GET plain sess_rpc': ('r', GET, GET.replace('sess_rpc_np', 'sess_rpc'), 1),
    'bitmap word read plain sess_rpc': ('r', 'rc = sess_rpc_np(rpc, payload, 1 + 18 + 4, &r);\n        if (rc != EFS_OK)\n            goto out;\n        bits',
                                        'rc = sess_rpc(rpc, payload, 1 + 18 + 4, &r);\n        if (rc != EFS_OK)\n            goto out;\n        bits', 0),
    'dead set not kept for a rotated member': ('m', 'if(cur && cur<32)dead|=1u<<cur;\n            from=named;', 'from=named;', 0),
    'skip set ignored': ('m', '(n->id<32 && (skip>>n->id&1)) || ', '', 0),
    'LIST_NODES failure turned into NOT_PRIMARY': ('m', 'if(rc!=EFS_OK){out->rc=rc;return rc;}\n            from=0;', 'if(rc!=EFS_OK){out->rc=EFS_ERR_NOT_PRIMARY;return out->rc;}\n            from=0;', 0),
    'ACK plain sess_rpc': ('r', 'return sess_rpc_np(st->rpc, payload, 1 + EFS_MD_SESS_ACK_LEN, r);',
                           'return sess_rpc(st->rpc, payload, 1 + EFS_MD_SESS_ACK_LEN, r);', 0),
    'BEGIN BUSY not retried': ('r', 'return sess_retry_until(rpc,payload,plen,out,1);\n}\n\nstatic void sess_pack_hdr', 'return sess_retry_until(rpc,payload,plen,out,0);\n}\n\nstatic void sess_pack_hdr', 0),
}


def mutate(text, a, b, n):
    i = -1
    for _ in range(n + 1):
        i = text.index(a, i + 1)
    return text[:i] + b + text[i + len(a):]


def build():
    subprocess.run(['make', '-j8', 'efs-mgmt'], cwd=tree, check=True, capture_output=True)


def run_test():
    return subprocess.run([sys.executable, str(tree / 'tests/test_k163_stale_hint.py'), str(tree)],
                          capture_output=True, text=True).returncode


survived = []
try:
    for name, (f, a, b, n) in MUTANTS.items():
        FILES[f].write_text(mutate(orig[f], a, b, n))
        build()
        rc = run_test()
        print('%-34s %s' % (name, 'killed' if rc else 'SURVIVED'), flush=True)
        if not rc:
            survived.append(name)
finally:
    for k, v in FILES.items():
        v.write_text(orig[k])
    build()
print('unmutated test rc=%d' % run_test())
sys.exit(1 if survived else 0)
