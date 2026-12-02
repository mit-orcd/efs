#ifndef EFS_CLIENT_DELEGATION_WAIT_H
#define EFS_CLIENT_DELEGATION_WAIT_H

#include "progress.h"
#include "efs/delegation.h"

/* A revision also moves on competing requests and failures. Renew the
 * caller only for completed work in the first recall it is waiting on. */
struct recall_wait {
    efs_ino_t ino;
    uint64_t generation, grant;
    uint32_t published;
};

static inline void recall_wait_observe(struct efs_wait *w, struct recall_wait *seen,
                                efs_ino_t ino, uint64_t generation, uint64_t grant,
                                unsigned phase, uint32_t published)
{
    if (!grant || (phase != EFS_DELEG_RECALL && phase != EFS_DELEG_PAUSING))
        return;
    if (!seen->grant) {
        seen->ino = ino;
        seen->generation = generation;
        seen->grant = grant;
        seen->published = published;
    } else if (seen->ino == ino && seen->generation == generation &&
               seen->grant == grant && seen->published != published) {
        efs_wait_moved(w, efs_wait_now_ms());
        seen->published = published;
    }
}

#endif
