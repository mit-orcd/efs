/* Durable ordered-KV tests. No sockets, no cluster. Uses a temp directory:
 * every case that claims durability reopens the store, and the crash cases
 * really exit the process so an unfsynced page cache cannot pass for them.
 * The compaction-crash case needs the EFS_FAULTS die hook and lives in
 * tests/faults/test_kv_compact_crash.c. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"
#include "efs/meta_apply.h"
#include "efs/raft.h"
#include "../src/kv/kv_lsm_internal.h"

#include <dirent.h>
#include <limits.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "test_tmpdir.h"

static int failures = 0;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, msg);     \
            failures++;                                                       \
        }                                                                     \
    } while (0)

static char g_dir[512];

static void rmtree(const char *dir)
{
    DIR *d = opendir(dir);
    struct dirent *de;
    char p[1024];

    if (!d)
        return;
    while ((de = readdir(d))) {
        if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0)
            continue;
        snprintf(p, sizeof(p), "%s/%s", dir, de->d_name);
        unlink(p);
    }
    closedir(d);
    rmdir(dir);
}

static struct efs_kv *open_store(int sync_mode, uint32_t memtable_max)
{
    struct efs_kv_lsm_cfg cfg;

    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = sync_mode;
    cfg.memtable_max = memtable_max;
    cfg.l0_max = 3;
    return efs_kv_lsm_open(g_dir, &cfg);
}

static int put_s(struct efs_kv *kv, const char *k, const char *v)
{
    return efs_kv_put(kv, (const uint8_t *)k, (uint32_t)strlen(k),
                      (const uint8_t *)v, (uint32_t)strlen(v));
}

/* EFS_OK and v matches, or the rc otherwise. */
static int get_is(struct efs_kv *kv, const char *k, const char *v)
{
    uint8_t buf[256];
    uint32_t len = sizeof(buf);
    int rc = efs_kv_get(kv, (const uint8_t *)k, (uint32_t)strlen(k), buf, &len);

    if (rc != EFS_OK)
        return rc;
    if (len != strlen(v) || memcmp(buf, v, len) != 0)
        return EFS_ERR_PROTO;
    return EFS_OK;
}

struct acc {
    char buf[4096];
    int n;
};

static int acc_cb(void *user, const uint8_t *key, uint32_t klen,
                  const uint8_t *val, uint32_t vlen)
{
    struct acc *a = user;

    (void)val;
    (void)vlen;
    if (a->n + (int)klen + 2 >= (int)sizeof(a->buf))
        return EFS_ERR_INVAL;
    memcpy(a->buf + a->n, key, klen);
    a->n += (int)klen;
    a->buf[a->n++] = ',';
    a->buf[a->n] = 0;
    return 0;
}

static void test_semantics(void)
{
    struct efs_kv *kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    struct efs_kv_item it[3];
    struct acc a;
    uint8_t buf[8];
    uint32_t len;

    CHECK(kv != NULL, "open");
    if (!kv)
        return;
    CHECK(put_s(kv, "b", "2") == EFS_OK, "put b");
    CHECK(put_s(kv, "a", "1") == EFS_OK, "put a");
    CHECK(put_s(kv, "c", "3") == EFS_OK, "put c");
    CHECK(get_is(kv, "a", "1") == EFS_OK, "get a");
    CHECK(get_is(kv, "zz", "") == EFS_ERR_NOT_FOUND, "get absent");
    CHECK(put_s(kv, "a", "11") == EFS_OK, "overwrite a");
    CHECK(get_is(kv, "a", "11") == EFS_OK, "get overwritten");

    /* Short buffer reports the size and does not truncate (kv.h probe). */
    len = 0;
    CHECK(efs_kv_get(kv, (const uint8_t *)"a", 1, NULL, &len) == EFS_ERR_INVAL,
          "probe rc");
    CHECK(len == 2, "probe size");
    len = 1;
    CHECK(efs_kv_get(kv, (const uint8_t *)"a", 1, buf, &len) == EFS_ERR_INVAL,
          "short rc");

    CHECK(efs_kv_del(kv, (const uint8_t *)"a", 1) == EFS_OK, "del a");
    CHECK(get_is(kv, "a", "") == EFS_ERR_NOT_FOUND, "a gone");
    CHECK(efs_kv_del(kv, (const uint8_t *)"a", 1) == EFS_ERR_NOT_FOUND,
          "del twice");

    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan(kv, acc_cb, &a) == EFS_OK, "scan");
    CHECK(strcmp(a.buf, "b,c,") == 0, "scan order");

    /* A DEL of an absent key inside a batch is not an error. */
    it[0].op = EFS_KV_PUT;
    it[0].key = (const uint8_t *)"d";
    it[0].klen = 1;
    it[0].val = (const uint8_t *)"4";
    it[0].vlen = 1;
    it[1].op = EFS_KV_DEL;
    it[1].key = (const uint8_t *)"nope";
    it[1].klen = 4;
    it[1].val = NULL;
    it[1].vlen = 0;
    CHECK(efs_kv_batch(kv, it, 2) == EFS_OK, "batch del absent");
    CHECK(get_is(kv, "d", "4") == EFS_OK, "batch put");

    /* A DEL item's val/vlen are not part of the record and must not be
     * validated: callers fill DEL items from scan callbacks (op/key/klen
     * only) over uninitialised arrays. The memory KV never looked at them;
     * the WAL encoder's blanket vlen cap made the reaper's LANE_SWEEP fail
     * INVAL in production only (`apply lane-sweep rc=-5`). */
    it[0].op = EFS_KV_DEL;
    it[0].key = (const uint8_t *)"d";
    it[0].klen = 1;
    it[0].val = (const uint8_t *)0xdeadbeef;
    it[0].vlen = 0xffffffffu;
    CHECK(efs_kv_batch(kv, it, 1) == EFS_OK, "del with garbage vlen");
    CHECK(get_is(kv, "d", "") == EFS_ERR_NOT_FOUND, "garbage-vlen del applied");
    it[0].op = EFS_KV_PUT;
    it[0].val = (const uint8_t *)"4";
    it[0].vlen = 1;

    /* A rejected batch applies nothing. */
    it[2].op = 99;
    it[2].key = (const uint8_t *)"e";
    it[2].klen = 1;
    it[2].val = (const uint8_t *)"5";
    it[2].vlen = 1;
    it[0].key = (const uint8_t *)"e2";
    it[0].klen = 2;
    CHECK(efs_kv_batch(kv, it, 3) == EFS_ERR_INVAL, "bad op rejected");
    CHECK(get_is(kv, "e2", "4") == EFS_ERR_NOT_FOUND, "batch atomic");
    CHECK(efs_kv_batch(kv, it, 0) == EFS_OK, "empty batch");

    efs_kv_lsm_close(kv);
}

static void test_reopen_wal(void)
{
    struct efs_kv *kv;

    rmtree(g_dir);
    kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(kv != NULL, "open");
    if (!kv)
        return;
    CHECK(put_s(kv, "k1", "v1") == EFS_OK, "put");
    CHECK(put_s(kv, "k2", "v2") == EFS_OK, "put");
    CHECK(efs_kv_del(kv, (const uint8_t *)"k1", 2) == EFS_OK, "del");
    efs_kv_lsm_close(kv);

    kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(kv != NULL, "reopen");
    if (!kv)
        return;
    CHECK(get_is(kv, "k2", "v2") == EFS_OK, "replayed put");
    CHECK(get_is(kv, "k1", "") == EFS_ERR_NOT_FOUND, "replayed del");
    efs_kv_lsm_close(kv);
}

static void test_flush_and_levels(void)
{
    struct efs_kv *kv;
    uint32_t l0 = 0, l1 = 0;
    char k[32], v[32];
    int i;

    rmtree(g_dir);
    kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(kv != NULL, "open");
    if (!kv)
        return;
    for (i = 0; i < 200; i++) {
        snprintf(k, sizeof(k), "key%04d", i);
        snprintf(v, sizeof(v), "val%04d", i);
        CHECK(put_s(kv, k, v) == EFS_OK, "put");
    }
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count");
    CHECK(l0 == 1 && l1 == 0, "one L0 after flush");

    /* Reads must now come out of the segment, and a tombstone written after
     * the flush has to shadow the value inside it. */
    CHECK(get_is(kv, "key0000", "val0000") == EFS_OK, "read from L0");
    CHECK(get_is(kv, "key0199", "val0199") == EFS_OK, "read from L0 last");
    CHECK(efs_kv_del(kv, (const uint8_t *)"key0100", 7) == EFS_OK, "del");
    CHECK(get_is(kv, "key0100", "") == EFS_ERR_NOT_FOUND, "tombstone shadows");
    CHECK(put_s(kv, "key0101", "new") == EFS_OK, "overwrite over L0");
    CHECK(get_is(kv, "key0101", "new") == EFS_OK, "memtable wins");

    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush 2");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "compact");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count 2");
    CHECK(l0 == 0 && l1 == 1, "compacted into L1");
    CHECK(get_is(kv, "key0100", "") == EFS_ERR_NOT_FOUND, "tombstone applied");
    CHECK(get_is(kv, "key0101", "new") == EFS_OK, "newest kept");
    CHECK(get_is(kv, "key0000", "val0000") == EFS_OK, "old kept");

    efs_kv_lsm_close(kv);
    kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(kv != NULL, "reopen after compact");
    if (!kv)
        return;
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count 3");
    CHECK(l0 == 0 && l1 == 1, "manifest survived");
    CHECK(get_is(kv, "key0101", "new") == EFS_OK, "value survived");
    CHECK(get_is(kv, "key0100", "") == EFS_ERR_NOT_FOUND, "delete survived");
    efs_kv_lsm_close(kv);
}

/* One ordered scan must cross memtable, L0 and L1 with newest-wins. */
static void test_scan_across_levels(void)
{
    struct efs_kv *kv;
    struct acc a;

    rmtree(g_dir);
    kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(kv != NULL, "open");
    if (!kv)
        return;
    CHECK(put_s(kv, "p/a", "1") == EFS_OK, "put");
    CHECK(put_s(kv, "p/c", "1") == EFS_OK, "put");
    CHECK(put_s(kv, "q/z", "1") == EFS_OK, "put");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "compact to L1");
    CHECK(put_s(kv, "p/b", "1") == EFS_OK, "put");
    CHECK(efs_kv_del(kv, (const uint8_t *)"p/c", 3) == EFS_OK, "del");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush to L0");
    CHECK(put_s(kv, "p/d", "1") == EFS_OK, "put in memtable");

    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan(kv, acc_cb, &a) == EFS_OK, "scan");
    CHECK(strcmp(a.buf, "p/a,p/b,p/d,q/z,") == 0, "merged order");

    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_prefix(kv, (const uint8_t *)"p/", 2, acc_cb, &a) == EFS_OK,
          "scan_prefix");
    CHECK(strcmp(a.buf, "p/a,p/b,p/d,") == 0, "prefix bounded");

    /* Segments whose key range misses the prefix are skipped, not read:
     * a prefix below every L1 key, one above, and one whose only hit is
     * the segment's last key. */
    CHECK(put_s(kv, "r/a", "1") == EFS_OK, "put");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush r/ to L0");
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_prefix(kv, (const uint8_t *)"o/", 2, acc_cb, &a) == EFS_OK,
          "scan below");
    CHECK(a.n == 0, "nothing below");
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_prefix(kv, (const uint8_t *)"s/", 2, acc_cb, &a) == EFS_OK,
          "scan above");
    CHECK(a.n == 0, "nothing above");
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_prefix(kv, (const uint8_t *)"q/", 2, acc_cb, &a) == EFS_OK,
          "scan last key");
    CHECK(strcmp(a.buf, "q/z,") == 0, "last key of the L1 segment");
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_prefix(kv, (const uint8_t *)"r/", 2, acc_cb, &a) == EFS_OK,
          "scan L0 only");
    CHECK(strcmp(a.buf, "r/a,") == 0, "L0 segment past L1's range");
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_from(kv, (const uint8_t *)"q/", 2, (const uint8_t *)"q/zz",
                           4, acc_cb, &a) == EFS_OK, "scan_from past last");
    CHECK(a.n == 0, "start past the segment's last key");
    efs_kv_lsm_close(kv);
}

/* Pairs of key suffix and winning value. Refuse the first extra row. */
static int scan_pairs_cb(void *user, const uint8_t *k, uint32_t n,
                         const uint8_t *v, uint32_t vn)
{
    const char **want = user;

    if (!**want)
        return 2;
    CHECK(n == 3 && !memcmp(k, "p/", 2) && k[2] == (*want)[0] &&
          vn == 1 && v[0] == (*want)[1], "exact scan order and newest value");
    *want += 2;
    return 0;
}

static void test_scan_leading_runs(void)
{
    const uint8_t *p = (const uint8_t *)"p/";
    uint8_t resume[EFS_KV_KEY_MAX], start[3];
    uint32_t len;
    struct efs_kv_lsm_snapshot *snap = NULL;
    struct efs_kv_scan_stats st;
    const char *want;

    rmtree(g_dir);
    struct efs_kv *kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(kv != NULL, "open scan runs");
    if (!kv)
        return;
    /* Older runs lead up to c and g. At e all three sources tie and
     * the newest deletes. p0 sorts just beyond the requested prefix. */
    char key[] = "p/a";
    for (const char *s = "abcdeij"; *s; s++) {
        key[2] = *s;
        CHECK(!put_s(kv, key, "1"), "old run");
    }
    CHECK(!put_s(kv, "p0", "1") && !efs_kv_lsm_flush(kv) &&
          !efs_kv_lsm_compact(kv), "old run to L1");
    for (const char *s = "cdefg"; *s; s++) {
        key[2] = *s;
        CHECK(!put_s(kv, key, "2"), "middle run");
    }
    CHECK(!efs_kv_lsm_flush(kv), "middle run to L0");
    CHECK(!efs_kv_del(kv, (const uint8_t *)"p/e", 3) &&
          !put_s(kv, "p/g", "3") && !put_s(kv, "p/h", "3"), "newest run");

    want = "a1b1c2d2f2g3h3i1j1";
    CHECK(!efs_kv_scan_prefix(kv, p, 2, scan_pairs_cb, &want) && !*want, "live scan");
    CHECK(!efs_kv_lsm_snapshot_pin(kv, 1 << 20, &snap), "pin scan runs");
    if (snap) {
        want = "a1b1c2d2f2g3h3i1j1";
        CHECK(!efs_kv_lsm_snapshot_scan(snap, p, 2, NULL, 0, scan_pairs_cb, &want)
              && !*want, "snapshot agrees");
        efs_kv_lsm_snapshot_release(snap);
    }
    want = "a1";
    CHECK(efs_kv_lsm_scan_work(kv, p, 2, NULL, 0, 5, scan_pairs_cb, &want,
                               resume, &len) == 2 && !*want && !len,
          "callback refusal inside a run has no work cursor");
    want = "a1b1c2d2";
    efs_kv_lsm_scan_stats(NULL, 1);
    CHECK(efs_kv_lsm_scan_work(kv, p, 2, NULL, 0, 5, scan_pairs_cb, &want,
                               resume, &len) == 1 && !*want && len == 3 &&
          !memcmp(resume, "p/e", 3), "cursor includes hidden winner");
    efs_kv_lsm_scan_stats(&st, 1);
    CHECK(st.keys == 5 && st.emitted == 4 && st.tombstones == 1, "one charge per key");
    memcpy(start, resume, sizeof(start));
    want = "f2g3h3i1j1";
    CHECK(!efs_kv_lsm_scan_work(kv, p, 2, start, 3, 6, scan_pairs_cb, &want,
                                resume, &len) && !*want && !len,
          "inclusive resume ends exactly at prefix boundary");
    efs_kv_lsm_close(kv);
}

/* scan_from is what makes a paged readdir cost the page instead of the
 * directory, so it has to resume correctly from a key that exists, from one
 * that does not, and from a tombstone — with the same answers as the
 * in-memory store, across all three source kinds (L1, L0, memtable). */
static void test_scan_from(void)
{
    struct efs_kv *kv, *mem;
    struct acc a, b;
    int i;
    static const char *const keys[] = {"p/a", "p/b", "p/c", "p/d", "p/e"};

    rmtree(g_dir);
    kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    mem = efs_kv_mem_create();
    CHECK(kv != NULL && mem != NULL, "open");
    if (!kv || !mem)
        return;
    /* Spread the range over L1, L0 and the memtable. */
    CHECK(put_s(kv, "p/a", "1") == EFS_OK, "put");
    CHECK(put_s(kv, "p/c", "1") == EFS_OK, "put");
    CHECK(put_s(kv, "q/z", "1") == EFS_OK, "put");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "compact to L1");
    CHECK(put_s(kv, "p/b", "1") == EFS_OK, "put");
    CHECK(put_s(kv, "p/x", "1") == EFS_OK, "put");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush to L0");
    CHECK(put_s(kv, "p/d", "1") == EFS_OK, "put in memtable");
    CHECK(put_s(kv, "p/e", "1") == EFS_OK, "put in memtable");
    CHECK(efs_kv_del(kv, (const uint8_t *)"p/x", 3) == EFS_OK, "del");
    for (i = 0; i < (int)(sizeof(keys) / sizeof(keys[0])); i++)
        CHECK(put_s(mem, keys[i], "1") == EFS_OK, "mem put");
    CHECK(put_s(mem, "q/z", "1") == EFS_OK, "mem put");

    /* No start is exactly scan_prefix. */
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_from(kv, (const uint8_t *)"p/", 2, NULL, 0, acc_cb, &a) ==
              EFS_OK, "scan_from all");
    CHECK(strcmp(a.buf, "p/a,p/b,p/c,p/d,p/e,") == 0, "full range");

    /* Resume at a key that exists: inclusive. */
    memset(&a, 0, sizeof(a));
    memset(&b, 0, sizeof(b));
    CHECK(efs_kv_scan_from(kv, (const uint8_t *)"p/", 2, (const uint8_t *)"p/c",
                           3, acc_cb, &a) == EFS_OK, "scan_from existing");
    CHECK(efs_kv_scan_from(mem, (const uint8_t *)"p/", 2, (const uint8_t *)"p/c",
                           3, acc_cb, &b) == EFS_OK, "mem scan_from");
    CHECK(strcmp(a.buf, "p/c,p/d,p/e,") == 0, "resume inclusive");
    CHECK(strcmp(a.buf, b.buf) == 0, "lsm and mem agree");

    /* Resume between keys, and past a tombstone. */
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_from(kv, (const uint8_t *)"p/", 2, (const uint8_t *)"p/bb",
                           4, acc_cb, &a) == EFS_OK, "scan_from gap");
    CHECK(strcmp(a.buf, "p/c,p/d,p/e,") == 0, "resume at absent key");
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_from(kv, (const uint8_t *)"p/", 2, (const uint8_t *)"p/x",
                           3, acc_cb, &a) == EFS_OK, "scan_from tombstone");
    CHECK(a.n == 0, "tombstone not emitted on resume");

    /* Start outside the prefix: before yields everything, after yields none.
     * The prefix still bounds the answer, so q/z never appears. */
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_from(kv, (const uint8_t *)"p/", 2, (const uint8_t *)"a", 1,
                           acc_cb, &a) == EFS_OK, "scan_from before");
    CHECK(strcmp(a.buf, "p/a,p/b,p/c,p/d,p/e,") == 0, "start before prefix");
    memset(&a, 0, sizeof(a));
    CHECK(efs_kv_scan_from(kv, (const uint8_t *)"p/", 2, (const uint8_t *)"z", 1,
                           acc_cb, &a) == EFS_OK, "scan_from after");
    CHECK(a.n == 0, "start past prefix");

    /* Paging one entry at a time must visit each key exactly once. Resuming
     * strictly after key K means starting at K with a 0 byte appended: that
     * is the immediate successor of K and precedes anything longer that
     * begins with K, so no entry can be skipped or repeated. */
    {
        uint8_t next[64];
        uint32_t nlen = 0;
        char seen[256];
        int n = 0, guard;

        seen[0] = 0;
        for (guard = 0; guard < 16; guard++) {
            uint32_t klen;

            memset(&a, 0, sizeof(a));
            CHECK(efs_kv_scan_from(kv, (const uint8_t *)"p/", 2,
                                   nlen ? next : NULL, nlen, acc_cb, &a) ==
                      EFS_OK, "page");
            if (a.n == 0)
                break;
            klen = (uint32_t)strcspn(a.buf, ",");
            a.buf[klen] = 0; /* first key of this page */
            strcat(seen, a.buf);
            strcat(seen, ",");
            n++;
            memcpy(next, a.buf, klen);
            next[klen] = 0;
            nlen = klen + 1;
        }
        CHECK(n == 5, "paged the whole range");
        CHECK(strcmp(seen, "p/a,p/b,p/c,p/d,p/e,") == 0, "each key once");
    }

    efs_kv_mem_free(mem);
    efs_kv_lsm_close(kv);
}

/* The log file appends go to: the highest number with a header (the one above it is only prepared). */
static void current_wal(char *path, size_t cap)
{
    unsigned top = 0;
    DIR *d = opendir(g_dir);
    struct dirent *e;
    while (d && (e = readdir(d)) != NULL)
        if (!strncmp(e->d_name, "wal.", 4) && (unsigned)atoi(e->d_name + 4) > top) {
            char p[PATH_MAX], magic[8];
            snprintf(p, sizeof(p), "%s/%s", g_dir, e->d_name);
            FILE *f = fopen(p, "rb");
            if (f && fread(magic, 1, 8, f) == 8 && !memcmp(magic, "EFSKVW01", 8))
                top = (unsigned)atoi(e->d_name + 4);
            if (f) fclose(f);
        }
    if (d) closedir(d);
    snprintf(path, cap, "%s/wal.%u", g_dir, top);
}

/* Where the records of a log file end: after its 20-byte header, before any reserved zeros. */
static uint64_t wal_records_end(const char *path)
{
    FILE *f = fopen(path, "rb");
    uint8_t h[8];
    uint64_t end = 20;
    if (!f || fseeko(f, 20, SEEK_SET)) { if (f) fclose(f); return 0; }
    while (fread(h, 1, sizeof(h), f) == sizeof(h)) {
        uint32_t len = (uint32_t)h[4] | (uint32_t)h[5] << 8 | (uint32_t)h[6] << 16 | (uint32_t)h[7] << 24;
        if (!len || len > KV_LSM_REC_MAX || fseeko(f, len, SEEK_CUR)) break;
        end += 8 + len;
    }
    fclose(f);
    return end;
}

/* Recovery must remove the discarded bytes, not merely stop replay: a new
 * acknowledged record must still be reachable after a second process crash. */
static void test_torn_tail(void)
{
    static const uint8_t tails[][16] = {
        {0xaa, 0xbb, 0xcc},                         /* short header */
        {0, 0, 0, 0, 0, 0, 0, 0},                /* reserved zeros */
        {0xaa, 0xbb, 0xcc, 0xdd, 9, 0, 0, 0, 1}, /* short payload */
        {0xaa, 0xbb, 0xcc, 0xdd, 4, 0, 0, 0, 1, 0, 0, 0} /* bad CRC */
    };
    static const size_t lengths[] = {3, 8, 9, 12};
    for (unsigned k = 0; k < sizeof(lengths) / sizeof(lengths[0]); ++k) {
        rmtree(g_dir);
        struct efs_kv *kv = open_store(EFS_KV_LSM_SYNC, 0);
        CHECK(kv != NULL, "open tail fixture");
        if (!kv) return;
        CHECK(put_s(kv, "good", "yes") == EFS_OK, "durable prefix");
        efs_kv_lsm_close(kv);
        /* A normal reopen also discards any reserved zero EOF. */
        kv = open_store(EFS_KV_LSM_SYNC, 0);
        CHECK(kv && get_is(kv, "good", "yes") == EFS_OK, "normal reserved EOF recovery");
        if (!kv) return;
        efs_kv_lsm_close(kv);
        char path[600];
        current_wal(path, sizeof(path));
        uint64_t end = wal_records_end(path);
        CHECK(end > 20 && !truncate(path, (off_t)end), "prefix length");
        FILE *f = fopen(path, "ab");
        CHECK(f != NULL, "open append invalid tail");
        if (!f) return;
        CHECK(fwrite(tails[k], 1, lengths[k], f) == lengths[k], "append tail");
        CHECK(!fclose(f), "close invalid tail");
        pid_t child = fork();
        CHECK(child >= 0, "fork recovery writer");
        if (child == 0) {
            kv = open_store(EFS_KV_LSM_SYNC, 0);
            if (!kv || get_is(kv, "good", "yes") != EFS_OK ||
                put_s(kv, "after", "acknowledged") != EFS_OK) _exit(2);
            _exit(0); /* No destructor or compaction may mask the WAL defect. */
        }
        int status = 0;
        if (child < 0) return;
        CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) &&
              WEXITSTATUS(status) == 0, "repair and durable append before crash");
        kv = open_store(EFS_KV_LSM_SYNC, 0);
        CHECK(kv != NULL, "second recovery");
        if (!kv) return;
        CHECK(get_is(kv, "good", "yes") == EFS_OK, "prefix survived twice");
        CHECK(get_is(kv, "after", "acknowledged") == EFS_OK,
              "post-repair acknowledged write survived second recovery");
        CHECK(put_s(kv, "third", "restart") == EFS_OK, "append after second recovery");
        efs_kv_lsm_close(kv);
        kv = open_store(EFS_KV_LSM_SYNC, 0);
        CHECK(kv && get_is(kv, "third", "restart") == EFS_OK,
              "third recovery retains later append");
        if (kv) efs_kv_lsm_close(kv);
    }
}

/* Real durability: the child exits without unwinding after batch returned,
 * so only an fsync that already happened can make the parent see the write. */
static void test_crash_durability(void)
{
    pid_t pid;
    int status = 0;
    struct efs_kv *kv;

    rmtree(g_dir);
    pid = fork();
    CHECK(pid >= 0, "fork");
    if (pid < 0)
        return;
    if (pid == 0) {
        struct efs_kv *c = open_store(EFS_KV_LSM_SYNC, 0);
        if (!c)
            _exit(2);
        if (put_s(c, "durable", "1") != EFS_OK)
            _exit(3);
        if (put_s(c, "durable2", "2") != EFS_OK)
            _exit(4);
        _exit(0);
    }
    CHECK(waitpid(pid, &status, 0) == pid, "wait");
    CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0, "child ok");
    kv = open_store(EFS_KV_LSM_SYNC, 0);
    CHECK(kv != NULL, "reopen after crash");
    if (!kv)
        return;
    CHECK(get_is(kv, "durable", "1") == EFS_OK, "survived crash");
    CHECK(get_is(kv, "durable2", "2") == EFS_OK, "survived crash 2");
    efs_kv_lsm_close(kv);
}

/* Enough volume to force several flushes and a compaction on its own, then
 * verify every key through a reopen. */
static void test_bulk_auto_compact(void)
{
    struct efs_kv *kv;
    uint32_t l0 = 0, l1 = 0;
    char k[32], v[64];
    int i;
    int bad = 0;

    rmtree(g_dir);
    kv = open_store(EFS_KV_LSM_NOSYNC, 32 * 1024);
    CHECK(kv != NULL, "open");
    if (!kv)
        return;
    for (i = 0; i < 4000; i++) {
        snprintf(k, sizeof(k), "bulk/%06d", i);
        snprintf(v, sizeof(v), "value-for-%06d-padding-padding", i);
        if (put_s(kv, k, v) != EFS_OK)
            bad++;
        /* A put does not wait for the flush thread (K369): without this a slow host writes everything out in a
         * few large flushes and L0 never holds enough files to compact. */
        if (i % 300 == 299 && efs_kv_lsm_flush(kv) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "bulk puts");
    for (i = 0; i < 4000; i += 3) {
        snprintf(k, sizeof(k), "bulk/%06d", i);
        if (efs_kv_del(kv, (const uint8_t *)k, (uint32_t)strlen(k)) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "bulk deletes");
    CHECK(efs_kv_lsm_quiesce(kv) == EFS_OK, "quiesce");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count");
    CHECK(l1 > 0, "auto compaction ran");
    efs_kv_lsm_close(kv);

    kv = open_store(EFS_KV_LSM_NOSYNC, 32 * 1024);
    CHECK(kv != NULL, "reopen");
    if (!kv)
        return;
    for (i = 0; i < 4000; i++) {
        snprintf(k, sizeof(k), "bulk/%06d", i);
        snprintf(v, sizeof(v), "value-for-%06d-padding-padding", i);
        if (i % 3 == 0) {
            if (get_is(kv, k, v) != EFS_ERR_NOT_FOUND)
                bad++;
        } else if (get_is(kv, k, v) != EFS_OK) {
            bad++;
        }
    }
    CHECK(bad == 0, "all keys correct after reopen");
    efs_kv_lsm_close(kv);
}

static int put_ino(struct efs_kv *kv, uint32_t shard, efs_ino_t ino,
                   const char *v)
{
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen = 0;

    CHECK(efs_kv_key_inode(shard, ino, key, &klen) == EFS_OK, "key");
    return efs_kv_put(kv, key, klen, (const uint8_t *)v, (uint32_t)strlen(v));
}

static int get_ino(struct efs_kv *kv, uint32_t shard, efs_ino_t ino,
                   const char *v)
{
    uint8_t key[EFS_KV_KEY_MAX], buf[64];
    uint32_t klen = 0, vlen = sizeof(buf);
    int rc;

    CHECK(efs_kv_key_inode(shard, ino, key, &klen) == EFS_OK, "key");
    rc = efs_kv_get(kv, key, klen, buf, &vlen);
    if (!v)
        return rc;
    if (rc != EFS_OK)
        return rc;
    if (vlen != strlen(v) || memcmp(buf, v, vlen) != 0)
        return EFS_ERR_PROTO;
    return EFS_OK;
}

/* Group export is the existing WAL item payload, filtered by shard→group.
 * Import replaces that group's namespace and leaves the other group alone. */
static void test_kv_group_snap(void)
{
    struct efs_kv *src = efs_kv_mem_create();
    struct efs_kv *dst = efs_kv_mem_create();
    uint8_t *blob = NULL;
    uint32_t blen = 0;

    CHECK(src && dst, "mem kv");
    const uint8_t local_key[]={255,255,'r','a','f','t',0};
    CHECK(efs_kv_put(src,local_key,sizeof(local_key),(const uint8_t *)"source",6)==EFS_OK,"source local cursor");
    CHECK(efs_kv_put(dst,local_key,sizeof(local_key),(const uint8_t *)"target",6)==EFS_OK,"target local cursor");
    CHECK(put_ino(src, 1, 1, "odd") == EFS_OK, "put g0");
    CHECK(put_ino(src, 2, 2, "even") == EFS_OK, "put g2");
    CHECK(efs_kv_group_export(src, EFS_RAFT_GROUP_SHARD, 4096, &blob, &blen) ==
              EFS_OK,
          "export g0");
    CHECK(blen >= 4 && blob, "blob");
    CHECK(efs_kv_group_import(dst, EFS_RAFT_GROUP_SHARD, blob, blen) == EFS_OK,
          "import g0");
    CHECK(get_ino(dst, 1, 1, "odd") == EFS_OK, "g0 landed");
    uint8_t local_value[16];uint32_t local_length=sizeof(local_value);
    CHECK(efs_kv_get(dst,local_key,sizeof(local_key),local_value,&local_length)==EFS_OK &&
          local_length==6 && !memcmp(local_value,"target",6),"group import neither imports nor erases node-local cursor");
    CHECK(get_ino(dst, 2, 2, NULL) == EFS_ERR_NOT_FOUND, "g2 not in g0 snap");
    CHECK(put_ino(dst, 1, 1, "ODD") == EFS_OK, "overwrite");
    CHECK(efs_kv_group_import(dst, EFS_RAFT_GROUP_SHARD, blob, blen) == EFS_OK,
          "reimport same image");
    CHECK(get_ino(dst, 1, 1, "odd") == EFS_OK, "changed value restored");
    free(blob);
    blob = NULL;
    CHECK(put_ino(dst, 1, 99, "stale") == EFS_OK, "stale");
    CHECK(efs_kv_group_export(src, EFS_RAFT_GROUP_SHARD, 4096, &blob, &blen) ==
              EFS_OK,
          "export g0 again");
    CHECK(efs_kv_group_import(dst, EFS_RAFT_GROUP_SHARD, blob, blen) == EFS_OK,
          "replace");
    CHECK(get_ino(dst, 1, 99, NULL) == EFS_ERR_NOT_FOUND, "stale deleted");
    CHECK(get_ino(dst, 1, 1, "odd") == EFS_OK, "live kept");
    free(blob);
    blob = NULL;
    /* Enough dest-only keys that the collect arena reallocs. Pointers into
     * the old arena used to reach efs_kv_batch and smash the LSM heap. */
    {
        uint32_t i;

        for (i = 3; i < 2000; i += 2)
            CHECK(put_ino(dst, 1, (efs_ino_t)i, "stale") == EFS_OK, "arena stale");
        CHECK(efs_kv_group_export(src, EFS_RAFT_GROUP_SHARD, 65536, &blob,
                                  &blen) == EFS_OK,
              "export arena");
        CHECK(efs_kv_group_import(dst, EFS_RAFT_GROUP_SHARD, blob, blen) ==
                  EFS_OK,
              "import arena");
        CHECK(get_ino(dst, 1, 1, "odd") == EFS_OK, "live after arena");
        CHECK(get_ino(dst, 1, 3, NULL) == EFS_ERR_NOT_FOUND, "first stale gone");
        CHECK(get_ino(dst, 1, 1999, NULL) == EFS_ERR_NOT_FOUND, "last stale gone");
        free(blob);
        blob = NULL;
    }
    {
        struct efs_kv *lsm;
        char saved[512];
        uint32_t i;

        memcpy(saved, g_dir, sizeof(saved));
        efs_test_own(efs_test_path(g_dir,sizeof(g_dir),"efs-kvlsm-snap-%d",(int)getpid()));
        rmtree(g_dir);
        lsm = open_store(EFS_KV_LSM_NOSYNC, 0);
        CHECK(lsm != NULL, "lsm snap");
        if (lsm) {
            for (i = 3; i < 2000; i += 2)
                CHECK(put_ino(lsm, 1, (efs_ino_t)i, "stale") == EFS_OK,
                      "lsm stale");
            CHECK(efs_kv_group_export(src, EFS_RAFT_GROUP_SHARD, 65536, &blob,
                                      &blen) == EFS_OK,
                  "export lsm");
            CHECK(efs_kv_group_import(lsm, EFS_RAFT_GROUP_SHARD, blob, blen) ==
                      EFS_OK,
                  "import lsm");
            CHECK(get_ino(lsm, 1, 1, "odd") == EFS_OK, "lsm live");
            CHECK(get_ino(lsm, 1, 3, NULL) == EFS_ERR_NOT_FOUND, "lsm stale gone");
            efs_kv_lsm_close(lsm);
        }
        rmtree(g_dir);
        memcpy(g_dir, saved, sizeof(g_dir));
        free(blob);
        blob = NULL;
    }
    CHECK(efs_kv_group_export(src, EFS_RAFT_GROUP_SHARD, 8, &blob, &blen) ==
              EFS_ERR_BUSY,
          "oversize is BUSY");
    efs_kv_mem_free(src);
    efs_kv_mem_free(dst);
}

/* Host snapshot calls efs_kv_lsm_flush, which used to only append L0.
 * At KV_LSM_MAX_SEGS the next write compact-crashes (fcstor004 SIGSEGV
 * in compact_emit / kv_seg_w_bytes). The smash is 64 L0 + 1 overlapping
 * L1 written into drop[64]. */
static void test_compact_full_l0(void)
{
    struct efs_kv_lsm_cfg cfg;
    struct efs_kv *kv;
    uint32_t l0 = 0, l1 = 0;
    char k[16], v[16];
    int i, bad = 0;

    rmtree(g_dir);
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_NOSYNC;
    cfg.memtable_max = 4u * 1024u * 1024u;
    /* Above the engine cap so the background compactor does not race the
     * "L0 is full" check. The cap itself (64) is what this test fills. */
    cfg.l0_max = 1000;
    kv = efs_kv_lsm_open(g_dir, &cfg);
    CHECK(kv != NULL, "open full-l0");
    if (!kv)
        return;
    for (i = 0; i < 64; i++) {
        snprintf(k, sizeof(k), "f%02d", i);
        snprintf(v, sizeof(v), "v%02d", i);
        if (put_s(kv, k, v) != EFS_OK || efs_kv_lsm_flush(kv) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "64 explicit flushes");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count at cap");
    CHECK(l0 == 64, "L0 at MAX_SEGS");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "compact 64 L0");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count after compact");
    CHECK(l0 == 0 && l1 >= 1, "64 L0 became L1");
    bad = 0;
    for (i = 0; i < 64; i++) {
        snprintf(k, sizeof(k), "f%02d", i);
        snprintf(v, sizeof(v), "w%02d", i);
        if (put_s(kv, k, v) != EFS_OK || efs_kv_lsm_flush(kv) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "second 64 L0 over L1");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count at 64+L1");
    CHECK(l0 == 64 && l1 >= 1, "full L0 plus overlapping L1");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "compact 64 L0 + L1");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count after 2nd");
    CHECK(l0 == 0 && l1 >= 1, "second compact emptied L0");
    bad = 0;
    for (i = 0; i < 64; i++) {
        snprintf(k, sizeof(k), "f%02d", i);
        snprintf(v, sizeof(v), "w%02d", i);
        if (get_is(kv, k, v) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "keys survived 64-L0 + L1 compact");
    efs_kv_lsm_close(kv);
}

/* L1 used to be a 64-slot array. Publish returned BUSY at the 65th file
 * and the MANIFEST loader refused to open it. The on-disk list is one
 * line per file; 80 ranges must compact, reopen, and read back. */
static void test_l1_grows(void)
{
    struct efs_kv_lsm_cfg cfg;
    struct efs_kv_lsm_view *view = NULL;
    struct efs_kv *kv;
    uint32_t l0 = 0, l1 = 0;
    char k[4], v[8];
    uint8_t got[8];
    uint32_t glen;
    int i, bad = 0, n = 80;

    rmtree(g_dir);
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_NOSYNC;
    cfg.memtable_max = 4u * 1024u * 1024u;
    cfg.l0_max = 1000;
    kv = efs_kv_lsm_open(g_dir, &cfg);
    CHECK(kv != NULL, "open l1 grow");
    if (!kv)
        return;
    for (i = 0; i < n; i++) {
        k[0] = (char)(i + 1);
        k[1] = 'k';
        k[2] = 0;
        snprintf(v, sizeof(v), "v%02d", i);
        if (put_s(kv, k, v) != EFS_OK || efs_kv_lsm_flush(kv) != EFS_OK ||
            efs_kv_lsm_compact(kv) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "80 range flush+compact");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK && l0 == 0 &&
              l1 == (uint32_t)n,
          "L1 past 64");
    CHECK(efs_kv_lsm_view_pin(kv, &view) == EFS_OK && view, "pin past 64");
    if (view) {
        k[0] = 1;
        k[1] = 'k';
        k[2] = 0;
        glen = sizeof(got);
        CHECK(efs_kv_lsm_view_get(view, (const uint8_t *)k, 2, got, &glen) ==
                  EFS_OK &&
              glen == 3 && memcmp(got, "v00", 3) == 0,
              "pinned view sees every segment");
        efs_kv_lsm_view_unpin(view);
    }
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(g_dir, &cfg);
    CHECK(kv != NULL, "reopen past 64 L1");
    if (!kv)
        return;
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK && l0 == 0 &&
              l1 == (uint32_t)n,
          "manifest kept every L1");
    bad = 0;
    for (i = 0; i < n; i++) {
        k[0] = (char)(i + 1);
        k[1] = 'k';
        k[2] = 0;
        snprintf(v, sizeof(v), "v%02d", i);
        if (get_is(kv, k, v) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "keys live past 64 L1");
    efs_kv_lsm_close(kv);
}

static int count_cb(void *user, const uint8_t *key, uint32_t klen,
                    const uint8_t *val, uint32_t vlen)
{
    (void)key; (void)klen; (void)val; (void)vlen;
    ++*(int *)user;
    return 0;
}

/* A scan keeps its merge sources in a fixed stack array and takes the heap past it. One L0 file per flush walks
 * the source count over that edge (K369: the array was one short of the limit, and a prefix scan overflowed it). */
static void test_scan_many_sources(void)
{
    struct efs_kv_lsm_cfg cfg;
    struct efs_kv *kv;
    char k[3] = {0, 'k', 0};
    int i, bad = 0, at = 0, past = 0;
    struct efs_kv_scan_stats st;

    rmtree(g_dir);
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_NOSYNC;
    cfg.memtable_max = 4u * 1024u * 1024u;
    cfg.l0_max = 1000;
    kv = efs_kv_lsm_open(g_dir, &cfg);
    CHECK(kv != NULL, "open many sources");
    if (!kv)
        return;
    for (i = 0; i < 136; i++) {
        int n = 0;

        k[0] = (char)(i + 1);
        if (put_s(kv, k, "v") != EFS_OK || efs_kv_lsm_flush(kv) != EFS_OK)
            bad++;
        efs_kv_lsm_scan_stats(NULL, 1);
        if (efs_kv_scan(kv, count_cb, &n) != EFS_OK || n != i + 1)
            bad++;
        efs_kv_lsm_scan_stats(&st, 1);
        /* sources: every segment plus the live memtable */
        at += st.segs + 1 == KV_SCAN_STACK_SRCS;
        past += st.segs + 1 == KV_SCAN_STACK_SRCS + 1;
    }
    CHECK(bad == 0, "scan across 1 to 136 segments");
    CHECK(at && past, "scanned at the stack array's size and one past it");
    efs_kv_lsm_close(kv);
}

/* 49 L0 files: a one-run flush still fits, but the pump must not walk
 * the memtable to discover that. nowait refuses; the waiting flush
 * still places the run. */
static void test_flush_nowait(void)
{
    struct efs_kv_lsm_cfg cfg;
    struct efs_kv *kv;
    uint32_t l0 = 0, l1 = 0;
    char k[8], v[8];
    int i, bad = 0;

    rmtree(g_dir);
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_NOSYNC;
    cfg.memtable_max = 4u * 1024u * 1024u;
    cfg.l0_max = 1000;
    kv = efs_kv_lsm_open(g_dir, &cfg);
    CHECK(kv != NULL, "open nowait");
    if (!kv)
        return;
    for (i = 0; i < 49; i++) {
        snprintf(k, sizeof(k), "n%02d", i);
        snprintf(v, sizeof(v), "v%02d", i);
        if (put_s(kv, k, v) != EFS_OK || efs_kv_lsm_flush(kv) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "49 flushes");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK && l0 == 49,
          "L0 at the nowait line");
    CHECK(put_s(kv, "n49", "v49") == EFS_OK, "one more key");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "one run still fits");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK && l0 == 50,
          "waiting flush published");
    CHECK(efs_kv_lsm_flush_nowait(kv) == EFS_OK, "empty memtable is OK");
    CHECK(put_s(kv, "n50", "v50") == EFS_OK, "key past the line");
    /* D10: admission is L0 bytes (1 GiB), not a file count. 51 tiny files
     * are far under that, so the nowait flush places the run. */
    CHECK(efs_kv_lsm_flush_nowait(kv) == EFS_OK, "nowait under the byte cap");
    /* It only freezes: the flush thread publishes, the waiting form waits for it. */
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK &&
          efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK && l0 == 51,
          "nowait flush published");
    efs_kv_lsm_close(kv);
}

/* Hold writes 32 records then one fsync; reopen must see them all. */
static void test_sync_hold(void)
{
    struct efs_kv *kv;
    char k[16], v[16];
    int i, bad = 0;

    rmtree(g_dir);
    kv = open_store(EFS_KV_LSM_SYNC, 0);
    CHECK(kv != NULL, "open hold");
    if (!kv)
        return;
    CHECK(efs_kv_lsm_sync_hold(kv) == EFS_OK, "hold");
    for (i = 0; i < 32; i++) {
        snprintf(k, sizeof(k), "h%02d", i);
        snprintf(v, sizeof(v), "v%02d", i);
        if (put_s(kv, k, v) != EFS_OK)
            bad++;
        /* A later put in the same hold must see the earlier one. */
        if (i > 0) {
            snprintf(k, sizeof(k), "h%02d", i - 1);
            snprintf(v, sizeof(v), "v%02d", i - 1);
            if (get_is(kv, k, v) != EFS_OK)
                bad++;
        }
    }
    CHECK(bad == 0, "32 puts under hold");
    CHECK(efs_kv_lsm_sync_release(kv) == EFS_OK, "release");
    efs_kv_lsm_close(kv);
    kv = open_store(EFS_KV_LSM_SYNC, 0);
    CHECK(kv != NULL, "reopen hold");
    if (!kv)
        return;
    bad = 0;
    for (i = 0; i < 32; i++) {
        snprintf(k, sizeof(k), "h%02d", i);
        snprintf(v, sizeof(v), "v%02d", i);
        if (get_is(kv, k, v) != EFS_OK)
            bad++;
    }
    CHECK(bad == 0, "hold fsync survived reopen");
    efs_kv_lsm_close(kv);
}

static void *view_worker(void *arg)
{
    struct efs_kv *kv = arg;
    int i, rc;

    for (i = 0; i < 20; i++) {
        char k[32], v[32];

        snprintf(k, sizeof(k), "extra%02d", i);
        snprintf(v, sizeof(v), "x%02d", i);
        if (put_s(kv, k, v) != EFS_OK)
            return (void *)1;
        if (efs_kv_lsm_flush(kv) != EFS_OK)
            return (void *)1;
        /* BUSY = under the 1/8 rule and under the file cap: nothing to
         * merge yet. That is the compactor's answer, not a failure. */
        rc = efs_kv_lsm_compact(kv);
        if (rc != EFS_OK && rc != EFS_ERR_BUSY)
            return (void *)1;
    }
    return NULL;
}

/* A pinned view keeps reading the segments it pinned while another thread
 * flushes and compacts. */
static void test_pinned_view(void)
{
    struct efs_kv *kv;
    struct efs_kv_lsm_view *view = NULL;
    pthread_t th;
    uint8_t buf[32];
    uint32_t n;
    int i, bad = 0;
    void *wr = NULL;

    rmtree(g_dir);
    kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(kv != NULL, "open view");
    if (!kv)
        return;
    CHECK(put_s(kv, "pinned", "old") == EFS_OK, "put pinned");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush pinned");
    CHECK(efs_kv_lsm_view_pin(kv, &view) == EFS_OK, "pin");
    CHECK(pthread_create(&th, NULL, view_worker, kv) == 0, "worker");
    for (i = 0; i < 100; i++) {
        n = sizeof(buf);
        if (efs_kv_lsm_view_get(view, (const uint8_t *)"pinned", 6, buf, &n) !=
                EFS_OK ||
            n != 3 || memcmp(buf, "old", 3) != 0)
            bad++;
    }
    CHECK(bad == 0, "view stable across compaction");
    CHECK(pthread_join(th, &wr) == 0, "join");
    CHECK(wr == NULL, "worker ok");
    n = sizeof(buf);
    CHECK(efs_kv_lsm_view_get(view, (const uint8_t *)"extra00", 7, buf, &n) ==
              EFS_ERR_NOT_FOUND,
          "view does not see later keys");
    CHECK(get_is(kv, "pinned", "old") == EFS_OK, "live still has pinned");
    CHECK(get_is(kv, "extra00", "x00") == EFS_OK, "live sees later key");
    efs_kv_lsm_view_unpin(view);
    efs_kv_lsm_close(kv);
}

/* W126: a peek at writer-owned state (REPORT's l0-hot check, stats,
 * query revisions) takes peek_mu only. A reader parked inside a scan
 * callback holds view_rw shared; the peeks must still return, where an
 * exclusive view would wait for that reader and, under writer
 * preference, stall every newer reader behind it. */
struct parked_scan {
    struct efs_kv *kv;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int inside, release, peeks_done, inner_peek;
};
static int run_peeks(struct efs_kv *kv)
{
    struct efs_kv_lsm_stats st;
    uint64_t rev[4096], txn = 0, act[8];
    uint32_t l0 = 0, l1 = 0;
    int ok = efs_kv_lsm_l0_hot(kv) == 0 &&
             efs_kv_lsm_stats(kv, &st) == EFS_OK &&
             efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK &&
             efs_kv_lsm_metadata_revisions(kv, rev, 4096) == EFS_OK &&
             efs_kv_lsm_transaction_revision(kv, &txn) == EFS_OK &&
             efs_kv_lsm_transaction_activity(kv, act) == EFS_OK;
    (void)efs_kv_lsm_cleanup_deferred(kv);
    /* One peek is one consistent cut: no L0 file means no L0 bytes. */
    if (ok && (st.n_l0 == 0) != (st.l0_bytes == 0))
        ok = 0;
    return ok;
}
static int parked_cb(void *user, const uint8_t *key, uint32_t klen,
                     const uint8_t *val, uint32_t vlen)
{
    struct parked_scan *p = user;
    (void)key; (void)klen; (void)val; (void)vlen;
    /* A peek inside a read section is allowed (view_rw, then peek_mu). */
    int inner = run_peeks(p->kv) ? 1 : -1;
    pthread_mutex_lock(&p->mu);
    p->inner_peek = inner;
    p->inside = 1;
    pthread_cond_broadcast(&p->cv);
    while (!p->release)
        pthread_cond_wait(&p->cv, &p->mu);
    pthread_mutex_unlock(&p->mu);
    return EFS_ERR_BUSY; /* one row is enough */
}
static void *parked_reader(void *arg)
{
    struct parked_scan *p = arg;
    (void)efs_kv_scan_prefix(p->kv, (const uint8_t *)"pk/", 3, parked_cb, p);
    return NULL;
}
static void *peeker(void *arg)
{
    struct parked_scan *p = arg;
    int ok = run_peeks(p->kv);
    pthread_mutex_lock(&p->mu);
    p->peeks_done = ok ? 1 : -1;
    pthread_cond_broadcast(&p->cv);
    pthread_mutex_unlock(&p->mu);
    return NULL;
}
/* Writers that hold mu while they wait for the parked reader. Mode 1 is
 * a plain lsm_lock (the compactor's first lsm_lock, a cond-wait return);
 * mode 2 is a flush that yielded the view for its file I/O before the
 * reader entered and reclaims it once go is set. Mode 3 stays in the
 * yielded state (flush I/O) until release. state: 1 = yielded, 2 = got
 * the view and released it, -1 = a peek failed. */
struct queued_wr {
    struct kv_lsm *l;
    struct parked_scan *p;
    int mode;
    int state;
    int go, release;
};
static void *queued_writer(void *arg)
{
    struct queued_wr *w = arg;
    struct kv_lsm *l = w->l;
    int y;

    lsm_lock(l);
    if (w->mode >= 2) {
        y = lsm_view_yield(l);
        pthread_mutex_lock(&w->p->mu);
        w->state = 1;
        pthread_cond_broadcast(&w->p->cv);
        while (!(w->mode == 2 ? w->go : w->release))
            pthread_cond_wait(&w->p->cv, &w->p->mu);
        pthread_mutex_unlock(&w->p->mu);
        /* A yielded owner peeks with peek_mu, like any thread. */
        int yok = run_peeks(w->p->kv);
        lsm_view_reclaim(l, y);
        if (!yok) {
            pthread_mutex_lock(&w->p->mu);
            w->state = -1;
            pthread_mutex_unlock(&w->p->mu);
        }
    }
    /* The owner holds peek_mu; its own peek must not wait on itself. */
    int ok = run_peeks(w->p->kv);
    lsm_unlock(l);
    pthread_mutex_lock(&w->p->mu);
    if (w->state >= 0)
        w->state = ok ? 2 : -1;
    pthread_cond_broadcast(&w->p->cv);
    pthread_mutex_unlock(&w->p->mu);
    return NULL;
}
static int mu_taken(struct kv_lsm *l)
{
    if (pthread_mutex_trylock(&l->mu) != 0)
        return 1;
    pthread_mutex_unlock(&l->mu);
    return 0;
}
/* Waits (5 s at most) until *flag reaches want. Caller holds p->mu. */
static int wait_flag(struct parked_scan *p, int *flag, int want)
{
    struct timespec ts;

    clock_gettime(CLOCK_REALTIME, &ts);
    ts.tv_sec += 5;
    while (*flag != want && *flag >= 0 &&
           pthread_cond_timedwait(&p->cv, &p->mu, &ts) == 0)
        ;
    return *flag == want;
}
/* K30 pinned the W126 ordering defect here: a writer holding mu queued on
 * view_rw behind a parked reader made every peek wait for that reader.
 * Now peeks wait only for a writer that owns the view. Mode 0: no writer
 * (the compactor is stopped). Mode 1: plain queued lsm_lock. Mode 2: a
 * flush-style reclaim after a yield queues behind the reader. Mode 3: a
 * writer parked in its yielded file-I/O window, then a reader. In every
 * mode the peeks must return while the reader is still parked and the
 * writer has not got the view. */
static void peek_beside_reader(int mode)
{
    struct parked_scan p;
    struct queued_wr w;
    pthread_t rd, pk, wr;
    struct kv_lsm *l;
    int done, wstate;

    rmtree(g_dir);
    memset(&p, 0, sizeof(p));
    memset(&w, 0, sizeof(w));
    p.kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(p.kv != NULL, "open peek store");
    if (!p.kv)
        return;
    l = p.kv->ctx;
    kv_compactor_stop(l);
    pthread_mutex_init(&p.mu, NULL);
    pthread_cond_init(&p.cv, NULL);
    CHECK(put_s(p.kv, "pk/a", "1") == EFS_OK, "put peek row");
    w.l = l;
    w.p = &p;
    w.mode = mode;
    if (mode >= 2) {
        /* Writer first: it yields and parks, then the reader enters. */
        CHECK(pthread_create(&wr, NULL, queued_writer, &w) == 0, "start writer");
        pthread_mutex_lock(&p.mu);
        CHECK(wait_flag(&p, &w.state, 1), "writer yielded");
        pthread_mutex_unlock(&p.mu);
    }
    CHECK(pthread_create(&rd, NULL, parked_reader, &p) == 0, "start reader");
    pthread_mutex_lock(&p.mu);
    CHECK(wait_flag(&p, &p.inside, 1), "reader parked");
    pthread_mutex_unlock(&p.mu);
    CHECK(p.inner_peek == 1, "peek inside a read section returns");
    if (mode == 1) {
        CHECK(pthread_create(&wr, NULL, queued_writer, &w) == 0, "start writer");
        /* Once mu is taken it stays taken: the writer cannot get view_rw
         * until the reader is released. */
        while (!mu_taken(l))
            usleep(1000);
    } else if (mode == 2) {
        /* The writer reclaims: it holds mu and queues on view_rw. */
        pthread_mutex_lock(&p.mu);
        w.go = 1;
        pthread_cond_broadcast(&p.cv);
        pthread_mutex_unlock(&p.mu);
        usleep(20 * 1000); /* let it reach the view_rw wait */
    }
    CHECK(pthread_create(&pk, NULL, peeker, &p) == 0, "start peeker");
    pthread_mutex_lock(&p.mu);
    done = wait_flag(&p, &p.peeks_done, 1);
    wstate = w.state;
    p.release = 1; /* unblock the reader either way, then join all */
    w.release = 1;
    pthread_cond_broadcast(&p.cv);
    pthread_mutex_unlock(&p.mu);
    CHECK(done, "W126: peeks return beside a reader and a queued writer");
    if (mode)
        CHECK(wstate == 1 || (mode == 1 && wstate == 0),
              "writer had not got the view while the reader was parked");
    pthread_join(rd, NULL);
    pthread_join(pk, NULL);
    if (mode)
        pthread_join(wr, NULL);
    CHECK(p.peeks_done == 1, "peeks consistent");
    if (mode)
        CHECK(w.state == 2, "writer got the view after the reader; owner peeks ok");
    pthread_cond_destroy(&p.cv);
    pthread_mutex_destroy(&p.mu);
    efs_kv_lsm_close(p.kv);
}

static void test_peek_beside_reader(void)
{
    int mode;

    for (mode = 0; mode <= 3; mode++)
        peek_beside_reader(mode);
}

/* W126: peeks and readers beside flushes and compaction swaps. The peeker
 * checks each cut is consistent; the reader checks no row is lost while
 * the levels change under it. TSan checks the peeked fields. The loops
 * pause between calls: memcheck's unfair thread lock let syscall-free
 * spinners starve the flusher (a 316 s MANIFEST phase, leak-check timeout). */
struct peek_storm {
    struct efs_kv *kv;
    int stop;
    int bad_peek, bad_read;
    unsigned long peeks, reads;
};
static void *storm_peeker(void *arg)
{
    struct peek_storm *s = arg;

    while (!__atomic_load_n(&s->stop, __ATOMIC_ACQUIRE)) {
        if (!run_peeks(s->kv))
            __atomic_store_n(&s->bad_peek, 1, __ATOMIC_RELEASE);
        __atomic_add_fetch(&s->peeks, 1, __ATOMIC_RELAXED);
        usleep(100);
    }
    return NULL;
}
static void *storm_reader(void *arg)
{
    struct peek_storm *s = arg;

    while (!__atomic_load_n(&s->stop, __ATOMIC_ACQUIRE)) {
        if (get_is(s->kv, "storm/base", "keep") != EFS_OK)
            __atomic_store_n(&s->bad_read, 1, __ATOMIC_RELEASE);
        __atomic_add_fetch(&s->reads, 1, __ATOMIC_RELAXED);
        usleep(100);
    }
    return NULL;
}
static void peeks_during_changes(int compact)
{
    struct peek_storm s;
    pthread_t pk[2], rd;
    char k[32], v[32];
    unsigned long before;
    int i, round, fl = 0;

    rmtree(g_dir);
    memset(&s, 0, sizeof(s));
    s.kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(s.kv != NULL, "open storm store");
    if (!s.kv)
        return;
    if (!compact)
        kv_compactor_stop(s.kv->ctx); /* flushes only; L0 grows */
    CHECK(put_s(s.kv, "storm/base", "keep") == EFS_OK, "put base");
    for (i = 0; i < 2; i++)
        CHECK(pthread_create(&pk[i], NULL, storm_peeker, &s) == 0, "peeker");
    CHECK(pthread_create(&rd, NULL, storm_reader, &s) == 0, "reader");
    for (round = 0; round < 12; round++) {
        for (i = 0; i < 64; i++) {
            snprintf(k, sizeof(k), "storm/%02d/%03d", round, i);
            snprintf(v, sizeof(v), "v%d", i);
            if (put_s(s.kv, k, v) != EFS_OK)
                fl++;
        }
        before = __atomic_load_n(&s.peeks, __ATOMIC_RELAXED);
        if (efs_kv_lsm_flush(s.kv) != EFS_OK)
            fl++;
        /* BUSY: nothing left to merge; the compactor thread got there. */
        if (compact) {
            int rc = efs_kv_lsm_compact(s.kv);
            if (rc != EFS_OK && rc != EFS_ERR_BUSY)
                fl++;
        }
        /* The peekers kept running across the change (no hang). */
        while (__atomic_load_n(&s.peeks, __ATOMIC_RELAXED) == before)
            usleep(100);
    }
    __atomic_store_n(&s.stop, 1, __ATOMIC_RELEASE);
    for (i = 0; i < 2; i++)
        pthread_join(pk[i], NULL);
    pthread_join(rd, NULL);
    CHECK(fl == 0, "puts, flushes and compactions succeed");
    CHECK(!s.bad_peek, "every peek saw a consistent cut");
    CHECK(!s.bad_read, "readers kept the row across level changes");
    CHECK(s.peeks > 0 && s.reads > 0, "peekers and reader ran");
    CHECK(get_is(s.kv, "storm/11/063", "v63") == EFS_OK, "last row readable");
    efs_kv_lsm_close(s.kv);
}

static void test_peeks_during_flush(void)
{
    peeks_during_changes(0);
}

static void test_peeks_during_compaction(void)
{
    peeks_during_changes(1);
}

/* A flush of two key[0] ranges is two L0 files. Compacting one range
 * rewrites that range's L1 and leaves the other file in place. */
static int sst_names(char names[][64], int cap)
{
    DIR *d = opendir(g_dir);
    struct dirent *de;
    int n = 0;

    if (!d)
        return 0;
    while ((de = readdir(d))) {
        if (strncmp(de->d_name, "seg-1-", 6) != 0)
            continue;
        if (n < cap)
            snprintf(names[n], 64, "%.63s", de->d_name);
        n++;
    }
    closedir(d);
    return n;
}

/* Model a crash that loses an obsolete SST unlink AFTER durable manifest
 * publication. The resurrected old file must never supply stale contents. */
static void test_compact_lost_unlink(void)
{
    rmtree(g_dir);struct efs_kv *kv=open_store(EFS_KV_LSM_SYNC,0);
    CHECK(kv,"lost unlink store");if(!kv)return;
    CHECK(!put_s(kv,"retired","old"),"old value");
    CHECK(!efs_kv_lsm_flush(kv) && !efs_kv_lsm_compact(kv) && !efs_kv_lsm_quiesce(kv),"old compacted segment");
    char names[8][64],old[1024],saved[1024];int n=sst_names(names,8);
    CHECK(n==1,"one old segment");if(n!=1){efs_kv_lsm_close(kv);return;}
    snprintf(old,sizeof(old),"%s/%s",g_dir,names[0]);
    snprintf(saved,sizeof(saved),"%s/saved-obsolete",g_dir);
    CHECK(!link(old,saved),"preserve obsolete segment bytes");
    CHECK(!put_s(kv,"retired","new"),"new value");
    CHECK(!efs_kv_lsm_flush(kv) && !efs_kv_lsm_compact(kv) && !efs_kv_lsm_quiesce(kv),"replacement published");
    CHECK(access(old,F_OK)!=0,"old segment was unlinked");
    efs_kv_lsm_close(kv);
    CHECK(!link(saved,old),"simulate lost unlink");
    kv=open_store(EFS_KV_LSM_SYNC,0);CHECK(kv,"reopen with resurrected SST");
    if(kv){CHECK(!get_is(kv,"retired","new"),"manifest excludes obsolete value");
        CHECK(access(old,F_OK)!=0,"reopen cleans obsolete SST");efs_kv_lsm_close(kv);}
    CHECK(kv_sync_dir("/dev/null")==EFS_ERR_IO,"required directory barrier failure is reported");
}

static void test_partitioned_flush(void)
{
    struct efs_kv_lsm_cfg cfg;
    struct efs_kv *kv;
    uint32_t l0 = 0, l1 = 0;
    uint8_t ka[8], kb[8], kc[8], buf[4];
    uint32_t len;
    char before[8][64], after[8][64];
    int nb, na, i, kept = 0;

    rmtree(g_dir);
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_NOSYNC;
    cfg.l0_max = 1000;
    kv = efs_kv_lsm_open(g_dir, &cfg);
    CHECK(kv != NULL, "open partitioned");
    if (!kv)
        return;
    memset(ka, 0x01, sizeof(ka));
    memset(kb, 0x80, sizeof(kb));
    memset(kc, 0x01, sizeof(kc));
    ka[7] = 1;
    kb[7] = 2;
    kc[7] = 3;
    CHECK(efs_kv_put(kv, ka, 8, (const uint8_t *)"A", 1) == EFS_OK, "put A");
    CHECK(efs_kv_put(kv, kb, 8, (const uint8_t *)"B", 1) == EFS_OK, "put B");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush two ranges");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count flush");
    CHECK(l0 == 2 && l1 == 0, "one L0 file per range");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "compact first range");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count 1");
    CHECK(l0 == 1 && l1 == 1, "one range stayed L0");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "compact second range");
    CHECK(efs_kv_lsm_seg_count(kv, &l0, &l1) == EFS_OK, "count 2");
    CHECK(l0 == 0 && l1 == 2, "each range its own L1");
    nb = sst_names(before, 8);
    CHECK(nb == 2, "two L1 files");
    CHECK(efs_kv_put(kv, kc, 8, (const uint8_t *)"C", 1) == EFS_OK, "put C");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush one range");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "compact that range");
    na = sst_names(after, 8);
    for (i = 0; i < nb && i < 8; i++) {
        int j;

        for (j = 0; j < na && j < 8; j++)
            if (strcmp(before[i], after[j]) == 0)
                kept++;
    }
    CHECK(kept >= 1, "other range's L1 file was not rewritten");
    len = sizeof(buf);
    CHECK(efs_kv_get(kv, ka, 8, buf, &len) == EFS_OK && buf[0] == 'A', "A");
    len = sizeof(buf);
    CHECK(efs_kv_get(kv, kb, 8, buf, &len) == EFS_OK && buf[0] == 'B', "B");
    len = sizeof(buf);
    CHECK(efs_kv_get(kv, kc, 8, buf, &len) == EFS_OK && buf[0] == 'C', "C");
    efs_kv_lsm_close(kv);
}

/* Two flushed L0s share keys. The export heap must keep the newest
 * value, drop a newer tombstone, and omit the other raft group. */
/* K352: a group image holds more than 2^32 - 1 rows. The start count stands in
 * for the rows before the three real ones. */
static void test_view_export_past_u32(void)
{
    struct efs_kv_lsm_cfg cfg;
    struct efs_kv *kv;
    struct efs_kv_lsm_view *view = NULL;
    char path[600];

    rmtree(g_dir);
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_NOSYNC;
    kv = efs_kv_lsm_open(g_dir, &cfg);
    CHECK(kv != NULL, "k352 open");
    if (!kv)
        return;
    CHECK(put_ino(kv, 1, 1, "a") == EFS_OK, "a");
    CHECK(put_ino(kv, 1, 11, "b") == EFS_OK, "b");
    CHECK(put_ino(kv, 1, 21, "c") == EFS_OK, "c");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "k352 flush");
    CHECK(efs_kv_lsm_view_pin(kv, &view) == EFS_OK && view, "k352 pin");
    snprintf(path, sizeof(path), "%s/snap.bin", g_dir);
    for (int d = -1; view && d <= 1; d++) {
        uint64_t start = (uint64_t)0xffffffffu - 3 + (uint64_t)(int64_t)d;
        int rc = efs_kv_lsm_view_export_from(view, EFS_RAFT_GROUP_SHARD, path, start);

        if (rc != EFS_OK)
            fprintf(stderr, "k352: %llu rows: rc=%d\n",
                    (unsigned long long)(start + 3), rc);
        CHECK(rc == EFS_OK, d < 0 ? "limit-1 rows" : d ? "limit+1 rows" : "limit rows");
        uint8_t h[KV_IMG_HDR] = {0};
        FILE *f = fopen(path, "rb");
        CHECK(f && fread(h, 1, sizeof(h), f) == sizeof(h) && !memcmp(h, KV_IMG_MAGIC, 8) &&
                  kv_img_get64(h + 8) == start + 3 && kv_img_get64(h + 16) == kv_img_sum(h),
              "header holds the 64-bit row count");
        if (f)
            fclose(f);
    }
    if (view)
        efs_kv_lsm_view_unpin(view);
    efs_kv_lsm_close(kv);
    rmtree(g_dir);
}

/* Exercise the part of an export that emits no records. The live sender
 * still needs to observe stop while walking the other group's keys. */
static int stop_export(void *ctx)
{
    unsigned *polls = ctx;
    return ++*polls == 3;
}

static void test_view_export_stop(void)
{
    char path[600], tmp[610], saved[4] = {0};
    struct efs_kv_lsm_view *view = NULL;
    unsigned polls = 0;

    rmtree(g_dir);
    struct efs_kv *kv = open_store(EFS_KV_LSM_NOSYNC, 0);
    CHECK(kv != NULL, "stop export open");
    if (!kv) return;
    for (unsigned i = 1; i <= 4096; ++i)
        CHECK(put_ino(kv, 2, i, "other") == EFS_OK, "other group key");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush before stop");
    CHECK(efs_kv_lsm_view_pin(kv, &view) == EFS_OK && view, "pin before stop");
    snprintf(path, sizeof(path), "%s/published.bin", g_dir);
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    FILE *f = fopen(path, "wb");
    CHECK(f && fwrite("old", 1, 3, f) == 3, "previous image");
    if (f) fclose(f);
    if (view) {
        CHECK(efs_kv_lsm_view_export_until_stop(view, EFS_RAFT_GROUP_SHARD, path,
                                                stop_export, &polls) == EFS_ERR_BUSY &&
              polls == 3, "stop during filtered scan");
        CHECK(access(tmp, F_OK) == -1 && errno == ENOENT, "no unfinished image");
        f = fopen(path, "rb");
        CHECK(f && fread(saved, 1, sizeof(saved), f) == 3 && !memcmp(saved, "old", 3),
              "stop preserves previous image");
        if (f) fclose(f);
        CHECK(efs_kv_lsm_view_export(view, EFS_RAFT_GROUP_SHARD, path) == EFS_OK,
              "same view exports after cancellation");
        struct stat st;
        CHECK(!stat(path, &st) && st.st_size == KV_IMG_HDR, "empty group image");
        efs_kv_lsm_view_unpin(view);
    }
    efs_kv_lsm_close(kv);
    rmtree(g_dir);
}

static void test_view_export_overlap(void)
{
    struct efs_kv_lsm_cfg cfg;
    struct efs_kv *kv, *dst;
    struct efs_kv_lsm_view *view = NULL;
    uint8_t key[EFS_KV_KEY_MAX];
    uint8_t *blob = NULL;
    char path[600];
    uint32_t klen = 0, blen = 0;
    FILE *f;
    long sz;

    rmtree(g_dir);
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_NOSYNC;
    cfg.memtable_max = 4u * 1024u * 1024u;
    cfg.l0_max = 1000;
    kv = efs_kv_lsm_open(g_dir, &cfg);
    CHECK(kv != NULL, "view-export open");
    if (!kv)
        return;
    CHECK(put_ino(kv, 1, 1, "old") == EFS_OK, "old");
    CHECK(put_ino(kv, 1, 11, "keep") == EFS_OK, "keep");
    CHECK(put_ino(kv, 1, 21, "gone") == EFS_OK, "gone");
    CHECK(put_ino(kv, 2, 2, "even") == EFS_OK, "even");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush old");
    CHECK(put_ino(kv, 1, 1, "new") == EFS_OK, "new");
    CHECK(efs_kv_key_inode(1, 21, key, &klen) == EFS_OK, "del key");
    CHECK(efs_kv_del(kv, key, klen) == EFS_OK, "del");
    CHECK(put_ino(kv, 1, 31, "only-new") == EFS_OK, "only-new");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush new");
    CHECK(efs_kv_lsm_view_pin(kv, &view) == EFS_OK && view, "pin");
    snprintf(path, sizeof(path), "%s/snap.bin", g_dir);
    if (view) {
        /* Fewer than 1024 input keys. The second poll is the last check
         * before fsync, after the nonempty image header was written. */
        unsigned polls = 1;
        char tmp[610];
        snprintf(tmp, sizeof(tmp), "%s.tmp", path);
        CHECK(efs_kv_lsm_view_export_until_stop(view, EFS_RAFT_GROUP_SHARD, path,
                                                stop_export, &polls) == EFS_ERR_BUSY &&
              polls == 3, "stop before image publication");
        CHECK(access(path, F_OK) == -1 && errno == ENOENT, "no incomplete image");
        CHECK(access(tmp, F_OK) == -1 && errno == ENOENT, "no incomplete temporary file");
        CHECK(efs_kv_lsm_view_export(view, EFS_RAFT_GROUP_SHARD, path) == EFS_OK,
              "view export");
        efs_kv_lsm_view_unpin(view);
    }
    f = fopen(path, "rb");
    CHECK(f != NULL, "snap open");
    if (f) {
        fseek(f, 0, SEEK_END);
        sz = ftell(f);
        fseek(f, 0, SEEK_SET);
        CHECK(sz > 4, "snap size");
        if (sz > 4) {
            blob = malloc((size_t)sz);
            CHECK(blob && fread(blob, 1, (size_t)sz, f) == (size_t)sz, "snap read");
            blen = (uint32_t)sz;
        }
        fclose(f);
    }
    dst = efs_kv_mem_create();
    CHECK(dst != NULL, "dst");
    if (dst && blob) {
        CHECK(efs_kv_group_import(dst, EFS_RAFT_GROUP_SHARD, blob, blen) == EFS_OK,
              "import view");
        CHECK(get_ino(dst, 1, 1, "new") == EFS_OK, "newest wins");
        CHECK(get_ino(dst, 1, 11, "keep") == EFS_OK, "older unique kept");
        CHECK(get_ino(dst, 1, 21, NULL) == EFS_ERR_NOT_FOUND, "tombstone dropped");
        CHECK(get_ino(dst, 1, 31, "only-new") == EFS_OK, "new unique kept");
        CHECK(get_ino(dst, 2, 2, NULL) == EFS_ERR_NOT_FOUND, "other group omitted");
        efs_kv_mem_free(dst);
    }
    free(blob);
    efs_kv_lsm_close(kv);
    rmtree(g_dir);
}

/* Deterministically pause a batch at the real durable-WAL/apply boundary.
 * A maintenance/background flush must preserve the appended tail. */
static void test_flush_with_unapplied_wal(void)
{
    pid_t pid; int status = 0;
    rmtree(g_dir);
    pid = fork();
    CHECK(pid >= 0, "fork WAL tail");
    if (pid < 0) return;
    if (pid == 0) {
        struct efs_kv *kv = open_store(EFS_KV_LSM_SYNC, 0);
        uint64_t seq = 0;
        struct efs_kv_item items[] = {
            { EFS_KV_PUT, (const uint8_t *)"same", 4,
              (const uint8_t *)"new", 3 },
            { EFS_KV_PUT, (const uint8_t *)"tail", 4,
              (const uint8_t *)"keep", 4 },
            { EFS_KV_DEL, (const uint8_t *)"deleted", 7, NULL, 0 }
        };
        if (!kv || put_s(kv,"same","old") || put_s(kv,"deleted","old")) _exit(1);
        struct kv_lsm *l = kv->ctx;
        if (kv_wal_append(l->wal,items,3,&seq) || seq != l->apply_next) _exit(2);
        if (efs_kv_lsm_flush(kv)) _exit(3);
        _exit(0); /* no destructor, exactly the crash window */
    }
    CHECK(waitpid(pid,&status,0)==pid && WIFEXITED(status) && WEXITSTATUS(status)==0,
          "durable append then crash after flush");
    struct efs_kv *kv = open_store(EFS_KV_LSM_SYNC,0);
    CHECK(kv != NULL,"reopen concurrent WAL tail");
    if (kv) {
        CHECK(get_is(kv,"same","new")==EFS_OK,"newer unapplied overwrite survives");
        CHECK(get_is(kv,"tail","keep")==EFS_OK,"unapplied insertion survives");
        CHECK(get_is(kv,"deleted","")==EFS_ERR_NOT_FOUND,"unapplied deletion survives");
        CHECK(put_s(kv,"after","progress")==EFS_OK,"apply ordering resumes after reopen");
        CHECK(efs_kv_lsm_flush(kv)==EFS_OK,"fully applied WAL can reset");
        efs_kv_lsm_close(kv);
    }
}

static int snapshot_is(struct efs_kv_lsm_snapshot *s, const char *key,
                         const char *value)
{
    uint8_t buf[256];
    uint32_t n=sizeof(buf);
    int rc=efs_kv_lsm_snapshot_get(s,(const uint8_t *)key,strlen(key),buf,&n);
    if (rc!=EFS_OK) return rc;
    return n==strlen(value) && !memcmp(buf,value,n) ? EFS_OK : EFS_ERR_PROTO;
}

struct snapshot_reader {
    struct efs_kv_lsm_snapshot *s;
    struct efs_kv *live;
    int bad;
};
static int snapshot_reenter(void *user, const uint8_t *key, uint32_t kl,
                            const uint8_t *value, uint32_t vl)
{
    struct snapshot_reader *r=user;
    (void)key;(void)kl;(void)value;(void)vl;
    /* Neither scan callbacks nor re-entrant reads may hold the live lock. */
    if (snapshot_is(r->s,"p/a","new") || put_s(r->live,"late","later"))
        r->bad++;
    return 0;
}
static void *snapshot_reader_thread(void *user)
{
    struct snapshot_reader *r=user;
    for (int i=0;i<100;i++) {
        struct acc a;
        memset(&a,0,sizeof(a));
        if (snapshot_is(r->s,"p/a","new") ||
            efs_kv_lsm_snapshot_scan(r->s,(const uint8_t *)"p/",2,NULL,0,acc_cb,&a) ||
            strcmp(a.buf,"p/a,p/c,")) r->bad++;
    }
    return NULL;
}
static void *snapshot_batch_writer(void *user)
{
    struct efs_kv *kv=user;
    for (int i=1;i<=100;i++) {
        char value[16];
        int n=snprintf(value,sizeof(value),"%d",i);
        struct efs_kv_item items[]={
            {EFS_KV_PUT,(const uint8_t *)"pair/a",6,(const uint8_t *)value,(uint32_t)n},
            {EFS_KV_PUT,(const uint8_t *)"pair/b",6,(const uint8_t *)value,(uint32_t)n}
        };
        if (efs_kv_batch(kv,items,2)) return (void *)1;
        usleep(1000);
    }
    return NULL;
}
static void test_snapshot_batch_cut(void)
{
    rmtree(g_dir);
    struct efs_kv *kv=open_store(EFS_KV_LSM_NOSYNC,0);
    CHECK(kv!=NULL,"open atomic snapshot test");
    if (!kv) return;
    CHECK(!put_s(kv,"pair/a","0") && !put_s(kv,"pair/b","0"),"initialize pair");
    pthread_t thread;
    int made=pthread_create(&thread,NULL,snapshot_batch_writer,kv)==0;
    CHECK(made,"start snapshot batch writer");
    for (int i=0;i<100 && made;i++) {
        struct efs_kv_lsm_snapshot *s=NULL;
        CHECK(!efs_kv_lsm_snapshot_pin(kv,1<<20,&s),"pin while batches apply");
        if (!s) break;
        uint8_t a[16],b[16];uint32_t an=sizeof(a),bn=sizeof(b);
        CHECK(!efs_kv_lsm_snapshot_get(s,(const uint8_t *)"pair/a",6,a,&an) &&
              !efs_kv_lsm_snapshot_get(s,(const uint8_t *)"pair/b",6,b,&bn) &&
              an==bn && !memcmp(a,b,an),"snapshot never observes half a KV batch");
        efs_kv_lsm_snapshot_release(s);
        usleep(1000);
    }
    if (made) {
        void *result=NULL;
        CHECK(!pthread_join(thread,&result) && !result,"join snapshot batch writer");
    }
    efs_kv_lsm_close(kv);
}

static void test_snapshot_scan_bounds(void)
{
    rmtree(g_dir);struct efs_kv *kv=open_store(EFS_KV_LSM_NOSYNC,0);
    CHECK(kv!=NULL,"open bounded scan source");if(!kv)return;
    CHECK(!put_s(kv,"p/a","value") && !efs_kv_lsm_flush(kv) && !efs_kv_lsm_compact(kv) && !efs_kv_lsm_quiesce(kv),"persist bounded source");
    struct kv_lsm *live=kv->ctx,mock={0};
    /* A live engine contains pthread locks: copying it can strand a copied
     * view_rw in the compactor's locked state. Build only the synthetic
     * snapshot input and give it independent synchronization objects. */
    struct kv_seg *seg=live->n_l0?live->l0[0].seg:live->l1[0].seg;
    pthread_mutex_init(&mock.mu,NULL);pthread_rwlock_init(&mock.view_rw,NULL);
    mock.l0=calloc(KV_LSM_SNAPSHOT_SCAN_SEGS+1,sizeof(*mock.l0));mock.n_l1=0;mock.l1=NULL;
    CHECK(mock.l0!=NULL,"allocate white-box fan-in boundary");
    if(mock.l0){
        for(unsigned i=0;i<KV_LSM_SNAPSHOT_SCAN_SEGS+1;i++)mock.l0[i].seg=seg;
        struct efs_kv input={kv->ops,&mock};struct efs_kv_lsm_snapshot *source=NULL;struct acc a={0};
        mock.n_l0=KV_LSM_SNAPSHOT_SCAN_SEGS;
        CHECK(!efs_kv_lsm_snapshot_pin(&input,1<<20,&source),"pin exact fan-in boundary");
        if(source){CHECK(!efs_kv_lsm_snapshot_scan(source,(const uint8_t *)"p/",2,NULL,0,acc_cb,&a),"exact fan-in admits source");efs_kv_lsm_snapshot_release(source);source=NULL;}
        mock.n_l0=KV_LSM_SNAPSHOT_SCAN_SEGS+1;
        CHECK(!efs_kv_lsm_snapshot_pin(&input,1<<20,&source),"pin above scan fan-in");
        if(source){
            memset(&a,0,sizeof(a));
            CHECK(efs_kv_lsm_snapshot_scan(source,(const uint8_t *)"p/",2,NULL,0,acc_cb,&a)==EFS_ERR_BUSY && !a.n,"over fan-in refuses before output");
            CHECK(!efs_kv_lsm_snapshot_scan(source,(const uint8_t *)"z/",2,NULL,0,acc_cb,&a) && !a.n,"irrelevant sources do not consume scan fan-in");
            efs_kv_lsm_snapshot_release(source);
        }
        free(mock.l0);
    }
    pthread_rwlock_destroy(&mock.view_rw);pthread_mutex_destroy(&mock.mu);
    uint32_t size=KV_LSM_SNAPSHOT_BLOCK_MAX+1;uint8_t *large=malloc(size),*got=malloc(size);
    CHECK(large && got,"allocate oversized-block test input");
    if(large && got){
        memset(large,0x5a,size);
        CHECK(!efs_kv_put(kv,(const uint8_t *)"large",5,large,size) && !efs_kv_lsm_flush(kv),"persist large authoritative value");
        struct efs_kv_lsm_snapshot *source=NULL;struct acc a={0};
        CHECK(!efs_kv_lsm_snapshot_pin(kv,1<<20,&source),"pin large-block source");
        if(source){CHECK(efs_kv_lsm_snapshot_scan(source,(const uint8_t *)"large",5,NULL,0,acc_cb,&a)==EFS_ERR_BUSY && !a.n,"oversized private block refuses before output");
            CHECK(!efs_kv_lsm_snapshot_scan(source,(const uint8_t *)"largf",5,NULL,0,acc_cb,&a) && !a.n,"cached tail excludes irrelevant oversized block without reading it");
            efs_kv_lsm_snapshot_release(source);}
        uint32_t capacity=size;
        CHECK(!efs_kv_get(kv,(const uint8_t *)"large",5,got,&capacity) && capacity==size && !memcmp(got,large,size),"private scan refusal leaves authoritative reads valid");
    }
    free(large);free(got);efs_kv_lsm_close(kv);
}

static void test_full_snapshot(void)
{
    struct efs_kv_lsm_snapshot *s=NULL,*failed=NULL;
    struct efs_kv *kv;
    struct acc a;
    uint8_t buf[4];
    uint32_t n=1;
    rmtree(g_dir);
    kv=open_store(EFS_KV_LSM_NOSYNC,0);
    CHECK(kv!=NULL,"open full snapshot");
    if (!kv) return;
    CHECK(put_s(kv,"p/a","old")==EFS_OK,"base a");
    CHECK(put_s(kv,"p/b","base")==EFS_OK,"base b");
    CHECK(put_s(kv,"p/c","old")==EFS_OK,"base c");
    CHECK(efs_kv_lsm_flush(kv)==EFS_OK,"base flush");
    CHECK(efs_kv_lsm_compact(kv)==EFS_OK,"base compact");
    CHECK(put_s(kv,"p/a","new")==EFS_OK,"unflushed override");
    CHECK(efs_kv_del(kv,(const uint8_t *)"p/b",3)==EFS_OK,"unflushed delete");
    CHECK(put_s(kv,"p/c","")==EFS_OK,"unflushed empty value");
    CHECK(efs_kv_lsm_snapshot_pin(kv,1,&failed)==EFS_ERR_BUSY && !failed,
          "snapshot budget is explicit");
    struct kv_lsm *budget_store=kv->ctx;
    struct kv_lsm overflow_store={0};
    /* Never expose deliberately invalid counts to the live compactor. */
    pthread_mutex_init(&overflow_store.mu,NULL);pthread_rwlock_init(&overflow_store.view_rw,NULL);
    overflow_store.n_l0=UINT32_MAX;overflow_store.n_l1=1;
    struct efs_kv overflow_kv={kv->ops,&overflow_store};
    CHECK(efs_kv_lsm_snapshot_pin(&overflow_kv,UINT64_MAX,&failed)==EFS_ERR_BUSY && !failed,
          "overflowed segment count refuses before touching segment pointers");
    pthread_rwlock_destroy(&overflow_store.view_rw);pthread_mutex_destroy(&overflow_store.mu);
    CHECK(efs_kv_lsm_snapshot_pin(kv,1<<20,&s)==EFS_OK,"pin unflushed state");
    if (!s) { efs_kv_lsm_close(kv);return; }
    uint64_t snapshot_bytes=efs_kv_lsm_snapshot_bytes(s);
    CHECK(snapshot_bytes<=1<<20 && snapshot_bytes>budget_store->mt.bytes,
          "reported source bytes include copied values, object and segment lists");
    CHECK(efs_kv_lsm_snapshot_pin(kv,snapshot_bytes-1,&failed)==EFS_ERR_BUSY && !failed,
          "one byte below retained source requirement refuses");
    CHECK(!efs_kv_lsm_snapshot_pin(kv,snapshot_bytes,&failed),"exact source budget succeeds");
    if(failed){CHECK(efs_kv_lsm_snapshot_bytes(failed)==snapshot_bytes,"exact charged snapshot size");efs_kv_lsm_snapshot_release(failed);failed=NULL;}
    CHECK(snapshot_is(s,"p/a","new")==EFS_OK,"snapshot includes memtable override");
    CHECK(snapshot_is(s,"p/b","")==EFS_ERR_NOT_FOUND,"snapshot applies tombstone");
    CHECK(snapshot_is(s,"p/c","")==EFS_OK,"snapshot preserves empty value");
    CHECK(snapshot_is(s,"p","")==EFS_ERR_NOT_FOUND,"prefix is not exact key");
    CHECK(efs_kv_lsm_snapshot_get(s,(const uint8_t *)"p/a",3,buf,&n)==EFS_ERR_INVAL && n==3,
          "snapshot get reports required size");
    CHECK(put_s(kv,"p/a","later")==EFS_OK,"live overwrite");
    CHECK(put_s(kv,"p/b","restored")==EFS_OK,"live recreation");
    CHECK(efs_kv_del(kv,(const uint8_t *)"p/c",3)==EFS_OK,"live delete");
    CHECK(efs_kv_lsm_flush(kv)==EFS_OK,"live flush");
    CHECK(efs_kv_lsm_compact(kv)==EFS_OK,"live compact");
    memset(&a,0,sizeof(a));
    CHECK(efs_kv_lsm_snapshot_scan(s,(const uint8_t *)"p/",2,(const uint8_t *)"p/b",3,acc_cb,&a)==EFS_OK,
          "snapshot paged seek");
    CHECK(!strcmp(a.buf,"p/c,"),"snapshot pagination preserves deletion");
    struct snapshot_reader re={s,kv,0};
    CHECK(efs_kv_lsm_snapshot_scan(s,(const uint8_t *)"p/",2,NULL,0,snapshot_reenter,&re)==EFS_OK && !re.bad,
          "snapshot callback may read itself and write live KV");
    pthread_t threads[4];
    struct snapshot_reader readers[4];
    int made=0;
    for (int i=0;i<4;i++) {
        readers[i]=(struct snapshot_reader){s,kv,0};
        if (pthread_create(&threads[i],NULL,snapshot_reader_thread,&readers[i])) break;
        made++;
    }
    CHECK(made==4,"start concurrent snapshot readers");
    for (int i=0;i<made;i++) {
        CHECK(!pthread_join(threads[i],NULL) && !readers[i].bad,"concurrent snapshot reader stable");
    }
    CHECK(snapshot_is(s,"late","")==EFS_ERR_NOT_FOUND,"snapshot excludes callback mutations");
    efs_kv_lsm_snapshot_release(s);
    /* An IO-poisoned engine must not present partially applied state. */
    struct kv_lsm *l=kv->ctx;
    pthread_mutex_lock(&l->mu);l->io_failed=1;pthread_mutex_unlock(&l->mu);
    CHECK(efs_kv_lsm_snapshot_pin(kv,1<<20,&failed)==EFS_ERR_IO && !failed,"poisoned snapshot refused");
    pthread_mutex_lock(&l->mu);l->io_failed=0;pthread_mutex_unlock(&l->mu);
    efs_kv_lsm_close(kv);
}

static int durable_hints(struct efs_kv *kv,uint64_t id[2],uint64_t revisions[4096])
{
    struct efs_kv_lsm_snapshot *s=NULL;int rc=efs_kv_lsm_snapshot_pin(kv,1<<20,&s);
    if(!rc)rc=efs_kv_lsm_snapshot_query_revisions(s,id,revisions);
    efs_kv_lsm_snapshot_release(s);return rc;
}
static void test_durable_query_hints(void)
{
    rmtree(g_dir);struct efs_kv *kv=open_store(EFS_KV_LSM_SYNC,0);
    CHECK(kv,"durable hints open");if(!kv)return;
    uint8_t key[]={0,17,EFS_KV_KIND_INODE,1};uint64_t id[2],saved[2],r[4096];
    CHECK(!durable_hints(kv,saved,r) && !r[17],"new durable lineage");
    CHECK(!efs_kv_put(kv,key,sizeof(key),(const uint8_t *)"a",1),"first durable metadata");
    CHECK(!efs_kv_lsm_flush(kv) && !efs_kv_lsm_quiesce(kv),"flush durable hints with source");
    CHECK(!durable_hints(kv,id,r) && r[17]==1,"flushed counter");
    efs_kv_lsm_query_tracking(kv,0);
    CHECK(!efs_kv_put(kv,key,sizeof(key),(const uint8_t *)"b",1),"disabled metadata writes remain tracked durably");
    CHECK(!durable_hints(kv,id,r) && r[17]==2,"disabled counter advances");
    efs_kv_lsm_close(kv);kv=open_store(EFS_KV_LSM_SYNC,0);CHECK(kv,"WAL tail reopen");if(!kv)return;
    CHECK(!durable_hints(kv,id,r) && !memcmp(id,saved,sizeof(id)) && r[17]==2,"same lineage recovers flushed plus WAL counters");
    CHECK(!efs_kv_lsm_flush(kv) && !efs_kv_lsm_quiesce(kv),"persist recovered counters");
    efs_kv_lsm_close(kv);kv=open_store(EFS_KV_LSM_SYNC,0);CHECK(kv,"flushed reopen");if(!kv)return;
    CHECK(!durable_hints(kv,id,r) && !memcmp(id,saved,sizeof(id)) && r[17]==2,"flushed counters do not reset or double");
    char blocked[sizeof(g_dir)+40];snprintf(blocked,sizeof(blocked),"%s/QUERY-REVISIONS.new",g_dir);
    CHECK(!mkdir(blocked,0700),"block optional checkpoint write");
    CHECK(!efs_kv_put(kv,key,sizeof(key),(const uint8_t *)"c",1) && !efs_kv_lsm_flush(kv) && !efs_kv_lsm_quiesce(kv),"derived checkpoint failure cannot fail durable authority writes");
    efs_kv_lsm_close(kv);kv=open_store(EFS_KV_LSM_SYNC,0);CHECK(kv,"stale sidecar reopen");if(!kv)return;
    CHECK(!durable_hints(kv,id,r) && memcmp(id,saved,sizeof(id)),"manifest mismatch refuses stale lineage");
    CHECK(!rmdir(blocked),"remove checkpoint fault");
    efs_kv_lsm_close(kv);
    char path[sizeof(g_dir)+40];snprintf(path,sizeof(path),"%s/QUERY-REVISIONS",g_dir);
    int fd=open(path,O_RDWR);CHECK(fd>=0,"open sidecar for corruption");if(fd>=0){uint8_t bad=0;CHECK(pwrite(fd,&bad,1,0)==1,"corrupt sidecar magic");close(fd);}
    kv=open_store(EFS_KV_LSM_SYNC,0);CHECK(kv,"corrupt derived hints do not poison authority");if(!kv)return;
    CHECK(!durable_hints(kv,id,r) && memcmp(id,saved,sizeof(id)),"corrupt hints create different lineage");
    uint8_t value[2];uint32_t length=sizeof(value);
    CHECK(!efs_kv_get(kv,key,sizeof(key),value,&length) && length==1 && value[0]=='c',"authority survives hint corruption");
    memcpy(saved,id,sizeof(id));efs_kv_lsm_close(kv);
    CHECK(!unlink(path),"remove derived sidecar");kv=open_store(EFS_KV_LSM_SYNC,0);CHECK(kv,"missing derived hints reopen");
    if(kv){CHECK(!durable_hints(kv,id,r) && memcmp(id,saved,sizeof(id)),"missing sidecar forces a fresh lineage");efs_kv_lsm_close(kv);}
}

/* Dead-inode cleanup: its INODE/LANE/APPEND_CUR deletes advance the query
 * revision (exact shard reuse) but not the refresh-trigger revision. */
static void test_cleanup_scope_hints(void)
{
    rmtree(g_dir);
    struct efs_kv *kv=open_store(EFS_KV_LSM_NOSYNC,0);
    CHECK(kv!=NULL,"open cleanup hints");
    if (!kv) return;
    uint8_t inode[]={0,5,EFS_KV_KIND_INODE,1},lane[]={0,6,EFS_KV_KIND_LANE,1},
            cur[]={0,7,EFS_KV_KIND_APPEND_CUR,1},dent[]={0,8,EFS_KV_KIND_DENTRY,1};
    const uint8_t *keys[]={inode,lane,cur,dent};
    for(unsigned i=0;i<4;i++)CHECK(!efs_kv_put(kv,keys[i],4,(const uint8_t *)"v",1),"cleanup fixture put");
    uint64_t m0[4096],m1[4096],q0[4096],q1[4096],id[2];
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m0,4096) && !durable_hints(kv,id,q0),"cleanup baseline");
    efs_kv_lsm_cleanup_scope(1);efs_kv_lsm_cleanup_scope(1);
    struct efs_kv_item dels[]={{EFS_KV_DEL,inode,4,NULL,0},{EFS_KV_DEL,lane,4,NULL,0},{EFS_KV_DEL,cur,4,NULL,0}};
    CHECK(!efs_kv_batch(kv,dels,3),"cleanup deletes");
    efs_kv_lsm_cleanup_scope(0);
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m1,4096) && !durable_hints(kv,id,q1),"cleanup revisions");
    CHECK(!memcmp(m0,m1,sizeof(m0)),"cleanup deletes do not schedule a refresh");
    CHECK(q1[5]==q0[5]+1 && q1[6]==q0[6]+1 && q1[7]==q0[7]+1,"cleanup deletes still invalidate shard reuse");
    CHECK(efs_kv_lsm_cleanup_deferred(kv)==3,"deferred cleanup counted");
    /* Still inside the outer scope: names and puts are never deferred. */
    CHECK(!efs_kv_del(kv,dent,4),"dentry delete in scope");
    CHECK(!efs_kv_put(kv,inode,4,(const uint8_t *)"w",1),"inode put in scope");
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m1,4096) && m1[8]==m0[8]+1 && m1[5]==m0[5]+1,
          "name deletes and puts schedule a refresh inside the scope");
    efs_kv_lsm_cleanup_scope(0);efs_kv_lsm_cleanup_scope(0);
    CHECK(!efs_kv_del(kv,inode,4),"inode delete outside scope");
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m0,4096) && m0[5]==m1[5]+1,"ordinary deletes schedule a refresh");
    CHECK(efs_kv_lsm_cleanup_deferred(kv)==3,"only scoped deletes deferred");
    struct efs_kv *mem=efs_kv_mem_create();
    CHECK(mem && efs_kv_lsm_cleanup_deferred(mem)==0,"non-LSM store reports none");
    if(mem)efs_kv_mem_free(mem);
    efs_kv_lsm_close(kv);
}

/* Raft apply stages writes and commits them at apply_end, after the cleanup
 * scope closed: the mark must travel with the staged key. */
static void test_cleanup_scope_apply(void)
{
    rmtree(g_dir);
    struct efs_kv *kv=open_store(EFS_KV_LSM_NOSYNC,0);
    CHECK(kv!=NULL,"open cleanup apply");
    if (!kv) return;
    uint8_t inode[]={0,9,EFS_KV_KIND_INODE,1},lane[]={0,10,EFS_KV_KIND_LANE,1},
            cur[]={0,11,EFS_KV_KIND_APPEND_CUR,1},lane2[]={0,12,EFS_KV_KIND_LANE,1};
    const uint8_t *keys[]={inode,lane,cur,lane2};
    for(unsigned i=0;i<4;i++)CHECK(!efs_kv_put(kv,keys[i],4,(const uint8_t *)"v",1),"apply cleanup fixture");
    struct efs_kv_item cursor={EFS_KV_PUT,(const uint8_t *)"cursor",6,(const uint8_t *)"1",1};
    uint64_t m0[4096],m1[4096],q0[4096],q1[4096],id[2];
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m0,4096) && !durable_hints(kv,id,q0),"apply cleanup baseline");
    uint64_t deferred=efs_kv_lsm_cleanup_deferred(kv);
    /* Entry 1: lane and cursor deleted in the scope; commit after it closed. */
    CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin cleanup entry");
    efs_kv_lsm_cleanup_scope(1);
    struct efs_kv_item dels[]={{EFS_KV_DEL,lane,4,NULL,0},{EFS_KV_DEL,cur,4,NULL,0}};
    CHECK(!efs_kv_batch(kv,dels,2),"stage cleanup deletes");
    efs_kv_lsm_cleanup_scope(0);
    CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_OK,"commit cleanup entry");
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m1,4096) && !durable_hints(kv,id,q1),"apply cleanup after");
    CHECK(!memcmp(m0,m1,sizeof(m0)),"committed cleanup schedules no refresh");
    CHECK(q1[10]==q0[10]+1 && q1[11]==q0[11]+1,"committed cleanup invalidates shard reuse");
    CHECK(efs_kv_lsm_cleanup_deferred(kv)==deferred+2,"committed cleanup counted");
    /* Entry 2: a later ordinary write of the same key in the entry wins. */
    CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin overridden entry");
    efs_kv_lsm_cleanup_scope(1);
    CHECK(!efs_kv_del(kv,inode,4),"stage cleanup inode delete");
    efs_kv_lsm_cleanup_scope(0);
    CHECK(!efs_kv_put(kv,inode,4,(const uint8_t *)"w",1),"stage ordinary inode put");
    CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_OK,"commit overridden entry");
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m1,4096) && m1[9]==m0[9]+1,"last ordinary write schedules a refresh");
    /* Same for a later ordinary delete of a key first deleted as cleanup. */
    CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin delete-override entry");
    efs_kv_lsm_cleanup_scope(1);CHECK(!efs_kv_del(kv,lane2,4),"stage cleanup lane delete");efs_kv_lsm_cleanup_scope(0);
    {struct efs_kv_item again={EFS_KV_DEL,lane2,4,NULL,0};
     CHECK(!efs_kv_batch(kv,&again,1),"stage ordinary lane delete");}
    CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_OK,"commit delete-override entry");
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m0,4096) && m0[12]==m1[12]+1,"last ordinary delete schedules a refresh");
    memcpy(m1,m0,sizeof(m1));
    /* Entry 3: aborted entry leaves no mark behind for the next one. */
    CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin aborted entry");
    efs_kv_lsm_cleanup_scope(1);CHECK(!efs_kv_del(kv,inode,4),"stage aborted cleanup");efs_kv_lsm_cleanup_scope(0);
    CHECK(efs_kv_lsm_apply_end(kv,NULL)==EFS_OK,"abort entry");
    CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin after abort");
    CHECK(!efs_kv_del(kv,inode,4),"ordinary delete after abort");
    CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_OK,"commit after abort");
    CHECK(!efs_kv_lsm_metadata_revisions(kv,m0,4096) && m0[9]==m1[9]+1,"no stale mark after an aborted entry");
    efs_kv_lsm_close(kv);
}

static void test_metadata_dirty_hints(void)
{
    rmtree(g_dir);
    struct efs_kv *kv=open_store(EFS_KV_LSM_NOSYNC,0);
    CHECK(kv!=NULL,"open dirty hints");
    if (!kv) return;
    uint64_t before[4096],after[4096],pinned[4096];
    uint8_t inode[]={0,3,EFS_KV_KIND_INODE,1};
    uint8_t dent[]={0,3,EFS_KV_KIND_DENTRY,2};
    uint8_t intent[]={0,4,EFS_KV_KIND_INTENT,3};
    uint8_t chunk[]={0,3,EFS_KV_KIND_CHUNK,4};
    struct efs_kv_item items[]={
        {EFS_KV_PUT,inode,sizeof(inode),(const uint8_t *)"i",1},
        {EFS_KV_PUT,dent,sizeof(dent),(const uint8_t *)"d",1},
        {EFS_KV_PUT,intent,sizeof(intent),(const uint8_t *)"t",1},
        {EFS_KV_PUT,chunk,sizeof(chunk),(const uint8_t *)"c",1}
    };
    CHECK(!efs_kv_lsm_metadata_revisions(kv,before,4096),"initial hints");
    CHECK(!before[3] && !before[4],"hints start cold");
    CHECK(!efs_kv_batch(kv,items,4),"dirty metadata and chunk batch");
    struct efs_kv_lsm_snapshot *s=NULL;
    CHECK(!efs_kv_lsm_snapshot_pin(kv,1<<20,&s),"pin dirty source");
    if (!s) { efs_kv_lsm_close(kv);return; }
    CHECK(!efs_kv_lsm_snapshot_revisions(s,pinned,4096) && pinned[3]==2 && pinned[4]==1,
          "snapshot revisions include inode/dentry/intent, exclude payload maps");
    CHECK(!efs_kv_del(kv,dent,sizeof(dent)),"dirty delete");
    CHECK(!efs_kv_lsm_metadata_revisions(kv,after,4096) && after[3]==3 && after[4]==1,
          "delete advances only its shard");
    CHECK(!efs_kv_lsm_snapshot_revisions(s,before,4096) && !memcmp(before,pinned,sizeof(before)),
          "snapshot revision does not advance with live changes");
    struct kv_lsm *l=kv->ctx;
    pthread_mutex_lock(&l->mu);l->fail_next_batch=1;pthread_mutex_unlock(&l->mu);
    CHECK(efs_kv_batch(kv,items,4)==EFS_ERR_IO,"failed batch");
    CHECK(!efs_kv_lsm_metadata_revisions(kv,before,4096) && !memcmp(before,after,sizeof(before)),
          "rejected batch cannot advance dirty hints");
    pthread_mutex_lock(&l->mu);l->metadata_revision[3]=UINT64_MAX-1;pthread_mutex_unlock(&l->mu);
    CHECK(!efs_kv_put(kv,inode,sizeof(inode),(const uint8_t *)"i",1),"write exhausting revision");
    CHECK(efs_kv_lsm_metadata_revisions(kv,before,4096)==EFS_ERR_OVERFLOW,"live saturated hints refuse comparisons");
    CHECK(!efs_kv_put(kv,inode,sizeof(inode),(const uint8_t *)"i",1),"write after hint saturation");
    CHECK(efs_kv_lsm_metadata_revisions(kv,before,4096)==EFS_ERR_OVERFLOW,"dirty hints never wrap to zero");
    struct efs_kv_lsm_snapshot *saturated=NULL;
    CHECK(!efs_kv_lsm_snapshot_pin(kv,1<<20,&saturated),"saturated hint does not poison authoritative reads");
    if(saturated){
        CHECK(efs_kv_lsm_snapshot_revisions(saturated,before,4096)==EFS_ERR_OVERFLOW,"snapshot saturated hints refuse comparisons");
        efs_kv_lsm_snapshot_release(saturated);
    }
    CHECK(!efs_kv_lsm_snapshot_revisions(s,before,4096) && !memcmp(before,pinned,sizeof(before)),"retained finite snapshot remains valid after live saturation");
    efs_kv_lsm_snapshot_release(s);
    efs_kv_lsm_close(kv);
    kv=open_store(EFS_KV_LSM_NOSYNC,0);
    CHECK(kv!=NULL,"reopen dirty hints");
    if (kv) {
        CHECK(!efs_kv_lsm_metadata_revisions(kv,before,4096) && !before[3] && !before[4],
              "hints reset on reopen and require initial index rebuild");
        CHECK(get_is(kv,(const char *)"absent","")==EFS_ERR_NOT_FOUND,"reopened reads work");
        efs_kv_lsm_close(kv);
    }
}


/* Recovery relies on a cursor sharing the exact atomic WAL record, not a
 * later file sync. Test staged reads/scans, exclusion, abort and real exits. */
struct apply_peer {struct efs_kv *kv;int saw_old,entered,done;};
static void *apply_peer(void *p)
{
 struct apply_peer *a=p;
 a->saw_old=get_is(a->kv,"a","old")==EFS_OK;
 __atomic_store_n(&a->entered,1,__ATOMIC_RELEASE);
 CHECK(put_s(a->kv,"peer","after")==EFS_OK,"writer proceeds after atomic scope");
 __atomic_store_n(&a->done,1,__ATOMIC_RELEASE);
 return NULL;
}
static unsigned decode_notices;
static void decode_notice(void *ctx, const uint8_t *key, uint32_t len)
{
    CHECK(ctx == &decode_notices && len == 3 && !memcmp(key, "key", 3),
          "stored refusal preserves callback context and key");
    decode_notices++;
}

static void test_decode_owner(void)
{
    rmtree(g_dir);
    struct efs_kv *kv = open_store(EFS_KV_LSM_SYNC, 0);
    CHECK(kv != NULL, "open decode owner store");
    if (!kv) return;
    const uint8_t *key = (const uint8_t *)"key";
    CHECK(efs_kv_decode_result(kv, key, 3, EFS_ERR_PROTO) == EFS_ERR_PROTO,
          "unowned LSM preserves protocol error");
    decode_notices = 0;
    efs_kv_lsm_set_decode_error(kv, decode_notice, &decode_notices);
    CHECK(efs_kv_decode_result(kv, key, 3, EFS_OK) == EFS_OK &&
          efs_kv_decode_result(kv, key, 3, EFS_ERR_IO) == EFS_ERR_IO && !decode_notices,
          "valid reads and IO errors do not notify");
    CHECK(efs_kv_decode_result(kv, key, 3, EFS_ERR_PROTO) == EFS_ERR_NOT_PRIMARY &&
          decode_notices == 1, "serve refusal redirects");
    CHECK(efs_kv_lsm_apply_begin(kv) == EFS_OK, "begin damaged apply");
    CHECK(put_s(kv, "staged", "discard") == EFS_OK, "stage before damaged read");
    CHECK(efs_kv_decode_result(kv, key, 3, EFS_ERR_PROTO) == EFS_ERR_UNSUPPORTED &&
          decode_notices == 2, "apply refusal remains fatal");
    struct efs_kv_item cursor = {EFS_KV_PUT, (const uint8_t *)"cursor", 6,
                                (const uint8_t *)"1", 1};
    CHECK(efs_kv_lsm_apply_end(kv, &cursor) == EFS_ERR_UNSUPPORTED,
          "masked decoder result cannot commit effects or cursor; writer released");
    uint8_t val[16]; uint32_t len = sizeof(val);
    CHECK(efs_kv_get(kv, (const uint8_t *)"staged", 6, val, &len) == EFS_ERR_NOT_FOUND,
          "rejected apply exposes no staged value");
    len = sizeof(val);
    CHECK(efs_kv_get(kv, (const uint8_t *)"cursor", 6, val, &len) == EFS_ERR_NOT_FOUND,
          "damaged entry cannot advance cursor");
    CHECK(efs_kv_lsm_apply_begin(kv) == EFS_OK, "begin explicit abort");
    CHECK(efs_kv_decode_result(kv, key, 3, EFS_ERR_PROTO) == EFS_ERR_UNSUPPORTED,
          "second apply refusal fatal");
    CHECK(efs_kv_lsm_apply_end(kv, NULL) == EFS_ERR_UNSUPPORTED,
          "explicit abort retains fatal verdict and unlocks");
    CHECK(put_s(kv, "after", "ok") == EFS_OK, "writer progresses after abort");
    efs_kv_lsm_close(kv);
    rmtree(g_dir);
}

/* A joined reader runs while the owner is parked inside its scope. This
 * proves gets AND scans need neither the writer lock nor the private overlay;
 * no sleep or scheduling guess stands in for an observation. */
struct scope_observer {
    struct efs_kv *kv;
    const char *value, *keys, *cursor;
    int inside, bad;
};
static void *scope_observe(void *arg)
{
    struct scope_observer *o = arg;
    struct acc scan = {0};
    o->bad = get_is(o->kv, "a", o->value) != EFS_OK ||
        get_is(o->kv, "cursor", o->cursor) != EFS_OK ||
        efs_kv_scan(o->kv, acc_cb, &scan) != EFS_OK ||
        strcmp(scan.buf, o->keys);
    if (o->inside) {
        struct kv_lsm *l = o->kv->ctx;
        int rc = pthread_rwlock_tryrdlock(&l->writers);
        if (!rc) pthread_rwlock_unlock(&l->writers);
        o->bad |= rc != EBUSY;
    } else {
        o->bad |= put_s(o->kv, "peer", "progress") != EFS_OK;
    }
    return NULL;
}
static void scope_observe_join(struct scope_observer *o)
{
    pthread_t thread;
    int rc = pthread_create(&thread, NULL, scope_observe, o);
    CHECK(!rc, "start scope observer");
    if (rc) return;
    CHECK(!pthread_join(thread, NULL), "join scope observer");
    CHECK(!o->bad, "cross-thread row/scan/cursor visibility and writer ownership");
}
static void test_apply_scope_visibility(void)
{
    for (int finish = 0; finish < 4; finish++) {
        rmtree(g_dir);
        struct efs_kv *kv = open_store(EFS_KV_LSM_SYNC, 0);
        CHECK(kv != NULL, "open visibility store");
        if (!kv) return;
        CHECK(!put_s(kv, "a", "old") && !put_s(kv, "b", "kept") &&
              !put_s(kv, "cursor", "0"), "visibility baseline");
        CHECK(!efs_kv_lsm_sync_hold(kv), "hold sync separately from visibility");
        CHECK(!efs_kv_lsm_apply_begin(kv), "begin visibility scope");
        CHECK(!put_s(kv, "a", "new") && !put_s(kv, "c", "added") &&
              !efs_kv_del(kv, (const uint8_t *)"b", 1), "stage mixed changes");
        CHECK(!get_is(kv, "a", "new"), "owner reads staged overwrite");
        struct scope_observer o = {kv, "old", "a,b,cursor,", "0", 1, 0};
        scope_observe_join(&o);
        struct efs_kv_item cursor = {EFS_KV_PUT, (const uint8_t *)"cursor", 6,
                                    (const uint8_t *)"1", 1};
        int expected = EFS_OK;
        if (finish == 1) {
            struct efs_kv_item invalid = {EFS_KV_PUT, NULL, 1, NULL, 0};
            CHECK(efs_kv_batch(kv, &invalid, 1) == EFS_ERR_INVAL, "poison staged scope");
            expected = EFS_ERR_INVAL;
        } else if (finish == 2) {
            ((struct kv_lsm *)kv->ctx)->fail_next_batch = 1;
            expected = EFS_ERR_IO;
        }
        CHECK(efs_kv_lsm_apply_end(kv, finish ? &cursor : NULL) == expected,
              "finish retains exact abort/poison/commit-failure verdict");
        o = (struct scope_observer){kv, finish == 3 ? "new" : "old",
            finish == 3 ? "a,c,cursor," : "a,b,cursor,", finish == 3 ? "1" : "0", 0, 0};
        scope_observe_join(&o);
        CHECK(!efs_kv_lsm_sync_release(kv), "separate durable barrier");
        efs_kv_lsm_close(kv);
    }
    rmtree(g_dir);
}

/* Real metadata retirement operations lower their hints after staging.
 * A final commit failure must not leave zero hiding the retained row. */
struct counter_observer {
    struct efs_kv *kv;
    const uint8_t *key;
    uint32_t klen, anchor;
    int degraded, present, bad;
    int64_t expected;
};
static void *counter_observe(void *arg)
{
    struct counter_observer *o = arg;
    uint8_t val[EFS_META_GC_VAL + EFS_META_DEGRADED_VAL];
    uint32_t len = sizeof(val);
    int rc = efs_kv_get(o->kv,o->key,o->klen,val,&len);
    int64_t count = o->degraded ? efs_meta_degraded_count_peek(o->anchor) : efs_meta_gc_pending_peek(o->anchor);
    o->bad = rc != (o->present ? EFS_OK : EFS_ERR_NOT_FOUND) || count != o->expected;
    return NULL;
}
static void counter_observe_join(struct counter_observer *o)
{
    pthread_t thread;
    int rc = pthread_create(&thread,NULL,counter_observe,o);
    CHECK(!rc,"start counter observer");
    if (rc) return;
    CHECK(!pthread_join(thread,NULL) && !o->bad,"another thread sees committed row and independent hint");
}
static void test_apply_counter_abort(void)
{
    for (int degraded = 0; degraded < 2; degraded++) {
        for (int finish = 0; finish < 3; finish++) {
            rmtree(g_dir);
            struct efs_kv *kv = open_store(EFS_KV_LSM_SYNC, 0);
            CHECK(kv != NULL, "open counter abort store");
            if (!kv) return;
            struct efs_meta_degraded d = {.ino = EFS_ROOT_INO, .inode_gen = 1,
                .object_gen = 42, .missing_mask = 1, .nodes = {1, 2, 3}};
            uint32_t anchor = efs_kv_anchor_shard(efs_kv_lane_shard(d.ino, 0));
            uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_GC_VAL + EFS_META_DEGRADED_VAL];
            uint32_t kl = 0, vl = degraded ? EFS_META_DEGRADED_VAL : EFS_META_GC_VAL;
            if (degraded) {
                CHECK(!efs_kv_key_degraded(anchor,d.ino,42,0,0,key,&kl), "mark key");
                efs_meta_pack_degraded(val, &d);
            } else {
                CHECK(!efs_kv_key_gc(anchor,d.ino,42,0,0,key,&kl), "GC key");
                efs_meta_pack_gc(val,d.nodes,3,d.checksums);
            }
            CHECK(!efs_kv_put(kv,key,kl,val,vl), "seed real retirement row");
            efs_meta_gc_pending_invalidate(anchor);
            efs_meta_gc_pending_begin(anchor);efs_meta_gc_pending_derived(anchor,1);
            efs_meta_degraded_count_invalidate(anchor);
            efs_meta_degraded_count_begin(anchor);efs_meta_degraded_count_derived(anchor,1);
            CHECK(!efs_kv_lsm_apply_begin(kv), "begin retirement");
            efs_meta_gc_pending_apply_start();
            if (degraded) {
                int outcome = 0;
                CHECK(!efs_meta_apply_degraded_clear(kv,&d,0,&outcome), "stage real degraded clear");
            } else {
                struct efs_gc_ack_item ack = {.ino=d.ino,.gen=42,.frag=2};
                CHECK(!efs_meta_apply_gc_ack(kv,&ack,1), "stage real final GC acknowledgement");
            }
            int64_t count = degraded ? efs_meta_degraded_count_peek(anchor) : efs_meta_gc_pending_peek(anchor);
            CHECK(count == 0, "retirement hint precedes final scope commit");
            struct counter_observer observer = {kv,key,kl,anchor,degraded,1,0,0};
            counter_observe_join(&observer);
            struct efs_kv_item cursor = {EFS_KV_PUT,(const uint8_t *)"cursor",6,(const uint8_t *)"1",1};
            if (finish == 1) ((struct kv_lsm *)kv->ctx)->fail_next_batch = 1;
            int rc = efs_kv_lsm_apply_end(kv, finish ? &cursor : NULL);
            CHECK(rc == (finish == 1 ? EFS_ERR_IO : EFS_OK), "retirement finish verdict");
            if (finish != 2) efs_meta_gc_pending_apply_abort(); /* host owns this hook */
            count = degraded ? efs_meta_degraded_count_peek(anchor) : efs_meta_gc_pending_peek(anchor);
            CHECK(count == (finish == 2 ? 0 : -1), "abort forgets hints; commit retains retirement");
            observer.present = finish != 2;observer.expected = finish == 2 ? 0 : -1;
            counter_observe_join(&observer);
            vl = sizeof(val);
            CHECK(efs_kv_get(kv,key,kl,val,&vl) == (finish == 2 ? EFS_ERR_NOT_FOUND : EFS_OK), "row agrees with scope outcome");
            CHECK(get_is(kv,"cursor","1") == (finish == 2 ? EFS_OK : EFS_ERR_NOT_FOUND), "cursor agrees with scope outcome");
            efs_kv_lsm_close(kv);
        }
    }
    rmtree(g_dir);
}

struct counter_derive_race {
    struct efs_kv *kv;
    uint32_t anchor;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int scanned, finish, bad;
};
static int count_rows(void *arg,const uint8_t *k,uint32_t kl,const uint8_t *v,uint32_t vl)
{ (void)k;(void)kl;(void)v;(void)vl;(*(uint64_t *)arg)++;return 0; }
static void *counter_derive_worker(void *arg)
{
    struct counter_derive_race *r = arg;
    uint64_t gc = 0, dg = 0;
    uint8_t prefix[3] = {0, (uint8_t)r->anchor, EFS_KV_KIND_GC};
    efs_meta_gc_pending_begin(r->anchor);
    efs_meta_degraded_count_begin(r->anchor);
    r->bad = efs_kv_scan_prefix(r->kv,prefix,3,count_rows,&gc) != EFS_OK;
    prefix[2] = EFS_KV_KIND_DEGRADED;
    r->bad |= efs_kv_scan_prefix(r->kv,prefix,3,count_rows,&dg) != EFS_OK;
    pthread_mutex_lock(&r->mu);
    r->scanned = 1;pthread_cond_broadcast(&r->cv);
    while (!r->finish) pthread_cond_wait(&r->cv,&r->mu);
    pthread_mutex_unlock(&r->mu);
    efs_meta_gc_pending_derived(r->anchor,gc);
    efs_meta_degraded_count_derived(r->anchor,dg);
    return NULL;
}
static void test_apply_counter_derive_abort(void)
{
    rmtree(g_dir);
    struct efs_kv *kv = open_store(EFS_KV_LSM_SYNC,0);
    CHECK(kv != NULL,"open derive race");if (!kv) return;
    struct counter_derive_race r = {.kv=kv,.anchor=1,
        .mu=PTHREAD_MUTEX_INITIALIZER,.cv=PTHREAD_COND_INITIALIZER};
    efs_meta_gc_pending_invalidate(1);efs_meta_degraded_count_invalidate(1);
    efs_meta_gc_pending_apply_start();
    pthread_t thread;
    int made = pthread_create(&thread,NULL,counter_derive_worker,&r);
    CHECK(!made,"start committed-table derive");
    if (made) {efs_kv_lsm_close(kv);return;}
    pthread_mutex_lock(&r.mu);
    while (!r.scanned) pthread_cond_wait(&r.cv,&r.mu);
    pthread_mutex_unlock(&r.mu);
    /* A committed insert after the scan relies on its positive note. Abort
     * resets that note too: an old scan must not then reinstall zero. */
    uint8_t key[] = {0,1,EFS_KV_KIND_GC,1};
    CHECK(!efs_kv_lsm_apply_begin(kv),"begin successful insert");
    efs_meta_gc_pending_apply_start();
    CHECK(!efs_kv_put(kv,key,sizeof(key),(const uint8_t *)"x",1),"stage insert");
    efs_meta_gc_pending_note(1,1);
    struct efs_kv_item cursor={EFS_KV_PUT,(const uint8_t *)"cursor",6,(const uint8_t *)"1",1};
    CHECK(!efs_kv_lsm_apply_end(kv,&cursor),"commit before scan installs result");
    CHECK(!efs_kv_lsm_apply_begin(kv),"begin later aborted scope");
    efs_meta_gc_pending_apply_start();
    CHECK(!efs_kv_lsm_apply_end(kv,NULL),"abort later scope");
    efs_meta_gc_pending_apply_abort();
    pthread_mutex_lock(&r.mu);r.finish=1;pthread_cond_broadcast(&r.cv);pthread_mutex_unlock(&r.mu);
    CHECK(!pthread_join(thread,NULL) && !r.bad,"join stale derive");
    CHECK(efs_meta_gc_pending_peek(1)==-1 && efs_meta_degraded_count_peek(1)==-1,"old scan cannot reinstall known counters");
    uint8_t prefix[]={0,1,EFS_KV_KIND_GC};uint64_t n=0;
    efs_meta_gc_pending_begin(1);
    CHECK(!efs_kv_scan_prefix(kv,prefix,3,count_rows,&n) && n==1,"fresh scan sees committed insert");
    efs_meta_gc_pending_derived(1,n);
    CHECK(efs_meta_gc_pending_peek(1)==1,"fresh derive restores exact hint");
    efs_meta_degraded_count_begin(1);efs_meta_degraded_count_derived(1,0);
    CHECK(efs_meta_degraded_count_peek(1)==0,"fresh empty derive completes");
    pthread_cond_destroy(&r.cv);pthread_mutex_destroy(&r.mu);
    efs_kv_lsm_close(kv);rmtree(g_dir);
}

static void test_apply_scope(void)
{
 rmtree(g_dir);
 struct efs_kv *kv=open_store(EFS_KV_LSM_SYNC,0);
 CHECK(kv!=NULL,"open apply-scope store");if(!kv)return;
 CHECK(put_s(kv,"a","old")==EFS_OK && put_s(kv,"b","deleted")==EFS_OK,"scope baseline");
 CHECK(efs_kv_lsm_flush(kv)==EFS_OK,"scope reads cross disk and overlay");
 struct efs_kv_item cursor={EFS_KV_PUT,(const uint8_t *)"cursor",6,(const uint8_t *)"1",1};
 CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin bounded scope");
 CHECK(efs_kv_lsm_apply_begin(kv)==EFS_ERR_BUSY,"nested scope refused");
 CHECK(put_s(kv,"a","new")==EFS_OK && put_s(kv,"c","added")==EFS_OK,"stage overwrites/inserts");
 CHECK(efs_kv_del(kv,(const uint8_t *)"b",1)==EFS_OK,"stage deletion");
 CHECK(get_is(kv,"a","new")==EFS_OK && get_is(kv,"b","")==EFS_ERR_NOT_FOUND,"own staged view");
 struct acc scan={0};CHECK(efs_kv_scan(kv,acc_cb,&scan)==EFS_OK,"overlay scan");
 CHECK(!strcmp(scan.buf,"a,c,"),"scan deduplicates and hides tombstones");
 memset(&scan,0,sizeof(scan));
 CHECK(efs_kv_scan_from(kv,NULL,0,(const uint8_t *)"b",1,acc_cb,&scan)==EFS_OK && !strcmp(scan.buf,"c,"),"staged range scan seeks all sources");
 struct apply_peer peer={.kv=kv};pthread_t t;
 CHECK(!pthread_create(&t,NULL,apply_peer,&peer),"start excluded writer");
 while(!__atomic_load_n(&peer.entered,__ATOMIC_ACQUIRE))usleep(1000);
 CHECK(peer.saw_old && !__atomic_load_n(&peer.done,__ATOMIC_ACQUIRE),"other reader sees old state; writer excluded");
 CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_OK,"effects/cursor atomically committed");
 pthread_join(t,NULL);
 CHECK(get_is(kv,"cursor","1")==EFS_OK && get_is(kv,"a","new")==EFS_OK,"committed view");
 /* A staged DEL with garbage val/vlen (scan-callback items) must stage
  * and commit, not poison the scope with INVAL (LANE_FENCE wedge). */
 CHECK(put_s(kv,"g","gone")==EFS_OK,"garbage-del baseline");
 CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin garbage-del scope");
 {
  struct efs_kv_item del={EFS_KV_DEL,(const uint8_t *)"g",1,(const uint8_t *)0xdeadbeef,0xffffffffu};
  CHECK(efs_kv_batch(kv,&del,1)==EFS_OK,"staged del ignores val/vlen");
 }
 CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_OK,"garbage-vlen del commits");
 CHECK(get_is(kv,"g","")==EFS_ERR_NOT_FOUND,"staged garbage-vlen del applied");
 CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK && put_s(kv,"a","abort")==EFS_OK,"stage aborted change");
 CHECK(efs_kv_lsm_apply_end(kv,NULL)==EFS_OK && get_is(kv,"a","new")==EFS_OK,"abort exposes no changes");
 CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK && put_s(kv,"a","failed")==EFS_OK,"stage rejected commit");
 ((struct kv_lsm *)kv->ctx)->fail_next_batch=1;
 cursor.val=(const uint8_t *)"2";
 CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_ERR_IO,"commit failure audible");
 CHECK(get_is(kv,"cursor","1")==EFS_OK && get_is(kv,"a","new")==EFS_OK,"failed commit preserves cursor and effects");
 CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin bounded key refusal");
 for(unsigned i=0;i<EFS_KV_APPLY_KEYS;i++) {
  char key[32];snprintf(key,sizeof(key),"bound-%08u",i);
  CHECK(put_s(kv,key,"x")==EFS_OK,"key within stage bound");
 }
 CHECK(put_s(kv,"over-bound","x")==EFS_ERR_TXN_FULL,"key bound refuses excess as never appliable");
 CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_ERR_TXN_FULL,"overflow cannot commit a partial entry/cursor");
 CHECK(get_is(kv,"bound-00000000","")==EFS_ERR_NOT_FOUND && get_is(kv,"cursor","1")==EFS_OK,"overflow leaves authoritative state unchanged");
 CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"begin bounded byte refusal");
 uint8_t *large=calloc(1,16u<<20);CHECK(large!=NULL,"allocate one shared limit probe");
 if(large) {
  for(unsigned i=0;i<4;i++) {
   char key[16];snprintf(key,sizeof(key),"large-%u",i);
   int rc=efs_kv_put(kv,(uint8_t *)key,strlen(key),large,16u<<20);
   CHECK(rc==(i<3?EFS_OK:EFS_ERR_TXN_FULL),"payload bound includes metadata overhead");
  }
  free(large);
  CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_ERR_TXN_FULL,"byte overflow aborts whole entry");
 } else CHECK(efs_kv_lsm_apply_end(kv,NULL)==EFS_OK,"abort unavailable limit probe");
 CHECK(get_is(kv,"large-0","")==EFS_ERR_NOT_FOUND,"oversized entry leaves no bytes");
 efs_kv_lsm_close(kv);
 for(int commit=0;commit<=1;commit++) {
  pid_t child=fork();CHECK(child>=0,"fork actual scope crash");
  if(!child) {
   struct efs_kv *c=open_store(EFS_KV_LSM_SYNC,0);
   if(!c || efs_kv_lsm_apply_begin(c)!=EFS_OK || put_s(c,"a","crash")!=EFS_OK)_exit(2);
   if(commit && efs_kv_lsm_apply_end(c,&cursor)!=EFS_OK)_exit(3);
   _exit(0); /* no close/flush/destructor can complete an uncommitted scope */
  }
  int status=0;waitpid(child,&status,0);CHECK(WIFEXITED(status)&&!WEXITSTATUS(status),"scope child succeeded");
  kv=open_store(EFS_KV_LSM_SYNC,0);CHECK(kv!=NULL,"cold scope reopen");
  CHECK(get_is(kv,"a",commit?"crash":"new")==EFS_OK,"cold effects exactly match commit");
  CHECK(get_is(kv,"cursor",commit?"2":"1")==EFS_OK,"cold cursor exactly matches effects");
  efs_kv_lsm_close(kv);
 }
 /* A torn final WAL record must expose neither its effects nor cursor. */
 kv=open_store(EFS_KV_LSM_SYNC,0);
 CHECK(put_s(kv,"a","base")==EFS_OK && put_s(kv,"cursor","3")==EFS_OK,"torn record baseline");
 efs_kv_lsm_close(kv);
 pid_t child=fork();CHECK(child>=0,"fork torn atomic record");
 if(!child) {
  struct efs_kv *c=open_store(EFS_KV_LSM_SYNC,0);
  cursor.val=(const uint8_t *)"4";
  if(!c || efs_kv_lsm_apply_begin(c)!=EFS_OK || put_s(c,"a","torn")!=EFS_OK ||
     efs_kv_lsm_apply_end(c,&cursor)!=EFS_OK)_exit(4);
  _exit(0);
 }
 int status=0;waitpid(child,&status,0);CHECK(WIFEXITED(status)&&!WEXITSTATUS(status),"torn record child committed");
 char wal[1024];
 current_wal(wal,sizeof(wal));
 /* Linux reserves a zero-filled tail; tear the logical record, not allocation. */
 uint64_t end=wal_records_end(wal);
 CHECK(end>28 && !truncate(wal,(off_t)end-1),"tear final actual record before reserved tail");
 kv=open_store(EFS_KV_LSM_SYNC,0);
 CHECK(kv && get_is(kv,"a","base")==EFS_OK && get_is(kv,"cursor","3")==EFS_OK,"torn atomic record exposes neither effects nor frontier");
 if(kv)efs_kv_lsm_close(kv);
 rmtree(g_dir);
}

struct work_oracle { unsigned seen;uint8_t skip[4];uint32_t skip_len; };
static int work_oracle_cb(void *u,const uint8_t *k,uint32_t n,const uint8_t *v,uint32_t vn)
{
    struct work_oracle *o=u;
    if(n==o->skip_len && !memcmp(k,o->skip,n))return 0;
    CHECK(n==4 && vn==1 && v[0]==42,"bounded scan valid surviving row");
    o->seen++;return 0;
}
static int work_refuse_cb(void *u,const uint8_t *k,uint32_t n,const uint8_t *v,uint32_t vn)
{ (void)u;(void)k;(void)n;(void)v;(void)vn;return 2; }
struct yielding_writer { struct efs_kv *kv; int start, done, observed; unsigned seen; };
static void *yielding_writer_run(void *arg)
{
    struct yielding_writer *w=arg;
    while(!__atomic_load_n(&w->start,__ATOMIC_ACQUIRE))usleep(100);
    uint8_t key=0x70,value=1;
    int rc=efs_kv_put(w->kv,&key,1,&value,1);
    __atomic_store_n(&w->done,rc? -1:1,__ATOMIC_RELEASE);
    return NULL;
}
static int yielding_writer_cb(void *arg,const uint8_t *k,uint32_t n,const uint8_t *v,uint32_t vn)
{
    (void)k;(void)n;(void)v;(void)vn;
    struct yielding_writer *w=arg;
    __atomic_store_n(&w->start,1,__ATOMIC_RELEASE);
    if(__atomic_load_n(&w->done,__ATOMIC_ACQUIRE)==1)w->observed=1;
    w->seen++;
    return 0;
}
static void test_tombstone_work_pages(void)
{
    rmtree(g_dir);
    struct efs_kv_lsm_cfg cfg={.sync_mode=EFS_KV_LSM_NOSYNC,.memtable_max=16*1024*1024,.l0_max=64};
    struct efs_kv *kv=efs_kv_lsm_open(g_dir,&cfg);CHECK(kv,"open work-page store");if(!kv)return;
    uint8_t key[4]={0x31,0,0,0},value=42;
    for(unsigned i=0;i<10000;i++) {key[2]=i>>8;key[3]=i;CHECK(!efs_kv_put(kv,key,4,&value,1),"seed work row");}
    CHECK(!efs_kv_lsm_flush(kv),"flush original rows");
    for(unsigned i=0;i<10000;i++)if(i%1000) {key[2]=i>>8;key[3]=i;CHECK(!efs_kv_del(kv,key,4),"seed hidden tombstone");}
    CHECK(!efs_kv_lsm_flush(kv),"flush deleted winners");
    efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(g_dir,&cfg);CHECK(kv,"reopen work-page store");if(!kv)return;
    struct work_oracle o={0};uint8_t resume[EFS_KV_KEY_MAX],cursor[4];uint32_t clen=0,len;
    unsigned pages=0;int rc;
    do {
        memcpy(o.skip,cursor,clen);o.skip_len=clen;
        efs_kv_lsm_scan_stats(NULL,1);
        rc=efs_kv_lsm_scan_work(kv,key,1,clen?cursor:NULL,clen,17,work_oracle_cb,&o,resume,&len);
        struct efs_kv_scan_stats st;efs_kv_lsm_scan_stats(&st,0);
        CHECK(rc>=0 && st.keys<=17,"hidden tombstones obey key budget");
        if(rc>0) {CHECK(len==4,"tombstone-only page advances cursor");if(len!=4)break;
            CHECK(!clen || memcmp(resume,cursor,4)>0,"cursor strictly advances");memcpy(cursor,resume,4);clen=4;}
        pages++;CHECK(pages<700,"bounded scan eventually exhausts");
    } while(rc>0 && pages<700);
    CHECK(rc==0 && o.seen==10 && pages>500,"all survivors once across tombstone pages");
    rc=efs_kv_lsm_scan_work(kv,key,1,NULL,0,17,work_refuse_cb,NULL,resume,&len);
    CHECK(rc==2 && len==0,"callback refusal is not a work continuation");
    memset(&o,0,sizeof(o));
    rc=efs_kv_lsm_scan_yield(kv,key,1,17,work_oracle_cb,&o);
    CHECK(rc==0 && o.seen==10,"yielding scan visits survivors exactly once across tombstone pages");
    rc=efs_kv_lsm_scan_yield(kv,key,1,17,work_refuse_cb,NULL);
    CHECK(rc==2,"yielding scan preserves callback refusal");
    struct yielding_writer writer={.kv=kv};pthread_t thread;
    int started=pthread_create(&thread,NULL,yielding_writer_run,&writer);
    CHECK(!started,"start competing KV writer");
    if(!started) {
        rc=efs_kv_lsm_scan_yield(kv,key,1,17,yielding_writer_cb,&writer);
        __atomic_store_n(&writer.start,1,__ATOMIC_RELEASE);
        pthread_join(thread,NULL);
        CHECK(rc==0 && writer.seen==10 && writer.observed && writer.done==1,
              "writer progresses between pages before maintenance scan ends");
    }
    efs_kv_lsm_close(kv);rmtree(g_dir);
}

/* Case filter: with no argument every case runs; otherwise a case runs when
 * some argument is a substring of its name.  --list prints the case names and
 * exits 0; an argument that matches no case exits 2, so a misspelling is not
 * a silent pass. */
static int g_argc, g_list;
static char **g_argv;
static char *g_used;

static void run_init(int argc, char **argv)
{
    g_argc = argc;
    g_argv = argv;
    g_list = argc == 2 && !strcmp(argv[1], "--list");
    g_used = calloc((size_t)argc, 1);
    if (!g_used)
        abort();
}

static int run_case(const char *name)
{
    int hit = g_argc == 1;

    if (g_list) {
        puts(name);
        return 0;
    }
    for (int i = 1; i < g_argc; i++)
        if (strstr(name, g_argv[i]))
            hit = g_used[i] = 1;
    return hit;
}
#define RUN(fn) do { if (run_case(#fn)) fn(); } while (0)

static int run_unmatched(void)
{
    int bad = 0;

    for (int i = 1; i < g_argc && !g_list; i++)
        if (!g_used[i]) {
            fprintf(stderr, "%s: no case matches '%s' (see --list)\n", g_argv[0], g_argv[i]);
            bad = 1;
        }
    return bad;
}

int main(int argc, char **argv)
{
    run_init(argc, argv);
    efs_test_own(efs_test_path(g_dir,sizeof(g_dir),"efs-kvlsm-%d",(int)getpid()));
    rmtree(g_dir);
    RUN(test_tombstone_work_pages);
    if (getenv("EFS_TEST_KV_WORK_ONLY")) goto report;
    if (getenv("EFS_TEST_KV_APPLY_ONLY")) {test_apply_scope();goto report;}
    if (getenv("EFS_TEST_KV_SNAPSHOT_ONLY")) {
        test_snapshot_scan_bounds();
        test_full_snapshot();
        test_snapshot_batch_cut();
        test_metadata_dirty_hints();
        test_cleanup_scope_hints();
        test_cleanup_scope_apply();
        test_durable_query_hints();
        goto report;
    }

    RUN(test_decode_owner);
    RUN(test_apply_scope);
    RUN(test_apply_scope_visibility);
    RUN(test_apply_counter_abort);
    RUN(test_apply_counter_derive_abort);
    rmtree(g_dir);
    RUN(test_semantics);
    RUN(test_reopen_wal);
    RUN(test_flush_and_levels);
    RUN(test_scan_across_levels);
    RUN(test_scan_leading_runs);
    RUN(test_scan_from);
    RUN(test_torn_tail);
    RUN(test_crash_durability);
    RUN(test_bulk_auto_compact);
    RUN(test_kv_group_snap);
    RUN(test_compact_full_l0);
    RUN(test_l1_grows);
    RUN(test_flush_nowait);
    RUN(test_scan_many_sources);
    RUN(test_pinned_view);
    RUN(test_peek_beside_reader);
    RUN(test_peeks_during_flush);
    RUN(test_peeks_during_compaction);
    RUN(test_snapshot_scan_bounds);
    RUN(test_full_snapshot);
    RUN(test_snapshot_batch_cut);
    RUN(test_metadata_dirty_hints);
    RUN(test_cleanup_scope_hints);
    RUN(test_cleanup_scope_apply);
    RUN(test_durable_query_hints);
    RUN(test_compact_lost_unlink);
    RUN(test_sync_hold);
    RUN(test_partitioned_flush);
    RUN(test_view_export_overlap);
    RUN(test_view_export_stop);
    RUN(test_view_export_past_u32);
    RUN(test_flush_with_unapplied_wal);

report:
    rmtree(g_dir);
    if (g_list)
        return 0;
    if (run_unmatched())
        return 2;
    if (failures) {
        fprintf(stderr, "test_kv_lsm: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_kv_lsm: OK\n");
    return 0;
}
