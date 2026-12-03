/* Durable PUT ownership, with bounded admission and explicit replay floors.
 * Every data PUT and REPORT record is bound to one of these tickets (K13). */
#include "efs/put_ticket.h"
#include "efs/checksum.h"
#include "efs/kv_key.h"
#include "efs/publication.h"
#include "efs/session.h"
#include "efs/txn.h"
#include "efs/meta_cmd.h"
#include <string.h>

static void wr32(uint8_t *p, uint32_t v)
{
    for (unsigned i = 0; i < 4; i++)
        p[i] = (uint8_t)(v >> (24 - 8 * i));
}
static void wr64(uint8_t *p, uint64_t v)
{
    for (unsigned i = 0; i < 8; i++)
        p[i] = (uint8_t)(v >> (56 - 8 * i));
}
static uint32_t rd32(const uint8_t *p)
{
    uint32_t v = 0;
    for (unsigned i = 0; i < 4; i++)
        v = (v << 8) | p[i];
    return v;
}
static uint64_t rd64(const uint8_t *p)
{
    uint64_t v = 0;
    for (unsigned i = 0; i < 8; i++)
        v = (v << 8) | p[i];
    return v;
}
static int state_stored(uint32_t state)
{
    return state == EFS_PUT_TICKET_ADMITTED || state == EFS_PUT_TICKET_PUBLISHED ||
           state == EFS_PUT_TICKET_REJECTED;
}
static uint32_t ticket_shard(const struct efs_put_ticket *t)
{
    return efs_kv_lane_shard(t->ino, t->ci % EFS_META_LANES);
}
static int ticket_key(const struct efs_put_ticket *t, uint8_t key[51])
{
    struct efs_opid_req req = {0};
    if (!t || !t->ino || !t->inode_gen || !t->object || !t->id.session_epoch)
        return EFS_ERR_INVAL;
    if ((!t->delta_len && t->delta_off) ||
        (uint64_t)t->delta_off + t->delta_len > (uint64_t)t->fragment_len * 2)
        return EFS_ERR_INVAL;
    req.id = t->id;
    if (!t->member_mask || (t->member_mask & ~((1u << EFS_MAX_NODES) - 1u)) ||
        !t->fragment_len || t->fragment_len > EFS_MAX_CHUNK_SIZE / 2 ||
        __builtin_popcount(t->member_mask) < EFS_NUM_FRAGMENTS ||
        t->coding_profile != EFS_META_PROFILE_K2F1)
        return EFS_ERR_INVAL;
    for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        if (!t->nodes[i])
            return EFS_ERR_INVAL;
        for (unsigned j = 0; j < i; j++)
            if (t->nodes[i] == t->nodes[j])
                return EFS_ERR_INVAL;
    }
    if (!efs_opid_req_valid(&req))
        return EFS_ERR_INVAL;
    if (t->object != efs_meta_candidate_gen(t->id.client_uuid, t->id.session_epoch,
                                            t->id.seq, t->ci, 0))
        return EFS_ERR_INVAL;
    uint32_t sh = ticket_shard(t);
    key[0] = (uint8_t)(sh >> 8);
    key[1] = (uint8_t)sh;
    key[2] = EFS_KV_KIND_PUT_TICKET;
    memcpy(key + 3, t->id.client_uuid, 16);
    wr32(key + 19, t->id.session_epoch);
    /* Sequence first: one bounded ordered stream per session/lane shard. */
    wr64(key + 23, t->id.seq);
    wr64(key + 31, t->ino);
    wr64(key + 39, t->inode_gen);
    wr32(key + 47, t->ci);
    return EFS_OK;
}
int efs_put_ticket_encode(const struct efs_put_ticket *t,
                           uint8_t out[EFS_PUT_TICKET_WIRE_LEN])
{
    uint8_t key[EFS_PUT_TICKET_KEY_LEN];
    if(!out)return EFS_ERR_INVAL;
    int rc=ticket_key(t,key);if(rc!=EFS_OK)return rc;
    memcpy(out,t->id.client_uuid,16);wr32(out+16,t->id.session_epoch);
    wr64(out+20,t->id.seq);wr64(out+28,t->ino);wr64(out+36,t->inode_gen);
    wr32(out+44,t->ci);wr64(out+48,t->object);memcpy(out+56,t->body_digest,32);
    for(unsigned i=0;i<EFS_NUM_FRAGMENTS;i++)wr32(out+88+4*i,t->nodes[i]);
    memcpy(out+100,t->checksums,sizeof(t->checksums));
    wr32(out+196,t->delta_off);wr32(out+200,t->delta_len);
    wr32(out+204,t->coding_profile);wr32(out+208,t->fragment_len);
    wr32(out+212,t->member_mask);wr64(out+216,t->order);return EFS_OK;
}
int efs_put_ticket_decode(const uint8_t *in,uint32_t bytes,struct efs_put_ticket *out)
{
    if(!in || !out || bytes!=EFS_PUT_TICKET_WIRE_LEN)return EFS_ERR_INVAL;
    struct efs_put_ticket t={0};uint8_t key[EFS_PUT_TICKET_KEY_LEN];
    memcpy(t.id.client_uuid,in,16);t.id.session_epoch=rd32(in+16);t.id.seq=rd64(in+20);
    t.ino=rd64(in+28);t.inode_gen=rd64(in+36);t.ci=rd32(in+44);
    t.object=rd64(in+48);memcpy(t.body_digest,in+56,32);
    for(unsigned i=0;i<EFS_NUM_FRAGMENTS;i++)t.nodes[i]=rd32(in+88+4*i);
    memcpy(t.checksums,in+100,sizeof(t.checksums));
    t.delta_off=rd32(in+196);t.delta_len=rd32(in+200);t.coding_profile=rd32(in+204);
    t.fragment_len=rd32(in+208);t.member_mask=rd32(in+212);t.order=rd64(in+216);
    int rc=ticket_key(&t,key);if(rc!=EFS_OK)return rc;
    *out=t;return EFS_OK;
}

static void ticket_value(const struct efs_put_ticket *t, uint32_t state,
                         uint8_t val[EFS_PUT_TICKET_VAL_LEN])
{
    wr32(val, 1);
    wr32(val + 4, state);
    wr64(val + 8, t->object);
    memcpy(val + 16, t->body_digest, EFS_HASH_SIZE);
    for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; i++)
        wr32(val + 48 + i * 4, t->nodes[i]);
    memcpy(val + 60, t->checksums, sizeof(t->checksums));
    wr32(val + 156, t->delta_off);
    wr32(val + 160, t->delta_len);
    wr32(val + 164, t->coding_profile);
    wr32(val + 168, t->fragment_len);
    wr32(val + 172, t->member_mask);
    wr32(val + 176, 0);
    wr64(val + 180, 0); /* admit_stamp: set by insert_ticket, kept by rewrites */
    wr64(val + 188, 0); /* order: the client's snapshot order, set by insert_ticket, kept by rewrites */
}
static int ticket_floor(struct efs_kv *kv, const uint8_t key[51], uint64_t *floor)
{
    uint8_t fk[23], val[12];
    uint32_t len = sizeof(val);
    memcpy(fk, key, sizeof(fk));
    fk[2] = EFS_KV_KIND_PUT_FLOOR;
    int rc = efs_kv_get(kv, fk, sizeof(fk), val, &len);
    if (rc == EFS_ERR_NOT_FOUND) {
        *floor = 0;
        return EFS_OK;
    }
    if (rc != EFS_OK)
        return rc;
    if (len != sizeof(val) || rd32(val) != 1 || !rd64(val + 4))
        return EFS_ERR_PROTO;
    *floor = rd64(val + 4);
    return EFS_OK;
}
int efs_put_ticket_from_pub(const struct efs_meta_pub *p, struct efs_put_ticket *t)
{
    if (!p || !t || !p->fresh_object || !p->put_fragment_len ||
        memcmp(p->publication_id.client_uuid, p->put_id.client_uuid,
               EFS_OPID_UUID_LEN) ||
        p->publication_id.session_epoch != p->put_id.session_epoch)
        return EFS_ERR_INVAL;
    struct efs_meta_pub body = *p;
    body.publication_id = p->put_id;
    body.ticketed = 0;
    /* Admission binds only immutable PUT bytes/geometry/placement. A CAS
     * retry may use another expected mapping without changing its body. */
    body.expected_gen = 0;
    body.new_size = 0;
    body.content_epoch = 0;
    body.delta_base_n = 0;
    body.delta_base_seq = 0;
    memset(t, 0, sizeof(*t));
    t->id = p->put_id;
    t->delegation_grant = p->delegation_grant;
    t->ino = p->ino;
    t->inode_gen = p->inode_gen;
    t->ci = p->chunk_index;
    t->object = p->candidate_gen;
    memcpy(t->nodes, p->ch.nodes, sizeof(t->nodes));
    memcpy(t->checksums, p->ch.checksums, sizeof(t->checksums));
    t->delta_off = p->delta_off;
    t->delta_len = p->delta_len;
    t->coding_profile = p->coding_profile_id;
    t->fragment_len = p->put_fragment_len;
    t->member_mask = p->put_member_mask;
    uint8_t input[EFS_HASH_SIZE + 8];
    int rc = efs_publication_digest(&body, input);
    if (rc != EFS_OK)
        return rc;
    wr32(input + EFS_HASH_SIZE, t->fragment_len);
    wr32(input + EFS_HASH_SIZE + 4, t->member_mask);
    efs_hash(input, sizeof(input), t->body_digest);
    return EFS_OK;
}
int efs_put_ticket_get(struct efs_kv *kv, const struct efs_put_ticket *t,
                       uint32_t *state)
{
    uint8_t key[51], val[EFS_PUT_TICKET_VAL_LEN];
    uint32_t len = sizeof(val);
    uint64_t floor;
    if (!kv || !state)
        return EFS_ERR_INVAL;
    int rc = ticket_key(t, key);
    if (rc == EFS_OK)
        rc = ticket_floor(kv, key, &floor);
    if (rc != EFS_OK)
        return rc;
    if (t->id.seq <= floor)
        return EFS_ERR_STALE;
    rc = efs_kv_get(kv, key, sizeof(key), val, &len);
    if (rc != EFS_OK)
        return rc;
    if (len != sizeof(val) || rd32(val) != 1 || !state_stored(rd32(val + 4)) ||
        rd64(val + 8) != t->object ||
        memcmp(val + 16, t->body_digest, EFS_HASH_SIZE))
        return EFS_ERR_PROTO;
    uint8_t expected[EFS_PUT_TICKET_VAL_LEN];
    ticket_value(t, rd32(val + 4), expected);
    if (memcmp(expected, val, EFS_PUT_TICKET_BODY_LEN))
        return EFS_ERR_PROTO;
    *state = rd32(val + 4);
    return EFS_OK;
}
/* The stored admission stamp and order (val[180,196)), after the full body validation of get. */
static int stored_tail(struct efs_kv *kv, const struct efs_put_ticket *t, uint8_t tail[16])
{
    uint8_t key[51], val[EFS_PUT_TICKET_VAL_LEN];
    uint32_t len = sizeof(val), state;
    int rc = efs_put_ticket_get(kv, t, &state);
    if (rc == EFS_OK)
        rc = ticket_key(t, key);
    if (rc == EFS_OK)
        rc = efs_kv_get(kv, key, sizeof(key), val, &len);
    if (rc != EFS_OK)
        return rc;
    memcpy(tail, val + 180, 16);
    return EFS_OK;
}
int efs_put_ticket_admit_stamp(struct efs_kv *kv, const struct efs_put_ticket *t, uint64_t *stamp)
{
    uint8_t tail[16];
    if (!stamp)
        return EFS_ERR_INVAL;
    int rc = stored_tail(kv, t, tail);
    if (rc == EFS_OK)
        *stamp = rd64(tail);
    return rc;
}
/* The client's snapshot order of this ticket's object (0: unordered). */
int efs_put_ticket_order(struct efs_kv *kv, const struct efs_put_ticket *t, uint64_t *order)
{
    uint8_t tail[16];
    if (!order)
        return EFS_ERR_INVAL;
    int rc = stored_tail(kv, t, tail);
    if (rc == EFS_OK)
        *order = rd64(tail + 8);
    return rc;
}
struct ticket_scan {
    unsigned count;
    uint64_t first;
    int rc;
};
static int scan_ticket(void *user, const uint8_t *key, uint32_t kl, const uint8_t *val,
                       uint32_t vl)
{
    struct ticket_scan *s = user;
    if (kl != 51 || !rd64(key + 23) || vl != EFS_PUT_TICKET_VAL_LEN || rd32(val) != 1 ||
        !state_stored(rd32(val + 4)) || !rd64(val + 8)) {
        s->rc = EFS_ERR_PROTO;
        return 1;
    }
    if (!s->count)
        s->first = rd64(key + 23);
    s->count++;
    return 1; /* sequence-ordered: the first key is the stream head */
}
/* Head of one session/lane-shard stream. */
static int stream_head(struct efs_kv *kv, const uint8_t key[51], struct ticket_scan *s)
{
    memset(s, 0, sizeof(*s));
    int rc = efs_kv_scan_prefix(kv, key, 23, scan_ticket, s);
    return rc == EFS_OK || rc == 1 ? s->rc : rc;
}
/* Live-ticket count per stream: the admission bound without a full scan. */
static void count_key(const uint8_t key[51], uint8_t ck[23])
{
    memcpy(ck, key, 23);
    ck[2] = EFS_KV_KIND_PUT_COUNT;
}
static int stream_count(struct efs_kv *kv, const uint8_t key[51], uint32_t *count)
{
    uint8_t ck[23], val[8];
    uint32_t len = sizeof(val);
    count_key(key, ck);
    int rc = efs_kv_get(kv, ck, sizeof(ck), val, &len);
    if (rc == EFS_ERR_NOT_FOUND) {
        *count = 0;
        return EFS_OK;
    }
    if (rc != EFS_OK)
        return rc;
    if (len != sizeof(val) || rd32(val) != 1 || !rd32(val + 4) ||
        rd32(val + 4) > EFS_PUT_TICKET_MAX)
        return EFS_ERR_PROTO;
    *count = rd32(val + 4);
    return EFS_OK;
}
/* Batch item for a new count; zero deletes the key. */
static void count_item(const uint8_t key[51], uint32_t count, uint8_t ck[23], uint8_t cv[8],
                       struct efs_kv_item *item)
{
    count_key(key, ck);
    wr32(cv, 1);
    wr32(cv + 4, count);
    *item = count ? (struct efs_kv_item){EFS_KV_PUT, ck, 23, cv, 8}
                  : (struct efs_kv_item){EFS_KV_DEL, ck, 23, NULL, 0};
}
/* D31 stream index on the group's anchor shard, present while the stream
 * holds a ticket. Same batch as the count transition 0 -> 1 / 1 -> 0. */
static void stream_index_key(const uint8_t key[23], uint8_t ik[EFS_PUT_STREAM_KEY_LEN])
{
    uint32_t sh = ((uint32_t)key[0] << 8) | key[1], anchor = efs_kv_anchor_shard(sh);
    ik[0] = (uint8_t)(anchor >> 8);
    ik[1] = (uint8_t)anchor;
    ik[2] = EFS_KV_KIND_PUT_STREAM;
    memcpy(ik + 3, key + 3, 20); /* uuid, epoch */
    ik[23] = key[0];
    ik[24] = key[1];
}
static void stream_index_item(const uint8_t key[51], int live, uint8_t ik[EFS_PUT_STREAM_KEY_LEN],
                              uint8_t iv[4], struct efs_kv_item *item)
{
    stream_index_key(key, ik);
    wr32(iv, 1);
    *item = live ? (struct efs_kv_item){EFS_KV_PUT, ik, EFS_PUT_STREAM_KEY_LEN, iv, 4}
                 : (struct efs_kv_item){EFS_KV_DEL, ik, EFS_PUT_STREAM_KEY_LEN, NULL, 0};
}
/* A new stream entry in state ADMITTED (admission) or REJECTED (settle of a
 * ticket whose admission never applied: a late admission then finds it). */
static int insert_ticket(struct efs_kv *kv, const struct efs_put_ticket *t,
                         const uint8_t key[51], uint32_t state, uint64_t stamp)
{
    uint8_t val[EFS_PUT_TICKET_VAL_LEN], ck[23], cv[8], ik[EFS_PUT_STREAM_KEY_LEN], iv[4];
    uint32_t live;
    int rc = stream_count(kv, key, &live);
    if (rc != EFS_OK)
        return rc;
    if (live >= EFS_PUT_TICKET_MAX)
        return EFS_ERR_BUSY;
    /* A sequence cannot identify two different bodies/files in this lane.
     * Probe its 31-byte prefix before admitting a new key. */
    struct ticket_scan same = {0};
    rc = efs_kv_scan_prefix(kv, key, 31, scan_ticket, &same);
    if (rc != EFS_OK && rc != 1)
        return rc;
    if (same.rc)
        return same.rc;
    if (same.count)
        return EFS_ERR_PROTO;
    ticket_value(t, state, val);
    wr64(val + 180, stamp);
    wr64(val + 188, t->order);
    struct efs_kv_item items[3] = {{EFS_KV_PUT, key, 51, val, sizeof(val)}};
    unsigned n = 1;
    count_item(key, live + 1, ck, cv, &items[n++]);
    if (!live)
        stream_index_item(key, 1, ik, iv, &items[n++]);
    return efs_kv_batch(kv, items, n);
}
int efs_put_ticket_admit(struct efs_kv *kv, const struct efs_put_ticket *t)
{
    uint8_t key[51];
    uint32_t state;
    if (!kv)
        return EFS_ERR_INVAL;
    int rc = ticket_key(t, key);
    if (rc != EFS_OK)
        return rc;
    rc =
        efs_session_accept(kv, ticket_shard(t), t->id.client_uuid, t->id.session_epoch);
    if (rc != EFS_OK)
        return rc;
    rc = efs_put_ticket_get(kv, t, &state);
    if (rc == EFS_OK)
        return state == EFS_PUT_TICKET_ADMITTED ? EFS_OK : EFS_ERR_STALE;
    if (rc != EFS_ERR_NOT_FOUND)
        return rc;
    uint64_t stamp;
    rc = efs_meta_apply_lane_seq(kv, t->ino, t->inode_gen, t->ci, &stamp);
    if (rc != EFS_OK)
        return rc;
    return insert_ticket(kv, t, key, EFS_PUT_TICKET_ADMITTED, stamp);
}
int efs_put_ticket_publish_item(struct efs_kv *kv, const struct efs_put_ticket *t,
                                uint8_t key[51], uint8_t val[EFS_PUT_TICKET_VAL_LEN],
                                struct efs_kv_item *item)
{
    uint32_t state;
    if (!kv || !item || !key || !val)
        return EFS_ERR_INVAL;
    int rc = ticket_key(t, key);
    if (rc == EFS_OK)
        rc = efs_session_accept(kv, ticket_shard(t), t->id.client_uuid,
                                t->id.session_epoch);
    if (rc == EFS_OK)
        rc = efs_put_ticket_get(kv, t, &state);
    if (rc != EFS_OK)
        return rc;
    if (state != EFS_PUT_TICKET_ADMITTED)
        return EFS_ERR_STALE;
    ticket_value(t, EFS_PUT_TICKET_PUBLISHED, val);
    rc = stored_tail(kv, t, val + 180);
    if (rc != EFS_OK)
        return rc;
    *item = (struct efs_kv_item){EFS_KV_PUT, key, 51, val, EFS_PUT_TICKET_VAL_LEN};
    return EFS_OK;
}
/* D31: the orphan record key, on the anchor shard of the ticket's group. */
static int orphan_key(const struct efs_put_ticket *t, uint8_t ok[EFS_PUT_ORPHAN_KEY_LEN])
{
    uint8_t key[51];
    int rc = ticket_key(t, key);
    if (rc != EFS_OK)
        return rc;
    uint32_t anchor = efs_kv_anchor_shard(ticket_shard(t));
    ok[0] = (uint8_t)(anchor >> 8);
    ok[1] = (uint8_t)anchor;
    ok[2] = EFS_KV_KIND_PUT_ORPHAN;
    ok[3] = key[0];
    ok[4] = key[1];
    memcpy(ok + 5, key + 3, 48);
    return EFS_OK;
}
/* Retire the stream head. REJECTED moves its body into the orphan ledger in
 * the same batch; the last ticket also drops the stream's index entry. */
static int retire_head(struct efs_kv *kv, const struct efs_put_ticket *t,
                       const uint8_t key[51], uint32_t state)
{
    uint8_t fk[23], val[12], ok[EFS_PUT_ORPHAN_KEY_LEN], ov[EFS_PUT_TICKET_VAL_LEN], ck[23], cv[8];
    uint8_t ik[EFS_PUT_STREAM_KEY_LEN], iv[4];
    uint32_t live;
    struct ticket_scan s;
    int rc = stream_head(kv, key, &s);
    if (rc != EFS_OK)
        return rc;
    if (!s.count || s.first != t->id.seq)
        return EFS_ERR_BUSY;
    rc = stream_count(kv, key, &live);
    if (rc != EFS_OK)
        return rc;
    if (!live)
        return EFS_ERR_PROTO;
    memcpy(fk, key, sizeof(fk));
    fk[2] = EFS_KV_KIND_PUT_FLOOR;
    wr32(val, 1);
    wr64(val + 4, t->id.seq);
    struct efs_kv_item items[5] = {{EFS_KV_DEL, key, 51, NULL, 0},
                                   {EFS_KV_PUT, fk, 23, val, sizeof(val)}};
    unsigned n = 2;
    count_item(key, live - 1, ck, cv, &items[n++]);
    if (live == 1)
        stream_index_item(key, 0, ik, iv, &items[n++]);
    if (state == EFS_PUT_TICKET_REJECTED) {
        rc = orphan_key(t, ok);
        if (rc != EFS_OK)
            return rc;
        ticket_value(t, EFS_PUT_TICKET_REJECTED, ov);
        items[n++] = (struct efs_kv_item){EFS_KV_PUT, ok, sizeof(ok), ov, sizeof(ov)};
    }
    return efs_kv_batch(kv, items, n);
}
int efs_put_ticket_retired(struct efs_kv *kv,const struct efs_put_ticket *t,int *out)
{
    if (!kv || !out) return EFS_ERR_INVAL;
    *out=0;
    uint8_t key[EFS_PUT_TICKET_KEY_LEN];uint64_t floor;
    int rc=ticket_key(t,key);
    if (rc==EFS_OK)rc=ticket_floor(kv,key,&floor);
    if (rc==EFS_OK)*out=t->id.seq<=floor;
    return rc;
}

int efs_put_ticket_state(struct efs_kv *kv,const struct efs_put_ticket *t,uint32_t *state)
{
    if (!state) return EFS_ERR_INVAL;
    *state=0;
    int retired;
    int rc=efs_put_ticket_retired(kv,t,&retired);
    if (rc!=EFS_OK) return rc;
    if (retired) { *state=EFS_PUT_TICKET_RETIRED; return EFS_OK; }
    return efs_put_ticket_get(kv,t,state);
}

int efs_put_ticket_reject(struct efs_kv *kv,const struct efs_put_ticket *t)
{
    uint8_t key[51],val[EFS_PUT_TICKET_VAL_LEN];
    uint32_t state;
    if (!kv) return EFS_ERR_INVAL;
    int rc=ticket_key(t,key);
    if (rc==EFS_OK) rc=efs_put_ticket_get(kv,t,&state);
    if (rc!=EFS_OK) return rc;
    if (state==EFS_PUT_TICKET_REJECTED) return EFS_OK;
    if (state!=EFS_PUT_TICKET_ADMITTED) return EFS_ERR_STALE; /* PUBLISHED */
    ticket_value(t,EFS_PUT_TICKET_REJECTED,val);
    rc=stored_tail(kv,t,val+180);
    if (rc!=EFS_OK) return rc;
    return efs_kv_put(kv,key,sizeof(key),val,sizeof(val));
}

/* A staged multi-chunk publication (K14) may still publish this object at
 * RESOLVE; never abandon a ticket under it (BUSY). OK when none. */
static int stage_pending(struct efs_kv *kv,const struct efs_put_ticket *t)
{
    struct efs_txid tx;struct efs_txn_parts parts;
    int staged=efs_meta_pub_stage_peek(kv,t->ino,t->inode_gen,t->ci,&tx,&parts);
    return staged==EFS_OK?EFS_ERR_BUSY:staged==EFS_ERR_NOT_FOUND?EFS_OK:staged;
}

/* K225: rejects an ADMITTED ticket (durably, and only when no staged publication may still publish it: BUSY)
 * without retiring anything, so the verdict stays readable. *state: its state after (RETIRED: already gone). */
static int settle_reject(struct efs_kv *kv,const struct efs_put_ticket *t,uint8_t *key,uint32_t *state)
{
    int rc=ticket_key(t,key);
    if (rc==EFS_OK) rc=efs_session_accept(kv,ticket_shard(t),t->id.client_uuid,t->id.session_epoch);
    if (rc==EFS_OK) rc=efs_put_ticket_state(kv,t,state);
    if (rc==EFS_ERR_NOT_FOUND) {
        /* The owner gave up an admission whose apply it never saw. */
        rc=insert_ticket(kv,t,key,EFS_PUT_TICKET_REJECTED,0);
        if (rc!=EFS_OK) return rc;
        *state=EFS_PUT_TICKET_REJECTED;
    }
    if (rc!=EFS_OK) return rc;
    if (*state==EFS_PUT_TICKET_ADMITTED) {
        rc=stage_pending(kv,t);
        if (rc==EFS_OK) rc=efs_put_ticket_reject(kv,t);
        if (rc!=EFS_OK) return rc;
        *state=EFS_PUT_TICKET_REJECTED;
    }
    return EFS_OK;
}

int efs_put_ticket_settle(struct efs_kv *kv,const struct efs_put_ticket *t)
{
    uint8_t key[51];
    uint32_t state;
    if (!kv) return EFS_ERR_INVAL;
    int rc=settle_reject(kv,t,key,&state);
    if (rc!=EFS_OK) return rc;
    if (state==EFS_PUT_TICKET_RETIRED) return EFS_OK;
    return retire_head(kv,t,key,state);
}

int efs_put_ticket_reject_only(struct efs_kv *kv,const struct efs_put_ticket *t)
{
    uint8_t key[51];
    uint32_t state;
    return kv ? settle_reject(kv,t,key,&state) : EFS_ERR_INVAL;
}

/* The stored record must be exactly this ticket's REJECTED value plus a
 * proper subset of its fragments acknowledged. */
static int orphan_value_ok(const struct efs_put_ticket *t,const uint8_t *val,uint32_t len,
                           uint32_t *acked)
{
    uint8_t want[EFS_PUT_TICKET_VAL_LEN];
    if (len != EFS_PUT_TICKET_VAL_LEN) return EFS_ERR_PROTO;
    ticket_value(t,EFS_PUT_TICKET_REJECTED,want);
    uint32_t mask=rd32(val+176);
    if (memcmp(val,want,176) || mask>=EFS_PUT_ORPHAN_ALL || rd64(val+180) || rd64(val+188)) return EFS_ERR_PROTO;
    if (acked) *acked=mask;
    return EFS_OK;
}

int efs_put_ticket_orphan_get(struct efs_kv *kv,const struct efs_put_ticket *t,uint32_t *acked)
{
    uint8_t key[EFS_PUT_ORPHAN_KEY_LEN],val[EFS_PUT_TICKET_VAL_LEN];
    uint32_t len=sizeof(val);
    if (!kv) return EFS_ERR_INVAL;
    int rc=orphan_key(t,key);
    if (rc==EFS_OK) rc=efs_kv_get(kv,key,sizeof(key),val,&len);
    return rc==EFS_OK?orphan_value_ok(t,val,len,acked):rc;
}

int efs_put_ticket_orphan(struct efs_kv *kv,const struct efs_put_ticket *t)
{
    return efs_put_ticket_orphan_get(kv,t,NULL);
}

int efs_put_ticket_orphan_ack(struct efs_kv *kv,const struct efs_put_ticket *t,uint32_t frags)
{
    uint8_t key[EFS_PUT_ORPHAN_KEY_LEN],val[EFS_PUT_TICKET_VAL_LEN];
    uint32_t len=sizeof(val),acked;
    if (!kv || !frags || (frags & ~EFS_PUT_ORPHAN_ALL)) return EFS_ERR_INVAL;
    int rc=orphan_key(t,key);
    /* No session gate (K133): the record is behind the stream's PUT_FLOOR,
     * so no ADMIT, PUBLISH or SETTLE of this seq applies again, and each
     * member sealed the floor before it deleted. */
    if (rc==EFS_OK) rc=efs_kv_get(kv,key,sizeof(key),val,&len);
    if (rc==EFS_ERR_NOT_FOUND) {
        /* Already collected (a retried acknowledgement), or never orphaned. */
        int retired=0;
        rc=efs_put_ticket_retired(kv,t,&retired);
        return rc!=EFS_OK?rc:retired?EFS_OK:EFS_ERR_NOT_FOUND;
    }
    if (rc==EFS_OK) rc=orphan_value_ok(t,val,len,&acked);
    if (rc!=EFS_OK) return rc;
    acked|=frags;
    if (acked==EFS_PUT_ORPHAN_ALL) return efs_kv_del(kv,key,sizeof(key));
    if (acked==rd32(val+176)) return EFS_OK;
    wr32(val+176,acked);
    return efs_kv_put(kv,key,sizeof(key),val,sizeof(val));
}

void efs_put_ticket_orphan_prefix(uint32_t anchor,uint8_t prefix[3])
{
    prefix[0]=(uint8_t)(anchor>>8);prefix[1]=(uint8_t)anchor;prefix[2]=EFS_KV_KIND_PUT_ORPHAN;
}

int efs_put_ticket_orphan_decode(const uint8_t *key,uint32_t kl,const uint8_t *val,
                                 uint32_t vl,struct efs_put_ticket *out,uint32_t *acked)
{
    if (!key || !val || !out) return EFS_ERR_INVAL;
    if (kl!=EFS_PUT_ORPHAN_KEY_LEN || key[2]!=EFS_KV_KIND_PUT_ORPHAN ||
        vl!=EFS_PUT_TICKET_VAL_LEN || rd32(val)!=1 || rd32(val+4)!=EFS_PUT_TICKET_REJECTED)
        return EFS_ERR_PROTO;
    struct efs_put_ticket t={0};
    memcpy(t.id.client_uuid,key+5,16);t.id.session_epoch=rd32(key+21);t.id.seq=rd64(key+25);
    t.ino=rd64(key+33);t.inode_gen=rd64(key+41);t.ci=rd32(key+49);
    t.object=rd64(val+8);memcpy(t.body_digest,val+16,EFS_HASH_SIZE);
    for (unsigned i=0;i<EFS_NUM_FRAGMENTS;i++) t.nodes[i]=rd32(val+48+4*i);
    memcpy(t.checksums,val+60,sizeof(t.checksums));
    t.delta_off=rd32(val+156);t.delta_len=rd32(val+160);t.coding_profile=rd32(val+164);
    t.fragment_len=rd32(val+168);t.member_mask=rd32(val+172);
    uint8_t want[EFS_PUT_ORPHAN_KEY_LEN];
    /* The key must be the one this ticket derives (anchor and lane shard). */
    if (orphan_key(&t,want)!=EFS_OK || memcmp(want,key,sizeof(want)))
        return EFS_ERR_PROTO;
    int rc=orphan_value_ok(&t,val,vl,acked);
    if (rc==EFS_OK) *out=t;
    return rc;
}

void efs_put_ticket_stream_prefix(uint32_t anchor,uint8_t prefix[3])
{
    prefix[0]=(uint8_t)(anchor>>8);prefix[1]=(uint8_t)anchor;prefix[2]=EFS_KV_KIND_PUT_STREAM;
}

/* The stream's ticket-key prefix [lane shard:2][PUT_TICKET][uuid][epoch]. */
static int stream_prefix(const struct efs_put_stream *s,uint8_t pre[23])
{
    unsigned nonzero=0;
    if (!s || !s->epoch || s->shard>EFS_KV_SHARD_MASK) return EFS_ERR_INVAL;
    for (unsigned i=0;i<EFS_OPID_UUID_LEN;i++) nonzero|=s->uuid[i];
    if (!nonzero) return EFS_ERR_INVAL;
    pre[0]=(uint8_t)(s->shard>>8);pre[1]=(uint8_t)s->shard;pre[2]=EFS_KV_KIND_PUT_TICKET;
    memcpy(pre+3,s->uuid,16);wr32(pre+19,s->epoch);
    return EFS_OK;
}

int efs_put_ticket_stream_decode(const uint8_t *key,uint32_t kl,const uint8_t *val,uint32_t vl,
                                 struct efs_put_stream *out)
{
    if (!key || !val || !out) return EFS_ERR_INVAL;
    if (kl!=EFS_PUT_STREAM_KEY_LEN || key[2]!=EFS_KV_KIND_PUT_STREAM || vl!=4 || rd32(val)!=1)
        return EFS_ERR_PROTO;
    struct efs_put_stream s;uint8_t pre[23],want[EFS_PUT_STREAM_KEY_LEN];
    memcpy(s.uuid,key+3,16);s.epoch=rd32(key+19);s.shard=((uint32_t)key[23]<<8)|key[24];
    if (stream_prefix(&s,pre)!=EFS_OK) return EFS_ERR_PROTO;
    stream_index_key(pre,want); /* the anchor must be the lane shard's */
    if (memcmp(want,key,sizeof(want))) return EFS_ERR_PROTO;
    *out=s;return EFS_OK;
}

int efs_put_ticket_stream_live(struct efs_kv *kv,const struct efs_put_stream *s)
{
    uint8_t pre[23],ik[EFS_PUT_STREAM_KEY_LEN],iv[4];uint32_t len=sizeof(iv);
    if (!kv) return EFS_ERR_INVAL;
    int rc=stream_prefix(s,pre);
    if (rc!=EFS_OK) return rc;
    stream_index_key(pre,ik);
    rc=efs_kv_get(kv,ik,sizeof(ik),iv,&len);
    if (rc==EFS_OK && (len!=4 || rd32(iv)!=1)) return EFS_ERR_PROTO;
    return rc;
}

/* The stream head as a full ticket, rebuilt from its row and validated
 * against the key it derives (NOT_FOUND: the stream is empty). */
struct head_row {
    uint8_t key[51],val[EFS_PUT_TICKET_VAL_LEN];
    int found,bad;
};
static int head_row_cb(void *user,const uint8_t *key,uint32_t kl,const uint8_t *val,uint32_t vl)
{
    struct head_row *h=user;
    if (kl!=51 || vl!=EFS_PUT_TICKET_VAL_LEN) { h->bad=1;return 1; }
    memcpy(h->key,key,51);memcpy(h->val,val,vl);h->found=1;
    return 1;
}
int efs_put_ticket_row_decode(const uint8_t *key,uint32_t kl,const uint8_t *val,uint32_t vl,
                              struct efs_put_ticket *out,uint32_t *state)
{
    if (!key || !val || !out || !state) return EFS_ERR_INVAL;
    if (kl!=EFS_PUT_TICKET_KEY_LEN || key[2]!=EFS_KV_KIND_PUT_TICKET ||
        vl!=EFS_PUT_TICKET_VAL_LEN || rd32(val)!=1 || !state_stored(rd32(val+4)))
        return EFS_ERR_PROTO;
    struct efs_put_ticket t={0};
    memcpy(t.id.client_uuid,key+3,16);t.id.session_epoch=rd32(key+19);
    t.id.seq=rd64(key+23);t.ino=rd64(key+31);t.inode_gen=rd64(key+39);
    t.ci=rd32(key+47);t.object=rd64(val+8);memcpy(t.body_digest,val+16,EFS_HASH_SIZE);
    for (unsigned i=0;i<EFS_NUM_FRAGMENTS;i++) t.nodes[i]=rd32(val+48+4*i);
    memcpy(t.checksums,val+60,sizeof(t.checksums));
    t.delta_off=rd32(val+156);t.delta_len=rd32(val+160);t.coding_profile=rd32(val+164);
    t.fragment_len=rd32(val+168);t.member_mask=rd32(val+172);
    uint8_t want[EFS_PUT_TICKET_KEY_LEN];
    if (ticket_key(&t,want)!=EFS_OK || memcmp(want,key,sizeof(want))) return EFS_ERR_PROTO;
    *out=t;*state=rd32(val+4);
    return EFS_OK;
}

static int stream_head_ticket(struct efs_kv *kv,const uint8_t pre[23],struct efs_put_ticket *t,
                              uint32_t *state)
{
    struct head_row h={0};
    int rc=efs_kv_scan_prefix(kv,pre,23,head_row_cb,&h);
    if (rc!=EFS_OK && rc!=1) return rc;
    if (h.bad) return EFS_ERR_PROTO;
    if (!h.found) return EFS_ERR_NOT_FOUND;
    memset(t,0,sizeof(*t));
    memcpy(t->id.client_uuid,h.key+3,16);t->id.session_epoch=rd32(h.key+19);
    t->id.seq=rd64(h.key+23);t->ino=rd64(h.key+31);t->inode_gen=rd64(h.key+39);
    t->ci=rd32(h.key+47);t->object=rd64(h.val+8);memcpy(t->body_digest,h.val+16,EFS_HASH_SIZE);
    for (unsigned i=0;i<EFS_NUM_FRAGMENTS;i++) t->nodes[i]=rd32(h.val+48+4*i);
    memcpy(t->checksums,h.val+60,sizeof(t->checksums));
    t->delta_off=rd32(h.val+156);t->delta_len=rd32(h.val+160);t->coding_profile=rd32(h.val+164);
    t->fragment_len=rd32(h.val+168);t->member_mask=rd32(h.val+172);
    uint8_t want[51];
    if (ticket_key(t,want)!=EFS_OK || memcmp(want,h.key,51)) return EFS_ERR_PROTO;
    rc=efs_put_ticket_get(kv,t,state);
    return rc==EFS_ERR_NOT_FOUND || rc==EFS_ERR_STALE?EFS_ERR_PROTO:rc;
}

int efs_put_ticket_drain(struct efs_kv *kv,const struct efs_put_stream *s,uint32_t max,
                         uint32_t *moved)
{
    uint8_t pre[23],key[51];
    uint32_t n=0,state;
    struct efs_put_ticket t;
    if (moved) *moved=0;
    if (!kv || !max || max>EFS_PUT_TICKET_DRAIN_MAX) return EFS_ERR_INVAL;
    int rc=stream_prefix(s,pre);
    /* Behind the floor: the owner's epoch can no longer change this stream. */
    if (rc==EFS_OK) rc=efs_session_local_revoked(kv,s->shard,s->uuid,s->epoch);
    if (rc!=EFS_OK) return rc;
    while (n<max) {
        rc=stream_head_ticket(kv,pre,&t,&state);
        if (rc==EFS_ERR_NOT_FOUND) { rc=EFS_OK;break; }
        if (rc==EFS_OK && state==EFS_PUT_TICKET_ADMITTED) {
            rc=stage_pending(kv,&t);
            state=EFS_PUT_TICKET_REJECTED; /* abandoned: never published */
        }
        if (rc==EFS_OK) rc=ticket_key(&t,key);
        if (rc==EFS_OK) rc=retire_head(kv,&t,key,state);
        if (rc!=EFS_OK) break;
        n++;
    }
    if (moved) *moved=n;
    return n && rc==EFS_ERR_BUSY?EFS_OK:rc;
}

int efs_put_ticket_settle_decode(const uint8_t *cmd, uint32_t clen,
                              struct efs_put_ticket *tickets, uint32_t *count)
{
    if (!cmd || clen < 3 || cmd[0] != EFS_MD_CMD_PUT_TICKET_SETTLE) return EFS_ERR_INVAL;
    /* cmd[1] is the high byte of the count, always 0; 1 asks to reject one ticket and retire nothing (K225). */
    uint32_t n = cmd[2];
    if (cmd[1] > 1 || (cmd[1] && n != 1) || !n || n > EFS_PUT_TICKET_SETTLE_MAX || clen != 3u + n * EFS_PUT_TICKET_WIRE_LEN)
        return EFS_ERR_INVAL;
    if (!tickets || !count) return EFS_ERR_INVAL;
    struct efs_put_ticket decoded[EFS_PUT_TICKET_SETTLE_MAX];
    for (uint32_t i = 0; i < n; i++) {
        int rc = efs_put_ticket_decode(cmd + 3 + i * EFS_PUT_TICKET_WIRE_LEN,
                                       EFS_PUT_TICKET_WIRE_LEN, &decoded[i]);
        if (rc != EFS_OK) return rc;
        if (i && (efs_kv_lane_shard(decoded[i].ino, decoded[i].ci % EFS_META_LANES) !=
                      efs_kv_lane_shard(decoded[0].ino, decoded[0].ci % EFS_META_LANES) ||
                  decoded[i].id.session_epoch != decoded[0].id.session_epoch ||
                  memcmp(decoded[i].id.client_uuid, decoded[0].id.client_uuid, 16) ||
                  decoded[i].id.seq <= decoded[i - 1].id.seq))
            return EFS_ERR_INVAL;
    }
    memcpy(tickets, decoded, n * sizeof(*tickets));
    *count = n;
    return EFS_OK;
}

int efs_put_ticket_settle_reject_only(const uint8_t *cmd)
{
    return cmd[1] == 1;
}

int efs_put_ticket_batch_decode(const uint8_t *cmd, uint32_t clen,
                                    struct efs_put_ticket *tickets, uint32_t *count)
{
    if (!cmd || clen < 3 || (cmd[0] != EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH &&
                             cmd[0] != EFS_MD_CMD_PUT_TICKET_SETTLE_BATCH))
        return EFS_ERR_INVAL;
    uint32_t n = ((uint32_t)cmd[1] << 8) | cmd[2];
    if (n < 2 || n > EFS_PUT_TICKET_BATCH_MAX || clen != 3u + n * EFS_PUT_TICKET_WIRE_LEN)
        return EFS_ERR_INVAL;
    if (!tickets || !count) return EFS_ERR_INVAL;
    struct efs_put_ticket decoded[EFS_PUT_TICKET_BATCH_MAX];
    for (uint32_t i = 0; i < n; i++) {
        int rc = efs_put_ticket_decode(cmd + 3 + i * EFS_PUT_TICKET_WIRE_LEN,
                                       EFS_PUT_TICKET_WIRE_LEN, &decoded[i]);
        if (rc != EFS_OK) return rc;
        if (decoded[i].id.session_epoch != decoded[0].id.session_epoch ||
            memcmp(decoded[i].id.client_uuid, decoded[0].id.client_uuid, 16))
            return EFS_ERR_INVAL;
        for (uint32_t j = 0; j < i; j++)
            if (decoded[j].id.seq == decoded[i].id.seq) return EFS_ERR_INVAL;
        if (i && cmd[0] == EFS_MD_CMD_PUT_TICKET_SETTLE_BATCH) {
            uint32_t a = efs_kv_lane_shard(decoded[i - 1].ino, decoded[i - 1].ci % EFS_META_LANES);
            uint32_t b = efs_kv_lane_shard(decoded[i].ino, decoded[i].ci % EFS_META_LANES);
            if (b < a || (b == a && decoded[i].id.seq <= decoded[i - 1].id.seq))
                return EFS_ERR_INVAL;
        }
    }
    memcpy(tickets, decoded, n * sizeof(*tickets));
    *count = n;
    return EFS_OK;
}
