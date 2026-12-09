/* W125 packer metadata over an LSM KV: admit a segment, switch staged files
 * into it with the exact-source CAS, and keep the ledger's live/dead counts
 * consistent with every later overwrite, unlink sweep and cancel. */
#include "efs/pack_mapping.h"
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/txn.h"
#include "test_tmpdir.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#define T0 1000000000000000000ull
static const struct efs_meta_attrs at = {1000, 1000, T0};

static int count_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{ (void)k; (void)kl; (void)v; (void)vl; ++*(int *)u; return 0; }
static int gc_records(struct efs_kv *kv)
{
    int n = 0;
    for (uint32_t s = 0; s <= EFS_KV_SHARD_MASK; s++) {
        uint8_t p[3] = {(uint8_t)(s >> 8), (uint8_t)s, EFS_KV_KIND_GC};
        assert(efs_kv_scan_prefix(kv, p, 3, count_cb, &n) >= 0);
    }
    return n;
}
static uint64_t rd_be64(const uint8_t *p)
{ uint64_t v = 0; for (int i = 0; i < 8; i++) v = v << 8 | p[i]; return v; }
/* The candidate as the packer reads it, as an UNINDEX member. */
static int cand_value(struct efs_kv *kv, uint64_t epoch, efs_ino_t ino, struct efs_pack_unindex_item *out)
{
    uint8_t k[EFS_PACK_CANDIDATE_KEY_BYTES], v[EFS_PACK_CANDIDATE_VAL_BYTES];
    uint32_t vl = sizeof(v);
    assert(efs_pack_candidate_key(efs_pack_group_anchor(EFS_RAFT_GROUP_SHARD), epoch, ino, k) == EFS_OK);
    int rc = efs_kv_get(kv, k, sizeof(k), v, &vl);
    if (rc != EFS_OK) return rc;
    assert(vl == EFS_PACK_CANDIDATE_VAL_BYTES);
    *out = (struct efs_pack_unindex_item){epoch, ino, rd_be64(v), rd_be64(v + 8)};
    return EFS_OK;
}
static void publish(struct efs_kv *kv, efs_ino_t ino, uint64_t expected, uint64_t gen, uint64_t size)
{
    struct efs_meta_pub p;
    memset(&p, 0, sizeof(p));
    p.ino = ino; p.new_size = size; p.expected_gen = expected; p.candidate_gen = gen;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        p.ch.nodes[i] = (efs_node_id_t)(i + 1);
        p.ch.checksums[i][0] = (uint8_t)gen; p.ch.checksums[i][1] = (uint8_t)i;
    }
    assert(efs_meta_apply_publish(kv, &p) == EFS_OK);
}
/* Files whose lane-0 shard is in group 0 (the segment's group). */
static efs_ino_t create(struct efs_kv *kv, const char *name)
{
    efs_ino_t ino = 0;
    assert(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, name, &ino) == EFS_OK);
    return ino;
}

/* K269: a switch moves the lane seq, so a stored GETATTR answer must go. */
static int coord(void *u, const struct efs_txid *t, uint32_t shard, int *dec)
{ return efs_txn_decision_get(u, shard, t, dec); }
static uint64_t cached_revision(struct efs_kv *kv, efs_ino_t ino)
{
    struct efs_meta_stat st; uint64_t rev = 0, epoch = 0;
    assert(!efs_meta_apply_getattr_cached(kv, ino, efs_kv_lsm_ino_revision, coord, kv, &st, &rev, &epoch));
    return rev;
}

int main(void)
{
    char dir[EFS_TEST_PATH];
    struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_SYNC, 0, 4, 0};
    efs_test_path(dir, sizeof(dir), "efs-pack-switch-XXXXXX");
    assert(efs_test_mkdtemp(dir));
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv && efs_meta_apply_init(kv, T0) == EFS_OK);
    enum { N = 6 };
    efs_ino_t ino[N]; uint64_t gen[N]; int made = 0;
    char name[32];
    for (int i = 0; made < N && i < 4096; i++) {
        snprintf(name, sizeof(name), "f%d", i);
        efs_ino_t x = create(kv, name);
        if (efs_raft_shard_group(efs_kv_lane_shard(x, 0)) != EFS_RAFT_GROUP_SHARD) continue;
        struct efs_meta_row r;
        assert(efs_meta_apply_get_inode(kv, x, &r) == EFS_OK);
        ino[made] = x; gen[made] = r.generation;
        publish(kv, x, 0, 0x100 + (uint64_t)made, 200 + (uint64_t)made);
        made++;
    }
    assert(made == N);
    int gc0 = gc_records(kv);

    /* Each small-file publication recorded a candidate in its group's index
     * (epoch from the leader stamp); the packer's view validates it; UNINDEX
     * drops it. */
    {
        int cand = 0;
        uint8_t p[3] = {0, 1, EFS_KV_KIND_PACK_CANDIDATE};
        assert(efs_kv_scan_prefix(kv, p, 3, count_cb, &cand) >= 0 && cand == N);
        struct efs_pack_candidate *c = calloc(1, sizeof(*c));
        assert(c && efs_meta_pack_candidate(kv, ino[0], gen[0], c) == EFS_OK);
        assert(c->size == 200 && c->nlink == 1 && S_ISREG(c->mode) && c->ndelta == 0 &&
               c->base.generation == 0x100 && c->parent == EFS_ROOT_INO);
        assert(efs_meta_pack_candidate(kv, ino[0], gen[0] + 1, c) == EFS_ERR_STALE);
        free(c);
        /* publish() leaves the leader stamp at 0: epoch 0. UNINDEX carries
         * the value the packer read: [inode gen][publish stamp]. */
        struct efs_pack_unindex_item seen;
        assert(cand_value(kv, 0, ino[N - 1], &seen) == EFS_OK);
        assert(seen.inode_generation == gen[N - 1] && seen.stamp >= 1);
        assert(efs_meta_apply_pack_unindex(kv, EFS_RAFT_GROUP_SHARD, &seen, 1) == EFS_OK);
        cand = 0;
        assert(efs_kv_scan_prefix(kv, p, 3, count_cb, &cand) >= 0 && cand == N - 1);
        /* Backfill: INDEX adds candidates and moves the cursor, which
         * candidate scans must skip. */
        uint32_t next = 9; int done = 1;
        assert(efs_meta_pack_backfill_cursor(kv, EFS_RAFT_GROUP_SHARD, &next, &done) == EFS_OK && !next && !done);
        struct efs_pack_index_item bi = {.epoch = 5, .ino = ino[N - 1], .inode_generation = gen[N - 1]};
        assert(efs_meta_apply_pack_index(kv, EFS_RAFT_GROUP_SHARD, 2048, 0, &bi, 1) == EFS_OK);
        assert(efs_meta_pack_backfill_cursor(kv, EFS_RAFT_GROUP_SHARD, &next, &done) == EFS_OK && next == 2048 && !done);
        assert(efs_meta_apply_pack_index(kv, EFS_RAFT_GROUP_SHARD, 4096, 1, NULL, 0) == EFS_OK);
        assert(efs_meta_pack_backfill_cursor(kv, EFS_RAFT_GROUP_SHARD, &next, &done) == EFS_OK && next == 4096 && done);
        cand = 0;
        assert(efs_kv_scan_prefix(kv, p, 3, count_cb, &cand) >= 0 && cand == N + 1); /* N-1 + backfilled + cursor row */
        bi.epoch = EFS_PACK_CURSOR_EPOCH;
        assert(efs_meta_apply_pack_index(kv, EFS_RAFT_GROUP_SHARD, 4096, 1, &bi, 1) == EFS_ERR_INVAL);
        /* A file above the threshold is no candidate. */
        efs_ino_t big = create(kv, "big");
        if (efs_raft_shard_group(efs_kv_lane_shard(big, 0)) == EFS_RAFT_GROUP_SHARD) {
            publish(kv, big, 0, 0x777, EFS_PACK_THRESHOLD + 1);
            cand = 0;
            assert(efs_kv_scan_prefix(kv, p, 3, count_cb, &cand) >= 0 && cand == N + 1);
        }
    }

    /* Build one segment holding all six files' bytes. */
    uint8_t data[N][256];
    struct efs_pack_record rec[N];
    uint8_t digest[N][EFS_HASH_SIZE];
    for (int i = 0; i < N; i++) {
        struct efs_meta_chunk base; uint64_t epoch = 0;
        assert(efs_meta_pack_source(kv, ino[i], gen[i], digest[i], &base, &epoch) == EFS_OK);
        assert(base.generation == 0x100 + (uint64_t)i && base.coding_profile_id == EFS_META_PROFILE_K2F1);
        memset(data[i], 'a' + i, sizeof(data[i]));
        rec[i] = (struct efs_pack_record){.ino = ino[i], .inode_generation = gen[i],
            .content_epoch = epoch, .record_generation = 0x9000 + (uint64_t)i,
            .len = 200 + (uint32_t)i, .data = data[i]};
    }
    uint8_t *image = malloc(EFS_SEGMENT_MAX_SIZE); size_t geometry;
    struct efs_pack_ref refs[N];
    assert(image && !efs_pack_build(77, 1, EFS_RAFT_GROUP_SHARD, rec, N, image,
                                    EFS_SEGMENT_MAX_SIZE, &geometry, refs));
    struct efs_pack_object *o = calloc(1, sizeof(*o));
    struct efs_opid owner = {.client_uuid = {0xAC}, .session_epoch = 1, .seq = 1};
    assert(o && !efs_pack_ledger_init(image, geometry, refs, N, &owner, 0x7, 0, &o->ledger));
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) { o->nodes[i] = (efs_node_id_t)(i + 1); o->checksums[i][0] = 0xEE; }

    /* Admission: idempotent, refuses a different object under the same id,
     * and refuses the wrong group. */
    assert(efs_meta_apply_pack_admit(kv, EFS_RAFT_GROUP_SHARD2, o) == EFS_ERR_INVAL);
    assert(efs_meta_apply_pack_admit(kv, EFS_RAFT_GROUP_SHARD, o) == EFS_OK);
    assert(efs_meta_apply_pack_admit(kv, EFS_RAFT_GROUP_SHARD, o) == EFS_OK);
    {
        struct efs_pack_object *other = malloc(sizeof(*other));
        *other = *o; other->ledger.body_digest[0] ^= 1;
        assert(efs_meta_apply_pack_admit(kv, EFS_RAFT_GROUP_SHARD, other) == EFS_ERR_EXIST);
        free(other);
    }

    /* File 4 changes after the copy (its digest is stale) and is cancelled;
     * file 5 is left out of the switch and stays PENDING. */
    publish(kv, ino[4], 0x104, 0x204, 300);
    struct efs_pack_switch *sw = calloc(1, sizeof(*sw));
    sw->group = EFS_RAFT_GROUP_SHARD; sw->segment_id = 77; sw->segment_generation = 1;
    sw->count = N - 1; /* file 5 is left out and later cancelled */
    for (int i = 0; i < N - 1; i++)
        sw->members[i] = (struct efs_pack_switch_member){ino[i], gen[i], {0}, refs[i]};
    for (int i = 0; i < N - 1; i++) memcpy(sw->members[i].source_digest, digest[i], EFS_HASH_SIZE);

    /* The wire form round-trips exactly. */
    uint8_t *wire = malloc(19 + EFS_PACK_SWITCH_MAX * EFS_MD_PACK_SWITCH_MEMBER_BYTES); size_t wl;
    struct efs_pack_switch *back = calloc(1, sizeof(*back));
    assert(!efs_pack_switch_encode(sw, wire, 19 + EFS_PACK_SWITCH_MAX * EFS_MD_PACK_SWITCH_MEMBER_BYTES, &wl));
    assert(!efs_pack_switch_decode(wire, wl, back) && back->count == sw->count);
    assert(!memcmp(back->members[2].source_digest, digest[2], EFS_HASH_SIZE));
    assert(efs_pack_switch_decode(wire, wl - 1, back) == EFS_ERR_PROTO);

    uint32_t live = 0;
    uint64_t lane_before[N - 1];
    for (int i = 0; i < N - 1; i++)
        assert(efs_meta_apply_lane_seq(kv, ino[i], gen[i], 0, &lane_before[i]) == EFS_OK);
    uint64_t stored = cached_revision(kv, ino[0]);
    assert(cached_revision(kv, ino[0]) == stored);
    assert(efs_meta_apply_pack_switch(kv, sw, &live) == EFS_OK && live == 4);
    assert(cached_revision(kv, ino[0]) == stored + 1);
    struct efs_pack_object *cur = calloc(1, sizeof(*cur));
    assert(!efs_pack_object_get(kv, EFS_RAFT_GROUP_SHARD, 77, 1, cur));
    struct efs_pack_ledger_usage u;
    efs_pack_ledger_usage(&cur->ledger, &u);
    assert(u.live == 4 && u.dead == 1 && u.pending == 1);
    assert(cur->ledger.state[4] == EFS_PACK_CANCELLED);
    /* Switched rows are packed, keep the content epoch and name the segment;
     * each superseded per-file generation became one GC record. */
    for (int i = 0; i < 4; i++) {
        struct efs_meta_chunk ch;
        assert(efs_meta_apply_get_chunk(kv, ino[i], 0, &ch) == EFS_OK);
        assert(ch.coding_profile_id == EFS_META_PROFILE_PACK && ch.generation == 0x9000 + (uint64_t)i);
        assert(ch.packed.segment_id == 77 && ch.packed.len == 200 + (uint32_t)i);
        assert(ch.nodes[0] == 1 && ch.checksums[0][0] == 0xEE);
        uint64_t lane_after = 0; /* K122: a packed image is stamped with the lane seq the switch itself produced */
        assert(efs_meta_apply_lane_seq(kv, ino[i], gen[i], 0, &lane_after) == EFS_OK);
        assert(lane_after == lane_before[i] + 1 && ch.image_stamp == lane_after && ch.image_owner.seq == 0);
    }
    assert(gc_records(kv) == gc0 + 4);
    struct efs_meta_chunk still;
    assert(efs_meta_apply_get_chunk(kv, ino[4], 0, &still) == EFS_OK &&
           still.coding_profile_id == EFS_META_PROFILE_K2F1 && still.generation == 0x204);

    /* K37 segment degraded marks: one authority row per segment. */
    {
        const uint32_t G = EFS_RAFT_GROUP_SHARD;
        uint8_t m = 0, why = 0;
        int out = 9;
        assert(efs_pack_degraded_get(kv, G, 77, 1, &m, &why) == EFS_ERR_NOT_FOUND);
        /* Malformed commands are refused and write nothing. */
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_MARK, 77, 1, 0,
                                            EFS_PACK_DEGRADED_R_WRITE, &out) == EFS_ERR_INVAL);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_MARK, 77, 1, 8,
                                            EFS_PACK_DEGRADED_R_WRITE, &out) == EFS_ERR_INVAL);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_MARK, 77, 1, 4, 0, &out) ==
               EFS_ERR_INVAL);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_CLEAR, 77, 1, 3, 0, &out) ==
               EFS_ERR_INVAL);
        assert(efs_meta_apply_pack_degraded(kv, G, 9, 77, 1, 4, 0, &out) == EFS_ERR_INVAL);
        assert(efs_meta_apply_pack_degraded(kv, EFS_RAFT_GROUP_SHARD2 + 1, EFS_MD_PACK_DEGRADED_MARK,
                                            77, 1, 4, 1, &out) == EFS_ERR_INVAL);
        /* An unknown segment holds nothing to protect. */
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_MARK, 999, 1, 4,
                                            EFS_PACK_DEGRADED_R_WRITE, &out) == EFS_ERR_STALE && !out);
        assert(efs_pack_degraded_get(kv, G, 999, 1, &m, &why) == EFS_ERR_NOT_FOUND);
        /* Written degraded: fragment 2 not acknowledged. */
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_MARK, 77, 1, 4,
                                            EFS_PACK_DEGRADED_R_WRITE, &out) == EFS_OK && out == 1);
        assert(efs_pack_degraded_get(kv, G, 77, 1, &m, &why) == EFS_OK && m == 4 &&
               why == EFS_PACK_DEGRADED_R_WRITE);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_MARK, 77, 1, 4,
                                            EFS_PACK_DEGRADED_R_WRITE, &out) == EFS_OK && !out);
        /* A live segment's mark is never retired, and a clear decided for
         * another fragment changes nothing. */
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_RETIRE, 77, 1, 4, 0, &out) ==
               EFS_ERR_STALE && !out);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_CLEAR, 77, 1, 1, 0, &out) ==
               EFS_ERR_STALE && !out);
        assert(efs_pack_degraded_get(kv, G, 77, 1, &m, NULL) == EFS_OK && m == 4);
        /* The proven rebuild clears it; a replayed clear is a no-op. */
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_CLEAR, 77, 1, 4, 0, &out) ==
               EFS_OK && out == 1);
        assert(efs_pack_degraded_get(kv, G, 77, 1, &m, NULL) == EFS_ERR_NOT_FOUND);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_CLEAR, 77, 1, 4, 0, &out) ==
               EFS_OK && !out);
        /* A second loss before the rebuild: two bits, unrecoverable. No
         * clear removes it while the segment holds live records. */
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_MARK, 77, 1, 1,
                                            EFS_PACK_DEGRADED_R_MISSING, &out) == EFS_OK && out == 1);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_MARK, 77, 1, 2,
                                            EFS_PACK_DEGRADED_R_SOURCE, &out) == EFS_OK && out == 1);
        assert(efs_pack_degraded_get(kv, G, 77, 1, &m, &why) == EFS_OK && m == 3 &&
               why == (EFS_PACK_DEGRADED_R_MISSING | EFS_PACK_DEGRADED_R_SOURCE));
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_CLEAR, 77, 1, 1, 0, &out) ==
               EFS_ERR_STALE);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_CLEAR, 77, 1, 2, 0, &out) ==
               EFS_ERR_STALE);
        assert(efs_meta_apply_pack_degraded(kv, G, EFS_MD_PACK_DEGRADED_RETIRE, 77, 1, 3, 0, &out) ==
               EFS_ERR_STALE);
        assert(efs_pack_degraded_get(kv, G, 77, 1, &m, NULL) == EFS_OK && m == 3);
    }

    /* A replayed switch changes nothing: members are no longer PENDING. */
    assert(efs_meta_apply_pack_switch(kv, sw, &live) == EFS_OK && live == 0);
    assert(gc_records(kv) == gc0 + 4);

    /* Overwriting a packed file releases its record in the same batch and
     * queues no per-inode GC for the shared segment. */
    publish(kv, ino[0], 0x9000, 0x300, 100);
    assert(!efs_pack_object_get(kv, EFS_RAFT_GROUP_SHARD, 77, 1, cur));
    efs_pack_ledger_usage(&cur->ledger, &u);
    assert(u.live == 3 && u.dead == 2 && u.live_bytes == 201 + 202 + 203);
    assert(gc_records(kv) == gc0 + 4);

    /* Cancelling the abandoned record (file 5) leaves only live and dead. */
    assert(efs_meta_apply_pack_cancel(kv, EFS_RAFT_GROUP_SHARD, 77, 1) == EFS_OK);
    assert(!efs_pack_object_get(kv, EFS_RAFT_GROUP_SHARD, 77, 1, cur));
    efs_pack_ledger_usage(&cur->ledger, &u);
    assert(u.live == 3 && u.dead == 3 && !u.pending && cur->ledger.phase == EFS_PACK_ACTIVE);

    /* Lane sweep of packed rows (the unlink/reap path) releases each record;
     * when the last one goes, the segment starts reclaiming. */
    for (int i = 1; i < 4; i++)
        assert(efs_meta_apply_lane_sweep(kv, ino[i], gen[i], 0) == EFS_OK);
    assert(!efs_pack_object_get(kv, EFS_RAFT_GROUP_SHARD, 77, 1, cur));
    efs_pack_ledger_usage(&cur->ledger, &u);
    assert(!u.live && u.dead == N && cur->ledger.phase == EFS_PACK_RECLAIMING);
    assert(gc_records(kv) == gc0 + 4);
    /* A switch into a reclaiming segment is refused outright. */
    assert(efs_meta_apply_pack_switch(kv, sw, &live) == EFS_ERR_STALE);
    /* K37: a reclaiming segment takes no new mark; its unrecoverable mark
     * stays until the segment is retired (below). */
    {
        uint8_t m = 0;
        int out = 9;
        assert(efs_meta_apply_pack_degraded(kv, EFS_RAFT_GROUP_SHARD, EFS_MD_PACK_DEGRADED_MARK, 77, 1,
                                            4, EFS_PACK_DEGRADED_R_MISSING, &out) == EFS_ERR_STALE &&
               !out);
        assert(efs_pack_degraded_get(kv, EFS_RAFT_GROUP_SHARD, 77, 1, &m, NULL) == EFS_OK && m == 3);
    }

    /* RETIRE forgets a reclaiming segment, skips an ACTIVE one, and a
     * replay (or an unknown id) is a no-op. */
    {
        struct efs_pack_object *act = calloc(1, sizeof(*act));
        assert(act && !efs_pack_build(78, 1, EFS_RAFT_GROUP_SHARD, rec, 1, image,
                                      EFS_SEGMENT_MAX_SIZE, &geometry, refs));
        assert(!efs_pack_ledger_init(image, geometry, refs, 1, &owner, 0x7, 0, &act->ledger));
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) act->nodes[i] = (efs_node_id_t)(i + 1);
        assert(efs_meta_apply_pack_admit(kv, EFS_RAFT_GROUP_SHARD, act) == EFS_OK);
        /* K37: an ACTIVE segment's mark survives a RETIRE that skips it; a
         * malformed mark row is reported and never overwritten. */
        int out = 0;
        uint8_t m = 0;
        assert(efs_meta_apply_pack_degraded(kv, EFS_RAFT_GROUP_SHARD, EFS_MD_PACK_DEGRADED_MARK, 78, 1,
                                            2, EFS_PACK_DEGRADED_R_BAD, &out) == EFS_OK && out == 1);
        uint64_t ids[3] = {77, 78, 999}, gens[3] = {1, 1, 1};
        uint32_t retired = 9;
        assert(efs_meta_apply_pack_retire(kv, EFS_RAFT_GROUP_SHARD, ids, gens, 3, &retired) == EFS_OK);
        assert(retired == 1);
        assert(efs_pack_object_get(kv, EFS_RAFT_GROUP_SHARD, 77, 1, cur) == EFS_ERR_NOT_FOUND);
        assert(efs_pack_object_get(kv, EFS_RAFT_GROUP_SHARD, 78, 1, cur) == EFS_OK);
        /* The retired segment's mark went with it in the same apply. */
        assert(efs_pack_degraded_get(kv, EFS_RAFT_GROUP_SHARD, 77, 1, &m, NULL) == EFS_ERR_NOT_FOUND);
        assert(efs_pack_degraded_get(kv, EFS_RAFT_GROUP_SHARD, 78, 1, &m, NULL) == EFS_OK && m == 2);
        {
            uint8_t key[EFS_PACK_OBJECT_KEY_BYTES], bad[4] = {5, 1, 0, 0};
            assert(efs_pack_degraded_key(EFS_RAFT_GROUP_SHARD, 78, 1, key) == EFS_OK);
            assert(efs_kv_put(kv, key, sizeof(key), bad, sizeof(bad)) == EFS_OK);
            assert(efs_pack_degraded_get(kv, EFS_RAFT_GROUP_SHARD, 78, 1, &m, NULL) == EFS_OK && m == 5);
            bad[2] = 1;
            assert(efs_kv_put(kv, key, sizeof(key), bad, sizeof(bad)) == EFS_OK);
            assert(efs_pack_degraded_get(kv, EFS_RAFT_GROUP_SHARD, 78, 1, &m, NULL) == EFS_ERR_PROTO);
            assert(efs_meta_apply_pack_degraded(kv, EFS_RAFT_GROUP_SHARD, EFS_MD_PACK_DEGRADED_MARK, 78,
                                                1, 1, EFS_PACK_DEGRADED_R_BAD, &out) == EFS_ERR_PROTO);
            assert(efs_kv_del(kv, key, sizeof(key)) == EFS_OK);
        }
        assert(efs_meta_apply_pack_retire(kv, EFS_RAFT_GROUP_SHARD, ids, gens, 3, &retired) == EFS_OK &&
               retired == 0);
        free(act);
    }

    /* The O_TRUNC race (B6): the packer read a candidate, then a rewrite's
     * publication re-added the same key (same inode generation) before the
     * packer's UNINDEX committed. Compare-and-delete leaves the new one. */
    {
        efs_ino_t rx = 0;
        for (int i = 0; !rx && i < 4096; i++) {
            snprintf(name, sizeof(name), "race%d", i);
            efs_ino_t x = create(kv, name);
            if (efs_raft_shard_group(efs_kv_lane_shard(x, 0)) == EFS_RAFT_GROUP_SHARD) rx = x;
        }
        assert(rx);
        publish(kv, rx, 0, 0xa00, 300);
        struct efs_pack_unindex_item seen, cur, other;
        assert(cand_value(kv, 0, rx, &seen) == EFS_OK && seen.stamp >= 1);
        publish(kv, rx, 0xa00, 0xa01, 0);   /* the truncate: size 0, no candidate */
        publish(kv, rx, 0xa01, 0xa02, 310); /* the rewrite re-adds the key */
        assert(cand_value(kv, 0, rx, &cur) == EFS_OK);
        assert(cur.inode_generation == seen.inode_generation && cur.stamp > seen.stamp);
        assert(efs_meta_apply_pack_unindex(kv, EFS_RAFT_GROUP_SHARD, &seen, 1) == EFS_OK);
        assert(cand_value(kv, 0, rx, &other) == EFS_OK && other.stamp == cur.stamp);
        other.inode_generation++; /* another generation's value is no match either */
        assert(efs_meta_apply_pack_unindex(kv, EFS_RAFT_GROUP_SHARD, &other, 1) == EFS_OK);
        assert(cand_value(kv, 0, rx, &other) == EFS_OK);
        /* The exact value deletes; a repeat finds no key and is a no-op. */
        assert(efs_meta_apply_pack_unindex(kv, EFS_RAFT_GROUP_SHARD, &cur, 1) == EFS_OK);
        assert(cand_value(kv, 0, rx, &other) == EFS_ERR_NOT_FOUND);
        assert(efs_meta_apply_pack_unindex(kv, EFS_RAFT_GROUP_SHARD, &cur, 1) == EFS_OK);
        /* Fail closed: a stored value of another length is PROTO and stays. */
        uint8_t ck[EFS_PACK_CANDIDATE_KEY_BYTES], cv[EFS_PACK_CANDIDATE_VAL_BYTES + 8] = {0};
        assert(efs_pack_candidate_key(efs_pack_group_anchor(EFS_RAFT_GROUP_SHARD), 0, rx, ck) == EFS_OK);
        assert(efs_kv_put(kv, ck, sizeof(ck), cv, 8) == EFS_OK);
        assert(efs_meta_apply_pack_unindex(kv, EFS_RAFT_GROUP_SHARD, &cur, 1) == EFS_ERR_PROTO);
        assert(efs_kv_put(kv, ck, sizeof(ck), cv, sizeof(cv)) == EFS_OK);
        assert(efs_meta_apply_pack_unindex(kv, EFS_RAFT_GROUP_SHARD, &cur, 1) == EFS_ERR_PROTO);
        assert(efs_kv_del(kv, ck, sizeof(ck)) == EFS_OK);
        cur.epoch = EFS_PACK_CURSOR_EPOCH; /* the backfill cursor is never a member */
        assert(efs_meta_apply_pack_unindex(kv, EFS_RAFT_GROUP_SHARD, &cur, 1) == EFS_ERR_INVAL);
    }

    free(image); free(o); free(sw); free(wire); free(back); free(cur);
    efs_kv_lsm_close(kv);
    puts("pack switch: admit, exact-source CAS, cancel, replay, overwrite release, sweep release, retire, candidate index, compare-and-delete UNINDEX, backfill cursor, K37 degraded marks PASS");
    return 0;
}
