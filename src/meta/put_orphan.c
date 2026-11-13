/* D31 abandoned-upload collection step; see include/efs/put_orphan.h. */
#include "efs/put_orphan.h"
#include "efs/kv_key.h"
#include "efs/session.h"

int efs_put_orphan_collect(struct efs_kv *kv, const struct efs_put_ticket *t, uint32_t acked,
                           const struct efs_put_orphan_ops *ops, uint64_t *skip,
                           struct efs_put_orphan_stats *st)
{
    if (!kv || !t || !ops || !ops->delete_fragment || !ops->ack || !st ||
        acked >= EFS_PUT_ORPHAN_ALL)
        return EFS_ERR_INVAL;
    int rc;
    uint32_t done = 0;
    for (unsigned fi = 0; fi < EFS_NUM_FRAGMENTS; fi++) {
        uint32_t bit = 1u << fi;
        efs_node_id_t node = t->nodes[fi];
        if (acked & bit)
            continue;
        if (!node || node > EFS_MAX_NODES)
            return EFS_ERR_PROTO;
        if (skip && (*skip & (1ull << (node - 1))))
            continue;
        rc = ops->delete_fragment(ops->ctx, t, fi);
        if (rc == EFS_OK) {
            done |= bit;
            st->deleted++;
            continue;
        }
        st->failures++;
        /* Unreachable: do not wait on it again this pass. */
        if (skip && (rc == EFS_ERR_IO || rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY))
            *skip |= 1ull << (node - 1);
    }
    if (!done)
        return EFS_ERR_BUSY;
    rc = ops->ack(ops->ctx, t, done);
    if (rc != EFS_OK) {
        /* Lost or refused: the deletes stand; a later pass re-deletes
         * (a no-op on an absent fragment) and acknowledges again. */
        st->failures++;
        return rc == EFS_ERR_IO || rc == EFS_ERR_NOMEM ? rc : EFS_ERR_BUSY;
    }
    rc = efs_put_ticket_orphan_get(kv, t, NULL);
    if (rc == EFS_ERR_NOT_FOUND) {
        st->collected++;
        return EFS_OK;
    }
    return rc == EFS_OK ? EFS_ERR_BUSY : rc;
}

int efs_put_drain_stream(struct efs_kv *kv, const struct efs_put_stream *s,
                         const struct efs_put_drain_ops *ops, uint32_t budget,
                         struct efs_put_drain_stats *st)
{
    if (!kv || !s || !ops || !ops->revoked || !ops->drain || !st || !budget)
        return EFS_ERR_INVAL;
    int rc = efs_put_ticket_stream_live(kv, s);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    if (rc == EFS_OK)
        rc = ops->revoked(ops->ctx, s->uuid, s->epoch);
    if (rc == EFS_OK)
        rc = efs_session_local_revoked(kv, s->shard, s->uuid, s->epoch);
    if (rc != EFS_OK) {
        if (rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_FOUND) {
            st->waiting++;
            return EFS_ERR_BUSY;
        }
        return rc;
    }
    for (uint32_t i = 0; i < budget; i++) {
        rc = ops->drain(ops->ctx, s);
        if (rc != EFS_OK) {
            if (rc == EFS_ERR_BUSY)
                st->blocked++;
            return rc;
        }
        st->commands++;
        rc = efs_put_ticket_stream_live(kv, s);
        if (rc == EFS_ERR_NOT_FOUND) {
            st->drained++;
            return EFS_OK;
        }
        if (rc != EFS_OK)
            return rc;
    }
    return EFS_ERR_BUSY;
}

/* K133: live ledger size, counted from the KV (the stored counters were a cycle
 * snapshot and an apply-side watermark that only overshoots). */
static int count_cb(void *user, const uint8_t *key, uint32_t kl, const uint8_t *val, uint32_t vl)
{
    (void)key; (void)kl; (void)val; (void)vl;
    (*(uint64_t *)user)++;
    return 0;
}
int efs_ledger_count(struct efs_kv *kv, uint32_t anchor, int kind, uint64_t *n)
{
    uint8_t prefix[EFS_KV_KEY_MAX];
    uint32_t plen = 3;
    if (!kv || !n)
        return EFS_ERR_INVAL;
    *n = 0;
    if (kind)
        efs_put_ticket_orphan_prefix(anchor, prefix);
    else if (efs_kv_key_gc_prefix(anchor, prefix, &plen) != EFS_OK)
        return EFS_ERR_INVAL;
    int rc = efs_kv_scan_prefix(kv, prefix, plen, count_cb, n);
    return rc < 0 ? rc : EFS_OK;
}
