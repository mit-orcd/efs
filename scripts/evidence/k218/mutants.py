#!/usr/bin/env python3
"""K218 mutants: python3 scripts/evidence/k218/mutants.py [name ...], from the root of a throwaway copy of the tree
on Linux. Each mutant edits one product file, runs the test that must catch it and restores the file (the build is
left mutated). KILLED = the test failed; BUILD = it did not compile (not counted)."""
import os, re, subprocess, sys
from pathlib import Path
only = sys.argv[1:]
def c_test(name):
    def run():
        b = subprocess.run(['make', '-s', '-B', f'-j{os.cpu_count()}', f'tests/{name}'], capture_output=True, text=True)
        if b.returncode:
            return None, b.stderr
        r = subprocess.run([f'./tests/{name}'], capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout + r.stderr
    return run
def py_test(name):
    def run():
        r = subprocess.run([sys.executable, f'tests/{name}.py'], capture_output=True, text=True, timeout=300)
        out = r.stdout + r.stderr  # these tests compile a harness: a compile error is not a kill
        return None if r.returncode and re.search(r'\.[ch]:\d+:\d+: error:', out) else r.returncode, out
    return run
PLAN, TXN, HOST, H = 'src/meta/append_plan.c', 'src/meta/txn.c', 'src/server/raft_host.c', 'include/efs/txn.h'
BUSY = '        if(rc==EFS_OK)rc=efs_txn_opid_busy(kv,c.receipt.key,c.receipt.klen,q->id.seq);\n        if(rc!=EFS_OK)return rc;\n'
PROBE = '        if(rc)return reply.rc;\n'
M = {
 'no-once-check': (TXN, [('        if (kind == EFS_TXN_REDUCE_OPID_ONCE) {', '        if (0) {')], c_test('test_txn')),
 'no-busy-check': (PLAN, [(BUSY, '        if(rc!=EFS_OK)return rc;\n')], c_test('test_mtime_barrier')),
 'busy-after-probe': (PLAN, [(BUSY, '        if(rc!=EFS_OK)return rc;\n'), (PROBE, PROBE + BUSY)], c_test('test_mtime_barrier')),
 'no-seq-ack-guard': (PLAN, [('if(q->id.seq-q->ack>EFS_OPID_REPLY_CACHE)return EFS_ERR_BUSY;', '')], c_test('test_mtime_barrier')),
 'receipt-exclusive': (PLAN, [('c.receipt.reduce=1;c.record=1;', 'c.record=1;')], c_test('test_mtime_barrier')),
 'host-no-reduce-branch': (HOST, [('    if (image->reduce) {\n        /* K218', '    if (0) {\n        /* K218')], py_test('test_append_owner_guard')),
 'host-no-reduce-branch-batch': (HOST, [('    if (image->reduce) {\n        /* K218', '    if (0) {\n        /* K218')], py_test('test_mtime_prepare_batch')),
 'host-no-replay': (HOST, [('        else if(known) {\n            if(receipt.rc!=EFS_OK)', '        else if(known && 0) {\n            if(receipt.rc!=EFS_OK)')], py_test('test_u4_utimens_receipt')),
 'host-not-resendable': (HOST, [(' || cmd[1] == EFS_TXN_REDUCE_OPID_ONCE)', ')')], py_test('test_txn_batch_apply')),
 'no-covered-skip': ('src/sim/opid.c', [('if (id->seq <= w->highest_contiguous_seq && !cache_find(w, id->seq, NULL))', 'if (0)')], c_test('test_mtime_barrier')),
 'skip-below-only': ('src/sim/opid.c', [('if (id->seq <= w->highest_contiguous_seq && !cache_find', 'if (id->seq < w->highest_contiguous_seq && !cache_find')], c_test('test_mtime_barrier')),
 'kind-unknown': (H, [('kind <= EFS_TXN_REDUCE_OPID_ONCE;', 'kind <= EFS_TXN_GUARD_VALUE_ONCE;')], c_test('test_txn')),
}
bad = 0
for name, (f, edits, test) in M.items():
    if only and name not in only:
        continue
    p = Path(f); orig = p.read_text(); s = orig
    for old, new in edits:
        assert s.count(old) == 1, (name, old)
        s = s.replace(old, new)
    try:
        p.write_text(s)
        rc, out = test()
    finally:
        p.write_text(orig)
    verdict = 'BUILD' if rc is None else 'KILLED' if rc else 'SURVIVED'
    bad += verdict != 'KILLED'
    why = [l for l in out.splitlines() if 'Assert' in l or 'assert' in l.lower() or 'FAIL' in l or 'error' in l]
    print(f'{verdict:8} {name}: {(why or out.splitlines() or [""])[0 if why else -1][:260]}')
sys.exit(1 if bad else 0)
