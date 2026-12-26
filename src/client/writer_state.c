#include "client_internal.h"
#include "efs/writer_state.h"
#include <string.h>


int efs_writer_state_free(struct efs_writer_state *state)
{
    if (!state)
        return EFS_OK;
    if (efs_writer_state_owned(state))
        return EFS_ERR_BUSY;
    efs_buf_metadata_free(state, sizeof(*state));
    return EFS_OK;
}
int efs_writer_state_report(struct efs_writer_state *state,
                             uint64_t object_generation, uint64_t snapshot_sequence,
                             int verdict)
{
    if (!state || !state->has_publication)
        return EFS_ERR_INVAL;
    if (!state->publication_ready)
        return EFS_ERR_BUSY;
    if (efs_dirty_ranges_valid(&state->after_publication)!=EFS_OK ||
        state->after_publication.chunk_size!=state->ranges.bytes.chunk_size ||
        state->after_publication.mutation!=state->ranges.bytes.mutation)
        return EFS_ERR_INVAL;
    int rc = efs_writer_publication_complete(&state->ranges, &state->publication,
                                              object_generation, snapshot_sequence, verdict);
    /* A matching committed old publication is finished even if a concurrent
     * rewrite prevents clearing ownership. Its newer bytes need a new PUT. */
    if ((rc == EFS_OK || rc == EFS_ERR_STALE) && verdict == EFS_OK &&
        state->ranges.ino == state->publication.plan.ino &&
        state->ranges.generation == state->publication.plan.generation &&
        state->ranges.chunk_index == state->publication.plan.chunk_index &&
        object_generation == state->publication.object_generation &&
        snapshot_sequence == state->publication.snapshot_sequence) {
        state->ranges.bytes=state->after_publication;
        memset(&state->after_publication,0,sizeof(state->after_publication));
        state->has_publication = 0;
        state->publication_ready = 0;
        memset(&state->publication, 0, sizeof(state->publication));
    }
    return rc;
}
