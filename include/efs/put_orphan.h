#ifndef EFS_PUT_ORPHAN_H
#define EFS_PUT_ORPHAN_H
#include "efs/put_ticket.h"

/* D31 collection of abandoned ticketed uploads (K13, K133). The group leader
 * walks its orphan ledger; for each record it has each member holding a
 * fragment delete it (checksum-guarded, durable), records the acknowledgements
 * in the group's log and retires the record only with every fragment
 * acknowledged. A body may be deleted only when ALL hold:
 *   1. the ticket is retired REJECTED with its orphan record: it can never
 *      be admitted, published or settled again, and every earlier ticket of
 *      its stream is retired (the stream's replay floor, written in order);
 *   2. the member holding the fragment sealed the stream's sequence floor at
 *      the ticket's seq (durably, after any guarded PUT in flight left), so
 *      no PUT of this ticket or an earlier one of the stream can land again,
 *      and the fragment still carries the ticket's checksum.
 * No session revocation is needed for a record of a live client: its late PUT
 * is refused by the floor. The D31 drain below keeps the revocation gate for
 * the tickets of a dead or departing client's stream that are not retired.
 * A member that is down or refuses keeps the record; nothing is ever
 * declared collected by age, absence or a quorum. */
/* One fragment to delete: fragment `fi` of the ticket `t`. */
struct efs_put_orphan_item {
    const struct efs_put_ticket *t;
    unsigned fi;
};
#define EFS_PUT_ORPHAN_BATCH_MAX 32u /* records per pass, items per member call, tickets per ACK entry */
struct efs_put_orphan_ops {
    void *ctx;
    /* Ask member `node` to delete the fragments of n <= EFS_PUT_ORPHAN_BATCH_MAX
     * items, in order (K133: highest seq of a stream first). rc[i] is OK only
     * when that member durably holds no copy of item i. A non-OK return means
     * no item is confirmed. */
    int (*delete_batch)(void *ctx, efs_node_id_t node, const struct efs_put_orphan_item *items,
                        unsigned n, int *rc);
    /* Commit the acknowledgements frags[i] of tickets[i] (n <= EFS_PUT_ORPHAN_BATCH_MAX)
     * as ONE entry of the group's log and wait for its local apply
     * (EFS_MD_CMD_PUT_ORPHAN_ACK). */
    int (*ack_batch)(void *ctx, const struct efs_put_ticket *const *tickets,
                     const uint32_t *frags, unsigned n);
    /* Nonzero: the delete calls of one round run on their own threads (the
     * ops must then be thread-safe); zero: one after the other. */
    int parallel;
};
struct efs_put_orphan_stats {
    uint64_t deleted;   /* fragments a member confirmed deleted */
    uint64_t failures;  /* member refusals/unreachable and failed ACKs */
    uint64_t collected; /* records retired */
};
/* One pass over n <= EFS_PUT_ORPHAN_BATCH_MAX scanned records (`acked` from
 * each record), in the order given: one delete call per member for all its
 * fragments, then one ACK entry for every record that made progress. Returns
 * OK, or the ACK's error when it was lost or refused (the deletes stand; a
 * later pass re-deletes, a no-op on an absent fragment, and acknowledges
 * again). Idempotent under retries, lost replies and leader changes: each
 * record's acknowledged mask is the only progress state. A record is retired
 * only with every fragment acknowledged. */
int efs_put_orphan_collect(struct efs_kv *, const struct efs_put_ticket *t, const uint32_t *acked,
                           unsigned n, const struct efs_put_orphan_ops *,
                           struct efs_put_orphan_stats *);

/* D31 revoked-stream drain, the group leader's half. A client that died (or
 * was fenced) before SETTLE leaves ADMITTED, REJECTED or PUBLISHED tickets in
 * its streams. The leader walks the anchored stream index; for a stream whose
 * owner's revocation it proved, it commits DRAIN commands
 * (efs_put_ticket_drain) that retire the stream into the orphan ledger, where
 * efs_put_orphan_collect reclaims the bodies. */
struct efs_put_drain_ops {
    void *ctx;
    /* As efs_put_orphan_ops.revoked: the completed global barrier. */
    int (*revoked)(void *ctx, const uint8_t uuid[EFS_OPID_UUID_LEN], uint32_t epoch);
    /* Commit EFS_MD_CMD_PUT_TICKET_DRAIN for the stream through its group's
     * log, wait for its local apply and return the apply verdict. */
    int (*drain)(void *ctx, const struct efs_put_stream *);
};
struct efs_put_drain_stats {
    uint64_t waiting;  /* streams whose revocation is not proven yet */
    uint64_t blocked;  /* DRAIN refused: K14 stage pending (or floor) */
    uint64_t commands; /* DRAIN commands committed */
    uint64_t drained;  /* streams emptied */
};
/* One indexed stream: revocation (fresh, then this replica's shard floor),
 * then at most `budget` DRAIN commands while the stream stays indexed and
 * each one makes progress. OK when the stream is empty; BUSY while it stays
 * (not revoked, a stage pending, or the budget spent); other errors as
 * returned. Progress lives in the log only: a new leader resumes from the
 * index, and a DRAIN committed twice is a no-op the second time. */
int efs_put_drain_stream(struct efs_kv *, const struct efs_put_stream *,
                         const struct efs_put_drain_ops *, uint32_t budget,
                         struct efs_put_drain_stats *);
/* K133: live record count of one anchor's ledger: kind 0 superseded GC records,
 * kind 1 abandoned-upload (orphan) records. Counted from the KV, never cached. */
int efs_ledger_count(struct efs_kv *, uint32_t anchor, int kind, uint64_t *n);
#endif
