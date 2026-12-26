#ifndef EFS_WRITER_RANGES_H
#define EFS_WRITER_RANGES_H

#include "efs/dirty_ranges.h"
#include "efs/protocol.h"

/* The state one publication of a chunk's owned ranges keeps until its REPORT. Caller-locked. */
struct efs_writer_ranges {
    efs_ino_t ino;
    uint64_t generation;
    uint64_t observed_epoch;
    uint32_t chunk_index;
    struct efs_dirty_ranges bytes;
};
struct efs_writer_plan {
    efs_ino_t ino;
    uint64_t generation;
    uint64_t publish_epoch;
    uint32_t chunk_index;
    int base_absent; /* zero image + expected object generation zero */
    int base_bound; /* GETCHUNKS captured exact CAS identity */
    uint64_t base_generation, base_sequence;
    uint64_t cache_sequence; /* cache snapshot identity, zero outside cache */
    uint32_t base_delta_count;
    struct efs_dirty_ranges original;
    struct efs_dirty_ranges surviving;
};

/* Caller first matches the committed PUT/REPORT object and snapshot sequence.
 * A clipped view is never the acknowledgement token. A later mutation, even
 * at the same authority epoch, prevents the old plan clearing its ownership. */
static inline int efs_writer_ranges_ack(struct efs_writer_ranges *writer,
                                         const struct efs_writer_plan *plan)
{
    if (!writer || !plan)
        return EFS_ERR_INVAL;
    if (writer->ino != plan->ino || writer->generation != plan->generation ||
        writer->chunk_index != plan->chunk_index)
        return EFS_ERR_STALE;
    return efs_dirty_ranges_ack(&writer->bytes, &plan->original);
}

/* A successful PUT alone cannot release bytes. Keep its object and snapshot
 * sequence attached to the immutable original ownership until REPORT commits. */
struct efs_writer_publication {
    struct efs_writer_plan plan;
    uint64_t object_generation;
    uint64_t snapshot_sequence;
    struct efs_opid result_id;
    uint64_t result_size;
    uint8_t result_digest[EFS_HASH_SIZE];
    int result_bound; /* immutable RPC intent, bound after PUT and before send */
    /* Exact completed PUT. Charged with the
     * writer sidecar; mutable cache placement cannot rewrite a retry. */
    struct efs_chunk_rec put_result;
};
/* Clipping can only remove owned bytes. A token must never manufacture
 * ranges in holes, change their admission ages, or name a future epoch. */
static inline int efs_writer_plan_valid(const struct efs_writer_plan *plan)
{
    if (!plan || !plan->ino || !plan->generation ||
        (plan->base_absent != 0 && plan->base_absent != 1) ||
        (plan->base_bound != 0 && plan->base_bound != 1) ||
        plan->base_delta_count > EFS_CHUNK_DELTA_MAX ||
        plan->base_generation == EFS_CHUNK_BASE_UNCOND ||
        (plan->base_absent && (plan->base_generation || plan->base_sequence || plan->base_delta_count)) ||
        (!plan->base_bound && (plan->base_generation || plan->base_sequence || plan->base_delta_count)) ||
        efs_dirty_ranges_valid(&plan->original) != EFS_OK ||
        efs_dirty_ranges_valid(&plan->surviving) != EFS_OK ||
        plan->original.chunk_size != plan->surviving.chunk_size ||
        plan->original.mutation != plan->surviving.mutation)
        return EFS_ERR_INVAL;
    for (uint32_t i = 0; i < plan->original.count; ++i)
        if (plan->original.ranges[i].epoch > plan->publish_epoch)
            return EFS_ERR_INVAL;
    for (uint32_t i = 0; i < plan->surviving.count; ++i) {
        const struct efs_fence_part *part = &plan->surviving.ranges[i];
        int owned = 0;
        for (uint32_t j = 0; j < plan->original.count; ++j) {
            const struct efs_fence_part *source = &plan->original.ranges[j];
            if (part->epoch == source->epoch && part->off >= source->off &&
                part->off + part->len <= source->off + source->len) {
                owned = 1;
                break;
            }
        }
        if (!owned)
            return EFS_ERR_INVAL;
    }
    return EFS_OK;
}

static inline int efs_writer_publication_complete(
    struct efs_writer_ranges *writer, const struct efs_writer_publication *publication,
    uint64_t committed_object, uint64_t committed_sequence, int verdict)
{
    if (!writer || !publication || !publication->object_generation ||
        !publication->snapshot_sequence ||
        efs_writer_plan_valid(&publication->plan) != EFS_OK)
        return EFS_ERR_INVAL;
    if (verdict != EFS_OK)
        return verdict;
    if (committed_object != publication->object_generation ||
        committed_sequence != publication->snapshot_sequence)
        return EFS_ERR_STALE;
    int rc = efs_writer_ranges_ack(writer, &publication->plan);
    if ((rc == EFS_OK || rc == EFS_ERR_STALE) &&
        writer->ino == publication->plan.ino &&
        writer->generation == publication->plan.generation &&
        writer->chunk_index == publication->plan.chunk_index &&
        writer->observed_epoch < publication->plan.publish_epoch)
        writer->observed_epoch = publication->plan.publish_epoch;
    return rc;
}

#endif
