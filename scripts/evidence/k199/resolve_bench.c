/* K199: CPU time of one committed RESOLVE inside an apply scope, on an LSM store that does not sync (the log fsync an
 * apply shares with the Raft entry is not part of it). Builds against the tree before the change too, where only the
 * cases of at most 48 items apply.
 *
 *   make libefs.a
 *   cc -O3 -march=native -D_GNU_SOURCE -Iinclude -o resolve_bench scripts/evidence/k199/resolve_bench.c libefs.a \
 *      -pthread -lm -ldl -libverbs
 *   ./resolve_bench EMPTY_SCRATCH_DIR
 */
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/txn.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MUST(x) do { if (!(x)) { fprintf(stderr, "failed: %s:%d %s\n", __FILE__, __LINE__, #x); exit(1); } } while (0)
#define ROUNDS 400

static int by_value(const void *a, const void *b)
{
    double d = *(const double *)a - *(const double *)b;

    return (d > 0) - (d < 0);
}

int main(int argc, char **argv)
{
    /* guards cost a RESOLVE one item each, committed exclusive records three (row, version, intent) */
    static const struct { const char *name; uint32_t guards, excl; } c[] = {
        { "ordinary: 2 guards, 4 exclusive", 2, 4 },
        { "37 guards, 3 exclusive", 37, 3 },
        { "rename, 144 guards, 8 exclusive", 144, 8 },
        { "expiry create, 580 guards, 11 exclusive", 580, 11 },
    };
    struct efs_kv_lsm_cfg cfg = { .sync_mode = EFS_KV_LSM_NOSYNC };
    static double us[ROUNDS];
    uint32_t next = 1;

    MUST(argc == 2);
    struct efs_kv *kv = efs_kv_lsm_open(argv[1], &cfg);
    MUST(kv);
    for (unsigned k = 0; k < sizeof(c) / sizeof(c[0]); k++) {
        uint32_t items = c[k].guards + 3u * c[k].excl;
        int refused = 0;

        for (int r = 0; r < ROUNDS && !refused; r++) {
            struct efs_txid t = {{0}};
            struct efs_txn_parts p = { .n = 1, .shard = { 1 } };
            uint8_t key[EFS_KV_KEY_MAX], val[64] = { 1 }, ck[1] = { 'c' };
            uint32_t kl = 0, id = next++;
            struct efs_kv_item cursor = { EFS_KV_PUT, ck, 1, val, 8 };
            struct timespec a, b;

            memcpy(t.bytes, &id, sizeof(id));
            for (uint32_t i = 0; i < c[k].guards + c[k].excl; i++) {
                MUST(efs_kv_key_pver(1, (uint64_t)id * 4096u + i, key, &kl) == EFS_OK);
                MUST((i < c[k].guards ? efs_txn_prepare_guard(kv, &t, &p, key, kl, 0)
                                      : efs_txn_prepare_excl(kv, &t, &p, key, kl, 0, EFS_TXN_PUT, val, sizeof(val)))
                     == EFS_OK);
            }
            clock_gettime(CLOCK_MONOTONIC, &a);
            MUST(efs_kv_lsm_apply_begin(kv) == EFS_OK);
            int rc = efs_txn_resolve(kv, &t, 1, EFS_TXN_COMMIT);
            MUST(efs_kv_lsm_apply_end(kv, rc == EFS_OK ? &cursor : NULL) == EFS_OK);
            clock_gettime(CLOCK_MONOTONIC, &b);
            refused = rc != EFS_OK;
            if (refused)
                printf("%-42s items=%4u refused rc=%d\n", c[k].name, items, rc);
            us[r] = (b.tv_sec - a.tv_sec) * 1e6 + (b.tv_nsec - a.tv_nsec) / 1e3;
        }
        if (refused)
            continue;
        qsort(us, ROUNDS, sizeof(us[0]), by_value);
        printf("%-42s items=%4u rounds=%d median=%.0f us p99=%.0f us\n", c[k].name, items, ROUNDS, us[ROUNDS / 2],
               us[ROUNDS * 99 / 100]);
    }
    efs_kv_lsm_close(kv);
    return 0;
}
