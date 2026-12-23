/* K503: the memory an image export holds must not grow with the number of segments. Real segment files and the
 * real export over a hand-built view of N segments with disjoint key spans; every allocation made during the
 * export is counted (ld --wrap). No timing assumption. */
#include "../src/kv/kv_lsm.c"
#include <assert.h>
#include <malloc.h>
#include "test_tmpdir.h"

static int counting;
static long long live, peak;

void *__real_malloc(size_t n);
void *__real_calloc(size_t a, size_t b);
void *__real_realloc(void *p, size_t n);
char *__real_strdup(const char *s);
void __real_free(void *p);

static void *got(void *p)
{
    if (counting && p) {
        long long now = __atomic_add_fetch(&live, (long long)malloc_usable_size(p), __ATOMIC_RELAXED);
        if (now > peak) /* one export thread */
            peak = now;
    }
    return p;
}

static void gone(void *p)
{
    if (counting && p)
        __atomic_sub_fetch(&live, (long long)malloc_usable_size(p), __ATOMIC_RELAXED);
}

void *__wrap_malloc(size_t n) { return got(__real_malloc(n)); }
void *__wrap_calloc(size_t a, size_t b) { return got(__real_calloc(a, b)); }
char *__wrap_strdup(const char *s) { return got(__real_strdup(s)); }
void __wrap_free(void *p) { gone(p); __real_free(p); }
void *__wrap_realloc(void *p, size_t n)
{
    size_t before = counting && p ? malloc_usable_size(p) : 0;
    void *q = __real_realloc(p, n);
    if (counting && q)
        __atomic_sub_fetch(&live, (long long)before, __ATOMIC_RELAXED);
    return got(q);
}

#define PER_SEG 4u

/* A view of n disjoint segments under dir. Segment s holds keys s*PER_SEG+1 .. s*PER_SEG+PER_SEG. */
static struct efs_kv_lsm_view *build_view(struct kv_lsm *l, const char *dir, uint32_t n)
{
    struct efs_kv_lsm_view *v = calloc(1, sizeof(*v));
    char path[EFS_TEST_PATH + 64];
    uint32_t shard = 0;
    uint8_t val[32] = {0};

    memset(l, 0, sizeof(*l));
    while (efs_raft_shard_group(shard) != 0)
        shard++;
    v->l = l; /* gen 0: the export never touches the store itself */
    v->seg = calloc(n, sizeof(*v->seg));
    assert(v->seg);
    for (uint32_t s = 0; s < n; s++) {
        struct kv_seg_w *w = NULL;
        snprintf(path, sizeof(path), "%s/seg-1-%u-of-%u.sst", dir, s, n);
        assert(kv_seg_w_open(path, &w) == EFS_OK);
        for (uint32_t k = 0; k < PER_SEG; k++) {
            uint8_t key[EFS_KV_KEY_MAX];
            uint32_t kl = 0;
            assert(efs_kv_key_inode(shard, (uint64_t)s * PER_SEG + k + 1, key, &kl) == EFS_OK);
            assert(kv_seg_w_add(w, KV_OP_PUT, key, kl, val, sizeof(val)) == EFS_OK);
        }
        assert(kv_seg_w_finish(w) == EFS_OK);
        assert(kv_seg_open(path, &v->seg[v->n++]) == EFS_OK);
    }
    return v;
}

static void drop_view(struct efs_kv_lsm_view *v)
{
    for (uint32_t s = 0; s < v->n; s++)
        kv_seg_close(v->seg[s]);
    free(v->seg);
    free(v);
}

/* What a call printed, with stdout and stderr in a file: does it name the segment? */
static int quiet_call(const char *dir, const char *want, struct efs_kv_lsm_view *v, struct efs_kv *kv,
                      const char *image, int *named)
{
    static char out[1u << 16];
    char path[EFS_TEST_PATH + 64];
    int o = dup(1), e = dup(2);

    snprintf(path, sizeof(path), "%s/out.log", dir);
    fflush(NULL);
    int fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
    assert(fd >= 0 && dup2(fd, 1) == 1 && dup2(fd, 2) == 2);
    int rc = v ? efs_kv_lsm_view_export_from(v, 0, image, 0) : efs_kv_lsm_compact(kv);
    fflush(NULL);
    assert(dup2(o, 1) == 1 && dup2(e, 2) == 2);
    ssize_t n = pread(fd, out, sizeof(out) - 1, 0);
    assert(n >= 0 && !close(fd) && !close(o) && !close(e));
    out[n] = 0;
    *named = strstr(out, want) != NULL;
    return rc;
}

/* Segment 300 of 400 cannot be read, after 299 have been written out: no image, and the message names the file. */
static void export_late(const char *dir)
{
    struct kv_lsm l;
    struct efs_kv_lsm_view *v = build_view(&l, dir, 400);
    char image[EFS_TEST_PATH + 64], tmp[EFS_TEST_PATH + 80], seg[EFS_TEST_PATH + 64];
    struct stat st;
    int named = 0;

    snprintf(seg, sizeof(seg), "%s/seg-1-299-of-400.sst", dir);
    assert(unlink(seg) == 0 && mkdir(seg, 0700) == 0); /* opens, and reads fail, also for root */
    snprintf(image, sizeof(image), "%s/late", dir);
    snprintf(tmp, sizeof(tmp), "%s.tmp", image);
    int rc = quiet_call(dir, seg, v, NULL, image, &named);
    if (rc == EFS_OK || !named) {
        printf("FAIL: late export rc=%d, segment %snamed\n", rc, named ? "" : "not ");
        exit(1);
    }
    assert(stat(image, &st) != 0 && stat(tmp, &st) != 0);
    assert(rmdir(seg) == 0);
    drop_view(v);
}

/* Peak bytes allocated while exporting a view of n segments. */
static long long export_peak(const char *dir, uint32_t n)
{
    struct kv_lsm l;
    struct efs_kv_lsm_view *v = build_view(&l, dir, n);
    char path[EFS_TEST_PATH + 64];

    snprintf(path, sizeof(path), "%s/image-%u", dir, n);
    live = peak = 0;
    counting = 1;
    int rc = efs_kv_lsm_view_export_from(v, 0, path, 0);
    counting = 0;
    assert(rc == EFS_OK);
    struct stat st;
    assert(stat(path, &st) == 0 && st.st_size > (off_t)n * PER_SEG * 32); /* the rows are in the image */
    drop_view(v);
    return peak;
}

/* A segment that goes bad under the view is met half-way through the merge: an error, and no image. */
enum bad { GONE, OTHER_KEYS, FIRST_BLOCK };

static void export_refused(const char *dir, enum bad bad)
{
    struct kv_lsm l;
    struct efs_kv_lsm_view *v = build_view(&l, dir, 8);
    char path[EFS_TEST_PATH + 64], tmp[EFS_TEST_PATH + 80], seg[EFS_TEST_PATH + 64], other[EFS_TEST_PATH + 64];
    struct stat st;

    snprintf(seg, sizeof(seg), "%s/seg-1-6-of-8.sst", dir);
    snprintf(other, sizeof(other), "%s/seg-1-7-of-8.sst", dir);
    if (bad == GONE) {
        assert(unlink(seg) == 0);
    } else if (bad == OTHER_KEYS) {
        assert(rename(other, seg) == 0); /* a whole, valid segment, but not the one indexed */
    } else {
        uint8_t zero[64] = {0};
        int fd = open(seg, O_WRONLY);
        assert(fd >= 0 && write(fd, zero, sizeof(zero)) == (ssize_t)sizeof(zero) && close(fd) == 0);
    }
    snprintf(path, sizeof(path), "%s/refused-%d", dir, (int)bad);
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    int rc = efs_kv_lsm_view_export_from(v, 0, path, 0);
    if (rc != (bad == GONE ? EFS_ERR_NOT_FOUND : EFS_ERR_PROTO)) {
        printf("FAIL: bad=%d export rc=%d\n", (int)bad, rc);
        exit(1);
    }
    assert(stat(path, &st) != 0 && stat(tmp, &st) != 0);
    drop_view(v);
}

/* Peak bytes allocated while compacting n level 0 files with disjoint spans in one key range. */
static long long compact_peak(const char *dir, uint32_t n)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 1u << 20, .l0_max = 512};
    char path[EFS_TEST_PATH + 64];
    uint8_t val[32] = {0};

    snprintf(path, sizeof(path), "%s/store-%u", dir, n);
    struct efs_kv *kv = efs_kv_lsm_open(path, &cfg);
    assert(kv);
    for (uint32_t s = 0; s < n; s++) {
        for (uint32_t k = 0; k < PER_SEG; k++) {
            uint8_t key[EFS_KV_KEY_MAX];
            uint32_t kl = 0;
            assert(efs_kv_key_inode(0, (uint64_t)s * PER_SEG + k + 1, key, &kl) == EFS_OK);
            assert(efs_kv_put(kv, key, kl, val, sizeof(val)) == EFS_OK);
        }
        assert(efs_kv_lsm_flush(kv) == EFS_OK);
    }
    struct kv_lsm *l = kv->ctx;
    assert(l->n_l0 == n);
    live = peak = 0;
    counting = 1;
    int rc = efs_kv_lsm_compact(kv);
    counting = 0;
    assert(rc == EFS_OK && l->n_l0 == 0); /* all n were inputs */
    efs_kv_lsm_close(kv);
    return peak;
}

static void compact_late(const char *dir)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 1u << 20, .l0_max = 512};
    char path[EFS_TEST_PATH + 64], seg[EFS_TEST_PATH + 128] = "";
    uint8_t val[32] = {0};
    int named = 0;

    snprintf(path, sizeof(path), "%s/late-store", dir);
    struct efs_kv *kv = efs_kv_lsm_open(path, &cfg);
    assert(kv);
    for (uint32_t s = 0; s < 400; s++) {
        for (uint32_t k = 0; k < 100; k++) {
            uint8_t key[EFS_KV_KEY_MAX];
            uint32_t kl = 0;
            assert(efs_kv_key_inode(0, (uint64_t)s * 100 + k + 1, key, &kl) == EFS_OK);
            assert(efs_kv_put(kv, key, kl, val, sizeof(val)) == EFS_OK);
        }
        assert(efs_kv_lsm_flush(kv) == EFS_OK);
        if (s == 299) { /* level 0 is newest first */
            struct kv_lsm *l = kv->ctx;
            kv_seg_path(l, 0, l->l0[0].seq, seg, sizeof(seg));
        }
    }
    assert(unlink(seg) == 0 && mkdir(seg, 0700) == 0);
    int rc = quiet_call(dir, seg, NULL, kv, NULL, &named);
    struct kv_lsm *l = kv->ctx;
    if (rc == EFS_OK || !named || l->n_l0 != 400 || l->n_l1) {
        printf("FAIL: late compaction rc=%d, segment %snamed, l0=%u l1=%u\n", rc, named ? "" : "not ", l->n_l0,
               l->n_l1);
        exit(1);
    }
    assert(rmdir(seg) == 0);
    efs_kv_lsm_close(kv);
}

/* "late" runs only the two cases that fail at segment 300 of 400 (seconds, so in test-long). */
int main(int argc, char **argv)
{
    char dir[EFS_TEST_PATH];
    efs_test_path(dir, sizeof(dir), "efs-k503-XXXXXX");
    assert(efs_test_mkdtemp(dir));
    if (argc > 1 && !strcmp(argv[1], "late")) {
        export_late(dir);
        compact_late(dir);
        printf("PASS\n");
        return 0;
    }
    export_refused(dir, GONE);
    export_refused(dir, OTHER_KEYS);
    export_refused(dir, FIRST_BLOCK);
    long long small = export_peak(dir, 100), large = export_peak(dir, 400);
    printf("k503 export peak: 100 segments %.1f MiB, 400 segments %.1f MiB\n",
           small / 1048576.0, large / 1048576.0);
    if (large >= 2 * small) {
        printf("FAIL: the export's memory grows with the number of segments\n");
        return 1;
    }
    small = compact_peak(dir, 100);
    large = compact_peak(dir, 400);
    printf("k503 compaction peak: 100 inputs %.1f MiB, 400 inputs %.1f MiB\n", small / 1048576.0, large / 1048576.0);
    if (large >= 2 * small) {
        printf("FAIL: the compaction's memory grows with the number of inputs\n");
        return 1;
    }
    printf("PASS\n");
    return 0;
}
