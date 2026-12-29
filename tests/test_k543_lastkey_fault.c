/* K543: a SOUND store, and reads of a level 1 segment's last block that fail. The last key is learned at open,
 * where a failure is ignored; overlaps() reads it again, and on a tree that takes that failure for "apart" a
 * compaction drops delete marks while the segment stays. Arms: the read fails with EIO at open and in the
 * compaction; only in the compaction; the same with a failed malloc (ENOMEM). Rows 0..99 are deleted and
 * 100..199 rewritten, then compaction, then a reopen. A deleted row that comes back or an old value fails.
 * The new-low-row arms also write one row below the old segment, so rewritten rows are looked up in it.
 *
 * The faults are injected under kv_seg.c alone and only while kv_seg_last_key() is on the stack:
 * link with -Wl,--wrap=pread -Wl,--wrap=malloc -Wl,--wrap=fsync (macOS: compile kv_seg.c with -Dpread=__wrap_pread
 * -Dmalloc=__wrap_malloc). */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/stat.h>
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
static _Atomic int fail_read, fail_alloc, fail_l1_only; /* _Atomic: arms E set them under a running compactor */
static _Atomic unsigned failed_reads, failed_allocs;
static _Atomic int fail_merge; /* reads of a level 1 input outside kv_seg_last_key: the merge's own */
static _Atomic int outside_open; /* arms E: allocations still to fail in the compaction's reads of the last block */

#ifdef __APPLE__
#define __real_pread pread
#define __real_malloc malloc
#else
ssize_t __real_pread(int fd, void *p, size_t n, off_t off);
void *__real_malloc(size_t n);
#endif

static int level1(int fd)
{
    char path[1024] = {0};
#ifdef __APPLE__
    if (fcntl(fd, F_GETPATH, path))
        return 0;
#else
    char proc[64];
    snprintf(proc, sizeof(proc), "/proc/self/fd/%d", fd);
    if (readlink(proc, path, sizeof(path) - 1) < 0)
        return 0;
#endif
    return strstr(path, "/seg-1-") != NULL;
}

static int in_last_key(void)
{
    void *frame[16];
    int n = backtrace(frame, 16);
    char **name = backtrace_symbols(frame, n);
    int in = 0, open = 0;

    for (int i = 0; name && i < n; i++) {
        in |= strstr(name[i], "kv_seg_last_key") != NULL;
        open |= strstr(name[i], "kv_seg_open") != NULL;
    }
    free(name);
    return in ? 1 + open : 0; /* 2: inside an open */
}

static int fail_fsync; /* errno every fsync fails with: the segment writers', on their finish threads */
int __real_fsync(int fd);
int __wrap_fsync(int fd)
{
    int err = __atomic_load_n(&fail_fsync, __ATOMIC_ACQUIRE);
    if (err) {
        errno = err;
        return -1;
    }
    return __real_fsync(fd);
}

ssize_t __wrap_pread(int fd, void *p, size_t n, off_t off)
{
    if (fail_read && in_last_key() && (!fail_l1_only || level1(fd))) {
        failed_reads++;
        errno = EIO;
        return -1;
    }
    if (fail_merge && !in_last_key() && level1(fd)) {
        failed_reads++;
        errno = EIO;
        return -1;
    }
    return __real_pread(fd, p, n, off);
}

void *__wrap_malloc(size_t n)
{
    if (outside_open && in_last_key() == 1) {
        outside_open--;
        failed_allocs++;
        errno = ENOMEM;
        return NULL;
    }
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
    printf("K543-lastkey %-26s %-13s %3u of %u deleted rows readable, %3u of %u rewritten rows old, %u other\n", arm,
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
    printf("K543-lastkey %-26s open %s, %u reads and %u allocations failed\n", name, kv ? "succeeded" : "REFUSED",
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
    printf("K543-lastkey %-26s compaction rc %d (%s), %u reads and %u allocations failed\n", name, rc,
           rc == EFS_OK ? "success" : "failed", failed_reads, failed_allocs);
    bad = look(kv, name, "after it");
    if (!at_open) { /* only the new file fails: it must not replace the old ones */
        int refused = rc != EFS_OK && efs_kv_lsm_store_bad(kv) == !enomem;
        if (enomem) /* a passing cause: the same store merges again */
            refused &= efs_kv_lsm_compact(kv) == EFS_OK && !look(kv, name, "merged again");
        printf("K543-lastkey %-26s unreadable output %s, store_bad %d\n", name, refused ? "refused" : "ACCEPTED",
               efs_kv_lsm_store_bad(kv));
        bad |= !refused;
    }
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    bad |= look(kv, name, "after reopen");
    efs_kv_lsm_close(kv);
    return bad;
}

/* The merge cannot READ a block of an input: a failed store, and no output. */
static int merge_read_arm(const char *root)
{
    char dir[EFS_TEST_PATH + 64];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL];
    uint32_t kl = 0;

    snprintf(dir, sizeof(dir), "%s/M-merge-input-EIO", root);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    for (uint32_t i = 0; i < 2 * GONE; i++) {
        row(i, k, &kl, v, 'n');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    failed_reads = 0;
    fail_merge = 1;
    int rc = efs_kv_lsm_compact(kv);
    fail_merge = 0;
    int bad = efs_kv_lsm_store_bad(kv);
    printf("K543-lastkey %-26s compaction rc %d, %u reads failed, store_bad %d\n", "M-merge-input-EIO", rc, failed_reads, bad);
    efs_kv_lsm_close(kv);
    return !(failed_reads && rc != EFS_OK && bad);
}

/* The flush cannot read its own new file back: refused, the log stays, every row is served and comes back. */
static int flush_read_arm(const char *root)
{
    char dir[EFS_TEST_PATH + 64], path[EFS_TEST_PATH + 384];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL], got[VAL];
    uint32_t kl = 0, served = 0, back = 0;
    off_t wal = 0;

    snprintf(dir, sizeof(dir), "%s/L-flush-readback-EIO", root);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    failed_reads = 0;
    fail_read = 1;
    int rc = efs_kv_lsm_flush(kv);
    if (rc == EFS_OK)
        rc = efs_kv_lsm_quiesce(kv);
    fail_read = 0;
    int bad = efs_kv_lsm_store_bad(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        size_t n = sizeof(got);
        row(i, k, &kl, v, 'o');
        served += efs_kv_get(kv, k, kl, got, &n) == EFS_OK && !memcmp(got, v, VAL);
    }
    DIR *d = opendir(dir);
    struct dirent *e;
    assert(d);
    while ((e = readdir(d))) {
        struct stat st;
        snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
        if (strstr(e->d_name, "wal") && !stat(path, &st))
            wal += st.st_size;
    }
    closedir(d);
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        size_t n = sizeof(got);
        row(i, k, &kl, v, 'o');
        back += efs_kv_get(kv, k, kl, got, &n) == EFS_OK && !memcmp(got, v, VAL);
    }
    efs_kv_lsm_close(kv);
    int ok = failed_reads && rc != EFS_OK && bad && wal >= ROWS * VAL && served == ROWS && back == ROWS;
    printf("K543-lastkey %-26s flush rc %d, store_bad %d, log %lld bytes, %u served, %u back: %s\n",
           "L-flush-readback-EIO", rc, bad, (long long)wal, served, back, ok ? "PASS" : "FAIL");
    return !ok;
}

/* The merge's range step cannot read a level 0 file's last key: a failed store, as for any input it cannot read. */
static int range_read_arm(const char *root)
{
    char dir[EFS_TEST_PATH + 64];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL];
    uint32_t kl = 0;

    snprintf(dir, sizeof(dir), "%s/R-level0-last-key-EIO", root);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
    failed_reads = 0;
    fail_read = 1;
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    int rc = efs_kv_lsm_compact(kv);
    fail_read = 0;
    int bad = efs_kv_lsm_store_bad(kv);
    printf("K543-lastkey %-26s compaction rc %d, %u reads failed, store_bad %d\n", "R-level0-last-key-EIO", rc,
           failed_reads, bad);
    efs_kv_lsm_close(kv);
    return !(failed_reads && rc != EFS_OK && bad);
}

/* The last block does not PARSE: bit 20 of the value length of its middle entry. The walk stops there and the
 * entry before becomes the last key, with no error. Rows of the first blocks are then deleted or rewritten: the
 * compaction must not answer success with a deleted row back or an old value. */
static void damage(const char *dir, int tail)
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
    if (tail == 2) { /* a middle record swallows its neighbour exactly, so the walk goes on; a later record is damaged */
        for (uint32_t i = 0; i < n / 2; i++)
            o += 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
        uint32_t here = 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
        uint32_t next = 9 + efs_load_le32(b + o + here + 1) + efs_load_le32(b + o + here + 5);
        uint32_t far = o + here + next;
        far += 9 + efs_load_le32(b + far + 1) + efs_load_le32(b + far + 5);
        uint32_t vl = efs_load_le32(b + o + 5) + next;
        uint8_t le[4] = {(uint8_t)vl, (uint8_t)(vl >> 8), (uint8_t)(vl >> 16), (uint8_t)(vl >> 24)}, op = 0x7f;
        assert(pwrite(fd, le, 4, o + 5) == 4 && pwrite(fd, &op, 1, far) == 1 && close(fd) == 0);
        return;
    }
    if (tail) { /* the last record but one swallows the last but 4 bytes: every length up to there is in bounds */
        for (uint32_t i = 0; i < n - 2; i++)
            o += 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
        uint32_t vl = efs_load_le32(b + o + 5) + (off + len - (o + 9 + efs_load_le32(b + o + 1) +
                                                             efs_load_le32(b + o + 5))) - 4;
        uint8_t le[4] = {(uint8_t)vl, (uint8_t)(vl >> 8), (uint8_t)(vl >> 16), (uint8_t)(vl >> 24)};
        assert(pwrite(fd, le, 4, o + 5) == 4 && close(fd) == 0);
        return;
    }
    for (uint32_t i = 0; i < n / 2; i++)
        o += 9 + efs_load_le32(b + o + 1) + efs_load_le32(b + o + 5);
    uint8_t c = b[o + 7] ^ 0x10;
    assert(pwrite(fd, &c, 1, o + 7) == 1 && close(fd) == 0);
}

static int parse_arm(const char *root)
{
    char dir[EFS_TEST_PATH + 64];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL];
    uint32_t kl = 0;

    snprintf(dir, sizeof(dir), "%s/parse", root);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
    damage(dir, 0);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < 2 * GONE; i++) {
        row(i, k, &kl, v, 'n');
        assert((i < GONE ? efs_kv_del(kv, k, kl) : efs_kv_put(kv, k, kl, v, VAL)) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    int rc = efs_kv_lsm_compact(kv);
    printf("K543-lastkey %-26s compaction rc %d (%s)\n", "D-last-block-unparsable", rc,
           rc == EFS_OK ? "success" : "failed");
    int bad = look(kv, "D-last-block-unparsable", "after it");
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    bad |= look(kv, "D-last-block-unparsable", "after reopen");
    efs_kv_lsm_close(kv);
    return bad;
}

/* Lines of the file that say the store takes no more changes. named: a segment's last key could not be used, so the
 * line names it and says to give the store up; else it was a passing cause and the line says neither. */
static int stop_lines(const char *log, int named)
{
    char line[1024];
    int n = 0;
    FILE *f = fopen(log, "r");
    assert(f);
    while (fgets(line, sizeof(line), f))
        if (strstr(line, "takes no more metadata changes")) {
            printf("  %s", line);
            assert(named ? strstr(line, "seg-1-") && strstr(line, "do not let it supply its metadata") &&
                           strstr(line, "(K543)")
                         : !strstr(line, "seg-1-") && !strstr(line, "do not let") && !strstr(line, "K543") &&
                           strstr(line, "until it is restarted"));
            n++;
        }
    fclose(f);
    return n;
}

/* The compaction as a member runs it, on its own thread. The level 1 byte count reads the key first and only skips
 * the segment on a failure, so overlaps() fails when the SECOND read fails too: with one failed allocation nothing
 * happens, with two the compaction fails and the store takes no write until it is reopened. */
static int background_arm(const char *root, const char *name, int nfail, int eio)
{
    struct efs_kv_lsm_cfg one = cfg;
    char dir[EFS_TEST_PATH + 64];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL];
    uint32_t kl = 0;

    one.l0_max = 1; /* the first flush starts the compactor */
    snprintf(dir, sizeof(dir), "%s/%s", root, name);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
    _Atomic int *fault = eio ? &fail_read : &fail_alloc;
    failed_allocs = failed_reads = 0;
    fail_l1_only = 1; /* E3 is one bad block of the level 1 segment, not every last block of the store */
    *fault = 1; /* the key is not learned at open */
    kv = efs_kv_lsm_open(dir, &one);
    *fault = 0;
    assert(kv && failed_allocs + failed_reads);
    for (uint32_t i = 0; i < 2 * GONE; i++) {
        row(i, k, &kl, v, 'n');
        assert((i < GONE ? efs_kv_del(kv, k, kl) : efs_kv_put(kv, k, kl, v, VAL)) == EFS_OK);
    }
    failed_allocs = 0;
    char log[EFS_TEST_PATH + 80];
    snprintf(log, sizeof(log), "%s.log", dir);
    int saved = dup(2);
    fflush(stderr);
    assert(freopen(log, "w", stderr));
    outside_open = nfail;
    fail_read = eio;
    int flush = efs_kv_lsm_flush(kv), quiesce = efs_kv_lsm_quiesce(kv);
    /* A second try, the fault still armed: the line is printed once per store. */
    outside_open = nfail;
    int again = efs_kv_lsm_flush(kv), again_q = efs_kv_lsm_quiesce(kv);
    outside_open = 0;
    fail_read = 0;
    fail_l1_only = 0;
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    int said = stop_lines(log, eio), want = eio || nfail == 2;
    printf("K543-lastkey %-26s second flush rc %d, quiesce rc %d; %d line(s), expected %d\n", name, again, again_q,
           said, want);
    row(3 * GONE, k, &kl, v, 'n');
    int put = efs_kv_put(kv, k, kl, v, VAL);
    printf("K543-lastkey %-26s %u allocations failed, flush rc %d, quiesce rc %d, then put() rc %d\n", name,
           failed_allocs, flush, quiesce, put);
    /* K545: only an unreadable segment or EIO makes the store bad; a failed malloc does not. */
    printf("K543-lastkey %-26s store_bad %d, expected %d\n", name, efs_kv_lsm_store_bad(kv), eio);
    int bad = look(kv, name, "after it") | (said != want) | (efs_kv_lsm_store_bad(kv) != eio);
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    printf("K543-lastkey %-26s after reopen put() rc %d\n", name, efs_kv_put(kv, k, kl, v, VAL));
    bad |= look(kv, name, "after reopen");
    efs_kv_lsm_close(kv);
    return bad;
}

/* K545: a flush refused room (the file size limit standing in for a full drive: EFBIG) fails the flush and takes no
 * more writes, but says nothing against the store. */
static int full_arm(const char *root)
{
    char dir[EFS_TEST_PATH + 64];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL];
    uint32_t kl = 0;
    struct rlimit was, small;

    snprintf(dir, sizeof(dir), "%s/full", root);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    signal(SIGXFSZ, SIG_IGN);
    assert(!getrlimit(RLIMIT_FSIZE, &was));
    small = was;
    small.rlim_cur = 4096;
    fflush(stdout);
    assert(!setrlimit(RLIMIT_FSIZE, &small));
    int rc = efs_kv_lsm_flush(kv);
    if (rc == EFS_OK)
        rc = efs_kv_lsm_quiesce(kv);
    assert(!setrlimit(RLIMIT_FSIZE, &was));
    int bad = rc == EFS_OK || efs_kv_lsm_store_bad(kv);
    printf("K543-lastkey %-26s flush rc %d, store_bad %d\n", "F-no-room", rc, efs_kv_lsm_store_bad(kv));
    efs_kv_lsm_close(kv);
    /* a full drive met by the log itself is not a bad store either */
    snprintf(dir, sizeof(dir), "%s/full-log", root);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    small.rlim_cur = 1u << 20;
    assert(!setrlimit(RLIMIT_FSIZE, &small));
    int put = EFS_OK;
    for (uint32_t i = 0; i < 100000 && put == EFS_OK; i++) {
        row(i, k, &kl, v, 'o');
        put = efs_kv_put(kv, k, kl, v, VAL);
    }
    assert(!setrlimit(RLIMIT_FSIZE, &was));
    printf("K543-lastkey %-26s put rc %d, store_bad %d\n", "F-no-room-log", put, efs_kv_lsm_store_bad(kv));
    bad |= put == EFS_OK || efs_kv_lsm_store_bad(kv);
    efs_kv_lsm_close(kv);
    return bad;
}

/* K545: a segment's write fails. EIO, and EROFS (a file system turned read-only), make the store bad; no space does
 * not. Keys of several shards give several ranges, so the segments finish on threads of their own, whose errno the
 * flush thread never sees. */
static int write_arm(const char *root, const char *name, int err, int want)
{
    char dir[EFS_TEST_PATH + 64];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL];
    uint32_t kl = 0;

    snprintf(dir, sizeof(dir), "%s/%s", root, name);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    memset(v, 'o', VAL);
    for (uint32_t i = 0; i < 64; i++) {
        assert(efs_kv_key_inode((uint16_t)(i % 16 * 256), i + 10, k, &kl) == EFS_OK);
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    __atomic_store_n(&fail_fsync, err, __ATOMIC_RELEASE);
    int rc = efs_kv_lsm_flush(kv);
    if (rc == EFS_OK)
        rc = efs_kv_lsm_quiesce(kv);
    __atomic_store_n(&fail_fsync, 0, __ATOMIC_RELEASE);
    int bad = rc == EFS_OK || efs_kv_lsm_store_bad(kv) != want;
    printf("K543-lastkey %-26s flush rc %d, store_bad %d, expected %d\n", name, rc, efs_kv_lsm_store_bad(kv), want);
    efs_kv_lsm_close(kv);
    return bad;
}

static int count_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    (void)k; (void)kl; (void)v; (void)vl;
    ++*(uint32_t *)u;
    return 0;
}

/* The last block parses short. A get of a row behind the damage, a scan and a merge each fail: never "absent", never
 * fewer rows with success. */
static int short_arm(const char *root, const char *name, int tail)
{
    char dir[EFS_TEST_PATH + 64];
    uint8_t k[EFS_KV_KEY_MAX], v[VAL], got[VAL];
    static uint8_t wide[1u << 16];
    uint32_t kl = 0, seen = 0;
    size_t n = sizeof(got);

    snprintf(dir, sizeof(dir), "%s/%s", root, name);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        row(i, k, &kl, v, 'o');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_compact(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
    damage(dir, tail);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    row(ROWS - 1, k, &kl, v, 'o');
    int get = efs_kv_get(kv, k, kl, got, &n);
    int scan = efs_kv_scan(kv, count_cb, &seen);
    struct efs_kv_lsm_snapshot *snap = NULL;
    uint32_t snapped = 0;
    assert(efs_kv_lsm_snapshot_pin(kv, 1u << 20, &snap) == EFS_OK);
    int sscan = efs_kv_lsm_snapshot_scan(snap, (const uint8_t *)"", 0, NULL, 0, count_cb, &snapped);
    /* a key the live get refuses must not be answered through a snapshot's point get */
    int sget = 0;
    for (uint32_t i = 0; i < ROWS; i++) {
        uint32_t m = sizeof(wide);
        size_t ln = sizeof(wide);
        row(i, k, &kl, v, 'o');
        int live = efs_kv_get(kv, k, kl, wide, &ln);
        int g = efs_kv_lsm_snapshot_get(snap, k, kl, wide, &m);
        if (live != EFS_OK && live != EFS_ERR_NOT_FOUND && (g == EFS_OK || g == EFS_ERR_NOT_FOUND) && !sget++)
            printf("K543-lastkey %-26s row %u: live get rc %d, snapshot get rc %d, %u bytes (%u written)\n", name, i,
                   live, g, g ? 0 : m, VAL);
    }
    efs_kv_lsm_snapshot_release(snap);
    printf("K543-lastkey %-26s snapshot scan rc %d after %u rows\n", name, sscan, snapped);
    for (uint32_t i = 0; i < ROWS / 2; i++) { /* enough new rows that the merge is due and reads the old file */
        row(i, k, &kl, v, 'n');
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    int merge = efs_kv_lsm_compact(kv);
    assert(merge != EFS_ERR_BUSY); /* a merge that is not due proves nothing */
    if (merge == EFS_OK) {
        uint32_t after = 0;
        int rc = efs_kv_scan(kv, count_cb, &after);
        printf("K543-lastkey %-26s the merge PUBLISHED: then scan rc %d, %u of %u rows\n", name, rc, after, ROWS);
    }
    fflush(stdout);
    int bad = get == EFS_OK || get == EFS_ERR_NOT_FOUND || scan == EFS_OK || sscan == EFS_OK || sget || merge == EFS_OK;
    printf("K543-lastkey %-26s get rc %d, scan rc %d after %u of %u rows, merge rc %d: %s\n", name, get, scan, seen,
           ROWS, merge, bad ? "FAIL" : "PASS");
    efs_kv_lsm_close(kv);
    return bad;
}

int main(void)
{
    char root[EFS_TEST_PATH];
    int failed = 0;

    efs_test_path(root, sizeof(root), "efs-k543-XXXXXX");
    assert(efs_test_mkdtemp(root));
    failed |= arm(root, "A-EIO-open-and-compaction", 1, 0, 0);
    failed |= arm(root, "B-EIO-compaction-only", 0, 0, 0);
    failed |= arm(root, "C-ENOMEM-open-and-compaction", 1, 1, 0);
    failed |= arm(root, "C2-ENOMEM-compaction-only", 0, 1, 0);
    failed |= arm(root, "A-EIO-new-low-row", 1, 0, 1);
    failed |= arm(root, "C-ENOMEM-new-low-row", 1, 1, 1);
    failed |= parse_arm(root);
    failed |= short_arm(root, "D-short-get-scan-merge", 0);
    failed |= short_arm(root, "D-tail-get-scan-merge", 1);
    failed |= short_arm(root, "D-swallow-get-scan-merge", 2);
    failed |= background_arm(root, "E1-ENOMEM-once", 1, 0);
    failed |= background_arm(root, "E2-ENOMEM-twice", 2, 0);
    failed |= background_arm(root, "E3-EIO", 0, 1);
    failed |= full_arm(root);
    failed |= merge_read_arm(root);
    failed |= flush_read_arm(root);
    failed |= range_read_arm(root);
    failed |= write_arm(root, "W-EIO", EIO, 1);
    failed |= write_arm(root, "W-EROFS", EROFS, 1);
    failed |= write_arm(root, "W-ENOSPC", ENOSPC, 0);
    printf("K543-lastkey %s\n", failed ? "FAIL" : "PASS");
    return failed;
}
