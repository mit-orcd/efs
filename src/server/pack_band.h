#ifndef EFS_PACK_BAND_H
#define EFS_PACK_BAND_H
#include <stdint.h>

/* K147/K423: the quota fractions (percent) at which the packer starts shrinking its minimum file age and at
 * which it is 0 (packer.c), and the band of `used` a member announces to its peers (cluster.c heartbeat).
 * A peer's `used` is known only from such announcements, and the packer shrinks the age linearly between the
 * two fractions, so a band must be narrow: one step is EFS_PACK_SPACE_STEP_PCT. */
#define EFS_PACK_SPACE_START_PCT 50
#define EFS_PACK_SPACE_FULL_PCT  80
#define EFS_PACK_SPACE_STEP_PCT  5

/* 0 below the start; then 1 + (percent - start) / step, with the percent capped at the full fraction:
 * 1 at 50..54%, 2 at 55..59%, ... 7 at 80% and over. An unlimited quota (0) is always band 0. */
static inline int efs_pack_used_band(uint64_t used, uint64_t quota)
{
    if (!quota)
        return 0;
    uint64_t pct = used >= quota ? 100 : used * 100 / quota;
    if (pct < EFS_PACK_SPACE_START_PCT)
        return 0;
    if (pct > EFS_PACK_SPACE_FULL_PCT)
        pct = EFS_PACK_SPACE_FULL_PCT;
    return 1 + (int)((pct - EFS_PACK_SPACE_START_PCT) / EFS_PACK_SPACE_STEP_PCT);
}
#endif
