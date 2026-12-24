/* K507: a compaction publishes while apply's lookup is reading a block, and that read then fails. The lookup held the
 * only reference to the replaced segment; the failure must be counted while it is still alive (ASan).
 * link with -Wl,--wrap=pread (macOS: compile kv_seg.c with -Dpread=__wrap_pread) */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"

#ifdef __APPLE__
#define __real_pread pread
#endif
ssize_t __real_pread(int fd, void *p, size_t n, off_t off);

static struct efs_kv *kv;
static _Atomic int armed;

static void *compact(void *arg)
{
    (void)arg;
    assert(efs_kv_lsm_compact(kv) == EFS_OK);
    return NULL;
}

ssize_t __wrap_pread(int fd, void *p, size_t n, off_t off)
{
    if (armed) {
        pthread_t t;
        armed = 0; /* the compaction's own reads pass */
        assert(!pthread_create(&t, NULL, compact, NULL) && !pthread_join(t, NULL));
        errno = EIO;
        return -1;
    }
    return __real_pread(fd, p, n, off);
}

static void put(uint32_t i, const uint8_t *v)
{
    uint8_t k[EFS_KV_KEY_MAX];
    uint32_t kl;
    assert(efs_kv_key_inode(0, i + 10, k, &kl) == EFS_OK && efs_kv_put(kv, k, kl, v, 64) == EFS_OK);
}

int main(void)
{
    static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};
    char root[EFS_TEST_PATH], dir[EFS_TEST_PATH + 32];
    uint8_t k[EFS_KV_KEY_MAX], v[64] = {0}, got[128];
    uint32_t kl, n = sizeof(got), l0 = 0, l1 = 0;

    efs_test_path(root, sizeof(root), "efs-k507c-XXXXXX");
    assert(efs_test_mkdtemp(root));
    snprintf(dir, sizeof(dir), "%s/store", root);
    assert((kv = efs_kv_lsm_open(dir, &cfg)));
    for (uint32_t i = 0; i < 600; i++)
        put(i, v);
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    for (uint32_t i = 0; i < 100; i++) { /* over 1/8 of L1, so the next compaction rewrites it */
        put(i, v);
        put(599 - i, v);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    efs_kv_lsm_close(kv); /* nothing cached */
    assert((kv = efs_kv_lsm_open(dir, &cfg)));

    assert(efs_kv_key_inode(0, 310, k, &kl) == EFS_OK);
    assert(efs_kv_lsm_apply_begin(kv) == EFS_OK);
    armed = 1;
    int rc = efs_kv_get(kv, k, kl, got, &n), end = efs_kv_lsm_apply_end(kv, NULL);
    assert(!armed);
    assert(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK);
    efs_kv_lsm_close(kv);
    int pass = rc == EFS_ERR_IO && end == EFS_ERR_IO && l0 == 0;
    printf("K507-apply-compact get rc %d, apply_end rc %d, L0 %u L1 %u: %s\n", rc, end, l0, l1, pass ? "PASS" : "FAIL");
    return !pass;
}
