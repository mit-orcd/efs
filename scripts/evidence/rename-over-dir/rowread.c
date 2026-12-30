/* rowread KVDIR INO: the inode row's link count and whether a reap record exists. Run on a copy of a stopped
 * member's mdraft/kv.  cc -std=gnu11 -Iinclude rowread.c libefs.a -lpthread -lm -ldl -libverbs */
#include <stdio.h>
#include <stdlib.h>
#include "efs/common.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/meta_apply.h"

int main(int argc, char **argv)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC};
    struct efs_kv *kv = argc == 3 ? efs_kv_lsm_open(argv[1], &cfg) : NULL;
    if (!kv)
        return 2;
    efs_ino_t ino = strtoull(argv[2], NULL, 0);
    struct efs_meta_row row;
    int rc = efs_meta_apply_get_inode(kv, ino, &row);
    uint8_t key[EFS_KV_KEY_MAX], val[256];
    uint32_t kl = 0, vl = sizeof(val);
    if (efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)), ino, key, &kl) != EFS_OK)
        return 3;
    int reap = efs_kv_get(kv, key, kl, val, &vl);
    printf("row_rc=%d nlink=%lld reap=%s\n", rc, rc == EFS_OK ? (long long)row.nlink : -1,
           reap == EFS_ERR_NOT_FOUND ? "no" : "yes");
    efs_kv_lsm_close(kv);
    return 0;
}
