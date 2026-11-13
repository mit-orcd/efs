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
 *   2. the collector (the group's leader) read the orphan record behind the
 *      stream's rejection floor: the object was never published and never
 *      can be, and every ticket of the stream up to its seq is retired
 *      (retire_head works in order). A record never becomes live again, so
 *      a request from a leader whose view is old is as true as a fresh
 *      one; this member does not re-read the record (it used to, by a
 *      ReadIndex on its own replica, and refused STALE on a miss: K133);
 *   3. this member durably seals the stream's sequence floor at the ticket's
 *      seq (put_fence.c), waiting for any guarded PUT in flight: no PUT of
 *      this ticket, or an earlier one of the stream, can land after it. A
 *      live client needs no revocation for that: its late PUT is refused;
 *   4. the stored record names this exact object and checksum. A different
 *      body under this name is never deleted or acknowledged.
 * OK means no copy remains here, durably (absent counts). */
int server_put_orphan_delete(struct efsd_server *s, const uint8_t *body, uint32_t bytes)
{
    struct efs_put_ticket t;
    if (!s || !body || bytes != EFS_PUT_ORPHAN_DELETE_LEN)
        return EFS_ERR_INVAL;
    uint32_t export_id = efs_put_upload_rd32(body), fi = efs_put_upload_rd32(body + 4);
    int rc = efs_put_ticket_decode(body + 8, EFS_PUT_TICKET_WIRE_LEN, &t);
    if (rc != EFS_OK || export_id != 1 || fi >= EFS_NUM_FRAGMENTS)
        return EFS_ERR_INVAL;
    if (efs_ino_is_meta_table(t.ino) || t.nodes[fi] != s->id)
        return EFS_ERR_INVAL;
    rc = server_put_stream_seal(s, t.id.client_uuid, t.id.session_epoch,
                                efs_kv_lane_shard(t.ino, t.ci % EFS_META_LANES), t.id.seq);
    if (rc != EFS_OK)
        return rc;
    struct efs_export ex;
    memset(&ex, 0, sizeof(ex));
    ex.id = export_id;
    uint64_t saved = efs_tls_chunk_gen;
    efs_tls_chunk_gen = t.object;
    rc = server_delete_fragment_if_sum(s, &ex, t.ino, t.ci, fi, t.checksums[fi]);
    efs_tls_chunk_gen = saved;
    if (rc == EFS_ERR_EXIST)
        rc = EFS_ERR_PROTO; /* another body under this object: keep it, say so */
    /* Gone: drop the emptied chunk directories, as superseded GC does. */
    if (rc == EFS_OK)
        rc = server_gc_superseded_delete(s, export_id, t.ino, t.ci, fi, t.object,
                                         t.checksums[fi], 1);
    if (getenv("EFS_PUT_TICKET_DBG"))
        efs_telemetry_log(0, "put-orphan delete ino=%llu ci=%u fi=%u seq=%llu rc=%d\n",
                (unsigned long long)t.ino, t.ci, fi, (unsigned long long)t.id.seq, rc);
    return rc;
}
