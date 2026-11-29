#include "append_queue.h"
#include <string.h>

/* Caller holds q->mu. */
static uint64_t aq_now(const struct efs_aq *q)
{
    struct timespec ts;
    if (q->clock)
        return q->clock();
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

/* Drop the entries of `ino` (all inodes when 0) that were not heard from within
 * the lease. Caller holds q->mu. */
static void aq_expire(struct efs_aq *q, efs_ino_t ino, uint64_t now)
{
    for (unsigned i = 0; i < EFS_AQ_MAX && q->n; i++) {
        struct efs_aq_entry *e = &q->e[i];
        if (e->used && (!ino || e->ino == ino) && now > e->last_ms + EFS_AQ_LEASE_MS) {
            e->used = 0;
            q->n--;
        }
    }
}

static struct efs_aq_entry *aq_find(struct efs_aq *q, efs_ino_t ino, const uint8_t *uuid)
{
    for (unsigned i = 0; i < EFS_AQ_MAX; i++)
        if (q->e[i].used && q->e[i].ino == ino && !memcmp(q->e[i].uuid, uuid, EFS_AQ_UUID))
            return &q->e[i];
    return NULL;
}

int efs_aq_state(struct efs_aq *q, efs_ino_t ino, const uint8_t *uuid)
{
    int st = EFS_AQ_NONE;
    pthread_mutex_lock(&q->mu);
    uint64_t now = aq_now(q);
    if (q->n) {
        struct efs_aq_entry *me = NULL, *head = NULL;
        /* Expire before considering a slot, so a stale head cannot hide its
         * live successor. As in aq_expire, inode zero expires all inodes. */
        for (unsigned i = 0; i < EFS_AQ_MAX; i++) {
            struct efs_aq_entry *e = &q->e[i];
            if (!e->used)
                continue;
            if ((!ino || e->ino == ino) && now > e->last_ms + EFS_AQ_LEASE_MS) {
                e->used = 0;
                q->n--;
                continue;
            }
            if (e->ino != ino)
                continue;
            if (!me && !memcmp(e->uuid, uuid, EFS_AQ_UUID))
                me = e;
            if (!head || e->arrival < head->arrival)
                head = e;
        }
        st = !head ? EFS_AQ_NONE : !me ? EFS_AQ_ABSENT : me == head ? EFS_AQ_HEAD : EFS_AQ_BEHIND;
    }
    pthread_mutex_unlock(&q->mu);
    return st;
}

int efs_aq_join(struct efs_aq *q, efs_ino_t ino, const uint8_t *uuid)
{
    int rc = 0;
    pthread_mutex_lock(&q->mu);
    uint64_t now = aq_now(q);
    struct efs_aq_entry *e = aq_find(q, ino, uuid);
    if (!e) {
        if (q->n == EFS_AQ_MAX)
            aq_expire(q, 0, now);
        for (unsigned i = 0; i < EFS_AQ_MAX && !e; i++)
            if (!q->e[i].used)
                e = &q->e[i];
        if (e) {
            e->used = 1;
            e->ino = ino;
            memcpy(e->uuid, uuid, EFS_AQ_UUID);
            e->arrival = q->next++;
            q->n++;
        }
    }
    if (e)
        e->last_ms = now;
    else
        rc = -1;
    pthread_mutex_unlock(&q->mu);
    return rc;
}

void efs_aq_leave(struct efs_aq *q, efs_ino_t ino, const uint8_t *uuid)
{
    pthread_mutex_lock(&q->mu);
    struct efs_aq_entry *e = q->n ? aq_find(q, ino, uuid) : NULL;
    if (e) {
        e->used = 0;
        q->n--;
    }
    pthread_mutex_unlock(&q->mu);
}

unsigned efs_aq_len(struct efs_aq *q, efs_ino_t ino)
{
    unsigned n = 0;
    pthread_mutex_lock(&q->mu);
    uint64_t now = aq_now(q);
    aq_expire(q, ino, now);
    for (unsigned i = 0; i < EFS_AQ_MAX; i++)
        n += q->e[i].used && q->e[i].ino == ino;
    pthread_mutex_unlock(&q->mu);
    return n;
}
