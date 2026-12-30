/* Inspect a closed KV without opening any write path. No server or mount. */
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"
#include "blake3.h"
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

struct bucket {
    uint64_t count;
    blake3_hasher hash;
};

struct census {
    struct bucket rows[2][256];
    int member, local;
};

static void field(blake3_hasher *hash, const uint8_t *data, uint32_t size)
{
    uint8_t length[4] = {size >> 24, size >> 16, size >> 8, size};
    blake3_hasher_update(hash, length, sizeof(length));
    if (size) blake3_hasher_update(hash, data, size);
}

static int visit(void *arg, const uint8_t *key, uint32_t kl, const uint8_t *val, uint32_t vl)
{
    struct census *c = arg;
    if (kl < 3) return EFS_ERR_PROTO;
    int g = efs_kv_key_in_group(key, kl, 0) ? 0 :
            efs_kv_key_in_group(key, kl, 2) ? 1 : -1;
    if (g < 0) {
        c->local = 1;
        return EFS_OK;
    }
    if (key[2] == EFS_KV_KIND_MEMBERSHIP) {
        c->member = 1;
        return EFS_ERR_FENCED;
    }
    struct bucket *b = &c->rows[g][key[2]];
    if (b->count == UINT64_MAX) return EFS_ERR_INVAL;
    if (!b->count++) blake3_hasher_init(&b->hash);
    field(&b->hash, key, kl);
    field(&b->hash, val, vl);
    return EFS_OK;
}

static int identity(const char *dir)
{
    const char *names[] = {"identity.bin", "mdraft/identity.bin", "../identity.bin"};
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); ++i) {
        char path[8192];
        struct stat st;
        int n = snprintf(path, sizeof(path), "%s/%s", dir, names[i]);
        if (n < 0 || (size_t)n >= sizeof(path)) return -1;
        if (!lstat(path, &st)) return 1;
        if (errno != ENOENT) return -1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    int bulk = argc == 3 && !strcmp(argv[1], "--unopened-bulk");
    if (!bulk && argc != 2) {
        fprintf(stderr, "usage: efs-meta-inspect [--unopened-bulk] KV-DIR\n");
        return 2;
    }
    const char *dir = argv[argc - 1];
    int prior = identity(dir);
    if (prior) {
        fputs(prior > 0 ? "refused: already a member (identity.bin)\n" :
                          "refused: cannot check member identity\n", stderr);
        return 1;
    }
    struct efs_kv *kv = bulk ? efs_kv_lsm_inspect_bulk(dir) : efs_kv_lsm_inspect(dir);
    if (!kv) {
        fputs("refused: cannot inspect closed MANIFEST, segments and WAL\n", stderr);
        return 1;
    }
    struct census *c = calloc(1, sizeof(*c));
    int rc = c ? efs_kv_scan(kv, visit, c) : EFS_ERR_NOMEM;
    efs_kv_lsm_close(kv);
    if (rc || c->local) {
        fputs(c && c->member ? "refused: already a member (membership row)\n" :
              c && c->local ? "refused: node-local records in source\n" :
                               "refused: cannot read all source rows\n", stderr);
        free(c);
        return 1;
    }
    for (unsigned i = 0; i < 2; ++i) {
        for (unsigned k = 0; k < 256; ++k) {
            struct bucket *b = &c->rows[i][k];
            if (!b->count) continue;
            uint8_t sum[BLAKE3_OUT_LEN];
            blake3_hasher_finalize(&b->hash, sum, sizeof(sum));
            printf("group=%u kind=%u rows=%" PRIu64 " blake3=", i * 2, k, b->count);
            for (unsigned j = 0; j < sizeof(sum); ++j) printf("%02x", sum[j]);
            putchar('\n');
        }
    }
    free(c);
    return fflush(stdout) || ferror(stdout) ? 1 : 0;
}
