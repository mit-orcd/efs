#ifndef EFS_DIRTY_RANGES_H
#define EFS_DIRTY_RANGES_H

#include "efs/fence_view.h"

/* Caller-locked D25 writer ownership: byte ranges, each with the authority epoch of the write that owns it. */
#define EFS_DIRTY_RANGE_MAX 32u
struct efs_dirty_ranges {
    uint64_t mutation;
    uint32_t chunk_size;
    uint32_t count;
    struct efs_fence_part ranges[EFS_DIRTY_RANGE_MAX];
};

static inline int efs_dirty_ranges_valid(const struct efs_dirty_ranges *r)
{
    if (!r || !r->chunk_size || r->count > EFS_DIRTY_RANGE_MAX)
        return EFS_ERR_INVAL;
    for (uint32_t i = 0; i < r->count; ++i) {
        const struct efs_fence_part *p = &r->ranges[i];
        if (!p->len || p->off >= r->chunk_size ||
            p->len > r->chunk_size - p->off)
            return EFS_ERR_INVAL;
        if (i) {
            const struct efs_fence_part *before = &r->ranges[i - 1];
            uint32_t end = before->off + before->len;
            if (end > p->off || (end == p->off && before->epoch == p->epoch))
                return EFS_ERR_INVAL;
        }
    }
    return EFS_OK;
}

/* Clear only the original ownership snapshot whose publication committed.
 * A later write, even of identical bytes/epoch, has a distinct mutation.
 * Concurrent changes stay owned for another flush; a clipped byte view is
 * not an acknowledgement token. Caller also verifies the PUT/REPORT identity. */
static inline int efs_dirty_ranges_ack(struct efs_dirty_ranges *current,
                                       const struct efs_dirty_ranges *snapshot)
{
    if (efs_dirty_ranges_valid(current) != EFS_OK ||
        efs_dirty_ranges_valid(snapshot) != EFS_OK)
        return EFS_ERR_INVAL;
    if (current->mutation != snapshot->mutation ||
        current->chunk_size != snapshot->chunk_size ||
        current->count != snapshot->count)
        return EFS_ERR_STALE;
    for (uint32_t i = 0; i < current->count; ++i)
        if (current->ranges[i].epoch != snapshot->ranges[i].epoch ||
            current->ranges[i].off != snapshot->ranges[i].off ||
            current->ranges[i].len != snapshot->ranges[i].len)
            return EFS_ERR_STALE;
    memset(current->ranges, 0, sizeof(current->ranges));
    current->count = 0;
    return EFS_OK;
}

#endif
