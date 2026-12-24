/* K543: the open names two level 1 segments over one key range. Printed for a store that has such a pair (made here
 * by listing a copy of a segment in the MANIFEST); silent for the sound store and for one whose compaction was
 * killed before or after its MANIFEST rename. A level 1 segment whose last block cannot be read hides such a pair
 * from the overlap test, so it gets a line of its own (link with -rdynamic and --wrap=pread,malloc). */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "../src/kv/kv_lsm_internal.h"
#include <dirent.h>
#include <assert.h>
#include <errno.h>
#include <execinfo.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#include "test_tmpdir.h"

#define ROWS 600u
#ifdef __SANITIZE_THREAD__
#define TSAN 1 /* its runtime cannot start threads in a forked child: the two killed arms do not run */
#else
#define TSAN 0
#endif

static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};
static int die; /* 1: before the MANIFEST rename, 2: after it */

int __real_rename(const char *a, const char *b);
int __wrap_rename(const char *a, const char *b)
{
    int manifest = die && strstr(b, "/MANIFEST");
    if (manifest && die == 1)
        _exit(0);
    int rc = __real_rename(a, b);
    if (manifest)
        _exit(0);
    return rc;
}

/* Faults only while kv_seg_last_key() is on the stack. fail_read: 1 the store's own segment, 2 the added one. */
static _Atomic int fail_read, fail_alloc, faults; /* read by the flush and bloom threads */

static int in_last_key(void)
{
    void *frame[16];
    int n = backtrace(frame, 16), in = 0;
    char **name = backtrace_symbols(frame, n);
    for (int i = 0; name && i < n; i++)
        in |= strstr(name[i], "kv_seg_last_key") != NULL;
    free(name);
    return in;
}

ssize_t __real_pread(int fd, void *p, size_t n, off_t off);
ssize_t __wrap_pread(int fd, void *p, size_t n, off_t off)
{
    if (fail_read) {
        char proc[64], path[1024] = {0};
        snprintf(proc, sizeof(proc), "/proc/self/fd/%d", fd);
        if (readlink(proc, path, sizeof(path) - 1) > 0 && strstr(path, "/seg-1-") &&
            !strstr(path, "seg-1-0009999999") == (fail_read == 1) && in_last_key()) {
            faults++;
            errno = EIO;
            return -1;
        }
    }
    return __real_pread(fd, p, n, off);
}

void *__real_malloc(size_t n);
void *__wrap_malloc(size_t n)
{
    static __thread int busy; /* backtrace_symbols() allocates */
    if (fail_alloc && !busy) {
        busy = 1;
        int hit = in_last_key();
        busy = 0;
        if (hit) {
            faults++;
            errno = ENOMEM;
            return NULL;
        }
    }
    return __real_malloc(n);
}

static void write_rows(struct efs_kv *kv, char fill)
{
    for (uint32_t i = 0; i < ROWS; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[100];
        uint32_t kl = 0;
        memset(v, fill, sizeof(v));
        assert(efs_kv_key_inode(5, i + 10, k, &kl) == EFS_OK);
        assert(efs_kv_put(kv, k, kl, v, sizeof(v)) == EFS_OK);
    }
}

/* Rows of two shards are two key ranges. */
static void rows_of(struct efs_kv *kv, uint32_t shard, uint32_t n, uint32_t vlen)
{
    static uint8_t v[1000];
    for (uint32_t i = 0; i < n; i++) {
        uint8_t k[EFS_KV_KEY_MAX];
        uint32_t kl = 0;
        assert(efs_kv_key_inode(shard, i + 10, k, &kl) == EFS_OK);
        assert(efs_kv_put(kv, k, kl, v, vlen) == EFS_OK);
    }
}

static int level1(const char *dir)
{
    DIR *d = opendir(dir);
    struct dirent *e;
    int n = 0;
    assert(d);
    while ((e = readdir(d)))
        n += !strncmp(e->d_name, "seg-1-", 6);
    closedir(d);
    return n;
}

static void compact_all(struct efs_kv *kv)
{
    int rc = EFS_OK;
    for (int i = 0; i < 100 && rc == EFS_OK; i++)
        rc = efs_kv_lsm_compact(kv);
}

/* Open dir with stderr in a file; how many overlap lines it printed. unread: how many unreadable-block lines. */
static int unread;
static int lines(const char *dir)
{
    unread = 0;
    char log[EFS_TEST_PATH + 80], line[1024];
    int n = 0, saved = dup(2);
    snprintf(log, sizeof(log), "%s.log", dir);
    fflush(stderr);
    assert(freopen(log, "w", stderr));
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    assert(kv);
    efs_kv_lsm_close(kv);
    FILE *f = fopen(log, "r");
    assert(f);
    while (fgets(line, sizeof(line), f))
        if (strstr(line, "cannot be read") && strstr(line, "(K543)")) {
            printf("  %s", line);
            unread++;
        } else if (strstr(line, "cover one key range")) {
            printf("  %s", line);
            n++;
        }
    fclose(f);
    return n;
}

/* A level 1 store with one segment per key range, then more rows in L0 for a compaction to merge. */
static void build(const char *dir)
{
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    write_rows(kv, 'a');
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    assert(efs_kv_lsm_compact(kv) == EFS_OK);
    write_rows(kv, 'b');
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
}

/* The first level 1 segment of the MANIFEST once more, under an unused number, with the end line redone. */
static void list_l1(const char *dir, unsigned long long add)
{
    char path[EFS_TEST_PATH + 96], to[EFS_TEST_PATH + 96], text[64 << 10] = "", line[256], cmd[512];
    unsigned long long seq = 0, rows = 0, h = 1469598103934665603ull, s;
    int level, header = 1;
    snprintf(path, sizeof(path), "%s/MANIFEST", dir);
    FILE *f = fopen(path, "r");
    assert(f);
    while (fgets(line, sizeof(line), f) && strncmp(line, "END ", 4)) {
        strcat(text, line);
        if (!header && sscanf(line, "%d %llu", &level, &s) == 2) {
            rows++;
            if (level == 1 && !seq)
                seq = s;
        }
        header = 0;
    }
    fclose(f);
    snprintf(path, sizeof(path), "%s/seg-1-%010llu.sst", dir, seq);
    snprintf(to, sizeof(to), "%s/seg-1-%010llu.sst", dir, add);
    if (access(to, F_OK)) { /* not written by the caller: a second copy of a listed segment */
        assert(seq);
        snprintf(cmd, sizeof(cmd), "cp '%s' '%s'", path, to);
        assert(system(cmd) == 0);
    }
    snprintf(line, sizeof(line), "1 %llu\n", add);
    strcat(text, line);
    for (const char *p = text; *p; p++)
        h = (h ^ (uint8_t)*p) * 1099511628211ull;
    snprintf(path, sizeof(path), "%s/MANIFEST", dir);
    f = fopen(path, "w");
    assert(f);
    fprintf(f, "%sEND %llu %016llx\n", text, rows + 1, h);
    assert(fclose(f) == 0);
}

int main(void)
{
    char root[EFS_TEST_PATH], dir[EFS_TEST_PATH + 64];
    int bad = 0;
    efs_test_path(root, sizeof(root), "k543ovl-XXXXXX");
    assert(efs_test_mkdtemp(root));
    static const char *name[] = {"sound", "killed-before-rename", "killed-after-rename", "listed-twice"};
    for (int arm = 0; arm < 4; arm++) {
        snprintf(dir, sizeof(dir), "%s/%s", root, name[arm]);
        build(dir);
        int killed = arm == 1 || arm == 2; /* only these need a child: it ends inside the compaction */
        if (killed && TSAN) {
            printf("K543-overlap-line %-22s not run under TSan (fork)\n", name[arm]);
            continue;
        }
        pid_t pid = killed ? fork() : 0;
        assert(pid >= 0);
        if (!pid) {
            struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
            assert(kv);
            die = arm == 1 ? 1 : arm == 2 ? 2 : 0;
            assert(efs_kv_lsm_compact(kv) == EFS_OK);
            assert(!die); /* a killed arm must have reached the rename */
            efs_kv_lsm_close(kv);
            if (killed)
                _exit(0);
        }
        int st;
        assert(!killed || (waitpid(pid, &st, 0) == pid && WIFEXITED(st) && !WEXITSTATUS(st)));
        if (arm == 3)
            list_l1(dir, 9999999ull);
        int n = lines(dir), want = arm == 3;
        printf("K543-overlap-line %-22s %d line(s), expected %s\n", name[arm], n, want ? "at least 1" : "none");
        bad |= want ? n < 1 : n != 0;
        bad |= unread != 0; /* every block of these stores can be read */
    }
    /* Sound stores with more than one level 1 segment: the line must stay silent on each.
     * two-ranges: one segment per key range. split: one range over 64 MiB, cut into two outputs by one compaction.
     * wide: the older layout, one segment spanning two ranges, then half way, after a compaction of one of them. */
    for (int arm = 0; arm < 3; arm++) {
        static const char *more[] = {"two-ranges", "split", "wide"};
        snprintf(dir, sizeof(dir), "%s/%s", root, more[arm]);
        struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
        assert(kv);
        if (arm == 2) {
            rows_of(kv, 3, 1, 100); /* a MANIFEST to add to */
            assert(efs_kv_lsm_flush(kv) == EFS_OK);
            efs_kv_lsm_close(kv);
            char path[EFS_TEST_PATH + 96];
            snprintf(path, sizeof(path), "%s/seg-1-%010llu.sst", dir, 9999999ull);
            struct kv_seg_w *w;
            assert(kv_seg_w_open(path, &w) == EFS_OK);
            for (uint32_t shard = 5; shard <= 9; shard += 4)
                for (uint32_t i = 0; i < ROWS; i++) {
                    uint8_t k[EFS_KV_KEY_MAX], v[100] = {0};
                    uint32_t kl = 0;
                    assert(efs_kv_key_inode(shard, i + 10, k, &kl) == EFS_OK);
                    assert(kv_seg_w_add(w, KV_OP_PUT, k, kl, v, sizeof(v)) == EFS_OK);
                }
            assert(kv_seg_w_finish(w) == EFS_OK);
            list_l1(dir, 9999999ull);
            int n = lines(dir);
            printf("K543-overlap-line %-22s %d line(s), expected none\n", "wide", n);
            bad |= n != 0 || unread;
            assert((kv = efs_kv_lsm_open(dir, &cfg)));
        } else if (arm == 0) {
            rows_of(kv, 9, ROWS, 100);
        }
        for (int round = 0; round < 2; round++) {
            rows_of(kv, 5, arm == 1 ? 40000 : ROWS, arm == 1 ? 1000 : 100);
            if (arm == 1 && !round) /* 40,000 new keys each round: 80 MB in the one range */
                for (uint32_t i = 0; i < 40000; i++) {
                    uint8_t k[EFS_KV_KEY_MAX], v[1000] = {0};
                    uint32_t kl = 0;
                    assert(efs_kv_key_inode(5, i + 100000, k, &kl) == EFS_OK);
                    assert(efs_kv_put(kv, k, kl, v, sizeof(v)) == EFS_OK);
                }
            assert(efs_kv_lsm_flush(kv) == EFS_OK);
        }
        compact_all(kv);
        efs_kv_lsm_close(kv);
        int n = lines(dir), l1 = level1(dir);
        printf("K543-overlap-line %-22s %d line(s), expected none; %d level 1 segments\n",
               arm == 2 ? "half-way" : more[arm], n, l1);
        bad |= n != 0 || unread || l1 < 2;
    }
    /* One segment (rows 10..609), then a second listed over its upper half: the store's own segment is first by
     * key. The unreadable last block is the first's, the second's, the only one's, or a malloc fails. */
    static const struct { const char *name; int pair, read, alloc, overlap, unread; } u[] = {
        {"unread-first", 1, 1, 0, 0, 1},
        {"unread-second", 1, 2, 0, 1, 1},
        {"unread-sound", 0, 1, 0, 0, 1},
        {"nomem", 1, 0, 1, 0, 0},
    };
    for (int arm = 0; arm < 4; arm++) {
        snprintf(dir, sizeof(dir), "%s/%s", root, u[arm].name);
        struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
        assert(kv);
        write_rows(kv, 'a');
        assert(efs_kv_lsm_flush(kv) == EFS_OK);
        assert(efs_kv_lsm_compact(kv) == EFS_OK);
        efs_kv_lsm_close(kv);
        if (u[arm].pair) {
            char path[EFS_TEST_PATH + 96];
            snprintf(path, sizeof(path), "%s/seg-1-%010llu.sst", dir, 9999999ull);
            struct kv_seg_w *w;
            assert(kv_seg_w_open(path, &w) == EFS_OK);
            for (uint32_t i = ROWS / 2; i < ROWS * 3 / 2; i++) {
                uint8_t k[EFS_KV_KEY_MAX], v[100] = {0};
                uint32_t kl = 0;
                assert(efs_kv_key_inode(5, i + 10, k, &kl) == EFS_OK);
                assert(kv_seg_w_add(w, KV_OP_PUT, k, kl, v, sizeof(v)) == EFS_OK);
            }
            assert(kv_seg_w_finish(w) == EFS_OK);
            list_l1(dir, 9999999ull);
        }
        fail_read = u[arm].read;
        fail_alloc = u[arm].alloc;
        faults = 0;
        int n = lines(dir);
        fail_read = fail_alloc = 0;
        printf("K543-overlap-line %-22s %d overlap, %d unread, expected %d and %d; %d fault(s)\n", u[arm].name, n,
               unread, u[arm].overlap, u[arm].unread, faults);
        bad |= n != u[arm].overlap || unread != u[arm].unread || !faults;
    }
    char cmd[EFS_TEST_PATH + 16];
    snprintf(cmd, sizeof(cmd), "rm -rf '%s'", root);
    if (!bad)
        assert(system(cmd) == 0);
    printf("K543-overlap-line %s\n", bad ? "FAIL" : "PASS");
    return bad;
}
