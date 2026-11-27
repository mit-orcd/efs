/* K175: GETATTR asks for a reduction's decision only after the reduce scan has
 * released the KV view (apply needs that view, and the ask may wait for apply),
 * and its answer stays right when apply moves the lane or the inode during the
 * ask. Real LSM store, no daemon; fault build for the view accessor. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/meta_apply.h"
#include "efs/txn.h"
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "test_tmpdir.h"

static int failures;
static const char *current;

#define CHECK(cond, msg)                                                          \
    do {                                                                          \
        if (!(cond)) {                                                            \
            fprintf(stderr, "FAIL %s:%d [%s]: %s\n", __FILE__, __LINE__, current, \
                    msg);                                                         \
            failures++;                                                           \
        }                                                                         \
    } while (0)

/* What the coordinator does besides answering, once the view is released. */
enum act {
    ANSWER, RESOLVE, UTIMENS, PREPARE_B, RECLAIM_COMMIT, RECLAIM_ABORT, RECLAIMED,
    DECIDE_AT_RECHECK, CHURN
};

static struct efs_kv *kv;
static struct {
    efs_ino_t ino;
    uint32_t shard, klen;
    uint8_t key[EFS_KV_KEY_MAX]; /* lane 0 of ino */
} file;
static struct {
    enum act act;
    uint32_t calls, held, churned;
} ask;

static struct efs_txid tid(uint32_t n)
{
    struct efs_txid t = {{0}};

    t.bytes[0] = (uint8_t)(n >> 8);
    t.bytes[1] = (uint8_t)n;
    t.bytes[2] = (uint8_t)file.ino;
    return t;
}

static struct efs_txn_parts parts(uint32_t n)
{
    struct efs_txn_parts p;

    memset(&p, 0, sizeof(p));
    p.n = (uint8_t)n;
    for (uint32_t i = 0; i < n; i++)
        p.shard[i] = (file.shard + i) & EFS_KV_SHARD_MASK;
    return p;
}

static void prepare(uint32_t n, uint64_t mtime, uint32_t nparts)
{
    struct efs_txid t = tid(n);
    struct efs_txn_parts p = parts(nparts);
    struct efs_txn_reduce r = {.max_mtime = mtime, .max_ctime = mtime + 1};

    CHECK(efs_txn_prepare_reduce(kv, &t, &p, file.key, file.klen, &r) == EFS_OK, "prepare");
}

static void commit(uint32_t n, uint32_t nparts)
{
    struct efs_txid t = tid(n);
    struct efs_txn_parts p = parts(nparts);

    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, EFS_TXN_COMMIT) == EFS_OK,
          "decide");
}

static void resolve(uint32_t n)
{
    struct efs_txid t = tid(n);

    CHECK(efs_txn_resolve(kv, &t, file.shard, EFS_TXN_COMMIT) == EFS_OK, "resolve");
}

static void new_file(const char *name, efs_ino_t ino, enum act act)
{
    struct efs_meta_row row = {.ino = ino, .generation = 1, .mode = S_IFREG | 0644,
                               .nlink = 1, .parent = EFS_ROOT_INO, .base_mtime = 10,
                               .base_ctime = 10, .active_lanes = 1};
    uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_INO_BYTES];
    uint32_t kl = 0;

    current = name;
    memset(&ask, 0, sizeof(ask));
    ask.act = act;
    file.ino = ino;
    file.shard = efs_kv_lane_shard(ino, 0);
    CHECK(efs_kv_key_lane(file.shard, ino, 1, 0, file.key, &file.klen) == EFS_OK, "lane key");
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(ino), ino, key, &kl) == EFS_OK, "inode key");
    CHECK(efs_meta_pack_inode(&row, val, sizeof(val)) == EFS_OK, "inode value");
    CHECK(efs_kv_put(kv, key, kl, val, sizeof(val)) == EFS_OK, "inode put");
}

static int coord(void *user, const struct efs_txid *t, uint32_t shard, int *dec)
{
    uint32_t call = ++ask.calls;

    (void)user;
    if (efs_kv_lsm_thread_holds_view()) {
        /* The defect. A write here would abort the process, so only count it. */
        ask.held++;
    } else if (ask.act == RESOLVE && call == 1) {
        resolve(1); /* apply folds the record into the lane and deletes it */
    } else if (ask.act == UTIMENS && call == 1) {
        struct efs_meta_utimens u = {.mask = EFS_META_SET_MTIME, .mtime = 100,
                                     .mtime_gen = 1};

        CHECK(efs_meta_apply_utimens(kv, file.ino, 20, &u) == EFS_OK, "utimens");
    } else if (ask.act == PREPARE_B && call == 1) {
        prepare(2, 900, 2);
        commit(2, 2);
    } else if (ask.act == RECLAIM_COMMIT && call == 2) {
        resolve(2); /* the second record: resolved and reclaimed while the first was asked */
        return EFS_ERR_STALE;
    } else if (ask.act == RECLAIM_ABORT && call == 1) {
        struct efs_txid a = tid(1);

        CHECK(efs_txn_resolve(kv, &a, file.shard, EFS_TXN_ABORT) == EFS_OK, "resolve abort");
        return EFS_ERR_STALE;
    } else if (ask.act == DECIDE_AT_RECHECK && call == 3) {
        commit(1, 2);
    } else if (ask.act == CHURN) {
        uint32_t n = 100 + ++ask.churned; /* the lane moves during every ask */

        prepare(n, 20, 2);
        commit(n, 2);
        resolve(n);
    }
    if (ask.act == RECLAIMED)
        return EFS_ERR_STALE;
    return efs_txn_decision_get(kv, shard, t, dec);
}

static int stat_file(struct efs_meta_stat *st)
{
    int rc;

    ask.calls = ask.held = 0;
    memset(st, 0, sizeof(*st));
    rc = efs_meta_apply_getattr(kv, file.ino, coord, NULL, st);
    CHECK(ask.held == 0, "coordinator asked while the thread held the KV view");
    return rc;
}

int main(void)
{
    char dir[EFS_TEST_PATH];
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC};
    struct efs_meta_stat st;
    uint64_t gave_up;
    uint32_t record, fit;

    efs_test_path(dir, sizeof(dir), "efs-reduce-scan-XXXXXX");
    if (!efs_test_mkdtemp(dir) || !(kv = efs_kv_lsm_open(dir, &cfg))) {
        fprintf(stderr, "FAIL no store\n");
        return 1;
    }

    new_file("committed", 5001, ANSWER);
    prepare(1, 500, 2);
    commit(1, 2);
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 500 && st.ctime == 501 && st.attempts == 1,
          "a committed reduction counts");
    CHECK(ask.calls == 1, "one ask per record");

    new_file("resolve during the ask", 5002, RESOLVE);
    prepare(1, 500, 2);
    commit(1, 2);
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 500 && st.ctime == 501, "folded time kept");
    CHECK(st.attempts == 2, "the lane's seq moved: collected again");

    new_file("utimens during the ask", 5003, UTIMENS);
    prepare(7, 300, 2); /* an earlier write, so the lane record exists */
    commit(7, 2);
    resolve(7);
    prepare(1, 500, 2);
    commit(1, 2);
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 100, "the old mtime stays dead");
    CHECK(st.attempts == 2, "the inode's mtime_gen moved: collected again");

    /* Accepted (design page): a reduction concurrent with the read may be
     * absent from it although a later-decided one is in it; the next read has it. */
    new_file("B prepared and committed during the ask", 5004, PREPARE_B);
    prepare(1, 500, 2);
    commit(1, 2);
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 500 && st.attempts == 1, "this read");
    ask.act = ANSWER;
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 900 && st.ctime == 901, "the next read");

    new_file("committed record reclaimed during the asks", 5005, RECLAIM_COMMIT);
    prepare(1, 500, 2);
    commit(1, 2);
    prepare(2, 600, 2);
    commit(2, 2);
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 600 && st.attempts == 2, "collected again");

    new_file("aborted record reclaimed during the ask", 5010, RECLAIM_ABORT);
    prepare(1, 500, 2);
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 10, "the aborted time is absent");
    CHECK(st.attempts == 2, "no seq moved: the reclaim itself forces the retry");

    new_file("reclaimed on every collect", 5011, RECLAIMED);
    prepare(1, 500, 2);
    commit(1, 2);
    gave_up = efs_meta_stat_exhausted();
    CHECK(stat_file(&st) == EFS_ERR_BUSY && ask.calls == EFS_META_STAT_TRIES,
          "BUSY after the bounded retries, never the old value");
    CHECK(efs_meta_stat_exhausted() == gave_up + 1, "exhaustion counted");

    new_file("undecided, then decided", 5006, DECIDE_AT_RECHECK);
    prepare(1, 500, 2);
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 500, "the recheck saw the decision");
    CHECK(st.attempts == 2 && ask.calls == 4, "asked twice, rechecked, collected again");

    new_file("lane moves during every ask", 5007, CHURN);
    prepare(1, 500, 2);
    commit(1, 2);
    gave_up = efs_meta_stat_exhausted();
    CHECK(stat_file(&st) == EFS_ERR_BUSY && ask.calls == EFS_META_STAT_TRIES,
          "bounded retries");
    CHECK(efs_meta_stat_exhausted() == gave_up + 1, "exhaustion counted");

    new_file("more records than the first buffer", 5008, ANSWER);
    for (uint32_t i = 0; i < 64; i++) {
        prepare(i + 1, 1000 + (i * 37) % 64, 2); /* maximum not last */
        commit(i + 1, 2);
    }
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 1063 && st.ctime == 1064 && ask.calls == 64,
          "all 64 folded");

    new_file("byte bound", 5009, ANSWER);
    record = 16u + 1u + 4u * EFS_TXN_MAX_PART + EFS_TXN_REDUCE_WIRE;
    fit = EFS_TXN_RED_COLLECT_MAX / record;
    for (uint32_t i = 0; i < fit; i++) {
        prepare(i + 1, 1000 + i, EFS_TXN_MAX_PART);
        commit(i + 1, EFS_TXN_MAX_PART);
    }
    CHECK(stat_file(&st) == EFS_OK && st.mtime == 1000 + fit - 1 && ask.calls == fit,
          "as many as fit");
    prepare(fit + 1, 5000, EFS_TXN_MAX_PART);
    commit(fit + 1, EFS_TXN_MAX_PART);
    CHECK(stat_file(&st) == EFS_ERR_BUSY && ask.calls == 0, "one more: BUSY, no partial fold");

    efs_kv_lsm_close(kv);
    if (failures) {
        fprintf(stderr, "test_reduce_scan_unlocked: %d failures\n", failures);
        return 1;
    }
    printf("test_reduce_scan_unlocked: OK\n");
    return 0;
}
