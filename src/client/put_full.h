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
    uint8_t said;      /* the mount logged it full and has seen no room since */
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
    /* atomic: put_full_accepted() peeks at it without the lock */
    __atomic_store_n(&m->last_ms, now, __ATOMIC_RELAXED);
    return rose;
}

/* Full for good as far as a waiter can tell: nothing is pending there, or
 * nothing was reclaimed for `quiet`. */
static inline int put_full_final(const struct put_full_member *m, uint64_t now,
                                 uint64_t recent, uint64_t quiet)
{
    return put_full_refusing(m, now, recent) && (!m->wait || now - m->since_ms >= quiet);
}

/* The pause between two asks of a full member: a PUT's quota resend, and the
 * write() calls answered from the remembered verdict. */
#define PUT_FULL_ASK_MS 50u

/* While the verdict stands one caller at a time asks, one per `interval`; the
 * rest are answered from memory. One for the mount, so also at most one per
 * member. Zeroed: nothing asked yet. The caller serialises access. */
struct put_full_ask {
    uint64_t last_ms; /* the latest claim */
    uint8_t out;      /* that claimant has not ended its ask */
};

/* 1: answer from memory. 0: ask; with `claim` the caller now holds the ask. A
 * claim held for `recent` is taken for lost. */
static inline int put_full_ask_begin(struct put_full_ask *a, uint64_t now,
                                     uint64_t interval, uint64_t recent, int claim)
{
    if (a->last_ms && now - a->last_ms < (a->out ? recent : interval))
        return 1;
    if (claim) {
        a->last_ms = now;
        a->out = 1;
    }
    return 0;
}

/* write.c: the verdict is final and no chunk can be placed: not on three
 * members that take it, nor on two with the third down. An answer that is not
 * final says nothing about a failure with another cause. */
int efs_client_put_cluster_full(void);

/* write.c, for one call's own window. `mark` is efs_client_put_refused() at
 * its begin. 1 when a PUT was refused as full since, no chunk was stored after
 * the latest refusal, and by the latest answers none can be placed. */
uint64_t efs_client_put_refused(void);
int efs_client_put_full_since(uint64_t mark);

/* write.c: 1 when this write() is to be answered ENOSPC without sending: the
 * verdict stands (no chunk can be placed even counting only final verdicts) and
 * another write() asks or has just asked. With `claim`, a 0 under a standing
 * verdict makes this thread the asker until efs_client_put_full_asked(). */
int efs_client_put_full_ask(int claim);
void efs_client_put_full_asked(void);

#endif
