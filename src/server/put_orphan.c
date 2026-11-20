#include "server_internal.h"
#include "efs/put_upload.h"
#include "efs/put_ticket.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "efs/telemetry.h"

/* D31 + K13 + K133: delete one abandoned fragment of a retired REJECTED
 * ticket on this member (EFS_MSG_PUT_ORPHAN_DELETE). Order matters:
 *   1. the fragment is ours (nodes[fi]);
 *   2. the orphan record exists behind the stream's rejection floor (K139):
 *      the object was never published and never can be, and every ticket of
 *      the stream up to its seq is retired (retire_head works in order). The
 *      member proves it with ONE ReadIndex query per batch to the ticket's
 *      group (server_raft_host_put_orphan_proof), not one per record (the
 *      per-record read was K133's cost); a ticket without a record, or no
 *      answer, deletes nothing. A record never becomes live again, so the
 *      proof is as true after a leader change as before;
 *   3. this member durably seals the stream's sequence floor at the ticket's
 *      seq (put_fence.c), waiting for any guarded PUT in flight: no PUT of
 *      this ticket, or an earlier one of the stream, can land after it. A
 *      live client needs no revocation for that: its late PUT is refused;
 *   4. the stored record names this exact object and checksum. A different
 *      body under this name is never deleted or acknowledged.
 * OK means no copy remains here, durably (absent counts). */
static int put_orphan_check(struct efsd_server *s, uint32_t export_id, uint32_t fi,
                            const uint8_t *wire, struct efs_put_ticket *t)
{
    int rc = efs_put_ticket_decode(wire, EFS_PUT_TICKET_WIRE_LEN, t);
    if (rc != EFS_OK || export_id != 1 || fi >= EFS_NUM_FRAGMENTS)
        return EFS_ERR_INVAL;
    if (efs_ino_is_meta_table(t->ino) || t->nodes[fi] != s->id)
        return EFS_ERR_INVAL;
    return EFS_OK;
}

static int put_orphan_delete_one(struct efsd_server *s, uint32_t export_id, uint32_t fi,
                                 const struct efs_put_ticket *tp)
{
    const struct efs_put_ticket t = *tp;
    int rc = server_put_stream_seal(s, t.id.client_uuid, t.id.session_epoch,
                                efs_kv_lane_shard(t.ino, t.ci % EFS_META_LANES), t.id.seq);
    if (rc != EFS_OK)
        return rc;
    struct efs_export ex;
    memset(&ex, 0, sizeof(ex));
    ex.id = export_id;
    uint64_t saved = efs_tls_chunk_gen;
    efs_tls_chunk_gen = t.object;
    rc = server_delete_fragment_if_sum_deferred(s, &ex, t.ino, t.ci, fi, t.checksums[fi]);
    efs_tls_chunk_gen = saved;
    if (rc == EFS_ERR_EXIST)
        rc = EFS_ERR_PROTO; /* another body under this object: keep it, say so */
    /* Gone: drop the emptied chunk directories, as superseded GC does. */
    if (rc == EFS_OK)
        rc = server_gc_superseded_delete(s, export_id, t.ino, t.ci, fi, t.object,
                                         t.checksums[fi], 0);
    if (getenv("EFS_PUT_TICKET_DBG"))
        efs_telemetry_log(0, "put-orphan delete ino=%llu ci=%u fi=%u seq=%llu rc=%d\n",
                (unsigned long long)t.ino, t.ci, fi, (unsigned long long)t.id.seq, rc);
    return rc;
}

/* K133: the whole batch of one pass; each item is answered on its own. */
int server_put_orphan_delete(struct efsd_server *s, const uint8_t *body, uint32_t bytes,
                             struct efs_msg_put_orphan_delete_reply *reply)
{
    memset(reply, 0, sizeof(*reply));
    if (!s || !body || bytes < 8)
        return reply->rc = EFS_ERR_INVAL;
    uint32_t export_id = efs_put_upload_rd32(body), n = efs_put_upload_rd32(body + 4);
    if (!n || n > EFS_PUT_ORPHAN_DELETE_MAX || bytes != EFS_PUT_ORPHAN_DELETE_LEN(n))
        return reply->rc = EFS_ERR_INVAL;
    struct efs_put_ticket t[EFS_PUT_ORPHAN_DELETE_MAX];
    uint32_t fi[EFS_PUT_ORPHAN_DELETE_MAX], at[EFS_PUT_ORPHAN_DELETE_MAX], nq = 0;
    for (uint32_t i = 0; i < n; i++) {
        const uint8_t *item = body + 8 + i * EFS_PUT_ORPHAN_ITEM_LEN;
        fi[i] = efs_put_upload_rd32(item);
        reply->item_rc[i] = put_orphan_check(s, export_id, fi[i], item + 4, &t[i]);
        if (reply->item_rc[i] == EFS_OK) {
            at[nq++] = i;
            reply->item_rc[i] = EFS_ERR_STALE; /* until the orphan record is proven */
        }
    }
    uint64_t proven = 0;
    /* One query: the member asks t[at[0]]'s group only; the group answers INVAL for a mixed batch. */
    int prc = nq ? server_raft_host_put_orphan_proof(t, at, nq, &proven) : EFS_OK;
    for (uint32_t k = 0; k < nq; k++) {
        uint32_t i = at[k];
        if (prc != EFS_OK)
            reply->item_rc[i] = prc;
        else if (proven >> k & 1)
            reply->item_rc[i] = put_orphan_delete_one(s, export_id, fi[i], &t[i]);
    }
    /* One syncfs per filesystem makes the whole batch's unlinks durable (the
     * deletes above skipped their directory syncs): OK means durably gone. */
    int src = server_gc_sync_roots(s);
    for (uint32_t i = 0; src != EFS_OK && i < n; i++)
        if (reply->item_rc[i] == EFS_OK)
            reply->item_rc[i] = src;
    return reply->rc = EFS_OK;
}
