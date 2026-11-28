/* K171: two append cleanup pages prepared under one transaction id do not fit one RESOLVE.
 * Each page is what the stalled logs hold per file: 10 keys (a cursor and reservation rows).
 * Run from the repository root (macOS; unused symbols are left unresolved):
 *   cc -std=gnu11 -Iinclude -Isrc -ffunction-sections scripts/evidence/k171/resolve_overflow.c \
 *      src/meta/txn.c src/kv/kv_mem.c src/kv/kv_key.c -Wl,-undefined,dynamic_lookup -o /tmp/k171-resolve && /tmp/k171-resolve
 * Linux: link the same file against the built libefs.a instead. Exit 0 = the defect is present. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/txn.h"
#include <stdio.h>
#include <string.h>

static unsigned intents;
static int count(void *user, const uint8_t *key, uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    (void)user; (void)klen; (void)val; (void)vlen;
    intents += key[2] == EFS_KV_KIND_INTENT;
    return 0;
}

/* `pages` files, 10 new keys each on shard 1, all under one id, then RESOLVE COMMIT. */
static int run(unsigned pages)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t = {{0}};
    struct efs_txn_parts parts = {.n = 1, .shard = {1}};
    const uint8_t value[48] = {0};
    uint8_t key[EFS_KV_KEY_MAX], prefix[3] = {0, 1, EFS_KV_KIND_INTENT};
    uint32_t klen = 0;
    t.bytes[0] = 7;
    for (unsigned f = 0; f < pages; f++)
        for (unsigned i = 0; i < 10; i++) {
            int rc = i ? efs_kv_key_append_rsv(1, 100 + f, 1, i * 4096u, key, &klen)
                       : efs_kv_key_append_cur(1, 100 + f, 1, key, &klen);
            if (rc == EFS_OK)
                rc = efs_txn_prepare_excl_value(kv, &t, &parts, key, klen, NULL, EFS_TXN_ABSENT,
                                                EFS_TXN_PUT, value, sizeof(value));
            if (rc != EFS_OK) { printf("prepare file %u key %u: rc=%d\n", f, i, rc); return rc; }
        }
    int first = efs_txn_resolve(kv, &t, 1, EFS_TXN_COMMIT);
    int again = efs_txn_resolve(kv, &t, 1, EFS_TXN_COMMIT);
    intents = 0;
    (void)efs_kv_scan_prefix(kv, prefix, sizeof(prefix), count, NULL);
    printf("%u keys under one id: RESOLVE rc=%d, repeated rc=%d, intents left %u\n",
           pages * 10, first, again, intents);
    efs_kv_mem_free(kv);
    return first == again ? first : 12345;
}

int main(void)
{
    int one = run(1), two = run(2);
    printf("EFS_OK=%d EFS_ERR_NOMEM=%d EFS_TXN_RESOLVE_ITEMS=%u\n", EFS_OK, EFS_ERR_NOMEM,
           EFS_TXN_RESOLVE_ITEMS);
    return !(one == EFS_OK && two == EFS_ERR_NOMEM && intents == 20);
}
