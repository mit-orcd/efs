#!/usr/bin/env python3
"""python3 trace_patch.py <a COPY of the source tree of 524fd35d3 or c87f9eeff (wave 182)>

Diagnostic print lines for K218, never for a build that is kept or measured. Each anchor must occur exactly once.
Mount log: `k218-cli-end` (one per SETATTR that took an operation id: seq, ino, ms, replies BUSY, result),
`k218-cli-busy` (each BUSY reply to a SETATTR: which member answered), `k218-cli-admit-refused` (a call that got no id).
Member logs: `k218-srv-receipt-busy` (the mount's operation-id record is held by another transaction's intent),
`k218-srv-once` (a utimens attempt on a regular file that failed, and where), `k218-apply-refused` (a PREPARE the
apply refused: key kind and transaction), `k218-srv-utimens` (the result a member answered, when not OK)."""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def patch(path, old, new):
    p = tree / path
    s = p.read_text()
    assert s.count(old) == 1, (path, old, s.count(old))
    p.write_text(s.replace(old, new))


C = 'src/client/inode_rpc.c'
patch(C, '/* Fill q and take a slot (returned; -1 = none, q left invalid). */\nstatic int opid_begin(',
      '''static __thread unsigned long long k218_seq, k218_ino;
static __thread unsigned k218_busy;
static unsigned long long k218_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Fill q and take a slot (returned; -1 = none, q left invalid). */
static int opid_begin(''')
patch(C, '''    fprintf(stderr,"opid-admission: BUSY oldest=%llu next=%llu live=%u window=%u\\n",''',
      '''    fprintf(stderr,"k218-cli-admit-refused t=%llu waited_ms=%llu scoped=%d oldest=%llu next=%llu\\n", k218_ms(),
        k218_ms()-((unsigned long long)started.tv_sec*1000+started.tv_nsec/1000000), scoped,
        (unsigned long long)oldest,(unsigned long long)next);
    fprintf(stderr,"opid-admission: BUSY oldest=%llu next=%llu live=%u window=%u\\n",''')
patch(C, '''        if (r->status == EFS_INODE_RPC_BUSY) {
            saw_busy = 1;
            /* INODE_APPEND uses BUSY''', '''        if (r->status == EFS_INODE_RPC_BUSY) {
            saw_busy = 1;
            if (type == EFS_MSG_INODE_SETATTR)
                fprintf(stderr, "k218-cli-busy t=%llu seq=%llu ino=%llu n=%u member=%u\\n", k218_ms(), k218_seq,
                        k218_ino, ++k218_busy, (unsigned)nid);
            /* INODE_APPEND uses BUSY''')
patch(C, '''        int slot = opid_begin(&q);
        if (slot < 0)
            return EFS_ERR_BUSY;
        rc = EFS_ERR_BUSY;
        for (int t = 0; t < 8''', '''        int slot = opid_begin(&q);
        if (slot < 0)
            return EFS_ERR_BUSY;
        rc = EFS_ERR_BUSY;
        k218_seq = q.id.seq; k218_ino = ino; k218_busy = 0;
        unsigned long long k218_start = k218_ms();
        for (int t = 0; t < 8''')
patch(C, '''            if (rc != EFS_ERR_NET && rc != EFS_ERR_NO_QUORUM && rc != EFS_ERR_BUSY)
                break;
        }
        opid_end(slot);''', '''            if (rc != EFS_ERR_NET && rc != EFS_ERR_NO_QUORUM && rc != EFS_ERR_BUSY)
                break;
        }
        fprintf(stderr, "k218-cli-end t=%llu seq=%llu ino=%llu ms=%llu busy=%u rc=%d\\n", k218_ms(), k218_seq, k218_ino,
                k218_ms() - k218_start, k218_busy, rc);
        opid_end(slot);''')

A = 'src/meta/append_plan.c'
patch(A, '#include <stdlib.h>\n', '#include <stdio.h>\n#include <stdlib.h>\n')
patch(A, '''        if(rc==EFS_OK)rc=efs_txn_key_busy(kv,c.receipt.key,c.receipt.klen);
        if(rc!=EFS_OK)return rc;''', '''        if(rc==EFS_OK)rc=efs_txn_key_busy(kv,c.receipt.key,c.receipt.klen);
        if(rc!=EFS_OK){
            fprintf(stderr,"k218-srv-receipt-busy seq=%llu shard=%u rc=%d\\n",(unsigned long long)q->id.seq,shard,rc);
            return rc;}''')

S = 'src/server/raft_host.c'
patch(S, '''    int rc = EFS_OK;
    for (unsigned i = 0; i < 2 && rc == EFS_OK; ++i)
        rc = host_read_index(h, groups[i], hint);
    if (rc == EFS_OK)
        rc = efs_meta_capture_mtime(h->kv, ino, now_ns(), u->mask, u->mtime,
                                    u->atime, host_txn_coord, h, plan);
''', '''    int rc = EFS_OK;
    const char *k218_step = "read-index";
    memset(&t, 0, sizeof(t));
    for (unsigned i = 0; i < 2 && rc == EFS_OK; ++i)
        rc = host_read_index(h, groups[i], hint);
    if (rc == EFS_OK) {
        k218_step = "capture";
        rc = efs_meta_capture_mtime(h->kv, ino, now_ns(), u->mask, u->mtime,
                                    u->atime, host_txn_coord, h, plan);
        if (rc == EFS_OK)
            k218_step = "execute";
    }
''')
patch(S, '''    host_txn_batch_drop(&ctx.batch);
    free(plan);''', '''    if (rc != EFS_OK)
        fprintf(stderr, "k218-srv-once seq=%llu ino=%llu step=%s rc=%d tx=%02x%02x%02x%02x%02x%02x%02x%02x\\n",
                (unsigned long long)q->id.seq, (unsigned long long)ino, k218_step, rc, t.bytes[0], t.bytes[1],
                t.bytes[2], t.bytes[3], t.bytes[4], t.bytes[5], t.bytes[6], t.bytes[7]);
    host_txn_batch_drop(&ctx.batch);
    free(plan);''')
patch(S, '''collect:
    if (rc == EFS_OK)
        rc = host_read_inode_lanes_covered(h, ino, &hint, (uint8_t)(1u << g));
    if (rc == EFS_OK)
        rc = efs_meta_apply_getattr(h->kv, ino, host_txn_coord, h, &st);
    set_inode_rc(out, rc, hint);''', '''collect:
    if (rc == EFS_OK)
        rc = host_read_inode_lanes_covered(h, ino, &hint, (uint8_t)(1u << g));
    if (rc == EFS_OK)
        rc = efs_meta_apply_getattr(h->kv, ino, host_txn_coord, h, &st);
    if (rc != EFS_OK)
        fprintf(stderr, "k218-srv-utimens seq=%llu ino=%llu rc=%d\\n", (unsigned long long)q->id.seq,
                (unsigned long long)ino, rc);
    set_inode_rc(out, rc, hint);''')

T = 'src/meta/txn.c'
# wave 182 and later: a refusal of the "once" check, before the compare
for once in ('''            int rc = prepare_once_check(kv, t, p, key, klen, op, pay + 9, en, pay + 9 + bytes, vn);
''', '''            int rc = prepare_once_check(kv, t, p, key, klen, EFS_TXN_DEL, NULL, 0, NULL, 0);
'''):
    if once in (tree / T).read_text():
        patch(T, once, once + '''            if (rc != EFS_OK)
                fprintf(stderr, "k218-apply-refused kind=once keykind=%u rc=%d tx=%02x%02x%02x%02x%02x%02x%02x%02x\\n",
                        klen > 2 ? key[2] : 0, rc, t->bytes[0], t->bytes[1], t->bytes[2], t->bytes[3], t->bytes[4],
                        t->bytes[5], t->bytes[6], t->bytes[7]);
''')
patch(T, '''        return efs_txn_prepare_excl_value(kv, t, p, key, klen, pay + 9,
                                          en, op, pay + 9 + bytes, vn);''', '''        int k218_rc = efs_txn_prepare_excl_value(kv, t, p, key, klen, pay + 9,
                                                 en, op, pay + 9 + bytes, vn);
        if (k218_rc != EFS_OK)
            fprintf(stderr, "k218-apply-refused kind=excl keykind=%u rc=%d tx=%02x%02x%02x%02x%02x%02x%02x%02x\\n",
                    klen > 2 ? key[2] : 0, k218_rc, t->bytes[0], t->bytes[1], t->bytes[2], t->bytes[3], t->bytes[4],
                    t->bytes[5], t->bytes[6], t->bytes[7]);
        return k218_rc;''')
patch(T, '''        return efs_txn_prepare_guard_value(kv, t, p, key, klen, pay + 4, en);''', '''        int k218_rc = efs_txn_prepare_guard_value(kv, t, p, key, klen, pay + 4, en);
        if (k218_rc != EFS_OK)
            fprintf(stderr, "k218-apply-refused kind=guard keykind=%u rc=%d tx=%02x%02x%02x%02x%02x%02x%02x%02x\\n",
                    klen > 2 ? key[2] : 0, k218_rc, t->bytes[0], t->bytes[1], t->bytes[2], t->bytes[3], t->bytes[4],
                    t->bytes[5], t->bytes[6], t->bytes[7]);
        return k218_rc;''')
if '#include <stdio.h>' not in (tree / T).read_text():
    patch(T, '#include <string.h>\n', '#include <stdio.h>\n#include <string.h>\n')
print('patched')
