/* K142: the leader-local ordered wait of appenders (src/server/append_queue.c).
 * Deterministic: the clock is a parameter, nothing sleeps. A later waiter is
 * never the head while an earlier one is queued; an entry leaves on grant or
 * on an expired lease without disturbing the order of the others; the table
 * is bounded and a full table queues nobody. */
#include "append_queue.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint64_t fake;
static uint64_t tick(void) { return fake; }
static struct efs_aq q = EFS_AQ_INIT;
/* calls take the time from the queue's own clock, read under its mutex */
#define AT(x) (fake = (x))
static const uint8_t *id(int k)
{
    static uint8_t u[64][EFS_AQ_UUID];
    memset(u[k], 0, EFS_AQ_UUID);
    u[k][0] = (uint8_t)(k + 1);
    return u[k];
}

int main(void)
{
    uint64_t t = 1000;
    q.clock = tick;
    /* The lease is more than ten of the client's longest poll gaps (its backoff caps at 64 ms,
     * append.c): a live waiter must never lose its place between two polls. */
    assert(EFS_AQ_LEASE_MS >= 10 * 64);
    /* empty: nobody is ahead of anybody */
    assert((AT(t), efs_aq_state(&q, 7, id(0))) == EFS_AQ_NONE);
    /* arrival order is queue order, whatever the order of later polls */
    for (int k = 0; k < 8; k++) assert((AT(t + k), efs_aq_join(&q, 7, id(k))) == 0);
    assert((AT(t + 8), efs_aq_len(&q, 7)) == 8);
    assert((AT(t + 8), efs_aq_state(&q, 7, id(0))) == EFS_AQ_HEAD);
    for (int k = 1; k < 8; k++) assert((AT(t + 8), efs_aq_state(&q, 7, id(k))) == EFS_AQ_BEHIND);
    assert((AT(t + 8), efs_aq_state(&q, 7, id(9))) == EFS_AQ_ABSENT);
    /* a poll refreshes in place and never moves an entry */
    for (int k = 7; k >= 0; k--) assert((AT(t + 20), efs_aq_join(&q, 7, id(k))) == 0);
    assert((AT(t + 20), efs_aq_len(&q, 7)) == 8);
    assert((AT(t + 20), efs_aq_state(&q, 7, id(0))) == EFS_AQ_HEAD);
    assert((AT(t + 20), efs_aq_state(&q, 7, id(1))) == EFS_AQ_BEHIND);
    /* another inode has its own queue */
    assert((AT(t + 20), efs_aq_state(&q, 8, id(0))) == EFS_AQ_NONE);
    assert((AT(t + 20), efs_aq_join(&q, 8, id(5))) == 0);
    assert((AT(t + 20), efs_aq_state(&q, 8, id(5))) == EFS_AQ_HEAD);
    assert((AT(t + 20), efs_aq_state(&q, 7, id(5))) == EFS_AQ_BEHIND);
    efs_aq_leave(&q, 8, id(5));
    assert((AT(t + 20), efs_aq_state(&q, 8, id(5))) == EFS_AQ_NONE);
    /* grant in order: each leave promotes exactly the next arrival */
    for (int k = 0; k < 7; k++) {
        assert((AT(t + 21), efs_aq_state(&q, 7, id(k))) == EFS_AQ_HEAD);
        assert((AT(t + 21), efs_aq_state(&q, 7, id(k + 1))) == EFS_AQ_BEHIND);
        efs_aq_leave(&q, 7, id(k));
        assert((AT(t + 21), efs_aq_state(&q, 7, id(k))) == (EFS_AQ_ABSENT));
    }
    assert((AT(t + 21), efs_aq_state(&q, 7, id(7))) == EFS_AQ_HEAD);
    efs_aq_leave(&q, 7, id(7));
    assert((AT(t + 21), efs_aq_state(&q, 7, id(7))) == EFS_AQ_NONE && q.n == 0);
    /* a returning waiter queues behind the ones that waited meanwhile */
    assert((AT(t + 30), efs_aq_join(&q, 7, id(1))) == 0 && (AT(t + 31), efs_aq_join(&q, 7, id(2))) == 0);
    efs_aq_leave(&q, 7, id(1));
    assert((AT(t + 32), efs_aq_join(&q, 7, id(1))) == 0);
    assert((AT(t + 32), efs_aq_state(&q, 7, id(2))) == EFS_AQ_HEAD);
    assert((AT(t + 32), efs_aq_state(&q, 7, id(1))) == EFS_AQ_BEHIND);
    efs_aq_leave(&q, 7, id(1)); efs_aq_leave(&q, 7, id(2));
    /* a head that is not heard from is skipped; the ones behind keep their order,
     * a waiter that kept polling does not lose its place */
    for (int k = 0; k < 4; k++) assert((AT(t + 100), efs_aq_join(&q, 7, id(k))) == 0);
    for (int k = 1; k < 4; k++) assert((AT(t + 100 + EFS_AQ_LEASE_MS), efs_aq_join(&q, 7, id(k))) == 0);
    assert((AT(t + 101 + EFS_AQ_LEASE_MS), efs_aq_state(&q, 7, id(0))) == EFS_AQ_ABSENT);
    assert((AT(t + 101 + EFS_AQ_LEASE_MS), efs_aq_state(&q, 7, id(1))) == EFS_AQ_HEAD);
    assert((AT(t + 101 + EFS_AQ_LEASE_MS), efs_aq_state(&q, 7, id(2))) == EFS_AQ_BEHIND);
    assert((AT(t + 101 + EFS_AQ_LEASE_MS), efs_aq_state(&q, 7, id(3))) == EFS_AQ_BEHIND);
    /* all silent: the queue is gone, today's unordered behaviour */
    assert((AT(t + 102 + 3 * EFS_AQ_LEASE_MS), efs_aq_state(&q, 7, id(1))) == EFS_AQ_NONE && q.n == 0);
    /* bounded: a full table queues nobody new and never blocks the entries it has */
    t += 10000;
    for (unsigned k = 0; k < EFS_AQ_MAX; k++) {
        uint8_t u[EFS_AQ_UUID] = {0};
        u[0] = (uint8_t)k; u[1] = (uint8_t)(k >> 8); u[2] = 1;
        assert((AT(t), efs_aq_join(&q, 100 + k, u)) == 0);
    }
    assert((AT(t), efs_aq_join(&q, 9, id(0))) == -1 && (AT(t), efs_aq_state(&q, 9, id(0))) == EFS_AQ_NONE);
    assert((AT(t + 2 * EFS_AQ_LEASE_MS), efs_aq_join(&q, 9, id(0))) == 0);   /* expired entries free slots */
    /* A clock that reads older than an entry's stamp (a reading taken before another thread's
     * join, or a clock that steps back) expires nothing: live entries are never dropped. */
    t += 10 * EFS_AQ_LEASE_MS;
    assert((AT(t), efs_aq_state(&q, 11, id(0))) == EFS_AQ_NONE);
    assert((AT(t + 1), efs_aq_join(&q, 11, id(0))) == 0 && (AT(t + 1), efs_aq_join(&q, 11, id(1))) == 0);
    assert((AT(t), efs_aq_state(&q, 11, id(2))) == EFS_AQ_ABSENT);
    assert((AT(t), efs_aq_state(&q, 11, id(0))) == EFS_AQ_HEAD && (AT(t), efs_aq_state(&q, 11, id(1))) == EFS_AQ_BEHIND);
    assert((AT(t - 5 * EFS_AQ_LEASE_MS), efs_aq_state(&q, 11, id(0))) == EFS_AQ_HEAD && q.n >= 2);
    /* a clock that jumps forward past the lease expires silent entries, once, and nothing else */
    assert((AT(t + 1 + 2 * EFS_AQ_LEASE_MS), efs_aq_state(&q, 11, id(0))) == EFS_AQ_NONE);
    printf("append queue: PASS\n");
    return 0;
}
