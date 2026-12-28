/* K549: a store that already holds two level 1 segments over one key range (K543's damage, before its repair).
 * A compaction that takes either of them must fail, name both, and change nothing: merged, the value of the segment
 * with the LOWER first key wins and the newer one is left in no file. The pair is written by hand: since the K543
 * repair the product no longer makes one.
 * Segment 1 holds rows 0..599 (old), segment 2 rows 300..899 (newer), so point lookups read 300..599 newer.
 * Run on the Mac (libefs.a is Linux only): build with src/kv/*.c, common.c, checksum.c, blake3 and a stub logger.
 * Arm "both": level 0 rows span both segments. Arm "one": they lie in segment 1 alone. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "../src/kv/kv_lsm_internal.h"
#include <assert.h>
#include <dirent.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"

static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};

#include "k549_pair.h"

static int level1(const char *dir, int *pair)
{
    DIR *d = opendir(dir);
    struct dirent *e;
    int n = 0;
    assert(d);
    *pair = 0;
    while ((e = readdir(d)))
        if (!strncmp(e->d_name, "seg-1-", 6)) {
            n++;
            *pair += !strcmp(e->d_name, "seg-1-0009000001.sst") || !strcmp(e->d_name, "seg-1-0009000002.sst");
        }
    closedir(d);
    return n;
}

/* Rows from..from+count that read as `fill` in the newer segment of the arm. */
static int newer(struct efs_kv *kv, uint32_t from, uint32_t count)
{
    int n = 0;
    for (uint32_t i = from; i < from + count; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[100], got[128];
        uint32_t kl = 0, vl = sizeof(got);
        row(i, k, &kl, v, 'N');
        n += efs_kv_get(kv, k, kl, got, &vl) == EFS_OK && vl == sizeof(v) && !memcmp(got, v, vl);
    }
    return n;
}

static int named(const char *log, const char *a, const char *b)
{
    char line[1024];
    int n = 0;
    FILE *f = fopen(log, "r");
    assert(f);
    while (fgets(line, sizeof(line), f))
        n += strstr(line, a) && strstr(line, b) && strstr(line, "not merged");
    fclose(f);
    return n;
}

struct arm {
    const char *name;
    uint32_t from[3], count[3]; /* segments 9000001.. ; count 0: no third one */
    char fill[3];
    uint32_t shared, shared_n;  /* rows both segments hold */
    uint32_t l0[2], l0_n[2];    /* level 0 rows: the compaction's inputs */
    int refused, pairs;
    const char *a, *b;          /* the pair the refusal names */
    uint32_t read_newer;        /* of the shared rows, how many a lookup reads from the newer segment; kept */
};

static int arm(const char *root, const struct arm *x)
{
    char dir[EFS_TEST_PATH + 32], log[EFS_TEST_PATH + 64];
    snprintf(dir, sizeof(dir), "%s/%s", root, x->name);
    snprintf(log, sizeof(log), "%s.log", dir);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    efs_kv_lsm_close(kv);
    for (int s = 0; s < 3; s++)
        if (x->count[s])
            segment(dir, 9000001 + s, x->from[s], x->count[s], x->fill[s]);
    list_pair(dir, x->count[2] != 0);

    fflush(stderr);
    int saved = dup(2);
    assert(freopen(log, "w", stderr));
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    int before = newer(kv, x->shared, x->shared_n), pairs = 0;
    struct efs_kv_lsm_overlap o;
    while (efs_kv_lsm_overlap(kv, pairs, &o) == EFS_OK)
        pairs++;
    assert(efs_kv_lsm_damaged(kv) == (pairs != 0));
    for (int s = 0; s < 2; s++)
        for (uint32_t i = x->l0[s]; i < x->l0[s] + x->l0_n[s]; i++) {
            uint8_t k[EFS_KV_KEY_MAX], v[100];
            uint32_t kl = 0;
            row(i, k, &kl, v, 'f');
            assert(efs_kv_put(kv, k, kl, v, sizeof(v)) == EFS_OK);
        }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    int rc = efs_kv_lsm_compact(kv);
    int after = newer(kv, x->shared, x->shared_n), has, n = level1(dir, &has);
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    int reopened = newer(kv, x->shared, x->shared_n);
    efs_kv_lsm_close(kv);
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    int said = named(log, x->a, x->b), want = (int)x->read_newer;
    int ok = before == want && after == want && reopened == want && pairs == x->pairs && has == 2 &&
             (x->refused ? rc != EFS_OK && rc != EFS_ERR_BUSY && said : rc == EFS_OK && !said);
    printf("K549 %-8s pairs %d, compaction rc %d, level 1 files %d, newer read %d/%d/%d, want %d, refusal lines %d: %s\n",
           x->name, pairs, rc, n, before, after, reopened, want, said, ok ? "ok" : "FAIL");
    return !ok;
}

/* "pair DIR": put the two overlapping segments into an existing store, for test_k549_attach_halt.py. */
int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "pair")) {
        segment(argv[2], 9000001, 0, 600, 'o');
        segment(argv[2], 9000002, 300, 600, 'N');
        list_pair(argv[2], 0);
        return 0;
    }
#define S1 "seg-1-0009000001"
#define S2 "seg-1-0009000002"
#define S3 "seg-1-0009000003"
    static const struct arm arms[] = {
        /* older 0..599, newer 300..899; level 0 spans both, or the first only */
        {"both", {0, 300}, {600, 600}, {'o', 'N'}, 300, 300, {0, 600}, {300, 300}, 1, 1, S1, S2, 300},
        {"one", {0, 300}, {600, 600}, {'o', 'N'}, 300, 300, {0}, {300}, 1, 1, S1, S2, 300},
        /* the other order: the newer one starts first, so a lookup of 300..599 reads the older one */
        {"reversed", {300, 0}, {600, 600}, {'o', 'N'}, 300, 300, {600}, {300}, 1, 1, S2, S1, 0},
        /* a wide segment over two others that do not touch: the third overlaps a segment that is not its neighbour */
        {"nested", {0, 100, 300}, {900, 50, 50}, {'o', 'N', 'N'}, 300, 50, {350}, {200}, 1, 2, S1, S2, 50},
        /* inputs nowhere near the pair: the compaction goes on, the pair stays and is still reported */
        {"far", {0, 300}, {600, 600}, {'o', 'N'}, 300, 300, {2000}, {900}, 0, 1, S1, S2, 300},
    };
    char root[EFS_TEST_PATH];
    int failed = 0;
    efs_test_path(root, sizeof(root), "efs-k549-XXXXXX");
    assert(efs_test_mkdtemp(root));
    for (unsigned i = 0; i < sizeof(arms) / sizeof(*arms); i++)
        failed |= arm(root, &arms[i]);
    printf("K549 %s\n", failed ? "FAIL" : "PASS");
    return failed;
}
