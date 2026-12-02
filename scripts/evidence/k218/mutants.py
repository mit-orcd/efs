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
    # piece B: the pending row of a window
    'no-covered-refusal': (TXN, [('if (!same && rd64(e+EFS_TXN_ID_LEN+8)<seq)continue;', 'if (!same)continue;')], c_test('test_txn')),
    'covered-off-by-one': (TXN, [('rd64(e+EFS_TXN_ID_LEN+8)<seq)continue;', 'rd64(e+EFS_TXN_ID_LEN+8)<=seq)continue;')], c_test('test_txn')),
    'no-check-bound': (TXN, [('if (l.n>EFS_OPID_BITMAP_BITS)return EFS_ERR_BUSY;', '')], c_test('test_txn')),
    'no-write-cap': (TXN, [('if (l.n >= OPID_PEND_MAX)\n        return EFS_ERR_BUSY;', 'if (l.n >= OPID_PEND_MAX)\n        l.n--;')], c_test('test_txn')),
    'record-gone-free': (TXN, [('if (rc==EFS_ERR_NOT_FOUND)return EFS_ERR_BUSY;', 'if (rc==EFS_ERR_NOT_FOUND)return 0;')], c_test('test_txn')),
    'ack-not-validated': (TXN, [('if (!seq || ack >= seq)', 'if (!seq)')], c_test('test_txn')),
    'row-not-written': (TXN, [('return efs_kv_batch(kv, it, 2);', 'return efs_kv_batch(kv, it, 1);')], c_test('test_txn')),
    'row-in-a-second-batch': (TXN, [('return efs_kv_batch(kv, it, 2);', 'int one = efs_kv_batch(kv, it, 1); return one ? one : efs_kv_batch(kv, it + 1, 1);')], c_test('test_txn')),
    'prepare-forgets-others': (TXN, [('    uint8_t *e = l.val + l.n * OPID_PEND_ENTRY;', '    l.n = 0;\n    uint8_t *e = l.val + l.n * OPID_PEND_ENTRY;')], c_test('test_txn')),
    'prepare-adds-twice': (TXN, [('    opid_pend_remove(&l, t->bytes);\n', '')], c_test('test_txn')),
    'missing-entry-accepted': (TXN, [('return opid_pend_remove(l, key + klen - EFS_TXN_ID_LEN) ? 1 : EFS_ERR_PROTO;', 'opid_pend_remove(l, key + klen - EFS_TXN_ID_LEN);\n    return 1;')], c_test('test_txn')),
    'resolve-keeps-entry': (TXN, [('if (pending && (l.n ?', 'if (0 && (l.n ?')], c_test('test_txn')),
    'resolve-deletes-row': (TXN, [('if (pending && (l.n ?', 'if (pending && (0 ?')], c_test('test_txn')),
    'resolve-entry-without-record': (TXN, [(': res_add_del(a, l.key, l.klen)))\n                return 1;\n', ': res_add_del(a, l.key, l.klen)))\n                return 1;\n            if (pending)\n                return 0;\n')], c_test('test_txn')),
    'drop-keeps-entry': (TXN, [('        if (!pending)\n            return drop_add(a, key, klen);', '        if (pending >= 0)\n            return drop_add(a, key, klen);')], c_test('test_txn')),
    'drop-entry-without-record': (TXN, [('        drop_add(a, key, klen);\n        drop_add(a, a->pend.key', '        drop_add(a, a->pend.key')], c_test('test_txn')),
    'drop-deletes-row': (TXN, [('if (a->pend.n) {', 'if (0) {')], c_test('test_txn')),
    'drop-pair-split': (TXN, [('if (a->pend_used || a->n + 2u > EFS_TXN_DROP_ITEMS) {', 'if (a->pend_used) {')], c_test('test_txn')),
    'drop-two-receipts-a-page': (TXN, [('if (a->pend_used || a->n + 2u > EFS_TXN_DROP_ITEMS) {', 'if (a->n + 2u > EFS_TXN_DROP_ITEMS) {')], c_test('test_txn')),
    'drop-not-logged': (TXN, [('"txn: receipt not recorded:', '"txn: dropped:')], c_test('test_txn')),
    'reduce-on-window-accepted': (TXN, [('    if (key_kind(key, klen) == EFS_KV_KIND_OPID)\n        return EFS_ERR_PROTO;\n    efs_txn_encode_reduce', '    efs_txn_encode_reduce')], c_test('test_txn')),
    'once-decided-copy-written': (TXN, [('return rc == EFS_OK ? EFS_ERR_STALE : rc;', 'return rc == EFS_OK ? EFS_OK : rc;')], c_test('test_txn')),
    'once-no-decision-refused': (TXN, [('    if (rc == EFS_ERR_NOT_FOUND)\n        return EFS_OK;\n    return rc == EFS_OK ? EFS_ERR_STALE', '    if (rc == EFS_ERR_NOT_FOUND)\n        return EFS_ERR_STALE;\n    return rc == EFS_OK ? EFS_ERR_STALE')], c_test('test_txn')),
    'old-store-accepted': ('src/server/member_store.c', [('#define IDENT_VERSION 5u', '#define IDENT_VERSION 4u')], c_test('test_membership')),
    'old-store-generic-line': ('src/server/member_store.c', [('efs_load_be32(buf + 8) != IDENT_VERSION) {', '0) {')], c_test('test_membership')),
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
