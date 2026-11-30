/* K211: an O_APPEND reservation and a staged publication of one file, in the inode group's apply order.
 *
 * A publication that claims bytes past the start of a reservation cannot be applied once the reservation's bound is
 * installed: the commit is decided, every apply of it is refused, and both stay (the stuck state). The pin carries the
 * claim, so the inode group refuses one of the two:
 *   - a new reservation is BUSY under a pin that claims past its start, unless that transaction is known aborted,
 *     retired or reclaimed, or the pin is of another content epoch;
 *   - a pin that claims past the watermark of an open reservation is BUSY while its transaction is undecided, or
 *     aborted and not retired; under a decided COMMIT, or retired or reclaimed, it is stored. So is it BUSY while
 *     another transaction holds an intent on the inode row, as every transaction that moves the watermark does from
 *     its first PREPARE to its RESOLVE; a resent copy of a standing pin meets neither;
 *   - a release of the tail reservation (K191) leaves a hole instead where such a claim reaches into it and a lower
 *     reservation stays open; the only open one is released.
 * Same fixtures and entry points as test_pub_stage.c; every shard shares one memory KV. */
#define main pub_stage_main
#include "test_pub_stage.c"
#undef main
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include <dirent.h>
#include <unistd.h>
#include "test_tmpdir.h"

static struct efs_opid g_appender;

static int pin_claim(const struct fixture *f, const struct efs_txid *t,
                     const struct efs_txn_parts *parts, uint64_t claim)
{
    uint8_t key[EFS_KV_KEY_MAX], pin[EFS_PUB_PIN_LEN];
    uint32_t kl = 0;

    efs_meta_pub_pin_encode(f->row.generation, f->row.content_epoch, claim, pin);
    if (efs_kv_key_inode(f->ish, f->ino, key, &kl) != EFS_OK)
        return EFS_ERR_INVAL;
    return efs_txn_apply_prepare(f->kv, EFS_TXN_PUBLISH, t, parts, key, kl, pin, sizeof(pin));
}

/* Fires once, beside the append transaction's PREPARE of a row of g_hook_kind: before it, or after it was taken. */
static void (*g_hook)(void);
static uint8_t g_hook_kind;
static int g_hook_after;
static void hook(const struct efs_meta_append_image *q, int after)
{
    void (*fn)(void) = g_hook;
    if (fn && q->klen > 2 && q->key[2] == g_hook_kind && after == g_hook_after) {
        g_hook = NULL;
        fn();
    }
}
static void arm(uint8_t kind, int after, void (*fn)(void))
{
    g_hook_kind = kind;
    g_hook_after = after;
    g_hook = fn;
}

/* Append transaction through the apply dispatch, as the host proposes it. */
static int a_prepare(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p,
                     const struct efs_meta_append_image *q)
{
    uint8_t pay[9 + 2 * EFS_OPID_VAL_MAX];
    uint32_t pn = 0;
    int rc = efs_txn_encode_excl_value(pay, sizeof(pay), &pn, q->expected, q->expected_len, q->op,
                                       q->value, q->new_len);
    hook(q, 0);
    if (rc == EFS_OK)
        rc = efs_txn_apply_prepare(ctx, EFS_TXN_EXCL_VALUE, t, p, q->key, q->klen, pay, pn);
    if (rc == EFS_OK)
        hook(q, 1);
    return rc;
}
static int a_decide(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p, int d)
{
    return efs_txn_decide_parts(ctx, efs_txn_coordinator(t, p), t, p, d);
}
static int a_resolve(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p, int d)
{
    for (unsigned i = 0; i < p->n; i++) {
        int rc = efs_meta_apply_txn_resolve(ctx, t, p->shard[i], d);
        if (rc != EFS_OK)
            return rc;
    }
    return efs_meta_apply_txn_retire(ctx, efs_txn_coordinator(t, p), t, T0 + 1000);
}
static const struct efs_meta_append_ops a_ops = {a_prepare, a_decide, a_resolve};

static void appender(void)
{
    memset(&g_appender, 0, sizeof(g_appender));
    g_appender.client_uuid[15] = 0x42;
    g_appender.session_epoch = 1;
}

/* One 100-byte reservation: through the transaction, or as the one-shard atomic entry. *off: where it starts. */
static int reserve_as(struct fixture *f, uint64_t seq, int atomic, uint64_t *off)
{
    struct coord_ctx cc = {f->kv, 0};
    struct efs_opid_req q = {0};
    struct efs_meta_append_plan *plan = calloc(1, sizeof(*plan));
    struct efs_txid t;

    (void)efs_session_establish(f->kv, f->ish, g_appender.client_uuid, 1); /* the shard an append is admitted on */
    q.id = g_appender;
    q.id.seq = seq;
    int rc = efs_meta_capture_append(f->kv, f->ino, 100, &q, coord_fn, &cc, plan);
    if (rc == EFS_OK) {
        if (off)
            *off = plan->offset;
        mint(&t, 9000 + seq * 2 + (uint64_t)atomic);
        if (atomic) {
            CHECK(plan->parts.n == 1, "the atomic entry takes a one-shard plan");
            rc = efs_meta_apply_append_atomic(f->kv, plan, &q);
        } else {
            rc = efs_meta_execute_append(plan, &t, &a_ops, f->kv);
        }
    }
    free(plan);
    return rc;
}
static int reserve(struct fixture *f, uint64_t seq, uint64_t *off) { return reserve_as(f, seq, 0, off); }

static void start(struct fixture *f)
{
    setup(f);
    appender();
}

/* A staged publication of chunk 1 that claims `claim`, without its pin. */
static int stage_one(struct fixture *f, const struct efs_txid *t, const struct efs_txn_parts *parts,
                     uint64_t tag, uint64_t claim)
{
    struct efs_meta_pub p = pub_of(f, 1, 0xB0, tag);
    p.new_size = claim;
    return prep_chunk(f, t, parts, &p);
}

static void decide(struct fixture *f, const struct efs_txid *t, const struct efs_txn_parts *parts, int d)
{
    CHECK(efs_txn_decide_parts(f->kv, f->ish, t, parts, d) == EFS_OK, "decide");
}
static void finish(struct fixture *f, const struct efs_txid *t, const struct efs_txn_parts *parts, int d)
{
    CHECK(a_resolve(f->kv, t, parts, d) == EFS_OK, "resolve and retire");
}

static void test_pin_first(void)
{
    struct fixture f;
    struct efs_txid t;
    uint64_t off = 0;

    start(&f);
    mint(&t, 1);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(stage_one(&f, &t, &parts, 0xB1, 3ull * CS) == EFS_OK &&
          pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "stage and pin");
    CHECK(reserve(&f, 1, NULL) == EFS_ERR_BUSY, "undecided pin claims past the end: reservation BUSY");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(reserve(&f, 2, NULL) == EFS_ERR_BUSY, "committed, unapplied: reservation BUSY");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK, "the commit applies");
    CHECK(reserve(&f, 3, &off) == EFS_OK && off == 3ull * CS,
          "applied, pin not retired: the reservation starts at the claim and is granted");
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    efs_kv_mem_free(f.kv);
}

static void test_reservation_first(void)
{
    struct fixture f;
    struct efs_txid t;
    uint64_t off = 0, next = 0;

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK && off == 2ull * CS, "reservation");
    mint(&t, 2);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, off + 101) == EFS_ERR_BUSY, "one byte past the watermark: pin BUSY");
    CHECK(pin_claim(&f, &t, &parts, off + 100) == EFS_OK &&
          stage_one(&f, &t, &parts, 0xB1, off + 100) == EFS_OK, "up to the watermark: accepted");
    CHECK(reserve(&f, 2, &next) == EFS_OK && next == off + 100,
          "the appender's next reservation starts at that claim and is granted");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(gen_of(&f, 1) == G(1, 0xB1), "and the accepted publication applies");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    efs_kv_mem_free(f.kv);
}

/* The lane group applied the stage before the inode group saw anything of that transaction. */
static void test_stage_then_reservation_then_pin(void)
{
    struct fixture f;
    struct efs_txid t;

    start(&f);
    mint(&t, 3);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(stage_one(&f, &t, &parts, 0xB1, 3ull * CS) == EFS_OK, "stage");
    uint64_t off = 0, next = 0;
    CHECK(reserve(&f, 1, &off) == EFS_OK, "no pin yet: reservation granted");
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_ERR_BUSY, "the pin is refused, so it never commits");
    decide(&f, &t, &parts, EFS_TXN_ABORT);
    finish(&f, &t, &parts, EFS_TXN_ABORT);
    CHECK(efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL) == EFS_ERR_NOT_FOUND &&
          efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK && gen_of(&f, 1) == G(1, 0xB0),
          "the abort leaves no stage, no pin, the old bytes");
    CHECK(reserve(&f, 2, &next) == EFS_OK &&
          efs_meta_apply_append_resolve(f.kv, f.ino, off, EFS_META_APPEND_ABORTED_HOLE) == EFS_OK &&
          efs_meta_apply_append_resolve(f.kv, f.ino, next, EFS_META_APPEND_ABORTED_HOLE) == EFS_OK, "nothing stuck");
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK && shrink(&f) == EFS_OK &&
          efs_meta_apply_check(f.kv) == EFS_OK, "and the shrink applies");
    efs_kv_mem_free(f.kv);
}

static void test_atomic_append(void)
{
    struct fixture f;
    struct efs_txid t;
    struct efs_meta_pub p;
    efs_ino_t ino;

    start(&f);
    CHECK(efs_meta_apply_create_file(f.kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "one", &ino) == EFS_OK, "create");
    f.ino = ino;
    CHECK(efs_meta_apply_get_inode(f.kv, ino, &f.row) == EFS_OK, "row");
    f.ish = efs_kv_inode_shard(ino);
    p = pub_of(&f, 0, 0, 0xC0);
    p.new_size = CS;
    CHECK(efs_meta_apply_publish(f.kv, &p) == EFS_OK, "chunk 0 only: one shard");
    CHECK(efs_meta_apply_get_inode(f.kv, ino, &f.row) == EFS_OK, "row again");
    mint(&t, 4);
    struct efs_txn_parts parts = {0};
    parts.n = 1;
    parts.shard[0] = f.ish;
    p = pub_of(&f, 0, 0xC0, 0xC1);
    p.new_size = 2ull * CS;
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK && pin_claim(&f, &t, &parts, 2ull * CS) == EFS_OK, "stage, pin");
    CHECK(reserve_as(&f, 1, 1, NULL) == EFS_ERR_BUSY, "atomic append: BUSY under the pin");
    decide(&f, &t, &parts, EFS_TXN_ABORT);
    finish(&f, &t, &parts, EFS_TXN_ABORT);
    CHECK(reserve_as(&f, 2, 1, NULL) == EFS_OK, "atomic append after it");
    mint(&t, 5);
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_ERR_BUSY, "and its watermark refuses a larger claim");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    efs_kv_mem_free(f.kv);
}

/* A lane of the inode's own group that has no lane row takes a stage, and no lane image of a reservation covers it. */
static void test_inode_group_lane_without_row(void)
{
    struct fixture f;
    struct efs_txid t;
    uint32_t lane, lsh = 0;

    start(&f);
    for (lane = 2; lane < EFS_META_LANES; lane++) {
        lsh = efs_kv_lane_shard(f.ino, (uint8_t)lane);
        if (lsh != f.ish && efs_raft_shard_group(lsh) == efs_raft_shard_group(f.ish))
            break;
    }
    CHECK(lane < EFS_META_LANES && !(f.row.active_lanes & (1ull << lane)), "such a lane exists, inactive");
    mint(&t, 6);
    struct efs_txn_parts parts = parts_for(&f, &t);
    parts.shard[parts.shard[0] == f.ish ? 1 : 0] = lsh;
    struct efs_meta_pub p = pub_of(&f, lane, 0, 0xD0);
    p.new_size = (lane + 1ull) * CS;
    p.lane_local = 0;
    p.mtime_gen = 0;
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK && pin_claim(&f, &t, &parts, p.new_size) == EFS_OK, "stage, pin");
    CHECK(reserve(&f, 1, NULL) == EFS_ERR_BUSY, "reservation BUSY");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(reserve(&f, 2, NULL) == EFS_OK && efs_meta_apply_check(f.kv) == EFS_OK, "applied: granted");
    efs_kv_mem_free(f.kv);
}

/* More pins than the shrink path asks for at once (4); only the last in key order claims past the end. */
static void test_every_pin_is_seen(void)
{
    struct fixture f;
    struct efs_txid t;

    start(&f);
    for (uint64_t n = 10; n < 17; n++) {
        mint(&t, n);
        struct efs_txn_parts parts = parts_for(&f, &t);
        CHECK(pin_claim(&f, &t, &parts, n == 16 ? 3ull * CS : 2ull * CS) == EFS_OK, "pin");
    }
    CHECK(reserve(&f, 1, NULL) == EFS_ERR_BUSY, "the seventh pin is seen");
    efs_kv_mem_free(f.kv);
}

static int pin_epoch_cb(void *user, const uint8_t *key, uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    uint8_t *out = user;
    if (klen == 24u + EFS_TXN_ID_LEN && vlen <= 256) {
        memcpy(out, key, klen);
        memcpy(out + 64, val, vlen);
        out[63] = (uint8_t)vlen;
    }
    (void)val;
    return 0;
}

/* [inode shard][PUB_STAGE][ino][generation]: the first 19 bytes of every pin key of the file. */
static const uint8_t *pref_of(const struct fixture *f, uint8_t pref[24])
{
    uint32_t kl = 0;
    CHECK(efs_kv_key_chunk(f->ish, f->ino, f->row.generation, 0, 0, pref, &kl) == EFS_OK, "key");
    pref[2] = EFS_KV_KIND_PUB_STAGE;
    return pref;
}

/* A pin left from before a shrink names the old content epoch (written here by hand: a shrink is refused while a pin
 * stands, so only a late copy gets there). */
static void test_pin_of_an_old_epoch(void)
{
    struct fixture f;
    struct efs_txid t;
    uint8_t row[64 + 256] = {0}, pref[24] = {0};

    start(&f);
    mint(&t, 20);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "pin");
    CHECK(efs_kv_scan_prefix(f.kv, pref_of(&f, pref), 19, pin_epoch_cb, row) == EFS_OK && row[63], "find the pin row");
    /* payload: [version][gen:8][epoch:8][claim:8], at the end of the value */
    row[64 + row[63] - 9] ^= 1; /* last byte of the epoch */
    CHECK(efs_kv_put(f.kv, row, 24 + EFS_TXN_ID_LEN, row + 64, row[63]) == EFS_OK, "rewrite");
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "another epoch's pin refuses nothing");
    efs_kv_mem_free(f.kv);

    /* A pin of another generation of the inode number lives under another prefix. */
    start(&f);
    memset(row, 0, sizeof(row));
    parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "pin");
    CHECK(efs_kv_scan_prefix(f.kv, pref_of(&f, pref), 19, pin_epoch_cb, row) == EFS_OK && row[63], "find the pin row");
    CHECK(efs_kv_del(f.kv, row, 24 + EFS_TXN_ID_LEN) == EFS_OK, "move it");
    row[18] ^= 1; /* last byte of the key's generation */
    CHECK(efs_kv_put(f.kv, row, 24 + EFS_TXN_ID_LEN, row + 64, row[63]) == EFS_OK, "rewrite");
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "another generation's pin refuses nothing");
    efs_kv_mem_free(f.kv);
}

static void test_finished_transactions(void)
{
    struct fixture f;
    struct efs_txid t, later;
    uint64_t born = T0 + 10 * EFS_TXN_DECISION_RETAIN_NS;

    start(&f);
    mint(&t, 21);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "pin");
    decide(&f, &t, &parts, EFS_TXN_ABORT);
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "aborted, not retired: refuses nothing");
    /* That reservation's bound is below the claim. A resent copy of a standing pin answers before the bound is
     * looked at (it is what a PREPARE resent to a new leader meets); another transaction's pin does not. */
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "the same pin again past an open bound: OK");
    mint(&later, 20);
    struct efs_txn_parts other = parts_for(&f, &later);
    CHECK(pin_claim(&f, &later, &other, 3ull * CS) == EFS_ERR_BUSY, "a first pin past that bound: BUSY");

    efs_kv_mem_free(f.kv);
    start(&f);
    mint(&t, 22);
    parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "pin");
    decide(&f, &t, &parts, EFS_TXN_ABORT);
    finish(&f, &t, &parts, EFS_TXN_ABORT);
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "a late copy of the pin is stored today");
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "late pin of a retired abort: refuses nothing");

    /* The same pin once the verdict itself is reclaimed (a later RETIRE of the same coordinator shard). */
    memcpy(later.bytes, &born, 8);
    memcpy(later.bytes + 8, &born, 8);
    struct efs_txn_parts lp = parts_for(&f, &later);
    decide(&f, &later, &lp, EFS_TXN_ABORT);
    CHECK(efs_txn_retire(f.kv, f.ish, &later, born + 1) == EFS_OK, "retire later");
    int dec = 0;
    CHECK(efs_txn_decision_get(f.kv, f.ish, &t, &dec) == EFS_ERR_STALE, "the verdict is reclaimed");
    CHECK(reserve(&f, 2, NULL) == EFS_OK, "late pin of a reclaimed verdict: refuses nothing");

    efs_kv_mem_free(f.kv);
    start(&f);
    mint(&t, 23);
    parts = parts_for(&f, &t);
    CHECK(stage_one(&f, &t, &parts, 0xB1, 3ull * CS) == EFS_OK &&
          pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "stage, pin");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "late copy after a retired commit");
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "its claim is within the size: refuses nothing");

    efs_kv_mem_free(f.kv);
    start(&f);
    mint(&t, 26);
    parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, 2ull * CS) == EFS_OK, "pin");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    /* A record that was never published can come back under a retired COMMIT and claim past the size (K209). */
    CHECK(pin_claim(&f, &t, &parts, 5ull * CS) == EFS_OK, "a late pin of a retired commit, claim past the size");
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "retired: refuses nothing");
    efs_kv_mem_free(f.kv);
}

/* What the rule rests on (K209): a pin outlives every unapplied stage of its transaction. Retire the pin over a
 * stage that still stands, and the reservation is granted and the commit can no longer be applied. */
static void test_pin_retired_while_a_stage_stands(void)
{
    struct fixture f;
    struct efs_txid t;

    start(&f);
    mint(&t, 24);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(stage_one(&f, &t, &parts, 0xB1, 3ull * CS) == EFS_OK &&
          pin_claim(&f, &t, &parts, 3ull * CS) == EFS_OK, "stage, pin");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "retired over the stage");
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "nothing left to refuse the reservation");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_ERR_BUSY,
          "the commit is refused at apply: the stuck state");
    efs_kv_mem_free(f.kv);
}

/* K209 (wave 172) writes a late pin after its TXN_RETIRE on purpose: under a retired COMMIT a record that was never
 * published stages again, and only the pin keeps a shrink off that stage. Here it applies after an APPEND reservation
 * opened below its claim, and for the same reason it is stored: refused, a shrink after the reservation strands the
 * stage. */
static void test_late_pin_of_a_commit_past_a_reservation(void)
{
    struct fixture f;
    struct efs_txid t, u;
    uint64_t off = 0, claim = 65ull * CS;

    start(&f);
    mint(&t, 30);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, 2ull * CS) == EFS_OK, "pin");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    struct efs_meta_pub p = pub_of(&f, EFS_META_LANES, 0, 0xB7); /* lane 0: the inode shard */
    p.new_size = claim;
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK, "the late stage");
    CHECK(reserve(&f, 1, &off) == EFS_OK && off < claim, "reservation below its claim");
    mint(&u, 31);
    struct efs_txn_parts other = parts_for(&f, &u);
    CHECK(pin_claim(&f, &u, &other, claim) == EFS_ERR_BUSY, "undecided, past the watermark: BUSY");
    decide(&f, &u, &other, EFS_TXN_ABORT);
    CHECK(pin_claim(&f, &u, &other, claim) == EFS_ERR_BUSY, "decided ABORT, not retired: BUSY");
    CHECK(pin_claim(&f, &t, &parts, claim) == EFS_OK &&
          efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_ERR_BUSY, "retired COMMIT: the pin is stored");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_ERR_BUSY,
          "the apply waits for the reservation");
    CHECK(efs_meta_apply_append_resolve(f.kv, f.ino, off, EFS_META_APPEND_ABORTED_HOLE) == EFS_OK, "it ends");
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK && shrink(&f) == EFS_ERR_BUSY,
          "the pin refuses the shrink");
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(gen_of(&f, EFS_META_LANES) == G(EFS_META_LANES, 0xB7) &&
          efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK, "applied, pin retired");
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK && shrink(&f) == EFS_OK &&
          efs_meta_apply_check(f.kv) == EFS_OK, "and the shrink applies");
    efs_kv_mem_free(f.kv);

    /* Decided, not yet retired: the same answer. */
    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK, "reservation");
    mint(&t, 32);
    parts = parts_for(&f, &t);
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(pin_claim(&f, &t, &parts, claim) == EFS_OK, "decided COMMIT, not retired: stored");
    efs_kv_mem_free(f.kv);

    /* Retired with ABORT, then the same once the verdict is reclaimed. */
    start(&f);
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "reservation");
    uint64_t born = T0 + 2 * EFS_TXN_DECISION_RETAIN_NS;
    mint(&t, 33);
    parts = parts_for(&f, &t);
    decide(&f, &t, &parts, EFS_TXN_ABORT);
    CHECK(efs_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK &&
          pin_claim(&f, &t, &parts, claim) == EFS_OK, "retired ABORT: stored");
    struct efs_txid later;
    memcpy(later.bytes, &born, 8);
    memcpy(later.bytes + 8, &born, 8);
    other = parts_for(&f, &later);
    decide(&f, &later, &other, EFS_TXN_ABORT);
    int dec = 0;
    CHECK(efs_txn_retire(f.kv, f.ish, &later, born + 1) == EFS_OK &&
          efs_txn_decision_get(f.kv, f.ish, &t, &dec) == EFS_ERR_STALE, "the verdict is reclaimed");
    mint(&u, 34); /* never decided, born before the floor: reclaimed to the group */
    other = parts_for(&f, &u);
    CHECK(efs_txn_decision_get(f.kv, f.ish, &u, &dec) == EFS_ERR_STALE &&
          pin_claim(&f, &u, &other, claim) == EFS_OK, "reclaimed: stored");
    efs_kv_mem_free(f.kv);
}

/* An exclusive intent of transaction t on the inode row (rewritten as it is), through the apply dispatch. */
static int hold_row(struct fixture *f, const struct efs_txid *t)
{
    uint8_t key[EFS_KV_KEY_MAX], row[1024], pay[9 + 2 * sizeof(row)];
    uint32_t kl = 0, rl = sizeof(row), pn = 0;
    struct efs_txn_parts parts = parts_for(f, t);
    int rc = efs_kv_key_inode(f->ish, f->ino, key, &kl);

    if (rc == EFS_OK)
        rc = efs_kv_get(f->kv, key, kl, row, &rl);
    if (rc == EFS_OK)
        rc = efs_txn_encode_excl_value(pay, sizeof(pay), &pn, row, rl, EFS_TXN_PUT, row, rl);
    return rc != EFS_OK ? rc : efs_txn_apply_prepare(f->kv, EFS_TXN_EXCL_VALUE, t, &parts, key, kl, pay, pn);
}

/* One transaction id, a second PREPARE of its pin. */
static void test_pin_resend(void)
{
    struct fixture f;
    struct efs_txid t;

    start(&f);
    mint(&t, 25);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, 2ull * CS) == EFS_OK, "pin");
    /* A claim is part of every stage record of its attempt, so a resend with another one is STALE there too. */
    struct efs_meta_pub p = pub_of(&f, 0, 0xA0, 0xA1);
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK && prep_chunk(&f, &t, &parts, &p) == EFS_OK, "a stage, twice");
    p.new_size = 3ull * CS;
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_ERR_STALE, "the same stage with another claim: STALE");
    CHECK(reserve(&f, 1, NULL) == EFS_OK, "reservation beside it");
    CHECK(pin_claim(&f, &t, &parts, 2ull * CS) == EFS_OK, "the same pin again");
    CHECK(pin_claim(&f, &t, &parts, 3ull * CS) == EFS_ERR_STALE, "another claim under one txid: STALE");
    CHECK(pin_claim(&f, &t, &parts, CS) == EFS_ERR_STALE, "a smaller one too");

    /* A pin takes no intent, so another transaction may hold the inode row beside it. */
    efs_kv_mem_free(f.kv);
    start(&f);
    mint(&t, 27);
    parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, 2ull * CS) == EFS_OK, "pin");
    struct efs_txid holder, later;
    mint(&holder, 28);
    CHECK(hold_row(&f, &holder) == EFS_OK, "another transaction's PREPARE on the inode row beside the pin");
    CHECK(pin_claim(&f, &t, &parts, 2ull * CS) == EFS_OK, "the same pin again under that intent: OK");
    CHECK(pin_claim(&f, &t, &parts, CS) == EFS_ERR_STALE, "another claim under that intent: STALE");
    mint(&later, 29);
    struct efs_txn_parts other = parts_for(&f, &later);
    CHECK(pin_claim(&f, &later, &other, 2ull * CS) == EFS_ERR_BUSY, "a first pin under that intent: BUSY");
    efs_kv_mem_free(f.kv);
}

/* While an append transaction is between its PREPAREs and its RESOLVE: first pins of other publications. */
static struct fixture *g_f;
static struct efs_txid g_pin, g_late;
static int g_rc[3];
static void pins_in_flight(void)
{
    struct efs_txn_parts p = parts_for(g_f, &g_pin), q = parts_for(g_f, &g_late);
    g_rc[0] = pin_claim(g_f, &g_pin, &p, 3ull * CS);            /* past the reservation being opened */
    g_rc[1] = pin_claim(g_f, &g_late, &q, 3ull * CS);           /* a late pin under a decided COMMIT */
}

/* The new watermark is not readable until RESOLVE. The transaction's intent on the inode row holds first pins off
 * for that long, so no further check is needed for it. */
static void test_pin_beside_a_reservation_in_flight(void)
{
    struct fixture f;
    uint64_t off = 0;

    start(&f);
    mint(&g_pin, 40);
    mint(&g_late, 41);
    struct efs_txn_parts q = parts_for(&f, &g_late);
    decide(&f, &g_late, &q, EFS_TXN_COMMIT);
    g_f = &f;
    arm(EFS_KV_KIND_APPEND_RSV, 1, pins_in_flight);
    g_rc[0] = g_rc[1] = EFS_ERR_PROTO;
    CHECK(reserve(&f, 1, &off) == EFS_OK && !g_hook, "reservation, pins sent between its PREPARE and its RESOLVE");
    CHECK(g_rc[0] == EFS_ERR_BUSY, "first pin past it: BUSY");
    CHECK(g_rc[1] == EFS_ERR_BUSY, "a late one waits for the RESOLVE too");
    CHECK(pin_claim(&f, &g_late, &q, 3ull * CS) == EFS_OK, "and is stored after it");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    efs_kv_mem_free(f.kv);
}

static void publish_under_the_pin(struct fixture *f, const struct efs_txid *t, uint64_t claim);

static void pin_before_the_row(void)
{
    struct efs_txn_parts p = parts_for(g_f, &g_pin);
    g_rc[2] = pin_claim(g_f, &g_pin, &p, 3ull * CS);
}

/* The other order: after the reservation read its rows and before its first PREPARE. The pin takes no intent, so the
 * row is prepared, and the claim check at the reservation record refuses. */
static void test_pin_before_the_reservation_prepares(void)
{
    struct fixture f;

    start(&f);
    mint(&g_pin, 39);
    struct efs_txn_parts parts = parts_for(&f, &g_pin);
    g_f = &f;
    g_rc[2] = EFS_ERR_PROTO;
    arm(EFS_KV_KIND_INODE, 0, pin_before_the_row);
    CHECK(reserve(&f, 1, NULL) == EFS_ERR_BUSY && g_rc[2] == EFS_OK, "pin stored, reservation BUSY");
    publish_under_the_pin(&f, &g_pin, 3ull * CS);
    CHECK(reserve(&f, 2, NULL) == EFS_OK, "granted after it");
    efs_kv_mem_free(f.kv);
}

/* Takes the reservation of `seq` back (K191), as the server's transaction does. */
static int abandon(struct fixture *f, uint64_t seq, uint64_t tag)
{
    struct efs_opid_req q = {0};
    struct efs_txid t;
    unsigned retired = 0;

    q.id = g_appender;
    q.id.seq = seq;
    mint(&t, tag);
    int rc = efs_meta_abandon_append(f->kv, f->ino, 100, &q, &t, &a_ops, f->kv, &retired);
    CHECK(rc != EFS_OK || retired == 1, "retired");
    return rc;
}

/* The publication that holds the pin, applied after the release: its stage was not yet on its lane. */
static void publish_under_the_pin(struct fixture *f, const struct efs_txid *t, uint64_t claim)
{
    struct efs_txn_parts parts = parts_for(f, t);

    CHECK(stage_one(f, t, &parts, 0xB1, claim) == EFS_OK, "its stage");
    decide(f, t, &parts, EFS_TXN_COMMIT);
    CHECK(efs_meta_apply_txn_resolve(f->kv, t, f->lsh1, EFS_TXN_COMMIT) == EFS_OK, "the commit applies");
    finish(f, t, &parts, EFS_TXN_COMMIT);
    CHECK(gen_of(f, 1) == G(1, 0xB1) && efs_meta_apply_check(f->kv) == EFS_OK, "published, check");
}

/* Two reservations open, a pin that claims into the tail one, then the tail is taken back: released, the watermark
 * would end below the claim and the commit could never apply. It ends as a hole. */
static void test_release_under_a_pin(void)
{
    struct fixture f;
    struct efs_txid t;
    uint64_t off = 0, tail = 0, next = 0;

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK && reserve(&f, 2, &tail) == EFS_OK && tail == off + 100, "two reservations");
    mint(&t, 42);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, tail + 50) == EFS_OK, "pin into the tail one");
    CHECK(abandon(&f, 2, 43) == EFS_OK, "the tail is abandoned");
    CHECK(reserve(&f, 3, &next) == EFS_OK && next == tail + 100, "kept as a hole: the watermark stays");
    publish_under_the_pin(&f, &t, tail + 50);
    efs_kv_mem_free(f.kv);
}

static int cursor_is(const struct fixture *f, uint64_t watermark, uint32_t open)
{
    uint64_t w = 0, frontier = 0;
    uint32_t n = 0;
    return efs_meta_apply_append_state(f->kv, f->ino, &w, &frontier, &n) == EFS_OK && w == watermark && n == open;
}

/* st_size: the row's size and every lane's end, as stat() collects them. */
static uint64_t size_of(const struct fixture *f)
{
    struct coord_ctx cc = {f->kv, 0};
    struct efs_meta_stat st;
    return efs_meta_apply_getattr(f->kv, f->ino, coord_fn, &cc, &st) == EFS_OK ? st.size : 0;
}

/* With the tail as the only open reservation the cursor and its bars go with it: nothing bounds the publication, so
 * the range is taken back (K191) and the failed append leaves no length behind. */
static void test_release_of_the_only_reservation_under_a_pin(void)
{
    struct fixture f;
    struct efs_txid t;
    uint64_t off = 0, next = 0;

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK, "one reservation");
    mint(&t, 50);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, off + 50) == EFS_OK, "pin into it");
    CHECK(abandon(&f, 1, 51) == EFS_OK && size_of(&f) == off, "released: the size does not grow");
    CHECK(reserve(&f, 2, NULL) == EFS_ERR_BUSY, "a new reservation waits for that publication");
    publish_under_the_pin(&f, &t, off + 50);
    CHECK(size_of(&f) == off + 50 && reserve(&f, 3, &next) == EFS_OK && next == off + 50,
          "the size is its claim, and the next reservation starts there");
    efs_kv_mem_free(f.kv);
}

/* The same where an earlier reservation ended while this one was open: the cursor still goes with the last one. */
static void test_release_of_the_last_open_reservation_under_a_pin(void)
{
    struct fixture f;
    struct efs_txid t;
    uint64_t off = 0, tail = 0;

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK && reserve(&f, 2, &tail) == EFS_OK, "two reservations");
    CHECK(efs_meta_apply_append_resolve(f.kv, f.ino, off, EFS_META_APPEND_ABORTED_HOLE) == EFS_OK &&
          cursor_is(&f, tail + 100, 1), "the lower one ends first");
    mint(&t, 60);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, tail + 50) == EFS_OK, "pin into the open one");
    CHECK(abandon(&f, 2, 61) == EFS_OK && size_of(&f) == tail && cursor_is(&f, 0, 0), "released, no cursor left");
    publish_under_the_pin(&f, &t, tail + 50);
    CHECK(size_of(&f) == tail + 50, "the size is its claim");
    efs_kv_mem_free(f.kv);
}

/* Committed and not yet applied: the claim counts. */
static void test_release_under_a_committed_pin(void)
{
    struct fixture f;
    struct efs_txid t;
    uint64_t off = 0, tail = 0;

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK && reserve(&f, 2, &tail) == EFS_OK, "two reservations");
    mint(&t, 52);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, tail + 50) == EFS_OK && stage_one(&f, &t, &parts, 0xB1, tail) == EFS_OK,
          "pin into the tail one, a stage that claims nothing past it");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(abandon(&f, 2, 53) == EFS_OK && cursor_is(&f, tail + 100, 1), "a hole: the watermark stays");
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    CHECK(gen_of(&f, 1) == G(1, 0xB1) && efs_meta_apply_check(f.kv) == EFS_OK, "and the commit applies");
    efs_kv_mem_free(f.kv);
}

/* The hole stays after its publication aborts: the file shrinks over it and takes the next append. */
static void test_hole_whose_pin_aborts(void)
{
    struct fixture f;
    struct efs_txid t;
    uint64_t off = 0, tail = 0, next = 0;

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK && reserve(&f, 2, &tail) == EFS_OK, "two reservations");
    mint(&t, 54);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, tail + 50) == EFS_OK, "pin");
    CHECK(abandon(&f, 2, 55) == EFS_OK && cursor_is(&f, tail + 100, 1), "a hole");
    decide(&f, &t, &parts, EFS_TXN_ABORT);
    finish(&f, &t, &parts, EFS_TXN_ABORT);
    CHECK(efs_meta_apply_append_resolve(f.kv, f.ino, off, EFS_META_APPEND_ABORTED_HOLE) == EFS_OK &&
          size_of(&f) == tail + 100, "the last open one ends: the hole counts in the size");
    CHECK(shrink(&f) == EFS_OK && epoch_fence(&f) == EFS_OK && size_of(&f) == CS / 2, "ftruncate");
    CHECK(reserve(&f, 3, &next) == EFS_OK && next == CS / 2, "the next append starts at the new size");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    efs_kv_mem_free(f.kv);
}

static int copy_row(void *to, const uint8_t *key, uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    return efs_kv_put(to, key, klen, val, vlen) != EFS_OK;
}

/* The release plan reads stored rows only: the same answer from a store written out, closed and opened again. */
static void test_release_after_a_store_reopen(void)
{
    struct fixture f;
    struct efs_txid t;
    uint64_t off = 0, tail = 0;
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC};
    char dir[EFS_TEST_PATH];

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK && reserve(&f, 2, &tail) == EFS_OK, "two reservations");
    mint(&t, 56);
    struct efs_txn_parts parts = parts_for(&f, &t);
    CHECK(pin_claim(&f, &t, &parts, tail + 50) == EFS_OK, "pin");
    efs_test_path(dir, sizeof(dir), "efs-k211-reopen-XXXXXX");
    CHECK(efs_test_mkdtemp(dir) != NULL, "scratch directory");
    struct efs_kv *disk = efs_kv_lsm_open(dir, &cfg);
    CHECK(disk && efs_kv_scan(f.kv, copy_row, disk) == EFS_OK, "write out");
    if (!disk)
        return;
    efs_kv_lsm_close(disk);
    efs_kv_mem_free(f.kv);
    f.kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(f.kv != NULL, "reopen");
    if (!f.kv)
        return;
    CHECK(abandon(&f, 2, 57) == EFS_OK && cursor_is(&f, tail + 100, 1), "a hole");
    publish_under_the_pin(&f, &t, tail + 50);
    efs_kv_lsm_close(f.kv);
    DIR *d = opendir(dir);
    for (struct dirent *e; d && (e = readdir(d)) != NULL;) {
        char path[EFS_TEST_PATH + 256];
        if (e->d_name[0] == '.')
            continue;
        snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
        CHECK(unlink(path) == 0, "store file removed");
    }
    if (d)
        closedir(d);
    CHECK(rmdir(dir) == 0, "scratch directory removed");
}

/* Pins that take nothing back with them: one that claims up to the reservation's start, and one of a transaction
 * decided ABORT, not retired. */
static void test_release_beside_pins_that_do_not_count(void)
{
    struct fixture f;
    struct efs_txid t, u;
    uint64_t off = 0, tail = 0, next = 0;

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK && reserve(&f, 2, &tail) == EFS_OK, "two reservations");
    mint(&t, 47);
    struct efs_txn_parts parts = parts_for(&f, &t);
    mint(&u, 48);
    struct efs_txn_parts other = parts_for(&f, &u);
    CHECK(pin_claim(&f, &t, &parts, tail) == EFS_OK && pin_claim(&f, &u, &other, tail + 50) == EFS_OK, "two pins");
    decide(&f, &u, &other, EFS_TXN_ABORT);
    CHECK(abandon(&f, 2, 49) == EFS_OK && reserve(&f, 3, &next) == EFS_OK && next == tail, "released");
    efs_kv_mem_free(f.kv);
}

static int g_tail_claim_rc;
static uint64_t g_claim;
static void pin_before_the_release(void)
{
    struct efs_txn_parts p = parts_for(g_f, &g_pin);
    g_tail_claim_rc = pin_claim(g_f, &g_pin, &p, g_claim);
}

/* The cleanup of a revoked session takes the same reservation back: its owner is fenced first. */
static int cleanup(struct fixture *f, uint64_t off, uint64_t tag)
{
    struct efs_txid t;
    unsigned wait = 0;

    mint(&t, tag);
    CHECK(efs_session_fence_local(f->kv, f->ish, g_appender.client_uuid, 2) == EFS_OK, "fence the owner");
    return efs_meta_finish_append_fenced(f->kv, f->ino, f->row.generation, off, g_appender.client_uuid, 1, &t,
                                         &a_ops, f->kv, &wait);
}

/* The same pin, applied after the release read its rows and before its first PREPARE (before = 1) or while its
 * transaction stands (before = 0). Both callers of the release: the owner's abandon, the cleanup of its session. */
static void test_pin_during_a_release(int before, int fenced)
{
    struct fixture f;
    uint64_t off = 0, tail = 0;

    start(&f);
    /* A content epoch other than the new file's, which the release has to take from the row. */
    CHECK(shrink(&f) == EFS_OK && epoch_fence(&f) == EFS_OK &&
          efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK && f.row.content_epoch, "truncated once");
    CHECK(reserve(&f, 1, &off) == EFS_OK && reserve(&f, 2, &tail) == EFS_OK, "two reservations");
    g_f = &f;
    g_claim = tail + 50;
    mint(&g_pin, 44);
    g_tail_claim_rc = EFS_ERR_PROTO;
    arm(before ? EFS_KV_KIND_INODE : EFS_KV_KIND_APPEND_CUR, !before, pin_before_the_release);
    int rc = fenced ? cleanup(&f, tail, 45) : abandon(&f, 2, 45);
    CHECK(!g_hook, "the pin was sent");
    if (before) {
        CHECK(g_tail_claim_rc == EFS_OK, "pin admitted");
        CHECK(rc == EFS_ERR_BUSY, "so the release aborts");
        CHECK((fenced ? cleanup(&f, tail, 46) : abandon(&f, 2, 46)) == EFS_OK && cursor_is(&f, tail + 100, 1),
              "and the retry leaves a hole");
        publish_under_the_pin(&f, &g_pin, g_claim);
    } else {
        CHECK(g_tail_claim_rc == EFS_ERR_BUSY, "under the release's transaction: BUSY");
        uint64_t next = 0;
        CHECK(rc == EFS_OK && cursor_is(&f, tail, 1), "released");
        CHECK(fenced || (reserve(&f, 3, &next) == EFS_OK && next == tail), "and the next reservation gets it");
    }
    efs_kv_mem_free(f.kv);
}

/* The only open reservation, and a pin applied after the release read its rows: the release still commits. */
static void test_pin_during_a_lone_release(int fenced)
{
    struct fixture f;
    uint64_t off = 0;

    start(&f);
    CHECK(reserve(&f, 1, &off) == EFS_OK, "one reservation");
    g_f = &f;
    g_claim = off + 50;
    mint(&g_pin, 58);
    g_tail_claim_rc = EFS_ERR_PROTO;
    arm(EFS_KV_KIND_INODE, 0, pin_before_the_release);
    CHECK((fenced ? cleanup(&f, off, 59) : abandon(&f, 1, 59)) == EFS_OK && !g_hook, "released");
    CHECK(g_tail_claim_rc == EFS_OK && size_of(&f) == off, "pin admitted, the size does not grow");
    publish_under_the_pin(&f, &g_pin, g_claim);
    CHECK(size_of(&f) == off + 50, "the size is its claim");
    efs_kv_mem_free(f.kv);
}

int main(void)
{
    test_pin_first();
    test_reservation_first();
    test_stage_then_reservation_then_pin();
    test_atomic_append();
    test_inode_group_lane_without_row();
    test_every_pin_is_seen();
    test_pin_of_an_old_epoch();
    test_finished_transactions();
    test_pin_retired_while_a_stage_stands();
    test_late_pin_of_a_commit_past_a_reservation();
    test_pin_resend();
    test_pin_beside_a_reservation_in_flight();
    test_pin_before_the_reservation_prepares();
    test_release_under_a_pin();
    test_release_of_the_only_reservation_under_a_pin();
    test_release_of_the_last_open_reservation_under_a_pin();
    test_release_under_a_committed_pin();
    test_hole_whose_pin_aborts();
    test_release_after_a_store_reopen();
    test_release_beside_pins_that_do_not_count();
    test_pin_during_a_release(1, 0);
    test_pin_during_a_release(1, 1);
    test_pin_during_a_release(0, 0);
    test_pin_during_a_release(0, 1);
    test_pin_during_a_lone_release(0);
    test_pin_during_a_lone_release(1);
    if (failures) {
        fprintf(stderr, "test_k211_pin_claim: %d failures\n", failures);
        return 1;
    }
    printf("test_k211_pin_claim: reservation against publication pins, both orders PASS\n");
    return 0;
}
