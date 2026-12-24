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

static void row(uint32_t i, uint8_t *k, uint32_t *kl, uint8_t *v, char fill)
{
    assert(efs_kv_key_inode(5, i + 10, k, kl) == EFS_OK);
    memset(v, fill, 100);
}

static void segment(const char *dir, unsigned long long seq, uint32_t from, char fill)
{
    char path[EFS_TEST_PATH + 96];
    snprintf(path, sizeof(path), "%s/seg-1-%010llu.sst", dir, seq);
    struct kv_seg_w *w;
    assert(kv_seg_w_open(path, &w) == EFS_OK);
    for (uint32_t i = from; i < from + 600; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[100];
        uint32_t kl = 0;
        row(i, k, &kl, v, fill);
        assert(kv_seg_w_add(w, KV_OP_PUT, k, kl, v, sizeof(v)) == EFS_OK);
    }
    assert(kv_seg_w_finish(w) == EFS_OK);
}

/* Add the two segments to the MANIFEST of the empty store. */
static void list_pair(const char *dir)
{
    char path[EFS_TEST_PATH + 96], text[4096] = "", line[256];
    unsigned long long h = 1469598103934665603ull, rows = 0;
    int header = 1;
    snprintf(path, sizeof(path), "%s/MANIFEST", dir);
    FILE *f = fopen(path, "r");
    assert(f);
    while (fgets(line, sizeof(line), f) && strncmp(line, "END ", 4)) {
        strcat(text, line);
        rows += !header;
        header = 0;
    }
    fclose(f);
    strcat(text, "1 9000001\n1 9000002\n");
    rows += 2;
    for (const char *p = text; *p; p++)
        h = (h ^ (uint8_t)*p) * 1099511628211ull;
    f = fopen(path, "w");
    assert(f);
    fprintf(f, "%sEND %llu %016llx\n", text, rows, h);
    assert(fclose(f) == 0);
}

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

static int newer(struct efs_kv *kv)
{
    int n = 0;
    for (uint32_t i = 300; i < 600; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[100], got[128];
        uint32_t kl = 0, vl = sizeof(got);
        row(i, k, &kl, v, 'N');
        n += efs_kv_get(kv, k, kl, got, &vl) == EFS_OK && vl == sizeof(v) && !memcmp(got, v, vl);
    }
    return n;
}

static int named(const char *log)
{
    char line[1024];
    int n = 0;
    FILE *f = fopen(log, "r");
    assert(f);
    while (fgets(line, sizeof(line), f))
        n += strstr(line, "seg-1-0009000001") && strstr(line, "seg-1-0009000002") && strstr(line, "not merged");
    fclose(f);
    return n;
}

static int arm(const char *root, const char *name, int both)
{
    char dir[EFS_TEST_PATH + 32], log[EFS_TEST_PATH + 64];
    snprintf(dir, sizeof(dir), "%s/%s", root, name);
    snprintf(log, sizeof(log), "%s.log", dir);
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    efs_kv_lsm_close(kv);
    segment(dir, 9000001, 0, 'o');
    segment(dir, 9000002, 300, 'N');
    list_pair(dir);

    fflush(stderr);
    int saved = dup(2);
    assert(freopen(log, "w", stderr));
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv && newer(kv) == 300);
    /* level 0 rows that are none of the shared 300..599, enough for the range to be merged */
    for (uint32_t i = 0; i < 900; i += 1) {
        uint8_t k[EFS_KV_KEY_MAX], v[100];
        uint32_t kl = 0;
        if (i >= 300 && (!both || i < 600))
            continue;
        row(i, k, &kl, v, 'f');
        assert(efs_kv_put(kv, k, kl, v, sizeof(v)) == EFS_OK);
    }
    assert(efs_kv_lsm_flush(kv) == EFS_OK);
    int rc = efs_kv_lsm_compact(kv);
    int after = newer(kv), pair, n = level1(dir, &pair);
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv);
    int reopened = newer(kv);
    efs_kv_lsm_close(kv);
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    int said = named(log);
    int ok = rc != EFS_OK && rc != EFS_ERR_BUSY && n == 2 && pair == 2 && after == 300 && reopened == 300 && said;
    printf("K549 %-5s compaction rc %d, level 1 files %d (%d of the pair), newer value %d/%d of 300, "
           "refusal lines naming both %d: %s\n", name, rc, n, pair, after, reopened, said, ok ? "ok" : "FAIL");
    return !ok;
}

int main(void)
{
    char root[EFS_TEST_PATH];
    efs_test_path(root, sizeof(root), "efs-k549-XXXXXX");
    assert(efs_test_mkdtemp(root));
    int failed = arm(root, "both", 1);
    failed |= arm(root, "one", 0);
    printf("K549 %s\n", failed ? "FAIL" : "PASS");
    return failed;
}
