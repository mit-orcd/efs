/* K506/K507: one entry of a segment says its key and value are 0xFFFFFFFF bytes long, so a 32-bit sum of the
 * two wraps and passes a bounds check (devel and 1.0 then read past a heap block: efsd SIGSEGV). Once in the
 * last block (read at open) and once in a middle one, the rows are read back by get, scan and compaction, each
 * in its own process. A crash, a wrong or missing row without an error, or "not found" fails the test. */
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
#include <sys/wait.h>
#include <unistd.h>
#include "test_tmpdir.h"
#if __has_include("seg_resum.h")
#include "seg_resum.h" /* trees with block sums: re-sealed, the length check itself is what is met */
#define RESUM 1
#else
#define RESUM 0
#endif

#define ROWS 600u
#define VAL 64u
enum { RIGHT = 10, WRONG, STORE_ERROR, PROTO_ERROR, OTHER_ERROR };
enum { GET, SCAN, COMPACT, NREAD };
#define STORE_RC (-38) /* EFS_ERR_STORE; devel has no name for it */

static int kind(int rc)
{
    return rc == STORE_RC ? STORE_ERROR : rc == EFS_ERR_PROTO ? PROTO_ERROR : OTHER_ERROR;
}
static const char *const rname[NREAD] = {"get", "scan", "compaction"};
static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};

static void row(uint32_t i, uint8_t *key, uint32_t *kl, uint8_t *val)
{
    assert(efs_kv_key_inode(0, i + 1, key, kl) == EFS_OK);
    memset(val, 'a' + i % 26, VAL);
}

static int get_all(struct efs_kv *kv)
{
    int out = RIGHT, first_rc = 0;
    uint32_t right = 0, missing = 0, wrong = 0, errors = 0;

    for (uint32_t i = 0; i < ROWS; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[VAL], got[VAL * 2];
        uint32_t kl = 0, n = sizeof(got);
        row(i, k, &kl, v);
        int rc = efs_kv_get(kv, k, kl, got, &n);
        if (rc == EFS_ERR_NOT_FOUND)
            missing++;
        else if (rc != EFS_OK) {
            errors++;
            first_rc = first_rc ? first_rc : rc;
        } else if (n != VAL || memcmp(got, v, VAL))
            wrong++;
        else
            right++;
    }
    printf("    %u rows right, %u \"not found\", %u wrong bytes, %u errors (first rc %d)\n", right, missing, wrong,
           errors, first_rc);
    fflush(stdout);
    if (missing || wrong)
        return WRONG;
    if (errors)
        out = kind(first_rc);
    return out;
}

static int count_row(void *user, const uint8_t *key, uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    (void)key;
    (void)klen;
    (void)val;
    (void)vlen;
    ++*(uint32_t *)user;
    return EFS_OK;
}

static int read_back(const char *dir, int reader)
{
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    uint32_t seen = 0;
    int rc;

    if (!kv)
        return OTHER_ERROR;
    if (reader == SCAN) {
        rc = efs_kv_scan(kv, count_row, &seen);
        printf("    %u rows given to the caller, rc %d\n", seen, rc);
        fflush(stdout);
        if (rc != EFS_OK)
            return kind(rc);
        return seen == ROWS ? RIGHT : WRONG;
    }
    if (reader == COMPACT && (rc = efs_kv_lsm_compact(kv)) != EFS_OK) {
        printf("    compaction rc %d\n", rc);
        fflush(stdout);
        return kind(rc);
    }
    return get_all(kv);
}

static void segment(const char *dir, char *path, size_t cap)
{
    DIR *d = opendir(dir);
    struct dirent *e;

    assert(d);
    path[0] = 0;
    while ((e = readdir(d)))
        if (!strncmp(e->d_name, "seg-", 4)) {
            assert(!path[0]);
            snprintf(path, cap, "%s/%s", dir, e->d_name);
        }
    closedir(d);
    assert(path[0]);
}

/* A new store of one segment; `which` block's last entry gets both lengths all ones (-1: none). */
static void make(const char *dir, int which)
{
    char path[EFS_TEST_PATH + 320];
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);

    assert(kv);
    for (uint32_t i = 0; i < ROWS; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[VAL];
        uint32_t kl = 0;
        row(i, k, &kl, v);
        assert(efs_kv_put(kv, k, kl, v, VAL) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
    if (which < 0)
        return;
    segment(dir, path, sizeof(path));
    static uint8_t b[1u << 20];
    int fd = open(path, O_RDWR);
    ssize_t size = read(fd, b, sizeof(b));
    assert(size > 32 && size < (ssize_t)sizeof(b));
    const uint8_t *foot = b + size - 32;
    uint64_t at = efs_load_le32(foot) | (uint64_t)efs_load_le32(foot + 4) << 32;
    uint32_t nblocks = efs_load_le32(foot + 12);
    assert(nblocks > 2);
    uint32_t want = which ? nblocks - 1 : nblocks / 2, p = 0, off = 0, len = 0;
    for (uint32_t i = 0; i <= want; i++) {
        uint32_t klen = efs_load_le32(b + at + p);
        off = efs_load_le32(b + at + p + 4 + klen); /* under 4 GiB: the low half is the offset */
        len = efs_load_le32(b + at + p + 4 + klen + 8);
        p += 4 + klen + 12 + (RESUM ? 4 : 0);
    }
    uint32_t e = off, last = off;
    while (e < off + len) {
        last = e;
        e += 9 + efs_load_le32(b + e + 1) + efs_load_le32(b + e + 5);
    }
    assert(e == off + len);
    memset(b + last + 1, 0xff, 8);
    assert(pwrite(fd, b + last + 1, 8, last + 1) == 8 && close(fd) == 0);
#if RESUM
    assert(seg_resum(path) == 0);
#endif
}

int main(void)
{
    static const char *const where[] = {"sound store", "middle block", "last block"};
    char root[EFS_TEST_PATH], dir[EFS_TEST_PATH + 32];
    int failed = 0;

    efs_test_path(root, sizeof(root), "efs-k506w-XXXXXX");
    assert(efs_test_mkdtemp(root));
    for (int c = 0; c < 3; c++)
        for (int r = 0; r < NREAD; r++) {
            int st = 0;
            snprintf(dir, sizeof(dir), "%s/c%d-%d", root, c, r);
            make(dir, c - 1);
            fflush(stdout);
            pid_t pid = fork();
            assert(pid >= 0);
            if (!pid) {
                if (!getenv("K506_WRAP_VERBOSE"))
                    assert(freopen("/dev/null", "w", stderr));
                alarm(30);
                _exit(read_back(dir, r));
            }
            assert(waitpid(pid, &st, 0) == pid);
            int out = WIFEXITED(st) ? WEXITSTATUS(st) : -1;
            const char *said = out == RIGHT ? "all rows right"
                               : out == WRONG ? "WRONG or missing row, no error"
                               : out == STORE_ERROR ? "EFS_ERR_STORE"
                               : out == PROTO_ERROR ? "EFS_ERR_PROTO"
                               : out == OTHER_ERROR ? "another error" : "CRASH";
            printf("K506-wrap %-12s %-10s %s\n", where[c], rname[r], said);
            /* Without block sums the store's answer to a read is "does not validate" (-7); apply makes it -38. */
            failed |= c ? out != STORE_ERROR && !(!RESUM && out == PROTO_ERROR) : out != RIGHT;
        }
    printf("K506-wrap %s\n", failed ? "FAIL" : "PASS");
    return failed;
}
