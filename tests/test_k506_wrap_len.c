/* K506/K507: one entry of a segment carries lengths that make the 32-bit sum off + 9 + klen + vlen wrap, so it
 * passes a bounds check (devel and 1.0: efsd SIGSEGV). Four forms of the entry, each in the last block (parsed at
 * open for the last key) and in a middle one, read back by get, scan, compaction and image export, and by the
 * segment iterator itself, each in its own process. Anything but all rows or the store's error fails: a crash, an
 * endless walk, a row missing or wrong without an error, or an entry handed on with a wrong length. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/raft.h"
#include "../src/kv/kv_lsm_internal.h"
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <signal.h>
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
enum { RIGHT = 10, WRONG, STORE_ERROR, PROTO_ERROR, OTHER_ERROR, HANDED, ENDLESS };
enum { GET, SCAN, COMPACT, EXPORT, ITERATE, NREAD };
#define STORE_RC (-38) /* EFS_ERR_STORE; devel has no name for it */

static int kind(int rc)
{
    return rc == STORE_RC ? STORE_ERROR : rc == EFS_ERR_PROTO ? PROTO_ERROR : OTHER_ERROR;
}
static const char *const rname[NREAD] = {"get", "scan", "compaction", "export", "iterator"};
enum { SOUND, BOTH, KEY_HUGE, FORWARD, BACKWARD, BIT_VLEN, BIT_KLEN, NFORM };
static const char *const fname[NFORM] = {"sound store", "both all ones", "huge key", "wraps ahead", "wraps back", "one bit, vlen", "one bit, klen"};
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

struct walk {
    uint32_t rows, bad, longest_k, longest_v;
};

/* One row as a caller of the store gets it. The lengths are looked at, the bytes are not touched. */
static void seen_row(struct walk *w, uint32_t klen, uint32_t vlen)
{
    static uint32_t want;

    if (!want) {
        uint8_t k[EFS_KV_KEY_MAX], v[VAL];
        row(0, k, &want, v);
    }
    if (klen != want || vlen != VAL) {
        w->bad++;
        w->longest_k = klen > w->longest_k ? klen : w->longest_k;
        w->longest_v = vlen > w->longest_v ? vlen : w->longest_v;
    }
    if (++w->rows > ROWS * 4) {
        printf("    still being handed rows after %u\n", w->rows);
        fflush(stdout);
        _exit(ENDLESS);
    }
}

static int count_row(void *user, const uint8_t *key, uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    (void)key;
    (void)val;
    seen_row(user, klen, vlen);
    return EFS_OK;
}

static int walked(const struct walk *w, int rc)
{
    printf("    %u rows handed on, %u with a wrong length (longest key %u, value %u), rc %d\n", w->rows, w->bad,
           w->longest_k, w->longest_v, rc);
    fflush(stdout);
    if (w->bad)
        return HANDED;
    if (rc != EFS_OK)
        return kind(rc);
    return w->rows == ROWS ? RIGHT : WRONG;
}

static void segment(const char *dir, char *path, size_t cap);

static int read_back(const char *dir, int reader)
{
    struct walk w = {0};
    int rc;

    if (reader == ITERATE) { /* kv_seg_iter_next() itself, with no merge above it */
        char path[EFS_TEST_PATH + 320];
        struct kv_seg *s = NULL;
        struct kv_seg_iter *it = NULL;
        const uint8_t *k, *v;
        uint32_t kl, vl;
        uint8_t op;

        segment(dir, path, sizeof(path));
        if ((rc = kv_seg_open(path, &s)) != EFS_OK || (rc = kv_seg_iter_open(s, &it)) != EFS_OK)
            return walked(&w, rc);
        while ((rc = kv_seg_iter_next(it, &k, &kl, &v, &vl, &op)) == EFS_OK)
            seen_row(&w, kl, vl);
        return walked(&w, rc == EFS_ERR_NOT_FOUND ? EFS_OK : rc);
    }
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    if (!kv)
        return OTHER_ERROR;
    if (reader == SCAN)
        return walked(&w, efs_kv_scan(kv, count_row, &w));
    if (reader == EXPORT) {
        struct efs_kv_lsm_view *view = NULL;
        char image[EFS_TEST_PATH + 64];

        snprintf(image, sizeof(image), "%s/image", dir);
        if ((rc = efs_kv_lsm_view_pin(kv, &view)) == EFS_OK) {
            rc = efs_kv_lsm_view_export(view, efs_raft_shard_group(0), image);
            efs_kv_lsm_view_unpin(view);
        }
        printf("    export rc %d\n", rc);
        fflush(stdout);
        return rc == EFS_OK ? RIGHT : kind(rc);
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

/* A new store of one segment; one entry in the middle of the last or a middle block gets `form`'s lengths. */
static void make(const char *dir, int form, int last_block)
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
    if (form == SOUND)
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
    uint32_t want = last_block ? nblocks - 1 : nblocks / 2, p = 0, off = 0, len = 0;
    for (uint32_t i = 0; i <= want; i++) {
        uint32_t klen = efs_load_le32(b + at + p);
        off = efs_load_le32(b + at + p + 4 + klen); /* under 4 GiB: the low half is the offset */
        len = efs_load_le32(b + at + p + 4 + klen + 8);
        p += 4 + klen + 12 + (RESUM ? 4 : 0);
    }
    uint32_t at_of[512], n = 0, e = off;
    while (e < off + len) {
        assert(n < 512);
        at_of[n++] = e - off;
        e += 9 + efs_load_le32(b + e + 1) + efs_load_le32(b + e + 5);
    }
    assert(e == off + len && n >= 4);
    uint32_t hit = n / 2, here = at_of[hit], kl = efs_load_le32(b + off + here + 1), vl = efs_load_le32(b + off + here + 5);
    /* The next offset the walk computes is here + 9 + kl + vl in 32 bits. */
    if (form == BOTH)
        kl = vl = 0xffffffffu;
    else if (form == KEY_HUGE)
        kl = 0xffffff00u, vl = VAL;
    else if (form == BIT_VLEN)
        vl ^= 1u << 20; /* one flipped bit, no wrap: the length is just too large for the block */
    else if (form == BIT_KLEN)
        kl ^= 1u << 20;
    else if (form == FORWARD)
        vl = 9u - 9u - kl; /* near 2^32: the walk lands at here + 9, ahead of here but inside this entry */
    else
        vl = at_of[hit - 1] - here - 9u - kl; /* near 2^32: lands on the entry before, and comes round again */
    assert(form != FORWARD && form != BACKWARD ? 1 : vl > 0xffff0000u);
    if (form >= BIT_VLEN && getenv("K506_WRAP_ROWS"))
        printf("    damaged entry %u of %u in its block: %u rows from it to the block's end\n", hit, n, n - hit);
    efs_store_le32(b + off + here + 1, kl);
    efs_store_le32(b + off + here + 5, vl);
    assert(pwrite(fd, b + off + here + 1, 8, off + here + 1) == 8 && close(fd) == 0);
#if RESUM
    assert(seg_resum(path) == 0);
#endif
}

int main(void)
{
    char root[EFS_TEST_PATH], dir[EFS_TEST_PATH + 32];
    int failed = 0;

    efs_test_path(root, sizeof(root), "efs-k506w-XXXXXX");
    assert(efs_test_mkdtemp(root));
    for (int form = SOUND; form < NFORM; form++)
        for (int last = form >= BIT_VLEN; last < (form == SOUND ? 1 : 2); last++)
            for (int r = 0; r < NREAD; r++) {
                int st = 0;
                snprintf(dir, sizeof(dir), "%s/c%d-%d-%d", root, form, last, r);
                if (r == GET)
                    setenv("K506_WRAP_ROWS", "1", 1);
                else
                    unsetenv("K506_WRAP_ROWS");
                make(dir, form, last);
                fflush(stdout);
                pid_t pid = fork();
                assert(pid >= 0);
                if (!pid) {
                    if (!getenv("K506_WRAP_VERBOSE"))
                        assert(freopen("/dev/null", "w", stderr));
                    alarm(20);
                    _exit(read_back(dir, r));
                }
                assert(waitpid(pid, &st, 0) == pid);
                int out = WIFEXITED(st) ? WEXITSTATUS(st) : WTERMSIG(st) == SIGALRM ? ENDLESS : -1;
                const char *said = out == RIGHT ? "all rows right"
                                   : out == WRONG ? "WRONG or missing row, no error"
                                   : out == STORE_ERROR ? "EFS_ERR_STORE"
                                   : out == PROTO_ERROR ? "EFS_ERR_PROTO"
                                   : out == HANDED ? "ENTRY WITH A WRONG LENGTH handed on"
                                   : out == ENDLESS ? "ENDLESS"
                                   : out == OTHER_ERROR ? "another error" : "CRASH";
                printf("K506-wrap %-13s %-6s %-10s %s\n", fname[form], form == SOUND ? "" : last ? "last" : "middle",
                       rname[r], said);
                /* Without block sums, and from the segment iterator on any tree, the answer is "does not validate" (-7);
                 * the store above makes it -38. */
                failed |= form ? out != STORE_ERROR && !((!RESUM || r == ITERATE) && out == PROTO_ERROR) : out != RIGHT;
            }
    printf("K506-wrap %s\n", failed ? "FAIL" : "PASS");
    return failed;
}
