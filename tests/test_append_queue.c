/* K142: the leader-local ordered wait of appenders (src/server/append_queue.c).
 * Deterministic: the clock is a parameter, nothing sleeps. A later waiter is
 * never the head while an earlier one is queued; an entry leaves on grant or
 * on an expired lease without disturbing the order of the others; the table
 * is bounded and a full table queues nobody. */
#include "append_queue.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct efs_aq q = EFS_AQ_INIT;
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
    /* empty: nobody is ahead of anybody */
    assert(efs_aq_state(&q, 7, id(0), t) == EFS_AQ_NONE);
    /* arrival order is queue order, whatever the order of later polls */
    for (int k = 0; k < 8; k++) assert(efs_aq_join(&q, 7, id(k), t + k) == 0);
    assert(efs_aq_len(&q, 7, t + 8) == 8);
    assert(efs_aq_state(&q, 7, id(0), t + 8) == EFS_AQ_HEAD);
    for (int k = 1; k < 8; k++) assert(efs_aq_state(&q, 7, id(k), t + 8) == EFS_AQ_BEHIND);
    assert(efs_aq_state(&q, 7, id(9), t + 8) == EFS_AQ_ABSENT);
    /* a poll refreshes in place and never moves an entry */
    for (int k = 7; k >= 0; k--) assert(efs_aq_join(&q, 7, id(k), t + 20) == 0);
    assert(efs_aq_len(&q, 7, t + 20) == 8);
    assert(efs_aq_state(&q, 7, id(0), t + 20) == EFS_AQ_HEAD);
    assert(efs_aq_state(&q, 7, id(1), t + 20) == EFS_AQ_BEHIND);
    /* another inode has its own queue */
    assert(efs_aq_state(&q, 8, id(0), t + 20) == EFS_AQ_NONE);
    assert(efs_aq_join(&q, 8, id(5), t + 20) == 0);
    assert(efs_aq_state(&q, 8, id(5), t + 20) == EFS_AQ_HEAD);
    assert(efs_aq_state(&q, 7, id(5), t + 20) == EFS_AQ_BEHIND);
    efs_aq_leave(&q, 8, id(5));
    assert(efs_aq_state(&q, 8, id(5), t + 20) == EFS_AQ_NONE);
    /* grant in order: each leave promotes exactly the next arrival */
    for (int k = 0; k < 7; k++) {
        assert(efs_aq_state(&q, 7, id(k), t + 21) == EFS_AQ_HEAD);
        assert(efs_aq_state(&q, 7, id(k + 1), t + 21) == EFS_AQ_BEHIND);
        efs_aq_leave(&q, 7, id(k));
        assert(efs_aq_state(&q, 7, id(k), t + 21) == (EFS_AQ_ABSENT));
    }
    assert(efs_aq_state(&q, 7, id(7), t + 21) == EFS_AQ_HEAD);
    efs_aq_leave(&q, 7, id(7));
    assert(efs_aq_state(&q, 7, id(7), t + 21) == EFS_AQ_NONE && q.n == 0);
    /* a returning waiter queues behind the ones that waited meanwhile */
    assert(efs_aq_join(&q, 7, id(1), t + 30) == 0 && efs_aq_join(&q, 7, id(2), t + 31) == 0);
    efs_aq_leave(&q, 7, id(1));
    assert(efs_aq_join(&q, 7, id(1), t + 32) == 0);
    assert(efs_aq_state(&q, 7, id(2), t + 32) == EFS_AQ_HEAD);
    assert(efs_aq_state(&q, 7, id(1), t + 32) == EFS_AQ_BEHIND);
    efs_aq_leave(&q, 7, id(1)); efs_aq_leave(&q, 7, id(2));
    /* a head that is not heard from is skipped; the ones behind keep their order,
     * a waiter that kept polling does not lose its place */
    for (int k = 0; k < 4; k++) assert(efs_aq_join(&q, 7, id(k), t + 100) == 0);
    for (int k = 1; k < 4; k++) assert(efs_aq_join(&q, 7, id(k), t + 100 + EFS_AQ_LEASE_MS) == 0);
    assert(efs_aq_state(&q, 7, id(0), t + 101 + EFS_AQ_LEASE_MS) == EFS_AQ_ABSENT);
    assert(efs_aq_state(&q, 7, id(1), t + 101 + EFS_AQ_LEASE_MS) == EFS_AQ_HEAD);
    assert(efs_aq_state(&q, 7, id(2), t + 101 + EFS_AQ_LEASE_MS) == EFS_AQ_BEHIND);
    assert(efs_aq_state(&q, 7, id(3), t + 101 + EFS_AQ_LEASE_MS) == EFS_AQ_BEHIND);
    /* all silent: the queue is gone, today's unordered behaviour */
    assert(efs_aq_state(&q, 7, id(1), t + 102 + 3 * EFS_AQ_LEASE_MS) == EFS_AQ_NONE && q.n == 0);
    /* bounded: a full table queues nobody new and never blocks the entries it has */
    t += 10000;
    for (unsigned k = 0; k < EFS_AQ_MAX; k++) {
        uint8_t u[EFS_AQ_UUID] = {0};
        u[0] = (uint8_t)k; u[1] = (uint8_t)(k >> 8); u[2] = 1;
        assert(efs_aq_join(&q, 100 + k, u, t) == 0);
    }
    assert(efs_aq_join(&q, 9, id(0), t) == -1 && efs_aq_state(&q, 9, id(0), t) == EFS_AQ_NONE);
    assert(efs_aq_join(&q, 9, id(0), t + 2 * EFS_AQ_LEASE_MS) == 0);   /* expired entries free slots */
    printf("append queue: PASS\n");
    return 0;
}
