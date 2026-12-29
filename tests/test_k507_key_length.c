/* K507: one flipped bit in a lease row's KEY LENGTH, in a middle block, then efs_lease_drop_session(). The
 * grown length passes a check by the block alone, and the callback copies the key into a 320 byte buffer: it writes
 * past a buffer on the stack with bytes from the drive. The call must answer a store error instead. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "../src/kv/kv_lsm_internal.h"
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"

#define ROWS 600u
static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};

/* Bit 9 (+512) of the key length of an entry in the second block whose place in key order is the 32nd of a
 * scan pass: the callback's array is then full to its last slot and the copy runs past the struct. */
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
    static uint8_t b[1u << 20];
    int fd = open(path, O_RDWR);
    ssize_t size = read(fd, b, sizeof(b));
    assert(size > 32 && size < (ssize_t)sizeof(b));
    const uint8_t *foot = b + size - 32;
    uint64_t at = efs_load_le32(foot) | (uint64_t)efs_load_le32(foot + 4) << 32;
    assert(efs_load_le32(foot + 12) > 2); /* the second block is then a middle one */
    uint32_t o = 0, i = 0;
    uint32_t first_klen = efs_load_le32(b + at);
    uint32_t block1 = efs_load_le32(b + at + 4 + first_klen + 8); /* block 0 starts at 0; its length */
    while (o < block1 || i % 32 != 31) {
        o += 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
        i++;
    }
    printf("K507-klen entry %u, at byte %u (block 0 ends at %u), key length %u -> %u\n", i, o, block1,
           efs_load_le32(b + o + 1), efs_load_le32(b + o + 1) ^ 512u);
    uint8_t c = b[o + 2] ^ 2;
    assert(pwrite(fd, &c, 1, o + 2) == 1 && close(fd) == 0);
}

int main(void)
{
    char root[EFS_TEST_PATH], dir[EFS_TEST_PATH + 32];
    uint8_t uuid[EFS_OPID_UUID_LEN], k[EFS_KV_KEY_MAX], v[8] = {0};
    uint32_t kl = 0;

    setvbuf(stdout, NULL, _IOLBF, 0);
    memset(uuid, 0x5a, sizeof(uuid));
    efs_test_path(root, sizeof(root), "efs-k507k-XXXXXX");
    assert(efs_test_mkdtemp(root));
    snprintf(dir, sizeof(dir), "%s/store", root);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        assert(efs_kv_key_lease(0, i + 1, 1, uuid, 1, k, &kl) == EFS_OK);
        assert(efs_kv_put(kv, k, kl, v, sizeof(v)) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
    damage(dir);

    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    int rc = efs_lease_drop_session(kv, 0, uuid, 1);
    printf("K507-klen efs_lease_drop_session rc %d\n", rc);
    efs_kv_lsm_close(kv);
    printf("K507-klen %s\n", rc < 0 ? "PASS" : "FAIL");
    return rc < 0 ? 0 : 1;
}
