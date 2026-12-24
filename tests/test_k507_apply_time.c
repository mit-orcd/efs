/* K507: a read error on the store's own block halts apply by time, not by count: EFS_ERR_STORE only once the same
 * block failed on every attempt across the apply dwell, at least three of them. A good read clears the count; a
 * block that does not validate (a short read) halts at once.
 * link with -Wl,--wrap=pread (macOS: compile kv_seg.c with -Dpread=__wrap_pread) */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"

#ifdef __APPLE__
#define __real_pread pread
#endif
ssize_t __real_pread(int fd, void *p, size_t n, off_t off);

#define DWELL_MS 300u
static _Atomic int fault; /* 0 none, 1 EIO, 2 short; _Atomic: a KV thread reads it */

ssize_t __wrap_pread(int fd, void *p, size_t n, off_t off)
{
    if (fault == 1) {
        errno = EIO;
        return -1;
    }
    return fault == 2 ? 0 : __real_pread(fd, p, n, off);
}

static const struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC};
static char dir[EFS_TEST_PATH + 32];
static struct efs_kv *kv;

static void reopen(void) /* nothing cached, nothing counted */
{
    fault = 0;
    if (kv)
        efs_kv_lsm_close(kv);
    assert((kv = efs_kv_lsm_open(dir, &cfg)));
    efs_kv_lsm_set_apply_io_dwell(kv, DWELL_MS);
}

/* One apply attempt that looks one row up: what apply_end answers. */
static int attempt(int with)
{
    uint8_t k[EFS_KV_KEY_MAX], got[128];
    uint32_t kl, n = sizeof(got);
    assert(efs_kv_key_inode(0, 310, k, &kl) == EFS_OK && efs_kv_lsm_apply_begin(kv) == EFS_OK);
    fault = with;
    (void)efs_kv_get(kv, k, kl, got, &n);
    fault = 0;
    return efs_kv_lsm_apply_end(kv, NULL);
}

static unsigned counted(void)
{
    struct efs_kv_read_state rs;
    efs_kv_lsm_read_state(&rs);
    return rs.pass;
}

static int bad;
#define WANT(x, what) do { int ok_ = !!(x); bad += !ok_; printf("K507-time %-52s %s\n", what, ok_ ? "ok" : "FAIL"); } while (0)

int main(void)
{
    char root[EFS_TEST_PATH];
    uint8_t k[EFS_KV_KEY_MAX], v[64] = {0};
    uint32_t kl;

    efs_test_path(root, sizeof(root), "efs-k507t-XXXXXX");
    assert(efs_test_mkdtemp(root));
    snprintf(dir, sizeof(dir), "%s/store", root);
    reopen();
    for (uint32_t i = 0; i < 600; i++) {
        assert(efs_kv_key_inode(0, i + 10, k, &kl) == EFS_OK && efs_kv_put(kv, k, kl, v, sizeof(v)) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);

    reopen();
    int quick = 1;
    for (int i = 0; i < 10; i++)
        quick &= attempt(1) == EFS_ERR_IO;
    WANT(quick && counted() == 10, "ten attempts at once stay retried");
    usleep((DWELL_MS + 50) * 1000);
    WANT(attempt(1) == EFS_ERR_STORE, "still failing after the dwell halts");

    reopen();
    int first = attempt(1);
    usleep((DWELL_MS + 50) * 1000);
    WANT(first == EFS_ERR_IO && attempt(1) == EFS_ERR_IO, "two attempts across the dwell do not halt");
    WANT(attempt(1) == EFS_ERR_STORE, "the third does");

    reopen();
    first = attempt(1) == EFS_ERR_IO && attempt(1) == EFS_ERR_IO;
    usleep(100 * 1000);
    int healed = attempt(0);
    WANT(first && healed == EFS_OK && counted() == 0, "an error of 100 ms ends with the member applying again");

    reopen();
    WANT(attempt(2) == EFS_ERR_STORE, "a block that does not validate halts at once");
    efs_kv_lsm_close(kv);
    printf("K507-time %s\n", bad ? "FAIL" : "PASS");
    return bad != 0;
}
