/* Offline row damage for the K102 join reds. Run only on a stopped member.
 *   k102_rows group INO            the metadata group of an inode (no store)
 *   k102_rows garble KVDIR INO     the inode row becomes one byte: a stored row that does not decode
 *   k102_rows drop KVDIR INO       the inode row is deleted: a directory entry without its row
 *   k102_rows sum LEN              hex of the fragment checksum of LEN zero bytes
 *   k102_rows key INO              hex of the inode row's key
 *   k102_rows pack KVDIR ID        an ACTIVE pack object (group 0, generation 1) that only this store holds
 */
#include "efs/checksum.h"
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/pack_mapping.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv)
{
    assert(argc >= 3);
    if (!strcmp(argv[1], "sum")) {
        uint32_t len = (uint32_t)strtoul(argv[2], NULL, 0);
        uint8_t *data = calloc(1, len), sum[EFS_SUM_SIZE];
        assert(data);
        efs_sum(data, len, sum);
        for (int i = 0; i < EFS_SUM_SIZE; i++)
            printf("%02x", sum[i]);
        putchar('\n');
        free(data);
        return 0;
    }
    if (!strcmp(argv[1], "pack")) {
        assert(argc == 4);
        struct efs_pack_object o = {.ledger = {.segment_id = strtoull(argv[3], NULL, 0), .segment_generation = 1,
            .geometry = 8192, .count = 1, .member_mask = 7, .phase = EFS_PACK_ACTIVE,
            .owner = {.client_uuid = {1}, .session_epoch = 1, .seq = 1}, .state = {EFS_PACK_LIVE}, .len = {1}},
            .nodes = {1, 2, 3}};
        uint8_t k[EFS_PACK_OBJECT_KEY_BYTES], image[EFS_PACK_OBJECT_MAX_BYTES];
        size_t len = 0;
        struct efs_kv_lsm_cfg c = {.sync_mode = EFS_KV_LSM_SYNC};
        struct efs_kv *db = efs_kv_lsm_open(argv[2], &c);
        assert(db && !efs_pack_object_key(0, o.ledger.segment_id, 1, k));
        assert(!efs_pack_object_encode(&o, image, sizeof(image), &len));
        assert(!efs_kv_put(db, k, sizeof(k), image, (uint32_t)len));
        efs_kv_lsm_close(db);
        puts("packed");
        return 0;
    }
    int group = !strcmp(argv[1], "group");
    efs_ino_t ino = strtoull(argv[group || argc < 4 ? 2 : 3], NULL, 0);
    uint32_t shard = efs_kv_inode_shard(ino), kl = 0, vl = 512;
    if (!strcmp(argv[1], "key")) {
        uint8_t key[EFS_KV_KEY_MAX];
        ino = strtoull(argv[2], NULL, 0);
        shard = efs_kv_inode_shard(ino);
        assert(!efs_kv_key_inode(shard, ino, key, &kl));
        for (uint32_t i = 0; i < kl; i++)
            printf("%02x", key[i]);
        putchar('\n');
        return 0;
    }
    if (group) {
        printf("%u\n", efs_raft_shard_group(shard));
        return 0;
    }
    uint8_t key[EFS_KV_KEY_MAX], val[512];
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC};
    struct efs_kv *kv = efs_kv_lsm_open(argv[2], &cfg);
    assert(kv && !efs_kv_key_inode(shard, ino, key, &kl));
    assert(!efs_kv_get(kv, key, kl, val, &vl) && vl >= 128);
    if (!strcmp(argv[1], "drop"))
        assert(!efs_kv_del(kv, key, kl));
    else
        assert(!strcmp(argv[1], "garble") && !efs_kv_put(kv, key, kl, val, 1));
    efs_kv_lsm_close(kv);
    puts("damaged");
    return 0;
}
