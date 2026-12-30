/* Small offline sources for test_d253_inspect.py (from astra/meta-102). The latest value for the first key is in the WAL. */
#include "efs/kv_lsm.h"
#include "efs/kv_key.h"
#include "efs/membership.h"
#include <assert.h>
#include <string.h>

int main(int argc, char **argv)
{
    assert(argc == 3);
    struct efs_kv *kv = efs_kv_lsm_open(argv[1], NULL);
    assert(kv);
    if (!strncmp(argv[2], "member-", 7)) {
        struct efs_membership m = {
            .count = 3, .formed = 3, .cluster = 37,
            .m = {{1, 24201, 11, "a"}, {2, 24202, 12, "b"}, {3, 24203, 13, "c"}}};
        uint8_t key[EFS_KV_KEY_MAX], value[EFS_MEMBERSHIP_MAX_LEN];
        uint32_t kl;
        size_t vl;
        if (!strcmp(argv[2], "member-other")) ++m.cluster;
        assert(!efs_membership_encode(&m, value, sizeof(value), &vl));
        for (unsigned g = 0; g < 2; ++g) {
            if (g && !strcmp(argv[2], "member-partial")) break;
            uint32_t shard = g ? efs_kv_anchor_shard(2) : efs_kv_inode_shard(EFS_ROOT_INO);
            assert(!efs_kv_key_membership(shard, key, &kl));
            assert(!efs_kv_put(kv, key, kl, value, vl));
        }
        efs_kv_lsm_close(kv);
        return 0;
    }
    if (!strncmp(argv[2], "large", 5)) {
        /* Same logical rows, different ingestion order and segment boundaries.
         * Leave part in the WAL and test a same-length change to one group. */
        for (uint32_t i = 0; i < 10000; ++i) {
            uint32_t item = argv[2][5] == 'B' ? 9999 - i : i;
            for (uint8_t shard = 1; shard <= 2; ++shard) {
                uint8_t key[] = {0, shard, EFS_KV_KIND_DENTRY, item >> 8, item & 255};
                uint8_t value[] = {shard, item >> 8, item & 255};
                if (argv[2][5] == 'C' && item == 500 && shard == 2) value[0]++;
                assert(!efs_kv_put(kv, key, sizeof(key), value, sizeof(value)));
            }
            if (i == (argv[2][5] == 'B' ? 3000 : 6000)) assert(!efs_kv_lsm_flush(kv));
        }
        efs_kv_lsm_close(kv);
        return 0;
    }
    const uint8_t a[] = {0, 1, EFS_KV_KIND_DENTRY, 'a'};
    const uint8_t b[] = {0, 2, EFS_KV_KIND_DENTRY, 'b'};
    const uint8_t v[] = {4, 5, 6};
    assert(!efs_kv_put(kv, a, sizeof(a), v, sizeof(v)));
    assert(!efs_kv_put(kv, b, sizeof(b), v, sizeof(v)));
    assert(!efs_kv_lsm_flush(kv));
    const uint8_t changed[] = {4, 5, (uint8_t)argv[2][0]};
    assert(!efs_kv_put(kv, a, sizeof(a), changed, sizeof(changed)));
    if (!strcmp(argv[2], "former")) {
        uint8_t key[EFS_KV_KEY_MAX];
        uint32_t len = 0;
        assert(!efs_kv_key_membership(1, key, &len));
        assert(!efs_kv_put(kv, key, len, v, sizeof(v)));
    }
    efs_kv_lsm_close(kv);
    return 0;
}
