/* W77 / K14: request-wide publication decision and read validation.
 *
 * One file, two chunks on different lane shards (chunk 1's lane is the
 * other metadata group in a cluster; here every shard shares one memory
 * KV). A unit publication PREPAREs both chunks' staged publications and
 * the FileID pin, DECIDEs once at the inode shard and RESOLVEs each shard,
 * through the same library entry points the host applies:
 *
 * 1. Staged requests are invisible, exclusive and idempotent: the stored
 *    mappings stay the previous ones, other writers of a staged chunk and
 *    other transactions are BUSY, the same request re-PREPAREs OK (host
 *    time excluded) and a changed one under the same txid is STALE.
 * 2. The pin keeps truncation and epoch fences BUSY until RETIRE.
 * 3. Readers: an undecided stage reads the previous mapping and is
 *    recorded for the collect's recheck, a committed unresolved one is
 *    BUSY, an aborted one reads the previous mapping, a reclaimed
 *    decision is BUSY, and an unreachable coordinator is an error.
 * 4. COMMIT applies every stage (idempotently), ABORT applies none, a
 *    refused PREPARE leaves nothing, DROP removes stages and pins, and
 *    recovery's pending scan finds a stranded publication. */
#include "efs/meta_apply.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/txn.h"
#include "efs/session.h"
#include "efs/put_ticket.h"
#include "efs/raft.h"
#include "efs/common.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static int failures;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, msg);     \
            failures++;                                                       \
        }                                                                     \
    } while (0)

#define T0 1000000000000000000ull
#define CS EFS_DEFAULT_CHUNK_SIZE

static const struct efs_meta_attrs g_at = { 1000, 1000, T0 };
static struct efs_opid g_session;

struct fixture {
    struct efs_kv *kv;
    efs_ino_t ino;
    struct efs_meta_row row;
    uint32_t ish, lsh1;
};

static void establish_session(struct efs_kv *kv)
{
    memset(&g_session, 0, sizeof(g_session));
    g_session.client_uuid[15] = 0x77;
    g_session.session_epoch = 1;
    g_session.seq = 1;
    for (uint32_t shard = 0; shard < EFS_SESSION_BITS; shard++)
        (void)efs_session_establish(kv, shard, g_session.client_uuid, 1);
}

/* K13: every staged publication names an admitted PUT ticket; `tag` is the
 * ticket sequence and the object name derives from it (G). */
static uint64_t G(uint32_t ci, uint64_t tag)
{
    return efs_meta_candidate_gen(g_session.client_uuid, 1, tag, ci, 0);
}

static struct efs_meta_pub pub_of(const struct fixture *f, uint32_t ci,
                                  uint64_t expected, uint64_t tag)
{
    struct efs_meta_pub p;
    struct efs_put_ticket t;

    memset(&p, 0, sizeof(p));
    p.ino = f->ino;
    p.chunk_index = ci;
    p.new_size = 2ull * CS;
    p.now = T0 + 10;
    p.expected_gen = expected ? G(ci, expected) : 0;
    p.candidate_gen = G(ci, tag);
    p.content_epoch = f->row.content_epoch;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.inode_gen = f->row.generation;
    p.mtime_gen = f->row.mtime_gen;
    p.lane_local = ci % EFS_META_LANES != 0; /* lane 1 lives off the inode shard */
    p.fresh_object = 1;
    p.ticketed = 1;
    p.put_id = g_session;
    p.put_id.seq = tag;
    p.publication_id = p.put_id;
    p.put_fragment_len = CS / 2;
    p.put_member_mask = 7;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        p.ch.nodes[i] = (efs_node_id_t)(i + 1);
        p.ch.checksums[i][0] = (uint8_t)tag;
    }
    /* Admit once; a published or retired ticket simply stays as it is. */
    if (efs_put_ticket_from_pub(&p, &t) == EFS_OK)
        (void)efs_put_ticket_admit(f->kv, &t);
    return p;
}

static void setup(struct fixture *f)
{
    struct efs_meta_pub p;

    memset(f, 0, sizeof(*f));
    f->kv = efs_kv_mem_create();
    CHECK(f->kv && efs_meta_apply_init(f->kv, T0) == EFS_OK, "init");
    establish_session(f->kv);
    CHECK(efs_meta_apply_create_file(f->kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "unit", &f->ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &f->row) == EFS_OK, "row");
    f->ish = efs_kv_inode_shard(f->ino);
    f->lsh1 = efs_kv_lane_shard(f->ino, 1);
    CHECK(f->ish == efs_kv_lane_shard(f->ino, 0) && f->lsh1 != f->ish,
          "lane 0 is the inode shard, lane 1 another");
    CHECK(efs_raft_shard_group(f->ish) != efs_raft_shard_group(f->lsh1),
          "adjacent chunks are in different metadata groups");
    CHECK(efs_meta_apply_activate_lanes_at(f->kv, f->ino, 1ull << 1,
                                           f->row.content_epoch) == EFS_OK &&
          efs_meta_apply_bootstrap_lane(f->kv, f->ino, f->row.generation, 1,
                                        f->row.content_epoch) == EFS_OK,
          "lane 1 registered and stamped");
    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &f->row) == EFS_OK, "row again");
    p = pub_of(f, 0, 0, 0xA0);
    CHECK(efs_meta_apply_publish(f->kv, &p) == EFS_OK, "base chunk 0");
    p = pub_of(f, 1, 0, 0xB0);
    CHECK(efs_meta_apply_publish(f->kv, &p) == EFS_OK, "base chunk 1");
    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &f->row) == EFS_OK, "row after base");
}

/* The participant order puts the inode shard where the coordinator lands,
 * exactly as the host does. */
static struct efs_txn_parts parts_for(const struct fixture *f, const struct efs_txid *t)
{
    struct efs_txn_parts p;

    memset(&p, 0, sizeof(p));
    p.n = 2;
    uint32_t at = efs_txn_hash(t) % 2;
    p.shard[at] = f->ish;
    p.shard[1 - at] = f->lsh1;
    return p;
}

static void mint(struct efs_txid *t, uint64_t n)
{
    uint64_t born = T0;
    memcpy(t->bytes, &born, 8);
    memcpy(t->bytes + 8, &n, 8);
}

/* `aborted`: the leader's hint (K136), the txid of the stage owner it read as ABORT-decided, or NULL. */
static int prep_chunk_hint(const struct fixture *f, const struct efs_txid *t,
                           const struct efs_txn_parts *parts, const struct efs_meta_pub *p,
                           const struct efs_txid *aborted)
{
    uint8_t key[EFS_KV_KEY_MAX], pay[EFS_PUB_STAGE_PREPARE_LEN];
    uint32_t kl = 0;
    uint8_t lane = (uint8_t)(p->chunk_index % EFS_META_LANES);
    int rc = efs_meta_pub_stage_encode(p, &g_session, pay);

    memset(pay + EFS_PUB_STAGE_LEN, 0, 16);
    if (aborted)
        memcpy(pay + EFS_PUB_STAGE_LEN, aborted->bytes, 16);
    if (rc == EFS_OK)
        rc = efs_kv_key_chunk(efs_kv_lane_shard(p->ino, lane), p->ino, p->inode_gen,
                              lane, p->chunk_index, key, &kl);
    return rc == EFS_OK ? efs_txn_apply_prepare(f->kv, EFS_TXN_PUBLISH, t, parts, key,
                                                kl, pay, sizeof(pay))
                        : rc;
}

static int prep_chunk(const struct fixture *f, const struct efs_txid *t,
                      const struct efs_txn_parts *parts, const struct efs_meta_pub *p)
{
    return prep_chunk_hint(f, t, parts, p, NULL);
}

static int prep_pin(const struct fixture *f, const struct efs_txid *t,
                    const struct efs_txn_parts *parts, uint64_t epoch)
{
    uint8_t key[EFS_KV_KEY_MAX], pin[EFS_PUB_PIN_LEN];
    uint32_t kl = 0;

    efs_meta_pub_pin_encode(f->row.generation, epoch, 2ull * CS, pin); /* the size pub_of() claims */
    if (efs_kv_key_inode(f->ish, f->ino, key, &kl) != EFS_OK)
        return EFS_ERR_INVAL;
    return efs_txn_apply_prepare(f->kv, EFS_TXN_PUBLISH, t, parts, key, kl, pin,
                                 sizeof(pin));
}

static uint64_t gen_of(const struct fixture *f, uint32_t ci)
{
    struct efs_meta_chunk ch;
    return efs_meta_apply_get_chunk(f->kv, f->ino, ci, &ch) == EFS_OK ? ch.generation : 0;
}

/* Coordinator lookup on the same KV; `fail` simulates an unreachable one. */
struct coord_ctx {
    struct efs_kv *kv;
    int fail;
};

static int coord_fn(void *ctx, const struct efs_txid *t, uint32_t shard, int *dec)
{
    struct coord_ctx *c = ctx;
    if (c->fail)
        return EFS_ERR_IO;
    return efs_txn_decision_get(c->kv, shard, t, dec);
}

static int epoch_fence(const struct fixture *f)
{
    return efs_meta_apply_epoch_fence(f->kv, f->ino);
}

static int shrink(const struct fixture *f)
{
    struct efs_meta_row r;
    struct efs_meta_truncate_lazy t;
    uint64_t e = 0;
    static uint64_t seq;

    if (efs_meta_apply_get_inode(f->kv, f->ino, &r) != EFS_OK)
        return EFS_ERR_IO;
    memset(&t, 0, sizeof(t));
    t.ino = f->ino;
    t.inode_gen = r.generation;
    t.expect_epoch = r.content_epoch;
    t.expect_base_size = r.base_size;
    t.size = CS / 2;
    t.mtime_ns = T0 + 100 + seq;
    t.kind = EFS_META_TRUNCATE_SHRINK;
    t.q.id = g_session;
    t.q.id.seq = ++seq;
    t.q.ack = seq - 1;
    return efs_meta_apply_truncate_lazy(f->kv, &t, &e);
}

static void test_encoding(void)
{
    struct fixture f;
    struct efs_meta_pub p, q;
    struct efs_opid s;
    uint8_t pay[EFS_PUB_STAGE_LEN];

    setup(&f);
    p = pub_of(&f, 1, 0xB0, 0xB1);
    p.delta_off = 7;
    p.delta_len = 9;
    p.delta_base_n = 2;
    p.delta_base_seq = 33;
    p.fresh_object = 1;
    CHECK(efs_meta_pub_stage_encode(&p, &g_session, pay) == EFS_OK, "encode");
    CHECK(efs_meta_pub_stage_decode(pay, sizeof(pay), &q, &s) == EFS_OK, "decode");
    CHECK(q.ino == p.ino && q.chunk_index == 1 && q.expected_gen == G(1, 0xB0) &&
          q.candidate_gen == G(1, 0xB1) && q.inode_gen == p.inode_gen && q.lane_local &&
          q.fresh_object && q.delta_off == 7 && q.delta_len == 9 &&
          q.delta_base_n == 2 && q.delta_base_seq == 33 &&
          !memcmp(q.ch.checksums, p.ch.checksums, sizeof(q.ch.checksums)) &&
          !memcmp(s.client_uuid, g_session.client_uuid, sizeof(s.client_uuid)) &&
          s.session_epoch == 1 && q.ticketed && q.put_id.seq == 0xB1 &&
          q.put_fragment_len == CS / 2 && q.put_member_mask == 7 &&
          !memcmp(&q.put_id, &q.publication_id, sizeof(q.put_id)), "round trip");
    p.missing_mask = 4;
    CHECK(efs_meta_pub_stage_encode(&p, &g_session, pay) == EFS_OK &&
          efs_meta_pub_stage_decode(pay, sizeof(pay), &q, NULL) == EFS_OK &&
          q.missing_mask == 4, "the W154 missing mask rides the stage");
    p.missing_mask = 5;
    CHECK(efs_meta_pub_stage_encode(&p, &g_session, pay) == EFS_ERR_INVAL,
          "two missing fragments are never staged");
    p.missing_mask = 0;
    p.ticketed = 0;
    CHECK(efs_meta_pub_stage_encode(&p, &g_session, pay) == EFS_ERR_INVAL,
          "K13: an unticketed publication is never staged");
    p.ticketed = 1;
    p.put_id.session_epoch = 2;
    CHECK(efs_meta_pub_stage_encode(&p, &g_session, pay) == EFS_ERR_INVAL,
          "the ticket stream is the REPORT session's");
    p.put_id.session_epoch = 1;
    CHECK(efs_meta_pub_stage_encode(&p, &g_session, pay) == EFS_OK, "encode again");
    pay[0] = 9;
    CHECK(efs_meta_pub_stage_decode(pay, sizeof(pay), &q, NULL) == EFS_ERR_PROTO,
          "unknown version refused");
    CHECK(efs_meta_pub_stage_decode(pay, sizeof(pay) - 1, &q, NULL) == EFS_ERR_PROTO,
          "short payload refused");
    p.durable_result = 1;
    CHECK(efs_meta_pub_stage_encode(&p, &g_session, pay) == EFS_ERR_INVAL,
          "a receipt publication is not staged");
    p.durable_result = 0;
    p.inode_gen = 0;
    CHECK(efs_meta_pub_stage_encode(&p, &g_session, pay) == EFS_ERR_INVAL,
          "a stage names its FileID");
    efs_kv_mem_free(f.kv);
}

/* K121 round 3: the lane value keeps seq in bytes 24..31 (rows.c unpack_lane). */
static uint64_t lane_seq(const struct fixture *f, uint8_t lane)
{
    uint8_t k[EFS_KV_KEY_MAX], v[256];
    uint32_t kl = 0, vl = sizeof(v);
    uint64_t seq = 0;

    if (efs_kv_key_lane(efs_kv_lane_shard(f->ino, lane), f->ino, f->row.generation, lane, k,
                        &kl) != EFS_OK || efs_kv_get(f->kv, k, kl, v, &vl) != EFS_OK || vl < 32)
        return 0;
    for (int i = 0; i < 8; i++)
        seq = (seq << 8) | v[24 + i];
    return seq;
}

static void test_commit(void)
{
    struct fixture f;
    struct efs_txid t, t2;
    struct efs_txn_parts parts, parts2;
    struct efs_meta_pub p0, p1, other;
    struct efs_txn_pending pend;
    struct coord_ctx cc;
    struct efs_txn_pending_rec recs[8];
    uint32_t n = 0;
    int moved = -1;
    uint64_t seq0, seq1;

    setup(&f);
    cc.kv = f.kv;
    cc.fail = 0;
    mint(&t, 1);
    parts = parts_for(&f, &t);
    CHECK(efs_txn_coordinator(&t, &parts) == f.ish, "coordinator is the inode shard");
    p0 = pub_of(&f, 0, 0xA0, 0xA1);
    p1 = pub_of(&f, 1, 0xB0, 0xB1);
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK, "stage chunk 0");
    CHECK(prep_chunk(&f, &t, &parts, &p1) == EFS_OK, "stage chunk 1");
    CHECK(prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK, "pin");
    {
        /* K13: the owner cannot abandon a ticket a pending stage may publish. */
        struct efs_put_ticket tk;
        uint32_t state = 0;
        CHECK(efs_put_ticket_from_pub(&p1, &tk) == EFS_OK &&
              efs_put_ticket_settle(f.kv, &tk) == EFS_ERR_BUSY &&
              efs_put_ticket_get(f.kv, &tk, &state) == EFS_OK &&
              state == EFS_PUT_TICKET_ADMITTED, "settle waits for a staged ticket");
        /* K225: the reject-only SETTLE is refused the same way, and the ticket still reads ADMITTED: the client asks again */
        CHECK(efs_put_ticket_reject_only(f.kv, &tk) == EFS_ERR_BUSY &&
              efs_put_ticket_get(f.kv, &tk, &state) == EFS_OK &&
              state == EFS_PUT_TICKET_ADMITTED, "reject-only waits for a staged ticket");
    }

    /* 1. invisible, exclusive, idempotent */
    CHECK(gen_of(&f, 0) == G(0, 0xA0) && gen_of(&f, 1) == G(1, 0xB0), "previous mappings stay");
    other = pub_of(&f, 1, 0xB0, 0xC1);
    CHECK(efs_meta_apply_publish(f.kv, &other) == EFS_ERR_BUSY,
          "an ordinary writer of a staged chunk is BUSY");
    mint(&t2, 2);
    parts2 = parts_for(&f, &t2);
    CHECK(prep_chunk(&f, &t2, &parts2, &other) == EFS_ERR_BUSY,
          "another publication of a staged chunk is BUSY");
    CHECK(prep_chunk(&f, &t, &parts, &p1) == EFS_OK, "same request re-PREPAREs");
    other = p1;
    other.now += 5;
    CHECK(prep_chunk(&f, &t, &parts, &other) == EFS_OK,
          "host time is not part of the request");
    other = p1;
    other.candidate_gen = 0xB9;
    CHECK(prep_chunk(&f, &t, &parts, &other) == EFS_ERR_STALE,
          "a changed request under one txid is STALE");
    CHECK(prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK, "pin re-PREPAREs");
    CHECK(efs_txn_scan_pending(f.kv, f.lsh1, recs, 8, &n) == EFS_OK && n == 1 &&
          !memcmp(recs[0].t.bytes, t.bytes, EFS_TXN_ID_LEN) && !recs[0].pin_only,
          "recovery finds the staged publication, not just a retention pin");

    CHECK(efs_txn_scan_pending(f.kv, f.ish, recs, 8, &n) == EFS_OK && n == 1 &&
          !recs[0].pin_only, "chunk stage plus a pin remains unresolved work");

    /* 2. the pin keeps the epoch still */
    CHECK(epoch_fence(&f) == EFS_ERR_BUSY, "epoch fence BUSY while pinned");
    CHECK(shrink(&f) == EFS_ERR_BUSY, "shrinking truncate BUSY while pinned");
    CHECK(efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_ERR_BUSY, "pinned");

    /* 3. undecided: the previous mapping, recorded for the recheck */
    memset(&pend, 0, sizeof(pend));
    CHECK(efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 0, coord_fn, &cc,
                                     &pend) == EFS_OK &&
          efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc,
                                     &pend) == EFS_OK && pend.n == 1,
          "undecided stages read as before, one transaction to recheck");
    cc.fail = 1;
    CHECK(efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc,
                                     &pend) == EFS_ERR_IO,
          "an unreachable coordinator is never absence");
    cc.fail = 0;
    CHECK(efs_txn_pending_recheck(&pend, coord_fn, &cc, &moved) == EFS_OK && !moved,
          "still undecided");

    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK,
          "decide commit");
    CHECK(efs_txn_pending_recheck(&pend, coord_fn, &cc, &moved) == EFS_OK && moved,
          "the decision moved under the collect");
    CHECK(efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc,
                                     NULL) == EFS_ERR_BUSY,
          "committed and unresolved: BUSY, never the old mapping");

    /* 4. resolve, lane first: a reader of the unresolved one stays BUSY */
    seq0 = lane_seq(&f, 0);
    seq1 = lane_seq(&f, 1);
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK,
          "resolve lane 1");
    CHECK(lane_seq(&f, 1) > seq1, "K121: a staged publication's RESOLVE bumps its lane seq (lane 1)");
    CHECK(gen_of(&f, 1) == G(1, 0xB1) && gen_of(&f, 0) == G(0, 0xA0), "lane 1 applied");
    CHECK(efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL) ==
              EFS_ERR_NOT_FOUND, "its stage left in the same batch");
    CHECK(efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 0, coord_fn, &cc,
                                     NULL) == EFS_ERR_BUSY,
          "the other chunk is BUSY until resolved");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK,
          "resolve inode shard");
    CHECK(gen_of(&f, 0) == G(0, 0xA1), "chunk 0 applied");
    CHECK(lane_seq(&f, 0) > seq0, "K121: a staged publication's RESOLVE bumps its lane seq (lane 0)");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK &&
          gen_of(&f, 0) == G(0, 0xA1) && gen_of(&f, 1) == G(1, 0xB1), "re-RESOLVE is idempotent");
    {
        struct efs_put_ticket tk;
        uint32_t state = 0;
        CHECK(efs_put_ticket_from_pub(&p1, &tk) == EFS_OK &&
              efs_put_ticket_get(f.kv, &tk, &state) == EFS_OK &&
              state == EFS_PUT_TICKET_PUBLISHED, "K13: RESOLVE COMMIT publishes the ticket");
    }
    CHECK(prep_chunk(&f, &t2, &parts2, &other) == EFS_ERR_STALE,
          "a publication built on the old base is STALE after commit");
    CHECK(shrink(&f) == EFS_ERR_BUSY, "the pin outlives RESOLVE");
    CHECK(efs_txn_scan_pending(f.kv, f.ish, recs, 8, &n) == EFS_OK && n == 1 &&
          recs[0].pin_only, "resolved publication retains only its decision pin");
    CHECK(prep_pin(&f, &t2, &parts2, f.row.content_epoch) == EFS_OK,
          "second publication pin for scan overflow");
    CHECK(efs_txn_scan_pending(f.kv, f.ish, recs, 1, &n) == EFS_OK && n == 1 &&
          !recs[0].pin_only, "a partial page never certifies pin-only ownership");
    CHECK(efs_txn_drop(f.kv, &t2, f.ish) == EFS_OK, "drop second scan pin");
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "retire");
    CHECK(efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK, "unpinned");
    CHECK(efs_txn_scan_pending(f.kv, f.ish, recs, 8, &n) == EFS_OK && n == 0,
          "nothing left for recovery");
    CHECK(epoch_fence(&f) == EFS_OK, "fences proceed after RETIRE");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    efs_kv_mem_free(f.kv);
}

static void test_abort_and_refusals(void)
{
    struct fixture f;
    struct efs_txid t;
    struct efs_txn_parts parts, bad;
    struct efs_meta_pub p0, p1;
    struct coord_ctx cc;
    uint32_t n = 0;
    struct efs_txn_pending_rec recs[4];

    setup(&f);
    cc.kv = f.kv;
    cc.fail = 0;
    mint(&t, 3);
    parts = parts_for(&f, &t);
    p0 = pub_of(&f, 0, 0xA0, 0xA2);
    p1 = pub_of(&f, 1, 0xB0, 0xB2);
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK &&
          prep_chunk(&f, &t, &parts, &p1) == EFS_OK &&
          prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK, "prepare");
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK,
          "decide abort");
    CHECK(efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc,
                                     NULL) == EFS_OK, "aborted: the previous mapping");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_ABORT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_ABORT) == EFS_OK,
          "resolve abort");
    CHECK(gen_of(&f, 0) == G(0, 0xA0) && gen_of(&f, 1) == G(1, 0xB0), "nothing applied");
    CHECK(efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 0, NULL, NULL) ==
              EFS_ERR_NOT_FOUND &&
          efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL) ==
              EFS_ERR_NOT_FOUND, "stages gone");
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK &&
          efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK,
          "retired abort unpins");

    /* A refused PREPARE writes nothing. */
    mint(&t, 4);
    parts = parts_for(&f, &t);
    p1 = pub_of(&f, 1, 0xBF, 0xB3);
    CHECK(prep_chunk(&f, &t, &parts, &p1) == EFS_ERR_STALE, "wrong base is STALE");
    CHECK(efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL) ==
              EFS_ERR_NOT_FOUND, "a refused PREPARE stages nothing");
    CHECK(prep_pin(&f, &t, &parts, f.row.content_epoch + 1) == EFS_ERR_STALE,
          "a pin at another epoch is STALE");
    bad = parts;
    bad.shard[0] = parts.shard[1];
    bad.shard[1] = parts.shard[0];
    if (efs_txn_coordinator(&t, &bad) != f.ish)
        CHECK(prep_pin(&f, &t, &bad, f.row.content_epoch) == EFS_ERR_INVAL,
              "a pin whose shard is not the coordinator is refused");
    {
        uint8_t key[EFS_KV_KEY_MAX], pay[EFS_PUB_STAGE_PREPARE_LEN];
        uint32_t kl = 0;
        p1 = pub_of(&f, 1, 0xB0, 0xB3);
        memset(pay + EFS_PUB_STAGE_LEN, 0, 16);
        CHECK(efs_meta_pub_stage_encode(&p1, &g_session, pay) == EFS_OK &&
              efs_kv_key_chunk(f.lsh1, f.ino, f.row.generation, 1, 65, key, &kl) == EFS_OK &&
              efs_txn_apply_prepare(f.kv, EFS_TXN_PUBLISH, &t, &parts, key, kl, pay,
                                    sizeof(pay)) == EFS_ERR_INVAL,
              "a stage under another chunk's key is refused");
    }

    /* DROP removes what an abandoned PREPARE left. */
    p0 = pub_of(&f, 0, 0xA0, 0xA4);
    p1 = pub_of(&f, 1, 0xB0, 0xB4);
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK &&
          prep_chunk(&f, &t, &parts, &p1) == EFS_OK &&
          prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK, "prepare again");
    CHECK(efs_txn_scan_pending(f.kv, f.ish, recs, 4, &n) == EFS_OK && n == 1,
          "stranded publication is pending on the inode shard");
    CHECK(efs_txn_drop(f.kv, &t, f.ish) == EFS_OK &&
          efs_txn_drop(f.kv, &t, f.lsh1) == EFS_OK, "drop");
    CHECK(efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK &&
          efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 0, NULL, NULL) ==
              EFS_ERR_NOT_FOUND &&
          efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL) ==
              EFS_ERR_NOT_FOUND, "drop removed stages and pin");
    CHECK(gen_of(&f, 0) == G(0, 0xA0) && gen_of(&f, 1) == G(1, 0xB0), "drop applied nothing");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    efs_kv_mem_free(f.kv);
}

/* K43: an abort-decided but unresolved stage is reaped on contact.
 * A lost coordinator's unit leaves staged publications whose ABORT is
 * decided while their RESOLVEs are still in flight (a leader change, a
 * saturated apply, a restarted replica); a new writer's PREPARE of the
 * same chunk must not BUSY for that whole window. */
static void test_reap_aborted_on_contact(void)
{
    struct fixture f;
    struct efs_txid t, t2;
    struct efs_txn_parts parts, parts2;
    struct efs_meta_pub p0, p1;

    setup(&f);
    mint(&t, 7);
    parts = parts_for(&f, &t);
    p0 = pub_of(&f, 0, 0xA0, 0xC0);
    p1 = pub_of(&f, 1, 0xB0, 0xC2);
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK &&
          prep_chunk(&f, &t, &parts, &p1) == EFS_OK, "prepare");

    mint(&t2, 8);
    parts2 = parts_for(&f, &t2);
    p0 = pub_of(&f, 0, 0xA0, 0xC4);
    CHECK(prep_chunk(&f, &t2, &parts2, &p0) == EFS_ERR_BUSY,
          "an undecided stage blocks contact: BUSY");

    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK,
          "decide abort");
    CHECK(prep_chunk(&f, &t2, &parts2, &p0) == EFS_ERR_BUSY,
          "K136: the apply reads no decision: without the leader's hint the stage stays, BUSY");
    {
        struct efs_txid other = t2;
        other.bytes[15] ^= 1;
        CHECK(prep_chunk_hint(&f, &t2, &parts2, &p0, &other) == EFS_ERR_BUSY,
              "a hint naming another owner reaps nothing");
    }
    CHECK(prep_chunk_hint(&f, &t2, &parts2, &p0, &t) == EFS_OK,
          "the leader's hint (the owner, read ABORT) reaps the stage on contact, the new PREPARE lands");

    /* The reaped stage is really t2's now: a third txn meets it BUSY, and
     * the dead txn's late RESOLVE removes the chunk-1 stage and leaves
     * t2's alone. */
    {
        struct efs_txid t3;
        mint(&t3, 9);
        struct efs_txn_parts parts3 = parts_for(&f, &t3);
        struct efs_meta_pub q0 = pub_of(&f, 0, 0xA0, 0xC6);
        CHECK(prep_chunk(&f, &t3, &parts3, &q0) == EFS_ERR_BUSY,
              "the re-staged chunk blocks a third txn");
    }
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_ABORT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_ABORT) == EFS_OK,
          "the late resolve after a contact reap is a no-op");
    CHECK(prep_chunk(&f, &t2, &parts2, &p0) == EFS_OK,
          "t2's stage is idempotent past the dead txn's resolve");

    /* A COMMIT-decided stage is never reaped: contact stays BUSY until the
     * resolve commits it. */
    {
        struct efs_txid t4, t5;
        mint(&t4, 10);
        struct efs_txn_parts parts4 = parts_for(&f, &t4);
        struct efs_meta_pub r1 = pub_of(&f, 1, 0xB0, 0xC8);
        CHECK(prep_chunk(&f, &t4, &parts4, &r1) == EFS_OK, "t4 prepares chunk 1");
        CHECK(efs_txn_decide_parts(f.kv, f.ish, &t4, &parts4, EFS_TXN_COMMIT) == EFS_OK,
              "t4 commit-decided");
        mint(&t5, 11);
        struct efs_txn_parts parts5 = parts_for(&f, &t5);
        struct efs_meta_pub r5 = pub_of(&f, 1, 0xB0, 0xCA);
        CHECK(prep_chunk(&f, &t5, &parts5, &r5) == EFS_ERR_BUSY,
              "a commit-decided stage is never reaped");
        CHECK(efs_meta_apply_txn_resolve(f.kv, &t4, f.lsh1, EFS_TXN_COMMIT) == EFS_OK,
              "resolve commit");
        CHECK(gen_of(&f, 1) == G(1, 0xC8), "the commit applied t4's image");
    }
    efs_kv_mem_free(f.kv);
}

/* A reclaimed decision is unknown: a straggler stage is BUSY to readers. */
static void test_unknown_decision(void)
{
    struct fixture f;
    struct efs_txid t;
    struct efs_txn_parts parts;
    struct efs_meta_pub p1;
    struct coord_ctx cc;

    setup(&f);
    cc.kv = f.kv;
    cc.fail = 0;
    mint(&t, 5);
    parts = parts_for(&f, &t);
    p1 = pub_of(&f, 1, 0xB0, 0xB5);
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK &&
          efs_txn_retire(f.kv, f.ish, &t, T0) == EFS_OK, "retired decision");
    /* Retire far later reclaims the tombstone (txn.h retention). */
    {
        struct efs_txid other;
        mint(&other, 6);
        CHECK(efs_txn_decide_parts(f.kv, f.ish, &other, &parts, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_retire(f.kv, f.ish, &other,
                             T0 + 10 * EFS_TXN_DECISION_RETAIN_NS) == EFS_OK,
              "a later retire reclaims the first tombstone");
    }
    int dec = 0;
    CHECK(efs_txn_decision_get(f.kv, f.ish, &t, &dec) == EFS_ERR_STALE,
          "the first decision is reclaimed: unknown");
    CHECK(prep_chunk(&f, &t, &parts, &p1) == EFS_OK, "straggler PREPARE");
    CHECK(efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc,
                                     NULL) == EFS_ERR_BUSY,
          "an unknown decision is BUSY, never the old mapping");
    efs_kv_mem_free(f.kv);
}

/* K122 round 4: a record of a multi-chunk unit that the stamp guard refuses at PREPARE must leave its ticket REJECTED,
 * as the single-chunk path does; an ADMITTED ticket makes the client resend the same object for ever. */
static void test_k122_late_prepare(void)
{
    struct fixture f;
    struct efs_txid t;
    struct efs_txn_parts parts;
    struct efs_meta_pub oldp, newp;
    struct efs_put_ticket tk;
    uint32_t st = 0;

    setup(&f);
    oldp = pub_of(&f, 1, 0, 0xB2);
    oldp.unconditional = 1;
    newp = pub_of(&f, 1, 0, 0xB3);
    newp.unconditional = 1;
    CHECK(efs_meta_apply_publish(f.kv, &newp) == EFS_OK, "the newer image publishes");
    mint(&t, 9);
    parts = parts_for(&f, &t);
    CHECK(prep_chunk(&f, &t, &parts, &oldp) == EFS_ERR_STALE, "the older image is refused at PREPARE");
    CHECK(efs_put_ticket_from_pub(&oldp, &tk) == EFS_OK && efs_put_ticket_get(f.kv, &tk, &st) == EFS_OK &&
          st == EFS_PUT_TICKET_REJECTED, "its ticket is REJECTED in the same apply");
    CHECK(efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL) == EFS_ERR_NOT_FOUND,
          "nothing is staged");
    efs_kv_mem_free(f.kv);
}

/* The reason publish_inner_as reports is this call's: a late-image refusal leaves LATE_IMAGE on the thread, and
 * the PREPARE of another ticketed record that fails with a plain STALE (the file was unlinked) must not read it
 * and reject that ADMITTED ticket as a late image. */
static void test_reason_reset(void)
{
    struct fixture f;
    struct efs_txid t;
    struct efs_txn_parts parts;
    struct efs_meta_pub oldp, newp, other;
    struct efs_put_ticket tk;
    uint32_t st = 0;

    setup(&f);
    oldp = pub_of(&f, 1, 0, 0xB2);
    oldp.unconditional = 1;
    newp = pub_of(&f, 1, 0, 0xB3);
    newp.unconditional = 1;
    other = pub_of(&f, 0, 0xA0, 0xA5);
    CHECK(efs_meta_apply_publish(f.kv, &newp) == EFS_OK, "the newer image publishes");
    CHECK(efs_meta_apply_publish(f.kv, &oldp) == EFS_ERR_STALE &&
          efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_LATE_IMAGE, "a late-image refusal leaves its reason");
    CHECK(efs_meta_apply_unlink(f.kv, EFS_ROOT_INO, "unit", T0 + 20) == EFS_OK, "unlink");
    mint(&t, 11);
    parts = parts_for(&f, &t);
    CHECK(prep_chunk(&f, &t, &parts, &other) == EFS_ERR_STALE, "the unlinked file's PREPARE is refused STALE");
    CHECK(efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_NONE, "the reason is this call's, not the previous call's");
    CHECK(efs_put_ticket_from_pub(&other, &tk) == EFS_OK && efs_put_ticket_get(f.kv, &tk, &st) == EFS_OK &&
          st == EFS_PUT_TICKET_ADMITTED, "the ticket was not rejected as a late image");
    efs_kv_mem_free(f.kv);
}

/* A late image refused while ANOTHER unit has the chunk staged: the chunk row cannot move until that stage
 * resolves, so the object can never publish; its ticket is REJECTED at once (put-lifecycle.md), not left
 * ADMITTED for the client to resend identically. */
static void test_late_under_other_stage(void)
{
    struct fixture f;
    struct efs_txid t;
    struct efs_txn_parts parts;
    struct efs_meta_pub oldp, newp, staged;
    struct efs_put_ticket tk;
    uint32_t st = 0;

    setup(&f);
    oldp = pub_of(&f, 1, 0, 0xB2);
    oldp.unconditional = 1;
    newp = pub_of(&f, 1, 0, 0xB3);
    newp.unconditional = 1;
    staged = pub_of(&f, 1, 0, 0xB4);
    staged.unconditional = 1;
    CHECK(efs_meta_apply_publish(f.kv, &newp) == EFS_OK, "the newer image publishes");
    mint(&t, 12);
    parts = parts_for(&f, &t);
    CHECK(prep_chunk(&f, &t, &parts, &staged) == EFS_OK, "another unit stages the chunk");
    CHECK(efs_meta_apply_publish(f.kv, &oldp) == EFS_ERR_STALE &&
          efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_LATE_IMAGE, "the older image is refused as late");
    CHECK(efs_put_ticket_from_pub(&oldp, &tk) == EFS_OK && efs_put_ticket_get(f.kv, &tk, &st) == EFS_OK &&
          st == EFS_PUT_TICKET_REJECTED, "its ticket is REJECTED in the same apply, stage or not");
    efs_kv_mem_free(f.kv);
}


/* K136: the apply of one Raft group never reads the other group's rows. Two replicas apply the same
 * log of the stage group; the owner's ABORT (written by the other group) lands at different positions
 * of that other group relative to it. With the leader's hint in the entry both must end identical,
 * whatever the hint says. */
struct dump { uint64_t h; unsigned n; };
static int dump_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    struct dump *d = u;
    uint64_t x = 1469598103934665603ull;
    for (uint32_t i = 0; i < kl; i++) x = (x ^ k[i]) * 1099511628211ull;
    for (uint32_t i = 0; i < vl; i++) x = (x ^ v[i]) * 1099511628211ull;
    d->h += x * 0x9E3779B97F4A7C15ull;
    d->n++;
    return 0;
}

static void test_two_kvs_decide_positions(void)
{
    for (int hinted = 0; hinted < 2; hinted++) {
        struct fixture a, b;
        struct efs_txid t, t2;
        struct efs_txn_parts parts, parts2;
        struct efs_meta_pub p0;
        struct dump da = {0, 0}, db = {0, 0};
        int ra, rb;

        setup(&a);
        setup(&b);
        mint(&t, 7);
        mint(&t2, 8);
        parts = parts_for(&a, &t);
        parts2 = parts_for(&a, &t2);
        p0 = pub_of(&a, 0, 0xA0, 0xC0);
        (void)pub_of(&b, 0, 0xA0, 0xC0);
        CHECK(prep_chunk(&a, &t, &parts, &p0) == EFS_OK && prep_chunk(&b, &t, &parts, &p0) == EFS_OK,
              "both replicas stage the first owner");
        p0 = pub_of(&a, 0, 0xA0, 0xC4);
        (void)pub_of(&b, 0, 0xA0, 0xC4);
        /* A has the other group's ABORT already; B has not applied it yet. */
        CHECK(efs_txn_decide_parts(a.kv, a.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK, "A: decide");
        ra = prep_chunk_hint(&a, &t2, &parts2, &p0, hinted ? &t : NULL);
        rb = prep_chunk_hint(&b, &t2, &parts2, &p0, hinted ? &t : NULL);
        CHECK(ra == rb, "the same entry gives the same verdict on both replicas");
        CHECK(ra == (hinted ? EFS_OK : EFS_ERR_BUSY), "verdict follows the leader's hint alone");
        CHECK(efs_txn_decide_parts(b.kv, b.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK, "B: decide, later");
        CHECK(efs_kv_scan(a.kv, dump_cb, &da) == EFS_OK && efs_kv_scan(b.kv, dump_cb, &db) == EFS_OK &&
              da.h == db.h && da.n == db.n, "the two key spaces are identical");
        efs_kv_mem_free(a.kv);
        efs_kv_mem_free(b.kv);
    }
}

/* K136: the leader's hint. It names the stage owner only when the coordinator answers ABORT for it:
 * UNDECIDED, COMMIT, a failing coordinator, the proposer's own stage and an empty chunk give zeros. */
static int hint_of(const struct fixture *f, const struct efs_txid *self, struct coord_ctx *cc,
                   const struct efs_meta_pub *p, uint8_t out[16])
{
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    uint8_t lane = (uint8_t)(p->chunk_index % EFS_META_LANES);

    CHECK(efs_kv_key_chunk(efs_kv_lane_shard(p->ino, lane), p->ino, p->inode_gen, lane,
                           p->chunk_index, key, &kl) == EFS_OK, "chunk key");
    return efs_meta_pub_stage_abort_hint(f->kv, key, kl, self, coord_fn, cc, out);
}

static void test_stage_abort_hint(void)
{
    static const uint8_t zero[16];
    struct fixture f;
    struct efs_txid t, other;
    struct efs_txn_parts parts;
    struct efs_meta_pub p0, p1;
    struct coord_ctx cc;
    uint8_t out[16];

    setup(&f);
    cc.kv = f.kv;
    cc.fail = 0;
    mint(&t, 7);
    mint(&other, 8);
    parts = parts_for(&f, &t);
    p0 = pub_of(&f, 0, 0xA0, 0xC0);
    p1 = pub_of(&f, 1, 0xB0, 0xC2);
    memset(out, 0xEE, sizeof(out));
    CHECK(hint_of(&f, &other, &cc, &p0, out) == EFS_OK && !memcmp(out, zero, 16), "no stage: no hint");
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK && prep_chunk(&f, &t, &parts, &p1) == EFS_OK, "stage");
    memset(out, 0xEE, sizeof(out));
    CHECK(hint_of(&f, &other, &cc, &p0, out) == EFS_OK && !memcmp(out, zero, 16), "UNDECIDED: no hint");
    CHECK(hint_of(&f, &t, &cc, &p0, out) == EFS_OK && !memcmp(out, zero, 16), "self as owner: no hint");
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK, "decide commit");
    memset(out, 0xEE, sizeof(out));
    CHECK(hint_of(&f, &other, &cc, &p0, out) == EFS_OK && !memcmp(out, zero, 16),
          "COMMIT: no hint (a hint on a committed owner would reap a live stage)");
    efs_kv_mem_free(f.kv);

    setup(&f);
    cc.kv = f.kv;
    parts = parts_for(&f, &t);
    p0 = pub_of(&f, 0, 0xA0, 0xC0);
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK, "stage, decide abort");
    memset(out, 0, sizeof(out));
    CHECK(hint_of(&f, &other, &cc, &p0, out) == EFS_OK && !memcmp(out, t.bytes, 16),
          "ABORT: the hint names the owner");
    memset(out, 0xEE, sizeof(out));
    CHECK(hint_of(&f, &t, &cc, &p0, out) == EFS_OK && !memcmp(out, zero, 16),
          "ABORT but the owner is the proposer itself: no hint");
    cc.fail = 1;
    memset(out, 0xEE, sizeof(out));
    CHECK(hint_of(&f, &other, &cc, &p0, out) == EFS_OK && !memcmp(out, zero, 16),
          "coordinator error: no hint, no failure (BUSY stands)");
    cc.fail = 0;
    CHECK(efs_meta_pub_stage_abort_hint(NULL, NULL, 0, &other, coord_fn, &cc, out) == EFS_ERR_INVAL,
          "bad arguments");
    efs_kv_mem_free(f.kv);
}

/* K136 site 1: a UTIMENS entry touches only rows of the group it is applied in. The fixture's file has lane 0 in the
 * inode's group and lane 1 in the other; the lane entry (lane_bits) never reads the inode row, the home entry fences
 * only its own lanes. Two KVs that apply the pair in opposite orders end identical. */
static void test_utimens_own_group(void)
{
    struct fixture a, b, *k2[2] = {&a, &b};
    struct dump da = {0, 0}, db = {0, 0};
    uint8_t home, other;

    setup(&a);
    setup(&b);
    home = efs_raft_shard_group(a.ish);
    other = efs_raft_shard_group(a.lsh1);
    for (int i = 0; i < 2; i++) {
        struct fixture *f = k2[i];
        struct efs_meta_utimens lane_u, home_u;
        uint64_t s0 = lane_seq(f, 0), s1 = lane_seq(f, 1);
        struct efs_meta_row r;

        memset(&lane_u, 0, sizeof(lane_u));
        lane_u.mask = EFS_META_SET_MTIME;
        lane_u.mtime = T0 + 50;
        lane_u.mtime_gen = f->row.mtime_gen + 1;
        lane_u.expect_gen = f->row.generation;
        lane_u.lane_bits = 3;   /* both lanes named: only the entry's own group may be touched */
        lane_u.group_set = 1;
        lane_u.group = other;
        home_u = lane_u;
        home_u.lane_bits = 0;
        home_u.group = home;
        if (i == 0) {
            CHECK(efs_meta_apply_utimens(f->kv, f->ino, T0 + 60, &lane_u) == EFS_OK, "lane entry");
            CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &r) == EFS_OK && r.mtime_gen == f->row.mtime_gen,
                  "the lane entry leaves the inode row alone although this KV holds it");
            CHECK(lane_seq(f, 1) == s1 + 1 && lane_seq(f, 0) == s0, "the lane entry fences its own group's lane only");
            CHECK(efs_meta_apply_utimens(f->kv, f->ino, T0 + 61, &home_u) == EFS_OK, "home entry");
        } else {
            CHECK(efs_meta_apply_utimens(f->kv, f->ino, T0 + 61, &home_u) == EFS_OK, "home entry first");
            CHECK(lane_seq(f, 1) == s1 && lane_seq(f, 0) == s0 + 1,
                  "the home entry fences its own group's lane only (the other group's lane waits for its entry)");
            CHECK(efs_meta_apply_utimens(f->kv, f->ino, T0 + 60, &lane_u) == EFS_OK, "lane entry second");
        }
        CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &r) == EFS_OK && r.mtime_gen == f->row.mtime_gen + 1 &&
              lane_seq(f, 0) == s0 + 1 && lane_seq(f, 1) == s1 + 1, "both applied once");
    }
    CHECK(efs_kv_scan(a.kv, dump_cb, &da) == EFS_OK && efs_kv_scan(b.kv, dump_cb, &db) == EFS_OK &&
          da.n == db.n && da.h == db.h, "same rows in both orders");
    efs_kv_mem_free(a.kv);
    efs_kv_mem_free(b.kv);
}

struct pin_key { uint8_t k[EFS_KV_KEY_MAX]; uint32_t n; };
static int pin_key_cb(void *user, const uint8_t *k, uint32_t klen, const uint8_t *v, uint32_t vlen)
{
    struct pin_key *p = user;
    (void)v;
    (void)vlen;
    if (klen == 40 && k[19] == 0xff) { /* a retention pin: prefix, pin lane, txid */
        memcpy(p->k, k, klen);
        p->n = klen;
    }
    return 0;
}

/* K204: the pins of a file name their owners (a shrink finishes the decided ones), up to the caller's cap. */
static void test_k204_pin_owners(void)
{
    struct fixture f;
    struct efs_txid t, t3, own[2];
    struct efs_txn_parts oparts[2];
    uint32_t n = 9;

    setup(&f);
    mint(&t, 20);
    mint(&t3, 22);
    struct efs_txn_parts parts = parts_for(&f, &t), parts3 = parts_for(&f, &t3);

    CHECK(efs_meta_pub_pins(f.kv, f.ino, f.row.generation, own, oparts, 2, &n) == EFS_OK && n == 0,
          "K204: no pin, no owner");
    CHECK(prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_meta_pub_pins(f.kv, f.ino, f.row.generation, own, oparts, 2, &n) == EFS_OK && n == 1 &&
          !memcmp(own[0].bytes, t.bytes, EFS_TXN_ID_LEN) && oparts[0].n == parts.n &&
          !memcmp(oparts[0].shard, parts.shard, parts.n * sizeof(parts.shard[0])),
          "K204: the pin names its owner");
    CHECK(prep_pin(&f, &t3, &parts3, f.row.content_epoch) == EFS_OK &&
          efs_meta_pub_pins(f.kv, f.ino, f.row.generation, own, oparts, 1, &n) == EFS_OK && n == 1 &&
          efs_meta_pub_pins(f.kv, f.ino, f.row.generation, own, oparts, 2, &n) == EFS_OK && n == 2,
          "K204: up to cap owners");
    CHECK(efs_meta_pub_pins(f.kv, f.ino, f.row.generation + 1, own, oparts, 2, &n) == EFS_OK && n == 0,
          "K204: another generation's pins are not this file's");
    CHECK(efs_meta_pub_pins(f.kv, f.ino, f.row.generation, own, oparts, 0, &n) == EFS_ERR_INVAL,
          "K204: no room");
    CHECK(efs_txn_drop(f.kv, &t, f.ish) == EFS_OK && efs_txn_drop(f.kv, &t3, f.ish) == EFS_OK &&
          efs_meta_pub_pins(f.kv, f.ino, f.row.generation, own, oparts, 2, &n) == EFS_OK && n == 0,
          "K204: no owner left");
    struct pin_key pk = {.n = 0};
    CHECK(prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_kv_scan(f.kv, pin_key_cb, &pk) == EFS_OK && pk.n == 40 &&
          efs_kv_put(f.kv, pk.k, pk.n, (const uint8_t *)"x", 1) == EFS_OK &&
          efs_meta_pub_pins(f.kv, f.ino, f.row.generation, own, oparts, 2, &n) != EFS_OK && n == 0,
          "K204: a pin that does not parse is an error, never an owner");
    efs_kv_mem_free(f.kv);
}

/* K209: chunk 1's record as a span, which needs its own ticket. */
static void k209_span(const struct fixture *f, struct efs_meta_pub *p)
{
    struct efs_put_ticket tk;

    p->delta_off = 7;
    p->delta_len = 9;
    p->put_id.seq = 0xE1;
    p->publication_id = p->put_id;
    p->candidate_gen = G(p->chunk_index, 0xE1); /* an object's name carries its sequence */
    CHECK(efs_put_ticket_from_pub(p, &tk) == EFS_OK && efs_put_ticket_admit(f->kv, &tk) == EFS_OK,
          "K209: span ticket");
}

static uint32_t k209_state(const struct fixture *f, const struct efs_meta_pub *p)
{
    struct efs_put_ticket tk;
    uint32_t st = 0;

    if (efs_put_ticket_from_pub(p, &tk) != EFS_OK || efs_put_ticket_state(f->kv, &tk, &st) != EFS_OK)
        return 0;
    return st;
}

static int k209_staged(const struct fixture *f, uint32_t ci)
{
    return efs_meta_pub_stage_peek(f->kv, f->ino, f->row.generation, ci, NULL, NULL) != EFS_ERR_NOT_FOUND;
}

static int k209_holds(const struct fixture *f, const struct efs_meta_pub *p)
{
    return efs_meta_apply_chunk_holds(f->kv, f->ino, p->inode_gen, p->chunk_index, p->candidate_gen,
                                      p->delta_off, p->delta_len, NULL);
}

/* Retire a ticket as its owner does. Tickets of one lane stream retire in sequence order. */
static void k209_settle(const struct fixture *f, const struct efs_meta_pub *p)
{
    struct efs_put_ticket tk;

    CHECK(efs_put_ticket_from_pub(p, &tk) == EFS_OK && efs_put_ticket_settle(f->kv, &tk) == EFS_OK,
          "K209: settle");
}

/* A PREPARE repeated after its shard's RESOLVE (an older attempt's, applied late) must not stage the published
 * record again: TXN_RETIRE removes the mark over it, a shrink applies, and the stage's RESOLVE is refused for
 * ever (read() EBUSY). `after`: the repeat applies after the TXN_RETIRE too. */
static void k209_repeat(int span, int after)
{
    struct fixture f;
    struct efs_txid t, t2;
    struct efs_meta_pub p0, p1, next;
    struct coord_ctx cc;

    setup(&f);
    cc.kv = f.kv;
    cc.fail = 0;
    mint(&t, 30);
    mint(&t2, 31);
    struct efs_txn_parts parts = parts_for(&f, &t), parts2 = parts_for(&f, &t2);
    p0 = pub_of(&f, 0, 0xA0, 0xA1);
    p1 = pub_of(&f, 1, 0xB0, 0xB1);
    if (span)
        k209_span(&f, &p1);
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK && prep_chunk(&f, &t, &parts, &p1) == EFS_OK &&
          prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK, "K209: publish");
    CHECK(k209_state(&f, &p0) == EFS_PUT_TICKET_PUBLISHED && k209_state(&f, &p1) == EFS_PUT_TICKET_PUBLISHED,
          "K209: both tickets published");
    if (!after) {
        CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK && prep_chunk(&f, &t, &parts, &p1) == EFS_OK &&
              prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK, "K209: the repeat before RETIRE is OK");
        CHECK(!k209_staged(&f, 0) && !k209_staged(&f, 1), "K209: it stages nothing");
    }
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "K209: retire");
    if (after) {
        CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK && prep_chunk(&f, &t, &parts, &p1) == EFS_OK,
              "K209: the repeat after RETIRE is OK");
        CHECK(!k209_staged(&f, 0) && !k209_staged(&f, 1), "K209: it stages nothing");
    }
    CHECK(shrink(&f) == EFS_OK, "K209: shrink");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK,
          "K209: nothing is left for RESOLVE to refuse");
    CHECK(efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 0, coord_fn, &cc, NULL) == EFS_OK &&
          efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc, NULL) == EFS_OK,
          "K209: both chunks read");
    /* A repeat that applies behind the shrink is still the published record. */
    CHECK(prep_chunk(&f, &t2, &parts2, &p0) == EFS_OK && prep_chunk(&f, &t2, &parts2, &p1) == EFS_OK &&
          !k209_staged(&f, 0) && !k209_staged(&f, 1), "K209: behind the shrink too, under another txid");
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "K209: row");
    /* Applied and since overwritten, ticket not yet settled: still a success, and nothing to publish again. */
    next = pub_of(&f, 0, 0xA1, 0xA9);
    CHECK(efs_meta_apply_publish(f.kv, &next) == EFS_OK && prep_chunk(&f, &t2, &parts2, &p0) == EFS_OK &&
          !k209_staged(&f, 0) && gen_of(&f, 0) == G(0, 0xA9), "K209: published and overwritten answers OK");
    next = pub_of(&f, 0, 0xA9, 0xAA);
    CHECK(prep_chunk(&f, &t2, &parts2, &next) == EFS_OK && k209_staged(&f, 0), "K209: the next writer stages");
    efs_kv_mem_free(f.kv);
}

/* Retired ticket (its owner settled it): never staged; OK while the chunk row holds this record (the replay rule
 * of publish_inner_as, a folded span included), else STALE. */
static void k209_retired(int span)
{
    struct fixture f;
    struct efs_txid t, t2, t3;
    struct efs_meta_pub base, full, p, newer, never;
    struct efs_put_ticket tk;

    setup(&f);
    mint(&t, 32);
    mint(&t2, 33);
    mint(&t3, 34);
    struct efs_txn_parts parts = parts_for(&f, &t), parts2 = parts_for(&f, &t2), parts3 = parts_for(&f, &t3);
    base = pub_of(&f, 1, 0, 0xB0);
    full = p = pub_of(&f, 1, 0xB0, 0xB1);
    if (span)
        k209_span(&f, &p);
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK && prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "K209: publish one record");
    k209_settle(&f, &base);
    if (span)
        k209_settle(&f, &full); /* never published: settle rejects it, then retires it */
    k209_settle(&f, &p);
    CHECK(k209_state(&f, &p) == EFS_PUT_TICKET_RETIRED && k209_holds(&f, &p) == 1, "K209: retired, held");
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK && !k209_staged(&f, 1), "K209: held answers OK, no stage");
    /* A set refused as a whole commits each unit again under its own txid: that unit commits with no stage. */
    CHECK(prep_chunk(&f, &t2, &parts2, &p) == EFS_OK && !k209_staged(&f, 1) &&
          prep_pin(&f, &t2, &parts2, f.row.content_epoch) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &t2, &parts2, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t2, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t2, f.lsh1, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_retire(f.kv, f.ish, &t2, T0 + 2000) == EFS_OK && k209_holds(&f, &p) == 1 &&
          efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK, "K209: held, under another txid");
    newer = pub_of(&f, 1, 0xB1, 0xF2);
    newer.unconditional = 1;
    newer.delta_base_seq = UINT64_MAX; /* its writer saw every span */
    CHECK(efs_meta_apply_publish(f.kv, &newer) == EFS_OK && gen_of(&f, 1) == newer.candidate_gen &&
          k209_holds(&f, &p) == span, "K209: overwritten: an image is gone, a folded span stays held");
    CHECK(prep_chunk(&f, &t3, &parts3, &p) == (span ? EFS_OK : EFS_ERR_STALE) && !k209_staged(&f, 1) &&
          gen_of(&f, 1) == newer.candidate_gen, "K209: overwritten: STALE or OK, no stage, row unchanged");
    /* Never published and abandoned by its owner, while the row still shows the generation it expects. */
    base = pub_of(&f, 0, 0, 0xA0);
    never = full = pub_of(&f, 0, 0xA0, 0xA7);
    if (span)
        k209_span(&f, &never);
    k209_settle(&f, &base);
    if (span)
        k209_settle(&f, &full);
    k209_settle(&f, &never);
    CHECK(efs_put_ticket_from_pub(&never, &tk) == EFS_OK && k209_state(&f, &never) == EFS_PUT_TICKET_RETIRED,
          "K209: rejected and retired");
    CHECK(prep_chunk(&f, &t3, &parts3, &never) == EFS_ERR_STALE && !k209_staged(&f, 0) &&
          gen_of(&f, 0) == G(0, 0xA0), "K209: abandoned answers STALE, no stage");
    never = pub_of(&f, EFS_META_LANES, 0, 0xF8); /* the same with no chunk row at all */
    k209_settle(&f, &never);
    CHECK(prep_chunk(&f, &t3, &parts3, &never) == EFS_ERR_STALE && !k209_staged(&f, EFS_META_LANES),
          "K209: abandoned with no chunk row answers STALE");
    base = pub_of(&f, 0, 0, 0xA0); /* applied, retired, and now behind a truncate: still the row's record */
    CHECK(shrink(&f) == EFS_OK && prep_chunk(&f, &t3, &parts3, &base) == EFS_OK && !k209_staged(&f, 0),
          "K209: held behind a shrink answers OK");
    efs_kv_mem_free(f.kv);
}

/* What the new answers do not reach. */
static void k209_unchanged(void)
{
    struct fixture f;
    struct efs_txid t, t2;
    struct efs_meta_pub p, other, rej, unk, next;
    struct efs_put_ticket tk;

    setup(&f);
    mint(&t, 35);
    mint(&t2, 36);
    struct efs_txn_parts parts = parts_for(&f, &t), parts2 = parts_for(&f, &t2);
    rej = pub_of(&f, 1, 0xB0, 0xB5);
    CHECK(efs_put_ticket_from_pub(&rej, &tk) == EFS_OK && efs_put_ticket_reject(f.kv, &tk) == EFS_OK &&
          prep_chunk(&f, &t, &parts, &rej) == EFS_ERR_STALE && !k209_staged(&f, 1),
          "K209: a REJECTED ticket is refused STALE");
    unk = rej;
    unk.put_id.seq = 0xF5;
    unk.publication_id = unk.put_id;
    unk.candidate_gen = G(1, 0xF5);
    CHECK(prep_chunk(&f, &t, &parts, &unk) == EFS_ERR_NOT_FOUND && !k209_staged(&f, 1),
          "K209: a never admitted ticket is refused NOT_FOUND");
    p = pub_of(&f, 0, 0xA0, 0xA1);
    CHECK(efs_meta_apply_publish(f.kv, &p) == EFS_OK, "K209: publish");
    other = p;
    other.ch.checksums[0][0] ^= 1;
    CHECK(prep_chunk(&f, &t, &parts, &other) == EFS_ERR_PROTO && !k209_staged(&f, 0),
          "K209: a record that differs from its ticket is PROTO");
    other = p; /* the ticket does not bind these two (host_pub_pack skips the record as published) */
    other.new_size += CS;
    CHECK(prep_chunk(&f, &t, &parts, &other) == EFS_OK && !k209_staged(&f, 0),
          "K209: a published record with another new_size answers OK, no stage");
    other = p;
    other.content_epoch++;
    CHECK(prep_chunk(&f, &t, &parts, &other) == EFS_OK && !k209_staged(&f, 0),
          "K209: a published record with another content_epoch answers OK, no stage");
    next = pub_of(&f, 0, 0xA1, 0xA2);
    CHECK(prep_chunk(&f, &t2, &parts2, &next) == EFS_OK &&
          prep_chunk(&f, &t, &parts, &p) == EFS_ERR_BUSY, "K209: another transaction's stage stays BUSY");
    CHECK(efs_session_fence_local(f.kv, f.lsh1, g_session.client_uuid, 2) == EFS_OK, "K209: fence");
    other = pub_of(&f, 1, 0, 0xB0); /* chunk 1's published base record */
    CHECK(prep_chunk(&f, &t, &parts, &other) == EFS_ERR_FENCED, "K209: a fenced session is refused as before");
    efs_kv_mem_free(f.kv);
}

/* K209: the mark of a PREPARE that applies after its TXN_RETIRE IS written, and must be. A set's txid can come back
 * with a record that was not in the retired attempt (still ADMITTED): it stages under a transaction whose DECIDE
 * COMMIT the tombstone answers OK, and only the mark keeps a shrink from passing the stage. Without the mark the
 * shrink applies, the inode shard's RESOLVE is refused STALE and the stage stays (read() EBUSY). */
static void k209_retired_mark(void)
{
    struct fixture f;
    struct efs_txid t;
    struct efs_meta_pub first, late;

    setup(&f);
    mint(&t, 37);
    struct efs_txn_parts parts = parts_for(&f, &t);
    first = pub_of(&f, 0, 0xA0, 0xA1);
    CHECK(prep_chunk(&f, &t, &parts, &first) == EFS_OK && prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "K209: publish and retire");
    late = pub_of(&f, EFS_META_LANES, 0, 0xB7); /* lane 0: the inode shard; never published */
    CHECK(prep_chunk(&f, &t, &parts, &late) == EFS_OK && prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          k209_staged(&f, EFS_META_LANES) && efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_ERR_BUSY,
          "K209: an admitted record stages under the retired txid, and its mark stands");
    CHECK(shrink(&f) == EFS_ERR_BUSY, "K209: the mark refuses the shrink");
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 2000) == EFS_OK, "K209: everything resolves");
    CHECK(!k209_staged(&f, EFS_META_LANES) && gen_of(&f, EFS_META_LANES) == G(EFS_META_LANES, 0xB7) &&
          efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK && shrink(&f) == EFS_OK,
          "K209: published, mark gone, the shrink applies");
    efs_kv_mem_free(f.kv);
}

/* K211: a refused REPORT is asked again under a new id, with the same records. A full image sent without a compare
 * that did publish, and was overwritten since, is answered by its ticket under the old transaction id and a new one:
 * OK, no stage, the newer image stays. (Never published: K122, retired: k209_retired.) */
static void k211_published_uncond_resent(void)
{
    struct fixture f;
    struct efs_txid t, t2;
    struct efs_meta_pub p, newer;

    setup(&f);
    mint(&t, 38);
    mint(&t2, 39);
    struct efs_txn_parts parts = parts_for(&f, &t), parts2 = parts_for(&f, &t2);
    p = pub_of(&f, 1, 0xB0, 0xB1);
    p.unconditional = 1;
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK && prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK &&
          k209_state(&f, &p) == EFS_PUT_TICKET_PUBLISHED, "K211: published without a compare");
    newer = pub_of(&f, 1, 0xB1, 0xB2);
    newer.unconditional = 1;
    CHECK(efs_meta_apply_publish(f.kv, &newer) == EFS_OK && gen_of(&f, 1) == newer.candidate_gen, "K211: overwritten");
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK && !k209_staged(&f, 1), "K211: the same id: OK, no stage");
    CHECK(prep_chunk(&f, &t2, &parts2, &p) == EFS_OK && !k209_staged(&f, 1), "K211: a new id: OK, no stage");
    CHECK(efs_meta_apply_publish(f.kv, &p) == EFS_OK && gen_of(&f, 1) == newer.candidate_gen,
          "K211: alone, as one command: no-op, the newer image stays");
    efs_kv_mem_free(f.kv);
}

static void test_k209_late_prepare(void)
{
    for (int span = 0; span <= 1; span++) {
        k209_repeat(span, 0);
        k209_repeat(span, 1);
        k209_retired(span);
    }
    k211_published_uncond_resent();
    k209_unchanged();
    k209_retired_mark();
}

int main(void)
{
    test_k204_pin_owners();
    test_encoding();
    test_commit();
    test_abort_and_refusals();
    test_reap_aborted_on_contact();
    test_two_kvs_decide_positions();
    test_stage_abort_hint();
    test_utimens_own_group();
    test_unknown_decision();
    test_k122_late_prepare();
    test_reason_reset();
    test_late_under_other_stage();
    test_k209_late_prepare();
    if (failures) {
        fprintf(stderr, "test_pub_stage: %d failures\n", failures);
        return 1;
    }
    printf("test_pub_stage: staged publication decision, pin, read validation, "
           "commit/abort/drop/recovery, contact-reap PASS\n");
    return 0;
}
