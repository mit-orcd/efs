/* Test-only count and negative control. The Python parent made this copy of
 * the stopped member's KV. It is never started or used as a voting member. */
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"
#include <stdio.h>
#include <string.h>

static int count(void *arg, const uint8_t *key, uint32_t len,
                 const uint8_t *value, uint32_t size)
{
    uint64_t *n = arg;
    (void)value;
    (void)size;
    for (int i = 0; i < 2; ++i)
        if (efs_kv_key_in_group(key, len, i * 2)) ++n[i];
    return 0;
}

int main(int argc, char **argv)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC};
    uint64_t n[2] = {0};
    if (argc != 1 && (argc != 2 || strcmp(argv[1], "--extra-row"))) return 2;
    struct efs_kv *kv = efs_kv_lsm_open("kv-copy", &cfg);
    if (!kv) return 3;
    /* An unused test key on shard 1. Do not alter the saved apply cursor. */
    const uint8_t extra[] = {0, 1, EFS_KV_KIND_DENTRY, 'D','1','7','3'};
    int rc = argc == 2 ? efs_kv_put(kv, extra, sizeof(extra), extra, sizeof(extra)) : 0;
    if (!rc) rc = efs_kv_scan(kv, count, n);
    efs_kv_destroy(kv);
    if (rc) return 4;
    printf("%llu %llu\n", (unsigned long long)n[0], (unsigned long long)n[1]);
    return 0;
}
