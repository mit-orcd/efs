/* Compare the replicated rows of a stopped, formed D173 test member.
 * The caller must exclude writers throughout. No mutating KV entry points.
 * Same group test, key length bound and per-kind sum as K136 kvd_cb.
 * This checks contents only. Check applied positions on all voters separately.
 */
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"
#include "efs/protocol.h"
#include <inttypes.h>
#include <stdio.h>

struct row_kind { uint64_t count, sum; };
struct group { uint64_t keys; unsigned kinds; struct row_kind row[256]; };

static uint64_t fnv(uint64_t h, const uint8_t *p, uint32_t n)
{
    for (uint32_t i = 0; i < n; i++)
        h = (h ^ p[i]) * 1099511628211ull;
    return h;
}

static uint64_t mix(uint64_t x)
{
    x ^= x >> 33;
    x *= 0xff51afd7ed558ccdull;
    x ^= x >> 33;
    x *= 0xc4ceb9fe1a85ec53ull;
    return x ^ (x >> 33);
}

static int visit(void *arg, const uint8_t *key, uint32_t kl,
                 const uint8_t *val, uint32_t vl)
{
    if (kl < 3 || kl > EFS_KV_DIGEST_KEY_MAX)
        return EFS_ERR_PROTO;
    struct group *groups = arg;
    int g = efs_kv_key_in_group(key, kl, 0) ? 0 :
            efs_kv_key_in_group(key, kl, 2) ? 1 : -1;
    if (g < 0)
        return EFS_OK; /* local state, as in kvd_cb */
    struct row_kind *b = &groups[g].row[key[2]];
    if (!b->count && ++groups[g].kinds > EFS_KV_DIGEST_KINDS)
        return EFS_ERR_PROTO;
    uint64_t vh = fnv(14695981039346656037ull, val, vl);
    b->sum += mix(fnv(vh, key, kl));
    b->count++;
    groups[g].keys++;
    return EFS_OK;
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "usage: %s STOPPED-MEMBER-KV-DIR\n", argv[0]);
        return 2;
    }
    struct efs_kv *db = efs_kv_lsm_inspect(argv[1]);
    if (!db) {
        fputs("could not inspect stopped KV\n", stderr);
        return 1;
    }
    struct group groups[2] = {0};
    int rc = efs_kv_scan(db, visit, groups);
    efs_kv_lsm_close(db);
    if (rc != EFS_OK || !groups[0].keys || !groups[1].keys) {
        fprintf(stderr, "incomplete census, rc=%d\n", rc);
        return 1;
    }
    for (unsigned g = 0; g < 2; g++) {
        printf("group=%u keys=%" PRIu64 "\n", g*2, groups[g].keys);
        for (unsigned i = 0; i < 256; i++) {
            struct row_kind b = groups[g].row[i];
            if (b.count)
                printf("kind %u count=%" PRIu64 " digest=%016" PRIx64 "\n",
                       i, b.count, b.sum);
        }
    }
    return fflush(stdout) || ferror(stdout) ? 1 : 0;
}
