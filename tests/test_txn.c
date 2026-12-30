/* Isolated transaction SM. No sockets, no Raft. */
#include "efs/txn.h"
#include "efs/session.h"
#include "efs/kv.h"
#include "efs/kv_snap.h"
#include "efs/kv_lsm.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/raft.h"
#include "efs/common.h"
#include <stdio.h>
#include <sys/stat.h>
#include <string.h>
#include <stdlib.h>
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

static void tid(struct efs_txid *t, uint8_t n)
{
    memset(t, 0, sizeof(*t));
    t->bytes[0] = n;
}

static struct efs_txn_parts two(uint32_t a, uint32_t b)
{
    struct efs_txn_parts p;

    memset(&p, 0, sizeof(p));
    if (a == b) {
        p.n = 1;
        p.shard[0] = a;
        return p;
    }
    p.n = 2;
    p.shard[0] = a < b ? a : b;
    p.shard[1] = a < b ? b : a;
    return p;
}

struct kvs {
    struct efs_kv *kv;
    int fail;
};

static int coord_ok(void *user, const struct efs_txid *t, uint32_t shard,
                    int *dec)
{
    struct kvs *k = user;

    if (k->fail)
        return k->fail == 2 ? EFS_ERR_BUSY : k->fail == 3 ? EFS_ERR_NOT_PRIMARY : EFS_ERR_IO;
    return efs_txn_decision_get(k->kv, shard, t, dec);
}

/* K218: the pending row of an op-id window (key kind 65, the window key): [txid:16][seq:8][ack:8] per record. */
#define PENDING_KIND 65
#define PEND_ENTRY 32u
static uint32_t pending_key(uint8_t *out, const uint8_t *window, uint32_t wl)
{
    memcpy(out, window, wl);
    out[2] = PENDING_KIND;
    return wl;
}

/* Every pending receipt record on an op-id window has its one entry (its txid, sequence and acknowledgement) and
 * every entry its record. Returns the number of pairs, or -1. */
struct pairs { struct efs_kv *kv; int records, entries, bad; };
static int pairs_cb(void *user, const uint8_t *key, uint32_t kl, const uint8_t *val, uint32_t vl)
{
    struct pairs *s = user;
    uint8_t window[EFS_KV_KEY_MAX], row[EFS_KV_KEY_MAX], got[(EFS_OPID_BITMAP_BITS + 1) * PEND_ENTRY];
    uint32_t wl = 0, rl, gn = sizeof(got), at;

    if (kl > 2 && key[2] == PENDING_KIND) {
        s->entries += (int)(vl / PEND_ENTRY);
        s->bad += !vl || vl % PEND_ENTRY;
    }
    if (kl < 19 || key[2] != EFS_KV_KIND_REDUCE || efs_kv_key_unwrap(key, kl - 16, window, &wl) != EFS_OK ||
        window[2] != EFS_KV_KIND_OPID)
        return 0;
    s->records++;
    rl = pending_key(row, window, wl);
    if (efs_kv_get(s->kv, row, rl, got, &gn) != EFS_OK) {
        s->bad++;
        return 0;
    }
    const uint8_t *receipt = val + vl - EFS_TXN_REDUCE_OPID_WIRE;
    for (at = 0; at + PEND_ENTRY <= gn; at += PEND_ENTRY)
        if (!memcmp(got + at, key + kl - 16, 16))
            break;
    s->bad += at + PEND_ENTRY > gn || memcmp(got + at + 16, receipt, 8) || memcmp(got + at + 24, receipt + 28, 8);
    return 0;
}
static int pending_pairs(struct efs_kv *kv)
{
    struct pairs s = {.kv = kv};
    if (efs_kv_scan(kv, pairs_cb, &s) != EFS_OK || s.bad || s.records != s.entries)
        return -1;
    return s.records;
}

/* The directory entry, inode length and full target share one decision,
 * including the interval before materialization and the abort path. */
static void test_symlink_create_decision(void)
{
    for(int commit=0;commit<2;commit++) {
        struct efs_kv *kv=efs_kv_mem_create();struct kvs ctx={.kv=kv};
        struct efs_txid t;tid(&t,99);struct efs_txn_parts parts=two(1,2);
        uint8_t keys[3][EFS_KV_KEY_MAX],values[3][EFS_TXN_VALUE_MAX],got[EFS_TXN_VALUE_MAX];
        uint32_t kl[3]={0},vl[3]={EFS_META_DENT_BYTES,EFS_META_INO_BYTES,EFS_META_SYMLINK_MAX},n;
        efs_ino_t ino=4098;
        struct efs_meta_row row={.ino=ino,.generation=1,.mode=S_IFLNK|0777,.nlink=1,.parent=1,.base_size=EFS_META_SYMLINK_MAX};
        struct efs_meta_dentry dent={.ino=ino,.generation=1,.type=S_IFLNK};
        CHECK(efs_kv_key_dentry(2,1,"atomic",keys[0],&kl[0])==EFS_OK,"txn name key");
        CHECK(efs_kv_key_inode(2,ino,keys[1],&kl[1])==EFS_OK,"txn inode key");
        CHECK(efs_kv_key_symlink(2,ino,1,keys[2],&kl[2])==EFS_OK,"txn target key");
        CHECK(efs_meta_pack_dentry(&dent,values[0],vl[0])==EFS_OK,"txn dentry value");
        CHECK(efs_meta_pack_inode(&row,values[1],vl[1])==EFS_OK,"txn inode value");
        memset(values[2],'x',vl[2]);
        for(int j=0;j<3;j++) {
            CHECK(efs_txn_prepare_excl_value(kv,&t,&parts,keys[j],kl[j],NULL,EFS_TXN_ABSENT,EFS_TXN_PUT,values[j],vl[j])==EFS_OK,"prepare creation component");
            n=sizeof(got);CHECK(efs_txn_read(kv,keys[j],kl[j],coord_ok,&ctx,got,&n)==EFS_ERR_NOT_FOUND,"undecided component invisible");
        }
        int decision=commit?EFS_TXN_COMMIT:EFS_TXN_ABORT;
        CHECK(efs_txn_decide(kv,efs_txn_coordinator(&t,&parts),&t,decision)==EFS_OK,"one creation decision");
        for(int j=0;j<3;j++) {
            n=sizeof(got);int rc=efs_txn_read(kv,keys[j],kl[j],coord_ok,&ctx,got,&n);
            CHECK(commit?(rc==EFS_OK&&n==vl[j]&&!memcmp(got,values[j],n)):rc==EFS_ERR_NOT_FOUND,"all components follow decision");
        }
        n=sizeof(got);int rc=efs_meta_apply_readlink_tx(kv,ino,coord_ok,&ctx,got,&n);
        CHECK(commit?(rc==EFS_OK&&n==vl[2]&&!memcmp(got,values[2],n)):rc==EFS_ERR_NOT_FOUND,"readlink follows creation decision");
        CHECK(efs_txn_resolve(kv,&t,2,decision)==EFS_OK,"resolve creation");
        n=sizeof(got);rc=efs_meta_apply_readlink(kv,ino,got,&n);
        CHECK(commit?(rc==EFS_OK&&n==vl[2]&&!memcmp(got,values[2],n)):rc==EFS_ERR_NOT_FOUND,"materialized creation matches decision");
        efs_kv_mem_free(kv);
    }
}

static void test_excl_conflict_i16(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX], val[4] = { 1, 2, 3, 4 };
    uint32_t klen = 0;

    tid(&a, 1);
    tid(&b, 2);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_dentry(1, EFS_ROOT_INO, "x", key, &klen) == EFS_OK, "key");
    CHECK(efs_txn_prepare_excl(kv, &a, &p, key, klen, 0, EFS_TXN_PUT, val, 4) ==
              EFS_OK,
          "prep a");
    CHECK(efs_txn_prepare_excl(kv, &a, &p, key, klen, 0, EFS_TXN_PUT, val, 4) ==
              EFS_OK,
          "I16 re-prep");
    CHECK(efs_txn_prepare_excl(kv, &b, &p, key, klen, 0, EFS_TXN_PUT, val, 4) ==
              EFS_ERR_BUSY,
          "no-wait conflict");
    efs_kv_mem_free(kv);
}

static void test_i17_visible_at_decision(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct kvs ctx;
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX], val[4] = { 9, 9, 9, 9 }, got[8];
    uint32_t klen = 0, n;
    uint32_t coord;

    tid(&t, 3);
    ctx.kv = kv;
    ctx.fail = 0;
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_dentry(1, EFS_ROOT_INO, "y", key, &klen) == EFS_OK, "key");
    CHECK(efs_txn_prepare_excl(kv, &t, &p, key, klen, 0, EFS_TXN_PUT, val, 4) ==
              EFS_OK,
          "prep");
    n = sizeof(got);
    CHECK(efs_txn_read(kv, key, klen, coord_ok, &ctx, got, &n) ==
              EFS_ERR_NOT_FOUND,
          "NO-DECISION → old absent");
    coord = efs_txn_coordinator(&t, &p);
    CHECK(efs_txn_decide(kv, coord, &t, EFS_TXN_COMMIT) == EFS_OK, "decide");
    n = sizeof(got);
    CHECK(efs_txn_read(kv, key, klen, coord_ok, &ctx, got, &n) == EFS_OK &&
              n == 4 && memcmp(got, val, 4) == 0,
          "COMMIT visible before resolve");
    CHECK(efs_txn_resolve(kv, &t, 1, EFS_TXN_COMMIT) == EFS_OK, "resolve");
    n = sizeof(got);
    CHECK(efs_kv_get(kv, key, klen, got, &n) == EFS_OK && n == 4, "materialized");
    efs_kv_mem_free(kv);
}

struct pair_coord {
    struct efs_kv *kv;
    int calls, error;
};

static int pair_decision(void *user, const struct efs_txid *t, uint32_t shard, int *dec)
{
    struct pair_coord *c = user;
#if EFS_FAULTS
    CHECK(!efs_kv_lsm_thread_holds_view(), "released the read view before asking the coordinator");
#endif
    c->calls++;
    return c->error ? c->error : efs_txn_decision_get(c->kv, shard, t, dec);
}

static void test_lsm_intent_read(void)
{
    char dir[EFS_TEST_PATH];
    efs_test_path(dir, sizeof(dir), "efs-intent-read-XXXXXX");
    CHECK(efs_test_mkdtemp(dir) != NULL, "dir");
    struct efs_kv *kv = efs_kv_lsm_open(dir, NULL);
    CHECK(kv != NULL, "real LSM");
    if (!kv) return;
    struct pair_coord c = {.kv = kv};
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 2);
    struct efs_txn_pending pend = {0};
    uint8_t key[EFS_KV_KEY_MAX], old = 7, next = 9, got = 0;
    uint32_t kl = 0, n = 1;
    int moved = 0;
    tid(&t, 3);
    CHECK(!efs_kv_key_dentry(1, EFS_ROOT_INO, "pair", key, &kl), "dentry");
    CHECK(!efs_kv_put(kv, key, kl, &old, 1) && !efs_kv_lsm_flush(kv), "persist base");
    CHECK(!efs_txn_read(kv, key, kl, pair_decision, &c, &got, &n) &&
          got == old && !c.calls, "no intent needs no decision");
    CHECK(!efs_txn_prepare_excl(kv, &t, &p, key, kl, 0, EFS_TXN_PUT, &next, 1), "prepare");
    CHECK(!efs_txn_read_ex(kv, key, kl, pair_decision, &c, &got, &n, &pend) &&
          got == old && c.calls == 2 && pend.n == 1, "undecided read rechecks and records intent");
    c.error = EFS_ERR_STALE;
    CHECK(efs_txn_read(kv, key, kl, pair_decision, &c, &got, &n) == EFS_ERR_BUSY, "stale decision");
    c.error = EFS_ERR_IO;
    CHECK(efs_txn_read(kv, key, kl, pair_decision, &c, &got, &n) == EFS_ERR_IO, "failed decision");
    c.error = 0;
    CHECK(!efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, EFS_TXN_COMMIT), "commit");
    CHECK(!efs_txn_pending_recheck(&pend, pair_decision, &c, &moved) && moved, "decision changed");
    CHECK(!efs_txn_read(kv, key, kl, pair_decision, &c, &got, &n) && got == next, "visible before resolve");
    CHECK(!efs_txn_resolve(kv, &t, 1, EFS_TXN_COMMIT), "resolve");
    c.calls = 0;
    got = 0;
    CHECK(!efs_txn_read(kv, key, kl, pair_decision, &c, &got, &n) &&
          got == next && !c.calls, "resolved intent tombstone falls through to materialized value");
    for (int commit = 0; commit <= 1; commit++) {
        uint64_t ver;
        int decision = commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT;
        tid(&t, (uint8_t)(4 + commit));
        CHECK(!efs_txn_ver_get(kv, key, kl, &ver) &&
              !efs_txn_prepare_excl(kv, &t, &p, key, kl, ver, EFS_TXN_DEL, NULL, 0), "prepare delete");
        CHECK(!efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, decision), "decide delete");
        got = 0;
        int rc = efs_txn_read(kv, key, kl, pair_decision, &c, &got, &n);
        CHECK(commit ? rc == EFS_ERR_NOT_FOUND : rc == EFS_OK && got == next, "delete visibility");
        CHECK(!efs_txn_resolve(kv, &t, 1, decision), "resolve delete");
    }
    efs_kv_lsm_close(kv);
}

static void test_i9(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct kvs ctx;
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX], val[2] = { 1, 2 }, got[8];
    uint32_t klen = 0, n;

    tid(&t, 4);
    ctx.kv = kv;
    ctx.fail = 1;
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_dentry(1, EFS_ROOT_INO, "z", key, &klen) == EFS_OK, "key");
    CHECK(efs_txn_prepare_excl(kv, &t, &p, key, klen, 0, EFS_TXN_PUT, val, 2) ==
              EFS_OK,
          "prep");
    n = sizeof(got);
    CHECK(efs_txn_read(kv, key, klen, coord_ok, &ctx, got, &n) == EFS_ERR_IO,
          "I9 never absent");
    ctx.fail = 2;
    n = sizeof(got);
    CHECK(efs_txn_read(kv, key, klen, coord_ok, &ctx, got, &n) == EFS_ERR_BUSY,
          "fresh quorum pending is retryable, never absence or old bytes");
    ctx.fail = 3;
    n = sizeof(got);
    CHECK(efs_txn_read(kv, key, klen, coord_ok, &ctx, got, &n) == EFS_ERR_NOT_PRIMARY,
          "foreign coordinator redirects without exposing old bytes");
    efs_kv_mem_free(kv);
}

static void test_reduce_no_block(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct kvs ctx;
    struct efs_txid a, b;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen = 0;
    struct efs_txn_reduce ra = { .max_mtime = 100 }, rb = { .max_mtime = 500 };
    struct efs_txn_reduce got;
    uint32_t coord_a, coord_b;

    tid(&a, 5);
    tid(&b, 6);
    ctx.kv = kv;
    ctx.fail = 0;
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_lane(1, 1, 1, 0, key, &klen) == EFS_OK, "lane");
    {
        struct efs_txn_reduce eof = { .max_end = 1 };
        CHECK(efs_txn_prepare_reduce(kv, &a, &p, key, klen, &eof) == EFS_ERR_INVAL,
              "D25: a reduction never carries an EOF");
    }
    CHECK(efs_txn_prepare_reduce(kv, &a, &p, key, klen, &ra) == EFS_OK, "ra");
    CHECK(efs_txn_prepare_reduce(kv, &b, &p, key, klen, &rb) == EFS_OK,
          "rb no-block");
    coord_a = efs_txn_coordinator(&a, &p);
    coord_b = efs_txn_coordinator(&b, &p);
    CHECK(efs_txn_decide(kv, coord_a, &a, EFS_TXN_COMMIT) == EFS_OK, "da");
    CHECK(efs_txn_decide(kv, coord_b, &b, EFS_TXN_COMMIT) == EFS_OK, "db");
    CHECK(efs_txn_reduce_read(kv, key, klen, coord_ok, &ctx, &got) == EFS_OK &&
              got.max_mtime == 500 && got.max_end == 0,
          "MAX pending");

    /* A materialized lane record is longer than the reduce triple, because
     * its owner keeps lane_seq and its fences after it. Reading one must
     * work: a lane that has ever been published is the normal case, and the
     * pending-only case above is the rare one. */
    {
        uint8_t lv[64];
        memset(lv, 0, sizeof(lv));
        lv[7] = 200;                  /* max_end = 200, big-endian */
        lv[15] = 7;                   /* max_mtime = 7, below the reduction */
        lv[23] = 9;                   /* max_ctime = 9 */
        lv[31] = 3;                   /* lane_seq = 3, past the triple */
        CHECK(efs_kv_put(kv, key, klen, lv, sizeof(lv)) == EFS_OK, "lane put");
        CHECK(efs_txn_reduce_read(kv, key, klen, coord_ok, &ctx, &got) == EFS_OK,
              "materialized lane readable");
        CHECK(got.max_mtime == 500, "committed reduction still dominates");
        CHECK(got.max_end == 200 && got.max_ctime == 9,
              "materialized EOF and times come from the lane value");
        uint8_t visible[64];
        uint32_t vn = sizeof(visible);
        int value_rc = EFS_ERR_IO;
        struct efs_txn_pending pend = {0};
        CHECK(efs_txn_reduce_read_value_ex(kv, key, klen, coord_ok, &ctx,
                    &got, &pend, visible, &vn, &value_rc) == EFS_OK &&
                  value_rc == EFS_OK && vn == sizeof(lv) &&
                  !memcmp(visible, lv, vn) && got.max_mtime == 500,
              "reduction and exact visible lane returned together");
        vn = 24;
        CHECK(efs_txn_reduce_read_value_ex(kv, key, klen, coord_ok, &ctx,
                    &got, &pend, visible, &vn, &value_rc) == EFS_ERR_INVAL,
              "whole lane must fit, never silently truncate to reduce triple");
        CHECK(efs_kv_del(kv, key, klen) == EFS_OK, "remove materialized lane");
        vn = sizeof(visible);
        CHECK(efs_txn_reduce_read_value_ex(kv, key, klen, coord_ok, &ctx,
                    &got, &pend, visible, &vn, &value_rc) == EFS_OK &&
                  value_rc == EFS_ERR_NOT_FOUND && vn == 0 && got.max_mtime == 500 &&
                  got.max_end == 0,
              "absent lane still includes committed pending reductions");
        ctx.fail = 1;
        vn = sizeof(visible);
        CHECK(efs_txn_reduce_read_value_ex(kv, key, klen, coord_ok, &ctx,
                    &got, &pend, visible, &vn, &value_rc) == EFS_ERR_IO,
              "reduction authority failure is not a usable lane result");
    }
    efs_kv_mem_free(kv);
}

/* The undecided set is what lets a validated collect claim its values
 * belonged to one instant. Intents exist from PREPARE, so no key version
 * changes when a transaction is decided — only the decision moves, and a
 * reader that took one lane before it and another after it has mixed two
 * states of one atomic transaction. */
static void test_pending_recheck(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct kvs ctx;
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen = 0, coord;
    struct efs_txn_reduce red = { .max_mtime = 700 }, got;
    struct efs_txn_pending pend;
    int moved = 1;

    tid(&t, 11);
    ctx.kv = kv;
    ctx.fail = 0;
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_lane(1, 2, 1, 0, key, &klen) == EFS_OK, "lane");
    CHECK(efs_txn_prepare_reduce(kv, &t, &p, key, klen, &red) == EFS_OK, "prep");
    memset(&pend, 0, sizeof(pend));
    CHECK(efs_txn_reduce_read_ex(kv, key, klen, coord_ok, &ctx, &got, &pend) ==
              EFS_OK,
          "read");
    CHECK(got.max_mtime == 0, "undecided contributes nothing");
    CHECK(pend.n == 1 && pend.overflow == 0, "recorded as undecided");
    CHECK(efs_txn_pending_recheck(&pend, coord_ok, &ctx, &moved) == EFS_OK &&
              moved == 0,
          "still undecided → the collect stands");

    coord = efs_txn_coordinator(&t, &p);
    CHECK(efs_txn_decide(kv, coord, &t, EFS_TXN_COMMIT) == EFS_OK, "decide");
    CHECK(efs_txn_pending_recheck(&pend, coord_ok, &ctx, &moved) == EFS_OK &&
              moved == 1,
          "decision landed → the collect must be retried");

    /* An unreachable coordinator during the recheck is a resource failure,
     * not "nothing moved" — claiming stability we cannot observe would ship
     * exactly the torn vector this check exists to prevent. */
    ctx.fail = 1;
    CHECK(efs_txn_pending_recheck(&pend, coord_ok, &ctx, &moved) == EFS_ERR_IO,
          "I9 on recheck");
    ctx.fail = 0;

    /* Overflow cannot report stability it did not track. */
    memset(&pend, 0, sizeof(pend));
    pend.overflow = 1;
    CHECK(efs_txn_pending_recheck(&pend, coord_ok, &ctx, &moved) == EFS_OK &&
              moved == 1,
          "overflow reports moved");
    efs_kv_mem_free(kv);
}

static void test_guard_vs_excl(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid g, w;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX], val[1] = { 1 };
    uint32_t klen = 0;

    tid(&g, 7);
    tid(&w, 8);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_dseq(1, EFS_ROOT_INO, 0, key, &klen) == EFS_OK, "dseq");
    CHECK(efs_txn_prepare_guard(kv, &g, &p, key, klen, 0) == EFS_OK, "guard");
    CHECK(efs_txn_prepare_excl(kv, &w, &p, key, klen, 0, EFS_TXN_PUT, val, 1) ==
              EFS_ERR_BUSY,
          "phantom: insert vs RMDIR guard");
    CHECK(efs_txn_drop(kv, &g, 1) == EFS_OK, "drop guard");
    CHECK(efs_txn_prepare_excl(kv, &w, &p, key, klen, 0, EFS_TXN_PUT, val, 1) ==
              EFS_OK,
          "after abort");
    CHECK(efs_txn_prepare_guard(kv, &g, &p, key, klen, 0) == EFS_ERR_BUSY,
          "guard vs exclusive");
    efs_kv_mem_free(kv);
}

static void test_cas_unversioned(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 1);
    uint8_t key[EFS_KV_KEY_MAX], live[4] = { 1, 2, 3, 4 }, neu[4] = { 5, 6, 7, 8 };
    uint32_t klen = 0;

    tid(&t, 10);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_inode(1, EFS_ROOT_INO, key, &klen) == EFS_OK, "key");
    CHECK(efs_kv_put(kv, key, klen, live, 4) == EFS_OK, "seed");
    CHECK(efs_txn_prepare_excl(kv, &t, &p, key, klen, 0, EFS_TXN_PUT, neu, 4) ==
              EFS_OK,
          "CAS ver 0 live row");
    efs_kv_mem_free(kv);
}

static void test_abort_old_value(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct kvs ctx;
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX], val[4] = { 7, 7, 7, 7 }, got[8];
    uint32_t klen = 0, n, coord;

    tid(&t, 9);
    ctx.kv = kv;
    ctx.fail = 0;
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_dentry(1, EFS_ROOT_INO, "a", key, &klen) == EFS_OK, "key");
    CHECK(efs_txn_prepare_excl(kv, &t, &p, key, klen, 0, EFS_TXN_PUT, val, 4) ==
              EFS_OK,
          "prep");
    coord = efs_txn_coordinator(&t, &p);
    CHECK(efs_txn_decide(kv, coord, &t, EFS_TXN_ABORT) == EFS_OK, "abort");
    n = sizeof(got);
    CHECK(efs_txn_read(kv, key, klen, coord_ok, &ctx, got, &n) ==
              EFS_ERR_NOT_FOUND,
          "ABORT → old");
    CHECK(efs_txn_resolve(kv, &t, 1, EFS_TXN_ABORT) == EFS_OK, "resolve");
    n = sizeof(got);
    CHECK(efs_kv_get(kv, key, klen, got, &n) == EFS_ERR_NOT_FOUND, "not written");
    efs_kv_mem_free(kv);
}

/* §7.2 parent-row reductions. The bug this replaces (Sep 20, IO-500
 * mdtest): a txn EXCL-PUT a full parent image read before a log-path
 * apply changed the row, won the version CAS (the log path is
 * unversioned) and overwrote the apply — parent nlink=2 with three live
 * subdirectories. As reductions the deltas fold into the row as it is at
 * RESOLVE, so they commute with the log path and with each other. */
static void put_dir_row(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                        efs_ino_t ino, uint32_t nlink, uint32_t nents,
                        uint64_t mtime)
{
    struct efs_meta_row r;
    uint8_t v[EFS_META_INO_BYTES];

    memset(&r, 0, sizeof(r));
    r.ino = ino;
    r.generation = 1;
    r.mode = 040755;
    r.nlink = nlink;
    r.nents = nents;
    r.layout = EFS_META_LAYOUT_LOCAL;
    r.base_mtime = mtime;
    r.base_ctime = mtime;
    r.parent = 1;
    CHECK(efs_meta_pack_inode(&r, v, sizeof(v)) == EFS_OK, "pack row");
    CHECK(efs_kv_put(kv, key, klen, v, sizeof(v)) == EFS_OK, "put row");
}

static int get_dir_row(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                       struct efs_meta_row *r)
{
    uint8_t v[EFS_META_INO_BYTES];
    uint32_t n = sizeof(v);

    if (efs_kv_get(kv, key, klen, v, &n) != EFS_OK)
        return -1;
    return efs_meta_unpack_inode(v, n, r) == EFS_OK ? 0 : -1;
}

static void test_ino_delta_commutes(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b;
    struct efs_txn_parts p = two(1, 2);
    struct efs_txn_ino_delta da, db;
    struct efs_meta_row r;
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen = 0;
    uint64_t ver0 = 0, ver1 = 0;

    tid(&a, 21);
    tid(&b, 22);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_inode(1, 824, key, &klen) == EFS_OK, "inode key");
    put_dir_row(kv, key, klen, 824, 4, 2, 1000);
    CHECK(efs_txn_ver_get(kv, key, klen, &ver0) == EFS_OK, "ver0");

    /* two mkdirs in one parent: neither blocks the other */
    memset(&da, 0, sizeof(da));
    da.d_nlink = 1;
    da.d_nents = 1;
    da.max_mtime = 2000;
    da.max_ctime = 2000;
    db = da;
    db.max_mtime = 1500; /* older clock on the other dual-host */
    db.max_ctime = 1500;
    CHECK(efs_txn_prepare_ino_delta(kv, &a, &p, key, klen, &da) == EFS_OK, "pa");
    CHECK(efs_txn_prepare_ino_delta(kv, &b, &p, key, klen, &db) == EFS_OK,
          "pb does not block on pa");

    /* a same-group log-path rmdir applies in between, unversioned:
     * nlink 4 -> 3, nents 2 -> 1, mtime 3000 */
    put_dir_row(kv, key, klen, 824, 3, 1, 3000);

    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &p), &a, EFS_TXN_COMMIT) ==
              EFS_OK,
          "da");
    CHECK(efs_txn_resolve(kv, &a, 1, EFS_TXN_COMMIT) == EFS_OK, "ra");
    CHECK(get_dir_row(kv, key, klen, &r) == 0, "row after a");
    CHECK(r.nlink == 4 && r.nents == 2, "a folded onto the log-path result");
    CHECK(r.base_mtime == 3000, "MAX keeps the newer log-path time");
    CHECK(efs_txn_ver_get(kv, key, klen, &ver1) == EFS_OK && ver1 == ver0 + 1,
          "fold bumps the row version (a stale EXCL must land STALE)");

    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&b, &p), &b, EFS_TXN_COMMIT) ==
              EFS_OK,
          "db");
    CHECK(efs_txn_resolve(kv, &b, 1, EFS_TXN_COMMIT) == EFS_OK, "rb");
    CHECK(get_dir_row(kv, key, klen, &r) == 0, "row after b");
    CHECK(r.nlink == 5 && r.nents == 3, "b folded too: 3 + 1 + 1");
    CHECK(r.base_mtime == 3000, "older clock does not move mtime back");

    /* an EXCL that read the row before the folds must not be able to
     * overwrite them */
    {
        struct efs_txid c;
        uint8_t v[EFS_META_INO_BYTES];
        memset(v, 0, sizeof(v));
        tid(&c, 23);
        CHECK(efs_txn_prepare_excl(kv, &c, &p, key, klen, ver0, EFS_TXN_PUT, v,
                                   sizeof(v)) == EFS_ERR_STALE,
              "EXCL at the pre-fold version is STALE");
    }
    efs_kv_mem_free(kv);
}

/* Reduce vs. exclusive on one row: an EXCL (rmdir's DEL of the child row)
 * must not be prepared over a pending reduce (a create's nlink++ into that
 * child), and a reduce must not be prepared over a pending EXCL. GUARD
 * likewise. Both directions are BUSY, never a silent overwrite. */
static void test_ino_delta_vs_excl_guard(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b, c;
    struct efs_txn_parts p = two(1, 2);
    struct efs_txn_ino_delta d;
    uint8_t key[EFS_KV_KEY_MAX], dk[EFS_KV_KEY_MAX];
    uint32_t klen = 0, dl = 0;
    uint64_t seq = 0;

    tid(&a, 31);
    tid(&b, 32);
    tid(&c, 33);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_inode(1, 900, key, &klen) == EFS_OK, "inode key");
    put_dir_row(kv, key, klen, 900, 2, 0, 10);
    memset(&d, 0, sizeof(d));
    d.d_nlink = 1;
    CHECK(efs_txn_key_busy(kv, key, klen) == EFS_OK, "free row is not busy");
    CHECK(efs_txn_prepare_ino_delta(kv, &a, &p, key, klen, &d) == EFS_OK, "pa");
    CHECK(efs_txn_key_busy(kv, key, klen) == EFS_ERR_BUSY,
          "log path sees the pending reduce");
    CHECK(efs_txn_prepare_excl(kv, &b, &p, key, klen, 0, EFS_TXN_DEL, NULL, 0) ==
              EFS_ERR_BUSY,
          "EXCL over a pending reduce is BUSY");
    CHECK(efs_txn_prepare_guard(kv, &b, &p, key, klen, 0) == EFS_ERR_BUSY,
          "GUARD over a pending reduce is BUSY");
    CHECK(efs_txn_drop(kv, &a, 1) == EFS_OK, "drop a");
    CHECK(efs_txn_key_busy(kv, key, klen) == EFS_OK, "dropped reduce frees it");
    CHECK(efs_txn_prepare_excl(kv, &b, &p, key, klen, 0, EFS_TXN_DEL, NULL, 0) ==
              EFS_OK,
          "EXCL after drop");
    CHECK(efs_txn_prepare_ino_delta(kv, &c, &p, key, klen, &d) == EFS_ERR_BUSY,
          "reduce over a pending EXCL is BUSY");
    CHECK(efs_txn_key_busy(kv, key, klen) == EFS_ERR_BUSY,
          "log path sees the pending intent");

    /* dseq witness: GUARD by value, +1 as a reduce, GUARD/ADD exclusive */
    CHECK(efs_kv_key_dseq(1, 900, 0, dk, &dl) == EFS_OK, "dseq key");
    CHECK(efs_txn_dseq_observe(kv, dk, dl, &seq) == EFS_OK && seq == 0,
          "absent witness observes 0");
    CHECK(efs_txn_prepare_add(kv, &c, &p, dk, dl, 1) == EFS_OK, "add prep");
    CHECK(efs_txn_prepare_guard(kv, &a, &p, dk, dl, 0) == EFS_ERR_BUSY,
          "GUARD over a pending add is BUSY");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&c, &p), &c, EFS_TXN_COMMIT) ==
              EFS_OK,
          "dc");
    CHECK(efs_txn_resolve(kv, &c, 1, EFS_TXN_COMMIT) == EFS_OK, "rc");
    CHECK(efs_txn_dseq_observe(kv, dk, dl, &seq) == EFS_OK && seq == 1,
          "add folded");
    CHECK(efs_txn_prepare_guard(kv, &a, &p, dk, dl, 0) == EFS_ERR_STALE,
          "GUARD at the old value is STALE (dir is no longer empty)");
    CHECK(efs_txn_prepare_guard(kv, &a, &p, dk, dl, 1) == EFS_OK,
          "GUARD at the current value holds");
    {
        /* an unversioned log-path bump is seen by value too */
        uint8_t v[8] = { 0, 0, 0, 0, 0, 0, 0, 2 };
        CHECK(efs_txn_drop(kv, &a, 1) == EFS_OK, "drop guard");
        CHECK(efs_kv_put(kv, dk, dl, v, 8) == EFS_OK, "log-path bump");
        CHECK(efs_txn_prepare_guard(kv, &a, &p, dk, dl, 1) == EFS_ERR_STALE,
              "log-path bump invalidates the guard");
    }
    efs_kv_mem_free(kv);
}

/* Lane fold keeps the owner's tail (fenced_epoch, mtime_gen, append_bar)
 * and MAXes mtime_gen; a 56-byte published lane must not come back 32. */
static void test_lane_fold_preserves_tail(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a;
    struct efs_txn_parts p = two(1, 2);
    struct efs_txn_reduce red;
    uint8_t key[EFS_KV_KEY_MAX], lv[56], got[64];
    uint32_t klen = 0, n = sizeof(got);

    tid(&a, 41);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_lane(1, 7, 1, 0, key, &klen) == EFS_OK, "lane");
    memset(lv, 0, sizeof(lv));
    lv[7] = 100;  /* max_end */
    lv[15] = 50;  /* max_mtime */
    lv[23] = 50;  /* max_ctime */
    lv[31] = 3;   /* seq */
    lv[39] = 9;   /* fenced_epoch */
    lv[47] = 2;   /* mtime_gen */
    lv[55] = 77;  /* append_bar */
    CHECK(efs_kv_put(kv, key, klen, lv, sizeof(lv)) == EFS_OK, "put lane");
    memset(&red, 0, sizeof(red));
    red.max_mtime = 60;
    red.max_ctime = 60;
    red.mtime_gen = 4;
    CHECK(efs_txn_prepare_reduce(kv, &a, &p, key, klen, &red) == EFS_OK, "prep");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &p), &a, EFS_TXN_COMMIT) ==
              EFS_OK,
          "decide");
    CHECK(efs_txn_resolve(kv, &a, 1, EFS_TXN_COMMIT) == EFS_OK, "resolve");
    CHECK(efs_kv_get(kv, key, klen, got, &n) == EFS_OK && n == 56,
          "lane keeps its 56 bytes");
    CHECK(got[7] == 100 && got[15] == 60 && got[23] == 60, "MAX triple");
    CHECK(got[31] == 4, "seq++");
    CHECK(got[39] == 9 && got[55] == 77, "fenced_epoch / append_bar kept");
    CHECK(got[47] == 4, "mtime_gen MAX");
    efs_kv_mem_free(kv);
}

/* The shared PREPARE decoder accepts every kind the host packs. */
static void test_ino_delta_absent_row_intent(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b;
    struct efs_txn_parts p = two(1, 2);
    struct efs_txn_ino_delta d;
    uint8_t key[EFS_KV_KEY_MAX], ik[EFS_KV_KEY_MAX], pay[EFS_TXN_REDUCE_INO_WIRE];
    uint8_t val[8] = {1}, junk[1] = {1};
    uint32_t klen = 0, il = 0;

    tid(&a, 61);
    tid(&b, 62);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_inode(1, 78, key, &klen) == EFS_OK, "key");
    memset(&d, 0, sizeof(d));
    d.d_nlink = 1;
    efs_txn_encode_ino_delta(pay, &d);
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_INO, &a, &p, key, klen, pay, sizeof(pay)) == EFS_ERR_NOT_FOUND,
          "absent row, no intent: NOT_FOUND");
    CHECK(efs_txn_prepare_excl(kv, &b, &p, key, klen, 0, EFS_TXN_PUT, val, sizeof(val)) == EFS_OK,
          "creator EXCL on the absent row");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_INO, &a, &p, key, klen, pay, sizeof(pay)) == EFS_ERR_BUSY,
          "absent row, another txid's EXCL intent: BUSY");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_INO, &b, &p, key, klen, pay, sizeof(pay)) == EFS_ERR_NOT_FOUND,
          "absent row, our own intent: NOT_FOUND, no reduce record");
    CHECK(efs_txn_drop(kv, &b, 1) == EFS_OK, "drop creator");
    CHECK(efs_kv_key_intent(key, klen, ik, &il) == EFS_OK && efs_kv_put(kv, ik, il, junk, sizeof(junk)) == EFS_OK,
          "unparseable intent");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_INO, &a, &p, key, klen, pay, sizeof(pay)) == EFS_ERR_BUSY,
          "absent row, unreadable intent fails closed as BUSY");
    efs_kv_mem_free(kv);
}

static void test_apply_prepare_wire(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a;
    struct efs_txn_parts p = two(1, 2);
    struct efs_txn_ino_delta d;
    struct efs_meta_row r;
    uint8_t key[EFS_KV_KEY_MAX], pay[EFS_TXN_REDUCE_INO_WIRE];
    uint32_t klen = 0;

    tid(&a, 51);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_inode(1, 77, key, &klen) == EFS_OK, "key");
    put_dir_row(kv, key, klen, 77, 2, 0, 5);
    memset(&d, 0, sizeof(d));
    d.d_nlink = -1;
    d.d_nents = 0;
    d.or_used_shards = 0x10;
    d.set_parent = 4242;
    d.d_pver = 1;
    efs_txn_encode_ino_delta(pay, &d);
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_INO, &a, &p, key, klen, pay,
                                sizeof(pay)) == EFS_OK,
          "decode + prepare");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_INO, &a, &p, key, klen, pay,
                                sizeof(pay) - 1) == EFS_ERR_PROTO,
          "short payload is PROTO");
    CHECK(efs_txn_apply_prepare(kv, 99, &a, &p, key, klen, pay, sizeof(pay)) ==
              EFS_ERR_UNSUPPORTED,
          "an unknown kind stops the group, it is not a verdict");
    /* The proposal gate's predicate and the apply's cases name the same kinds (ALLOC_INODE answers UNSUPPORTED for a
     * payload or a key of its own accord, so only the predicate is checked for it). */
    CHECK(efs_txn_kind_known(EFS_TXN_ALLOC_INODE), "alloc is a known kind");
    for (int kind = 0; kind < 256; kind++)
        if (kind != EFS_TXN_ALLOC_INODE)
            CHECK((efs_txn_apply_prepare(kv, kind, &a, &p, key, klen, pay, 0) != EFS_ERR_UNSUPPORTED) ==
                      efs_txn_kind_known(kind),
                  "efs_txn_kind_known matches the apply switch");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &p), &a, EFS_TXN_COMMIT) ==
              EFS_OK,
          "decide");
    CHECK(efs_txn_resolve(kv, &a, 1, EFS_TXN_COMMIT) == EFS_OK, "resolve");
    CHECK(get_dir_row(kv, key, klen, &r) == 0, "row");
    CHECK(r.nlink == 1 && r.used_shards == 0x10 && r.parent == 4242 &&
              r.parent_version == 1,
          "every delta field folded");
    efs_kv_mem_free(kv);
}

/* Recovery input (L5): the distinct pending txns of one shard, with the
 * part list a host needs to find the coordinator; records of other shards
 * and of resolved txns are not reported; an abort-resolve clears the shard. */
static void test_scan_pending(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b;
    struct efs_txn_parts pa = two(1, 2), pb = two(1, 1);
    struct efs_txn_pending_rec recs[4];
    struct efs_txn_ino_delta d;
    uint8_t k1[EFS_KV_KEY_MAX], k2[EFS_KV_KEY_MAX], k3[EFS_KV_KEY_MAX],
        val[4] = { 1, 2, 3, 4 };
    uint32_t l1 = 0, l2 = 0, l3 = 0, n = 99;

    tid(&a, 41);
    tid(&b, 42);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_dentry(1, EFS_ROOT_INO, "p", k1, &l1) == EFS_OK, "k1");
    CHECK(efs_kv_key_dentry(2, EFS_ROOT_INO, "q", k2, &l2) == EFS_OK, "k2");
    CHECK(efs_kv_key_inode(1, 900, k3, &l3) == EFS_OK, "k3");
    put_dir_row(kv, k3, l3, 900, 2, 0, 10);
    memset(&d, 0, sizeof(d));
    d.d_nlink = 1;
    /* txn a: EXCL on shard 1 and 2, plus a reduce on shard 1 (three records,
     * one txn); txn b: a guard on shard 1. */
    CHECK(efs_txn_prepare_excl(kv, &a, &pa, k1, l1, 0, EFS_TXN_PUT, val, 4) ==
              EFS_OK,
          "a excl 1");
    CHECK(efs_txn_prepare_excl(kv, &a, &pa, k2, l2, 0, EFS_TXN_PUT, val, 4) ==
              EFS_OK,
          "a excl 2");
    CHECK(efs_txn_prepare_ino_delta(kv, &a, &pa, k3, l3, &d) == EFS_OK,
          "a reduce 1");
    CHECK(efs_txn_prepare_guard(kv, &b, &pb, k1, l1, 0) == EFS_ERR_BUSY,
          "b cannot guard a's key");
    {
        uint8_t k4[EFS_KV_KEY_MAX];
        uint32_t l4 = 0;
        CHECK(efs_kv_key_dentry(1, EFS_ROOT_INO, "r", k4, &l4) == EFS_OK, "k4");
        CHECK(efs_txn_prepare_guard(kv, &b, &pb, k4, l4, 0) == EFS_OK, "b guard");
    }
    CHECK(efs_txn_scan_pending(kv, 1, recs, 4, &n) == EFS_OK, "scan 1");
    CHECK(n == 2, "two distinct txns on shard 1 (a has 2 records there)");
    if (n == 2) {
        int ia = recs[0].t.bytes[0] == 41 ? 0 : 1;
        CHECK(recs[ia].t.bytes[0] == 41 && recs[1 - ia].t.bytes[0] == 42,
              "both txids reported");
        CHECK(recs[ia].parts.n == 2 && recs[ia].parts.shard[1] == 2,
              "a's part list carries shard 2");
        CHECK(efs_txn_coordinator(&recs[ia].t, &recs[ia].parts) ==
                  efs_txn_coordinator(&a, &pa),
              "coordinator recomputable from the record");
    }
    CHECK(efs_txn_scan_pending(kv, 2, recs, 4, &n) == EFS_OK && n == 1 &&
              recs[0].t.bytes[0] == 41,
          "shard 2 sees only a");
    CHECK(efs_txn_scan_pending(kv, 3, recs, 4, &n) == EFS_OK && n == 0,
          "shard 3 is clean");
    /* one-slot page: full page is not an error, caller sweeps again */
    CHECK(efs_txn_scan_pending(kv, 1, recs, 1, &n) == EFS_OK && n == 1,
          "page of one");
    /* what recovery does: decide ABORT at the coordinator, resolve parts */
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &pa), &a, EFS_TXN_ABORT) ==
              EFS_OK,
          "abort a");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &pa), &a, EFS_TXN_COMMIT) ==
              EFS_ERR_PROTO,
          "a later COMMIT of an aborted txn is PROTO (recovery relies on it)");
    CHECK(efs_txn_resolve(kv, &a, 1, EFS_TXN_ABORT) == EFS_OK, "res a 1");
    CHECK(efs_txn_resolve(kv, &a, 2, EFS_TXN_ABORT) == EFS_OK, "res a 2");
    CHECK(efs_txn_resolve(kv, &a, 2, EFS_TXN_ABORT) == EFS_OK,
          "resolve of a resolved shard is idempotent");
    CHECK(efs_txn_scan_pending(kv, 1, recs, 4, &n) == EFS_OK && n == 1 &&
              recs[0].t.bytes[0] == 42,
          "only b remains on shard 1");
    CHECK(efs_txn_scan_pending(kv, 2, recs, 4, &n) == EFS_OK && n == 0,
          "shard 2 clean after abort");
    CHECK(efs_txn_prepare_guard(kv, &b, &pb, k1, l1, 0) == EFS_OK,
          "a's key is free again");
    efs_kv_mem_free(kv);
}

/* I16 op-id window as a txn REDUCE: COMMIT folds the verdict into whatever
 * the window holds (including a log-path record that landed in between),
 * ABORT records nothing, and the wire form round-trips through
 * efs_txn_apply_prepare. */
/* K150: a collect meets a pending receipt put (skips), and a PREPARE that predates the floor resolves
 * without a receipt and without aborting. */
static void test_opid_floor_reduce(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b;
    struct efs_txn_parts p = two(1, 2);
    struct efs_opid_req q;
    struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 77}, got;
    uint8_t uuid[EFS_OPID_UUID_LEN] = {0}, key[EFS_KV_KEY_MAX];
    uint32_t klen = 0;
    int sk = 0;
    tid(&a, 61);
    tid(&b, 62);
    CHECK(kv != NULL, "kv");
    if (!kv) return;
    uuid[3] = 9;
    CHECK(efs_kv_key_opid(1, uuid, 1, key, &klen) == EFS_OK, "key");
    CHECK(efs_session_establish(kv, 1, uuid, 1) == EFS_OK, "establish");
    memset(&q, 0, sizeof(q));
    memcpy(q.id.client_uuid, uuid, EFS_OPID_UUID_LEN);
    q.id.session_epoch = 1;
    q.id.seq = 2;
    CHECK(efs_txn_prepare_opid(kv, &a, &p, key, klen, &q, &rep) == EFS_OK, "prepare seq 2");
    CHECK(efs_session_collect(kv, 1, uuid, 1, 3, 0, &sk) == EFS_OK, "collect during the pending put");
    CHECK(sk == 1 && efs_txn_key_busy(kv, key, klen) == EFS_ERR_BUSY, "pending receipt put: collect skips");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &p), &a, EFS_TXN_COMMIT) == EFS_OK, "decide");
    CHECK(efs_txn_resolve(kv, &a, 1, EFS_TXN_COMMIT) == EFS_OK, "resolve");
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q.id, &got) == 1 && got.ino == 77, "receipt recorded above the floor");
    CHECK(efs_session_collect(kv, 1, uuid, 1, 3, 0, &sk) == EFS_OK && !sk, "collect after the resolve");
    /* a PREPARE made before the floor: its resolve drops the put, does not abort */
    q.id.seq = 3;
    CHECK(efs_txn_prepare_opid(kv, &b, &p, key, klen, &q, &rep) == EFS_OK, "late prepare of a covered seq");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&b, &p), &b, EFS_TXN_COMMIT) == EFS_OK, "decide late");
    CHECK(efs_txn_resolve(kv, &b, 1, EFS_TXN_COMMIT) == EFS_OK, "resolve late: no abort");
    uint8_t v[EFS_OPID_VAL_MAX];uint32_t vl = sizeof(v);
    CHECK(efs_kv_get(kv, key, klen, v, &vl) == EFS_ERR_NOT_FOUND, "no window re-created for a covered seq");
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q.id, &got) == 1 && got.rc == EFS_ERR_STALE, "covered seq answers STALE");
    q.id.seq = 4;
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q.id, &got) == 0, "above the floor is new");
    efs_kv_mem_free(kv);
}

static void test_opid_reduce(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b;
    struct efs_txn_parts p = two(1, 2);
    struct efs_opid_req q1, q2, q3;
    struct efs_opid_reply rep, got;
    uint8_t uuid[EFS_OPID_UUID_LEN], key[EFS_KV_KEY_MAX];
    uint8_t cur[EFS_OPID_VAL_MAX], out[EFS_OPID_VAL_MAX];
    uint8_t pay[EFS_TXN_REDUCE_OPID_WIRE];
    uint32_t klen = 0, cn, on;
    int rc;

    tid(&a, 51);
    tid(&b, 52);
    CHECK(kv != NULL, "kv");
    memset(uuid, 0, sizeof(uuid));
    uuid[3] = 7;
    CHECK(efs_kv_key_opid(1, uuid, 1, key, &klen) == EFS_OK, "opid key");
    memset(&q1, 0, sizeof(q1));
    memcpy(q1.id.client_uuid, uuid, EFS_OPID_UUID_LEN);
    q1.id.session_epoch = 1;
    q1.id.seq = 1;
    q2 = q1;
    q2.id.seq = 2;
    q3 = q1;
    q3.id.seq = 3;
    q3.ack = 1;
    memset(&rep, 0, sizeof(rep));
    rep.rc = EFS_OK;
    rep.ino = 4242;

    /* K5: receipts belong to an established session on the receipt shard. */
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q1.id, &got) == EFS_ERR_UNREGISTERED,
          "unregistered receipt probe refused");
    CHECK(efs_session_establish(kv, 1, uuid, 1) == EFS_OK, "establish receipt session");
    /* no window yet: probe is a miss, not an error */
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q1.id, &got) == 0, "empty probe");
    /* txn a records seq 1 on COMMIT */
    CHECK(efs_txn_prepare_opid(kv, &a, &p, key, klen, &q1, &rep) == EFS_OK,
          "prep a");
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q1.id, &got) == 0,
          "pending reduce is not visible");
    CHECK(efs_txn_opid_busy(kv,key,klen,1)==EFS_ERR_BUSY,
          "pending own identity never becomes a receipt miss");
    CHECK(efs_txn_opid_busy(kv,key,klen,2)==EFS_OK,
          "independent sequence is not serialized on another pending verdict");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &p), &a, EFS_TXN_COMMIT) ==
              EFS_OK,
          "decide a");
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q1.id, &got) == 0,
          "committed receipt remains unmaterialized before resolve");
    CHECK(efs_txn_key_busy(kv, key, klen) == EFS_ERR_BUSY,
          "committed receipt absence must wait for its reduction");
    CHECK(efs_txn_resolve(kv, &a, 1, EFS_TXN_COMMIT) == EFS_OK, "resolve a");
    CHECK(efs_txn_key_busy(kv, key, klen) == EFS_OK,
          "materialized receipt key is free");
    rc = efs_meta_apply_opid_probe(kv, 1, &q1.id, &got);
    CHECK(rc == 1 && got.rc == EFS_OK && got.ino == 4242, "seq 1 recorded");
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q2.id, &got) == 0, "seq 2 new");

    /* txn b prepares seq 2; a log-path fold of seq 3 lands meanwhile */
    rep.ino = 4343;
    CHECK(efs_txn_prepare_opid(kv, &b, &p, key, klen, &q2, &rep) == EFS_OK,
          "prep b");
    CHECK(efs_txn_opid_busy(kv,key,klen,2)==EFS_ERR_BUSY &&
          efs_txn_opid_busy(kv,key,klen,3)==EFS_OK,
          "exact pending sequence only");
    cn = sizeof(cur);
    CHECK(efs_kv_get(kv, key, klen, cur, &cn) == EFS_OK, "window present");
    rep.ino = 4444;
    on = sizeof(out);
    CHECK(efs_opid_fold(cur, cn, uuid, 1, &q3, &rep, out, &on) == EFS_OK, "fold 3");
    CHECK(efs_kv_put(kv, key, klen, out, on) == EFS_OK, "log-path put");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&b, &p), &b, EFS_TXN_COMMIT) ==
              EFS_OK,
          "decide b");
    CHECK(efs_txn_resolve(kv, &b, 1, EFS_TXN_COMMIT) == EFS_OK, "resolve b");
    rc = efs_meta_apply_opid_probe(kv, 1, &q2.id, &got);
    CHECK(rc == 1 && got.ino == 4343, "seq 2 folded over the log-path window");
    rc = efs_meta_apply_opid_probe(kv, 1, &q3.id, &got);
    CHECK(rc == 1 && got.ino == 4444, "seq 3 (log path) survived the fold");
    rc = efs_meta_apply_opid_probe(kv, 1, &q1.id, &got);
    CHECK(rc == 1 && got.rc == EFS_OK, "seq 1 still answers (acked stub or cache)");

    /* ABORT leaves the window untouched */
    tid(&a, 53);
    q1.id.seq = 9;
    q1.ack=1;
    CHECK(efs_txn_prepare_opid(kv, &a, &p, key, klen, &q1, &rep) == EFS_OK,
          "prep abort");
    /* This reduction carries ACK1, so a raw miss for sequence1 is not
     * permission to run it again before the ACK materializes. */
    CHECK(efs_txn_opid_busy(kv,key,klen,1)==EFS_ERR_BUSY &&
          efs_txn_opid_busy(kv,key,klen,9)==EFS_ERR_BUSY &&
          efs_txn_opid_busy(kv,key,klen,10)==EFS_OK,
          "covering ACK and own sequence block; unrelated sequence stays free");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &p), &a, EFS_TXN_ABORT) ==
              EFS_OK,
          "decide abort");
    CHECK(efs_txn_resolve(kv, &a, 1, EFS_TXN_ABORT) == EFS_OK, "resolve abort");
    CHECK(efs_meta_apply_opid_probe(kv, 1, &q1.id, &got) == 0,
          "aborted op is not recorded");

    /* wire form: encode + apply_prepare = prepare_opid */
    tid(&b, 54);
    q1.id.seq = 10;
    efs_txn_encode_opid(pay, &q1, &rep);
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID, &b, &p, key, klen, pay,
                                sizeof(pay)) == EFS_OK,
          "apply_prepare opid");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&b, &p), &b, EFS_TXN_COMMIT) ==
              EFS_OK,
          "decide wire");
    CHECK(efs_txn_resolve(kv, &b, 1, EFS_TXN_COMMIT) == EFS_OK, "resolve wire");
    rc = efs_meta_apply_opid_probe(kv, 1, &q1.id, &got);
    CHECK(rc == 1 && got.ino == rep.ino, "wire-form record");
    /* wrong kind for the key is INVAL, not a silent no-op */
    CHECK(efs_txn_prepare_opid(kv, &b, &p, key, klen - 1, &q1, &rep) ==
              EFS_ERR_INVAL,
          "non-opid key rejected");
    efs_kv_mem_free(kv);
}

/* Model the production scan reader gate: coordinator authority may wait
 * for apply and must be requested after the scan callback has returned. */
static int receipt_scan_depth;
static int (*receipt_scan_real)(void *,const uint8_t *,uint32_t,
    int (*)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t),void *);
static int receipt_scan_guard(void *ctx,const uint8_t *p,uint32_t n,
    int (*cb)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t),void *arg)
{
    receipt_scan_depth++;
    int rc=receipt_scan_real(ctx,p,n,cb,arg);
    receipt_scan_depth--;
    return rc;
}
static int receipt_coord_checked(void *user,const struct efs_txid *t,uint32_t shard,int *decision)
{
    CHECK(receipt_scan_depth==0,"coordinator wait must run outside the KV scan reader gate");
    return coord_ok(user,t,shard,decision);
}

/* A committed receipt must be readable before background RESOLVE catches
 * up. It is still pending for apply conflict checks; this is not a new op. */
static void test_committed_pending_receipt(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    struct kvs ctx={kv,0};
    struct efs_kv_ops guarded=*kv->ops;
    receipt_scan_real=guarded.scan_prefix;guarded.scan_prefix=receipt_scan_guard;
    kv->ops=&guarded;
    struct efs_txn_parts p=two(1,2);
    struct efs_txid t,other;
    struct efs_opid_req q={.id={.client_uuid={98},.session_epoch=1,.seq=1}};
    struct efs_opid_reply rep={.rc=EFS_OK,.ino=4242,.extra=17},got;
    uint8_t key[EFS_KV_KEY_MAX];uint32_t kl=0;
    CHECK(kv!=NULL,"receipt kv");tid(&t,71);tid(&other,72);
    CHECK(efs_session_establish(kv,1,q.id.client_uuid,1)==EFS_OK,"receipt session");
    CHECK(efs_kv_key_opid(1,q.id.client_uuid,1,key,&kl)==EFS_OK,"receipt key");
    CHECK(efs_txn_prepare_opid(kv,&t,&p,key,kl,&q,&rep)==EFS_OK,"stage exact receipt");
    CHECK(efs_txn_opid_replay(kv,key,kl,1,receipt_coord_checked,&ctx,&got)==EFS_ERR_BUSY,"undecided is not an answer");
    CHECK(efs_txn_opid_replay(kv,key,kl,2,receipt_coord_checked,&ctx,&got)==0,"unrelated sequence is free");
    CHECK(efs_txn_decide(kv,efs_txn_coordinator(&t,&p),&t,EFS_TXN_COMMIT)==EFS_OK,"commit before materialization");
    for(int fail=1;fail<=3;fail++) {
        ctx.fail=fail;
        CHECK(efs_txn_opid_replay(kv,key,kl,1,receipt_coord_checked,&ctx,&got)==
              (fail==1?EFS_ERR_IO:fail==2?EFS_ERR_BUSY:EFS_ERR_NOT_PRIMARY),"fresh authority failure refuses replay");
    }
    ctx.fail=0;
    CHECK(efs_txn_opid_replay(kv,key,kl,1,receipt_coord_checked,&ctx,&got)==1 && got.seq==1 &&
          got.rc==EFS_OK && got.ino==4242 && got.extra==17,"exact committed receipt answers before resolve");
    CHECK(efs_meta_apply_opid_probe(kv,1,&q.id,&got)==0 &&
          efs_txn_opid_busy(kv,key,kl,1)==EFS_ERR_BUSY,"read did not materialize or release intent");
    CHECK(efs_txn_opid_replay(kv,key,kl,1,NULL,&ctx,&got)==EFS_ERR_INVAL,"callback required");
    q.id.seq=9;q.ack=1;
    CHECK(efs_txn_prepare_opid(kv,&other,&p,key,kl,&q,&rep)==EFS_OK,"stage covering ack");
    CHECK(efs_txn_opid_replay(kv,key,kl,1,receipt_coord_checked,&ctx,&got)==EFS_ERR_BUSY,"covering ack is not an exact receipt");
    CHECK(efs_txn_decide(kv,efs_txn_coordinator(&other,&p),&other,EFS_TXN_ABORT)==EFS_OK,"abort covering ack");
    CHECK(efs_txn_opid_replay(kv,key,kl,9,receipt_coord_checked,&ctx,&got)==EFS_ERR_BUSY,"abort still waits for removal");
    CHECK(efs_txn_resolve(kv,&other,1,EFS_TXN_ABORT)==EFS_OK,"remove aborted ack");
    CHECK(efs_txn_resolve(kv,&t,1,EFS_TXN_COMMIT)==EFS_OK,"materialize receipt normally");
    CHECK(efs_meta_apply_opid_probe(kv,1,&(struct efs_opid){.client_uuid={98},.session_epoch=1,.seq=1},&got)==1 &&
          got.ino==4242 && got.extra==17,"same exact result after materialization");
    efs_kv_mem_free(kv);
}

static void test_opid_pending_bounds(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    struct efs_txn_parts p=two(1,2);
    struct efs_opid_req q={.id={.client_uuid={99},.session_epoch=1,.seq=2}};
    struct efs_opid_reply rep={.rc=EFS_OK,.ino=42};
    struct efs_txid t;
    uint8_t key[EFS_KV_KEY_MAX],row[EFS_KV_KEY_MAX],rk[EFS_KV_KEY_MAX];uint32_t kl=0,rl=0,wl;
    struct kvs ctx={kv,0};struct efs_opid_reply got;
    CHECK(kv!=NULL,"pending bounds kv");
    CHECK(efs_session_establish(kv,1,q.id.client_uuid,1)==EFS_OK,"pending bounds session");
    CHECK(efs_kv_key_opid(1,q.id.client_uuid,1,key,&kl)==EFS_OK,"pending bounds key");
    for (unsigned i=0;i<=EFS_OPID_BITMAP_BITS;i++) {
        tid(&t,100+i);q.id.seq=2+i;
        CHECK(efs_txn_prepare_opid(kv,&t,&p,key,kl,&q,&rep)==EFS_OK,"independent pending receipt");
        CHECK(efs_txn_opid_busy(kv,key,kl,1000)==
                  (i<EFS_OPID_BITMAP_BITS?EFS_OK:EFS_ERR_BUSY),
              "receipt scan is bounded at the existing window width");
        CHECK(efs_txn_opid_replay(kv,key,kl,1000,coord_ok,&ctx,&got)==
                  (i<EFS_OPID_BITMAP_BITS?0:EFS_ERR_BUSY),"committed receipt scan has the same bound");
    }
    tid(&t,200);q.id.seq=500;
    CHECK(efs_txn_prepare_opid(kv,&t,&p,key,kl,&q,&rep)==EFS_ERR_BUSY &&
          pending_pairs(kv)==EFS_OPID_BITMAP_BITS+1,"no entry past one over the bound, and nothing written");
    efs_kv_mem_free(kv);kv=efs_kv_mem_create();ctx.kv=kv;
    CHECK(kv!=NULL && efs_session_establish(kv,1,q.id.client_uuid,1)==EFS_OK,"malformed row kv");
    wl=pending_key(row,key,kl);
    /* short; not a multiple; sequence 0; an ACK that covers its own sequence; longer than any row */
    static uint8_t bad[(EFS_OPID_BITMAP_BITS+2)*PEND_ENTRY];
    const uint32_t sizes[5]={3,PEND_ENTRY+1,PEND_ENTRY,PEND_ENTRY,sizeof(bad)};
    for(int i=0;i<5;i++) {
        memset(bad,0,sizeof(bad));
        if(i!=2){bad[23]=5;bad[31]=i==3?5:1;}
        if(i==4)for(uint32_t at=PEND_ENTRY;at<sizeof(bad);at+=PEND_ENTRY)memcpy(bad+at,bad,PEND_ENTRY);
        CHECK(efs_kv_put(kv,row,wl,bad,sizes[i])==EFS_OK &&
              efs_txn_opid_busy(kv,key,kl,1000)==EFS_ERR_PROTO &&
              efs_txn_opid_replay(kv,key,kl,1000,coord_ok,&ctx,&got)==EFS_ERR_PROTO &&
              efs_txn_prepare_opid(kv,&t,&p,key,kl,&q,&rep)==EFS_ERR_PROTO,"a malformed row is never a free identity");
    }
    CHECK(efs_kv_del(kv,row,wl)==EFS_OK,"remove malformed row");
    /* the replay's record: gone is busy, malformed is refused */
    CHECK(efs_txn_prepare_opid(kv,&t,&p,key,kl,&q,&rep)==EFS_OK &&
          efs_kv_key_reduce(key,kl,t.bytes,rk,&rl)==EFS_OK &&
          efs_kv_put(kv,rk,rl,(const uint8_t *)"bad",3)==EFS_OK &&
          efs_txn_opid_replay(kv,key,kl,500,coord_ok,&ctx,&got)==EFS_ERR_PROTO,"malformed committed receipt refused");
    CHECK(efs_kv_del(kv,rk,rl)==EFS_OK &&
          efs_txn_opid_replay(kv,key,kl,500,coord_ok,&ctx,&got)==EFS_ERR_BUSY,"a record gone under its entry is busy");
    CHECK(efs_kv_del(kv,row,wl)==EFS_OK,"clear the window");
    CHECK(efs_txn_prepare_excl(kv,&t,&p,key,kl,0,EFS_TXN_PUT,
                              (const uint8_t *)"held",4)==EFS_OK,"exclusive window intent");
    CHECK(efs_txn_opid_busy(kv,key,kl,1000)==EFS_ERR_BUSY,"exclusive window replacement blocks every identity");
    CHECK(efs_txn_opid_busy(kv,key,kl,0)==EFS_ERR_INVAL,"invalid identity refused");
    CHECK(efs_txn_opid_replay(kv,key,kl,1,coord_ok,&ctx,&got)==EFS_ERR_BUSY,"exclusive window blocks committed-read path");
    efs_kv_mem_free(kv);
}

/* A KV that checks the invariant after every mutation call: a record and its row leave and arrive in one batch. */
static struct efs_kv *paired_real;
static int paired_splits;
static void paired_check(void) { if (pending_pairs(paired_real) < 0) paired_splits++; }
static int paired_put(void *ctx, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    int rc = paired_real->ops->put(ctx, k, kl, v, vl);
    paired_check();
    return rc;
}
static int paired_del(void *ctx, const uint8_t *k, uint32_t kl)
{
    int rc = paired_real->ops->del(ctx, k, kl);
    paired_check();
    return rc;
}
static int paired_batch(void *ctx, const struct efs_kv_item *items, uint32_t n)
{
    int rc = paired_real->ops->batch(ctx, items, n);
    paired_check();
    return rc;
}

struct dump { uint8_t *p; size_t n, cap; };
static int dump_cb(void *user, const uint8_t *key, uint32_t kl, const uint8_t *val, uint32_t vl)
{
    struct dump *d = user;
    if (d->n + kl + vl + 8 > d->cap)
        return 1;
    memcpy(d->p + d->n, &kl, 4); d->n += 4;
    memcpy(d->p + d->n, key, kl); d->n += kl;
    memcpy(d->p + d->n, &vl, 4); d->n += 4;
    memcpy(d->p + d->n, val, vl); d->n += vl;
    return 0;
}

/* RESOLVE (both verdicts) and DROP, at every position of a DROP page boundary: G guards of the same transaction sit
 * in front of its three receipts. Another transaction holds an entry beside one of them. */
static void test_k218_row_with_record(void)
{
    for (int mode = 0; mode < 3; mode++)
        for (uint32_t guards = 0; guards < (mode == 2 ? 70u : 1u); guards++) {
            struct efs_kv *real = efs_kv_mem_create(), view;
            struct efs_kv_ops ops;
            struct efs_txid t, keep;
            struct efs_txn_parts p = two(1, 2);
            uint8_t key[4][EFS_KV_KEY_MAX], k[EFS_KV_KEY_MAX];
            uint32_t kl[4], n = 0;

            tid(&t, 30); tid(&keep, 31);
            paired_real = real; paired_splits = 0;
            ops = *real->ops; ops.put = paired_put; ops.del = paired_del; ops.batch = paired_batch;
            view = (struct efs_kv){.ops = &ops, .ctx = real->ctx};
            for (int w = 0; w < 5; w++) { /* t: windows 0 to 2; keep: window 3, and window 0 as sequence 8, ACK 6 */
                int at = w < 4 ? w : 0;
                struct efs_opid_req q = {.id = {.client_uuid = {(uint8_t)(at + 1)}, .session_epoch = 1,
                                                .seq = w == 4 ? 8 : 7}, .ack = w == 4 ? 6 : 0};
                struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 42};
                CHECK((w == 4 || efs_session_establish(&view, 1, q.id.client_uuid, 1) == EFS_OK) &&
                          efs_kv_key_opid(1, q.id.client_uuid, 1, key[at], &kl[at]) == EFS_OK &&
                          efs_txn_prepare_opid(&view, w < 3 ? &t : &keep, &p, key[at], kl[at], &q, &rep) == EFS_OK,
                      "receipt");
            }
            for (uint32_t i = 0; i < guards; i++)
                CHECK(efs_kv_key_inode(1, 900 + i, k, &n) == EFS_OK &&
                          efs_txn_prepare_guard(&view, &t, &p, k, n, 0) == EFS_OK, "guard");
            CHECK(pending_pairs(real) == 5, "five pending");
            if (mode == 2)
                CHECK(efs_txn_drop(&view, &t, 1) == EFS_OK, "drop");
            else
                CHECK(efs_txn_resolve(&view, &t, 1, mode ? EFS_TXN_ABORT : EFS_TXN_COMMIT) == EFS_OK, "resolve");
            CHECK(pending_pairs(real) == 2 && !paired_splits, "records and entries leave together");
            for (int w = 1; w < 3; w++)
                CHECK(efs_txn_opid_busy(real, key[w], kl[w], 7) == EFS_OK, "the sequence is free");
            CHECK(efs_txn_opid_busy(real, key[0], kl[0], 7) == EFS_OK &&
                      efs_txn_opid_busy(real, key[0], kl[0], 8) == EFS_ERR_BUSY &&
                      efs_txn_opid_busy(real, key[0], kl[0], 6) == EFS_ERR_BUSY &&
                      efs_txn_opid_busy(real, key[3], kl[3], 7) == EFS_ERR_BUSY, "another transaction's stay");
            efs_kv_mem_free(real);
        }
}

/* A record without its entry (never written by this build): RESOLVE and DROP refuse and leave the record. */
static void test_k218_record_without_entry(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 2);
    struct efs_opid_req q = {.id = {.client_uuid = {4}, .session_epoch = 1, .seq = 2}};
    struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 42};
    uint8_t key[EFS_KV_KEY_MAX], row[EFS_KV_KEY_MAX], rk[EFS_KV_KEY_MAX], v[256];
    uint32_t kl = 0, rl = 0, vn = sizeof(v);

    tid(&t, 32);
    CHECK(efs_session_establish(kv, 1, q.id.client_uuid, 1) == EFS_OK &&
              efs_kv_key_opid(1, q.id.client_uuid, 1, key, &kl) == EFS_OK &&
              efs_txn_prepare_opid(kv, &t, &p, key, kl, &q, &rep) == EFS_OK &&
              efs_kv_del(kv, row, pending_key(row, key, kl)) == EFS_OK &&
              efs_kv_key_reduce(key, kl, t.bytes, rk, &rl) == EFS_OK, "a record alone");
    CHECK(efs_txn_resolve(kv, &t, 1, EFS_TXN_COMMIT) == EFS_ERR_PROTO &&
              efs_txn_drop(kv, &t, 1) == EFS_ERR_PROTO && efs_kv_get(kv, rk, rl, v, &vn) == EFS_OK, "refused");
    efs_kv_mem_free(kv);
}

/* Several receipts of one window inside one apply scope of the on-disk store (each must see the one before): two of
 * one identity and one that covers an older sequence. Each leaves alone; the last takes the row with it. */
static void test_k218_one_scope(void)
{
    char dir[EFS_TEST_PATH];
    efs_test_path(dir, sizeof(dir), "efs-k218-scope-XXXXXX");
    CHECK(efs_test_mkdtemp(dir) != NULL, "dir");
    struct efs_kv *kv = efs_kv_lsm_open(dir, NULL);
    struct efs_txid t[3];
    struct efs_txn_parts p = two(1, 2);
    struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 42};
    uint8_t key[EFS_KV_KEY_MAX], uuid[EFS_OPID_UUID_LEN] = {5}, pay[3][EFS_TXN_REDUCE_OPID_WIRE], row[EFS_KV_KEY_MAX];
    uint8_t cursor[6] = {0xff, 0xff, 'r', 'a', 'f', 't'}, v[256];
    uint32_t kl = 0, vn = sizeof(v);
    struct efs_kv_item cur = {EFS_KV_PUT, cursor, sizeof(cursor), cursor, 1};
    static uint8_t one[8192], two_[8192];
    struct dump before = {one, 0, sizeof(one)}, after = {two_, 0, sizeof(two_)};

    CHECK(kv && efs_session_establish(kv, 1, uuid, 1) == EFS_OK &&
              efs_kv_key_opid(1, uuid, 1, key, &kl) == EFS_OK, "session");
    CHECK(efs_kv_lsm_apply_begin(kv) == EFS_OK, "scope");
    for (int i = 0; i < 3; i++) { /* sequence 5, sequence 5 again, sequence 9 with ACK 4 */
        struct efs_opid_req q = {.id = {.client_uuid = {5}, .session_epoch = 1, .seq = i < 2 ? 5 : 9},
                                 .ack = i < 2 ? 0 : 4};
        tid(&t[i], (uint8_t)(40 + i));
        efs_txn_encode_opid(pay[i], &q, &rep);
        CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID, &t[i], &p, key, kl, pay[i], sizeof(pay[i])) == EFS_OK,
              "prepare");
    }
    CHECK(efs_kv_lsm_apply_end(kv, &cur) == EFS_OK && pending_pairs(kv) == 3, "three entries");
    CHECK(efs_kv_scan(kv, dump_cb, &before) == EFS_OK &&
              efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID, &t[1], &p, key, kl, pay[1], sizeof(pay[1])) == EFS_OK &&
              pending_pairs(kv) == 3, "the same transaction again keeps one entry");
    CHECK(efs_txn_resolve(kv, &t[1], 1, EFS_TXN_ABORT) == EFS_OK && pending_pairs(kv) == 2 &&
              efs_txn_opid_busy(kv, key, kl, 5) == EFS_ERR_BUSY && efs_txn_opid_busy(kv, key, kl, 4) == EFS_ERR_BUSY,
          "the middle one leaves alone");
    CHECK(efs_kv_scan(kv, dump_cb, &after) == EFS_OK, "dump");
    CHECK(efs_kv_lsm_apply_begin(kv) == EFS_OK &&
              efs_txn_resolve(kv, &t[0], 1, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_resolve(kv, &t[2], 1, EFS_TXN_COMMIT) == EFS_OK &&
              efs_kv_lsm_apply_end(kv, &cur) == EFS_OK, "two RESOLVEs in one scope");
    CHECK(pending_pairs(kv) == 0 && efs_kv_get(kv, row, pending_key(row, key, kl), v, &vn) == EFS_ERR_NOT_FOUND &&
              efs_txn_opid_busy(kv, key, kl, 4) == EFS_OK, "no row left");
    efs_kv_lsm_close(kv);
}

/* The walk the two per-call lookups make after 1,000 resolved receipts, on the on-disk store. */
static void test_k218_resolved_walk(void)
{
    char dir[EFS_TEST_PATH];
    efs_test_path(dir, sizeof(dir), "efs-k218-walk-XXXXXX");
    CHECK(efs_test_mkdtemp(dir) != NULL, "dir");
    struct efs_kv *kv = efs_kv_lsm_open(dir, NULL);
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 2);
    struct efs_opid_req q = {.id = {.client_uuid = {6}, .session_epoch = 1}};
    struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 42}, got;
    struct kvs ctx = {kv, 0};
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    int ok = 1;

    CHECK(kv && efs_session_establish(kv, 1, q.id.client_uuid, 1) == EFS_OK &&
              efs_kv_key_opid(1, q.id.client_uuid, 1, key, &kl) == EFS_OK, "session");
    CHECK(efs_kv_lsm_sync_hold(kv) == EFS_OK, "hold");
    for (uint64_t seq = 1; seq <= 1001 && ok; seq++) {
        tid(&t, (uint8_t)seq); t.bytes[1] = (uint8_t)(seq >> 8);
        q.id.seq = seq; q.ack = seq - 1;
        ok = efs_txn_prepare_opid(kv, &t, &p, key, kl, &q, &rep) == EFS_OK;
        if (ok && seq <= 1000)
            ok = efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, EFS_TXN_COMMIT) == EFS_OK &&
                 efs_txn_resolve(kv, &t, 1, EFS_TXN_COMMIT) == EFS_OK;
    }
    CHECK(ok && efs_kv_lsm_sync_release(kv) == EFS_OK, "1000 resolved receipts and one pending");
    struct efs_kv_scan_stats s;
    efs_kv_lsm_scan_stats(NULL, 1);
    CHECK(efs_txn_opid_busy(kv, key, kl, 1001) == EFS_ERR_BUSY && efs_txn_opid_busy(kv, key, kl, 1002) == EFS_OK &&
              efs_txn_opid_busy(kv, key, kl, 500) == EFS_ERR_BUSY &&
              efs_txn_opid_replay(kv, key, kl, 1001, coord_ok, &ctx, &got) == EFS_ERR_BUSY &&
              efs_txn_opid_replay(kv, key, kl, 1002, coord_ok, &ctx, &got) == 0, "answers");
    efs_kv_lsm_scan_stats(&s, 1);
    if (s.scans || s.keys || s.tombstones)
        fprintf(stderr, "the lookups walked: scans=%llu keys=%llu deleted=%llu\n", (unsigned long long)s.scans,
                (unsigned long long)s.keys, (unsigned long long)s.tombstones);
    CHECK(!s.scans && !s.keys && !s.tombstones, "no deleted row is walked");
    efs_kv_lsm_close(kv);
}

/* A receipt more than one window past the mount's acknowledgement is logged. */
static void test_k218_dropped_receipt_logged(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    enum { slots = EFS_OPID_REPLY_CACHE };
    struct efs_txid t[slots + 1];
    struct efs_txn_parts p = two(1, 2);
    struct efs_opid_req q = {.id = {.client_uuid = {0xab, 0xcd}, .session_epoch = 1}};
    struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 42};
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    char path[EFS_TEST_PATH], said[1024] = "";

    CHECK(efs_session_establish(kv, 1, q.id.client_uuid, 1) == EFS_OK &&
              efs_kv_key_opid(1, q.id.client_uuid, 1, key, &kl) == EFS_OK, "session");
    for (int i = 0; i <= slots; i++) {
        tid(&t[i], (uint8_t)(60 + i));
        q.id.seq = (uint64_t)i + 1;
        CHECK(efs_txn_prepare_opid(kv, &t[i], &p, key, kl, &q, &rep) == EFS_OK, "receipt");
    }
    for (int i = 0; i < slots; i++)
        CHECK(efs_txn_resolve(kv, &t[i], 1, EFS_TXN_COMMIT) == EFS_OK, "recorded");
    efs_test_path(path, sizeof(path), "efs-k218-log-XXXXXX");
    int fd = efs_test_mkstemp(path), saved = dup(2);
    CHECK(fd >= 0 && saved >= 0, "capture");
    fflush(stderr);
    dup2(fd, 2);
    int rc = efs_txn_resolve(kv, &t[slots], 1, EFS_TXN_COMMIT);
    fflush(stderr);
    dup2(saved, 2);
    ssize_t n = pread(fd, said, sizeof(said) - 1, 0);
    close(fd); close(saved); unlink(path);
    char expected[128];
    snprintf(expected, sizeof(expected), "receipt not recorded: shard=1 client=abcd0000/1 seq=%d ", slots + 1);
    CHECK(rc == EFS_OK && n > 0 && strstr(said, expected),
          "the dropped receipt names the mount and the sequence");
    CHECK(efs_txn_opid_busy(kv, key, kl, 17) == EFS_OK, "and its entry is gone");
    efs_kv_mem_free(kv);
}

/* A leader change between PREPARE and RESOLVE: the row is written by the log entry, so the replica that takes over, a
 * restarted one and one built from a snapshot all hold it, and RESOLVE or DROP on any of them removes it. */
/* A plain REDUCE on a receipt window would write a record that has no pending entry, which RESOLVE and DROP then
 * refuse for good (PROTO): it is refused at PREPARE, with nothing written. */
static void test_k218_reduce_on_window(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txn_parts p = two(1, 2);
    struct efs_txid t;
    uint8_t key[EFS_KV_KEY_MAX], pay[EFS_TXN_REDUCE_WIRE];
    uint32_t kl = 0;
    uint8_t uuid[EFS_OPID_UUID_LEN] = {97};

    tid(&t, 61);
    CHECK(kv != NULL && efs_session_establish(kv, 1, uuid, 1) == EFS_OK, "reduce on window kv");
    CHECK(efs_kv_key_opid(1, uuid, 1, key, &kl) == EFS_OK, "reduce on window key");
    memset(pay, 0, sizeof(pay));
    pay[7] = 5;
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE, &t, &p, key, kl, pay, sizeof(pay)) == EFS_ERR_PROTO &&
          pending_pairs(kv) == 0, "a REDUCE on a receipt window is refused and writes no record");
    efs_kv_mem_free(kv);
}

static void tid_on(struct efs_txid *t, uint8_t from, const struct efs_txn_parts *p, uint32_t shard)
{
    for (uint8_t n = from;; n++) {
        tid(t, n);
        if (efs_txn_coordinator(t, p) == shard)
            return;
    }
}

/* The late copies of a "once" receipt PREPARE (EFS_TXN_REDUCE_OPID_ONCE) through efs_txn_apply_prepare, on the
 * coordinator's own group: after COMMIT and after ABORT it is STALE and adds no entry; with no decision row it is
 * written with its entry and a DROP removes both; past 65 pending entries it is BUSY with nothing written. */
static void test_k218_once_late_copy(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txn_parts p = two(1, 2);
    struct efs_txid t, c, a, g;
    struct efs_opid_req q = {.id = {.client_uuid = {96}, .session_epoch = 1, .seq = 1}};
    struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 7};
    uint8_t key[EFS_KV_KEY_MAX], pay[EFS_TXN_REDUCE_OPID_WIRE];
    uint32_t kl = 0, shard;

    shard = 1;
    /* the once check reads the decision row only of a transaction coordinated on the key's own group */
    tid_on(&t, 62, &p, shard); tid_on(&a, 80, &p, shard); tid_on(&g, 100, &p, shard);
    (void)c;
    CHECK(kv != NULL && efs_session_establish(kv, shard, q.id.client_uuid, 1) == EFS_OK, "late copy kv");
    CHECK(efs_kv_key_opid(shard, q.id.client_uuid, 1, key, &kl) == EFS_OK, "late copy key");
    efs_txn_encode_opid(pay, &q, &rep);
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, &t, &p, key, kl, pay, sizeof(pay)) == EFS_OK &&
          pending_pairs(kv) == 1, "the first copy is written with its entry");
    CHECK(efs_txn_decide(kv, shard, &t, EFS_TXN_COMMIT) == EFS_OK, "commit");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, &t, &p, key, kl, pay, sizeof(pay)) == EFS_ERR_STALE &&
          pending_pairs(kv) == 1, "a copy after COMMIT is stale and adds no entry");
    CHECK(efs_txn_resolve(kv, &t, shard, EFS_TXN_COMMIT) == EFS_OK && pending_pairs(kv) == 0, "resolve removes both");
    /* ABORT: the record and the entry never stay */
    q.id.seq = 2;
    efs_txn_encode_opid(pay, &q, &rep);
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, &a, &p, key, kl, pay, sizeof(pay)) == EFS_OK, "copy before ABORT");
    CHECK(efs_txn_decide(kv, shard, &a, EFS_TXN_ABORT) == EFS_OK, "abort");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, &a, &p, key, kl, pay, sizeof(pay)) == EFS_ERR_STALE &&
          pending_pairs(kv) == 1, "a copy after ABORT is stale and adds no entry");
    CHECK(efs_txn_resolve(kv, &a, shard, EFS_TXN_ABORT) == EFS_OK && pending_pairs(kv) == 0, "resolve abort");
    /* no decision row: the copy is written; recovery's DROP removes the record and the entry */
    q.id.seq = 3;
    efs_txn_encode_opid(pay, &q, &rep);
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, &g, &p, key, kl, pay, sizeof(pay)) == EFS_OK &&
          pending_pairs(kv) == 1, "with no decision row the copy writes a record and its entry");
    CHECK(efs_txn_drop(kv, &g, shard) == EFS_OK && pending_pairs(kv) == 0, "recovery drops both");
    /* past the bound: 65 pending, then the copy */
    for (unsigned i = 0; i < EFS_OPID_BITMAP_BITS + 1; i++) {
        struct efs_txid x;
        memset(&x, 0, sizeof(x));
        x.bytes[0] = 70; x.bytes[1] = (uint8_t)i;
        q.id.seq = 10 + i;
        efs_txn_encode_opid(pay, &q, &rep);
        CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID, &x, &p, key, kl, pay, sizeof(pay)) == EFS_OK, "pending to the bound");
    }
    q.id.seq = 500;
    efs_txn_encode_opid(pay, &q, &rep);
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, &g, &p, key, kl, pay, sizeof(pay)) == EFS_ERR_BUSY &&
          pending_pairs(kv) == (int)(EFS_OPID_BITMAP_BITS + 1), "the 66th once copy is busy and writes nothing");
    efs_kv_mem_free(kv);
}

static void test_k218_member_change(void)
{
    char dir[2][EFS_TEST_PATH];
    struct efs_kv *lsm[2];
    for (int i = 0; i < 2; i++) {
        efs_test_path(dir[i], sizeof(dir[i]), "efs-k218-member-XXXXXX");
        CHECK(efs_test_mkdtemp(dir[i]) != NULL, "dir");
        lsm[i] = efs_kv_lsm_open(dir[i], NULL);
        CHECK(lsm[i] != NULL, "store");
    }
    struct efs_kv *old = lsm[0], *next = efs_kv_mem_create();
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 1);
    struct efs_opid_req q = {.id = {.client_uuid = {8}, .session_epoch = 1, .seq = 3}, .ack = 2};
    struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 42}, got;
    uint8_t key[EFS_KV_KEY_MAX], pay[EFS_TXN_REDUCE_OPID_WIRE];
    uint32_t kl = 0;

    tid(&t, 50);
    efs_txn_encode_opid(pay, &q, &rep);
    CHECK(efs_kv_key_opid(1, q.id.client_uuid, 1, key, &kl) == EFS_OK, "key");
    struct efs_kv *replica[2] = {old, next};
    for (int i = 0; i < 2; i++) /* the same entries on both */
        CHECK(efs_session_establish(replica[i], 1, q.id.client_uuid, 1) == EFS_OK &&
                  efs_txn_apply_prepare(replica[i], EFS_TXN_REDUCE_OPID_ONCE, &t, &p, key, kl, pay, sizeof(pay)) ==
                      EFS_OK, "PREPARE applied");
    struct kvs ctx = {next, 0};
    CHECK(pending_pairs(next) == 1 && efs_txn_opid_busy(next, key, kl, 3) == EFS_ERR_BUSY &&
              efs_txn_opid_replay(next, key, kl, 3, coord_ok, &ctx, &got) == EFS_ERR_BUSY &&
              efs_txn_opid_busy(next, key, kl, 2) == EFS_ERR_BUSY,
          "the new leader refuses a resend while undecided, and the sequence it covers");
    CHECK(efs_txn_decide(next, 1, &t, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_opid_replay(next, key, kl, 3, coord_ok, &ctx, &got) == 1 && got.ino == 42,
          "and replays the committed verdict");
    CHECK(efs_txn_resolve(next, &t, 1, EFS_TXN_COMMIT) == EFS_OK && pending_pairs(next) == 0 &&
              efs_txn_opid_busy(next, key, kl, 3) == EFS_OK &&
              efs_meta_apply_opid_probe(next, 1, &q.id, &got) == 1, "its RESOLVE removes the entry");

    efs_kv_lsm_close(old);
    old = efs_kv_lsm_open(dir[0], NULL);
    CHECK(old && pending_pairs(old) == 1 && efs_txn_opid_busy(old, key, kl, 2) == EFS_ERR_BUSY, "after a restart");
    uint8_t *data = NULL;
    uint32_t len = 0;
    CHECK(efs_kv_group_export(old, (uint8_t)efs_raft_shard_group(1), 1u << 20, &data, &len) == EFS_OK &&
              efs_kv_group_import(lsm[1], (uint8_t)efs_raft_shard_group(1), data, len) == EFS_OK, "snapshot");
    free(data);
    CHECK(pending_pairs(lsm[1]) == 1 && efs_txn_opid_busy(lsm[1], key, kl, 2) == EFS_ERR_BUSY, "snapshot holds both");
    CHECK(efs_txn_drop(lsm[1], &t, 1) == EFS_OK && pending_pairs(lsm[1]) == 0 &&
              efs_txn_opid_busy(lsm[1], key, kl, 3) == EFS_OK, "recovery drops both");
    efs_kv_lsm_close(old);
    efs_kv_lsm_close(lsm[1]);
    efs_kv_mem_free(next);
}

static int fail_pair_batch(void *ctx, const struct efs_kv_item *items, uint32_t n)
{
    (void)ctx;
    CHECK(n == 2 && items[0].key[2] == EFS_KV_KIND_INTENT &&
              items[1].key[2] == EFS_KV_KIND_INTENT,
          "pair uses one bounded atomic intent batch");
    return EFS_ERR_IO;
}

static void test_atomic_prepare_pair(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t, other;
    struct efs_txn_parts p = two(1, 2);
    struct efs_txn_value_cas q[2];
    uint8_t keys[2][EFS_KV_KEY_MAX], value[64] = {0};
    uint32_t kl[2] = {0};
    tid(&t, 66); tid(&other, 67);
    CHECK(efs_kv_key_lane(1, 4242, 1, 0, keys[0], &kl[0]) == EFS_OK,
          "pair stamp key");
    memcpy(keys[1], keys[0], kl[0]); kl[1] = kl[0];
    keys[1][2] = EFS_KV_KIND_CONTENT_FENCE;
    for (unsigned i = 0; i < 2; ++i)
        q[i] = (struct efs_txn_value_cas){keys[i], kl[i], NULL, EFS_TXN_ABSENT,
                                          EFS_TXN_PUT, value, sizeof(value)};
    CHECK(efs_txn_prepare_excl_value(kv, &other, &p, keys[1], kl[1], NULL,
              EFS_TXN_ABSENT, EFS_TXN_PUT, value, sizeof(value)) == EFS_OK,
          "second key held by another transaction");
    CHECK(efs_txn_prepare_excl_pair(kv, &t, &p, q, 2) == EFS_ERR_BUSY &&
              efs_txn_key_exclusive(kv, keys[0], kl[0]) == EFS_OK,
          "second-key conflict cannot strand a first-key intent");
    CHECK(efs_txn_resolve(kv, &other, 1, EFS_TXN_ABORT) == EFS_OK,
          "release pair conflict");
    {
        const struct efs_kv_ops *original = kv->ops;
        struct efs_kv_ops fault = *original;
        fault.batch = fail_pair_batch; kv->ops = &fault;
        CHECK(efs_txn_prepare_excl_pair(kv, &t, &p, q, 2) == EFS_ERR_IO,
              "atomic pair storage failure propagated");
        kv->ops = original;
        CHECK(efs_txn_key_exclusive(kv, keys[0], kl[0]) == EFS_OK &&
                  efs_txn_key_exclusive(kv, keys[1], kl[1]) == EFS_OK,
              "failed pair storage leaves both keys unlocked");
    }
    q[1].expected_len = 0;
    CHECK(efs_txn_prepare_excl_pair(kv, &t, &p, q, 2) == EFS_ERR_STALE &&
              efs_txn_key_exclusive(kv, keys[0], kl[0]) == EFS_OK,
          "second-key stale predicate leaves first key unlocked");
    q[1].expected_len = EFS_TXN_ABSENT;
    CHECK(efs_txn_prepare_excl_pair(kv, &t, &p, q, 2) == EFS_OK,
          "prepare stamp/history pair");
    {
        const struct efs_kv_ops *original = kv->ops;
        struct efs_kv_ops fault = *original;
        fault.batch = fail_pair_batch; kv->ops = &fault;
        CHECK(efs_txn_prepare_excl_pair(kv, &t, &p, q, 2) == EFS_OK,
              "matching pair replay requires no write");
        kv->ops = original;
    }
    CHECK(efs_txn_key_exclusive(kv, keys[0], kl[0]) == EFS_ERR_BUSY &&
              efs_txn_key_exclusive(kv, keys[1], kl[1]) == EFS_ERR_BUSY,
          "both pair keys held until resolution");
    CHECK(efs_txn_resolve(kv, &t, 1, EFS_TXN_ABORT) == EFS_OK,
          "pair abort releases both keys");
    q[1] = q[0];
    CHECK(efs_txn_prepare_excl_pair(kv, &t, &p, q, 2) == EFS_ERR_INVAL &&
              efs_txn_key_exclusive(kv, keys[0], kl[0]) == EFS_OK,
          "duplicate pair key rejected without installing intent");
    efs_kv_mem_free(kv);
}

static void test_atomic_prepare_triple_bounds(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t;
    struct efs_txn_parts parts = two(1, 2);
    struct efs_txn_value_cas q[3];
    uint8_t keys[3][EFS_KV_KEY_MAX], value[1] = {1};
    uint32_t lens[3] = {0};
    tid(&t, 68);
    for (uint8_t i = 0; i < 3; ++i) {
        CHECK(efs_kv_key_lane(1, 4242, 1, i, keys[i], &lens[i]) == EFS_OK,
              "triple test keys");
        q[i] = (struct efs_txn_value_cas){keys[i], lens[i], NULL, EFS_TXN_ABSENT,
                                          EFS_TXN_PUT, value, sizeof(value)};
    }
    q[2] = q[1];
    CHECK(efs_txn_prepare_excl_batch(kv, &t, &parts, q, 3) == EFS_ERR_INVAL &&
              efs_txn_key_exclusive(kv, keys[0], lens[0]) == EFS_OK &&
              efs_txn_key_exclusive(kv, keys[1], lens[1]) == EFS_OK,
          "duplicate second/third key cannot install earlier intents");
    q[2] = (struct efs_txn_value_cas){keys[2], lens[2], NULL, EFS_TXN_ABSENT,
                                     EFS_TXN_PUT, value, sizeof(value)};
    q[2].expected_len = 0;
    CHECK(efs_txn_prepare_excl_batch(kv, &t, &parts, q, 3) == EFS_ERR_STALE &&
              efs_txn_key_exclusive(kv, keys[0], lens[0]) == EFS_OK &&
              efs_txn_key_exclusive(kv, keys[1], lens[1]) == EFS_OK,
          "third-key predicate failure leaves earlier keys unlocked");
    q[2].expected_len = EFS_TXN_ABSENT;
    CHECK(efs_txn_prepare_excl_pair(kv, &t, &parts, q, 3) == EFS_ERR_INVAL &&
              efs_txn_prepare_excl_batch(kv, &t, &parts, q, 4) == EFS_ERR_INVAL,
          "pair and bounded triple keep their distinct limits");
    CHECK(efs_txn_prepare_excl_batch(kv, &t, &parts, q, 3) == EFS_OK &&
              efs_txn_prepare_excl_batch(kv, &t, &parts, q, 3) == EFS_OK,
          "triple PREPARE and matching replay succeed");
    CHECK(efs_txn_resolve(kv, &t, 1, EFS_TXN_ABORT) == EFS_OK,
          "triple abort releases all holds");
    for (uint8_t i = 0; i < 3; ++i)
        CHECK(efs_txn_key_exclusive(kv, keys[i], lens[i]) == EFS_OK,
              "triple cleanup leaves every key unlocked");
    efs_kv_mem_free(kv);
}

static void test_exact_value_prepare(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b;
    struct efs_txn_parts p = two(1, 2), changed;
    uint8_t key[EFS_KV_KEY_MAX], before[64] = {0}, newer[64] = {0};
    uint8_t replacement[64] = {0}, out[64], wire[9 + 2 * EFS_TXN_VALUE_MAX];
    uint32_t kl = 0, n, wn = 0;
    uint64_t ver = 99;
    tid(&a, 60); tid(&b, 61);
    newer[24] = 1; replacement[32] = 2;
    CHECK(efs_kv_key_lane(1, 4242, 1, 0, key, &kl) == EFS_OK, "value lane key");
    CHECK(efs_kv_put(kv, key, kl, before, sizeof(before)) == EFS_OK, "value old lane");
    CHECK(efs_kv_put(kv, key, kl, newer, sizeof(newer)) == EFS_OK,
          "unversioned publication after leader read");
    CHECK(efs_txn_ver_get(kv, key, kl, &ver) == EFS_OK && !ver,
          "publication did not change version sidecar");
    CHECK(efs_txn_prepare_excl_value(kv, &a, &p, key, kl, before, sizeof(before),
              EFS_TXN_PUT, replacement, sizeof(replacement)) == EFS_ERR_STALE,
          "exact-value prepare rejects unversioned publication race");
    CHECK(efs_txn_key_busy(kv, key, kl) == EFS_OK, "stale prepare leaves no intent");
    CHECK(efs_txn_encode_excl_value(wire, sizeof(wire), &wn, newer, sizeof(newer),
              EFS_TXN_PUT, replacement, sizeof(replacement)) == EFS_OK,
          "encode exact-value prepare");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &a, &p, key, kl,
                                wire, wn) == EFS_OK, "wire exact prepare");
    CHECK(efs_txn_prepare_excl_value(kv, &b, &p, key, kl, newer, sizeof(newer),
              EFS_TXN_PUT, replacement, sizeof(replacement)) == EFS_ERR_BUSY,
          "another coordinator cannot steal prepared row");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &a, &p, key, kl,
                                wire, wn) == EFS_OK, "matching prepared retry");
    replacement[0] = 7;
    CHECK(efs_txn_prepare_excl_value(kv, &a, &p, key, kl, newer, sizeof(newer),
              EFS_TXN_PUT, replacement, sizeof(replacement)) == EFS_ERR_STALE,
          "same txid cannot change replacement");
    replacement[0] = 0;
    changed = p; changed.shard[1] = 3;
    CHECK(efs_txn_prepare_excl_value(kv, &a, &changed, key, kl, newer, sizeof(newer),
              EFS_TXN_PUT, replacement, sizeof(replacement)) == EFS_ERR_STALE,
          "same txid cannot change participants");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &p), &a, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(kv, &a, 1, EFS_TXN_ABORT) == EFS_OK,
          "abort prepared exact-value operation");
    n = sizeof(out);
    CHECK(efs_kv_get(kv, key, kl, out, &n) == EFS_OK &&
              n == sizeof(newer) && !memcmp(out, newer, n),
          "abort preserves intervening publication");
    /* Absence and an existing empty value are distinct predicates. */
    CHECK(efs_kv_put(kv, key, kl, NULL, 0) == EFS_OK, "empty existing value");
    CHECK(efs_txn_prepare_excl_value(kv, &b, &p, key, kl, NULL, EFS_TXN_ABSENT,
              EFS_TXN_PUT, replacement, sizeof(replacement)) == EFS_ERR_STALE,
          "absent predicate rejects existing empty value");
    CHECK(efs_txn_prepare_excl_value(kv, &b, &p, key, kl, NULL, 0,
              EFS_TXN_DEL, NULL, 0) == EFS_OK, "empty predicate accepts empty value");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&b, &p), &b, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_resolve(kv, &b, 1, EFS_TXN_COMMIT) == EFS_OK,
          "exact-value delete resolves");
    n = sizeof(out);
    CHECK(efs_kv_get(kv, key, kl, out, &n) == EFS_ERR_NOT_FOUND, "delete absent");
    efs_kv_mem_free(kv);
}

struct snapshot_copy { struct efs_kv *to; int rc; };
static int copy_record(void *user, const uint8_t *key, uint32_t kl,
                        const uint8_t *value, uint32_t vl)
{
    struct snapshot_copy *copy = user;
    copy->rc = efs_kv_put(copy->to, key, kl, value, vl);
    return copy->rc != EFS_OK;
}

/* K121 stage 2: the decision record as one KV item (efs_txn_decision_item): absent gives an
 * item that writes the record, present gives the verdict and no item, and a decision written
 * through the item is the one efs_txn_decide_parts and the readers see. */
static void test_decision_item(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t, u;
    struct efs_txn_parts p = two(2, 5);
    struct efs_kv_item it;
    uint8_t key[EFS_KV_KEY_MAX], val[EFS_TXN_DECISION_LIVE_MAX];
    int have = 9, d = 0;

    CHECK(kv != NULL, "kv");
    tid(&t, 41);
    tid(&u, 42);
    CHECK(efs_txn_decision_item(kv, 2, &t, &p, EFS_TXN_COMMIT, &it, key, val, &have) == EFS_OK &&
              have == 0 && it.op == EFS_KV_PUT && it.klen > 0 && it.vlen == 2 + 4 * p.n &&
              it.val[0] == EFS_TXN_COMMIT && it.val[1] == p.n,
          "an undecided transaction gives the COMMIT item with its participants");
    CHECK(efs_txn_decision_get(kv, 2, &t, &d) == EFS_ERR_NOT_FOUND, "building the item writes nothing");
    CHECK(efs_kv_batch(kv, &it, 1) == EFS_OK &&
              efs_txn_decision_get(kv, 2, &t, &d) == EFS_OK && d == EFS_TXN_COMMIT,
          "the item written in a batch is the decision");
    CHECK(efs_txn_decision_item(kv, 2, &t, &p, EFS_TXN_COMMIT, &it, key, val, &have) == EFS_OK &&
              have == EFS_TXN_COMMIT, "decided: the verdict, no item");
    CHECK(efs_txn_decision_item(kv, 2, &t, &p, EFS_TXN_ABORT, &it, key, val, &have) == EFS_OK &&
              have == EFS_TXN_COMMIT, "a different wish still reports the recorded verdict");
    CHECK(efs_txn_decide_parts(kv, 2, &t, &p, EFS_TXN_ABORT) == EFS_ERR_PROTO &&
              efs_txn_decide_parts(kv, 2, &t, &p, EFS_TXN_COMMIT) == EFS_OK,
          "decide_parts: same verdict idempotent, other verdict PROTO");
    CHECK(efs_txn_decision_item(kv, 2, &u, &p, 7, &it, key, val, &have) == EFS_ERR_INVAL &&
              efs_txn_decision_item(kv, 2, &u, NULL, EFS_TXN_ABORT, &it, key, val, &have) == EFS_OK &&
              have == 0 && it.vlen == 2, "bad verdict refused; no participants is two bytes");
    efs_kv_mem_free(kv);
}

static void test_guard_value_prepare(void)
{
    /* K129 round 3: a shared exact-value guard. Many transactions hold it at
     * once (a session's appends and REPORT retires), a differing row is STALE,
     * an exclusive intent excludes it and it excludes an exclusive prepare. */
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b, c, f;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX], row[16] = {1, 2, 3, 4}, other[16] = {9}, wire[4 + 16];
    uint32_t kl = 0;
    tid(&a, 70); tid(&b, 71); tid(&c, 72); tid(&f, 73);
    CHECK(efs_kv_key_lane(1, 5151, 1, 0, key, &kl) == EFS_OK, "guard value key");
    CHECK(efs_kv_put(kv, key, kl, row, sizeof(row)) == EFS_OK, "guard value row");
    CHECK(efs_txn_prepare_guard_value(kv, &a, &p, key, kl, other, sizeof(other)) == EFS_ERR_STALE,
          "guard value: a different row is STALE");
    CHECK(efs_txn_prepare_guard_value(kv, &a, &p, key, kl, row, sizeof(row)) == EFS_OK,
          "guard value: first holder");
    CHECK(efs_txn_prepare_guard_value(kv, &b, &p, key, kl, row, sizeof(row)) == EFS_OK,
          "guard value: second holder at the same time");
    wire[0] = wire[1] = wire[2] = 0; wire[3] = sizeof(row); memcpy(wire + 4, row, sizeof(row));
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_GUARD_VALUE, &c, &p, key, kl, wire, sizeof(wire)) == EFS_OK,
          "guard value: third holder through the wire kind");
    CHECK(efs_txn_prepare_excl_value(kv, &f, &p, key, kl, row, sizeof(row), EFS_TXN_PUT, row,
              sizeof(row)) == EFS_ERR_BUSY, "guard value: a fence waits for the holders");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&a, &p), &a, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_resolve(kv, &a, 1, EFS_TXN_COMMIT) == EFS_OK, "first holder commits");
    CHECK(efs_txn_prepare_excl_value(kv, &f, &p, key, kl, row, sizeof(row), EFS_TXN_PUT, row,
              sizeof(row)) == EFS_ERR_BUSY, "guard value: still held by the others");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&b, &p), &b, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(kv, &b, 1, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_decide(kv, efs_txn_coordinator(&c, &p), &c, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_resolve(kv, &c, 1, EFS_TXN_COMMIT) == EFS_OK, "other holders end");
    CHECK(efs_txn_prepare_excl_value(kv, &f, &p, key, kl, row, sizeof(row), EFS_TXN_PUT, row,
              sizeof(row)) == EFS_OK, "guard value: a fence passes once every holder ended");
    CHECK(efs_txn_prepare_guard_value(kv, &a, &p, key, kl, row, sizeof(row)) == EFS_ERR_BUSY,
          "guard value: refused while an exclusive intent stands");
    efs_kv_mem_free(kv);
}

/* K205: a PREPARE that may be sent twice. In the coordinator's group a verdict refuses a later copy; the other group
 * takes only a lane row whose sequence or append-bar counter rises, so a copy after COMMIT no longer matches. */
static void test_once_value_prepare(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b, c;
    struct efs_txn_parts p = two(1, 2);
    uint8_t receipt[EFS_KV_KEY_MAX], owner[EFS_KV_KEY_MAX], uuid[EFS_OPID_UUID_LEN] = {7};
    uint32_t cl = 0, ol = 0;
    uint8_t mine[EFS_KV_KEY_MAX], held[EFS_KV_KEY_MAX], far[EFS_KV_KEY_MAX], absent[EFS_KV_KEY_MAX], ino[EFS_KV_KEY_MAX];
    uint8_t row[EFS_META_LANE_BYTES] = {0}, next[EFS_META_LANE_BYTES] = {0}, none[EFS_META_LANE_BYTES] = {0};
    uint8_t up[9 + 2 * EFS_META_LANE_BYTES], same[sizeof(up)], fresh[sizeof(up)], zero[sizeof(up)];
    uint8_t guard[4 + EFS_META_LANE_BYTES] = {0};
    uint32_t ml = 0, hl = 0, fl = 0, al = 0, il = 0, un = 0, sn = 0, rn = 0, zn = 0, coord, other, n;

    tid(&a, 80);
    coord = efs_txn_coordinator(&a, &p);
    other = 3 - coord;
    for (n = 81, tid(&b, (uint8_t)n); n < 255 && efs_txn_coordinator(&b, &p) != coord; )
        tid(&b, (uint8_t)++n);
    row[31] = 1; next[31] = 2; /* seq, big-endian at byte 24 */
    CHECK(efs_txn_coordinator(&b, &p) == coord &&
              efs_kv_key_lane(coord, 6161, 1, 0, mine, &ml) == EFS_OK &&
              efs_kv_key_lane(coord, 6161, 1, 1, held, &hl) == EFS_OK &&
              efs_kv_key_lane(other, 6161, 1, 2, far, &fl) == EFS_OK &&
              efs_kv_key_lane(other, 6161, 1, 3, absent, &al) == EFS_OK &&
              efs_kv_key_inode(other, 6161, ino, &il) == EFS_OK, "once keys");
    CHECK(efs_kv_put(kv, mine, ml, row, sizeof(row)) == EFS_OK && efs_kv_put(kv, held, hl, row, sizeof(row)) == EFS_OK &&
              efs_kv_put(kv, far, fl, row, sizeof(row)) == EFS_OK && efs_kv_put(kv, ino, il, row, sizeof(row)) == EFS_OK,
          "once rows");
    CHECK(efs_kv_key_opid(coord, uuid, 1, receipt, &cl) == EFS_OK &&
              efs_kv_key_sess_local(coord, uuid, owner, &ol) == EFS_OK &&
              efs_kv_put(kv, owner, ol, row, sizeof(row)) == EFS_OK, "once receipt and owner keys");
    CHECK(efs_txn_encode_excl_value(up, sizeof(up), &un, row, sizeof(row), EFS_TXN_PUT, next, sizeof(next)) == EFS_OK &&
              efs_txn_encode_excl_value(same, sizeof(same), &sn, row, sizeof(row), EFS_TXN_PUT, row, sizeof(row)) == EFS_OK &&
              efs_txn_encode_excl_value(fresh, sizeof(fresh), &rn, NULL, EFS_TXN_ABSENT, EFS_TXN_PUT, next, sizeof(next)) == EFS_OK &&
              efs_txn_encode_excl_value(zero, sizeof(zero), &zn, NULL, EFS_TXN_ABSENT, EFS_TXN_PUT, none, sizeof(none)) == EFS_OK,
          "once payloads");
    guard[3] = sizeof(row); memcpy(guard + 4, row, sizeof(row));
#define ONCE(t, k, kl, pay, len) efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE_ONCE, t, &p, k, kl, pay, len)
#define HOLD(t, k, kl) efs_txn_apply_prepare(kv, EFS_TXN_GUARD_VALUE_ONCE, t, &p, k, kl, guard, sizeof(guard))
    CHECK(ONCE(&a, mine, ml, up, un) == EFS_OK && ONCE(&a, mine, ml, up, un) == EFS_OK,
          "once: both copies before the verdict");
    CHECK(HOLD(&a, held, hl) == EFS_OK && HOLD(&a, held, hl) == EFS_OK, "once guard: both copies");
    CHECK(ONCE(&a, far, fl, up, un) == EFS_OK && ONCE(&a, far, fl, up, un) == EFS_OK, "once: other group's lane");
    CHECK(ONCE(&a, absent, al, fresh, rn) == EFS_OK, "once: other group's lane with no row yet");
    /* utimens()'s other two rows on the coordinator's shard: the op-id receipt (absent before) and the session owner
     * row (guarded). After ABORT their images still match, so only the verdict refuses a late copy. */
    CHECK(ONCE(&a, receipt, cl, fresh, rn) == EFS_OK && HOLD(&a, owner, ol) == EFS_OK, "once: receipt and owner row");
    CHECK(ONCE(&b, far, fl, same, sn) == EFS_ERR_PROTO, "once: other group, sequence does not rise");
    CHECK(ONCE(&b, absent, al, zero, zn) == EFS_ERR_PROTO, "once: other group, new row with sequence 0");
    CHECK(ONCE(&b, ino, il, up, un) == EFS_ERR_PROTO, "once: other group, not a lane row");
    CHECK(HOLD(&b, far, fl) == EFS_ERR_PROTO, "once guard: other group");
    {
        /* seq ends at byte 31, the append-bar counter at byte 95. Neither may fall; one of them must rise. */
        static const struct { uint8_t seq, bar; uint32_t len; int want; const char *what; } c2[] = {
            {6, 4, EFS_META_LANE_BYTES, EFS_ERR_PROTO, "once: sequence rises, bar counter falls"},
            {4, 6, EFS_META_LANE_BYTES, EFS_ERR_PROTO, "once: bar counter rises, sequence falls"},
            {5, 6, 88, EFS_ERR_PROTO, "once: an 88-byte captured lane row"},
            {5, 6, EFS_META_LANE_BYTES, EFS_OK, "once: only the bar counter rises"},
        };
        uint8_t barred[EFS_KV_KEY_MAX], old[EFS_META_LANE_BYTES] = {0}, new[EFS_META_LANE_BYTES] = {0};
        uint8_t pay[9 + 2 * EFS_META_LANE_BYTES];
        uint32_t bl = 0, pn = 0;
        old[31] = 5; old[95] = 5;
        CHECK(efs_kv_key_lane(other, 6161, 1, 4, barred, &bl) == EFS_OK &&
                  efs_kv_put(kv, barred, bl, old, sizeof(old)) == EFS_OK, "once: barred lane row");
        for (unsigned i = 0; i < sizeof(c2) / sizeof(c2[0]); i++) {
            new[31] = c2[i].seq; new[95] = c2[i].bar;
            CHECK(efs_txn_encode_excl_value(pay, sizeof(pay), &pn, old, c2[i].len, EFS_TXN_PUT, new, sizeof(new)) ==
                      EFS_OK && ONCE(&b, barred, bl, pay, pn) == c2[i].want, c2[i].what);
        }
        CHECK(efs_txn_resolve(kv, &b, other, EFS_TXN_ABORT) == EFS_OK, "once: drop the bar-counter intent");
    }
    CHECK(efs_txn_decide(kv, coord, &a, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(kv, &a, coord, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(kv, &a, other, EFS_TXN_ABORT) == EFS_OK, "once: abort");
    CHECK(ONCE(&a, mine, ml, up, un) == EFS_ERR_STALE && HOLD(&a, held, hl) == EFS_ERR_STALE,
          "once: a late copy after ABORT is refused");
    CHECK(ONCE(&a, receipt, cl, fresh, rn) == EFS_ERR_STALE && HOLD(&a, owner, ol) == EFS_ERR_STALE,
          "once: late receipt and owner-row copies after ABORT are refused");
    CHECK(efs_txn_key_busy(kv, mine, ml) == EFS_OK && efs_txn_key_busy(kv, held, hl) == EFS_OK &&
              efs_txn_key_busy(kv, receipt, cl) == EFS_OK,
          "once: the refused copy leaves no intent");
    tid(&c, 250);
    CHECK(efs_txn_prepare_excl_value(kv, &c, &p, owner, ol, row, sizeof(row), EFS_TXN_PUT, next, sizeof(next)) ==
              EFS_OK && efs_txn_decide(kv, efs_txn_coordinator(&c, &p), &c, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(kv, &c, coord, EFS_TXN_ABORT) == EFS_OK,
          "once: the refused guard leaves the owner row free for a writer");
    /* The other group cannot read the verdict: this copy writes an intent that its coordinator or recovery drops. */
    CHECK(ONCE(&a, far, fl, up, un) == EFS_OK && efs_txn_resolve(kv, &a, other, EFS_TXN_ABORT) == EFS_OK,
          "once: late copy in the other group");
    CHECK(ONCE(&b, mine, ml, up, un) == EFS_OK && ONCE(&b, far, fl, up, un) == EFS_OK &&
              efs_txn_decide(kv, coord, &b, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_resolve(kv, &b, coord, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_resolve(kv, &b, other, EFS_TXN_COMMIT) == EFS_OK, "once: commit");
    CHECK(ONCE(&b, mine, ml, up, un) == EFS_ERR_STALE && ONCE(&b, far, fl, up, un) == EFS_ERR_STALE &&
              efs_txn_key_busy(kv, mine, ml) == EFS_OK && efs_txn_key_busy(kv, far, fl) == EFS_OK,
          "once: a late copy after COMMIT is refused in both groups");
    /* Both rows still hold the bytes a copy captured, so after COMMIT too only the verdict refuses it. */
    CHECK(ONCE(&b, receipt, cl, fresh, rn) == EFS_ERR_STALE && HOLD(&b, owner, ol) == EFS_ERR_STALE &&
              efs_txn_key_busy(kv, receipt, cl) == EFS_OK,
          "once: late receipt and owner-row copies after COMMIT are refused");
#undef ONCE
#undef HOLD
    /* "The coordinator's group" is the Raft group, not the coordinator's shard: shard 3 is in shard 1's. A row there
     * takes any "once" image, and a guard, until the verdict, and refuses both after it. */
    struct efs_txn_parts q = {.n = 3, .shard = {1, 2, 3}};
    uint8_t near[EFS_KV_KEY_MAX];
    uint32_t nl = 0;
    for (n = 100, tid(&c, (uint8_t)n); n < 249 && efs_txn_coordinator(&c, &q) != 1; )
        tid(&c, (uint8_t)++n);
    CHECK(efs_txn_coordinator(&c, &q) == 1 && efs_raft_shard_group(1) == efs_raft_shard_group(3) &&
              efs_kv_key_inode(3, 6162, near, &nl) == EFS_OK && efs_kv_put(kv, near, nl, row, sizeof(row)) == EFS_OK,
          "once: a second shard of the coordinator's group");
    for (int after = 0; after < 2; after++) {
        int want = after ? EFS_ERR_STALE : EFS_OK;
        CHECK(efs_txn_apply_prepare(kv, EFS_TXN_GUARD_VALUE_ONCE, &c, &q, near, nl, guard, sizeof(guard)) == want,
              "once guard: the group's other shard, before and after the verdict");
        CHECK(efs_txn_resolve(kv, &c, 3, EFS_TXN_ABORT) == EFS_OK, "once: drop the guard");
        CHECK(efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE_ONCE, &c, &q, near, nl, up, un) == want,
              "once: the group's other shard, before and after the verdict");
        CHECK(efs_txn_decide(kv, 1, &c, EFS_TXN_ABORT) == EFS_OK &&
                  efs_txn_resolve(kv, &c, 3, EFS_TXN_ABORT) == EFS_OK &&
                  efs_txn_key_busy(kv, near, nl) == EFS_OK, "once: aborted, no intent");
    }
    efs_kv_mem_free(kv);
}

/* K218: the utimens() receipt (kind 16). Pending ones of one window do not refuse each other; a late copy is refused
 * after the verdict; a fenced session prepares none. */
static void test_once_receipt(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid a, b, c;
    struct efs_txn_parts p = two(1, 2);
    struct efs_opid_req q = {.id = {.session_epoch = 1}};
    struct efs_opid_reply rep = {.rc = EFS_OK, .ino = 4242}, got;
    uint8_t window[EFS_KV_KEY_MAX], far[EFS_KV_KEY_MAX], owner[EFS_KV_KEY_MAX], row[EFS_KV_KEY_MAX + 256];
    uint8_t guard[4 + 256], first[EFS_TXN_REDUCE_OPID_WIRE], second[sizeof(first)], third[sizeof(first)];
    uint32_t wl = 0, fl = 0, ol = 0, rn = 256, coord, n;

    tid(&a, 90);
    coord = efs_txn_coordinator(&a, &p);
    for (n = 91, tid(&b, (uint8_t)n); n < 200 && efs_txn_coordinator(&b, &p) != coord; )
        tid(&b, (uint8_t)++n);
    for (n++, tid(&c, (uint8_t)n); n < 255 && efs_txn_coordinator(&c, &p) != coord; )
        tid(&c, (uint8_t)++n);
    q.id.client_uuid[0] = 9;
    CHECK(efs_txn_coordinator(&b, &p) == coord && efs_txn_coordinator(&c, &p) == coord &&
              efs_raft_shard_group(coord) != efs_raft_shard_group(3 - coord) &&
              efs_session_establish(kv, coord, q.id.client_uuid, 1) == EFS_OK &&
              efs_kv_key_opid(coord, q.id.client_uuid, 1, window, &wl) == EFS_OK &&
              efs_kv_key_opid(3 - coord, q.id.client_uuid, 1, far, &fl) == EFS_OK &&
              efs_kv_key_sess_local(coord, q.id.client_uuid, owner, &ol) == EFS_OK &&
              efs_kv_get(kv, owner, ol, row, &rn) == EFS_OK, "once receipt: session and keys");
    guard[0] = guard[1] = 0; guard[2] = (uint8_t)(rn >> 8); guard[3] = (uint8_t)rn; memcpy(guard + 4, row, rn);
    q.id.seq = 1; efs_txn_encode_opid(first, &q, &rep);
    q.id.seq = 2; efs_txn_encode_opid(second, &q, &rep);
    q.id.seq = 3; efs_txn_encode_opid(third, &q, &rep);
#define RECEIPT(t, pay) efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, t, &p, window, wl, pay, sizeof(first))
#define OWNER(t) efs_txn_apply_prepare(kv, EFS_TXN_GUARD_VALUE_ONCE, t, &p, owner, ol, guard, 4 + rn)
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, &a, &p, far, fl, first, sizeof(first)) == EFS_ERR_PROTO,
          "once receipt: a window outside the coordinator's group");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_REDUCE_OPID_ONCE, &a, &p, window, wl, first, sizeof(first) - 1) ==
              EFS_ERR_PROTO, "once receipt: short payload");
    /* the host's order is owner row then receipt; both orders must stand, they share one guard record */
    CHECK(OWNER(&a) == EFS_OK && RECEIPT(&a, first) == EFS_OK && RECEIPT(&a, first) == EFS_OK && OWNER(&a) == EFS_OK,
          "once receipt: both copies before the verdict");
    CHECK(RECEIPT(&b, second) == EFS_OK && OWNER(&b) == EFS_OK && RECEIPT(&c, third) == EFS_OK && OWNER(&c) == EFS_OK,
          "once receipt: pending receipts of one window do not refuse each other");
    CHECK(efs_txn_opid_busy(kv, window, wl, 1) == EFS_ERR_BUSY && efs_txn_opid_busy(kv, window, wl, 2) == EFS_ERR_BUSY &&
              efs_txn_opid_busy(kv, window, wl, 4) == EFS_OK, "once receipt: only its own sequence is busy");
    struct efs_txid writer;
    tid(&writer, 201);
    CHECK(efs_txn_prepare_excl_value(kv, &writer, &p, owner, ol, row, rn, EFS_TXN_PUT, row, rn) == EFS_ERR_BUSY,
          "once receipt: the session row stays guarded");
    CHECK(efs_txn_decide(kv, coord, &a, EFS_TXN_COMMIT) == EFS_OK && RECEIPT(&a, first) == EFS_ERR_STALE,
          "once receipt: late copy after COMMIT, unresolved");
    CHECK(efs_txn_resolve(kv, &a, coord, EFS_TXN_COMMIT) == EFS_OK && RECEIPT(&a, first) == EFS_ERR_STALE &&
              efs_txn_opid_busy(kv, window, wl, 1) == EFS_OK &&
              efs_meta_apply_opid_probe(kv, coord, &(struct efs_opid){.client_uuid = {9}, .session_epoch = 1, .seq = 1},
                                        &got) == 1 && got.ino == 4242,
          "once receipt: folded once; a late copy after RESOLVE leaves no record");
    CHECK(efs_txn_decide(kv, coord, &b, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(kv, &b, coord, EFS_TXN_ABORT) == EFS_OK && RECEIPT(&b, second) == EFS_ERR_STALE &&
              efs_txn_opid_busy(kv, window, wl, 2) == EFS_OK &&
              efs_meta_apply_opid_probe(kv, coord, &(struct efs_opid){.client_uuid = {9}, .session_epoch = 1, .seq = 2},
                                        &got) == 0,
          "once receipt: a late copy after ABORT leaves no record");
    CHECK(efs_txn_decide(kv, coord, &c, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_resolve(kv, &c, coord, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_prepare_excl_value(kv, &writer, &p, owner, ol, row, rn, EFS_TXN_PUT, row, rn) == EFS_OK &&
              efs_txn_resolve(kv, &writer, coord, EFS_TXN_ABORT) == EFS_OK,
          "once receipt: the session row is free after the holders end");
    CHECK(efs_session_fence_local(kv, coord, q.id.client_uuid, 2) == EFS_OK, "once receipt: fence");
    for (n = 202, tid(&a, (uint8_t)n); n < 255 && efs_txn_coordinator(&a, &p) != coord; )
        tid(&a, (uint8_t)++n);
    CHECK(efs_txn_coordinator(&a, &p) == coord && RECEIPT(&a, first) == EFS_ERR_FENCED,
          "once receipt: a fenced session prepares none");
#undef RECEIPT
#undef OWNER
    efs_kv_mem_free(kv);
}

static void test_full_fence_transaction(void)
{
    enum { AUTHORITIES = EFS_TXN_MAX_PART + 1, KEYS = AUTHORITIES * 2 };
    struct efs_kv *kv = efs_kv_mem_create(), *reopened;
    struct efs_txid t;
    struct efs_txn_parts parts = {0};
    struct efs_fence_history history = {0};
    struct kvs ctx;
    struct snapshot_copy copy;
    uint8_t keys[KEYS][EFS_KV_KEY_MAX], values[KEYS][EFS_TXN_VALUE_MAX];
    uint32_t lens[KEYS], vlens[KEYS], n, hn = 0;
    uint8_t old[128] = {0}, packed[EFS_TXN_VALUE_MAX];
    uint8_t wire[9 + 2 * EFS_TXN_VALUE_MAX], out[EFS_TXN_VALUE_MAX];
    const efs_ino_t ino = 4242;
    tid(&t, 62);
    parts.n = EFS_TXN_MAX_PART;
    for (uint32_t i = 0; i < parts.n; ++i)
        parts.shard[i] = efs_kv_lane_shard(ino, (uint8_t)i);
    for (uint32_t i = 1; i <= EFS_FENCE_HISTORY_MAX; ++i)
        CHECK(efs_fence_history_append(&history, i, 1000 - i) == EFS_OK,
              "full fence history");
    CHECK(efs_meta_pack_fence_history(&history, packed, sizeof(packed), &hn) == EFS_OK &&
              hn == EFS_TXN_BASE_VALUE_MAX, "full history fits bounded value");
    for (uint32_t a = 0; a < AUTHORITIES; ++a) {
        uint32_t j = a * 2, shard = a == EFS_TXN_MAX_PART ? parts.shard[0] : parts.shard[a];
        uint32_t wn = 0;
        if (a == EFS_TXN_MAX_PART) {
            CHECK(efs_kv_key_inode(shard, ino, keys[j], &lens[j]) == EFS_OK,
                  "full fence inode key");
            vlens[j] = sizeof(old);
        } else {
            CHECK(efs_kv_key_lane(shard, ino, 1, (uint8_t)a, keys[j], &lens[j]) == EFS_OK,
                  "full fence lane key");
            vlens[j] = 64;
        }
        memset(values[j], 0, vlens[j]); values[j][0] = (uint8_t)(a + 1);
        CHECK(efs_kv_put(kv, keys[j], lens[j], old, vlens[j]) == EFS_OK,
              "full fence old stamp");
        CHECK(efs_txn_encode_excl_value(wire, sizeof(wire), &wn, old, vlens[j],
                  EFS_TXN_PUT, values[j], vlens[j]) == EFS_OK &&
                  efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &t, &parts,
                                        keys[j], lens[j], wire, wn) == EFS_OK,
              "full fence prepare stamp via common wire decoder");
        CHECK(efs_kv_key_lane(shard, ino, 1, (uint8_t)a, keys[j + 1], &lens[j + 1]) == EFS_OK,
              "full fence history key");
        keys[j + 1][2] = EFS_KV_KIND_CONTENT_FENCE;
        vlens[j + 1] = hn; memcpy(values[j + 1], packed, hn);
        CHECK(efs_txn_encode_excl_value(wire, sizeof(wire), &wn, NULL, EFS_TXN_ABSENT,
                  EFS_TXN_PUT, packed, hn) == EFS_OK &&
                  efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &t, &parts,
                                        keys[j + 1], lens[j + 1], wire, wn) == EFS_OK,
              "full fence prepare 520-byte history with maximum-participant envelope");
    }
    ctx.kv = kv; ctx.fail = 0;
    for (uint32_t j = 0; j < KEYS; ++j) {
        n = sizeof(out);
        int rc = efs_txn_read(kv, keys[j], lens[j], coord_ok, &ctx, out, &n);
        CHECK((j & 1) ? rc == EFS_ERR_NOT_FOUND :
                  rc == EFS_OK && n == vlens[j] && !memcmp(out, old, n),
              "prepared fence invisible before durable decision");
    }
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &parts), &t, EFS_TXN_COMMIT) == EFS_OK,
          "full fence durable commit");
    /* Simulate recovery from applied-state snapshot after half the participants
     * resolve. Remaining intents must preserve the full participant list. */
    for (uint32_t i = 0; i < parts.n / 2; ++i)
        CHECK(efs_txn_resolve(kv, &t, parts.shard[i], EFS_TXN_COMMIT) == EFS_OK,
              "full fence partial resolution");
    reopened = efs_kv_mem_create(); copy.to = reopened; copy.rc = EFS_OK;
    CHECK(efs_kv_scan(kv, copy_record, &copy) == EFS_OK && copy.rc == EFS_OK,
          "full fence snapshot copy");
    efs_kv_mem_free(kv); kv = reopened; ctx.kv = kv;
    for (uint32_t j = 0; j < KEYS; ++j) {
        n = sizeof(out);
        CHECK(efs_txn_read(kv, keys[j], lens[j], coord_ok, &ctx, out, &n) == EFS_OK &&
                  n == vlens[j] && !memcmp(out, values[j], n),
              "full fence visible after decision including unresolved participants");
    }
    {
        struct efs_txn_pending_rec pending[2];
        uint32_t count = 0;
        CHECK(efs_txn_scan_pending(kv, parts.shard[parts.n - 1], pending, 2, &count) == EFS_OK &&
                  count == 1 && pending[0].parts.n == parts.n &&
                  !memcmp(pending[0].parts.shard, parts.shard, sizeof(parts.shard)),
              "recovery retains all configured participant identities");
        ctx.fail = 1; n = sizeof(out);
        CHECK(efs_txn_read(kv, keys[KEYS - 3], lens[KEYS - 3], coord_ok, &ctx,
                           out, &n) == EFS_ERR_IO, "unreachable decision fails closed");
        ctx.fail = 0;
    }
    for (uint32_t i = 0; i < parts.n; ++i) {
        CHECK(efs_txn_resolve(kv, &t, parts.shard[i], EFS_TXN_COMMIT) == EFS_OK,
              "full fence recovery resolution");
        CHECK(efs_txn_resolve(kv, &t, parts.shard[i], EFS_TXN_COMMIT) == EFS_OK,
              "full fence resolution replay");
    }
    for (uint32_t j = 0; j < KEYS; ++j) {
        n = sizeof(out);
        CHECK(efs_kv_get(kv, keys[j], lens[j], out, &n) == EFS_OK &&
                  n == vlens[j] && !memcmp(out, values[j], n) &&
                  efs_txn_key_busy(kv, keys[j], lens[j]) == EFS_OK,
              "all fence records applied and intents released");
    }
    efs_kv_mem_free(kv);
}

static void test_extended_guard_reduce_envelopes(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txn_parts p = {0};
    struct efs_txid guard, reduce;
    struct efs_txn_reduce delta = {0, 20, 30, 40};
    struct kvs ctx = {kv, 0};
    uint8_t key[EFS_KV_KEY_MAX], out[64];
    uint32_t kl = 0, n;
    p.n = EFS_TXN_MAX_PART;
    for (uint32_t i = 0; i < p.n; ++i) p.shard[i] = i + 1;
    tid(&guard, 64); tid(&reduce, 65);
    CHECK(efs_kv_key_lane(1, 4242, 1, 0, key, &kl) == EFS_OK, "large envelope key");
    CHECK(efs_txn_prepare_guard(kv, &guard, &p, key, kl, 0) == EFS_OK,
          "64-participant guard envelope fits");
    CHECK(efs_txn_prepare_reduce(kv, &reduce, &p, key, kl, &delta) == EFS_ERR_BUSY,
          "extended guard blocks other transaction reduce");
    CHECK(efs_txn_resolve(kv, &guard, 1, EFS_TXN_ABORT) == EFS_OK,
          "extended guard abort releases predicate");
    CHECK(efs_txn_prepare_reduce(kv, &reduce, &p, key, kl, &delta) == EFS_OK,
          "64-participant reduce envelope fits");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&reduce, &p), &reduce,
                         EFS_TXN_COMMIT) == EFS_OK, "extended reduce decision");
    {
        struct efs_txn_reduce observed = {0};
        CHECK(efs_txn_reduce_read(kv, key, kl, coord_ok, &ctx, &observed) == EFS_OK &&
                  observed.max_end == 0 && observed.max_mtime == 20 &&
                  observed.max_ctime == 30 && observed.mtime_gen == 40,
              "extended reduce visible before resolution");
    }
    CHECK(efs_txn_resolve(kv, &reduce, 1, EFS_TXN_COMMIT) == EFS_OK,
          "extended reduce resolves");
    n = sizeof(out);
    CHECK(efs_kv_get(kv, key, kl, out, &n) == EFS_OK && n >= 48 &&
              out[7] == 0 && out[15] == 20 && out[23] == 30 && out[47] == 40,
          "extended reduce folds all stamp fields");
    efs_kv_mem_free(kv);
}

static void test_exact_prepare_bounds(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[EFS_KV_KEY_MAX], wire[9 + EFS_TXN_VALUE_MAX + 1] = {0};
    uint8_t value[EFS_TXN_VALUE_MAX + 1] = {0};
    uint32_t kl = 0, wn = 99;
    tid(&t, 63);
    CHECK(efs_kv_key_lane(1, 4242, 1, 0, key, &kl) == EFS_OK, "bounds key");
    CHECK(efs_txn_encode_excl_value(wire, sizeof(wire), &wn, NULL, EFS_TXN_ABSENT,
              EFS_TXN_PUT, value, sizeof(value)) == EFS_ERR_INVAL && wn == 99,
          "oversized history rejected before encoding");
    CHECK(efs_txn_prepare_excl_value(kv, &t, &p, key, kl, NULL, EFS_TXN_ABSENT,
              EFS_TXN_PUT, value, sizeof(value)) == EFS_ERR_INVAL,
          "oversized value rejected before preparing");
    CHECK(efs_txn_encode_excl_value(wire, sizeof(wire), &wn, NULL, EFS_TXN_ABSENT,
              EFS_TXN_PUT, value, 1) == EFS_OK, "bounds valid encoding");
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &t, &p, key, kl,
                                wire, wn - 1) == EFS_ERR_PROTO,
          "truncated exact-value payload rejected");
    wire[wn] = 0;
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &t, &p, key, kl,
                                wire, wn + 1) == EFS_ERR_PROTO,
          "trailing exact-value payload rejected");
    p.shard[1] = p.shard[0];
    CHECK(efs_txn_prepare_excl_value(kv, &t, &p, key, kl, NULL, EFS_TXN_ABSENT,
              EFS_TXN_PUT, value, 1) == EFS_ERR_INVAL, "duplicate participants rejected");
    p = two(2, 3);
    CHECK(efs_txn_prepare_excl_value(kv, &t, &p, key, kl, NULL, EFS_TXN_ABSENT,
              EFS_TXN_PUT, value, 1) == EFS_ERR_INVAL, "missing participant rejected");
    CHECK(efs_txn_key_busy(kv, key, kl) == EFS_OK, "invalid prepares leave no intent");
    p = two(1, 2);
    CHECK(efs_txn_prepare_excl_value(kv, &t, &p, key, kl, NULL, EFS_TXN_ABSENT,
              EFS_TXN_PUT, value, 1) == EFS_OK, "prepare for corruption check");
    {
        uint8_t ik[EFS_KV_KEY_MAX], record[EFS_TXN_RECORD_MAX], out[1];
        uint32_t il = 0, rn = sizeof(record), on = sizeof(out);
        struct kvs ctx = {kv, 0};
        CHECK(efs_kv_key_intent(key, kl, ik, &il) == EFS_OK &&
                  efs_kv_get(kv, ik, il, record, &rn) == EFS_OK,
              "durable exclusive intent captured");
        /* A malicious length must not wrap the envelope bounds check. */
        memset(record + 16 + 1 + p.n * 4 + 10, 0xff, 4);
        CHECK(efs_kv_put(kv, ik, il, record, rn) == EFS_OK,
              "inject overflowing durable intent length");
        CHECK(efs_txn_read(kv, key, kl, coord_ok, &ctx, out, &on) == EFS_ERR_PROTO,
              "corrupt durable intent fails closed before consulting decision");
    }
    efs_kv_mem_free(kv);
}

static void be64(uint8_t *p,uint64_t v){for(int i=7;i>=0;i--){p[i]=(uint8_t)v;v>>=8;}}
static uint64_t rd64(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=(v<<8)|p[i];return v;}
static void test_apply_allocator_reservation(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    struct efs_txid t={{91}}, other={{92}};
    struct efs_txn_parts parts=two(1,2), wrong=two(1,3);
    uint8_t key[EFS_KV_KEY_MAX],old[8],next[8],out[8],ik[EFS_KV_KEY_MAX];
    uint32_t kl=0,n=8,il=0;
    CHECK(efs_kv_key_alloc(1,key,&kl)==EFS_OK,"allocator key");
    be64(old,4097);be64(next,8193);
    CHECK(efs_kv_put(kv,key,kl,old,8)==EFS_OK,"initial watermark");
    /* Negative control: every proposer-side CAS loses to the ordinary
     * allocation queued ahead of it, even though every retry recaptures. */
    for (unsigned i=0;i<16;i++) {
        n=8;CHECK(!efs_kv_get(kv,key,kl,old,&n),"recapture watermark");
        uint64_t value=rd64(old)+4096;be64(next,value);
        CHECK(!efs_kv_put(kv,key,kl,next,8),"ordinary allocation advances");
        CHECK(efs_txn_prepare_excl_value(kv,&t,&parts,key,kl,old,8,
                  EFS_TXN_PUT,next,8)==EFS_ERR_STALE,"old CAS starves under queued allocation");
    }
    CHECK(efs_txn_apply_prepare(kv,EFS_TXN_ALLOC_INODE,&t,&parts,key,kl,NULL,0)==EFS_OK,
          "apply-time allocator reserves despite changed proposer snapshot");
    n=8;CHECK(!efs_txn_owned_excl(kv,&t,&parts,key,kl,out,&n) && n==8 &&
                  rd64(out)==rd64(next)+4096,"reservation returns unique next watermark");
    CHECK(!efs_txn_apply_prepare(kv,EFS_TXN_ALLOC_INODE,&t,&parts,key,kl,NULL,0),"same transaction idempotent");
    CHECK(efs_txn_apply_prepare(kv,EFS_TXN_ALLOC_INODE,&other,&parts,key,kl,NULL,0)==EFS_ERR_BUSY,"other owner refused");
    n=8;CHECK(efs_txn_owned_excl(kv,&other,&parts,key,kl,out,&n)==EFS_ERR_BUSY,"cannot read foreign reservation");
    n=8;CHECK(efs_txn_owned_excl(kv,&t,&wrong,key,kl,out,&n)==EFS_ERR_STALE,"parts cannot change");
    CHECK(efs_txn_key_busy(kv,key,kl)==EFS_ERR_BUSY,"ordinary allocation blocked by intent");
    CHECK(!efs_txn_resolve(kv,&t,1,EFS_TXN_ABORT),"abort reservation");
    n=8;CHECK(!efs_kv_get(kv,key,kl,out,&n)&&!memcmp(out,next,8),"abort does not advance watermark");
    CHECK(!efs_txn_apply_prepare(kv,EFS_TXN_ALLOC_INODE,&other,&parts,key,kl,NULL,0),"new owner reserves");
    CHECK(!efs_txn_resolve(kv,&other,1,EFS_TXN_COMMIT),"commit reservation");
    n=8;CHECK(!efs_kv_get(kv,key,kl,out,&n)&&rd64(out)==rd64(next)+4096,"commit advances once");
    CHECK(efs_txn_apply_prepare(kv,EFS_TXN_ALLOC_INODE,&t,&parts,key,kl,out,1)==EFS_ERR_UNSUPPORTED,"allocator payload must be empty");
    CHECK(!efs_txn_key_busy(kv,key,kl),"malformed wire leaves no intent");
    key[2]=EFS_KV_KIND_INODE;
    CHECK(efs_txn_apply_prepare(kv,EFS_TXN_ALLOC_INODE,&t,&parts,key,kl,NULL,0)==EFS_ERR_UNSUPPORTED,"wrong key kind refused");key[2]=EFS_KV_KIND_ALLOC;
    CHECK(!efs_kv_key_intent(key,kl,ik,&il),"intent key");
    CHECK(!efs_kv_put(kv,ik,il,(uint8_t*)"bad",3),"inject corrupt intent");
    n=8;CHECK(efs_txn_owned_excl(kv,&t,&parts,key,kl,out,&n)==EFS_ERR_PROTO,"malformed owned intent refused");
    efs_kv_mem_free(kv);
}

/* Case filter: with no argument every case runs; otherwise a case runs when
 * some argument is a substring of its name.  --list prints the case names and
 * exits 0; an argument that matches no case exits 2, so a misspelling is not
 * a silent pass. */
static int g_argc, g_list;
static char **g_argv;
static char *g_used;

/* K238: one RESOLVE of a one-record shard zeroes only the accumulator's head, and hands the store whole items. */
void *__real_malloc(size_t n);
void *__real_calloc(size_t n, size_t sz);
void *__real_memset(void *p, int c, size_t n);
static int g_watch;
static size_t g_zeroed;

void *__wrap_malloc(size_t n)
{
    void *p = __real_malloc(n);

    /* only while watching: a filled block is a defined one to valgrind */
    if (p && g_watch && n > 65536)
        __real_memset(p, 0xA5, n);
    return p;
}

void *__wrap_calloc(size_t n, size_t sz)
{
    if (g_watch)
        g_zeroed += n * sz;
    return __real_calloc(n, sz);
}

void *__wrap_memset(void *p, int c, size_t n)
{
    if (g_watch && !c)
        g_zeroed += n;
    return __real_memset(p, c, n);
}

static const struct efs_kv_ops *g_spied;
static int g_dels, g_bad_dels;

static int spy_batch(void *ctx, const struct efs_kv_item *items, uint32_t n)
{
    for (uint32_t i = 0; i < n; i++)
        if (items[i].op == EFS_KV_DEL) {
            g_dels++;
            g_bad_dels += items[i].val != NULL || items[i].vlen != 0;
        }
    return g_spied->batch(ctx, items, n);
}

static void test_k238_resolve_head_only(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txn_parts p = two(1, 2);
    struct efs_txid t;
    uint8_t key[EFS_KV_KEY_MAX], val[8] = { 0 };
    uint32_t kl = 0;

    CHECK(kv && efs_kv_key_pver(1, 900, key, &kl) == EFS_OK, "key");
    tid(&t, 90);
    CHECK(efs_txn_prepare_excl(kv, &t, &p, key, kl, 0, EFS_TXN_PUT, val, 8) == EFS_OK, "prepare");
    struct efs_kv_ops ops = *kv->ops;
    struct efs_kv view = *kv;
    g_spied = kv->ops;
    ops.batch = spy_batch;
    view.ops = &ops;
    g_watch = 1;
    int rc = efs_txn_resolve(&view, &t, 1, EFS_TXN_COMMIT);
    g_watch = 0;
    CHECK(rc == EFS_OK, "resolve");
    CHECK(g_zeroed < 8192, "one record's RESOLVE zeroes only a few KB");
    CHECK(g_dels > 0 && g_bad_dels == 0, "a delete item carries no value");
    efs_kv_mem_free(kv);
}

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

/* K199: one RESOLVE puts every record of a transaction on a shard into one batch, however many there are. */
static void test_k199_resolve_grows(void)
{
    enum { EXCL = 300, GUARDS = 600 };
    static uint8_t key[GUARDS][EFS_KV_KEY_MAX];
    uint32_t klen[GUARDS];
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txn_parts p = two(1, 2);
    struct efs_txid t;
    uint8_t val[8] = { 0 }, got[8];

    CHECK(kv != NULL, "kv");
    for (uint32_t i = 0; i < GUARDS; i++)
        CHECK(efs_kv_key_pver(1, 900 + i, key[i], &klen[i]) == EFS_OK, "key");
    /* Rows of 300 exclusive records (900 items): installed, then replaced, then an ABORT changes neither. */
    for (int round = 1; round <= 3; round++) {
        int decision = round == 3 ? EFS_TXN_ABORT : EFS_TXN_COMMIT;
        uint32_t held = 0;

        tid(&t, (uint8_t)(70 + round));
        val[0] = (uint8_t)round;
        for (uint32_t i = 0; i < EXCL; i++) {
            uint64_t ver = 0;

            CHECK(efs_txn_ver_get(kv, key[i], klen[i], &ver) == EFS_OK && ver == (uint64_t)(round - 1), "version");
            CHECK(efs_txn_prepare_excl(kv, &t, &p, key[i], klen[i], ver, EFS_TXN_PUT, val, 8) == EFS_OK, "prepare");
        }
        uint64_t batches = efs_kv_mem_batches(kv);
        CHECK(efs_txn_resolve(kv, &t, 1, decision) == EFS_OK, "resolve 300 exclusive records");
        CHECK(efs_kv_mem_batches(kv) == batches + 1, "in one batch: a reader sees none or all");
        for (uint32_t i = 0; i < EXCL; i++) {
            uint32_t gl = sizeof(got);
            uint64_t ver = 0, want = decision == EFS_TXN_COMMIT ? (uint64_t)round : 2u;

            held += efs_txn_key_busy(kv, key[i], klen[i]) != EFS_OK;
            CHECK(efs_kv_get(kv, key[i], klen[i], got, &gl) == EFS_OK && got[0] == (uint8_t)want, "row");
            CHECK(efs_txn_ver_get(kv, key[i], klen[i], &ver) == EFS_OK && ver == want, "version bumped from current");
        }
        CHECK(held == 0, "no intent left");
    }
    for (int abort = 0; abort < 2; abort++) {
        uint32_t held = 0;

        tid(&t, (uint8_t)(76 + abort));
        for (uint32_t i = 0; i < GUARDS; i++) {
            uint64_t ver = 0;

            CHECK(efs_txn_ver_get(kv, key[i], klen[i], &ver) == EFS_OK &&
                      efs_txn_prepare_guard(kv, &t, &p, key[i], klen[i], ver) == EFS_OK, "guard");
        }
        uint64_t batches = efs_kv_mem_batches(kv);
        CHECK(efs_txn_resolve(kv, &t, 1, abort ? EFS_TXN_ABORT : EFS_TXN_COMMIT) == EFS_OK &&
                  efs_kv_mem_batches(kv) == batches + 1, "600 guards, one batch");
        for (uint32_t i = 0; i < GUARDS; i++)
            held += efs_txn_key_guarded(kv, key[i], klen[i]) != EFS_OK;
        CHECK(held == 0, "no guard left");
    }
    efs_kv_mem_free(kv);
}

static void test_k199_drop_pages(void)
{
    /* DROP: 70 records is three pages. */
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t, other;
    struct efs_txn_parts p = two(1, 2);
    uint8_t key[70][EFS_KV_KEY_MAX], keep[EFS_KV_KEY_MAX];
    uint32_t klen[70], kl = 0;

    tid(&t, 73);
    tid(&other, 74);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_inode(1, 5000, keep, &kl) == EFS_OK &&
              efs_txn_prepare_guard(kv, &other, &p, keep, kl, 0) == EFS_OK, "another transaction's guard");
    for (uint32_t i = 0; i < 70; i++)
        CHECK(efs_kv_key_inode(1, 900 + i, key[i], &klen[i]) == EFS_OK &&
                  efs_txn_prepare_guard(kv, &t, &p, key[i], klen[i], 0) == EFS_OK, "guard");
    CHECK(efs_txn_drop(kv, &t, 1) == EFS_OK, "drop of 70 records");
    for (uint32_t i = 0; i < 70; i++)
        CHECK(efs_txn_key_guarded(kv, key[i], klen[i]) == EFS_OK, "every record dropped");
    CHECK(efs_txn_key_guarded(kv, keep, kl) != EFS_OK, "the other transaction's guard stays");
    efs_kv_mem_free(kv);
}

int main(int argc, char **argv)
{
    run_init(argc, argv);
    RUN(test_symlink_create_decision);
    RUN(test_apply_allocator_reservation);
    RUN(test_atomic_prepare_pair);
    RUN(test_atomic_prepare_triple_bounds);
    RUN(test_full_fence_transaction);
    RUN(test_exact_value_prepare);
    RUN(test_guard_value_prepare);
    RUN(test_once_value_prepare);
    RUN(test_once_receipt);
    RUN(test_decision_item);
    RUN(test_exact_prepare_bounds);
    RUN(test_extended_guard_reduce_envelopes);
    RUN(test_opid_floor_reduce);
    RUN(test_opid_reduce);
    RUN(test_opid_pending_bounds);
    RUN(test_k218_row_with_record);
    RUN(test_k218_record_without_entry);
    RUN(test_k218_one_scope);
    RUN(test_k218_resolved_walk);
    RUN(test_k218_member_change);
    RUN(test_k218_reduce_on_window);
    RUN(test_k218_once_late_copy);
    RUN(test_k218_dropped_receipt_logged);
    RUN(test_committed_pending_receipt);
    RUN(test_scan_pending);
    RUN(test_excl_conflict_i16);
    RUN(test_i17_visible_at_decision);
    RUN(test_lsm_intent_read);
    RUN(test_i9);
    RUN(test_reduce_no_block);
    RUN(test_pending_recheck);
    RUN(test_guard_vs_excl);
    RUN(test_cas_unversioned);
    RUN(test_abort_old_value);
    RUN(test_ino_delta_commutes);
    RUN(test_ino_delta_vs_excl_guard);
    RUN(test_lane_fold_preserves_tail);
    RUN(test_apply_prepare_wire);
    RUN(test_ino_delta_absent_row_intent);
    RUN(test_k238_resolve_head_only);
    RUN(test_k199_resolve_grows);
    RUN(test_k199_drop_pages);
    if (g_list)
        return 0;
    if (run_unmatched())
        return 2;
    if (failures) {
        fprintf(stderr, "test_txn: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_txn: OK\n");
    return 0;
}
