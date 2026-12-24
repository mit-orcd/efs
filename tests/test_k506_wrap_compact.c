/* K506/K507: a level 1 segment whose last block does not parse must not be left out of a compaction as "apart".
 * Rows are written and compacted to level 1, one bit of a length in that segment's LAST block is flipped, then
 * rows from its sound FIRST blocks are deleted or rewritten and compacted again. A later get may answer an
 * error; a deleted row that comes back, or the old value of a rewritten one, fails the test. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "../src/kv/kv_lsm_internal.h"
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"

#define ROWS 600u
#define VAL 64u
#define GONE 100u /* rows 0..99 are deleted, 100..199 rewritten: all in the first blocks */
static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};

static void row(uint32_t i, uint8_t *key, uint32_t *kl, uint8_t *val, char fill)
{
    assert(efs_kv_key_inode(0, i + 1, key, kl) == EFS_OK);
    memset(val, fill, VAL);
}

/* One bit of the value length of a middle entry in the last block of the only level 1 segment. */
static void damage(const char *dir)
{
    char path[EFS_TEST_PATH + 320] = "";
    DIR *d = opendir(dir);
    struct dirent *e;

    assert(d);
    while ((e = readdir(d)))
        if (!strncmp(e->d_name, "seg-1-", 6)) {
            assert(!path[0]);
            snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
        }
    closedir(d);
    assert(path[0]);
    static uint8_t b[1u << 20];
    int fd = open(path, O_RDWR);
    ssize_t size = read(fd, b, sizeof(b));
    assert(size > 32 && size < (ssize_t)sizeof(b));
    const uint8_t *foot = b + size - 32;
    uint64_t at = efs_load_le32(foot) | (uint64_t)efs_load_le32(foot + 4) << 32;
    uint32_t nblocks = efs_load_le32(foot + 12), p = 0, off = 0, len = 0;
    assert(nblocks > 2);
    for (uint32_t i = 0; i < nblocks; i++) {
        uint32_t klen = efs_load_le32(b + at + p);
        off = efs_load_le32(b + at + p + 4 + klen);
        len = efs_load_le32(b + at + p + 4 + klen + 8);
        p += 4 + klen + 12;
#if __has_include("seg_resum.h")
        p += 4; /* the block's sum */
#endif
    }
    uint32_t n = 0, o = off;
    while (o < off + len) {
        n++;
        o += 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
    }
    o = off;
    for (uint32_t i = 0; i < n / 2; i++)
        o += 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
    uint8_t c = b[o + 5 + 2] ^ 0x10; /* bit 20 */
    assert(pwrite(fd, &c, 1, o + 5 + 2) == 1 && close(fd) == 0);
}

static int look(struct efs_kv *kv, const char *when)
{
    uint32_t back = 0, stale = 0, errs = 0, right = 0;

    for (uint32_t i = 0; i < 2 * GONE; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[VAL], got[VAL * 2];
        uint32_t kl = 0, n = sizeof(got);
        row(i, k, &kl, v, 'n');
        int rc = efs_kv_get(kv, k, kl, got, &n);
        if (i < GONE) {
            if (rc == EFS_OK)
                back++;
            else if (rc == EFS_ERR_NOT_FOUND)
                right++;
            else
                errs++;
        } else if (rc == EFS_OK && n == VAL && !memcmp(got, v, VAL))
            right++;
        else if (rc == EFS_OK || rc == EFS_ERR_NOT_FOUND)
            stale++;
        else
            errs++;
    }
    printf("K506-compact %-22s %u right, %u errors, %u deleted rows back, %u rewritten rows old or missing\n", when,
           right, errs, back, stale);
    return back || stale;
}

int main(void)
{
    char root[EFS_TEST_PATH], dir[EFS_TEST_PATH + 32];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL];
    uint32_t kl = 0;
    int failed;

    efs_test_path(root, sizeof(root), "efs-k506c-XXXXXX");
    assert(efs_test_mkdtemp(root));
    snprintf(dir, sizeof(dir), "%s/store", root);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
    damage(dir);

    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < 2 * GONE; i++) {
        row(i, k, &kl, v, 'n');
        int w = i < GONE ? efs_kv_del(kv, k, kl) : efs_kv_put(kv, k, kl, v, VAL);
        if (w == -38 /* EFS_ERR_STORE */ && !i) { /* the damage stopped the store at open: nothing can change */
            printf("K506-compact store stopped, no write taken\nK506-compact PASS\n");
            return 0;
        }
        assert(w == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    failed = look(kv, "before the compaction");
    int rc = efs_kv_lsm_compact(kv);
    printf("K506-compact compaction rc %d\n", rc);
    failed |= look(kv, "after it");
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    if (kv) {
        failed |= look(kv, "after reopen");
        efs_kv_lsm_close(kv);
    } else
        printf("K506-compact reopen refused\n");
    printf("K506-compact %s\n", failed ? "FAIL" : "PASS");
    return failed;
}
