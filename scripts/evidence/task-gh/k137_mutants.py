#!/usr/bin/env python3
"""K137 mutants: each one edits one line of a built fix tree, runs the test that must notice it, and restores the file.
Run from the root of a built tree on a Linux host with /dev/fuse (a scratch copy: the files are edited in place and
restored by atexit):  python3 scripts/evidence/task-gh/k137_mutants.py [id ...]
A mutant is KILLED when its test exits non-zero (or the build fails: counted NOT killed, never a pass)."""
import atexit, subprocess, sys
from pathlib import Path

A = 'src/client/efs_fuse/append.c'; R = 'src/server/raft_host.c'; M = 'src/meta/append_plan.c'
BUDGET = 'python3 tests/test_append_reserve_budget.py'
HOLD = 'python3 tests/test_k137_foreign_hold.py'; SHARED = 'python3 tests/test_k137_shared_append.py'
TRANS = 'tests/test_append_transaction'; REPLY = 'python3 tests/test_append_reservation_reply.py'
BUILD = 'make -j8 efs-fuse efs-mgmt tests/faults/efsd'
# id, file, old, new, build command (None = the test builds its own), test command
MUT = [
 ('C1 skip the fence', A, 'int fenced = append_abandon_identity(ino, len, &q, 1);', 'int fenced = 1;', None, BUDGET),
 ('C1 live: skip the fence', A, 'int fenced = append_abandon_identity(ino, len, &q, 1);', 'int fenced = 1;', BUILD, HOLD),
 ('C2 keep the old identity', A, 'efs_client_append_end(slot); slot = -1; sent = 0;', 'sent = 0;', None, BUDGET),
 ('C3 free the slot on every BUSY', A, '            int wait_rc=append_retry_wait(ino,(unsigned)delay_us,&held);',
  '            efs_client_append_end(slot); slot = -1;\n            int wait_rc=append_retry_wait(ino,(unsigned)delay_us,&held);', None, BUDGET),
 ('C4 hold the slot during the probe wait', A, '                    efs_client_append_end(slot); slot = -1;\n                    int wr = append_retry_wait(ino, (unsigned)delay_us, &held);\n                    if (wr != EFS_OK) { rc = wr; break; }\n                    if (delay_us < 50000) delay_us *= 2;\n                    continue;\n                }\n                /* Anything else',
  '                    int wr = append_retry_wait(ino, (unsigned)delay_us, &held);\n                    if (wr != EFS_OK) { rc = wr; break; }\n                    if (delay_us < 50000) delay_us *= 2;\n                    continue;\n                }\n                /* Anything else', None, BUDGET),
 ('C5 abandon per probe refusal', A, '                if (pr == EFS_ERR_FOREIGN_OPEN) {\n', '                if (pr == EFS_ERR_FOREIGN_OPEN) {\n                    append_abandon_identity(ino, len, &q, 1);\n', None, BUDGET),
 ('C5 live: abandon per probe refusal', A, '                if (pr == EFS_ERR_FOREIGN_OPEN) {\n', '                if (pr == EFS_ERR_FOREIGN_OPEN) {\n                    append_abandon_identity(ino, len, &q, 1);\n', BUILD, HOLD),
 ('C6 poll with the real reserve', A, '            if (slot < 0) {\n                /* K137: the previous', '            if (0) {\n                /* K137: the previous', None, BUDGET),
 ('C7 wait out a probe BUSY', A, 'if (pr == EFS_ERR_FOREIGN_OPEN) {', 'if (pr == EFS_ERR_FOREIGN_OPEN || pr == EFS_ERR_BUSY) {', None, BUDGET),
 ('C8 abandon_identity returns 1', A, 'return rc != EFS_OK ? 0 : (bounded && retired == 2) ? 2 : 1;', 'return 1;', None, BUDGET),
 ('C9 fence not bounded by the deadline', A, 'if (bounded && saved && saved < until) until = saved;', 'if (0) until = saved;', None, BUDGET),
 ('C10 fence without KEEP', A, 'bounded ? efs_client_rpc_append_fence(', 'bounded ? efs_client_rpc_append_abandon(', None, BUDGET),
 ('C11 kept answer treated as fenced', A, 'if (fenced == 1) {', 'if (fenced) {', None, BUDGET),
 ('L1 leader maps FOREIGN_OPEN to ERROR', R, 'return EFS_INODE_RPC_FOREIGN_OPEN;', 'return EFS_INODE_RPC_ERROR;', BUILD, SHARED),
 ('L2 client maps FOREIGN_OPEN to BUSY', 'src/client/inode_rpc.c', 'case EFS_INODE_RPC_FOREIGN_OPEN: return EFS_ERR_FOREIGN_OPEN;', 'case EFS_INODE_RPC_FOREIGN_OPEN: return EFS_ERR_BUSY;', BUILD, SHARED),
 ('L3 capture answers plain BUSY', 'src/meta/meta_apply/append.c', '        if (rc) return rc > 0 ? EFS_ERR_FOREIGN_OPEN : rc;', '        if (rc) return rc > 0 ? EFS_ERR_BUSY : rc;', 'make -j8 tests/test_append_transaction', TRANS),
 ('L7 the probe writes (runs the abandon)', R, 'host_append_probe(h,ino,len&~EFS_APPEND_PROBE,&q,&hint);', '({unsigned rr=0;host_append_abandon(h,ino,len&~EFS_APPEND_PROBE,&q,&rr,0,&hint);});', BUILD, HOLD),
 ('L8 the leader never sees a probe', R, '    if(len&EFS_APPEND_PROBE) {\n        rc=len&', '    if(0) {\n        rc=len&', BUILD, HOLD),
 ('L9 probe under the handler lock (round 2)', R, '    if (len & EFS_APPEND_PROBE) {\n        host_append_owner(h, ino, len, sess_uuid, sess_epoch, op_seq, ack, out);\n        return;\n    }', '', BUILD, HOLD),
 ('L12 probe through capture (the first attempt of round 3)', R, '    (void)len;\n    return efs_meta_probe_append(h->kv,ino,q);',
  '    struct efs_meta_append_plan *pl=malloc(sizeof(*pl));if(!pl)return EFS_ERR_NOMEM;\n    rc=efs_meta_capture_append(h->kv,ino,len,q,host_txn_coord,h,pl);free(pl);return rc;', None, REPLY),
 ('L10 server ignores KEEP', R, '!!(len&EFS_APPEND_KEEP),&hint);', '0,&hint);', None, REPLY),
 ('L11 meta fence ignores keep', M, 'return abandon_inner(kv,ino,len,q,tx,ops,ctx,retired,1);', 'return abandon_inner(kv,ino,len,q,tx,ops,ctx,retired,0);', 'make -j8 tests/test_append_transaction', TRANS),
]
saved = {}
def restore():
    for f, t in saved.items(): Path(f).write_text(t)
atexit.register(restore)

def run(cmd, t=900):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)

want = sys.argv[1:]
for name, f, old, new, build, test in MUT:
    if want and name.split()[0] not in want and name not in want: continue
    p = Path(f); saved[f] = p.read_text(); s = saved[f]
    if s.count(old) != 1: print(f'{name}: PATTERN NOT FOUND ({s.count(old)})', flush=True); continue
    p.write_text(s.replace(old, new))
    try:
        b = run(build) if build else None
        if b is not None and b.returncode: print(f'{name}: BUILD FAILED (not killed)\n{b.stderr[-600:]}', flush=True); continue
        r = run(test)
        print(f'{name}: {"KILLED" if r.returncode else "SURVIVED"} (rc={r.returncode}) by `{test}`', flush=True)
        if not r.returncode: print((r.stdout + r.stderr)[-500:], flush=True)
    finally:
        p.write_text(saved.pop(f))
        if build: run(build)
