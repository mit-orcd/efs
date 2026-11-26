/* K41 test, step 1: how often does a segment, and a whole batch, skip node 6 on
 * the ring {1,2,3,5,6}? Runs the product's efs_pack_destinations_skip over
 * time-keyed segment ids shaped like pk_segment_id.
 * Build and run from the repository root:
 *   cc -O2 -Iinclude -Isrc -o /tmp/k41_miss_rate scripts/evidence/fb/k41_miss_rate.c src/common/placement.c && /tmp/k41_miss_rate
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include "efs/placement.h"
#include "efs/protocol.h"
int main(void) {
    struct efs_node n[6] = {{0}};
    for (int i = 0; i < 6; i++) n[i].id = i + 1;
    n[3].down_until_ms = 1;
    srandom(1);
    for (int segs = 4; segs <= 5; segs++) {
        uint64_t ns = 1795600000000000000ull, last = 0, seg = 0, hit6 = 0, none = 0, per[7] = {0};
        const int batches = 2000000;
        for (int b = 0; b < batches; b++) {
            int any = 0;
            for (int s = 0; s < segs; s++) {
                ns += 1 + (uint64_t)random() % 2000000; /* up to 2 ms between ids */
                uint64_t want = ns << 8, next = want > last ? want : last + 256;
                last = next;
                efs_node_id_t d[3];
                if (efs_pack_destinations_skip(n, 6, 1, next | (1 + s % 3), 0, d)) return 1;
                int h = d[0] == 6 || d[1] == 6 || d[2] == 6;
                for (int k = 0; k < 3; k++) per[d[k]]++;
                seg++; hit6 += h; any |= h;
            }
            none += !any;
        }
        printf("segments_per_batch %d: segments_with_node6 %.5f (uniform 0.6) batches_without_node6 %.5f (uniform %.5f)\n  share per node:", segs,
               (double)hit6 / seg, (double)none / batches, segs == 4 ? 0.0256 : 0.01024);
        for (int i = 1; i <= 6; i++) printf(" n%d=%.5f", i, (double)per[i] / seg);
        printf("\n");
    }
    return 0;
}
