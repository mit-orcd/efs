/* K507, the store's half on its own: a row looked up while apply is staging, in a block that does not parse, must not
 * be answered so that apply consumes the command: efs_kv_lsm_apply_end() has to refuse. Every row that is not read
 * back is one a CREATE or UNLINK would take as absent. Needs no server object, so it also builds on macOS (from
 * src/kv/*.c, common.c, checksum.c, blake3 and a stub logger). */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"

#define ROWS 600u
#define VAL 64u
static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};

/* Bit 20 of the value length of the middle entry of the last block: a block that does not parse. */
static void damage(const char *dir)
{
    char path[EFS_TEST_PATH + 384] = "";
    DIR *d = opendir(dir);
    struct dirent *e;

    assert(d);
    while ((e = readdir(d)))
        if (!strncmp(e->d_name, "seg-1-", 6))
            snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
    closedir(d);
    static uint8_t b[1u << 20];
    int fd = open(path, O_RDWR);
    ssize_t size = read(fd, b, sizeof(b));
    assert(size > 32 && size < (ssize_t)sizeof(b));
    const uint8_t *foot = b + size - 32;
    uint64_t at = efs_load_le32(foot) | (uint64_t)efs_load_le32(foot + 4) << 32;
    uint32_t nblocks = efs_load_le32(foot + 12), p = 0, off = 0, len = 0, n = 0, o;
    for (uint32_t i = 0; i < nblocks; i++) {
        uint32_t klen = efs_load_le32(b + at + p);
        off = efs_load_le32(b + at + p + 4 + klen);
        len = efs_load_le32(b + at + p + 4 + klen + 8);
        p += 4 + klen + 12;
    }
    for (o = off; o < off + len; n++)
        o += 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
    o = off;
    for (uint32_t i = 0; i < n / 2; i++)
        o += 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
    uint8_t c = b[o + 7] ^ 0x10;
    assert(pwrite(fd, &c, 1, o + 7) == 1 && close(fd) == 0);
}

static int count_row(void *user, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    (void)k, (void)kl, (void)v, (void)vl;
    (*(uint32_t *)user)++;
    return 0;
}

/* Every engine read an apply handler has: del (get is the loop in main), the three efs_kv scans and the two bounded
 * ones. Each must meet the damaged block, fail, and make apply_end refuse. */
static int other_paths(struct efs_kv *kv)
{
    static const char *name[] = {"del", "scan", "scan_prefix", "scan_from", "scan_work", "scan_yield"};
    uint8_t first[EFS_KV_KEY_MAX], bad[EFS_KV_KEY_MAX], resume[EFS_KV_KEY_MAX];
    uint32_t fl = 0, bl = 0, rl = 0, rows = 0, passed = 0;

    assert(efs_kv_key_inode(0, 10, first, &fl) == EFS_OK && efs_kv_key_inode(0, 582 + 10, bad, &bl) == EFS_OK);
    for (int i = 0; i < 6; i++) {
        assert(efs_kv_lsm_apply_begin(kv) == EFS_OK);
        int rc = i == 0 ? efs_kv_del(kv, bad, bl)
               : i == 1 ? efs_kv_scan(kv, count_row, &rows)
               : i == 2 ? efs_kv_scan_prefix(kv, first, 3, count_row, &rows)
               : i == 3 ? efs_kv_scan_from(kv, first, 3, bad, bl, count_row, &rows)
               : i == 4 ? efs_kv_lsm_scan_work(kv, first, 3, NULL, 0, 1000, count_row, &rows, resume, &rl)
                        : efs_kv_lsm_scan_yield(kv, first, 3, 1000, count_row, &rows);
        int end = efs_kv_lsm_apply_end(kv, NULL);
        printf("K507-apply-read %s: rc %d, apply_end rc %d\n", name[i], rc, end);
        passed += rc < 0 && rc != EFS_ERR_NOT_FOUND && end != EFS_OK;
    }
    return passed == 6;
}

int main(void)
{
    char root[EFS_TEST_PATH], dir[EFS_TEST_PATH + 32];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL], got[VAL * 2];
    uint32_t kl = 0, missing = 0, consumed = 0;

    efs_test_path(root, sizeof(root), "efs-k507a-XXXXXX");
    assert(efs_test_mkdtemp(root));
    snprintf(dir, sizeof(dir), "%s/store", root);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    memset(v, 'o', sizeof(v));
    for (uint32_t i = 0; i < ROWS; i++) {
        assert(efs_kv_key_inode(0, i + 10, k, &kl) == EFS_OK);
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
    damage(dir);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        uint32_t n = sizeof(got);
        assert(efs_kv_key_inode(0, i + 10, k, &kl) == EFS_OK);
        assert(efs_kv_lsm_apply_begin(kv) == EFS_OK);
        int rc = efs_kv_get(kv, k, kl, got, &n), end = efs_kv_lsm_apply_end(kv, NULL);
        if (rc != EFS_OK) {
            if (!missing)
                printf("K507-apply-read first unread row %u: get rc %d, apply_end rc %d\n", i, rc, end);
            missing++;
            consumed += end == EFS_OK;
        }
    }
    int paths = other_paths(kv);
    efs_kv_lsm_close(kv);
    printf("K507-apply-read %u of %u rows not read, %u of them accepted by apply_end: %s\n", missing, ROWS, consumed,
           missing && !consumed && paths ? "PASS" : "FAIL");
    return !missing || consumed || !paths;
}
