/* K506: a SOUND store, and reads of a level 1 segment's last block that fail. The last key is learned at open,
 * where a failure is ignored; overlaps() reads it again, and on a tree that takes that failure for "apart" a
 * compaction drops delete marks while the segment stays. Arms: the read fails with EIO at open and in the
 * compaction; only in the compaction; the same with a failed malloc (ENOMEM). Rows 0..99 are deleted and
 * 100..199 rewritten, then compaction, then a reopen. A deleted row that comes back or an old value fails.
 * The new-low-row arms also write one row below the old segment, so rewritten rows are looked up in it.
 *
 * The faults are injected under kv_seg.c alone and only while kv_seg_last_key() is on the stack:
 * link with -Wl,--wrap=pread -Wl,--wrap=malloc (macOS: compile kv_seg.c with -Dpread=__wrap_pread
 * -Dmalloc=__wrap_malloc). */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include <assert.h>
#include <errno.h>
#include <execinfo.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"

#define ROWS 600u
#define VAL 64u
#define GONE 100u
static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};
static _Atomic int fail_read, fail_alloc; /* a KV thread reads them */
static unsigned failed_reads, failed_allocs;

#ifdef __APPLE__
#define __real_pread pread
#define __real_malloc malloc
#else
ssize_t __real_pread(int fd, void *p, size_t n, off_t off);
void *__real_malloc(size_t n);
#endif

static int in_last_key(void)
{
    void *frame[16];
    int n = backtrace(frame, 16);
    char **name = backtrace_symbols(frame, n);
    int in = 0;

    for (int i = 0; name && i < n; i++)
        in |= strstr(name[i], "kv_seg_last_key") != NULL;
    free(name);
    return in;
}

ssize_t __wrap_pread(int fd, void *p, size_t n, off_t off)
{
    if (fail_read && in_last_key()) {
        failed_reads++;
        errno = EIO;
        return -1;
    }
    return __real_pread(fd, p, n, off);
}

void *__wrap_malloc(size_t n)
{
    if (fail_alloc && in_last_key()) {
        failed_allocs++;
        errno = ENOMEM;
        return NULL;
    }
    return __real_malloc(n);
}

static void row(uint32_t i, uint8_t *key, uint32_t *kl, uint8_t *val, char fill)
{
    assert(efs_kv_key_inode(0, i + 10, key, kl) == EFS_OK);
    memset(val, fill, VAL);
}

static int look(struct efs_kv *kv, const char *arm, const char *when)
{
    uint32_t back = 0, old = 0, other = 0;

    for (uint32_t i = 0; i < 2 * GONE; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[VAL], got[VAL * 2];
        uint32_t kl = 0, n = sizeof(got);
        row(i, k, &kl, v, 'n');
        int rc = efs_kv_get(kv, k, kl, got, &n);
        if (i < GONE) {
            back += rc == EFS_OK;
            other += rc != EFS_OK && rc != EFS_ERR_NOT_FOUND;
        } else if (rc == EFS_OK && got[0] == 'o')
            old++;
        else
            other += !(rc == EFS_OK && n == VAL && !memcmp(got, v, VAL));
    }
    printf("K506-lastkey %-26s %-13s %3u of %u deleted rows readable, %3u of %u rewritten rows old, %u other\n", arm,
           when, back, GONE, old, GONE, other);
    return back || old || other;
}

static int arm(const char *root, const char *name, int at_open, int enomem, int low)
{
    char dir[EFS_TEST_PATH + 64];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL];
    uint32_t kl = 0;
    int bad;
    _Atomic int *fault = enomem ? &fail_alloc : &fail_read;

    snprintf(dir, sizeof(dir), "%s/%s", root, name);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    efs_kv_lsm_close(kv);

    failed_reads = failed_allocs = 0;
    *fault = at_open;
    kv = efs_kv_lsm_open(dir, &cfg);
    *fault = 0;
    assert(!at_open || failed_reads + failed_allocs); /* else the fault never engaged */
    printf("K506-lastkey %-26s open %s, %u reads and %u allocations failed\n", name, kv ? "succeeded" : "REFUSED",
           failed_reads, failed_allocs);
    if (!kv)
        return 0;
    for (uint32_t i = 0; i < 2 * GONE; i++) {
        row(i, k, &kl, v, 'n');
        assert((i < GONE ? efs_kv_del(kv, k, kl) : efs_kv_put(kv, k, kl, v, VAL)) == EFS_OK);
    }
    if (low) { /* one new row below the old segment's first key: the output then starts before it */
        assert(efs_kv_key_inode(0, 1, k, &kl) == EFS_OK);
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    failed_reads = failed_allocs = 0;
    *fault = 1;
    int rc = efs_kv_lsm_compact(kv);
    *fault = 0;
    assert(failed_reads + failed_allocs);
    printf("K506-lastkey %-26s compaction rc %d (%s), %u reads and %u allocations failed\n", name, rc,
           rc == EFS_OK ? "success" : "failed", failed_reads, failed_allocs);
    bad = look(kv, name, "after it");
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    bad |= look(kv, name, "after reopen");
    efs_kv_lsm_close(kv);
    return bad;
}

int main(void)
{
    char root[EFS_TEST_PATH];
    int failed = 0;

    efs_test_path(root, sizeof(root), "efs-k506l-XXXXXX");
    assert(efs_test_mkdtemp(root));
    failed |= arm(root, "A-EIO-open-and-compaction", 1, 0, 0);
    failed |= arm(root, "B-EIO-compaction-only", 0, 0, 0);
    failed |= arm(root, "C-ENOMEM-open-and-compaction", 1, 1, 0);
    failed |= arm(root, "C2-ENOMEM-compaction-only", 0, 1, 0);
    failed |= arm(root, "A-EIO-new-low-row", 1, 0, 1);
    failed |= arm(root, "C-ENOMEM-new-low-row", 1, 1, 1);
    printf("K506-lastkey %s\n", failed ? "FAIL" : "PASS");
    return failed;
}
