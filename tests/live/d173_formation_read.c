/* Inspect three stopped KVs, with the read-only libefs.a from the D173 tree.
 * Missing anchors are observations. Decode errors, incomplete scans and
 * disagreements between records are errors, never missing-anchor counts. */
#include "efs/kv_lsm.h"
#include "efs/membership.h"
#include <stdio.h>

static int inspect(const char *path, struct efs_membership *first, unsigned *mask)
{
    struct efs_kv *kv = efs_kv_lsm_inspect(path);
    if (!kv) {
        fprintf(stderr, "%s: read-only open failed\n", path);
        return 1;
    }
    const uint32_t anchors[] = {efs_kv_inode_shard(EFS_ROOT_INO), efs_kv_anchor_shard(2)};
    int bad = 0;
    for (unsigned i = 0; i < 2; i++) {
        uint8_t key[EFS_KV_KEY_MAX], value[EFS_MEMBERSHIP_MAX_LEN];
        uint32_t kl, vl = sizeof(value);
        struct efs_membership m;
        int rc = efs_kv_key_membership(anchors[i], key, &kl);
        if (rc == EFS_OK) {
            rc = efs_kv_get(kv, key, kl, value, &vl);
            if (rc == EFS_ERR_NOT_FOUND)
                continue;
        }
        if (rc != EFS_OK || efs_membership_decode(value, vl, &m) != EFS_OK ||
            m.count != 3 || m.formed != 3 ||
            (first->count && !efs_membership_equal(first, &m))) {
            fprintf(stderr, "%s: invalid or divergent group %u membership (read rc=%d)\n",
                    path, i * 2, rc);
            bad = 1;
            continue;
        }
        if (!first->count)
            *first = m;
        *mask |= 1u << i;
    }
    efs_kv_lsm_close(kv);
    return bad;
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "usage: %s first/mdraft/kv second/mdraft/kv third/mdraft/kv\n", argv[0]);
        return 2;
    }
    struct efs_membership first = {0};
    unsigned masks[3] = {0};
    for (int i = 0; i < 3; ++i)
        if (inspect(argv[i + 1], &first, &masks[i]))
            return 1;
    printf("%u %u %u\n", masks[0], masks[1], masks[2]);
    return 0;
}
