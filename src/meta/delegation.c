#include "efs/delegation.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include <string.h>

#define ROW_LEN 106u
#define ROW_VERSION 3u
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
    v[0] = ROW_VERSION;
    v[1] = (uint8_t)s->phase | (s->reclaimed ? 32u : 0u) | (s->mirror_pending ? 128u : 0u) | (s->has_quota_attrs ? 64u : 0u);
    efs_store_be64(v + 2, s->revision);
    efs_store_be64(v + 10, s->grant);
    efs_store_be64(v + 18, s->published);
    efs_store_be32(v + 26, (uint32_t)s->error);
    pack_id(v + 30, &s->owner);
    pack_id(v + 58, &s->barrier);
    efs_store_be64(v + 86, s->quota_size);
    efs_store_be64(v + 94, s->quota_mtime);
    efs_store_be32(v + 102, s->quota_nsec);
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
    if (n != sizeof(v) || v[0] != ROW_VERSION || (v[1] & 31u) > EFS_DELEG_PAUSED)
        return EFS_ERR_PROTO;
    s->phase = v[1] & 31u;
    s->reclaimed = !!(v[1] & 32u);
    s->has_quota_attrs = !!(v[1] & 64u);
    s->quota_size = efs_load_be64(v + 86);
    s->quota_mtime = efs_load_be64(v + 94);
    s->quota_nsec = efs_load_be32(v + 102);
    s->mirror_pending = v[1] >> 7;
    s->revision = efs_load_be64(v + 2);
    s->grant = efs_load_be64(v + 10);
    s->published = efs_load_be64(v + 18);
    s->error = (int32_t)efs_load_be32(v + 26);
    unpack_id(v + 30, &s->owner);
    unpack_id(v + 58, &s->barrier);
    if ((s->reclaimed && (s->phase != EFS_DELEG_RECALL || s->barrier.seq)) ||
        (s->has_quota_attrs && (s->error != EFS_ERR_QUOTA || s->quota_nsec >= 1000000000u ||
                                  (s->phase != EFS_DELEG_RECALL && s->phase != EFS_DELEG_PAUSING))) ||
        !s->revision || s->grant > s->revision ||
        ((s->phase == EFS_DELEG_PAUSING || s->phase == EFS_DELEG_PAUSED) != !!s->barrier.seq) ||
        (!!s->owner.session_epoch != !!s->grant) ||
        (s->phase != EFS_DELEG_SHARED && s->phase != EFS_DELEG_PAUSED && !s->grant) ||
        (s->phase == EFS_DELEG_SHARED && s->grant))
        return EFS_ERR_PROTO;
    return EFS_OK;
}

/* Supply the exact PAUSED FileID image for a cross-group mtime transaction.
 * END/CANCEL cannot change this row under a prepared transaction. A late
 * PREPARE after END in turn fails its original byte-for-byte comparison. */
int efs_delegation_metadata(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                            const struct efs_opid *id, uint64_t seq,
                            struct efs_meta_mtime_image *guard)
{
    struct efs_delegation s;
    int rc = efs_delegation_get(kv, ino, gen, &s);
    if (rc != EFS_OK)
        return rc;
    if (!seq || !id || s.phase != EFS_DELEG_PAUSED || s.mirror_pending ||
        s.barrier.seq != seq || !same_mount(&s.barrier, id))
        return EFS_ERR_STALE;
    if (guard) {
        rc = row_key(ino, gen, guard->key, &guard->klen);
        if (rc != EFS_OK)
            return rc;
        guard->reduce = 0;
        guard->expected_len = guard->new_len = ROW_LEN;
        pack(&s, guard->expected);
        memcpy(guard->value, guard->expected, ROW_LEN);
    }
    return EFS_OK;
}

/* K236 (review A2): a client's chmod, chown or utimens that carries no barrier is taken only while no mount holds,
 * is offered or is giving back cache rights and no mirror is owed, as a truncate (meta_apply/append.c). Otherwise its
 * apply would order before a holder's unpublished writes: STALE. */
int efs_delegation_unbarred(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    struct efs_delegation s;
    int rc = efs_delegation_get(kv, ino, gen, &s);
    if (rc != EFS_OK)
        return rc;
    return s.phase == EFS_DELEG_SHARED && !s.mirror_pending ? EFS_OK : EFS_ERR_STALE;
}

/* The same publication right has the same bytes on either group. An
 * exclusive owner drains its old grant throughout RECALL and PAUSING.
 * An OFFER grants nothing until its receiver has acknowledged it. */
static void rights(const struct efs_delegation *s, uint8_t out[29])
{
    memset(out, 0, 29);
    if (s->phase == EFS_DELEG_EXCLUSIVE || s->phase == EFS_DELEG_RECALL ||
        s->phase == EFS_DELEG_PAUSING) {
        efs_store_be64(out, s->grant);
        memcpy(out + 8, s->owner.client_uuid, 16);
        efs_store_be32(out + 24, s->owner.session_epoch);
    } else
        out[28] = 1;
}

static int permits(const uint8_t right[29], const struct efs_opid *id, uint64_t grant)
{
    if (!grant)
        return right[28] ? EFS_OK : EFS_ERR_DELEGATION;
    return grant == efs_load_be64(right) && id && id->session_epoch == efs_load_be32(right + 24) &&
           !memcmp(id->client_uuid, right + 8, 16) ? EFS_OK : EFS_ERR_DELEGATION;
}

int efs_delegation_publish(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                           const struct efs_opid *sender, uint64_t grant)
{
    struct efs_delegation state;
    int rc = efs_delegation_get(kv, ino, gen, &state);
    if (rc != EFS_OK)
        return rc;
    if (state.mirror_pending)
        return EFS_ERR_BUSY;
    uint8_t right[29];
    rights(&state, right);
    return permits(right, sender, grant);
}

static void mirror_key(efs_ino_t ino, uint64_t gen, uint8_t key[19])
{
    uint32_t local = efs_kv_anchor_shard(efs_kv_inode_shard(ino));
    key[0] = 0;
    key[1] = local == 1 ? 2 : 1;
    key[2] = EFS_KV_KIND_DELEGATION_MIRROR;
    efs_store_be64(key + 3, ino);
    efs_store_be64(key + 11, gen);
}

/* encodes revision followed by the right; no mirror yet means shared. */
static int mirror_get(struct efs_kv *kv, const uint8_t key[19], uint8_t value[37])
{
    uint32_t n = 37;
    int rc = efs_kv_get(kv, key, 19, value, &n);
    if (rc == EFS_ERR_NOT_FOUND) {
        memset(value, 0, 37);
        value[36] = 1;
        return EFS_OK;
    }
    if (rc != EFS_OK)
        return rc;
    return n == 37 && efs_load_be64(value) && value[36] <= 1 &&
        (!!efs_load_be64(value + 8) == !value[36]) ? EFS_OK : EFS_ERR_PROTO;
}

int efs_delegation_publish_group(struct efs_kv *kv, uint8_t group, efs_ino_t ino, uint64_t gen,
                                 const struct efs_opid *id, uint64_t grant)
{
    if (group == efs_raft_shard_group(efs_kv_inode_shard(ino)))
        return efs_delegation_publish(kv, ino, gen, id, grant);
    uint8_t key[19], value[37];
    mirror_key(ino, gen, key);
    if (group != efs_raft_shard_group(key[1]))
        return EFS_ERR_INVAL;
    int rc = mirror_get(kv, key, value);
    return rc == EFS_OK ? permits(value + 8, id, grant) : rc;
}

void efs_delegation_mirror_command(efs_ino_t ino, uint64_t gen, const struct efs_delegation *s,
                                   uint8_t cmd[EFS_MD_DELEG_MIRROR_LEN])
{
    cmd[0] = EFS_MD_CMD_SESSION;
    cmd[1] = EFS_MD_SESS_DELEG_MIRROR;
    efs_store_be64(cmd + 2, ino);
    efs_store_be64(cmd + 10, gen);
    efs_store_be64(cmd + 18, s->revision);
    rights(s, cmd + 26);
}

int efs_delegation_mirror_valid(uint8_t group, const uint8_t *cmd, uint32_t len)
{
    if (len != EFS_MD_DELEG_MIRROR_LEN ||
        (cmd[0] != EFS_MD_CMD_SESSION && cmd[0] != EFS_MD_REQ_DELEG_PROOF) ||
        !efs_load_be64(cmd + 2) || !efs_load_be64(cmd + 10) ||
        !efs_load_be64(cmd + 18) || cmd[54] > 1 || (!!efs_load_be64(cmd + 26) == !!cmd[54]) ||
        (!!efs_load_be32(cmd + 50) == !!cmd[54]))
        return 0;
    uint8_t home = efs_raft_shard_group(efs_kv_inode_shard(efs_load_be64(cmd + 2)));
    return cmd[1] == EFS_MD_SESS_DELEG_MIRROR ? group == (home ^ 2u) :
           cmd[1] == EFS_MD_SESS_DELEG_SYNC && group == home;
}

int efs_delegation_mirror_proof(struct efs_kv *kv, const uint8_t *cmd)
{
    efs_ino_t ino = efs_load_be64(cmd + 2);
    uint64_t gen = efs_load_be64(cmd + 10);
    if (cmd[1] == EFS_MD_SESS_DELEG_SYNC) {
        uint8_t key[19], value[37];
        mirror_key(ino, gen, key);
        int rc = mirror_get(kv, key, value);
        return rc != EFS_OK ? rc : memcmp(value, cmd + 18, 37) ? EFS_ERR_STALE : EFS_OK;
    }
    struct efs_delegation s;
    int rc = efs_delegation_get(kv, ino, gen, &s);
    if (rc != EFS_OK)
        return rc;
    uint8_t expected[EFS_MD_DELEG_MIRROR_LEN];
    efs_delegation_mirror_command(ino, gen, &s, expected);
    return memcmp(expected + 18, cmd + 18, 37) ? EFS_ERR_STALE : EFS_OK;
}

/* K236 W2: rows and events written by this process. A parked NEXT looks again when it moved. */
static uint64_t changes;

uint64_t efs_delegation_changes(void)
{
    return __atomic_load_n(&changes, __ATOMIC_ACQUIRE);
}

static int put(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
               const struct efs_delegation *old, const struct efs_delegation *s)
{
    __atomic_add_fetch(&changes, 1, __ATOMIC_RELEASE);
    uint8_t key[EFS_KV_KEY_MAX], prior[EVENT_LEN], next[EVENT_LEN], v[ROW_LEN];
    uint32_t len, n = 0;
    struct efs_kv_item items[3];
    int rc = row_key(ino, gen, key, &len);
    if (rc != EFS_OK)
        return rc;
    rc = efs_txn_key_exclusive(kv, key, len);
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

int efs_delegation_mirror_apply(struct efs_kv *kv, const uint8_t *cmd)
{
    efs_ino_t ino = efs_load_be64(cmd + 2);
    uint64_t gen = efs_load_be64(cmd + 10), rev = efs_load_be64(cmd + 18);
    if (cmd[1] == EFS_MD_SESS_DELEG_MIRROR) {
        uint8_t key[19], previous[37];
        mirror_key(ino, gen, key);
        int rc = mirror_get(kv, key, previous);
        if (rc != EFS_OK)
            return rc;
        if (rev <= efs_load_be64(previous))
            return !memcmp(previous, cmd + 18, 37) ? EFS_OK : EFS_ERR_STALE;
        return efs_kv_put(kv, key, sizeof(key), cmd + 18, 37);
    }
    struct efs_delegation s;
    int rc = efs_delegation_get(kv, ino, gen, &s);
    if (rc != EFS_OK)
        return rc;
    uint8_t right[29];
    rights(&s, right);
    if (s.revision != rev || memcmp(right, cmd + 26, 29))
        return EFS_ERR_STALE;
    if (!s.mirror_pending)
        return EFS_OK;
    struct efs_delegation old = s;
    s.mirror_pending = 0;
    return put(kv, ino, gen, &old, &s);
}

/* Both transitions keep the existing publication rights. The exact owner
 * must drain and acknowledge a later rights change through the normal path. */
static int append_event(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, struct efs_delegation *state,
                        struct efs_delegation_event_items *storage, struct efs_kv_item *items, uint32_t *n)
{
    uint32_t len;
    if (state->revision == UINT64_MAX)
        return EFS_ERR_OVERFLOW;
    int rc = row_key(ino, gen, storage->file, &len);
    if (rc == EFS_OK)
        rc = efs_txn_key_exclusive(kv, storage->file, len);
    if (rc != EFS_OK)
        return rc;
    state->revision++;
    __atomic_add_fetch(&changes, 1, __ATOMIC_RELEASE);
    pack(state, storage->value);
    event_key(ino, gen, &state->owner, storage->event);
    items[(*n)++] = (struct efs_kv_item){EFS_KV_PUT, storage->file, len, storage->value, ROW_LEN};
    items[(*n)++] = (struct efs_kv_item){EFS_KV_PUT, storage->event, EVENT_LEN, storage->value, ROW_LEN};
    return EFS_OK;
}

int efs_delegation_offer(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, const struct efs_opid *holder,
                         struct efs_delegation_event_items *storage, struct efs_kv_item *items, uint32_t *n)
{
    struct efs_delegation state;
    int rc = efs_delegation_get(kv, ino, gen, &state);
    if (rc != EFS_OK || state.phase != EFS_DELEG_SHARED)
        return rc;
    /* Preserve a pending mirror; this offer still needs its receiver ACK. */
    state.grant = state.revision + 1;
    state.phase = EFS_DELEG_OFFER;
    state.owner = *holder;
    return append_event(kv, ino, gen, &state, storage, items, n);
}

/* D83: the creating mount's first open of a file nobody else holds starts EXCLUSIVE, in the batch of that open's lease
 * edge. Only for a file that never had a row. No event row: the owner has nothing to drain or answer. The rights
 * changed from shared, so the mirror is pending as after a GRANT_ACK. */
int efs_delegation_created(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, const struct efs_opid *holder,
                           struct efs_delegation_event_items *storage, struct efs_kv_item *items, uint32_t *n)
{
    struct efs_delegation state;
    uint32_t len;
    int rc = efs_delegation_get(kv, ino, gen, &state);
    if (rc != EFS_OK || state.revision)
        return rc;
    rc = row_key(ino, gen, storage->file, &len);
    if (rc == EFS_OK)
        rc = efs_txn_key_exclusive(kv, storage->file, len);
    if (rc != EFS_OK)
        return rc;
    state.phase = EFS_DELEG_EXCLUSIVE;
    state.owner = *holder;
    state.grant = state.revision = 1;
    state.mirror_pending = 1;
    __atomic_add_fetch(&changes, 1, __ATOMIC_RELEASE);
    pack(&state, storage->value);
    items[(*n)++] = (struct efs_kv_item){EFS_KV_PUT, storage->file, len, storage->value, ROW_LEN};
    return EFS_OK;
}

static void shared(struct efs_delegation *s);

/* K236 spike: the closing mount's last lease edge of the file gives its cache rights back in the same batch, in
 * place of a SURRENDER command of its own. Only a settled EXCLUSIVE row of that mount (no barrier, error, pending
 * mirror or undecided publication): anything else is left for the mount's SURRENDER, which it sends when its view
 * after the close still shows it as owner. The other group is told as after a SURRENDER (mirror pending). */
int efs_delegation_closed(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, const struct efs_opid *holder,
                          struct efs_delegation_event_items *storage, struct efs_kv_item *items, uint32_t *n)
{
    struct efs_delegation state;
    uint32_t len;
    int rc = efs_delegation_get(kv, ino, gen, &state);
    if (rc != EFS_OK || state.phase != EFS_DELEG_EXCLUSIVE || !same_mount(&state.owner, holder) ||
        state.barrier.seq || state.error || state.mirror_pending || state.reclaimed ||
        efs_meta_pub_pinned(kv, ino, gen) != 0)
        return rc;
    rc = row_key(ino, gen, storage->file, &len);
    if (rc == EFS_OK)
        rc = efs_txn_key_exclusive(kv, storage->file, len);
    if (rc != EFS_OK)
        return rc == EFS_ERR_BUSY ? EFS_OK : rc;
    shared(&state);
    state.revision++;
    state.mirror_pending = 1;
    __atomic_add_fetch(&changes, 1, __ATOMIC_RELEASE);
    pack(&state, storage->value);
    items[(*n)++] = (struct efs_kv_item){EFS_KV_PUT, storage->file, len, storage->value, ROW_LEN};
    return EFS_OK;
}

int efs_delegation_reclaim(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                           struct efs_delegation_event_items *storage, struct efs_kv_item *items, uint32_t *n)
{
    struct efs_delegation state;
    int rc = efs_delegation_get(kv, ino, gen, &state);
    if (rc != EFS_OK)
        return rc;
    if (state.barrier.seq || state.mirror_pending)
        return EFS_ERR_BUSY;
    if (state.reclaimed || (state.phase != EFS_DELEG_EXCLUSIVE && state.phase != EFS_DELEG_RECALL))
        return EFS_OK;
    /* Only the atomic physical deletion batch sets this witness. Its key
     * names the exact generation and its event retains the exact holder. */
    state.reclaimed = 1;
    state.phase = EFS_DELEG_RECALL;
    return append_event(kv, ino, gen, &state, storage, items, n);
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
    return efs_delegation_apply_attrs(kv, ino, gen, id, op, expected, detail, 0, 0);
}

int efs_delegation_apply_attrs(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                               const struct efs_opid *id, enum efs_delegation_action op,
                               uint64_t expected, uint64_t detail, uint64_t mtime, uint32_t nsec)
{
    struct efs_delegation old;
    int foreign = 0;
    if (op == EFS_DELEG_QUOTA_ATTRS ? nsec >= 1000000000u : (mtime || nsec))
        return EFS_ERR_INVAL;
    if (!id || !id->session_epoch || !id->seq)
        return EFS_ERR_INVAL;
    int rc = efs_delegation_get(kv, ino, gen, &old);
    if (rc != EFS_OK)
        return rc;
    if (old.mirror_pending)
        return EFS_ERR_BUSY;
    if (expected != old.revision)
        return EFS_ERR_STALE;
    if (old.reclaimed && op != EFS_DELEG_SURRENDER && op != EFS_DELEG_RECOVER_OWNER &&
        op != EFS_DELEG_FLUSH_FAILED && op != EFS_DELEG_PROGRESS)
        return EFS_ERR_NOT_FOUND;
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
                      s.phase != EFS_DELEG_EXCLUSIVE && s.phase != EFS_DELEG_OFFER &&
                      s.phase != EFS_DELEG_PAUSED))
            return EFS_ERR_STALE;
        rc = efs_meta_pub_pinned(kv, ino, gen);
        if (rc != 0)
            return rc;
        if (s.phase == EFS_DELEG_PAUSED) {
            /* The old holder closed during someone else's barrier. Keep
             * that operation protected, but do not offer this mount a grant. */
            memset(&s.owner, 0, sizeof(s.owner));
            s.grant = 0;
        } else if (s.phase == EFS_DELEG_PAUSING) {
            s.phase = EFS_DELEG_PAUSED;
            s.error = 0;
        } else {
            shared(&s);
            /* A cancelled barrier still requires the outstanding recall to
             * drain. Its caller, or a competing opener, may already be gone
             * by the surrender. Recheck membership at this apply. An OFFER
             * carries shared publication rights until a fresh receiver ACK.
             * Surrendering an unaccepted OFFER must always end it. */
            if (old.phase == EFS_DELEG_RECALL) {
                rc = efs_lease_sole(kv, ino, gen, NULL, &s.owner);
                if (rc != EFS_OK)
                    return rc;
                if (s.owner.session_epoch) {
                    s.phase = EFS_DELEG_OFFER;
                    s.grant = expected + 1;
                }
            }
        }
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
        if (detail > 1)
            return EFS_ERR_INVAL;
        if (s.phase == EFS_DELEG_RECALL && !(detail && s.has_quota_attrs))
            return EFS_ERR_BUSY;
        /* Repeated path stats may overtake the previous regrant ACK.
         * The offer ends with the barrier; its holder asks again. */
        if (s.phase == EFS_DELEG_OFFER) {
            rc = efs_lease_membership(kv, ino, gen, &s.owner, &foreign);
            if (rc == EFS_ERR_STALE || rc == EFS_ERR_NOT_FOUND || (rc == EFS_OK && foreign))
                shared(&s);
            else if (rc != EFS_OK)
                return rc;
        }
        s.phase = (s.phase == EFS_DELEG_EXCLUSIVE || s.phase == EFS_DELEG_RECALL) ?
                  EFS_DELEG_PAUSING : EFS_DELEG_PAUSED;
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
        else
            shared(&s); /* no reoffer: a mount that goes on using the file asks (OPEN_CACHE) */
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
    case EFS_DELEG_QUOTA_ATTRS:
        /* This is an observation of the quiesced owner, never a surrender.
         * Publication rights and the outstanding recall remain in force. */
        if (!self || (s.phase != EFS_DELEG_RECALL && s.phase != EFS_DELEG_PAUSING))
            return EFS_ERR_STALE;
        if (s.has_quota_attrs && s.quota_size == detail && s.quota_mtime == mtime && s.quota_nsec == nsec)
            return EFS_OK;
        s.error = EFS_ERR_QUOTA;
        s.has_quota_attrs = 1;
        s.quota_size = detail;
        s.quota_mtime = mtime;
        s.quota_nsec = nsec;
        break;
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
            if (!s.has_quota_attrs && s.error == -(int)detail)
                return EFS_OK;
            s.has_quota_attrs = 0;
            s.error = -(int)detail;
        }
        break;
    default:
        return EFS_ERR_INVAL;
    }
    /* PAUSING can become RECALL on cancellation before the owner finishes.
     * Preserve the publication marker for that grant. A phase change alone
     * must never look like a completed publication to an outstanding caller. */
    if (s.grant != old.grant)
        s.published = 0;
    if (s.phase != old.phase) {
        s.has_quota_attrs = 0;
        s.error = 0;
    }
    if (!s.has_quota_attrs) {
        s.quota_size = s.quota_mtime = 0;
        s.quota_nsec = 0;
    }
    uint8_t before[29], after[29];
    rights(&old, before);
    rights(&s, after);
    s.mirror_pending = memcmp(before, after, sizeof(before)) != 0;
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
    if (len != EVENT_LEN || size != ROW_LEN || value[0] != ROW_VERSION)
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
