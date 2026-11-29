/* K176: the verdict on a member that refuses as full (src/client/put_full.h),
 * on a stepped clock: final at once when nothing is pending there, final after
 * a quiet period without a rise, never while room keeps being reclaimed. */
#include "put_full.h"
#include <assert.h>
#include <stdio.h>

#define B 30000u

static int note(struct put_full_member *m, uint64_t now, uint8_t wait, uint64_t reclaimed)
{
    struct efs_put_full a = { wait, reclaimed };
    return put_full_note(m, &a, now, B);
}

int main(void)
{
    const uint64_t base = 1ull << 62;
    struct put_full_member m = { 0 };
    uint64_t t = 1000000;

    /* Never refused: neither refusing nor final. */
    assert(!put_full_refusing(&m, t, B) && !put_full_final(&m, t, B, B));

    /* wait = 0: final at the first answer, which is not progress. */
    assert(!note(&m, t, 0, base));
    assert(put_full_refusing(&m, t, B) && put_full_final(&m, t, B, B));

    /* wait = 1 and nothing reclaimed: final exactly B after the first refusal,
     * resends in between do not put it off. */
    m = (struct put_full_member){ 0 };
    for (uint64_t d = 0; d < B; d += 50) {
        assert(!note(&m, t + d, 1, base + 5));
        assert(!put_full_final(&m, t + d, B, B));
    }
    assert(!note(&m, t + B, 1, base + 5) && put_full_final(&m, t + B, B, B));

    /* Room reclaimed: each rise is progress and starts the verdict again. */
    m = (struct put_full_member){ 0 };
    assert(!note(&m, t, 1, base));
    for (unsigned i = 1; i <= 10; i++) {
        assert(note(&m, t + i * (B - 1), 1, base + i * 4096));
        assert(!put_full_final(&m, t + i * (B - 1), B, B));
    }
    uint64_t last = t + 10 * (B - 1);
    assert(!note(&m, last + B - 1, 1, base + 40960) && !put_full_final(&m, last + B - 1, B, B));
    assert(!note(&m, last + B, 1, base + 40960) && put_full_final(&m, last + B, B, B));

    /* Compaction churn: the counter moves up and down below its high. */
    m = (struct put_full_member){ 0 };
    assert(!note(&m, t, 1, base + 100));
    for (uint64_t d = 100; d < B; d += 100)
        assert(!note(&m, t + d, 1, base + (d / 100 % 2 ? 40 : 100)));
    assert(!note(&m, t + B, 1, base + 100) && put_full_final(&m, t + B, B, B));
    /* net room gained is one rise */
    assert(note(&m, t + B + 1, 1, base + 101) && !put_full_final(&m, t + B + 1, B, B));

    /* A counter that restarted below the high is no progress. */
    assert(!note(&m, t + B + 2, 1, base));

    /* Something became pending: the quiet period starts then. */
    m = (struct put_full_member){ 0 };
    assert(!note(&m, t, 0, base));
    assert(!note(&m, t + 10, 1, base) && !put_full_final(&m, t + 10, B, B));
    assert(!note(&m, t + 10 + B - 1, 1, base) && !put_full_final(&m, t + 10 + B - 1, B, B));
    /* and it is final at once when nothing is pending any more */
    assert(!note(&m, t + B, 0, base) && put_full_final(&m, t + B, B, B));

    /* An answer older than `recent` says nothing; the next one starts afresh. */
    assert(put_full_refusing(&m, t + 2 * B - 1, B));
    assert(!put_full_refusing(&m, t + 2 * B, B) && !put_full_final(&m, t + 2 * B, B, B));
    assert(!note(&m, t + 5 * B, 1, base + 1000) && !put_full_final(&m, t + 5 * B, B, B));

    /* A shortened quiet period (the test client) leaves `recent` alone. */
    m = (struct put_full_member){ 0 };
    assert(!note(&m, t, 1, base));
    assert(!note(&m, t + 1000, 1, base));
    assert(put_full_final(&m, t + 1000, B, 1000) && !put_full_final(&m, t + 999, B, 1000));
    assert(put_full_refusing(&m, t + 1000 + B - 1, B));

    puts("K176 full verdict: wait=0 final at once, a static member final after the quiet "
         "period, rising never, churn below the high, restart, stale answers PASS");
    return 0;
}
