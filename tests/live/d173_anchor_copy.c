/* Build a separate KV for a stopped member. Never open its original directory.
 * Keep every row except the chosen membership anchors, including local cursors. */
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>

struct fixture { struct efs_kv *target; unsigned omit, saw; };

static int copy_row(void *arg, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    struct fixture *f = arg;
    if (kl >= 3 && k[2] == EFS_KV_KIND_MEMBERSHIP) {
        for (int i = 0; i < 2; ++i) {
            if (!efs_kv_key_in_group(k, kl, 2 * i)) continue;
            f->saw |= 1u << i;
            if (f->omit & (1u << i)) return 0;
        }
    }
    return efs_kv_put(f->target, k, kl, v, vl);
}

int main(int argc, char **argv)
{
    assert(argc == 4);
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC};
    struct efs_kv *input = efs_kv_lsm_open(argv[1], &cfg);
    struct fixture f = {efs_kv_lsm_open(argv[2], &cfg), (unsigned)atoi(argv[3]), 0};
    assert(input && f.target && f.omit >= 1 && f.omit <= 3);
    assert(efs_kv_scan(input, copy_row, &f) == EFS_OK && f.saw == 3);
    for (int i = 0; i < 2; ++i) {
        uint8_t key[EFS_KV_KEY_MAX], val[8192];
        uint32_t kl, vl = sizeof(val);
        uint32_t anchor = i ? efs_kv_anchor_shard(2) : efs_kv_inode_shard(EFS_ROOT_INO);
        assert(!efs_kv_key_membership(anchor, key, &kl));
        int rc = efs_kv_get(f.target, key, kl, val, &vl);
        assert(rc == ((f.omit & (1u << i)) ? EFS_ERR_NOT_FOUND : EFS_OK));
    }
    efs_kv_destroy(f.target);
    efs_kv_destroy(input);
    printf("checked membership omission mask %u\n", f.omit);
    return 0;
}
