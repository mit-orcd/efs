/* Reason names and per-reason totals for degraded acknowledgements. Totals are
 * kept for the mount's life and printed once, at unmount, so a run shows how
 * many stripes went degraded and why, even when the per-line log was capped. */
#include "degraded_reason.h"
#include <stdint.h>

#define DGR_NAMES 7 /* -2 unreachable, -1 no-spare, 0 none, 1 hard, 2 budget, 3 busy, 4 local */

static const char *const dgr_name[DGR_NAMES] = {"unreachable", "no-spare", "none", "hard", "budget", "busy", "local"};
static uint64_t dgr_total[DGR_NAMES];
static int dgr_printed;

static int dgr_index(int failed)
{
    return failed >= -2 && failed <= 4 ? failed + 2 : 2; /* out of range: "none", as before */
}

const char *efs_degraded_reason(int failed)
{
    return dgr_name[dgr_index(failed)];
}

void efs_degraded_count(int failed)
{
    __atomic_fetch_add(&dgr_total[dgr_index(failed)], 1, __ATOMIC_RELAXED);
}

void efs_degraded_totals_report(FILE *f)
{
    if (__atomic_exchange_n(&dgr_printed, 1, __ATOMIC_RELAXED))
        return;
    fprintf(f, "efs: degraded acknowledgements at unmount:");
    for (int i = 0; i < DGR_NAMES; i++)
        fprintf(f, " %s=%llu", dgr_name[i], (unsigned long long)__atomic_load_n(&dgr_total[i], __ATOMIC_RELAXED));
    fprintf(f, "\n");
    fflush(f);
}
