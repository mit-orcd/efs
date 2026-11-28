#ifndef EFS_CLIENT_PUT_FULL_H
#define EFS_CLIENT_PUT_FULL_H

#include "efs/protocol.h"

/* K176: what one member last said about being full, from its PUT replies. Pure:
 * the caller passes the monotonic time and serialises access. Zero one to
 * clear it (an accepted fragment does). */
struct put_full_member {
    uint64_t last_ms;  /* the latest refusal as full; 0 none since an accept */
    uint64_t since_ms; /* the first refusal, or the last rise of `high` */
    uint64_t high;     /* the most the member has reported as reclaimed */
    uint8_t wait;      /* its latest `wait` */
};

/* The latest answer is "full". One older than `recent` says nothing now. */
static inline int put_full_refusing(const struct put_full_member *m, uint64_t now,
                                    uint64_t recent)
{
    return m->last_ms && now - m->last_ms < recent;
}

/* Record a refusal. 1 when room was reclaimed since the previous ones: the
 * member is progressing, and its verdict starts again. A restarted member
 * counts from below `high` and rises only past it; an accept, or `recent`
 * without a refusal, starts afresh. */
static inline int put_full_note(struct put_full_member *m, const struct efs_put_full *a,
                                uint64_t now, uint64_t recent)
{
    int fresh = !put_full_refusing(m, now, recent);
    int rose = !fresh && a->reclaimed > m->high;
    if (fresh || rose)
        m->high = a->reclaimed;
    if (fresh || rose || (a->wait && !m->wait))
        m->since_ms = now;
    m->wait = a->wait;
    m->last_ms = now;
    return rose;
}

/* Full for good as far as a waiter can tell: nothing is pending there, or
 * nothing was reclaimed for `quiet`. */
static inline int put_full_final(const struct put_full_member *m, uint64_t now,
                                 uint64_t recent, uint64_t quiet)
{
    return put_full_refusing(m, now, recent) && (!m->wait || now - m->since_ms >= quiet);
}

/* write.c: some member's latest answer is "full" and fewer than a stripe's
 * worth of the other members are up: no chunk can be placed. */
int efs_client_put_cluster_full(void);

#endif
