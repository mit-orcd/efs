#!/usr/bin/env python3
"""K150 mutants: one source mutation at a time on a scratch copy of the tree (argv[1], already built with
`make`), rebuild the apply-level tests, and require that at least one of them fails. Prints one line per
mutant; exit 1 if any mutant survives. Run on a gate host: scripts/evidence/k150/mutants.py /tmp/tree"""
import subprocess, sys, shutil, os
tree = sys.argv[1]
TESTS = ['tests/test_session', 'tests/test_txn', 'tests/test_session_fence_guard']
GATE, COLL = 'tests/test_k150_collect_gate.py', 'tests/test_k150_collector.py'
LOCKP, UTIM = 'tests/test_k150_lock_proof.py', 'tests/test_u4_utimens_receipt.py'
SWEEP = 'tests/test_k150_sweep_refusal.py'
PRESS = 'tests/test_kv_leader_pressure.py'
PYALL = [GATE, COLL, LOCKP, UTIM, SWEEP, PRESS]
# (name, file, text, replacement, occurrence: 1-based number, 0 = all, python tests that must catch it besides the C tests)
M = [
 ('probe ignores the floor', 'src/meta/meta_apply/init.c', 'if(id->seq<=(wait?fw:fo)) {', 'if(0&&id->seq<=(wait?fw:fo)) {', 1, []),
 ('opid_item records a covered seq', 'src/meta/meta_apply/init.c', 'if(q->id.seq<=fo)return 0;', '', 1, []),
 ('REDUCE resolve writes a covered put', 'src/meta/txn.c', '        if (frc > 0)', '        if (0 && frc > 0)', 1, []),
 ('REDUCE resolve aborts on a covered put instead of dropping it', 'src/meta/txn.c', 'if (frc > 0)\n            return 0;', 'if (frc > 0) {\n            a->rc = EFS_ERR_STALE;\n            return 1;\n        }', 1, []),
 ('lease edge write ignores the shard floor', 'src/meta/session.c', 'if(q->id.seq<=window.floor || q->id.seq<=shard_floor)return EFS_ERR_STALE;', 'if(q->id.seq<=window.floor)return EFS_ERR_STALE;', 1, []),
 ('lease edge probe ignores the shard floor', 'src/meta/session.c', 'if(q->id.seq<=window.floor || q->id.seq<=shard_floor)return EFS_ERR_STALE;', 'if(q->id.seq<=window.floor)return EFS_ERR_STALE;', 2, []),
 ('collect deletes a window holding a reply above the ack', 'src/meta/session.c', 'if (w.ncache || w.bitmap)', 'if (0)', 1, []),
 ('collect lowers the floor', 'src/meta/session.c', '        if (f > fop)\n            fop = f;', '        fop = f;', 1, []),
 ('collect ignores the epoch', 'src/meta/session.c', 'if (loc.established != epoch || epoch < loc.reject_below)', 'if (0)', 1, []),
 ('collect does not compare floor_epoch', 'src/meta/session.c', 'uint64_t fop = loc.floor_epoch == epoch ? loc.floor_op : 0;', 'uint64_t fop = loc.floor_op;', 1, []),
 ('collect floor ignores the window watermark', 'src/meta/session.c', 'uint64_t f = ack_op > wm_op ? ack_op : wm_op;', 'uint64_t f = ack_op;', 1, []),
 ('row of another length is read as floor 0', 'src/meta/session.c', 'if (vlen != EFS_SESS_LOCAL_VAL)', 'if (vlen < 8)', 1, []),
 ('leader accepts any COLLECT', 'src/server/raft_host.c', 'cmd[1] == EFS_MD_SESS_COLLECT &&\n        host_collect_wrong(cmd, clen, group)) {', 'cmd[1] == EFS_MD_SESS_COLLECT &&\n        0 && host_collect_wrong(cmd, clen, group)) {', 1, [GATE]),
 ('apply accepts any COLLECT', 'src/server/raft_host.c', 'cmd[1] == EFS_MD_SESS_COLLECT &&\n        host_collect_wrong(cmd, clen, group))\n        return EFS_ERR_INVAL;', 'cmd[1] == EFS_MD_SESS_COLLECT &&\n        0 && host_collect_wrong(cmd, clen, group))\n        return EFS_ERR_INVAL;', 1, [GATE]),
 ('COLLECT check ignores the group of the mask', 'src/server/raft_host.c', 'group != efs_raft_shard_group(word * 64u + b))\n            return 1;', '0)\n            return 1;', 1, [GATE]),
 ('COLLECT check ignores the length', 'src/server/raft_host.c', 'if (clen != EFS_MD_SESS_COLLECT_LEN)\n        return 1;', '', 1, [GATE]),
 ('COLLECT check ignores the epoch', 'src/server/raft_host.c', 'if (!rd32be(cmd + 18) || !mask || word >= EFS_SESSION_BITS / 64u)\n        return 1;', 'if (!mask || word >= EFS_SESSION_BITS / 64u)\n        return 1;', 1, [GATE]),
 ('COLLECT check ignores the word range', 'src/server/raft_host.c', 'if (!rd32be(cmd + 18) || !mask || word >= EFS_SESSION_BITS / 64u)\n        return 1;', 'if (!rd32be(cmd + 18) || !mask)\n        return 1;', 1, [GATE]),
 ('COLLECT reply drops the skip mask', 'src/server/raft_host.c', 'salt=av.extra;', 'salt=0;', 1, [GATE]),
 ('lock receipt proof ignores the floor', 'src/server/raft_host.c', 'if(cov){memset(receipt,0,sizeof(*receipt));receipt->seq=q->id.seq;receipt->rc=EFS_ERR_STALE;return 1;}', 'if(0&&cov){}', 1, [LOCKP]),
 ('utimens replay ignores the floor', 'src/server/raft_host.c', 'else if(cov){set_inode_rc(out,EFS_ERR_STALE,hint);return;}', 'else if(0&&cov){}', 1, [UTIM]),
 ('collector never sets done after an answered sweep', 'src/client/inode_rpc.c', '    if (ack_op) *done_op=ack_op;\n    if (ack_wait) *done_wait=ack_wait;\n    return 0;', '    return 0;', 1, [COLL]),
 ('collector retries an apply-level refusal on the timer', 'src/client/inode_rpc.c', 'if (rc==EFS_ERR_NOT_PRIMARY || rc==EFS_ERR_BUSY', 'if (rc!=EFS_OK || rc==EFS_ERR_NOT_PRIMARY || rc==EFS_ERR_BUSY', 1, [COLL]),
 ('collector sweeps without the quiet window', 'src/client/inode_rpc.c', 'uint64_t due=retry_at?retry_at:collect_mono_ms()+COLLECT_QUIET_MS;', 'uint64_t due=retry_at?retry_at:collect_mono_ms();', 1, [COLL]),
 ('collector retry delay passes its maximum', 'src/client/inode_rpc.c', 'return delay*2>COLLECT_RETRY_MAX_MS?COLLECT_RETRY_MAX_MS:delay*2;', 'return delay*2;', 1, [COLL]),
 ('an idle edge shortens a pending retry', 'src/client/inode_rpc.c', 'if (!retry_at) due=now+COLLECT_QUIET_MS;', 'due=now+COLLECT_QUIET_MS;', 1, [COLL]),
 ('the idle edge needs both spaces empty', 'src/client/inode_rpc.c', 'const uint64_t *space = slot >= EFS_OPID_INFLIGHT ? g_client.wait_inflight : g_client.opid_inflight;', 'const uint64_t *space = g_client.wait_inflight;', 1, [COLL]),
 ('sweep stops at the first refused COLLECT word', 'src/common/session_revoke.c', 'for (uint32_t word = 0; word < EFS_SESSION_BITMAP / 8u; word++) {', 'for (uint32_t word = 0; word < EFS_SESSION_BITMAP / 8u && rc == EFS_OK; word++) {', 1, [SWEEP]),
 ('a transport error does not win over an answered word (GET)', 'src/common/session_revoke.c', 'if (rc == EFS_OK || (!efs_session_rc_transient(rc) && efs_session_rc_transient(wrc)))\n                rc = wrc;\n            continue;', 'if (rc == EFS_OK)\n                rc = wrc;\n            continue;', 1, [SWEEP]),
 ('a transport error does not win over an answered word (COLLECT)', 'src/common/session_revoke.c', '} else if (rc == EFS_OK || (!efs_session_rc_transient(rc) && efs_session_rc_transient(wrc))) {', '} else if (rc == EFS_OK) {', 1, [SWEEP]),
 ('COLLECT is held back by KV pressure', 'src/server/raft_host.c', '(cmd[0] == EFS_MD_CMD_SESSION && clen == EFS_MD_SESS_COLLECT_LEN &&\n                         cmd[1] == EFS_MD_SESS_COLLECT) ||', '(0 && clen == EFS_MD_SESS_COLLECT_LEN) ||', 1, [PRESS]),
 ('stop does not wake the collector', 'src/client/inode_rpc.c', '    col_stop=1;\n    pthread_cond_signal(&col_cv);', '    col_stop=1;', 1, [COLL]),
]
bad = 0
def run(cmd, **k):
    return subprocess.run(cmd, cwd=tree, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300, **k).returncode
# Baseline: the unmutated tree must build and pass, or "killed" would only mean "did not build".
if run(['make', '-j16'] + TESTS) or any(run(['./' + t]) for t in TESTS) or any(run(['python3', t]) for t in PYALL):
    print('BASELINE FAILS: the unmutated tree does not build or pass')
    sys.exit(2)
print('baseline ok')
# Equivalent, not claimed: lock_complete's own floor branch is unreachable, lock_receipt_probe answers STALE for
# a covered seq first in the same apply (src/meta/lock.c).
for name, f, a, b, nth, py in M:
    p = os.path.join(tree, f)
    src = open(p).read()
    if src.count(a) < max(nth, 1):
        print('MUTANT SOURCE MISSING', name); bad += 1; continue
    if nth == 0:
        mut = src.replace(a, b)
    else:
        i = -1
        for _ in range(nth):
            i = src.index(a, i + 1)
        mut = src[:i] + b + src[i + len(a):]
    open(p, 'w').write(mut)
    try:
        if run(['make', '-j16'] + TESTS):
            # a mutant that only breaks the build proves nothing about the tests
            print('BUILD   ', name)
            bad += 1
            continue
        killed = any(run(['./' + t]) for t in TESTS) or any(run(['python3', t]) for t in py)
        print(('killed  ' if killed else 'SURVIVED'), name)
        bad += 0 if killed else 1
    finally:
        open(p, 'w').write(src)
run(['make', '-j16'] + TESTS)
sys.exit(1 if bad else 0)
