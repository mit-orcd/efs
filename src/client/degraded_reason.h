/* Reason names and per-reason totals for degraded acknowledgements (a stripe
 * acknowledged on two fragments). failed is the placement code of the member
 * that did not acknowledge: -2 unreachable (no re-place tried), -1 no-spare (the re-place
 * found none), 0 none, 1 hard, 2 budget, 3 busy; anything else is "none". */
#ifndef EFS_CLIENT_DEGRADED_REASON_H
#define EFS_CLIENT_DEGRADED_REASON_H

#include <stdio.h>

const char *efs_degraded_reason(int failed);
void efs_degraded_count(int failed);
void efs_degraded_totals_report(FILE *f);

#endif
