/* Small offline sources. The latest value for the first key is in the WAL. */
#include "efs/kv_lsm.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <string.h>

int main(int argc, char **argv)
{
    assert(argc == 3);
    struct efs_kv *kv = efs_kv_lsm_open(argv[1], NULL);
    assert(kv);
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
