#!/usr/bin/env python3
"""K205 utimens() resend mutants: each is one edit of a new branch condition; the named test must fail on it.
python3 mutants_utimens.py <tree> [name...]  (the tree is restored after each; needs `make libefs.a`)."""
import subprocess, sys
from pathlib import Path
tree = Path(sys.argv[1]).resolve()
T = 'src/meta/txn.c'; L = 'src/meta/meta_apply/lanes.c'; H = 'src/server/raft_host.c'
C = ['sh', '-c', 'make -s tests/test_txn >/dev/null 2>&1 && ./tests/test_txn']
R = ['sh', '-c', 'make -s tests/test_txn_retire >/dev/null 2>&1 && ./tests/test_txn_retire']
B = ['sh', '-c', 'make -s tests/test_mtime_barrier >/dev/null 2>&1 && ./tests/test_mtime_barrier']
def py(name):
    return ['python3', f'tests/{name}.py']
S = py('test_submit_unknown_tag'); I = 'include/efs/txn.h'
MUTANTS = [
    ('verdict-ignored', T, 'return rc == EFS_OK ? EFS_ERR_STALE : rc;', 'return rc == EFS_OK ? EFS_OK : rc;', C),
    ('floor-accepted', T, 'if (rc == EFS_ERR_NOT_FOUND)\n        return EFS_OK;\n    return rc == EFS_OK',
     'if (rc == EFS_ERR_NOT_FOUND || rc == EFS_ERR_STALE)\n        return EFS_OK;\n    return rc == EFS_OK', R),
    ('undecided-refused', T, 'if (rc == EFS_ERR_NOT_FOUND)\n        return EFS_OK;\n    return rc == EFS_OK',
     'if (rc == EFS_ERR_NOT_FOUND)\n        return EFS_ERR_STALE;\n    return rc == EFS_OK', C),
    ('other-group-any-value', T, 'return op == EFS_TXN_PUT && efs_meta_lane_value_raises(key, klen, expected, en, value, vn)\n               ? EFS_OK : EFS_ERR_PROTO;',
     'return EFS_OK;', C),
    ('seq-may-equal', L, 'return now.seq > old.seq;', 'return now.seq >= old.seq;', C),
    ('any-row-is-lane', L, 'klen != 20 || key[2] != EFS_KV_KIND_LANE ||', '', C),
    ('excl-once-unchecked', T, 'if (kind == EFS_TXN_EXCL_VALUE_ONCE) {', 'if (0) {', C),
    ('guard-once-unchecked', T, 'if (kind == EFS_TXN_GUARD_VALUE_ONCE) {', 'if (0) {', C),
    ('unknown-kind-verdict', T, 'return EFS_ERR_UNSUPPORTED;\n    }\n}', 'return EFS_ERR_PROTO;\n    }\n}', C),
    ('once-not-resent', H, 'if (cmd[1] == EFS_TXN_EXCL_VALUE_ONCE || cmd[1] == EFS_TXN_GUARD_VALUE_ONCE)\n        return 1;', '', py('test_txn_batch_apply')),
    ('excl-kind-old', H, 'int kind = ctx->once ? EFS_TXN_EXCL_VALUE_ONCE : EFS_TXN_EXCL_VALUE, rc;', 'int kind = EFS_TXN_EXCL_VALUE, rc;', py('test_append_owner_guard')),
    ('guard-kind-old', H, 'kind = ctx->once ? EFS_TXN_GUARD_VALUE_ONCE : EFS_TXN_GUARD_VALUE;', 'kind = EFS_TXN_GUARD_VALUE;', py('test_append_owner_guard')),
    ('abort-on-any-rc', H, 'if (ctx->once && decision == EFS_TXN_COMMIT && rc == EFS_ERR_PROTO) {',
     'if (ctx->once && decision == EFS_TXN_COMMIT) {', py('test_mtime_prepare_batch')),
    ('abort-not-once', H, 'if (ctx->once && decision == EFS_TXN_COMMIT && rc == EFS_ERR_PROTO) {',
     'if (decision == EFS_TXN_COMMIT && rc == EFS_ERR_PROTO) {', py('test_mtime_prepare_batch')),
    ('abort-unread-resolves', H, 'if (seen != EFS_OK) return EFS_ERR_BUSY;', 'if (seen != EFS_OK) aborted = 1;',
     py('test_mtime_prepare_batch')),
    ('abort-not-resolved', H, 'rc = host_resize_resolve(&ctx->base, t, parts, EFS_TXN_ABORT);\n        return rc != EFS_OK ? rc : EFS_ERR_STALE;',
     'return EFS_ERR_STALE;', py('test_mtime_prepare_batch')),
    ('abort-stays-proto', H, 'return rc != EFS_OK ? rc : EFS_ERR_STALE;', 'return rc != EFS_OK ? rc : EFS_ERR_PROTO;', py('test_mtime_prepare_batch')),
    ('coordinator-any', H, 'if (efs_txn_coordinator(&t, &plan->parts) == ish)\n                break;',
     'if (efs_txn_coordinator(&t, &plan->parts) == ish || 1)\n                break;', py('test_mtime_prepare_batch')),
    ('once-unset', H, '        ctx.once = 1;\n', '', py('test_mtime_prepare_batch')),
    ('group-is-shard', T, 'if (efs_raft_shard_group(coord) != efs_raft_shard_group(key_shard(key)))',
     'if (coord != key_shard(key))', C),
    ('gate-no-decode', H, 'efs_txn_prepare_decode(cmd, clen, &prep) != EFS_OK) ||',
     'efs_txn_prepare_decode(cmd, clen, &prep) == 1) ||', S),
    ('batch-no-decode', H, 'efs_txn_prepare_decode(cmd + at, len, &prep) != EFS_OK))',
     'efs_txn_prepare_decode(cmd + at, len, &prep) == 1))', S),
    ('apply-ignores-decode', H, 'if (efs_txn_prepare_decode(cmd, clen, &c) != EFS_OK)\n            break;',
     'efs_txn_prepare_decode(cmd, clen, &c);', py('test_txn_batch_apply')),
    ('parts-zero', I, '!cmd[18] || ', '', S),
    ('parts-over', I, 'cmd[18] > EFS_TXN_MAX_PART ||', 'cmd[18] > EFS_TXN_MAX_PART + 1 ||', S),
    ('klen-field-cut', I, ' || clen < off + 4u * cmd[18] + 2u)', ')', S),
    ('key-over', I, 'c->klen > EFS_KV_KEY_MAX || ', '', S),
    ('key-cut', I, ' || clen - off < c->klen)', ')', S),
    ('shards-misread', I, 'c->p.shard[i] = efs_load_be32(cmd + off);', 'c->p.shard[i] = efs_load_be32(cmd + 19);', S),
    ('txid-misread', I, 'memcpy(c->t.bytes, cmd + 2, 16);', 'memcpy(c->t.bytes, cmd + 3, 16);', S),
    ('plen-misread', I, 'c->plen = clen - off - c->klen;', 'c->plen = clen - off;', S),
    ('alloc-payload', I, '(c->plen || !efs_txn_alloc_key_ok(c->key, c->klen))', '(!efs_txn_alloc_key_ok(c->key, c->klen))', S),
    ('alloc-any-key', I, '(c->plen || !efs_txn_alloc_key_ok(c->key, c->klen))', '(c->plen)', S),
    ('alloc-key-longer', I, 'key && klen == 3 &&', 'key && klen >= 3 &&', S),
    ('alloc-key-kind', I, 'key[2] == EFS_KV_KIND_ALLOC &&', '1 &&', S),
    ('alloc-key-shard', I, '(((uint32_t)key[0] << 8) | key[1]) <= EFS_KV_SHARD_MASK;', '(((uint32_t)key[0] << 8) | key[1]) <= 0xFFFFu;', S),
    ('kind-range-high', I, 'kind <= EFS_TXN_GUARD_VALUE_ONCE;', 'kind <= EFS_TXN_GUARD_VALUE_ONCE + 1;', S),
    ('kind-range-low', I, 'return kind >= EFS_TXN_EXCL &&', 'return kind >= 0 &&', S),
    # K189: the server's rerun of a refused call must not apply an already recorded request again
    ('receipt-unprobed', 'src/meta/append_plan.c', 'if(rc)return reply.rc;', 'if(rc<0)return reply.rc;', B),
    # not a new branch: shows that the late-intent case reaches the recovery's DROP
    ('recover-no-drop', H, 'rc = host_bg_propose(h, efs_raft_shard_group(shard), drop, 21, 1);', 'rc = EFS_OK;',
     py('test_txn_decision_sweep')),
]
bad = []
for name, rel, old, new, cmd in MUTANTS:
    if sys.argv[2:] and name not in sys.argv[2:]:
        continue
    path = tree / rel
    text = path.read_text()
    assert text.count(old) == 1, f'{name}: anchor count {text.count(old)}'
    try:
        path.write_text(text.replace(old, new))
        p = subprocess.run(cmd, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)
        said = [x for x in p.stdout.splitlines() if 'FAIL' in x or 'Assert' in x or 'error' in x.lower()]
        if said and 'raise CalledProcessError' in said[0]:  # a compiled test failed: say how it ended
            said = [p.stdout.strip().splitlines()[-1][-60:]]
        print(f'{name}: {"killed" if p.returncode else "SURVIVED"} rc={p.returncode} {said[:1]}', flush=True)
        if not p.returncode:
            bad.append(name)
    finally:
        path.write_text(text)
# the restored tree must pass again, and rebuild the objects the mutants left behind
for cmd in (B, C, R, S, py('test_txn_decision_sweep'), py('test_txn_batch_apply'), py('test_append_owner_guard'),
            py('test_mtime_prepare_batch')):
    p = subprocess.run(cmd, cwd=tree, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    print(f'restored {cmd[-1]} rc={p.returncode}')
    if p.returncode:
        bad.append('restored')
print('MUTANTS ' + ('FAIL ' + ' '.join(bad) if bad else 'all killed'))
sys.exit(bool(bad))
