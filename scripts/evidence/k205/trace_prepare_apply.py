#!/usr/bin/env python3
"""python3 trace_prepare_apply.py <tree> [--no-close-check]: log, on each member, the verdict of every exact-value
PREPARE of a lane row it applies. Evidence runs only; never commit the result.
  k205-apply prepare kind= lane= group= coord_group= rc= tx=     kind: include/efs/txn.h (7 exact value, 14 its
  "once" form); group: the lane's metadata group; coord_group: the group that holds the transaction's verdict
and what a member answered to a forwarded PREPARE whose sender had closed (a held copy that was dispatched):
  k205-late answer rc= tx=
--no-close-check also removes handler.c's refusal of a forwarded PREPARE whose sender closed, which only narrows, so a
held copy is dispatched and what refuses it at apply can be seen.
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])
txn = tree / 'src/meta/txn.c'
text = txn.read_text()
old = '''int efs_txn_apply_prepare(struct efs_kv *kv, int kind, const struct efs_txid *t,
                          const struct efs_txn_parts *p, const uint8_t *key,
                          uint32_t klen, const uint8_t *pay, uint32_t plen)
{'''
assert text.count(old) == 1, 'apply anchor'
text = text.replace(old, old.replace('int efs_txn_apply_prepare', 'static int k205_apply_inner')) + '''
int efs_txn_apply_prepare(struct efs_kv *kv, int kind, const struct efs_txid *t,
                          const struct efs_txn_parts *p, const uint8_t *key,
                          uint32_t klen, const uint8_t *pay, uint32_t plen)
{
    int rc = k205_apply_inner(kv, kind, t, p, key, klen, pay, plen);
    if ((kind == EFS_TXN_EXCL_VALUE || kind == EFS_TXN_EXCL_VALUE_ONCE) && klen == 20 && key[2] == EFS_KV_KIND_LANE)
        efs_telemetry_log(0, "k205-apply prepare kind=%d lane=%u group=%d coord_group=%d rc=%d tx=%016llx%016llx\\n",
                          kind, key[19], (int)efs_raft_shard_group(key_shard(key)),
                          parts_ok(p) ? (int)efs_raft_shard_group(efs_txn_coordinator(t, p)) : -1, rc,
                          (unsigned long long)efs_load_be64(t->bytes), (unsigned long long)efs_load_be64(t->bytes + 8));
    return rc;
}
'''
txn.write_text(text)
print('traced', txn)
handler = tree / 'src/server/handler.c'
text = handler.read_text()
old = '''            if (payload_len >= 1)
                server_raft_host_submit(payload, payload_len, &r);
            else
                server_raft_host_mkfs(&r);
'''
assert text.count(old) == 1, 'handler anchor'
handler.write_text(text.replace(old, old + '''            if (tx && efs_conn_peer_closed(conn))
                efs_telemetry_log(0, "k205-late answer rc=%d tx=%016llx%016llx\\n", r.rc,
                        (unsigned long long)efs_load_be64(tx), (unsigned long long)efs_load_be64(tx + 8));
'''))
if sys.argv[2:] == ['--no-close-check']:
    text = handler.read_text()
    old = 'if (tx && efs_conn_peer_closed(conn)) {'
    assert text.count(old) == 1, old
    handler.write_text(text.replace(old, 'if (tx && efs_conn_peer_closed(conn) && !payload_len) {'))
    print('close check removed', handler)
