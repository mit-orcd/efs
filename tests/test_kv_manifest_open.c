/* K407: a MANIFEST that cannot be opened or read in full refuses the store
 * open and deletes no segment file. Only a MANIFEST that does not exist
 * (ENOENT) means an empty store. Real store directories, real KV code; the
 * injected faults are the stdio calls of kv_lsm.c, redirected at compile time
 * (the same way test_kv_wal_faults.py reaches static code). No old format and
 * no timing assumption. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_lsm.h"
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#include "test_tmpdir.h"

static int failures;
static const char *g_case = "setup";
static char g_root[EFS_TEST_PATH];
static char g_dir[EFS_TEST_PATH + 32];
static unsigned g_n;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL %s: %s (%s:%d)\n", g_case, msg, __FILE__, __LINE__); \
            failures++;                                                       \
        }                                                                     \
    } while (0)

/* Fault state read by the redirected calls below. */
static int f_open_errno, f_read_at, f_read_calls, f_read_err;
static FILE *fault_fopen(const char *path, const char *mode);
static char *fault_fgets(char *s, int n, FILE *f);
static int fault_ferror(FILE *f);

/* K353: segment opens fail with an injected errno (kv_seg.c is compiled into this unit; its symbols replace the library's). */
static int f_seg_errno;
static int fault_open(const char *path, int flags, ...)
{
    size_t n = strlen(path);
    mode_t m = 0;

    if (f_seg_errno && flags == O_RDONLY && n > 4 && strcmp(path + n - 4, ".sst") == 0) {
        errno = f_seg_errno;
        return -1;
    }
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        m = (mode_t)va_arg(ap, int);
        va_end(ap);
    }
    return open(path, flags, m);
}
#define open fault_open
#include "../src/kv/kv_seg.c"
#undef open
#define fopen fault_fopen
#define fgets fault_fgets
#define ferror fault_ferror
#include "../src/kv/kv_lsm.c"
#undef fopen
#undef fgets
#undef ferror

static FILE *fault_fopen(const char *path, const char *mode)
{
    size_t n = strlen(path);

    if (f_open_errno && mode[0] == 'r' && n >= 9 && strcmp(path + n - 9, "/MANIFEST") == 0) {
        errno = f_open_errno;
        return NULL;
    }
    return fopen(path, mode);
}

/* The read_at-th line read of the MANIFEST fails: NULL, and the stream reports an error. */
static char *fault_fgets(char *s, int n, FILE *f)
{
    if (f_read_at && ++f_read_calls == f_read_at) {
        f_read_err = 1;
        return NULL;
    }
    return fgets(s, n, f);
}

static int fault_ferror(FILE *f)
{
    return f_read_err || ferror(f);
}

struct seg {
    char name[64];
    off_t size;
};
static struct seg g_segs[16];
static unsigned g_nsegs;

static void new_dir(void)
{
    snprintf(g_dir, sizeof(g_dir), "%s/c%u", g_root, ++g_n);
    assert(!mkdir(g_dir, 0700));
}

static struct efs_kv *open_fixture_store(void)
{
    struct efs_kv_lsm_cfg cfg;

    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_NOSYNC;
    cfg.l0_max = 3;
    return efs_kv_lsm_open(g_dir, &cfg);
}

/* Two flushes: two L0 segments, both listed in MANIFEST. */
static void build_store(void)
{
    struct efs_kv *kv;
    char k[32], v[32];
    uint32_t l0 = 0, l1 = 0;

    new_dir();
    kv = open_fixture_store();
    assert(kv);
    for (int pass = 0; pass < 2; pass++) {
        for (int i = 0; i < 50; i++) {
            snprintf(k, sizeof(k), "k%d_%03d", pass, i);
            snprintf(v, sizeof(v), "v%d_%03d", pass, i);
            assert(efs_kv_put(kv, (const uint8_t *)k, (uint32_t)strlen(k),
                              (const uint8_t *)v, (uint32_t)strlen(v)) == EFS_OK);
        }
        assert(efs_kv_lsm_flush(kv) == EFS_OK);
    }
    assert(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK);
    assert(l0 == 2 && l1 == 0);
    efs_kv_lsm_close(kv);
}

static void snapshot_segs(void)
{
    DIR *d = opendir(g_dir);
    struct dirent *de;

    assert(d);
    g_nsegs = 0;
    while ((de = readdir(d))) {
        size_t n = strlen(de->d_name);
        char p[EFS_TEST_PATH + 128];
        struct stat st;

        if (strncmp(de->d_name, "seg-", 4) != 0 || n < 9 || strcmp(de->d_name + n - 4, ".sst") != 0)
            continue;
        assert(g_nsegs < 16);
        snprintf(p, sizeof(p), "%s/%s", g_dir, de->d_name);
        assert(!stat(p, &st));
        snprintf(g_segs[g_nsegs].name, sizeof(g_segs[g_nsegs].name), "%s", de->d_name);
        g_segs[g_nsegs].size = st.st_size;
        g_nsegs++;
    }
    closedir(d);
    assert(g_nsegs == 2);
}

static int segs_intact(void)
{
    for (unsigned i = 0; i < g_nsegs; i++) {
        char p[EFS_TEST_PATH + 128];
        struct stat st;

        snprintf(p, sizeof(p), "%s/%s", g_dir, g_segs[i].name);
        if (stat(p, &st) != 0 || st.st_size != g_segs[i].size)
            return 0;
    }
    return 1;
}

static int manifest_exists(void)
{
    char p[EFS_TEST_PATH + 64];
    struct stat st;

    snprintf(p, sizeof(p), "%s/MANIFEST", g_dir);
    return stat(p, &st) == 0;
}

/* A store that was refused: no segment file gone, MANIFEST kept, and a clean
 * open afterwards still reads the data. */
static void check_refused(struct efs_kv *kv)
{
    struct efs_kv *again;
    uint8_t buf[64];
    uint32_t len = sizeof(buf);

    CHECK(kv == NULL, "open refused");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");
    CHECK(manifest_exists(), "MANIFEST kept");
    again = open_fixture_store();
    CHECK(again != NULL, "store opens once the fault is gone");
    if (again) {
        CHECK(efs_kv_get(again, (const uint8_t *)"k1_010", 6, buf, &len) == EFS_OK &&
              len == 6 && memcmp(buf, "v1_010", 6) == 0, "data readable after the refusal");
        efs_kv_lsm_close(again);
    }
}

static void refused(const char *name, int open_errno, int read_at)
{
    struct efs_kv *kv;

    g_case = name;
    build_store();
    snapshot_segs();
    f_open_errno = open_errno;
    f_read_at = read_at;
    f_read_calls = 0;
    f_read_err = 0;
    kv = open_fixture_store();
    f_open_errno = 0;
    f_read_at = 0;
    f_read_err = 0;
    check_refused(kv);
}

/* K353: a segment the MANIFEST lists cannot be opened (EMFILE, ENFILE, EIO-class): the member refuses to start
 * and says which errno; it never starts with fewer segments, and deletes no file. */
static void seg_open_refused(const char *name, int e, const char *text)
{
    char logp[EFS_TEST_PATH + 16], buf[4096] = "";
    struct efs_kv *kv;
    int saved, lf;
    FILE *f;

    g_case = name;
    build_store();
    snapshot_segs();
    snprintf(logp, sizeof(logp), "%s/stderr.log", g_root);
    lf = open(logp, O_CREAT | O_TRUNC | O_WRONLY, 0600);
    assert(lf >= 0);
    fflush(stderr);
    saved = dup(2);
    dup2(lf, 2);
    f_seg_errno = e;
    kv = open_fixture_store();
    f_seg_errno = 0;
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    close(lf);
    f = fopen(logp, "r");
    assert(f);
    buf[fread(buf, 1, sizeof(buf) - 1, f)] = 0;
    fclose(f);
    CHECK(strstr(buf, text) != NULL, "the refusal names the errno");
    check_refused(kv);
}

/* The same open with the real EACCES from mode 000, not an injected one. */
static void eacces_real(void)
{
    char m[EFS_TEST_PATH + 64];
    struct efs_kv *kv;

    g_case = "EACCES on open (chmod 000)";
    if (geteuid() == 0) {
        /* root opens a mode 000 file; the injected EACCES cases above cover the errno */
        printf("test_kv_manifest_open: SKIP chmod 000 case (running as root)\n");
        return;
    }
    build_store();
    snapshot_segs();
    snprintf(m, sizeof(m), "%s/MANIFEST", g_dir);
    CHECK(chmod(m, 0) == 0, "chmod MANIFEST 000");
    kv = open_fixture_store();
    CHECK(chmod(m, 0600) == 0, "chmod MANIFEST back to 0600");
    check_refused(kv);
}

static void control_reopen(void)
{
    struct efs_kv *kv;
    uint8_t buf[64];
    uint32_t len = sizeof(buf);

    g_case = "control: normal reopen";
    build_store();
    snapshot_segs();
    kv = open_fixture_store();
    CHECK(kv != NULL, "open");
    if (kv) {
        CHECK(efs_kv_get(kv, (const uint8_t *)"k0_000", 6, buf, &len) == EFS_OK && len == 6,
              "value readable after reopen");
        efs_kv_lsm_close(kv);
    }
    CHECK(segs_intact(), "segment files intact after a normal reopen");
}

static void control_fresh(void)
{
    struct efs_kv *kv;
    uint32_t l0 = 1, l1 = 1;

    g_case = "control: new empty directory (ENOENT) starts";
    new_dir();
    kv = open_fixture_store();
    CHECK(kv != NULL, "empty directory opens");
    if (kv) {
        CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK && l0 == 0 && l1 == 0, "no segments");
        efs_kv_lsm_close(kv);
    }
}

/* K407 part 2: segments listed by a MANIFEST that is then lost. The open must be refused, every segment must keep
 * its size, and no new MANIFEST may be written. */
static void segments_without_manifest_are_refused(void)
{
    struct efs_kv *kv;
    char p[EFS_TEST_PATH + 64];

    g_case = "segments and no MANIFEST: open refused, nothing deleted or written";
    build_store();
    snapshot_segs();
    snprintf(p, sizeof(p), "%s/MANIFEST", g_dir);
    assert(!unlink(p));
    kv = open_fixture_store();
    CHECK(kv == NULL, "open refused");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");
    CHECK(!manifest_exists(), "no MANIFEST written");
}

/* K418: a MANIFEST cut at a line boundary reads as a clean end of file, and gc_orphans would unlink the
 * segments it omits. The end line (row count and hash) must match the rows, or the open is refused: every
 * segment keeps its size and the MANIFEST stays. */
enum manifest_damage { CUT_AFTER_HEADER, CUT_AFTER_ROW, DROP_END, COUNT_OFF, HASH_OFF, SWAP_ROWS, ROW_AFTER_END,
                       HEADER_NS_OFF };

static size_t damage_manifest(const char *buf, size_t n, enum manifest_damage how, char *out, size_t cap)
{
    const char *hdr_end = (const char *)memchr(buf, '\n', n) + 1;
    const char *row1_end = (const char *)memchr(hdr_end, '\n', (size_t)(buf + n - hdr_end)) + 1;
    const char *end = strstr(buf, "END ");
    unsigned rows = 0;
    unsigned long long hash = 0;
    size_t k = 0;

    assert(end && sscanf(end, "END %u %llx", &rows, &hash) == 2);
    switch (how) {
    case CUT_AFTER_HEADER:
        k = (size_t)(hdr_end - buf);
        memcpy(out, buf, k);
        break;
    case CUT_AFTER_ROW:
        k = (size_t)(row1_end - buf);
        memcpy(out, buf, k);
        break;
    case DROP_END:
        k = (size_t)(end - buf);
        memcpy(out, buf, k);
        break;
    case COUNT_OFF:
    case HASH_OFF:
        k = (size_t)(end - buf);
        memcpy(out, buf, k);
        k += (size_t)snprintf(out + k, cap - k, "END %u %016llx\n", how == COUNT_OFF ? rows + 1 : rows,
                              how == HASH_OFF ? hash ^ 1ull : hash);
        break;
    case SWAP_ROWS: {
        size_t r1 = (size_t)(row1_end - hdr_end), r2 = (size_t)(end - row1_end);
        memcpy(out, buf, (size_t)(hdr_end - buf));
        k = (size_t)(hdr_end - buf);
        memcpy(out + k, row1_end, r2);
        k += r2;
        memcpy(out + k, hdr_end, r1);
        k += r1;
        memcpy(out + k, end, n - (size_t)(end - buf));
        k += n - (size_t)(end - buf);
        break;
    }
    case ROW_AFTER_END:
        memcpy(out, buf, n);
        k = n;
        k += (size_t)snprintf(out + k, cap - k, "0 1\n");
        break;
    case HEADER_NS_OFF: {
        unsigned long long ns = 0;
        unsigned req = 0;
        assert(sscanf(buf, "KVLSM2 %llu %u", &ns, &req) == 2);
        k = (size_t)snprintf(out, cap, "KVLSM2 %llu %u\n", ns + 1, req);
        memcpy(out + k, hdr_end, n - (size_t)(hdr_end - buf));
        k += n - (size_t)(hdr_end - buf);
        break;
    }
    }
    assert(k < cap);
    return k;
}

static void manifest_damaged(const char *name, enum manifest_damage how)
{
    struct efs_kv *kv;
    char p[EFS_TEST_PATH + 64];
    char buf[4096], out[4096];
    FILE *f;
    size_t n, m;

    g_case = name;
    build_store();
    snapshot_segs();
    snprintf(p, sizeof(p), "%s/MANIFEST", g_dir);
    f = fopen(p, "rb");
    assert(f);
    n = fread(buf, 1, sizeof(buf) - 1, f);
    assert(!fclose(f) && n > 0 && n < sizeof(buf) - 64);
    m = damage_manifest(buf, n, how, out, sizeof(out));
    f = fopen(p, "wb");
    assert(f && fwrite(out, 1, m, f) == m);
    assert(!fclose(f));
    kv = open_fixture_store();
    CHECK(kv == NULL, "open refused");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");
    CHECK(manifest_exists(), "MANIFEST kept");
}

static void manifest_intact_opens(void)
{
    struct efs_kv *kv;

    g_case = "control: intact MANIFEST with its end line opens";
    build_store();
    snapshot_segs();
    kv = open_fixture_store();
    CHECK(kv != NULL, "intact MANIFEST opens");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");
}

static void manifest_cut_cases(void)
{
    manifest_intact_opens();
    manifest_damaged("MANIFEST cut after the header: open refused, nothing deleted", CUT_AFTER_HEADER);
    manifest_damaged("MANIFEST cut after the first row: open refused, nothing deleted", CUT_AFTER_ROW);
    manifest_damaged("MANIFEST without its end line: open refused, nothing deleted", DROP_END);
    manifest_damaged("MANIFEST end line counts one row too many: open refused", COUNT_OFF);
    manifest_damaged("MANIFEST end line hash wrong: open refused", HASH_OFF);
    manifest_damaged("MANIFEST rows reordered under a valid end line: open refused", SWAP_ROWS);
    manifest_damaged("MANIFEST row after the end line: open refused", ROW_AFTER_END);
    manifest_damaged("MANIFEST header namespace changed under a valid end line: open refused", HEADER_NS_OFF);
}

/* Controls that stay green: a directory with only MANIFEST.tmp (a MANIFEST write that never renamed) opens. */
static void control_only_temp_manifest_opens(void)
{
    struct efs_kv *kv;
    char p[EFS_TEST_PATH + 64];
    FILE *f;

    g_case = "control: only MANIFEST.tmp opens";
    new_dir();
    snprintf(p, sizeof(p), "%s/MANIFEST.tmp", g_dir);
    f = fopen(p, "wb");
    assert(f);
    assert(fputs("KVLSM2 0 0\n", f) >= 0);
    assert(!fclose(f));
    kv = open_fixture_store();
    CHECK(kv != NULL, "MANIFEST.tmp alone opens");
    if (kv)
        efs_kv_lsm_close(kv);
}

/* Controls that stay green: with a valid MANIFEST, an orphan segment is still collected and the listed ones stay. */
static void control_orphan_beside_manifest_is_collected(void)
{
    struct efs_kv *kv;
    char src[EFS_TEST_PATH + 128], dst[EFS_TEST_PATH + 128];
    char buf[4096];
    size_t n;
    FILE *in, *out;

    g_case = "control: orphan segment beside a valid MANIFEST is collected";
    build_store();
    snapshot_segs();
    snprintf(src, sizeof(src), "%s/%s", g_dir, g_segs[0].name);
    snprintf(dst, sizeof(dst), "%s/seg-0-0000099999.sst", g_dir);
    in = fopen(src, "rb");
    out = fopen(dst, "wb");
    assert(in && out);
    while ((n = fread(buf, 1, sizeof(buf), in)) > 0)
        assert(fwrite(buf, 1, n, out) == n);
    fclose(in);
    assert(!fclose(out));
    kv = open_fixture_store();
    CHECK(kv != NULL, "open with a valid MANIFEST");
    if (kv) {
        uint8_t v[64];
        uint32_t len = sizeof(v);

        CHECK(efs_kv_get(kv, (const uint8_t *)"k1_010", 6, v, &len) == EFS_OK && len == 6 &&
              memcmp(v, "v1_010", 6) == 0, "listed data readable");
        efs_kv_lsm_close(kv);
    }
    CHECK(access(dst, F_OK) != 0, "orphan segment collected");
    CHECK(segs_intact(), "listed segments intact");
}

/* Controls that stay green: records in the log and no segment (nothing was flushed), MANIFEST lost. Nothing is lost:
 * gc_orphans() does not touch a log file, and the reopen replays every record. */
static void control_log_without_manifest_replays(void)
{
    struct efs_kv *kv;
    char k[32], v[32], p[EFS_TEST_PATH + 64];
    uint32_t l0 = 1, l1 = 1;

    g_case = "control: log without a segment, MANIFEST lost: every record replays";
    new_dir();
    kv = open_fixture_store();
    assert(kv);
    for (int i = 0; i < 20; i++) {
        snprintf(k, sizeof(k), "k%03d", i);
        snprintf(v, sizeof(v), "v%03d", i);
        assert(efs_kv_put(kv, (const uint8_t *)k, (uint32_t)strlen(k),
                          (const uint8_t *)v, (uint32_t)strlen(v)) == EFS_OK);
    }
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK && l0 == 0 && l1 == 0, "no segment before the close");
    efs_kv_lsm_close(kv);
    snprintf(p, sizeof(p), "%s/MANIFEST", g_dir);
    CHECK(!unlink(p), "MANIFEST removed");
    kv = open_fixture_store();
    CHECK(kv != NULL, "open succeeds with a log and no MANIFEST");
    if (kv) {
        for (int i = 0; i < 20; i++) {
            uint8_t got[64];
            uint32_t len = sizeof(got);

            snprintf(k, sizeof(k), "k%03d", i);
            snprintf(v, sizeof(v), "v%03d", i);
            CHECK(efs_kv_get(kv, (const uint8_t *)k, (uint32_t)strlen(k), got, &len) == EFS_OK &&
                  len == strlen(v) && memcmp(got, v, len) == 0, "record replayed");
        }
        efs_kv_lsm_close(kv);
    }
}

static void write_manifest_bytes(const char *content, size_t len)
{
    char m[EFS_TEST_PATH + 64];
    FILE *f;

    snprintf(m, sizeof(m), "%s/MANIFEST", g_dir);
    f = fopen(m, "wb");
    assert(f != NULL);
    if (len > 0)
        assert(fwrite(content, 1, len, f) == len);
    assert(fclose(f) == 0);
}

/* Case 2 (thread 613): MANIFEST replaced by a directory (EISDIR on Linux). */
static void manifest_is_dir_refused(void)
{
    char m[EFS_TEST_PATH + 64];
    struct efs_kv *kv;

    g_case = "MANIFEST is a directory (EISDIR)";
    build_store();
    snapshot_segs();
    snprintf(m, sizeof(m), "%s/MANIFEST", g_dir);
    assert(unlink(m) == 0);
    assert(mkdir(m, 0700) == 0);
    kv = open_fixture_store();
    CHECK(kv == NULL, "open refused when MANIFEST is a directory");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");
    assert(rmdir(m) == 0);
}

/* Case 3 (thread 613): 0-byte MANIFEST and header without trailing newline. */
static void manifest_empty_and_header_no_nl_refused(void)
{
    struct efs_kv *kv;

    g_case = "0-byte MANIFEST";
    build_store();
    snapshot_segs();
    write_manifest_bytes("", 0);
    kv = open_fixture_store();
    CHECK(kv == NULL, "open refused on 0-byte MANIFEST");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");

    g_case = "MANIFEST header without trailing newline";
    build_store();
    snapshot_segs();
    write_manifest_bytes("KVLSM2 5 14", 11);
    kv = open_fixture_store();
    CHECK(kv == NULL, "open refused on header without newline");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");
}

/* Case 4 (thread 613): wrong version prefix and unknown capability bit. */
static void manifest_wrong_version_and_cap_refused(void)
{
    struct efs_kv *kv;

    g_case = "MANIFEST wrong version (KVLSM1)";
    build_store();
    snapshot_segs();
    write_manifest_bytes("KVLSM1 5 14\n", 12);
    kv = open_fixture_store();
    CHECK(kv == NULL, "open refused on KVLSM1");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");

    g_case = "MANIFEST unknown capability bit (64)";
    build_store();
    snapshot_segs();
    write_manifest_bytes("KVLSM2 5 64\n", 12);
    kv = open_fixture_store();
    CHECK(kv == NULL, "open refused on unknown capability bit");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");
}

/* Case 5 (thread 613): mid-row truncation ("0 ") after a valid header. */
static void manifest_mid_row_cut_refused(void)
{
    char m[EFS_TEST_PATH + 64], hdr[128], buf[160];
    FILE *f;
    struct efs_kv *kv;

    g_case = "MANIFEST mid-row cut (\"0 \")";
    build_store();
    snapshot_segs();
    snprintf(m, sizeof(m), "%s/MANIFEST", g_dir);
    f = fopen(m, "rb");
    assert(f != NULL);
    assert(fgets(hdr, sizeof(hdr), f) != NULL);
    fclose(f);
    snprintf(buf, sizeof(buf), "%s0 ", hdr);
    write_manifest_bytes(buf, strlen(buf));
    kv = open_fixture_store();
    CHECK(kv == NULL, "open refused on mid-row cut");
    if (kv)
        efs_kv_lsm_close(kv);
    CHECK(segs_intact(), "every segment file still there, same size");
}

int main(void)
{
    efs_test_path(g_root, sizeof(g_root), "efs-kv-manifest-open-XXXXXX");
    assert(efs_test_mkdtemp(g_root));

    control_reopen();
    control_fresh();
    segments_without_manifest_are_refused();
    control_only_temp_manifest_opens();
    control_orphan_beside_manifest_is_collected();
    control_log_without_manifest_replays();
    refused("EACCES on open (injected)", EACCES, 0);
    refused("EIO on open (injected)", EIO, 0);
    refused("ENFILE on open (injected)", ENFILE, 0);
    refused("EMFILE on open (injected)", EMFILE, 0);
    refused("read error in the middle of MANIFEST", 0, 3);
    eacces_real();
    seg_open_refused("segment open EMFILE", EMFILE, "Too many open files (errno 24)");
    seg_open_refused("segment open ENFILE", ENFILE, "errno 23");
    manifest_cut_cases();
    manifest_is_dir_refused();
    manifest_empty_and_header_no_nl_refused();
    manifest_wrong_version_and_cap_refused();
    manifest_mid_row_cut_refused();

    if (failures) {
        fprintf(stderr, "test_kv_manifest_open: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_kv_manifest_open: OK\n");
    return 0;
}
