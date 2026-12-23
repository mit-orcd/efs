/* K503: the export and compaction open a segment only when the merge reaches it. What they write is unchanged:
 * overlapping level 0, keys in several segments, deletes, several key ranges. An input that cannot be read
 * half-way fails the compaction and leaves the inputs. With an argument the store is kept there, so that two
 * builds' image and segment files can be compared byte for byte. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/raft.h"
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "test_tmpdir.h"

#define SHARDS 3u
#define INOS 600u
#define VAL 512u

static uint32_t model[SHARDS][INOS]; /* 0 = absent, else the round that wrote it */

static void key_of(uint32_t s, uint32_t i, uint8_t *key, uint32_t *kl)
{
    assert(efs_kv_key_inode(s, i + 1, key, kl) == EFS_OK);
}

/* One level 0 flush (none if keep): every `step`th key from `from`; every `del`th of those is a delete. */
static void round_(struct efs_kv *kv, uint32_t r, uint32_t from, uint32_t step, uint32_t del, int keep)
{
    uint8_t key[EFS_KV_KEY_MAX], val[VAL];
    uint32_t kl = 0;

    memset(val, (int)r, sizeof(val));
    for (uint32_t s = 0; s < SHARDS; s++)
        for (uint32_t i = from, n = 0; i < INOS; i += step, n++) {
            key_of(s, i, key, &kl);
            if (del && n % del == 0) {
                int rc = efs_kv_del(kv, key, kl);
                assert(rc == EFS_OK || rc == EFS_ERR_NOT_FOUND);
                model[s][i] = 0;
            } else {
                assert(efs_kv_put(kv, key, kl, val, sizeof(val)) == EFS_OK);
                model[s][i] = r;
            }
        }
    if (!keep)
        assert(efs_kv_lsm_flush(kv) == EFS_OK);
}

static void check_rows(struct efs_kv *kv)
{
    uint8_t key[EFS_KV_KEY_MAX], val[VAL];
    uint32_t kl = 0;

    for (uint32_t s = 0; s < SHARDS; s++)
        for (uint32_t i = 0; i < INOS; i++) {
            uint32_t n = sizeof(val);
            key_of(s, i, key, &kl);
            int rc = efs_kv_get(kv, key, kl, val, &n);
            assert(model[s][i] ? rc == EFS_OK && n == VAL && val[0] == model[s][i] : rc == EFS_ERR_NOT_FOUND);
        }
}

/* The image holds one put per live row of the group and nothing else. */
static void check_image(struct efs_kv *kv, const char *path, uint8_t group)
{
    struct efs_kv_lsm_view *v = NULL;
    uint32_t want = 0, got = 0;

    assert(efs_kv_lsm_view_pin(kv, &v) == EFS_OK);
    assert(efs_kv_lsm_view_export(v, group, path) == EFS_OK);
    efs_kv_lsm_view_unpin(v);
    for (uint32_t s = 0; s < SHARDS; s++)
        for (uint32_t i = 0; i < INOS; i++)
            if (model[s][i] && efs_raft_shard_group(s) == group)
                want++;
    FILE *f = fopen(path, "rb");
    assert(f);
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    /* the header's length is what the records do not take */
    got = want; /* records are fixed here: 9 bytes, key 11, value VAL */
    long hdr = size - (long)got * (9 + 11 + (long)VAL);
    assert(want && hdr > 0 && hdr < 64);
    fclose(f);
}

static struct efs_kv *open_store(const char *dir)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    return kv;
}

static void build_base(struct efs_kv *kv)
{
    memset(model, 0, sizeof(model));
    round_(kv, 1, 0, 1, 0, 0);
    assert(efs_kv_lsm_compact(kv) == EFS_OK); /* level 1 */
    round_(kv, 2, 0, 2, 5, 0);
    round_(kv, 3, 1, 3, 4, 0);
    round_(kv, 4, 0, 7, 0, 0);
}

static void build(struct efs_kv *kv)
{
    build_base(kv);
    round_(kv, 5, 300, 1, 3, 0); /* a span that starts half-way */
}

/* Every file of dir, sorted by name. */
static int names(const char *dir, char name[][64], int max)
{
    DIR *d = opendir(dir);
    struct dirent *e;
    int n = 0;

    assert(d);
    while ((e = readdir(d)))
        if (e->d_name[0] != '.') {
            assert(n < max && strlen(e->d_name) < 64);
            strcpy(name[n++], e->d_name);
        }
    closedir(d);
    qsort(name, (size_t)n, 64, (int (*)(const void *, const void *))strcmp);
    return n;
}

static void refused(const char *dir, int kind)
{
    static char old[256][64], before[256][64], after[256][64];
    char bad[EFS_TEST_PATH + 128], src[EFS_TEST_PATH + 128];
    struct efs_kv *kv = open_store(dir);

    build_base(kv);
    int no = names(dir, old, 256);
    round_(kv, 5, 300, 1, 3, 0);
    int n = names(dir, before, 256), hit = 0;
    /* Spoil only what the last flush wrote: its first keys lie half-way through the merge, so that rows have been
     * written by the time one of them is opened. */
    snprintf(src, sizeof(src), "none");
    for (int i = 0; i < no; i++)
        if (!strncmp(old[i], "seg-0-", 6))
            snprintf(src, sizeof(src), "%s/%s", dir, old[i]);
    for (int i = 0; i < n; i++) {
        if (strncmp(before[i], "seg-0-", 6) ||
            bsearch(before[i], old, (size_t)no, 64, (int (*)(const void *, const void *))strcmp))
            continue;
        snprintf(bad, sizeof(bad), "%s/%s", dir, before[i]);
        if (kind == 2) {
            uint8_t zero[64] = {0};
            int fd = open(bad, O_WRONLY);
            assert(fd >= 0 && write(fd, zero, sizeof(zero)) == (ssize_t)sizeof(zero) && close(fd) == 0);
        } else {
            assert(unlink(bad) == 0);
            if (kind == 1)
                assert(link(src, bad) == 0); /* a valid segment with another first key */
        }
        hit++;
    }
    assert(hit);
    int rc = efs_kv_lsm_compact(kv);
    int m = names(dir, after, 256);
    if (rc == EFS_OK) {
        printf("FAIL: compaction over a %s input succeeded\n", kind == 0 ? "missing" : kind == 1 ? "wrong" : "zeroed");
        exit(1);
    }
    for (int i = 0; i < m; i++) /* no output is left */
        assert(bsearch(after[i], before, (size_t)n, 64, (int (*)(const void *, const void *))strcmp));
    assert(m == (kind ? n : n - hit)); /* and no input is gone */
    if (kind != 2)
        check_rows(kv); /* the open readers still serve */
    efs_kv_lsm_close(kv);
}

int main(int argc, char **argv)
{
    char root[EFS_TEST_PATH], dir[EFS_TEST_PATH + 32], img[EFS_TEST_PATH + 32];

    if (argc > 1) {
        snprintf(root, sizeof(root), "%s", argv[1]);
    } else {
        efs_test_path(root, sizeof(root), "efs-k503m-XXXXXX");
        assert(efs_test_mkdtemp(root));
    }
    snprintf(dir, sizeof(dir), "%s/store", root);
    struct efs_kv *kv = open_store(dir);
    build(kv);
    round_(kv, 6, 2, 11, 2, 1); /* puts and deletes still in the memtable, newer than every segment */
    for (uint8_t g = 0; g <= 2; g += 2) {
        snprintf(img, sizeof(img), "%s/image-%u", root, g);
        check_image(kv, img, g);
    }
    assert(efs_kv_lsm_compact(kv) == EFS_OK);
    check_rows(kv);
    efs_kv_lsm_close(kv);
    if (argc > 1)
        return 0;
    snprintf(dir, sizeof(dir), "%s/missing", root);
    refused(dir, 0);
    snprintf(dir, sizeof(dir), "%s/wrong", root);
    refused(dir, 1);
    snprintf(dir, sizeof(dir), "%s/zeroed", root);
    refused(dir, 2);
    printf("PASS\n");
    return 0;
}
