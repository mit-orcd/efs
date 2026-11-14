/* D31 abandoned-upload collection step; see include/efs/put_orphan.h. */
#include "efs/put_orphan.h"
#include <pthread.h>
#include "efs/kv_key.h"
#include "efs/session.h"

#define PUT_ORPHAN_ROUND 8u /* member calls in flight at once */
struct member_call {
    const struct efs_put_orphan_ops *ops;
    efs_node_id_t node;
    struct efs_put_orphan_item call[EFS_PUT_ORPHAN_BATCH_MAX];
    unsigned from[EFS_PUT_ORPHAN_BATCH_MAX], c;
    int rc[EFS_PUT_ORPHAN_BATCH_MAX], crc;
};
static void *member_call_run(void *arg)
{
    struct member_call *x = arg;
    x->crc = x->ops->delete_batch(x->ops->ctx, x->node, x->call, x->c, x->rc);
    return NULL;
}
int efs_put_orphan_collect(struct efs_kv *kv, const struct efs_put_ticket *t, const uint32_t *acked,
                           unsigned n, const struct efs_put_orphan_ops *ops,
                           struct efs_put_orphan_stats *st)
{
    if (!kv || !t || !acked || !ops || !ops->delete_batch || !ops->ack_batch || !st ||
        !n || n > EFS_PUT_ORPHAN_BATCH_MAX)
        return EFS_ERR_INVAL;
    struct efs_put_orphan_item item[EFS_PUT_ORPHAN_BATCH_MAX * EFS_NUM_FRAGMENTS];
    unsigned rec[EFS_PUT_ORPHAN_BATCH_MAX * EFS_NUM_FRAGMENTS], m = 0;
    uint32_t done[EFS_PUT_ORPHAN_BATCH_MAX] = {0};
    for (unsigned i = 0; i < n; i++) {
        if (acked[i] >= EFS_PUT_ORPHAN_ALL)
            return EFS_ERR_INVAL;
        for (unsigned fi = 0; fi < EFS_NUM_FRAGMENTS; fi++) {
            efs_node_id_t node = t[i].nodes[fi];
            if (acked[i] & (1u << fi))
                continue;
            if (!node || node > EFS_MAX_NODES)
                return EFS_ERR_PROTO;
            item[m] = (struct efs_put_orphan_item){&t[i], fi};
            rec[m++] = i;
        }
    }
    /* One call per member, its items in record order. The calls of a round go out
     * together when the ops say so (K133: a member's call is dominated by its
     * syncfs, so three sequential calls cost three of them). */
    uint8_t taken[EFS_PUT_ORPHAN_BATCH_MAX * EFS_NUM_FRAGMENTS] = {0};
    for (unsigned a = 0; a < m;) {
        struct member_call mc[PUT_ORPHAN_ROUND];
        unsigned nc = 0;
        for (; a < m && nc < PUT_ORPHAN_ROUND; a++) {
            if (taken[a])
                continue;
            struct member_call *x = &mc[nc++];
            x->ops = ops;
            x->node = item[a].t->nodes[item[a].fi];
            x->c = 0;
            for (unsigned b = a; b < m && x->c < EFS_PUT_ORPHAN_BATCH_MAX; b++) {
                if (taken[b] || item[b].t->nodes[item[b].fi] != x->node)
                    continue;
                taken[b] = 1;
                x->call[x->c] = item[b];
                x->from[x->c++] = b;
            }
        }
        pthread_t th[PUT_ORPHAN_ROUND];
        uint8_t spawned[PUT_ORPHAN_ROUND] = {0};
        if (ops->parallel)
            for (unsigned k = 1; k < nc; k++)
                spawned[k] = pthread_create(&th[k], NULL, member_call_run, &mc[k]) == 0;
        for (unsigned k = 0; k < nc; k++)
            if (!spawned[k])
                member_call_run(&mc[k]);
        for (unsigned k = 0; k < nc; k++) {
            if (spawned[k])
                pthread_join(th[k], NULL);
            for (unsigned j = 0; j < mc[k].c; j++) {
                if (mc[k].crc == EFS_OK && mc[k].rc[j] == EFS_OK) {
                    done[rec[mc[k].from[j]]] |= 1u << mc[k].call[j].fi;
                    st->deleted++;
                } else
                    st->failures++;
            }
        }
    }
    const struct efs_put_ticket *tk[EFS_PUT_ORPHAN_BATCH_MAX];
    uint32_t frags[EFS_PUT_ORPHAN_BATCH_MAX];
    unsigned r = 0;
    for (unsigned i = 0; i < n; i++)
        if (done[i]) {
            tk[r] = &t[i];
            frags[r++] = done[i];
        }
    if (!r)
        return EFS_OK;
    int rc = ops->ack_batch(ops->ctx, tk, frags, r);
    if (rc != EFS_OK) {
        /* Lost or refused: the deletes stand; a later pass re-deletes
         * (a no-op on an absent fragment) and acknowledges again. */
        st->failures++;
        return rc;
    }
    for (unsigned i = 0; i < r; i++)
        if (efs_put_ticket_orphan_get(kv, tk[i], NULL) == EFS_ERR_NOT_FOUND)
            st->collected++;
    return EFS_OK;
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
