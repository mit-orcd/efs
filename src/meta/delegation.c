#include "efs/delegation.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include <string.h>

#define ROW_LEN 86u
#define EVENT_LEN 39u

static int same_mount(const struct efs_opid *a, const struct efs_opid *b)
{
    return a->session_epoch && a->session_epoch == b->session_epoch &&
           !memcmp(a->client_uuid, b->client_uuid, EFS_OPID_UUID_LEN);
}

static void pack_id(uint8_t *p, const struct efs_opid *id)
{
    memcpy(p, id->client_uuid, 16);
    efs_store_be32(p + 16, id->session_epoch);
    efs_store_be64(p + 20, id->seq);
}

static void unpack_id(const uint8_t *p, struct efs_opid *id)
{
    memcpy(id->client_uuid, p, 16);
    id->session_epoch = efs_load_be32(p + 16);
    id->seq = efs_load_be64(p + 20);
}

static int row_key(efs_ino_t ino, uint64_t gen, uint8_t *key, uint32_t *len)
{
    int rc = efs_kv_key_lease_prefix(efs_kv_inode_shard(ino), ino, gen, key, len);
    if (rc == EFS_OK)
        key[2] = EFS_KV_KIND_DELEGATION;
    return rc;
}

static int callback(const struct efs_delegation *s)
{
    return s->phase == EFS_DELEG_OFFER || s->phase == EFS_DELEG_RECALL ||
           s->phase == EFS_DELEG_PAUSING;
}

static void event_key(efs_ino_t ino, uint64_t gen, const struct efs_opid *owner, uint8_t *key)
{
    uint32_t shard = efs_kv_anchor_shard(efs_kv_inode_shard(ino));
    key[0] = (uint8_t)(shard >> 8);
    key[1] = (uint8_t)shard;
    key[2] = EFS_KV_KIND_DELEGATION_EVENT;
    memcpy(key + 3, owner->client_uuid, 16);
    efs_store_be32(key + 19, owner->session_epoch);
    efs_store_be64(key + 23, ino);
    efs_store_be64(key + 31, gen);
}

static void pack(const struct efs_delegation *s, uint8_t *v)
{
    v[0] = 1;
    v[1] = (uint8_t)s->phase;
    efs_store_be64(v + 2, s->revision);
    efs_store_be64(v + 10, s->grant);
    efs_store_be64(v + 18, s->published);
    efs_store_be32(v + 26, (uint32_t)s->error);
    pack_id(v + 30, &s->owner);
    pack_id(v + 58, &s->barrier);
}

int efs_delegation_get(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                       struct efs_delegation *s)
{
    uint8_t key[EFS_KV_KEY_MAX], v[ROW_LEN];
    uint32_t len, n = sizeof(v);
    if (!kv || !ino || !gen || !s)
        return EFS_ERR_INVAL;
    memset(s, 0, sizeof(*s));
    int rc = row_key(ino, gen, key, &len);
    if (rc == EFS_OK)
        rc = efs_kv_get(kv, key, len, v, &n);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    if (rc != EFS_OK)
        return rc;
    if (n != sizeof(v) || v[0] != 1 || v[1] > EFS_DELEG_PAUSED)
        return EFS_ERR_PROTO;
    s->phase = v[1];
    s->revision = efs_load_be64(v + 2);
    s->grant = efs_load_be64(v + 10);
    s->published = efs_load_be64(v + 18);
    s->error = (int32_t)efs_load_be32(v + 26);
    unpack_id(v + 30, &s->owner);
    unpack_id(v + 58, &s->barrier);
    if (!s->revision || s->grant > s->revision ||
        ((s->phase == EFS_DELEG_PAUSING || s->phase == EFS_DELEG_PAUSED) != !!s->barrier.seq) ||
        (!!s->owner.session_epoch != !!s->grant) ||
        (s->phase != EFS_DELEG_SHARED && s->phase != EFS_DELEG_PAUSED && !s->grant) ||
        (s->phase == EFS_DELEG_SHARED && s->grant))
        return EFS_ERR_PROTO;
    return EFS_OK;
}

/* File group apply only. A stale cache grant is a permanent refusal.
 * STALE would invite the range-conflict path to replay the old bytes. */
int efs_delegation_publish(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                           const struct efs_opid *sender, uint64_t grant)
{
    struct efs_delegation state;
    int rc = efs_delegation_get(kv, ino, gen, &state);
    if (rc != EFS_OK)
        return rc;
    if (!grant) {
        if (state.phase == EFS_DELEG_SHARED || state.phase == EFS_DELEG_OFFER ||
            (state.phase == EFS_DELEG_PAUSED && !state.grant))
            return EFS_OK;
    } else if (sender && grant == state.grant && same_mount(sender, &state.owner) &&
               (state.phase == EFS_DELEG_EXCLUSIVE || state.phase == EFS_DELEG_RECALL ||
                state.phase == EFS_DELEG_PAUSING))
        return EFS_OK;
    return EFS_ERR_DELEGATION;
}

static int put(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
               const struct efs_delegation *old, const struct efs_delegation *s)
{
    uint8_t key[EFS_KV_KEY_MAX], prior[EVENT_LEN], next[EVENT_LEN], v[ROW_LEN];
    uint32_t len, n = 0;
    struct efs_kv_item items[3];
    int rc = row_key(ino, gen, key, &len);
    if (rc != EFS_OK)
        return rc;
    pack(s, v);
    items[n++] = (struct efs_kv_item){EFS_KV_PUT, key, len, v, sizeof(v)};
    if (callback(old) && (!callback(s) || !same_mount(&old->owner, &s->owner))) {
        event_key(ino, gen, &old->owner, prior);
        items[n++] = (struct efs_kv_item){EFS_KV_DEL, prior, EVENT_LEN, NULL, 0};
    }
    if (callback(s)) {
        event_key(ino, gen, &s->owner, next);
        items[n++] = (struct efs_kv_item){EFS_KV_PUT, next, EVENT_LEN, v, sizeof(v)};
    }
    return efs_kv_batch(kv, items, n);
}

int efs_delegation_offer(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, const struct efs_opid *holder,
                         struct efs_delegation_offer *storage, struct efs_kv_item *items, uint32_t *n)
{
    struct efs_delegation state;
    int rc = efs_delegation_get(kv, ino, gen, &state);
    if (rc != EFS_OK || state.phase != EFS_DELEG_SHARED)
        return rc;
    if (state.revision == UINT64_MAX)
        return EFS_ERR_OVERFLOW;
    uint32_t len;
    rc = row_key(ino, gen, storage->file, &len);
    if (rc != EFS_OK)
        return rc;
    state.grant = ++state.revision;
    state.phase = EFS_DELEG_OFFER;
    state.owner = *holder;
    pack(&state, storage->value);
    event_key(ino, gen, holder, storage->event);
    items[(*n)++] = (struct efs_kv_item){EFS_KV_PUT, storage->file, len, storage->value, ROW_LEN};
    items[(*n)++] = (struct efs_kv_item){EFS_KV_PUT, storage->event, EVENT_LEN, storage->value, ROW_LEN};
    return EFS_OK;
}

static void shared(struct efs_delegation *s)
{
    uint64_t rev = s->revision;
    memset(s, 0, sizeof(*s));
    s->revision = rev;
}

int efs_delegation_apply(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                         const struct efs_opid *id, enum efs_delegation_action op,
                         uint64_t expected, uint64_t detail)
{
    struct efs_delegation old;
    int foreign = 0;
    if (!id || !id->session_epoch || !id->seq)
        return EFS_ERR_INVAL;
    int rc = efs_delegation_get(kv, ino, gen, &old);
    if (rc != EFS_OK)
        return rc;
    if (expected != old.revision)
        return EFS_ERR_STALE;
    if (expected == UINT64_MAX)
        return EFS_ERR_OVERFLOW;
    rc = efs_session_accept(kv, efs_kv_inode_shard(ino), id->client_uuid, id->session_epoch);
    if (rc != EFS_OK)
        return rc;
    struct efs_delegation s = old;
    int self = same_mount(&s.owner, id);
    switch (op) {
    case EFS_DELEG_ACCESS:
    case EFS_DELEG_GRANT_ACK:
        rc = efs_lease_membership(kv, ino, gen, id, &foreign);
        if (rc != EFS_OK)
            return rc;
        if (op == EFS_DELEG_GRANT_ACK) {
            if (!self || s.phase != EFS_DELEG_OFFER)
                return EFS_ERR_STALE;
            if (foreign)
                shared(&s);
            else {
                rc = efs_meta_pub_pinned(kv, ino, gen);
                if (rc != 0)
                    return rc;
                s.phase = EFS_DELEG_EXCLUSIVE;
            }
        } else if (s.phase == EFS_DELEG_SHARED && !foreign) {
            s.owner = *id;
            s.grant = expected + 1;
            s.phase = EFS_DELEG_OFFER;
        } else if (s.phase == EFS_DELEG_OFFER && (!self || foreign))
            shared(&s);
        else if (s.phase == EFS_DELEG_EXCLUSIVE && !self)
            s.phase = EFS_DELEG_RECALL;
        else
            return EFS_OK;
        break;
    case EFS_DELEG_SURRENDER:
        if (!self || (s.phase != EFS_DELEG_RECALL && s.phase != EFS_DELEG_PAUSING &&
                      s.phase != EFS_DELEG_EXCLUSIVE && s.phase != EFS_DELEG_OFFER))
            return EFS_ERR_STALE;
        rc = efs_meta_pub_pinned(kv, ino, gen);
        if (rc != 0)
            return rc;
        if (s.phase == EFS_DELEG_PAUSING) {
            s.phase = EFS_DELEG_PAUSED;
            s.error = 0;
        } else
            shared(&s);
        break;
    case EFS_DELEG_BARRIER_BEGIN: {
        struct efs_meta_row row;
        rc = efs_meta_apply_get_inode(kv, ino, &row);
        if (rc != EFS_OK)
            return rc;
        if (row.generation != gen)
            return EFS_ERR_STALE;
        if (s.barrier.seq)
            return same_mount(&s.barrier, id) && s.barrier.seq == id->seq ? EFS_OK : EFS_ERR_BUSY;
        if (s.phase == EFS_DELEG_RECALL)
            return EFS_ERR_BUSY;
        /* Repeated path stats may overtake the previous regrant ACK. Keep
         * the offered holder so END can reoffer it after this operation. */
        if (s.phase == EFS_DELEG_OFFER) {
            rc = efs_lease_membership(kv, ino, gen, &s.owner, &foreign);
            if (rc == EFS_ERR_STALE || rc == EFS_ERR_NOT_FOUND || (rc == EFS_OK && foreign))
                shared(&s);
            else if (rc != EFS_OK)
                return rc;
        }
        s.phase = s.phase == EFS_DELEG_EXCLUSIVE ? EFS_DELEG_PAUSING : EFS_DELEG_PAUSED;
        s.barrier = *id;
        break;
    }
    case EFS_DELEG_BARRIER_CANCEL:
        /* BEGIN at this revision may still be in flight. Only advance
         * the compare revision; never clear a different request's barrier. */
        if (!s.barrier.seq)
            break;
        if (!same_mount(&s.barrier, id) || s.barrier.seq != id->seq)
            return EFS_OK; /* the competing barrier already excludes BEGIN */
        /* fall through */
    case EFS_DELEG_BARRIER_END:
        if (!same_mount(&s.barrier, id) || s.barrier.seq != id->seq)
            return EFS_ERR_STALE;
        memset(&s.barrier, 0, sizeof(s.barrier));
        if (s.phase == EFS_DELEG_PAUSING)
            s.phase = EFS_DELEG_RECALL; /* cancellation still drains the issued recall */
        else if (s.owner.session_epoch) {
            s.phase = EFS_DELEG_OFFER;
            s.grant = expected + 1;
        } else
            shared(&s);
        break;
    case EFS_DELEG_RECOVER_OWNER:
    case EFS_DELEG_RECOVER_BARRIER: {
        /* Submit proves the immutable operator receipt on the session group.
         * The durable file revision binds that proof to this exact victim.
         * Replay independently requires the local fence and resolved pins. */
        const struct efs_opid *victim = op == EFS_DELEG_RECOVER_OWNER ? &s.owner : &s.barrier;
        if (!victim->session_epoch)
            return EFS_ERR_STALE;
        rc = efs_session_cleanup_floor(kv, efs_kv_inode_shard(ino), victim->client_uuid,
                                       victim->session_epoch);
        if (rc != EFS_OK)
            return rc;
        rc = efs_meta_pub_pinned(kv, ino, gen);
        if (rc != EFS_OK)
            return rc;
        if (op == EFS_DELEG_RECOVER_OWNER && s.barrier.seq) {
            memset(&s.owner, 0, sizeof(s.owner));
            s.grant = 0;
            s.phase = EFS_DELEG_PAUSED;
        } else if (op == EFS_DELEG_RECOVER_BARRIER && s.owner.session_epoch) {
            memset(&s.barrier, 0, sizeof(s.barrier));
            if (s.phase == EFS_DELEG_PAUSING)
                s.phase = EFS_DELEG_RECALL;
            else {
                s.grant = expected + 1;
                s.phase = EFS_DELEG_OFFER;
            }
        } else
            shared(&s);
        break;
    }
    case EFS_DELEG_FLUSH_FAILED:
    case EFS_DELEG_PROGRESS:
        if (!self || (s.phase != EFS_DELEG_RECALL && s.phase != EFS_DELEG_PAUSING))
            return EFS_ERR_STALE;
        if (op == EFS_DELEG_PROGRESS) {
            if (detail <= s.published)
                return EFS_OK;
            s.published = detail;
        } else {
            if (!detail || detail > INT32_MAX)
                return EFS_ERR_INVAL;
            if (s.error == -(int)detail)
                return EFS_OK;
            s.error = -(int)detail;
        }
        break;
    default:
        return EFS_ERR_INVAL;
    }
    if (s.phase != old.phase) {
        s.published = 0;
        s.error = 0;
    }
    s.revision++;
    return put(kv, ino, gen, &old, &s);
}

struct next_event {
    efs_ino_t after, ino;
    uint64_t after_gen, gen;
};

static int next_event_cb(void *ctx, const uint8_t *key, uint32_t len,
                         const uint8_t *value, uint32_t size)
{
    struct next_event *r = ctx;
    if (len != EVENT_LEN || size != ROW_LEN || value[0] != 1)
        return EFS_ERR_PROTO;
    efs_ino_t ino = efs_load_be64(key + 23);
    uint64_t gen = efs_load_be64(key + 31);
    if (ino == r->after && gen == r->after_gen)
        return 0;
    r->ino = ino;
    r->gen = gen;
    return 1;
}

int efs_delegation_next(struct efs_kv *kv, uint32_t anchor, const struct efs_opid *id,
                        efs_ino_t *ino, uint64_t *gen)
{
    uint8_t key[EVENT_LEN];
    if (!kv || (anchor != 1 && anchor != 2) || !id || !id->session_epoch || !ino || !gen)
        return EFS_ERR_INVAL;
    event_key(*ino, *gen, id, key);
    key[1] = (uint8_t)anchor;
    struct next_event r = {.after=*ino, .after_gen=*gen};
    int rc = efs_kv_scan_from(kv, key, 23, key, sizeof(key), next_event_cb, &r);
    if (rc != 0 && rc != 1)
        return rc;
    *ino = r.ino;
    *gen = r.gen;
    return EFS_OK;
}
