/* K462: the drive chosen for a new fragment must spread the first fragments of one
 * directory's new files over every drive from the first file on.
 *
 * path_spread_hash (server_internal.h) picks the drive as hash % drives (writer.c, store.c). Inode
 * numbers of one directory step by 4096 (K462), so k ^ (k >> 32) alone gave every file the same
 * drive. This unit counts, for member ids 1 to 3 and fragments 0 to 2 at 4 and 14 drives: 1,000
 * inode numbers in steps of 4096 and in steps of 1 (chunk 0), and chunks 0 to 1,000 of one file.
 * Every drive gets between half and twice the mean.
 *
 * Red before the mix: with 4 drives one drive got all 1,000 files (K462, fix-k457 cell b).
 * Usage: make tests/test_k462_drive_spread && ./tests/test_k462_drive_spread (exit 1 on failure). */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "server_internal.h"

#define INODES 1000u

/* step 0: chunks 0.. of one file; otherwise files 4096 + i * step, chunk 0. */
static int check(unsigned member, unsigned n, unsigned fragment, unsigned step)
{
    unsigned long counts[32] = {0};
    unsigned total = step ? INODES : INODES + 1u;
    struct efsd_server s;
    memset(&s, 0, sizeof s);
    s.id = (efs_node_id_t)member;
    for (uint32_t i = 0; i < total; i++)
        counts[path_spread_hash(&s, 4096u + (efs_ino_t)i * step, step ? 0 : i, fragment) % n]++;
    double mean = (double)total / n;
    int ok = 1;
    for (unsigned d = 0; d < n; d++)
        if ((double)counts[d] < mean / 2 || (double)counts[d] > mean * 2)
            ok = 0;
    if (!ok) {
        printf("member %u, fragment %u, %2u drives, step %u:", member, fragment, n, step);
        for (unsigned d = 0; d < n; d++)
            printf(" %lu", counts[d]);
        printf("  mean %.1f  FAIL: a drive is outside [mean/2, 2*mean]\n", mean);
    }
    return !ok;
}

int main(void)
{
    static const unsigned drives[] = {4, 14}, steps[] = {4096, 1, 0};
    int failed = 0;
    for (unsigned m = 1; m <= 3; m++)
        for (unsigned f = 0; f < 3; f++)
            for (unsigned d = 0; d < 2; d++)
                for (unsigned t = 0; t < 3; t++)
                    failed |= check(m, drives[d], f, steps[t]);
    printf("K462 drive spread: %s\n", failed ? "FAIL" : "PASS");
    return failed;
}
