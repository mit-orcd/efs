#!/usr/bin/env python3
"""K121 (repair units, member side): what host_pub_pack / host_pub_pack_inner must do once a shrink stamps the other
group's lanes. The real pack over the real publish apply, truncate apply and PUT tickets (memory KV); chunk 1 is in
the other group. Red today: relabel of an uncut record, the relabelled image being conditional, and the repack from a
cached row. The other cases pass today because every such record is refused; they are what the repair must keep.

The set's rule is the last cases: the pack judges one record; losing the whole set on a STALE one is the REPORT's."""
from pathlib import Path
import subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]; h = (root / 'src/server/raft_host.c').read_text()


def fn(name):
    """The definition (not a declaration) of the static function `name`."""
    i = 0
    while True:
        i = h.index(name + '(', i + 1)
        start = h.rindex('\nstatic ', 0, i) + 1
        brace, semi = h.index('{', i), h.find(';', i)
        if brace < semi:
            return h[start:h.index('\n}\n', brace) + 3]


code = r'''
#include "efs/checksum.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "efs/raft.h"
#include "efs/session.h"
#include <stdio.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#define EFS_FAULTS 1
struct efs_raft_host { struct efs_kv *kv; };
#define HOST_PUB_F_REJECT_GONE 1
#define HOST_ACTIVATE_AT_LEN 64
static struct efs_meta_pub packed;
static void (*race)(struct efs_raft_host *);
void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; }
static int raft_dbg_on(void) { return 0; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
static void host_pub_stale_note(const char *why, const struct efs_chunk_rec *r, uint64_t w, uint64_t got)
{ (void)r; printf("  server: STALE why=%s want=%llx have=%llx\n", why, (unsigned long long)w, (unsigned long long)got); }
static int host_fault_report_refuse(const struct efs_chunk_rec *r) { (void)r; return EFS_OK; }
static void host_fault_pub_race_release(struct efs_raft_host *h, const struct efs_put_ticket *t)
{ (void)t; void (*r)(struct efs_raft_host *) = race; race = NULL; if (r) r(h); }
static int holds_calls, holds_rc;
static int holds_seen(struct efs_kv *kv, efs_ino_t i, uint64_t g, uint32_t ci, uint64_t o, uint32_t off, uint32_t len, uint64_t *cur)
{ holds_calls++; return holds_rc = efs_meta_apply_chunk_holds(kv, i, g, ci, o, off, len, cur); }
#define efs_meta_apply_chunk_holds holds_seen
static uint64_t now_ns(void) { return 1000000000ull; }
static __thread int host_pub_unit_other;
static uint32_t host_report_chunk_size(struct efs_raft_host *h) { (void)h; return 128 * 1024; }
static int pack_report_rec(uint8_t *out, uint32_t *len, const struct efs_meta_pub *p, int flags)
{ (void)out; (void)flags; packed = *p; *len = 1; return EFS_OK; }
static int pack_activate_at_cmd(uint8_t *o, uint32_t *l, efs_ino_t i, uint64_t m, uint64_t e)
{ (void)o; (void)l; (void)i; (void)m; (void)e; abort(); }
static int host_propose_wait(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t l, int *hint)
{ (void)h; (void)g; (void)c; (void)l; (void)hint; abort(); }
static int host_bootstrap_lane(struct efs_raft_host *h, efs_ino_t i, uint64_t gen, uint8_t lane, uint64_t e, int a, int *hint)
{ (void)a; (void)hint; return efs_meta_apply_bootstrap_lane(h->kv, i, gen, lane, e); }
''' + ''.join(fn(n) for n in ('host_holds_chunks', 'host_pub_candidate_gen', 'host_size_claim', 'host_publish_authority', 'host_pub_pack_inner',
                              'host_report_ticket', 'host_pub_pack')) + r'''
#define CHECK(c, ...) do { if (!(c)) { printf("SETUP line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); exit(2); } } while (0)
static int red;
#define WANT(c, name) do { int ok_ = !!(c); printf("%s %s\n", ok_ ? "PASS" : "RED ", name); red += !ok_; } while (0)
static struct efs_raft_host host;
static efs_ino_t ino;
static struct efs_meta_row row0;
#define CSZ (128u * 1024u)

/* One REPORT record for chunk 1 (lane 1, the other group) as captured at the row's epoch now. */
static struct efs_chunk_rec rec(uint8_t who, uint64_t seq, uint64_t base, uint32_t span)
{
    struct efs_chunk_rec r;
    struct efs_meta_row row;
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &row) == EFS_OK, "row");
    memset(&r, 0, sizeof r);
    r.ino = ino; r.chunk_index = 1; r.file_generation = row.generation; r.publish_epoch = row.content_epoch;
    r.put_seq = seq; r.base_gen = base;
    { uint8_t u[16] = {who}; r.chunk_generation = efs_meta_candidate_gen(u, 1, seq, 1, 0); }
    r.put_fragment_len = 64 * 1024; r.put_member_mask = 7;
    r.publish_flags = EFS_CHUNK_REC_F_FRESH_OBJECT | EFS_CHUNK_REC_F_CAPTURED_EPOCH | EFS_CHUNK_REC_F_CAPTURED_FILEID;
    r.written_len = span ? span : CSZ;
    r.delta_len = span;
    for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        r.nodes[i] = i + 1;
        memset(r.checksums[i], (int)(who * 16 + seq * 4 + i), EFS_SUM_SIZE);
    }
    return r;
}

static struct efs_opid session(uint8_t who)
{
    struct efs_opid s;
    memset(&s, 0, sizeof s);
    s.client_uuid[0] = who; s.session_epoch = 1;
    return s;
}

static void admit(uint8_t who, const struct efs_chunk_rec *r)
{
    struct efs_opid s = session(who);
    struct efs_meta_pub t;
    struct efs_put_ticket k;
    CHECK(host_report_ticket(r, &s, &t) == EFS_OK, "ticket body");
    CHECK(efs_put_ticket_from_pub(&t, &k) == EFS_OK && efs_put_ticket_admit(host.kv, &k) == EFS_OK, "admit");
}

static uint64_t claim_override;
/* One pack and, if something was packed, its apply. */
static int report_row(uint8_t who, const struct efs_chunk_rec *r, struct efs_meta_row *cached)
{
    struct efs_opid s = session(who);
    uint8_t cmd[4096], lg;
    uint32_t len = 0;
    int hint = 0;
    memset(&packed, 0, sizeof packed);
    struct efs_ino_size_rec claim; /* a REPORT carries the size its writer saw: here the end of what the record wrote */
    memset(&claim, 0, sizeof claim);
    claim.ino = r->ino; claim.size = claim_override ? claim_override : (uint64_t)(r->chunk_index + 1) * CSZ;
    int rc = host_pub_pack(&host, r, &claim, &hint, 0, cached, &s, 0, cmd, &len, &lg);
    if (rc != EFS_OK || !len)
        return rc;
    struct efs_meta_pub p = packed;
    return efs_meta_apply_publish(host.kv, &p);
}
static int report(uint8_t who, const struct efs_chunk_rec *r) { return report_row(who, r, NULL); }

static struct efs_meta_chunk chunk(void)
{
    struct efs_meta_chunk c;
    memset(&c, 0, sizeof c);
    (void)efs_meta_apply_get_chunk(host.kv, ino, 1, &c);
    return c;
}
static uint32_t spans(void)
{
    struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
    uint32_t nd = 0, live = 0;
    uint64_t newest = 0;
    (void)efs_meta_apply_get_chunk_deltas(host.kv, ino, 1, ds, EFS_CHUNK_DELTA_MAX, &nd, &newest);
    for (uint32_t i = 0; i < nd; i++) live += ds[i].len != 0;
    return live;
}

/* A file whose chunk 1 holds an image of client 94; returns its generation. */
static uint64_t setup(void)
{
    struct efs_meta_attrs a = {0, 0, 1};
    host.kv = efs_kv_mem_create();
    CHECK(host.kv && efs_meta_apply_init(host.kv, 1) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(host.kv, &a, EFS_ROOT_INO, S_IFREG | 0600, "f", &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &row0) == EFS_OK, "inode");
    uint32_t ish = efs_kv_inode_shard(ino), lsh = efs_kv_lane_shard(ino, 1);
    CHECK(efs_raft_shard_group(ish) != efs_raft_shard_group(lsh), "two groups");
    for (uint8_t who = 93; who <= 94; who++) {
        struct efs_opid s = session(who);
        CHECK(efs_session_create(host.kv, s.client_uuid, 1) == EFS_OK &&
              efs_session_register(host.kv, s.client_uuid, 1, lsh) == EFS_OK &&
              efs_session_establish(host.kv, lsh, s.client_uuid, 1) == EFS_OK &&
              (efs_session_establish(host.kv, ish, s.client_uuid, 1) == EFS_OK ||
               efs_session_accept(host.kv, ish, s.client_uuid, 1) == EFS_OK), "session");
    }
    CHECK(efs_meta_apply_activate_lanes_at(host.kv, ino, 2, row0.content_epoch) == EFS_OK, "activate");
    struct efs_chunk_rec seed = rec(94, 1, 0, 0);
    admit(94, &seed);
    int rc = report(94, &seed);
    CHECK(rc == EFS_OK, "seed rc %d", rc);
    return chunk().generation;
}

/* truncate() to `size`, as the inode group applies it */
static void shrink(uint64_t size)
{
    struct efs_meta_row r;
    struct efs_meta_truncate_lazy t;
    uint64_t e = 0;
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &r) == EFS_OK, "row");
    memset(&t, 0, sizeof t);
    t.ino = ino; t.inode_gen = r.generation; t.expect_epoch = r.content_epoch; t.expect_base_size = r.base_size;
    t.size = size; t.kind = EFS_META_TRUNCATE_SHRINK; t.mtime_ns = 2000000000ull;
    t.q.id = session(93); t.q.id.seq = 1;
    int rc = efs_meta_apply_truncate_lazy(host.kv, &t, &e);
    CHECK(rc == EFS_OK, "shrink rc %d", rc);
}
/* what the repair's RESOLVE leaves: lane 1 fenced at the row's epoch. A publication at that epoch does it through
 * the real apply; it goes to another chunk of the lane (65), so chunk 1 is untouched. */
static void stamp(void)
{
    struct efs_chunk_rec r = rec(94, 50, 0, 0);
    struct efs_opid s = session(94);
    r.chunk_index = 1 + EFS_META_LANES;
    { uint8_t u[16] = {94}; r.chunk_generation = efs_meta_candidate_gen(u, 1, 50, r.chunk_index, 0); }
    struct efs_meta_pub t;
    struct efs_put_ticket k;
    CHECK(host_report_ticket(&r, &s, &t) == EFS_OK && efs_put_ticket_from_pub(&t, &k) == EFS_OK &&
          efs_put_ticket_admit(host.kv, &k) == EFS_OK, "stamp ticket");
    claim_override = CSZ; /* the stamp stands for RESOLVE: it must not move the size */
    int rc = report(94, &r);
    claim_override = 0;
    CHECK(rc == EFS_OK, "stamp rc %d", rc);
}
static uint64_t row_epoch(void)
{
    struct efs_meta_row r;
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &r) == EFS_OK, "row");
    return r.content_epoch;
}

/* Two writers, whole images, one epoch: A has chunks 0 (the inode's group) and 1 (the other), B has chunk 0; a third
 * client cuts only past them; B's REPORT runs, then A's set. `early`: A's tickets admitted before B published.
 * K121_NO_STAMP: a tree whose RESOLVE leaves lanes alone (1.0.1). Returns "who stands at chunk 0" and both verdicts. */
static struct efs_chunk_rec whole(uint8_t who, uint64_t seq, uint32_t ci)
{
    struct efs_chunk_rec r = rec(who, seq, EFS_CHUNK_BASE_UNCOND, 0);
    r.chunk_index = ci;
    { uint8_t u[16] = {who}; r.chunk_generation = efs_meta_candidate_gen(u, 1, seq, ci, 0); }
    return r;
}
static void own_order(int cut, int early, const char *name)
{
    setup();
    struct efs_meta_row row;
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &row) == EFS_OK, "row");
    CHECK(efs_meta_apply_activate_lanes_at(host.kv, ino, 1, row.content_epoch) == EFS_OK, "lane 0");
    struct efs_chunk_rec a0 = whole(93, 2, 0), a1 = whole(93, 3, 1), b0 = whole(94, 4, 0);
    if (early) {
        admit(93, &a0);
        admit(93, &a1);
    }
    admit(94, &b0);
    if (cut) {
        shrink(4 * CSZ);
        if (!getenv("K121_NO_STAMP"))
            stamp();
    }
    int rb = report(94, &b0);
    if (!early) {
        admit(93, &a0);
        admit(93, &a1);
    }
    host_pub_unit_other = 1; /* A's set has a record of the other group */
    int ra0 = report(93, &a0), ra1 = ra0 == EFS_OK ? report(93, &a1) : -1;
    host_pub_unit_other = 0;
    struct efs_meta_chunk c;
    memset(&c, 0, sizeof c);
    (void)efs_meta_apply_get_chunk(host.kv, ino, 0, &c);
    printf("ARM %s: B rc=%d; A chunk0 rc=%d chunk1 rc=%d; chunk0 holds %s; chunk1 holds %s\n", name, rb, ra0, ra1,
           c.generation == a0.chunk_generation ? "A" : c.generation == b0.chunk_generation ? "B" : "neither",
           chunk().generation == a1.chunk_generation ? "A" : "not A");
    /* chunk 0, the own group's: as on 1.0.1 (156e831bb7bd, this function with K121_ORDER and K121_NO_STAMP). A's image
     * admitted after B published replaces B's; admitted before, K122's late_image refuses it. */
    char what[120];
    snprintf(what, sizeof what, "own-group order as on 1.0.1: %s", name);
    WANT(rb == EFS_OK && ra0 == (early ? EFS_ERR_STALE : EFS_OK) &&
         c.generation == (early ? b0.chunk_generation : a0.chunk_generation), what);
    efs_kv_mem_free(host.kv);
}

/* The same two writers, A's two records as one set over both groups: real pack, then the real chunk stages, the inode pin
 * and the commit on both shards. kind: A's chunk 0 is a whole image, a span (16 bytes) or a fold (conditional on the image
 * it was built over). A refused set publishes nothing; A then sends it again as the client does: at the row's epoch, over
 * the image that stands. */
static int coord_fn(void *ctx, const struct efs_txid *t, uint32_t shard, int *dec)
{ return efs_txn_decision_get(ctx, shard, t, dec); }
static int set_abort(const struct efs_txid *t, const struct efs_txn_parts *parts, int why)
{
    uint32_t coord = efs_txn_coordinator(t, parts);
    CHECK(efs_txn_decide(host.kv, coord, t, EFS_TXN_ABORT) == EFS_OK &&
          efs_meta_apply_txn_resolve(host.kv, t, parts->shard[0], EFS_TXN_ABORT) == EFS_OK &&
          efs_meta_apply_txn_resolve(host.kv, t, parts->shard[1], EFS_TXN_ABORT) == EFS_OK, "abort");
    return why;
}
static int set_commit(const struct efs_chunk_rec *a, uint64_t n)
{
    struct efs_opid s = session(93);
    struct efs_meta_pub pub[2];
    struct efs_meta_row row;
    struct efs_txid t;
    struct efs_txn_parts parts;
    uint32_t ish = efs_kv_inode_shard(ino), lsh = efs_kv_lane_shard(ino, 1), kl = 0;
    uint8_t key[EFS_KV_KEY_MAX], cmd[4096], lg;
    int rc = EFS_OK, hint = 0, dec = 0;

    host_pub_unit_other = 1;
    for (int i = 0; i < 2 && rc == EFS_OK; i++) {
        struct efs_ino_size_rec claim;
        uint32_t len = 0;
        memset(&claim, 0, sizeof claim);
        claim.ino = ino; claim.size = 2ull * CSZ;
        memset(&packed, 0, sizeof packed);
        rc = host_pub_pack(&host, &a[i], &claim, &hint, 0, NULL, &s, 0, cmd, &len, &lg);
        pub[i] = packed;
        if (rc != EFS_OK)
            printf("    set refused: pack of record %d rc=%d\n", i, rc);
        if (rc == EFS_OK && !len)
            rc = EFS_ERR_PROTO;
    }
    host_pub_unit_other = 0;
    if (rc != EFS_OK)
        return rc;
    memset(&parts, 0, sizeof parts);
    memcpy(t.bytes, &n, 8); memcpy(t.bytes + 8, &n, 8);
    parts.n = 2;
    uint32_t at = efs_txn_hash(&t) % 2;
    parts.shard[at] = ish; parts.shard[1 - at] = lsh;
    for (int i = 0; i < 2; i++) {
        uint8_t pay[EFS_PUB_STAGE_PREPARE_LEN];
        uint8_t lane = (uint8_t)a[i].chunk_index;
        memset(pay, 0, sizeof pay);
        CHECK(efs_meta_pub_stage_encode(&pub[i], &s, pay) == EFS_OK &&
              efs_kv_key_chunk(efs_kv_lane_shard(ino, lane), ino, pub[i].inode_gen, lane, a[i].chunk_index, key, &kl) == EFS_OK,
              "stage encode");
        rc = efs_txn_apply_prepare(host.kv, EFS_TXN_PUBLISH, &t, &parts, key, kl, pay, sizeof pay);
        if (rc != EFS_OK) {
            printf("    set refused: stage of record %d rc=%d\n", i, rc);
            return set_abort(&t, &parts, rc);
        }
    }
    uint8_t pin[EFS_PUB_PIN_LEN];
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &row) == EFS_OK && efs_kv_key_inode(ish, ino, key, &kl) == EFS_OK, "pin key");
    efs_meta_pub_pin_encode(row.generation, pub[0].content_epoch, 2ull * CSZ, pin);
    rc = efs_txn_apply_prepare(host.kv, EFS_TXN_PUBLISH, &t, &parts, key, kl, pin, sizeof pin);
    if (rc != EFS_OK) {
        printf("    set refused: pin rc=%d\n", rc);
        return set_abort(&t, &parts, rc);
    }
    uint32_t coord = efs_txn_coordinator(&t, &parts);
    CHECK(efs_txn_decide(host.kv, coord, &t, EFS_TXN_COMMIT) == EFS_OK &&
          efs_txn_decision_get(host.kv, coord, &t, &dec) == EFS_OK && dec == EFS_TXN_COMMIT, "decide");
    CHECK(efs_meta_apply_txn_resolve(host.kv, &t, lsh, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(host.kv, &t, ish, EFS_TXN_COMMIT) == EFS_OK, "resolve");
    return EFS_OK;
}
static void set_arm(const char *kind)
{
    int span = !strncmp(kind, "span", 4), fold = !strncmp(kind, "fold", 4), over_b = strstr(kind, "over B") != NULL;
    uint64_t base1 = setup();
    struct efs_meta_row row;
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &row) == EFS_OK, "row");
    CHECK(efs_meta_apply_activate_lanes_at(host.kv, ino, 1, row.content_epoch) == EFS_OK, "lane 0");
    struct efs_chunk_rec far = rec(94, 2, 0, 0), seed = whole(94, 3, 0); /* a long file, and an image in chunk 0 */
    far.chunk_index = 1 + 2 * EFS_META_LANES;
    { uint8_t u[16] = {94}; far.chunk_generation = efs_meta_candidate_gen(u, 1, 2, far.chunk_index, 0); }
    admit(94, &far);
    CHECK(report(94, &far) == EFS_OK, "far chunk");
    admit(94, &seed);
    CHECK(report(94, &seed) == EFS_OK, "seed chunk 0");
    struct efs_chunk_rec a[2] = {whole(93, 2, 0), whole(93, 3, 1)}, b0 = whole(94, 4, 0);
    if (span || fold) {
        a[0] = rec(93, 2, seed.chunk_generation, span ? 16 : 0);
        a[0].chunk_index = 0;
        { uint8_t u[16] = {93}; a[0].chunk_generation = efs_meta_candidate_gen(u, 1, 2, 0, 0); }
    }
    (void)base1;
    admit(94, &b0);
    shrink(4 * CSZ);
    if (!getenv("K121_NO_STAMP"))
        stamp();
    int rb = report(94, &b0);
    if (over_b) { /* A's record built over B's published image: nothing but the epoch is old */
        a[0] = rec(93, 2, b0.chunk_generation, span ? 16 : 0);
        a[0].chunk_index = 0;
        { uint8_t u[16] = {93}; a[0].chunk_generation = efs_meta_candidate_gen(u, 1, 2, 0, 0); }
    }
    admit(93, &a[0]);
    admit(93, &a[1]);
    int first = set_commit(a, 1), second = -1;
    if (first != EFS_OK) { /* the client's replay: the set again at the row's epoch over what stands */
        struct efs_meta_chunk c0;
        memset(&c0, 0, sizeof c0);
        CHECK(efs_meta_apply_get_chunk(host.kv, ino, 0, &c0) == EFS_OK, "chunk 0");
        struct efs_chunk_rec r[2] = {span ? rec(93, 5, c0.generation, 16) : fold ? rec(93, 5, c0.generation, 0) : whole(93, 5, 0),
                                     whole(93, 6, 1)};
        r[0].chunk_index = 0;
        { uint8_t u[16] = {93}; r[0].chunk_generation = efs_meta_candidate_gen(u, 1, 5, 0, 0); }
        admit(93, &r[0]);
        admit(93, &r[1]);
        a[0] = r[0]; a[1] = r[1];
        second = set_commit(a, 2);
    }
    struct efs_meta_chunk c0;
    struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
    struct efs_meta_stat st;
    uint32_t nd = 0, live = 0;
    uint64_t newest = 0;
    memset(&c0, 0, sizeof c0);
    (void)efs_meta_apply_get_chunk(host.kv, ino, 0, &c0);
    (void)efs_meta_apply_get_chunk_deltas(host.kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX, &nd, &newest);
    for (uint32_t i = 0; i < nd; i++) live += ds[i].len != 0;
    CHECK(efs_meta_apply_getattr(host.kv, ino, coord_fn, host.kv, &st) == EFS_OK, "size");
    const char *base0 = c0.generation == b0.chunk_generation ? "B's image" : c0.generation == a[0].chunk_generation ? "A's image" : "other";
    printf("SET %s: B rc=%d; A first rc=%d second rc=%d; chunk0 %s + %u span(s); chunk1 %s; size %llu chunks\n", kind, rb, first,
           second, base0, live, chunk().generation == a[1].chunk_generation ? "A's" : "not A's", (unsigned long long)(st.size / CSZ));
    char what[96];
    snprintf(what, sizeof what, "set over two groups ends as 1.0.1 does: %s", kind);
    /* 1.0.1 (K121_NO_STAMP): refused once, then these same bytes */
    WANT((first == EFS_OK || second == EFS_OK) && st.size == 4ull * CSZ && chunk().generation == a[1].chunk_generation &&
         (span ? c0.generation == b0.chunk_generation && live == 1 : c0.generation == a[0].chunk_generation && !live), what);
    efs_kv_mem_free(host.kv);
}

int main(void)
{
    if (getenv("K121_ORDER")) {
        set_arm("whole");
        set_arm("span");
        set_arm("fold");
        set_arm("span over B");
        set_arm("fold over B");
        own_order(1, 0, "cut, A admitted after B published");
        own_order(0, 0, "no cut, A admitted after B published");
        own_order(1, 1, "cut, A admitted before B published");
        own_order(0, 1, "no cut, A admitted before B published");
        return red != 0;
    }
    own_order(1, 0, "cut, A admitted after B published");
    own_order(0, 0, "no cut, A admitted after B published");
    own_order(1, 1, "cut, A admitted before B published");
    own_order(0, 1, "no cut, A admitted before B published");
    set_arm("whole");
    set_arm("span");
    set_arm("fold");
    set_arm("span over B");
    set_arm("fold over B");
    /* 1: an uncut record whose lane is stamped is packed at the row's epoch and applies */
    uint64_t base = setup();
    struct efs_chunk_rec r = rec(93, 2, base, 0);
    admit(93, &r);
    shrink(4 * CSZ);
    stamp();
    int rc = report(93, &r);
    printf("  relabel: rc=%d packed=%d epoch=%llu row=%llu\n", rc, packed.ino != 0, (unsigned long long)packed.content_epoch,
           (unsigned long long)row_epoch());
    WANT(rc == EFS_OK && chunk().generation == r.chunk_generation, "relabel of an uncut record");
    efs_kv_mem_free(host.kv);

    /* 2: an unconditional image relabelled is conditional, so another writer's later span stays */
    base = setup();
    r = rec(93, 2, EFS_CHUNK_BASE_UNCOND, 0);
    admit(93, &r);
    struct efs_chunk_rec sp = rec(94, 2, base, 16);
    admit(94, &sp);
    CHECK(report(94, &sp) == EFS_OK && spans() == 1, "the other writer's span");
    shrink(4 * CSZ);
    stamp();
    rc = report(93, &r);
    printf("  unconditional: rc=%d packed unconditional=%d epoch=%llu spans=%u\n", rc, packed.unconditional,
           (unsigned long long)packed.content_epoch, spans());
    WANT(!packed.unconditional && packed.content_epoch == row_epoch() && rc == EFS_ERR_STALE && spans() == 1,
         "conditional packing with the span in place");
    efs_kv_mem_free(host.kv);

    /* 3: a pack from a cached row older than the stamp is refused STALE; packed again without that row it applies */
    base = setup();
    r = rec(93, 2, base, 0);
    admit(93, &r);
    struct efs_meta_row cached;
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &cached) == EFS_OK, "row");
    shrink(4 * CSZ);
    stamp();
    int first = report_row(93, &r, &cached);
    int second = first == EFS_OK ? EFS_OK : report_row(93, &r, NULL); /* the server's repack reads the row anew */
    printf("  cached row: first rc=%d second rc=%d\n", first, second);
    WANT(first == EFS_ERR_STALE && second == EFS_OK && chunk().generation == r.chunk_generation, "repack after the stamp's STALE");
    efs_kv_mem_free(host.kv);

    /* guards: today's STALE must stay */
    base = setup();
    r = rec(93, 2, base, 0);
    admit(93, &r);
    shrink(CSZ + 100);
    stamp();
    WANT(report(93, &r) == EFS_ERR_STALE && chunk().generation == base, "a cut record stays refused");
    efs_kv_mem_free(host.kv);

    base = setup();
    r = rec(93, 2, base, 16);
    admit(93, &r);
    shrink(CSZ + 100);
    stamp();
    WANT(report(93, &r) == EFS_ERR_STALE && spans() == 0, "an uncut claim in a cut chunk is refused");
    efs_kv_mem_free(host.kv);

    /* write 1's late record against write 2. Write 1's ticket is admitted AFTER write 2's publication, so K122's
     * late_image cannot refuse it: only the epoch rule stands between them. rule = 0 is this unit's own copy of a
     * relabel WITHOUT the newer-epoch rule (the record names the row's epoch), to prove the guard can fail. */
    static const char *const arm[] = {"late image", "late fold", "late span over a span", "late span over an image"};
    for (int k = 0; k < 4; k++) for (int rule = 1; rule >= 0; rule--) {
        base = setup();
        if (k == 1) {
            sp = rec(94, 2, base, 16);
            admit(94, &sp);
            CHECK(report(94, &sp) == EFS_OK, "span before write 1");
        }
        r = k >= 2 ? rec(93, 2, base, 16) : rec(93, 2, EFS_CHUNK_BASE_UNCOND, 0); /* write 1 */
        if (k == 1) {
            struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
            uint32_t nd = 0;
            CHECK(efs_meta_apply_get_chunk_deltas(host.kv, ino, 1, ds, EFS_CHUNK_DELTA_MAX, &nd,
                                                  &r.delta_base_seq) == EFS_OK && nd == 1, "read the span");
            r.delta_base_n = nd;
        }
        shrink(4 * CSZ);
        struct efs_chunk_rec two = rec(94, 3, base, k == 2 ? 16 : 0); /* write 2 */
        if (k == 1) { /* write 2 read the span too */
            two.delta_base_n = r.delta_base_n;
            two.delta_base_seq = r.delta_base_seq;
        }
        admit(94, &two);
        CHECK(report(94, &two) == EFS_OK, "write 2");
        uint64_t stood = chunk().generation;
        uint32_t lived = spans();
        if (!rule)
            r.publish_epoch = row_epoch();
        admit(93, &r);
        rc = report(93, &r);
        int kept = rc == EFS_ERR_STALE && chunk().generation == stood && spans() == lived;
        char name[80];
        snprintf(name, sizeof name, "write 2 stands: %s%s", arm[k], rule ? "" : " (rule left out)");
        if (rule)
            WANT(kept, name);
        else
            printf("%s %s: rc=%d\n", kept ? "KEPT  " : "BROKEN", name, rc);
        efs_kv_mem_free(host.kv);
    }

    /* write 2 lands between write 1's pack and apply. An image write 1: K122 late_image (publish.c) refuses it, its
     * ticket admitted before write 2 published. A span write 1 has no expected_gen compare: what does the apply say? */
    static const char *const gap[] = {"image, then an image", "span, then an image", "span, then a span"};
    for (int k = 0; k < 3; k++) {
        base = setup();
        r = k ? rec(93, 2, base, 16) : rec(93, 2, EFS_CHUNK_BASE_UNCOND, 0);
        shrink(4 * CSZ);
        r.publish_epoch = row_epoch(); /* as relabelled */
        admit(93, &r);
        struct efs_opid s = session(93);
        uint8_t cmd[4096], lg;
        uint32_t len = 0;
        int hint = 0;
        CHECK(host_pub_pack(&host, &r, NULL, &hint, 0, NULL, &s, 0, cmd, &len, &lg) == EFS_OK && len, "pack write 1");
        struct efs_meta_pub one = packed;
        struct efs_chunk_rec two = rec(94, 3, base, k == 2 ? 16 : 0);
        admit(94, &two);
        CHECK(report(94, &two) == EFS_OK, "write 2");
        uint64_t stood = chunk().generation;
        uint32_t lived = spans();
        rc = efs_meta_apply_publish(host.kv, &one);
        printf("  gap %s: apply rc=%d spans %u -> %u\n", gap[k], rc, lived, spans());
        char name[80];
        snprintf(name, sizeof name, "write 2 stands between pack and apply: %s", gap[k]);
        WANT(rc == EFS_ERR_STALE && chunk().generation == stood && spans() == lived, name);
        efs_kv_mem_free(host.kv);
    }
    /* a set is one transaction at one content epoch: its own-group records are relabelled when it has a record of the
     * other group's lane (the REPORT sets that), and not otherwise. */
    for (int set = 0; set < 2; set++) {
        base = setup();
        struct efs_meta_row row;
        CHECK(efs_meta_apply_get_inode(host.kv, ino, &row) == EFS_OK, "row");
        uint32_t own = 2;
        while (efs_raft_shard_group(efs_kv_lane_shard(ino, (uint8_t)own)) !=
               efs_raft_shard_group(efs_kv_inode_shard(ino)))
            own++;
        CHECK(own < EFS_META_LANES, "an own-group lane");
        uint32_t osh = efs_kv_lane_shard(ino, (uint8_t)own);
        struct efs_opid os = session(93);
        CHECK(efs_session_register(host.kv, os.client_uuid, 1, osh) == EFS_OK &&
              (efs_session_establish(host.kv, osh, os.client_uuid, 1) == EFS_OK ||
               efs_session_accept(host.kv, osh, os.client_uuid, 1) == EFS_OK), "session on the own-group lane");
        CHECK(efs_meta_apply_activate_lanes_at(host.kv, ino, 1ull << own, row.content_epoch) == EFS_OK, "activate");
        r = rec(93, 2, 0, 0);
        r.chunk_index = own;
        { uint8_t u[16] = {93}; r.chunk_generation = efs_meta_candidate_gen(u, 1, 2, own, 0); }
        admit(93, &r);
        shrink((uint64_t)(own + 1) * CSZ); /* cuts nothing of it */
        host_pub_unit_other = set;
        rc = report(93, &r);
        host_pub_unit_other = 0;
        printf("  own-group record, set=%d: rc=%d epoch=%llu row=%llu\n", set, rc,
               (unsigned long long)packed.content_epoch, (unsigned long long)row_epoch());
        if (set)
            WANT(rc == EFS_OK && packed.content_epoch == row_epoch(), "a mixed set's own-group record is relabelled");
        else /* as before the repair: its own group's apply takes it at its own epoch (K208) */
            WANT(rc == EFS_OK && packed.content_epoch == r.publish_epoch, "a single own-group record keeps its epoch");
        efs_kv_mem_free(host.kv);
    }
    base = setup(); /* and a mixed set's cut record stays refused: the REPORT loses the whole set on it */
    r = rec(93, 2, base, 0);
    admit(93, &r);
    shrink(CSZ + 100);
    stamp();
    host_pub_unit_other = 1;
    WANT(report(93, &r) == EFS_ERR_STALE && chunk().generation == base, "a mixed set's cut record stays refused");
    host_pub_unit_other = 0;
    efs_kv_mem_free(host.kv);
    printf("red=%d\n", red);
    return red != 0;
}
'''
# the store, the apply and the ticket code, from source (BLAKE3 portable only)
sources = [str(p) for p in sorted((root / 'src').rglob('*.c'))
           if p.parts[len(root.parts) + 1] in ('common', 'kv', 'meta', 'sim', 'data', 'wire')]
sources += [str(root / 'deps/blake3' / n) for n in ('blake3.c', 'blake3_portable.c', 'blake3_dispatch.c')]
portable = ['-DBLAKE3_NO_SSE2', '-DBLAKE3_NO_SSE41', '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512', '-DBLAKE3_USE_NEON=0']
with tempfile.TemporaryDirectory(prefix='efs-k121r-') as d:
    c = Path(d) / 't.c'; c.write_text(code)
    flags = ['-std=gnu11', '-D_GNU_SOURCE', *cflags(), *portable, '-I' + str(root / 'include'),
             '-I' + str(root / 'deps/blake3')]
    objs = []
    for n, src in enumerate(sources):
        o = str(Path(d) / f'{n}.o')
        if not subprocess.run(['cc', *flags, '-c', src, '-o', o], capture_output=True).returncode:
            objs.append(o)  # a Linux-only file that the unit does not reach may fail on a Mac
    subprocess.run(['ar', 'rcs', str(Path(d) / 'l.a'), *objs], check=True)
    b = subprocess.run(['cc', *flags, str(c), str(Path(d) / 'l.a'), '-lpthread', '-o', str(c.with_suffix(''))],
                       capture_output=True, text=True)
    assert b.returncode == 0, b.stderr[-4000:]
    p = subprocess.run(wrap() + [str(c.with_suffix(''))], capture_output=True, text=True, timeout=30)
    print(p.stdout, end='')
    if p.returncode:
        sys.exit(f'K121 repack: FAIL (rc {p.returncode}) {p.stderr[-2000:]}')
print('K121 repack: PASS')
