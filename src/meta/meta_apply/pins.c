/* meta_apply/pins.c: K121 stages 2 and 3, the capture, the compare and the wire form of
 * the guard of a mutation whose caller may give up on it (meta_apply.h). */

#include "apply_internal.h"
#include "rows.h"
#include "lookup.h"
#include "lanes.h"
#include "efs/checksum.h"

/* A short digest keeps the guard small: a larger entry made the one-chunk p95 worse by 0.3 to 0.5 ms. */
static void pin_digest(const uint8_t row[INO_VAL], uint8_t out[EFS_META_PIN_DIGEST])
{
    uint8_t h[EFS_HASH_SIZE];

    efs_hash(row, INO_VAL, h);
    memcpy(out, h, EFS_META_PIN_DIGEST);
}

int efs_meta_capture_lane_pins_own(struct efs_kv *kv, efs_ino_t ino,
                                   efs_txn_coord_fn coord, void *ctx,
                                   struct efs_meta_pin_plan *out, int want_own)
{
    struct efs_meta_row row;
    struct efs_txn_pending pending = {0};
    uint8_t ig;
    int moved = 0, rc;

    if (!kv || !ino || !coord || !out)
        return EFS_ERR_INVAL;
    memset(out, 0, sizeof(*out));
    if (want_own) {
        out->own = calloc(EFS_META_LANES, sizeof(*out->own));
        if (!out->own)
            return EFS_ERR_NOMEM;
    }
    rc = inode_read_tx(kv, ino, coord, ctx, &pending, &row);
    if (rc != EFS_OK)
        return rc;
    if (!S_ISREG(row.mode))
        return EFS_ERR_INVAL;
    pack_inode(out->cmp.row, &row);
    pin_digest(out->cmp.row, out->cmp.digest);
    ig = efs_raft_shard_group(efs_kv_inode_shard(ino));
    rc = resize_parts_add(&out->parts, efs_kv_inode_shard(ino));
    for (uint8_t lane = 0; lane < EFS_META_LANES && rc == EFS_OK; ++lane) {
        struct efs_meta_mtime_image *im = &out->pins[out->npins];
        struct lane_rec stamp;
        uint32_t len = 0, shard = efs_kv_lane_shard(ino, lane);

        if (!(row.active_lanes & (1ull << lane)))
            continue;
        rc = resize_lane_read(kv, 0, ino, row.generation, lane, coord, ctx, &pending,
                              im->expected, &len, &stamp);
        if (rc != EFS_OK)
            return rc;
        if (efs_raft_shard_group(shard) == ig) {
            out->cmp.own_mask |= 1ull << lane;
            out->cmp.own_seq[lane] = len ? stamp.seq : UINT64_MAX;
            if (want_own) {
                /* K165: the rename also pins its victim's own-group lanes, value unchanged. */
                struct efs_meta_mtime_image *oi = &out->own[out->nown];

                rc = efs_kv_key_lane(shard, ino, row.generation, lane, oi->key, &oi->klen);
                if (rc != EFS_OK)
                    return rc;
                oi->expected_len = oi->new_len = len ? len : EFS_TXN_ABSENT;
                if (len) {
                    memcpy(oi->expected, im->expected, len);
                    memcpy(oi->value, im->expected, len);
                }
                rc = resize_parts_add(&out->parts, shard);
                out->nown++;
            }
            continue;
        }
        /* A lane of the other group: pinned, value unchanged (an absent row stays absent). */
        rc = efs_kv_key_lane(shard, ino, row.generation, lane, im->key, &im->klen);
        if (rc != EFS_OK)
            return rc;
        im->expected_len = len ? len : EFS_TXN_ABSENT;
        im->new_len = len ? len : EFS_TXN_ABSENT;
        if (len)
            memcpy(im->value, im->expected, len);
        rc = resize_parts_add(&out->parts, shard);
        out->npins++;
    }
    if (rc == EFS_OK)
        rc = efs_txn_pending_recheck(&pending, coord, ctx, &moved);
    return rc != EFS_OK ? rc : moved ? EFS_ERR_BUSY : EFS_OK;
}

int efs_meta_capture_lane_pins(struct efs_kv *kv, efs_ino_t ino,
                               efs_txn_coord_fn coord, void *ctx,
                               struct efs_meta_pin_plan *out)
{
    return efs_meta_capture_lane_pins_own(kv, ino, coord, ctx, out, 0);
}

/* K121: a shrink's pins carry the epoch it moves to, so COMMIT's RESOLVE fences the other group's lanes with it
 * before any record of an older epoch can reach them (that group's apply reads no inode row). */
int efs_meta_pin_stamp(struct efs_meta_pin_plan *plan, uint64_t epoch)
{
    for (uint32_t i = 0; plan && i < plan->npins; i++) {
        struct efs_meta_mtime_image *im = &plan->pins[i];
        struct lane_rec ln;

        memset(&ln, 0, sizeof(ln));
        if (im->expected_len != EFS_TXN_ABSENT) {
            int rc = unpack_lane(im->expected, im->expected_len, &ln);
            if (rc != EFS_OK)
                return rc;
        }
        (void)lane_adopt(&ln, epoch);
        pack_lane(im->value, &ln);
        im->new_len = LANE_VAL;
    }
    return plan ? EFS_OK : EFS_ERR_INVAL;
}

int efs_meta_pin_stamped(const uint8_t *expected, const uint8_t *value, uint32_t len)
{
    struct lane_rec was, to;
    uint8_t made[LANE_VAL];
    uint64_t epoch;

    if (len != LANE_VAL || unpack_lane(expected, len, &was) != EFS_OK || unpack_lane(value, len, &to) != EFS_OK)
        return 0;
    epoch = to.fenced_epoch;
    /* UINT64_MAX is a directory lane's retirement, never a shrink's epoch. */
    if (epoch == UINT64_MAX || !lane_adopt(&was, epoch))
        return 0;
    pack_lane(made, &was);
    return !memcmp(made, value, LANE_VAL);
}

int efs_meta_pin_row(const struct efs_meta_pin_cmp *cmp, struct efs_meta_row *out)
{
    return cmp && out ? unpack_inode(cmp->row, INO_VAL, out) : EFS_ERR_INVAL;
}

int efs_meta_pin_compare(struct efs_kv *kv, efs_ino_t ino,
                         const struct efs_meta_pin_cmp *cmp)
{
    struct efs_meta_row row;
    uint8_t now[INO_VAL], dg[EFS_META_PIN_DIGEST];
    int rc;

    if (!kv || !ino || !cmp)
        return EFS_ERR_INVAL;
    rc = efs_meta_apply_get_inode(kv, ino, &row);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_ERR_STALE;
    if (rc != EFS_OK)
        return rc;
    /* An apply reads only its own group's keys (K136): a mask naming a lane of the other group
     * is not something this group's capture can have produced. */
    for (uint8_t lane = 0; lane < EFS_META_LANES; ++lane)
        if ((cmp->own_mask & (1ull << lane)) &&
            efs_raft_shard_group(efs_kv_lane_shard(ino, lane)) != efs_raft_shard_group(efs_kv_inode_shard(ino)))
            return EFS_ERR_INVAL;
    pack_inode(now, &row);
    pin_digest(now, dg);
    if (memcmp(dg, cmp->digest, sizeof(dg)))
        return EFS_ERR_STALE;
    for (uint8_t lane = 0; lane < EFS_META_LANES; ++lane) {
        uint8_t key[EFS_KV_KEY_MAX], val[LANE_VAL];
        uint32_t kl = 0, len = LANE_VAL;
        struct lane_rec stamp;
        uint64_t seq;

        if (!(cmp->own_mask & (1ull << lane)))
            continue;
        rc = efs_kv_key_lane(efs_kv_lane_shard(ino, lane), ino, row.generation, lane, key, &kl);
        if (rc != EFS_OK)
            return rc;
        rc = efs_kv_get(kv, key, kl, val, &len);
        if (rc == EFS_ERR_NOT_FOUND)
            seq = UINT64_MAX;
        else if (rc != EFS_OK)
            return rc;
        else {
            rc = unpack_lane(val, len, &stamp);
            if (rc != EFS_OK)
                return rc;
            seq = stamp.seq;
        }
        if (seq != cmp->own_seq[lane])
            return EFS_ERR_STALE;
    }
    return EFS_OK;
}

int efs_meta_pin_guard_pack(const struct efs_meta_pin_guard *g, uint8_t *out,
                            uint32_t cap, uint32_t *len)
{
    uint32_t n = 0, bits = (uint32_t)__builtin_popcountll(g ? g->cmp.own_mask : 0);

    if (!g || !out || !len || (g->has_txn != 0 && g->has_txn != 1) ||
        (g->has_txn && !efs_txn_parts_valid(&g->parts)))
        return EFS_ERR_INVAL;
    if (cap < 1u + (g->has_txn ? 17u + 4u * g->parts.n : 0u) + EFS_META_PIN_DIGEST + 8u + 8u * bits)
        return EFS_ERR_INVAL;
    out[n++] = (uint8_t)g->has_txn;
    if (g->has_txn) {
        memcpy(out + n, g->txid.bytes, EFS_TXN_ID_LEN);
        n += EFS_TXN_ID_LEN;
        out[n++] = g->parts.n;
        for (uint32_t i = 0; i < g->parts.n; ++i) {
            efs_store_be32(out + n, g->parts.shard[i]);
            n += 4;
        }
    }
    memcpy(out + n, g->cmp.digest, EFS_META_PIN_DIGEST);
    n += EFS_META_PIN_DIGEST;
    be64(out + n, g->cmp.own_mask);
    n += 8;
    for (uint8_t lane = 0; lane < EFS_META_LANES; ++lane)
        if (g->cmp.own_mask & (1ull << lane)) {
            be64(out + n, g->cmp.own_seq[lane]);
            n += 8;
        }
    *len = n;
    return EFS_OK;
}

int efs_meta_pin_guard_unpack(const uint8_t *in, uint32_t n, struct efs_meta_pin_guard *g)
{
    uint32_t off = 1, bits;

    if (!in || !g || n < 1 || in[0] > 1)
        return EFS_ERR_PROTO;
    memset(g, 0, sizeof(*g));
    g->has_txn = in[0];
    if (g->has_txn) {
        if (n < off + 17u)
            return EFS_ERR_PROTO;
        memcpy(g->txid.bytes, in + off, EFS_TXN_ID_LEN);
        off += EFS_TXN_ID_LEN;
        g->parts.n = in[off++];
        /* validated before the read: the count came off the wire and the array holds EFS_TXN_MAX_PART */
        if (g->parts.n > EFS_TXN_MAX_PART || n < off + 4u * g->parts.n)
            return EFS_ERR_PROTO;
        for (uint32_t i = 0; i < g->parts.n; ++i, off += 4)
            g->parts.shard[i] = efs_load_be32(in + off);
        if (!efs_txn_parts_valid(&g->parts))
            return EFS_ERR_PROTO;
    }
    if (n < off + EFS_META_PIN_DIGEST + 8u)
        return EFS_ERR_PROTO;
    memcpy(g->cmp.digest, in + off, EFS_META_PIN_DIGEST);
    off += EFS_META_PIN_DIGEST;
    g->cmp.own_mask = rd64(in + off);
    off += 8;
    bits = (uint32_t)__builtin_popcountll(g->cmp.own_mask);
    if (n != off + 8u * bits)
        return EFS_ERR_PROTO;
    for (uint8_t lane = 0; lane < EFS_META_LANES; ++lane)
        if (g->cmp.own_mask & (1ull << lane)) {
            g->cmp.own_seq[lane] = rd64(in + off);
            off += 8;
        }
    return EFS_OK;
}

int efs_meta_apply_decide_guarded(struct efs_kv *kv, efs_ino_t ino,
                                  const struct efs_meta_pin_guard *g)
{
    uint32_t coord;
    int rc, have = 0;

    if (!kv || !ino || !g || !g->has_txn)
        return EFS_ERR_INVAL;
    coord = efs_kv_inode_shard(ino);
    if (!efs_txn_parts_valid(&g->parts) || efs_txn_coordinator(&g->txid, &g->parts) != coord)
        return EFS_ERR_INVAL;
    rc = efs_txn_decision_get(kv, coord, &g->txid, &have);
    if (rc == EFS_OK) /* decided before this entry applied: the existing verdict rules */
        return efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_COMMIT);
    if (rc != EFS_ERR_NOT_FOUND)
        return rc;
    rc = efs_meta_pin_compare(kv, ino, &g->cmp);
    if (rc == EFS_OK)
        return efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_COMMIT);
    /* The state moved since the capture: this transaction is decided ABORT, in the entry that
     * was to commit it, so no copy of the entry commits it later. */
    if (rc == EFS_ERR_STALE) {
        int drc = efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_ABORT);

        return drc == EFS_OK ? EFS_ERR_STALE : drc;
    }
    return rc;
}
