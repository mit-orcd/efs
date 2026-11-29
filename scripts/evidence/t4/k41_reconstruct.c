/* Replay retained K41 segment IDs without reading or changing a store.
 * Build from the exact tested source root:
 * cc -O2 -Wall -Wextra -Werror -Iinclude -Isrc -o k41_reconstruct \
 *   scripts/evidence/t4/k41_reconstruct.c src/common/placement.c
 * Arguments are hexadecimal segment IDs. Columns: ID, full ring {1,2,3,5,6},
 * counterfactual ring {1,2,3,5}. Group 0, generation 1 match this fixture.
 * Equal triples do not discriminate between the rings.
 */
#include <stdio.h>
#include <stdlib.h>
#include "efs/placement.h"
#include "efs/protocol.h"
int main(int argc, char **argv) {
    struct efs_node nodes[6] = {{0}};
    for (int i = 0; i < 6; i++) nodes[i].id = i + 1;
    nodes[3].down_until_ms = 1;
    for (int a = 1; a < argc; a++) {
        unsigned long long id = strtoull(argv[a], NULL, 16);
        efs_node_id_t dest[3];
        printf("%016llx", id);
        for (int missing = 0; missing < 2; missing++) {
            nodes[5].down_until_ms = missing;
            if (efs_pack_destinations_skip(nodes, 6, 1, id, 0, dest)) return 1;
            printf(" %u,%u,%u", dest[0], dest[1], dest[2]);
        }
        puts("");
    }
    return 0;
}
