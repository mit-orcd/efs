#include "efs/txn.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/dir_spread.h"
#include "efs/dir_layout.h"
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "efs/telemetry.h"
#include "efs/raft.h"
#include <stddef.h>
#include <time.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>

/* Full histories plus a 144-participant EXCL envelope, with fixed bounds.
 * Data values and durable intent envelopes have separate limits. */
#define VAL_MAX EFS_TXN_RECORD_MAX
#define KEY_MAX EFS_KV_KEY_MAX

/* EFS_TXN_APPLY_RECORDS records of the largest size fit the apply scope's bytes too (64: per-key overhead). */
_Static_assert((uint64_t)EFS_TXN_APPLY_RECORDS * (VAL_MAX + 16u + EFS_TXN_RECORD_APPLY_KEYS * (KEY_MAX + 64u)) <=
               EFS_KV_APPLY_BYTES, "the record ceiling must fit the apply scope");


static void be64(uint8_t *p, uint64_t v)
{
    efs_store_be32(p, (uint32_t)(v >> 32));
    efs_store_be32(p + 4, (uint32_t)v);
}


static uint64_t rd64(const uint8_t *p)
{
    return ((uint64_t)efs_load_be32(p) << 32) | efs_load_be32(p + 4);
}

uint32_t efs_txn_hash(const struct efs_txid *t)
{
    uint32_t h = 2166136261u;
    int i;

    if (!t)
        return 0;
    for (i = 0; i < EFS_TXN_ID_LEN; i++) {
        h ^= t->bytes[i];
        h *= 16777619u;
    }
    return h;
}

uint32_t efs_txn_coordinator(const struct efs_txid *t,
                             const struct efs_txn_parts *p)
{
    if (!t || !p || p->n == 0 || p->n > EFS_TXN_MAX_PART)
        return 0;
    return p->shard[efs_txn_hash(t) % p->n];
}

static int parts_ok(const struct efs_txn_parts *p);

int efs_txn_parts_valid(const struct efs_txn_parts *p)
{
    return parts_ok(p);
}

static int parts_ok(const struct efs_txn_parts *p)
{
    if (!p || !p->n || p->n > EFS_TXN_MAX_PART)
        return 0;
    for (uint32_t i = 0; i < p->n; ++i) {
        if (p->shard[i] > EFS_KV_SHARD_MASK)
            return 0;
        for (uint32_t j = 0; j < i; ++j)
            if (p->shard[i] == p->shard[j])
                return 0;
    }
    return 1;
}

static int pack_parts(uint8_t *out, uint32_t cap,
                       const struct efs_txn_parts *p)
{
    if (!out || !p)
        return EFS_ERR_INVAL;
    uint32_t count = p->n;
    if (!count || count > EFS_TXN_MAX_PART)
        return EFS_ERR_INVAL;
    uint32_t need = 1u + count * 4u;
    if (cap < need)
        return EFS_ERR_INVAL;

    /* Validate before writing, and use the checked count throughout. */
    out[0] = (uint8_t)count;
    for (uint32_t i = 0; i < count; i++)
        efs_store_be32(out + 1u + i * 4u, p->shard[i]);
    return (int)need;
}

static int unpack_parts(const uint8_t *in, uint32_t n, struct efs_txn_parts *p,
                        uint32_t *used)
{
    uint8_t i, np;
    uint32_t need;

    if (!in || n < 1)
        return EFS_ERR_PROTO;
    np = in[0];
    if (np == 0 || np > EFS_TXN_MAX_PART)
        return EFS_ERR_PROTO;
    need = 1u + (uint32_t)np * 4u;
    if (n < need)
        return EFS_ERR_PROTO;
    if (p) {
        memset(p, 0, sizeof(*p));
        p->n = np;
        for (i = 0; i < np; i++)
            p->shard[i] = efs_load_be32(in + 1 + (uint32_t)i * 4u);
    }
    if (used)
        *used = need;
    return EFS_OK;
}

static int same_txid(const uint8_t *a, const struct efs_txid *t)
{
    return memcmp(a, t->bytes, EFS_TXN_ID_LEN) == 0;
}

static uint32_t key_shard(const uint8_t *key)
{
    return ((uint32_t)key[0] << 8) | key[1];
}

int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                    uint64_t *ver)
{
    uint8_t vk[KEY_MAX], buf[8];
    uint32_t vl = 0, n = 8;
    int rc;

    if (!kv || !key || !ver)
        return EFS_ERR_INVAL;
    rc = efs_kv_key_ver(key, klen, vk, &vl);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, vk, vl, buf, &n);
    if (rc == EFS_ERR_NOT_FOUND) {
        *ver = 0;
        return EFS_OK;
    }
    if (rc != EFS_OK)
        return rc;
    if (n < 8)
        return EFS_ERR_PROTO;
    *ver = rd64(buf);
    return EFS_OK;
}

struct scan_hit {
    int other;
    int any; /* count every record, not just other transactions' */
    struct efs_txid self;
};

static int guard_cb(void *user, const uint8_t *key, uint32_t klen,
                    const uint8_t *val, uint32_t vlen)
{
    struct scan_hit *h = user;

    (void)val;
    (void)vlen;
    if (klen < 16)
        return 0;
    if (h->any || memcmp(key + klen - 16, h->self.bytes, 16) != 0)
        h->other = 1;
    return 0;
}

static int guards_conflict(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                           const struct efs_txid *t)
{
    uint8_t pref[KEY_MAX];
    uint32_t pl = 0;
    struct scan_hit h;
    int rc;

    rc = efs_kv_key_guard_prefix(key, klen, pref, &pl);
    if (rc != EFS_OK)
        return rc;
    memset(&h, 0, sizeof(h));
    if(t)h.self = *t;else h.any=1;
    rc = efs_kv_scan_prefix(kv, pref, pl, guard_cb, &h);
    if (rc != EFS_OK)
        return rc;
    return h.other ? EFS_ERR_BUSY : EFS_OK;
}

/* A pending reduce from another transaction. EXCL and GUARD must not be
 * prepared over one: EXCL would overwrite the fold (its image predates it),
 * GUARD's predicate would not survive it. Reduces among themselves commute
 * and never conflict. `t` NULL = any transaction counts. */
static int reduces_pending(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                           const struct efs_txid *t)
{
    uint8_t pref[KEY_MAX];
    uint32_t pl = 0;
    struct scan_hit h;
    int rc;

    rc = efs_kv_key_reduce_prefix(key, klen, pref, &pl);
    if (rc != EFS_OK)
        return rc;
    memset(&h, 0, sizeof(h));
    if (t)
        h.self = *t;
    else
        h.any = 1;
    rc = efs_kv_scan_prefix(kv, pref, pl, guard_cb, &h);
    if (rc != EFS_OK)
        return rc;
    return h.other ? EFS_ERR_BUSY : EFS_OK;
}

static int key_kind(const uint8_t *key, uint32_t klen)
{
    return klen >= 3 ? key[2] : -1;
}

int efs_txn_dseq_observe(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                         uint64_t *seq)
{
    uint8_t buf[8];
    uint32_t n = 8;
    int rc;

    if (!kv || !key || !seq)
        return EFS_ERR_INVAL;
    *seq = 0;
    rc = efs_kv_get(kv, key, klen, buf, &n);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    if (rc != EFS_OK)
        return rc;
    if (n < 8)
        return EFS_ERR_PROTO;
    *seq = rd64(buf);
    return EFS_OK;
}

int efs_txn_key_guarded(struct efs_kv *kv,const uint8_t *key,uint32_t bytes)
{
    if(!kv || !key || bytes<3)return EFS_ERR_INVAL;
    return guards_conflict(kv,key,bytes,NULL);
}

int efs_txn_key_exclusive(struct efs_kv *kv, const uint8_t *key, uint32_t klen)
{
    uint8_t ik[KEY_MAX], byte;
    uint32_t il = 0, n = 1;
    int rc;
    if (!kv || !key || klen < 3)
        return EFS_ERR_INVAL;
    rc = efs_kv_key_intent(key, klen, ik, &il);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, ik, il, &byte, &n);
    if (rc == EFS_OK || rc == EFS_ERR_INVAL)
        return EFS_ERR_BUSY;
    return rc == EFS_ERR_NOT_FOUND ? EFS_OK : rc;
}

int efs_txn_key_busy(struct efs_kv *kv, const uint8_t *key, uint32_t klen)
{
    uint8_t ik[KEY_MAX], buf[VAL_MAX];
    uint32_t il = 0, bl = VAL_MAX;
    int rc;

    if (!kv || !key || klen < 3)
        return EFS_ERR_INVAL;
    rc = efs_kv_key_intent(key, klen, ik, &il);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, ik, il, buf, &bl);
    if (rc == EFS_OK || rc == EFS_ERR_INVAL) /* INVAL = present, buffer short */
        return EFS_ERR_BUSY;
    if (rc != EFS_ERR_NOT_FOUND)
        return rc;
    return reduces_pending(kv, key, klen, NULL);
}

static int pack_excl(uint8_t *out, uint32_t cap, uint32_t *n,
                     const struct efs_txid *t, const struct efs_txn_parts *p,
                     uint64_t expected, int op, const uint8_t *val, uint32_t vlen)
{
    uint32_t off;
    int pn;

    if (!parts_ok(p) || (op != EFS_TXN_PUT && op != EFS_TXN_DEL) ||
        vlen > EFS_TXN_VALUE_MAX || (op == EFS_TXN_PUT && vlen && !val))
        return EFS_ERR_INVAL;
    if (op == EFS_TXN_DEL)
        vlen = 0;
    pn = 1 + (int)p->n * 4;
    off = 16u + (uint32_t)pn + 1u + 8u + 1u + 4u + vlen;
    if (off > cap)
        return EFS_ERR_INVAL;
    pn = pack_parts(out + 16, cap - 16u, p);
    if (pn < 0)
        return pn;
    memcpy(out, t->bytes, 16);
    out[16 + (uint32_t)pn] = EFS_TXN_EXCL;
    be64(out + 16 + (uint32_t)pn + 1, expected);
    out[16 + (uint32_t)pn + 1 + 8] = (uint8_t)op;
    efs_store_be32(out + 16 + (uint32_t)pn + 1 + 8 + 1, vlen);
    if (vlen)
        memcpy(out + 16 + (uint32_t)pn + 1 + 8 + 1 + 4, val, vlen);
    *n = off;
    return EFS_OK;
}

static int parse_excl(const uint8_t *in, uint32_t n, struct efs_txid *t,
                      struct efs_txn_parts *p, int *op, const uint8_t **val,
                      uint32_t *vlen)
{
    uint32_t used = 0, off, vl;
    int rc;

    if (n < 16 + 1)
        return EFS_ERR_PROTO;
    memcpy(t->bytes, in, 16);
    rc = unpack_parts(in + 16, n - 16, p, &used);
    if (rc != EFS_OK)
        return rc;
    off = 16 + used;
    if (off + 1 + 8 + 1 + 4 > n || in[off] != EFS_TXN_EXCL)
        return EFS_ERR_PROTO;
    if (op)
        *op = in[off + 1 + 8];
    vl = efs_load_be32(in + off + 1 + 8 + 1);
    if (vl > EFS_TXN_VALUE_MAX || vl > n - (off + 1 + 8 + 1 + 4) ||
        (in[off + 1 + 8] != EFS_TXN_PUT && in[off + 1 + 8] != EFS_TXN_DEL) ||
        (in[off + 1 + 8] == EFS_TXN_DEL && vl))
        return EFS_ERR_PROTO;
    if (vlen)
        *vlen = vl;
    if (val)
        *val = vl ? in + off + 1 + 8 + 1 + 4 : NULL;
    return EFS_OK;
}

int efs_txn_intent_is_put(const uint8_t *val, uint32_t vlen)
{
    struct efs_txid t;
    struct efs_txn_parts p;
    int op = 0;
    int rc = val ? parse_excl(val, vlen, &t, &p, &op, NULL, NULL) : EFS_ERR_PROTO;

    return rc != EFS_OK ? rc : op == EFS_TXN_PUT;
}

static int parse_parts_txid(const uint8_t *in, uint32_t n, struct efs_txid *t,
                            struct efs_txn_parts *p, uint32_t *used)
{
    if (n < 16 + 1)
        return EFS_ERR_PROTO;
    memcpy(t->bytes, in, 16);
    return unpack_parts(in + 16, n - 16, p, used);
}

int efs_txn_record_head_pack(uint8_t *out, uint32_t cap, const struct efs_txid *t,
                             const struct efs_txn_parts *p)
{
    int pn;

    if (!out || !t || cap < 16 || !parts_ok(p))
        return EFS_ERR_INVAL;
    pn = pack_parts(out + 16, cap - 16u, p);
    if (pn < 0)
        return pn;
    memcpy(out, t->bytes, 16);
    return 16 + pn;
}

int efs_txn_record_head_parse(const uint8_t *in, uint32_t n, struct efs_txid *t,
                              struct efs_txn_parts *p, uint32_t *used)
{
    uint32_t pu = 0;
    int rc;

    if (!t)
        return EFS_ERR_INVAL;
    rc = parse_parts_txid(in, n, t, p, &pu);
    if (rc == EFS_OK && used)
        *used = 16u + pu;
    return rc;
}

/* Gate target intents before they can survive a crash, including batches
 * staged through a non-LSM KV wrapper. The intent carries the new format
 * even before the coordinator commits or materializes the target row. */
static int symlink_intent_gate(struct efs_kv *kv, const uint8_t *key,
                              uint32_t klen, int op, const uint8_t *value,
                              uint32_t length)
{
    if (klen < 3 || key[2] != EFS_KV_KIND_SYMLINK)
        return length > EFS_TXN_BASE_VALUE_MAX ?
            efs_kv_lsm_require_reader(kv,EFS_KV_READER_SYMLINK) : EFS_OK;
    if (klen != 19 || !efs_load_be64(key+3) || !efs_load_be64(key+11) ||
        efs_kv_inode_shard(efs_load_be64(key+3)) != key_shard(key) ||
        (op == EFS_TXN_PUT && (!value || !length ||
         length > EFS_META_SYMLINK_MAX || memchr(value,0,length))) ||
        (op == EFS_TXN_DEL && length))
        return EFS_ERR_INVAL;
    return efs_kv_lsm_require_reader(kv,EFS_KV_READER_SYMLINK);
}

int efs_txn_prepare_excl(struct efs_kv *kv, const struct efs_txid *t,
                         const struct efs_txn_parts *p, const uint8_t *key,
                         uint32_t klen, uint64_t expected_ver, int op,
                         const uint8_t *new_val, uint32_t nlen)
{
    uint8_t ik[KEY_MAX], buf[VAL_MAX], packed[VAL_MAX];
    uint32_t il = 0, bl = VAL_MAX, pn = 0;
    uint64_t ver = 0;
    struct efs_txid have;
    int rc;

    if (!kv || !t || !key || klen < 3 || !parts_ok(p) ||
        (op != EFS_TXN_PUT && op != EFS_TXN_DEL) || nlen > EFS_TXN_VALUE_MAX ||
        (op == EFS_TXN_PUT && nlen && !new_val))
        return EFS_ERR_INVAL;
    rc = efs_txn_ver_get(kv, key, klen, &ver);
    if (rc != EFS_OK)
        return rc;
    if (ver != expected_ver) {
        const char *trace = getenv("EFS_TXN_TRACE_STALE");
        if (trace && !strcmp(trace, "1")) {
            /* sync: test-only fault or debug hook */
            fprintf(stderr, "txn-stale-version shard=%u kind=%u expected=%llu actual=%llu key=",
                    key_shard(key), key[2], (unsigned long long)expected_ver,
                    (unsigned long long)ver);
            for (uint32_t i = 0; i < klen; i++)
                /* sync: test-only fault or debug hook */
                fprintf(stderr, "%02x", key[i]);
            fputc('\n', stderr);
        }
        return EFS_ERR_STALE;
    }
    /* ver 0 is "no txn has resolved this key". A live row at ver 0 is an
     * unversioned apply write (root inode, file CREATE) — CAS(0) updates it.
     * Insert uniqueness is intent conflict, then STALE once resolve bumps ver. */
    rc = efs_kv_key_intent(key, klen, ik, &il);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, ik, il, buf, &bl);
    if (rc == EFS_OK) {
        rc = parse_excl(buf, bl, &have, NULL, NULL, NULL, NULL);
        if (rc != EFS_OK)
            return rc;
        if (same_txid(have.bytes, t))
            return EFS_OK;
        return EFS_ERR_BUSY;
    }
    if (rc != EFS_ERR_NOT_FOUND)
        return rc;
    rc = guards_conflict(kv, key, klen, t);
    if (rc == EFS_OK)
        rc = reduces_pending(kv, key, klen, t);
    if (rc != EFS_OK)
        return rc;
    rc = pack_excl(packed, sizeof(packed), &pn, t, p, expected_ver, op, new_val,
                   nlen);
    if (rc != EFS_OK)
        return rc;
    rc = symlink_intent_gate(kv,key,klen,op,new_val,nlen);
    if (rc != EFS_OK) return rc;
    return efs_kv_put(kv, ik, il, packed, pn);
}

int efs_txn_encode_excl_value(uint8_t *out, uint32_t cap, uint32_t *len,
                              const uint8_t *expected, uint32_t en, int op,
                              const uint8_t *value, uint32_t vn)
{
    uint32_t bytes = en == EFS_TXN_ABSENT ? 0 : en;
    if (!out || !len || (op != EFS_TXN_PUT && op != EFS_TXN_DEL) ||
        bytes > EFS_TXN_VALUE_MAX || vn > EFS_TXN_VALUE_MAX ||
        (bytes && !expected) || (vn && !value) ||
        (op == EFS_TXN_DEL && vn) || cap < 9u + bytes + vn)
        return EFS_ERR_INVAL;
    out[0] = (uint8_t)op;
    efs_store_be32(out + 1, en); efs_store_be32(out + 5, vn);
    if (bytes) memcpy(out + 9, expected, bytes);
    if (vn) memcpy(out + 9 + bytes, value, vn);
    *len = 9u + bytes + vn;
    return EFS_OK;
}

int efs_txn_prepare_excl_value(struct efs_kv *kv, const struct efs_txid *t,
                               const struct efs_txn_parts *p, const uint8_t *key,
                               uint32_t klen, const uint8_t *expected,
                               uint32_t en, int op, const uint8_t *value,
                               uint32_t vn)
{
    uint8_t ik[KEY_MAX], buf[VAL_MAX];
    uint32_t il = 0, bn = sizeof(buf), have_len = 0;
    uint64_t ver;
    struct efs_txid have;
    struct efs_txn_parts have_parts;
    const uint8_t *have_value;
    int have_op, rc, member = 0;
    if (!kv || !t || !key || klen < 3 || !parts_ok(p) ||
        (op != EFS_TXN_PUT && op != EFS_TXN_DEL) ||
        (en != EFS_TXN_ABSENT && en > EFS_TXN_VALUE_MAX) ||
        (en != EFS_TXN_ABSENT && en && !expected) ||
        vn > EFS_TXN_VALUE_MAX || (vn && !value) ||
        (op == EFS_TXN_DEL && vn))
        return EFS_ERR_INVAL;
    for (uint32_t i = 0; i < p->n; ++i)
        member |= p->shard[i] == key_shard(key);
    if (!member) return EFS_ERR_INVAL;
    rc = efs_kv_key_intent(key, klen, ik, &il);
    if (rc != EFS_OK) return rc;
    rc = efs_kv_get(kv, ik, il, buf, &bn);
    if (rc == EFS_OK) {
        rc = parse_excl(buf, bn, &have, &have_parts, &have_op,
                         &have_value, &have_len);
        if (rc != EFS_OK) return rc;
        if (!same_txid(have.bytes, t)) return EFS_ERR_BUSY;
        if (have_parts.n != p->n ||
            memcmp(have_parts.shard, p->shard, p->n * sizeof(p->shard[0])) ||
            have_op != op || have_len != vn ||
            (vn && memcmp(have_value, value, vn)))
            return EFS_ERR_STALE;
        return EFS_OK;
    }
    if (rc != EFS_ERR_NOT_FOUND) return rc;
    bn = sizeof(buf);
    rc = efs_kv_get(kv, key, klen, buf, &bn);
    if (rc == EFS_ERR_NOT_FOUND) {
        if (en != EFS_TXN_ABSENT) return EFS_ERR_STALE;
    } else if (rc == EFS_OK) {
        if (en == EFS_TXN_ABSENT || bn != en || (en && memcmp(buf, expected, en)))
            return EFS_ERR_STALE;
    } else {
        return rc;
    }
    rc = efs_txn_ver_get(kv, key, klen, &ver);
    if (rc != EFS_OK) return rc;
    return efs_txn_prepare_excl(kv, t, p, key, klen, ver, op, value, vn);
}

int efs_txn_owned_excl(struct efs_kv *kv, const struct efs_txid *t,
                        const struct efs_txn_parts *p, const uint8_t *key,
                        uint32_t klen, uint8_t *value, uint32_t *length)
{
    uint8_t ik[KEY_MAX], buf[VAL_MAX];
    uint32_t il=0, bn=sizeof(buf), vn=0;
    struct efs_txid owner; struct efs_txn_parts parts;
    const uint8_t *v; int op;
    if (!kv || !t || !parts_ok(p) || !key || klen<3 || !value || !length)
        return EFS_ERR_INVAL;
    int rc=efs_kv_key_intent(key,klen,ik,&il);
    if (rc==EFS_OK) rc=efs_kv_get(kv,ik,il,buf,&bn);
    if (rc!=EFS_OK) return rc;
    rc=parse_excl(buf,bn,&owner,&parts,&op,&v,&vn);
    if (rc!=EFS_OK) return rc;
    if (bn!=31u+4u*parts.n+vn) return EFS_ERR_PROTO;
    int member=0;
    for (unsigned i=0;i<parts.n;i++) member|=parts.shard[i]==key_shard(key);
    if (!member) return EFS_ERR_PROTO;
    if (!same_txid(owner.bytes,t)) return EFS_ERR_BUSY;
    if (parts.n!=p->n || memcmp(parts.shard,p->shard,p->n*sizeof(p->shard[0])) ||
        op!=EFS_TXN_PUT) return EFS_ERR_STALE;
    if (*length<vn) return EFS_ERR_INVAL;
    if (vn) memcpy(value,v,vn);
    *length=vn;
    return EFS_OK;
}

/* Stage the existing exact-value PREPARE implementation's intent PUTs.
 * No write reaches the real KV until every request passes. The participant
 * log serializes the read/validate/batch sequence, as for single PREPARE. */
struct pair_plan {
    struct efs_kv *base;
    struct efs_kv_item items[3];
    uint8_t keys[3][KEY_MAX], values[3][VAL_MAX];
    uint32_t count;
};

static int pair_get(void *ctx, const uint8_t *key, uint32_t kl,
                     uint8_t *value, uint32_t *vl)
{
    struct pair_plan *plan = ctx;
    return efs_kv_get(plan->base, key, kl, value, vl);
}

static int pair_scan(void *ctx, const uint8_t *prefix, uint32_t plen,
                      int (*cb)(void *, const uint8_t *, uint32_t,
                                const uint8_t *, uint32_t), void *user)
{
    struct pair_plan *plan = ctx;
    return efs_kv_scan_prefix(plan->base, prefix, plen, cb, user);
}

static int pair_put(void *ctx, const uint8_t *key, uint32_t kl,
                     const uint8_t *value, uint32_t vl)
{
    struct pair_plan *plan = ctx;
    uint32_t n = plan->count;
    if (n >= 3 || kl > KEY_MAX || vl > VAL_MAX)
        return EFS_ERR_INVAL;
    memcpy(plan->keys[n], key, kl);
    memcpy(plan->values[n], value, vl);
    plan->items[n] = (struct efs_kv_item){EFS_KV_PUT, plan->keys[n], kl,
                                         plan->values[n], vl};
    ++plan->count;
    return EFS_OK;
}

int efs_txn_prepare_excl_batch(struct efs_kv *kv, const struct efs_txid *t,
                              const struct efs_txn_parts *p,
                              const struct efs_txn_value_cas *requests,
                              uint32_t count)
{
    struct pair_plan plan = {.base = kv};
    const struct efs_kv_ops ops = {.get = pair_get, .put = pair_put,
                                   .scan_prefix = pair_scan};
    struct efs_kv staged = {.ops = &ops, .ctx = &plan};
    int rc;
    if (!kv || !requests || !count || count > 3)
        return EFS_ERR_INVAL;
    for (uint32_t i = 0; i < count; ++i) {
        const struct efs_txn_value_cas *q = &requests[i];
        if (!q->key || q->klen < 3)
            return EFS_ERR_INVAL;
        if (key_shard(q->key) != key_shard(requests[0].key))
            return EFS_ERR_INVAL;
        for (uint32_t j = 0; j < i; ++j)
            if (q->klen == requests[j].klen &&
                !memcmp(q->key, requests[j].key, q->klen))
                return EFS_ERR_INVAL;
        rc = efs_txn_prepare_excl_value(&staged, t, p, q->key, q->klen,
                                        q->expected_value, q->expected_len,
                                        q->op, q->new_value, q->new_len);
        if (rc != EFS_OK)
            return rc;
    }
    for (uint32_t i=0;i<count;i++) {
        const struct efs_txn_value_cas *q=&requests[i];
        rc=symlink_intent_gate(kv,q->key,q->klen,q->op,q->new_value,q->new_len);
        if(rc!=EFS_OK)return rc;
    }
    return plan.count ? efs_kv_batch(kv, plan.items, plan.count) : EFS_OK;
}

int efs_txn_prepare_excl_pair(struct efs_kv *kv, const struct efs_txid *t,
                              const struct efs_txn_parts *p,
                              const struct efs_txn_value_cas *requests,
                              uint32_t count)
{
    if (count > 2)
        return EFS_ERR_INVAL;
    return efs_txn_prepare_excl_batch(kv, t, p, requests, count);
}

int efs_txn_prepare_guard_value(struct efs_kv *kv, const struct efs_txid *t,
                                const struct efs_txn_parts *p, const uint8_t *key,
                                uint32_t klen, const uint8_t *expected, uint32_t en)
{
    uint8_t ik[KEY_MAX], gk[KEY_MAX], buf[VAL_MAX], packed[16u + EFS_TXN_PARTS_BYTES + 8u];
    uint32_t il = 0, gl = 0, bl = VAL_MAX;
    uint64_t ver = 0;
    struct efs_txid have;
    int pn, rc, member = 0;

    if (!kv || !t || !key || klen < 3 || !parts_ok(p) || !expected ||
        !en || en > EFS_TXN_VALUE_MAX)
        return EFS_ERR_INVAL;
    for (uint32_t i = 0; i < p->n; ++i)
        member |= p->shard[i] == key_shard(key);
    if (!member)
        return EFS_ERR_INVAL;
    rc = efs_kv_key_intent(key, klen, ik, &il);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, ik, il, buf, &bl);
    if (rc == EFS_OK) {
        rc = parse_excl(buf, bl, &have, NULL, NULL, NULL, NULL);
        if (rc != EFS_OK)
            return rc;
        if (!same_txid(have.bytes, t))
            return EFS_ERR_BUSY;
    } else if (rc != EFS_ERR_NOT_FOUND) {
        return rc;
    }
    rc = reduces_pending(kv, key, klen, t);
    if (rc != EFS_OK)
        return rc;
    bl = VAL_MAX;
    rc = efs_kv_get(kv, key, klen, buf, &bl);
    if (rc == EFS_ERR_NOT_FOUND || (rc == EFS_OK && (bl != en || memcmp(buf, expected, en))))
        return EFS_ERR_STALE;
    if (rc != EFS_OK)
        return rc;
    rc = efs_txn_ver_get(kv, key, klen, &ver);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_key_guard(key, klen, t->bytes, gk, &gl);
    if (rc != EFS_OK)
        return rc;
    memcpy(packed, t->bytes, 16);
    pn = pack_parts(packed + 16, EFS_TXN_PARTS_BYTES, p);
    if (pn < 0)
        return pn;
    be64(packed + 16 + pn, ver);
    return efs_kv_put(kv, gk, gl, packed, (uint32_t)(16 + pn + 8));
}

int efs_txn_prepare_guard(struct efs_kv *kv, const struct efs_txid *t,
                          const struct efs_txn_parts *p, const uint8_t *key,
                          uint32_t klen, uint64_t observed_ver)
{
    uint8_t ik[KEY_MAX], gk[KEY_MAX], buf[VAL_MAX], packed[16u + EFS_TXN_PARTS_BYTES + 8u];
    uint32_t il = 0, gl = 0, bl = VAL_MAX;
    uint64_t ver = 0;
    struct efs_txid have;
    int pn, rc;

    if (!kv || !t || !key || !parts_ok(p))
        return EFS_ERR_INVAL;
    /* A dseq witness is guarded by VALUE: it is bumped by unversioned
     * log-path applies and by REDUCE_ADD folds, so its version sidecar
     * says nothing. The value is monotone, so "unchanged" is exact. */
    if (key_kind(key, klen) == EFS_KV_KIND_DSEQ)
        rc = efs_txn_dseq_observe(kv, key, klen, &ver);
    else
        rc = efs_txn_ver_get(kv, key, klen, &ver);
    if (rc != EFS_OK)
        return rc;
    if (ver != observed_ver)
        return EFS_ERR_STALE;
    rc = efs_kv_key_intent(key, klen, ik, &il);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, ik, il, buf, &bl);
    if (rc == EFS_OK) {
        rc = parse_excl(buf, bl, &have, NULL, NULL, NULL, NULL);
        if (rc != EFS_OK)
            return rc;
        if (!same_txid(have.bytes, t))
            return EFS_ERR_BUSY;
    } else if (rc != EFS_ERR_NOT_FOUND) {
        return rc;
    }
    rc = reduces_pending(kv, key, klen, t);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_key_guard(key, klen, t->bytes, gk, &gl);
    if (rc != EFS_OK)
        return rc;
    memcpy(packed, t->bytes, 16);
    pn = pack_parts(packed + 16, EFS_TXN_PARTS_BYTES, p);
    if (pn < 0)
        return pn;
    be64(packed + 16 + pn, observed_ver);
    return efs_kv_put(kv, gk, gl, packed, (uint32_t)(16 + pn + 8));
}

void efs_txn_encode_reduce(uint8_t out[EFS_TXN_REDUCE_WIRE],
                           const struct efs_txn_reduce *red)
{
    be64(out, red->max_mtime);
    be64(out + 8, red->max_ctime);
    be64(out + 16, red->mtime_gen);
}

void efs_txn_encode_ino_delta(uint8_t out[EFS_TXN_REDUCE_INO_WIRE],
                              const struct efs_txn_ino_delta *d)
{
    efs_store_be32(out, (uint32_t)d->d_nlink);
    efs_store_be32(out + 4, (uint32_t)d->d_nents);
    be64(out + 8, d->max_mtime);
    be64(out + 16, d->max_ctime);
    be64(out + 24, d->or_used_shards);
    be64(out + 32, d->set_parent);
    efs_store_be32(out + 40, (uint32_t)d->d_pver);
    efs_store_be32(out + 44, 0);
}

/* Decoder shared by apply (PREPARE) and resolve (fold). */
static void decode_ino_delta(const uint8_t *pay, struct efs_txn_ino_delta *d)
{
    d->d_nlink = (int32_t)efs_load_be32(pay);
    d->d_nents = (int32_t)efs_load_be32(pay + 4);
    d->max_mtime = rd64(pay + 8);
    d->max_ctime = rd64(pay + 16);
    d->or_used_shards = rd64(pay + 24);
    d->set_parent = rd64(pay + 32);
    d->d_pver = (int32_t)efs_load_be32(pay + 40);
}

/* The fold of one inode delta into a row (K165): the resolve applies it to the row as it is then, and the
 * rename's pin computes the same bytes for its exclusive PUT image. */
void efs_txn_ino_fold(struct efs_meta_row *r, const struct efs_txn_ino_delta *d)
{
    int64_t nl = (int64_t)r->nlink + d->d_nlink;
    int32_t i;

    r->nlink = nl < 0 ? 0 : (nl > UINT32_MAX ? UINT32_MAX : (uint32_t)nl);
    for (i = 0; i < d->d_nents; i++)
        efs_meta_dir_note_entry(r, 1);
    for (i = 0; i > d->d_nents; i--)
        efs_meta_dir_note_entry(r, -1);
    if (d->max_mtime > r->base_mtime)
        r->base_mtime = d->max_mtime;
    if (d->max_ctime > r->base_ctime)
        r->base_ctime = d->max_ctime;
    r->used_shards |= d->or_used_shards;
    if (d->set_parent)
        r->parent = d->set_parent;
    r->parent_version = (uint64_t)((int64_t)r->parent_version + d->d_pver);
}

void efs_txn_encode_add(uint8_t out[EFS_TXN_REDUCE_ADD_WIRE], uint64_t add)
{
    be64(out, add);
}

void efs_txn_encode_opid(uint8_t out[EFS_TXN_REDUCE_OPID_WIRE],
                         const struct efs_opid_req *q,
                         const struct efs_opid_reply *reply)
{
    be64(out, q->id.seq);
    efs_store_be32(out + 8, (uint32_t)reply->rc);
    be64(out + 12, reply->ino);
    be64(out + 20, reply->extra);
    be64(out + 28, q->ack);
}

/* The window key carries uuid (key+3) and epoch (key+19, BE); the record
 * carries seq/verdict/ack. Rebuild the request the fold needs. */
static int decode_opid(const uint8_t *key, uint32_t klen, const uint8_t *pay,
                       uint32_t plen, struct efs_opid_req *q,
                       struct efs_opid_reply *rep)
{
    if (klen < 3 + EFS_OPID_UUID_LEN + 4 || key[2] != EFS_KV_KIND_OPID ||
        plen < EFS_TXN_REDUCE_OPID_WIRE)
        return EFS_ERR_PROTO;
    memset(q, 0, sizeof(*q));
    memset(rep, 0, sizeof(*rep));
    memcpy(q->id.client_uuid, key + 3, EFS_OPID_UUID_LEN);
    q->id.session_epoch = efs_load_be32(key + 3 + EFS_OPID_UUID_LEN);
    q->id.seq = rd64(pay);
    rep->seq = q->id.seq;
    rep->rc = (int)(int32_t)efs_load_be32(pay + 8);
    rep->ino = rd64(pay + 12);
    rep->extra = rd64(pay + 20);
    q->ack = rd64(pay + 28);
    return EFS_OK;
}

/* K218: the pending receipts of one window, one row beside it: [txid][seq:8][ack:8] per pending reduce record,
 * written and removed in that record's batch. The check is one point get; a walk over the reduce prefix also visits
 * every resolved receipt until compaction. The check answers BUSY past EFS_OPID_BITMAP_BITS entries, so PREPARE
 * writes at most one more than that. */
#define OPID_PEND_ENTRY (EFS_TXN_ID_LEN + 16u)
#define OPID_PEND_MAX (EFS_OPID_BITMAP_BITS + 1u)

struct opid_pend {
    uint8_t key[KEY_MAX], val[OPID_PEND_MAX * OPID_PEND_ENTRY];
    uint32_t klen, n; /* n entries */
};

/* No row reads as no entry; PROTO for a row that does not decode. */
static int opid_pend_get(struct efs_kv *kv, const uint8_t *window, uint32_t wlen, struct opid_pend *l)
{
    uint32_t bytes = sizeof(l->val);
    int rc = efs_kv_key_opid_pending(window, wlen, l->key, &l->klen);

    l->n = 0;
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, l->key, l->klen, l->val, &bytes);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    if (rc != EFS_OK)
        return rc == EFS_ERR_INVAL ? EFS_ERR_PROTO : rc;
    if (!bytes || bytes % OPID_PEND_ENTRY)
        return EFS_ERR_PROTO;
    for (uint32_t at = 0; at < bytes; at += OPID_PEND_ENTRY) {
        uint64_t seq = rd64(l->val + at + EFS_TXN_ID_LEN), ack = rd64(l->val + at + EFS_TXN_ID_LEN + 8);
        if (!seq || ack >= seq)
            return EFS_ERR_PROTO;
    }
    l->n = bytes / OPID_PEND_ENTRY;
    return EFS_OK;
}

/* Drops the transaction's entry (it has at most one: a window holds one record per transaction): 1 when it had one. */
static int opid_pend_remove(struct opid_pend *l, const uint8_t *txid)
{
    for (uint32_t i = 0; i < l->n; i++) {
        uint8_t *e = l->val + i * OPID_PEND_ENTRY;
        if (memcmp(e, txid, EFS_TXN_ID_LEN))
            continue;
        memmove(e, e + OPID_PEND_ENTRY, (l->n - i - 1u) * OPID_PEND_ENTRY);
        l->n--;
        return 1;
    }
    return 0;
}

static int opid_pending(struct efs_kv *kv,const uint8_t *key,uint32_t klen,
                         uint64_t seq,efs_txn_coord_fn coord,void *ctx,
                         struct efs_opid_reply *reply)
{
    struct opid_pend l;
    const uint8_t *own=NULL;
    if (!kv || !key || klen!=3+EFS_OPID_UUID_LEN+4 ||
        key[2]!=EFS_KV_KIND_OPID || !seq) return EFS_ERR_INVAL;
    int rc=efs_txn_key_exclusive(kv,key,klen);
    if (rc!=EFS_OK)return rc;
    rc=opid_pend_get(kv,key,klen,&l);
    if (rc!=EFS_OK)return rc;
    if (l.n>EFS_OPID_BITMAP_BITS)return EFS_ERR_BUSY;
    for (uint32_t i=0;i<l.n;i++) {
        const uint8_t *e=l.val+i*OPID_PEND_ENTRY;
        int same=rd64(e+EFS_TXN_ID_LEN)==seq;
        if (!same && rd64(e+EFS_TXN_ID_LEN+8)<seq)continue;
        /* Only the exact staged verdict can answer a retry. A covering ACK
         * is never permission to invent the old result or execute it again. */
        if (!coord || !same || own)return EFS_ERR_BUSY;
        own=e;
    }
    if (!own)return 0;
    /* The entry's record holds the verdict. Gone since the get above means its RESOLVE or DROP ran: busy, and the
     * next try reads the window. */
    uint8_t rk[KEY_MAX],value[16u+EFS_TXN_PARTS_BYTES+EFS_TXN_REDUCE_OPID_WIRE];
    uint32_t rl=0,bytes=sizeof(value),used=0;
    struct efs_txid t;
    struct efs_txn_parts p;
    struct efs_opid_req q;
    struct efs_opid_reply rep;
    rc=efs_kv_key_reduce(key,klen,own,rk,&rl);
    if (rc!=EFS_OK)return rc;
    rc=efs_kv_get(kv,rk,rl,value,&bytes);
    if (rc==EFS_ERR_NOT_FOUND)return EFS_ERR_BUSY;
    if (rc!=EFS_OK)return rc==EFS_ERR_INVAL?EFS_ERR_PROTO:rc;
    if (parse_parts_txid(value,bytes,&t,&p,&used)!=EFS_OK || !parts_ok(&p) ||
        memcmp(own,t.bytes,EFS_TXN_ID_LEN) ||
        bytes!=16+used+EFS_TXN_REDUCE_OPID_WIRE ||
        decode_opid(key,klen,value+16+used,
                     EFS_TXN_REDUCE_OPID_WIRE,&q,&rep)!=EFS_OK ||
        !efs_opid_req_valid(&q) || q.ack>=q.id.seq || q.id.seq!=seq)
        return EFS_ERR_PROTO;
    int hosted=0;
    for (uint32_t i=0;i<p.n;i++)hosted|=p.shard[i]==key_shard(key);
    if (!hosted)return EFS_ERR_PROTO;
    int decision=EFS_TXN_UNDECIDED;
    rc=coord(ctx,&t,efs_txn_coordinator(&t,&p),&decision);
    if (rc!=EFS_OK)return rc==EFS_ERR_NOT_FOUND || rc==EFS_ERR_STALE?EFS_ERR_BUSY:rc;
    if (decision!=EFS_TXN_COMMIT)return EFS_ERR_BUSY;
    *reply=rep;
    return 1;
}

int efs_txn_opid_busy(struct efs_kv *kv,const uint8_t *key,uint32_t klen,
                       uint64_t seq)
{
    return opid_pending(kv,key,klen,seq,NULL,NULL,NULL);
}

int efs_txn_opid_replay(struct efs_kv *kv,const uint8_t *key,uint32_t klen,
                         uint64_t seq,efs_txn_coord_fn coord,void *ctx,
                         struct efs_opid_reply *reply)
{
    if (!coord || !reply) return EFS_ERR_INVAL;
    return opid_pending(kv,key,klen,seq,coord,ctx,reply);
}

/* Record under reduce(key, txid): [txid][parts][payload]. The payload's
 * meaning follows the KIND OF THE DATA KEY (lane triple, inode delta, u64
 * add) — one record shape, so drop/resolve find every reduce of a txn by
 * its suffix regardless of kind. A pending EXCL intent or another txn's
 * GUARD on the key is BUSY; other reduces are not (they commute). */
/* `also` (a receipt's pending row, or NULL) is written in the record's batch. */
static int prepare_reduce_rec(struct efs_kv *kv, const struct efs_txid *t,
                              const struct efs_txn_parts *p, const uint8_t *key,
                              uint32_t klen, const uint8_t *pay, uint32_t plen,
                              const struct efs_kv_item *also)
{
    uint8_t ik[KEY_MAX], rk[KEY_MAX], buf[VAL_MAX], packed[16u + EFS_TXN_PARTS_BYTES + 48u];
    uint32_t il = 0, rl = 0, bl = VAL_MAX;
    struct efs_txid have;
    int pn, rc;

    if (!kv || !t || !key || klen < 3 || !parts_ok(p) || plen > 48)
        return EFS_ERR_INVAL;
    rc = efs_kv_key_intent(key, klen, ik, &il);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, ik, il, buf, &bl);
    if (rc == EFS_OK) {
        rc = parse_excl(buf, bl, &have, NULL, NULL, NULL, NULL);
        if (rc != EFS_OK)
            return rc;
        if (!same_txid(have.bytes, t))
            return EFS_ERR_BUSY;
    } else if (rc != EFS_ERR_NOT_FOUND) {
        return rc;
    }
    rc = guards_conflict(kv, key, klen, t);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_key_reduce(key, klen, t->bytes, rk, &rl);
    if (rc != EFS_OK)
        return rc;
    memcpy(packed, t->bytes, 16);
    pn = pack_parts(packed + 16, EFS_TXN_PARTS_BYTES, p);
    if (pn < 0)
        return pn;
    memcpy(packed + 16 + pn, pay, plen);
    uint32_t n = (uint32_t)(16 + pn) + plen;
    if (!also)
        return efs_kv_put(kv, rk, rl, packed, n);
    struct efs_kv_item it[2] = {{EFS_KV_PUT, rk, rl, packed, n}, *also};
    return efs_kv_batch(kv, it, 2);
}

int efs_txn_prepare_reduce(struct efs_kv *kv, const struct efs_txid *t,
                           const struct efs_txn_parts *p, const uint8_t *key,
                           uint32_t klen, const struct efs_txn_reduce *red)
{
    uint8_t pay[EFS_TXN_REDUCE_WIRE];

    if (!red || red->max_end)
        return EFS_ERR_INVAL;
    /* A receipt window's record is prepared by efs_txn_prepare_opid with its pending entry; a plain REDUCE on such a key
     * would leave a record RESOLVE and DROP could never clear. */
    if (key_kind(key, klen) == EFS_KV_KIND_OPID)
        return EFS_ERR_PROTO;
    efs_txn_encode_reduce(pay, red);
    return prepare_reduce_rec(kv, t, p, key, klen, pay, sizeof(pay), NULL);
}

int efs_txn_prepare_ino_delta(struct efs_kv *kv, const struct efs_txid *t,
                              const struct efs_txn_parts *p, const uint8_t *key,
                              uint32_t klen, const struct efs_txn_ino_delta *d)
{
    uint8_t pay[EFS_TXN_REDUCE_INO_WIRE];

    if (!d || key_kind(key, klen) != EFS_KV_KIND_INODE)
        return EFS_ERR_INVAL;
    /* Existence is part of the prepared lifetime guard. A deleted parent
     * cannot acquire a late reduce record and silently lose its fold while
     * the same transaction creates a child on another participant. */
    uint8_t inode[EFS_META_INO_BYTES];uint32_t bytes=sizeof(inode);
    int rc=efs_kv_get(kv,key,klen,inode,&bytes);
    if(rc==EFS_ERR_NOT_FOUND){
        /* Another transaction's pending intent on the key means the row may
         * still be coming (a creator whose resolve is late): a retryable
         * BUSY, not a definite NOT_FOUND. Our own intent or none is
         * NOT_FOUND; an unreadable intent fails closed as busy, as
         * efs_txn_key_busy treats INVAL. */
        uint8_t ik[KEY_MAX],iv[VAL_MAX];uint32_t il=0,ivl=VAL_MAX;
        int ir=efs_kv_key_intent(key,klen,ik,&il);
        if(ir==EFS_OK)ir=efs_kv_get(kv,ik,il,iv,&ivl);
        if(ir==EFS_OK){
            struct efs_txid have;
            if(parse_excl(iv,ivl,&have,NULL,NULL,NULL,NULL)!=EFS_OK||!same_txid(have.bytes,t))
                return EFS_ERR_BUSY;
        }else if(ir!=EFS_ERR_NOT_FOUND)return EFS_ERR_BUSY;
        return EFS_ERR_NOT_FOUND;
    }
    if(rc!=EFS_OK)return rc;
    struct efs_meta_row row;
    rc=efs_meta_unpack_inode(inode,bytes,&row);
    if(rc!=EFS_OK)return efs_kv_decode_result(kv,key,klen,rc);
    efs_txn_encode_ino_delta(pay, d);
    return prepare_reduce_rec(kv, t, p, key, klen, pay, sizeof(pay), NULL);
}

int efs_txn_prepare_add(struct efs_kv *kv, const struct efs_txid *t,
                        const struct efs_txn_parts *p, const uint8_t *key,
                        uint32_t klen, uint64_t add)
{
    uint8_t pay[EFS_TXN_REDUCE_ADD_WIRE];

    if (key_kind(key, klen) != EFS_KV_KIND_DSEQ)
        return EFS_ERR_INVAL;
    efs_txn_encode_add(pay, add);
    return prepare_reduce_rec(kv, t, p, key, klen, pay, sizeof(pay), NULL);
}

int efs_txn_prepare_opid(struct efs_kv *kv, const struct efs_txid *t,
                         const struct efs_txn_parts *p, const uint8_t *key,
                         uint32_t klen, const struct efs_opid_req *q,
                         const struct efs_opid_reply *reply)
{
    uint8_t pay[EFS_TXN_REDUCE_OPID_WIRE];

    /* Exactly the window key (shard, kind, uuid, epoch): a truncated key
     * would PREPARE a record decode_opid can never fold at RESOLVE. */
    if (!q || !reply || !key || key_kind(key, klen) != EFS_KV_KIND_OPID ||
        klen != 3 + EFS_OPID_UUID_LEN + 4 || !efs_opid_req_valid(q) ||
        q->ack>=q->id.seq || memcmp(key+3,q->id.client_uuid,EFS_OPID_UUID_LEN) ||
        efs_load_be32(key+19)!=q->id.session_epoch || !kv || !t || !parts_ok(p))
        return EFS_ERR_INVAL;
    struct opid_pend l;
    int rc = opid_pend_get(kv, key, klen, &l);
    if (rc != EFS_OK)
        return efs_kv_decode_result(kv, l.key, l.klen, rc);
    /* This transaction again replaces its entry, as it does its record. */
    opid_pend_remove(&l, t->bytes);
    if (l.n >= OPID_PEND_MAX)
        return EFS_ERR_BUSY;
    uint8_t *e = l.val + l.n * OPID_PEND_ENTRY;
    memcpy(e, t->bytes, EFS_TXN_ID_LEN);
    be64(e + EFS_TXN_ID_LEN, q->id.seq);
    be64(e + EFS_TXN_ID_LEN + 8, q->ack);
    rc=efs_session_prepare_namespace(kv,key_shard(key),&q->id,t,p);
    if(rc!=EFS_OK)return rc;
    efs_txn_encode_opid(pay, q, reply);
    struct efs_kv_item row = {EFS_KV_PUT, l.key, l.klen, l.val, (l.n + 1u) * OPID_PEND_ENTRY};
    return prepare_reduce_rec(kv, t, p, key, klen, pay, sizeof(pay), &row);
}

/* K205: may this "once" PREPARE write its intent (include/efs/txn.h)? Every member of the key's group answers alike:
 * only that group's own rows are read. */
static int prepare_once_check(struct efs_kv *kv, const struct efs_txid *t, const struct efs_txn_parts *p,
                              const uint8_t *key, uint32_t klen, int op, const uint8_t *expected, uint32_t en,
                              const uint8_t *value, uint32_t vn)
{
    if (!parts_ok(p) || klen < 3)
        return EFS_ERR_PROTO;
    uint32_t coord = efs_txn_coordinator(t, p);
    if (efs_raft_shard_group(coord) != efs_raft_shard_group(key_shard(key)))
        return op == EFS_TXN_PUT && efs_meta_lane_value_raises(key, klen, expected, en, value, vn)
               ? EFS_OK : EFS_ERR_PROTO;
    int decision = EFS_TXN_UNDECIDED;
    int rc = efs_txn_decision_get(kv, coord, t, &decision);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    return rc == EFS_OK ? EFS_ERR_STALE : rc;
}

int efs_txn_apply_prepare(struct efs_kv *kv, int kind, const struct efs_txid *t,
                          const struct efs_txn_parts *p, const uint8_t *key,
                          uint32_t klen, const uint8_t *pay, uint32_t plen)
{
    struct efs_txn_reduce red;
    struct efs_txn_ino_delta d;

    if (!pay && plen)
        return EFS_ERR_PROTO;
    switch (kind) {
    case EFS_TXN_EXCL: {
        uint64_t expected;
        uint32_t vlen;
        int op;

        if (plen < 13)
            return EFS_ERR_PROTO;
        expected = rd64(pay);
        op = pay[8];
        vlen = efs_load_be32(pay + 9);
        if (vlen > EFS_TXN_VALUE_MAX || vlen > plen - 13)
            return EFS_ERR_PROTO;
        return efs_txn_prepare_excl(kv, t, p, key, klen, expected, op,
                                    pay + 13, vlen);
    }
    case EFS_TXN_ALLOC_INODE: {
        if (plen) return EFS_ERR_UNSUPPORTED;
        int rc=efs_meta_apply_alloc_prepare(kv,t,p,key,klen);
        return rc==EFS_ERR_PROTO ? EFS_ERR_UNSUPPORTED : rc;
    }
    case EFS_TXN_EXCL_VALUE_ONCE:
    case EFS_TXN_EXCL_VALUE: {
        uint32_t en, vn, bytes;
        int op;
        if (plen < 9) return EFS_ERR_PROTO;
        op = pay[0]; en = efs_load_be32(pay + 1); vn = efs_load_be32(pay + 5);
        bytes = en == EFS_TXN_ABSENT ? 0 : en;
        if (bytes > EFS_TXN_VALUE_MAX || vn > EFS_TXN_VALUE_MAX ||
            plen != 9u + bytes + vn || (op != EFS_TXN_PUT && op != EFS_TXN_DEL) ||
            (op == EFS_TXN_DEL && vn))
            return EFS_ERR_PROTO;
        /* K211: a new APPEND reservation is refused under a publication that claims past its start. */
        if (klen > 2 && key[2] == EFS_KV_KIND_APPEND_RSV && op == EFS_TXN_PUT && en == EFS_TXN_ABSENT) {
            int rc = efs_meta_apply_append_new_check(kv, key, klen, pay + 9 + bytes, vn);
            if (rc != EFS_OK)
                return rc;
        }
        if (kind == EFS_TXN_EXCL_VALUE_ONCE) {
            int rc = prepare_once_check(kv, t, p, key, klen, op, pay + 9, en, pay + 9 + bytes, vn);
            if (rc != EFS_OK)
                return rc;
        }
        return efs_txn_prepare_excl_value(kv, t, p, key, klen, pay + 9,
                                          en, op, pay + 9 + bytes, vn);
    }
    case EFS_TXN_CONTENT_FENCE:
        return efs_meta_apply_fence_prepare(kv, t, p, key, klen, pay, plen);
    case EFS_TXN_LANE_BOOTSTRAP:
        return efs_meta_apply_lane_bootstrap(kv, t, p, key, klen, pay, plen);
    case EFS_TXN_RESERVED_9:
        return EFS_ERR_PROTO;
    case EFS_TXN_PUBLISH:
        return efs_meta_apply_publication_stage(kv, t, p, key, klen, pay, plen);
    case EFS_TXN_GUARD_VALUE_ONCE:
    case EFS_TXN_GUARD_VALUE: {
        uint32_t en;
        if (plen < 4)
            return EFS_ERR_PROTO;
        en = efs_load_be32(pay);
        if (!en || en > EFS_TXN_VALUE_MAX || plen != 4u + en)
            return EFS_ERR_PROTO;
        if (kind == EFS_TXN_GUARD_VALUE_ONCE) {
            /* a guard writes no value: only the coordinator's group can protect it */
            int rc = prepare_once_check(kv, t, p, key, klen, EFS_TXN_DEL, NULL, 0, NULL, 0);
            if (rc != EFS_OK)
                return rc;
        }
        return efs_txn_prepare_guard_value(kv, t, p, key, klen, pay + 4, en);
    }
    case EFS_TXN_GUARD:
        if (plen < EFS_TXN_GUARD_WIRE)
            return EFS_ERR_PROTO;
        return efs_txn_prepare_guard(kv, t, p, key, klen, rd64(pay));
    case EFS_TXN_REDUCE:
        if (plen != EFS_TXN_REDUCE_WIRE)
            return EFS_ERR_PROTO;
        memset(&red, 0, sizeof(red));
        red.max_mtime = rd64(pay);
        red.max_ctime = rd64(pay + 8);
        red.mtime_gen = rd64(pay + 16);
        return efs_txn_prepare_reduce(kv, t, p, key, klen, &red);
    case EFS_TXN_REDUCE_INO:
        if (plen < EFS_TXN_REDUCE_INO_WIRE)
            return EFS_ERR_PROTO;
        decode_ino_delta(pay, &d);
        return efs_txn_prepare_ino_delta(kv, t, p, key, klen, &d);
    case EFS_TXN_REDUCE_ADD:
        if (plen < EFS_TXN_REDUCE_ADD_WIRE)
            return EFS_ERR_PROTO;
        return efs_txn_prepare_add(kv, t, p, key, klen, rd64(pay));
    case EFS_TXN_REDUCE_OPID_ONCE:
    case EFS_TXN_REDUCE_OPID: {
        struct efs_opid_req q;
        struct efs_opid_reply rep;

        if (decode_opid(key, klen, pay, plen, &q, &rep) != EFS_OK)
            return EFS_ERR_PROTO;
        if (kind == EFS_TXN_REDUCE_OPID_ONCE) {
            /* a late fold writes the window: only the coordinator's group can refuse it */
            int rc = prepare_once_check(kv, t, p, key, klen, EFS_TXN_DEL, NULL, 0, NULL, 0);
            if (rc != EFS_OK)
                return rc;
        }
        return efs_txn_prepare_opid(kv, t, p, key, klen, &q, &rep);
    }
    default:
        /* A kind this build does not know: UNSUPPORTED stops the group (W127). PROTO would be a verdict the log
         * advances past, and this member would differ from one that applied it. */
        return EFS_ERR_UNSUPPORTED;
    }
}

/* For a reduce record on an op-id window: 1 and the window's pending row without this transaction's entry. 0 for any
 * other record. PROTO when the row holds no entry for it: the record and the entry leave together. */
static int opid_pend_without(struct efs_kv *kv, const uint8_t *key, uint32_t klen, struct opid_pend *l)
{
    uint8_t window[KEY_MAX];
    uint32_t wl = 0;

    if (efs_kv_key_unwrap(key, klen - EFS_TXN_ID_LEN, window, &wl) != EFS_OK || wl < 3 ||
        window[2] != EFS_KV_KIND_OPID)
        return 0;
    int rc = opid_pend_get(kv, window, wl, l);
    if (rc != EFS_OK)
        return rc;
    return opid_pend_remove(l, key + klen - EFS_TXN_ID_LEN) ? 1 : EFS_ERR_PROTO;
}

struct drop_acc {
    struct efs_txid t;
    uint32_t shard;
    struct efs_kv_item it[EFS_TXN_DROP_ITEMS];
    uint8_t keys[EFS_TXN_DROP_ITEMS][KEY_MAX];
    uint32_t n;
    int more; /* the page is full: delete it and scan again */
    int rc;
    struct efs_kv *kv;
    struct opid_pend pend; /* at most one receipt a page */
    int pend_used;
};

static int drop_add(struct drop_acc *a, const uint8_t *key, uint32_t klen)
{
    if (a->n >= EFS_TXN_DROP_ITEMS) {
        a->more = 1;
        return 1;
    }
    memcpy(a->keys[a->n], key, klen);
    a->it[a->n].op = EFS_KV_DEL;
    a->it[a->n].key = a->keys[a->n];
    a->it[a->n].klen = klen;
    a->n++;
    return 0;
}

static int drop_cb(void *user, const uint8_t *key, uint32_t klen,
                   const uint8_t *val, uint32_t vlen)
{
    struct drop_acc *a = user;
    struct efs_txid have;

    if (klen < 3 || key_shard(key) != a->shard)
        return 0;
    if (key[2] == EFS_KV_KIND_INTENT) {
        if (parse_excl(val, vlen, &have, NULL, NULL, NULL, NULL) != EFS_OK)
            return 0;
        if (!same_txid(have.bytes, &a->t))
            return 0;
        return drop_add(a, key, klen);
    }
    if (key[2] == EFS_KV_KIND_GUARD || key[2] == EFS_KV_KIND_REDUCE) {
        struct opid_pend l;
        int pending = 0;

        if (klen < 16 || memcmp(key + klen - 16, a->t.bytes, 16) != 0)
            return 0;
        if (key[2] == EFS_KV_KIND_REDUCE)
            pending = opid_pend_without(a->kv, key, klen, &l);
        if (pending < 0) {
            a->rc = efs_kv_decode_result(a->kv, key, klen, pending);
            return 1;
        }
        if (!pending)
            return drop_add(a, key, klen);
        /* A receipt and its pending entry leave in one batch. */
        if (a->pend_used || a->n + 2u > EFS_TXN_DROP_ITEMS) {
            a->more = 1;
            return 1;
        }
        a->pend = l;
        a->pend_used = 1;
        drop_add(a, key, klen);
        drop_add(a, a->pend.key, a->pend.klen);
        if (a->pend.n) {
            struct efs_kv_item *it = &a->it[a->n - 1u];
            it->op = EFS_KV_PUT;
            it->val = a->pend.val;
            it->vlen = a->pend.n * OPID_PEND_ENTRY;
        }
        return 0;
    }
    if (key[2] == EFS_KV_KIND_PUB_STAGE) {
        if (parse_parts_txid(val, vlen, &have, NULL, NULL) != EFS_OK ||
            !same_txid(have.bytes, &a->t))
            return 0;
        return drop_add(a, key, klen);
    }
    return 0;
}

/* The transaction records of one shard live under exactly four key kinds
 * (W77 staged publications are the fourth). Visit those prefixes, never
 * the whole shard: a 2-byte shard scan
 * walks every inode, dentry, chunk and lane key the shard holds (and every
 * tombstone the LSM has not compacted yet) through the full segment merge,
 * under the KV lock and the apply lock. On the mount root's shard that was
 * 0.7–1.1 s per RESOLVE (Sep 21, results/measure/20260921-202253-w8-root-srv),
 * long enough for the 400 ms apply wait to return BUSY and for the client to
 * retry a committed UNLINK into ENOENT. */
static int txn_scan_kinds(struct efs_kv *kv, uint32_t shard,
                          int (*cb)(void *user, const uint8_t *key,
                                    uint32_t klen, const uint8_t *val,
                                    uint32_t vlen),
                          void *user)
{
    static const uint8_t kinds[4] = { EFS_KV_KIND_INTENT, EFS_KV_KIND_GUARD,
                                      EFS_KV_KIND_REDUCE, EFS_KV_KIND_PUB_STAGE };
    uint8_t pref[3];
    int i, rc;

    pref[0] = (uint8_t)(shard >> 8);
    pref[1] = (uint8_t)shard;
    for (i = 0; i < 4; i++) {
        pref[2] = kinds[i];
        rc = efs_kv_scan_prefix(kv, pref, 3, cb, user);
        if (rc != EFS_OK)
            return rc;
    }
    return EFS_OK;
}

int efs_txn_drop(struct efs_kv *kv, const struct efs_txid *t, uint32_t shard)
{
    struct drop_acc *a;
    int rc;

    if (!kv || !t)
        return EFS_ERR_INVAL;
    /* Heap: with a receipt's pending row it outgrows this thread's frame limit. NOMEM retries the apply. */
    a = calloc(1, sizeof(*a));
    if (!a)
        return EFS_ERR_NOMEM;
    a->t = *t;
    a->shard = shard;
    a->kv = kv;
    /* K199: a shard can hold more of one transaction's records than a page (a chunk stage each, up to
     * EFS_PUB_STAGE_RESOLVE_MAX). Each page is deleted before the next scan; in an apply scope all pages commit
     * with the entry. */
    do {
        a->n = 0;
        a->more = 0;
        a->pend_used = 0;
        rc = txn_scan_kinds(kv, shard, drop_cb, a);
        if (a->rc != EFS_OK) {
            rc = a->rc;
            break;
        }
        if (rc != EFS_OK && !a->more)
            break;
        rc = a->n ? efs_kv_batch(kv, a->it, a->n) : EFS_OK;
    } while (rc == EFS_OK && a->more);
    free(a);
    return rc;
}

uint64_t efs_txid_ns(const struct efs_txid *t)
{
    uint64_t v = 0;

    if (t)
        memcpy(&v, t->bytes, 8); /* host order, as the host mints it */
    return v;
}

/* Live record: [dec:1][n:1][shard:4 BE]*n. Retired: [dec:1][retire_ns:8].
 * Per-shard reclaim state: [floor:8 BE] or [floor:8][cursor txid:16]. */
#define DEC_RETIRED_LEN 9u
#define DEC_STATE_MAX 24u

static int dec_keys(uint32_t coord_shard, const struct efs_txid *t,
                    uint8_t *live, uint32_t *ll, uint8_t *ret, uint32_t *rl)
{
    int rc = efs_kv_key_decision(coord_shard, t->bytes, live, ll);

    if (rc != EFS_OK)
        return rc;
    return efs_kv_key_decision_retired(coord_shard, t->bytes, ret, rl);
}

/* Fetch one decision record. *vlen is the stored size on success. */
static int dec_fetch(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                     uint8_t *val, uint32_t *vlen)
{
    int rc = efs_kv_get(kv, key, klen, val, vlen);

    if (rc != EFS_OK)
        return rc;
    if (*vlen < 1 || (val[0] != EFS_TXN_COMMIT && val[0] != EFS_TXN_ABORT))
        return EFS_ERR_PROTO;
    return EFS_OK;
}

/* Reclaim state of one coordinator shard. Absent = floor 0, no cursor. */
static int dec_state(struct efs_kv *kv, uint32_t shard, uint64_t *floor,
                     uint8_t cursor[16], int *have_cursor)
{
    uint8_t key[KEY_MAX], val[DEC_STATE_MAX];
    uint32_t kl = 0, n = sizeof(val);
    int rc = efs_kv_key_decision_cursor(shard, key, &kl);

    *floor = 0;
    *have_cursor = 0;
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_get(kv, key, kl, val, &n);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    if (rc != EFS_OK)
        return rc;
    if (n != 8 && n != DEC_STATE_MAX)
        return EFS_ERR_PROTO;
    *floor = rd64(val);
    if (n == DEC_STATE_MAX) {
        memcpy(cursor, val + 8, 16);
        *have_cursor = 1;
    }
    return EFS_OK;
}

/* Verdict of T: live record, then the retired tombstone, then the floor.
 * An absent decision whose txid is not newer than the shard's reclaim
 * floor may have been reclaimed: it is unknown (STALE), never undecided. */
static int dec_lookup(struct efs_kv *kv, uint32_t coord_shard,
                      const struct efs_txid *t, int *decision)
{
    uint8_t lk[KEY_MAX], rk[KEY_MAX], val[EFS_TXN_DECISION_LIVE_MAX], cur[16];
    uint32_t ll = 0, rl = 0, n = sizeof(val);
    uint64_t floor = 0;
    int rc, have;

    rc = dec_keys(coord_shard, t, lk, &ll, rk, &rl);
    if (rc != EFS_OK)
        return rc;
    rc = dec_fetch(kv, lk, ll, val, &n);
    if (rc == EFS_ERR_NOT_FOUND) {
        n = sizeof(val);
        rc = dec_fetch(kv, rk, rl, val, &n);
    }
    if (rc == EFS_ERR_NOT_FOUND) {
        rc = dec_state(kv, coord_shard, &floor, cur, &have);
        if (rc != EFS_OK)
            return rc;
        return efs_txid_ns(t) <= floor ? EFS_ERR_STALE : EFS_ERR_NOT_FOUND;
    }
    if (rc != EFS_OK)
        return rc;
    *decision = val[0];
    return EFS_OK;
}

int efs_txn_decide(struct efs_kv *kv, uint32_t coord_shard,
                   const struct efs_txid *t, int decision)
{
    return efs_txn_decide_parts(kv, coord_shard, t, NULL, decision);
}

int efs_txn_decision_item(struct efs_kv *kv, uint32_t coord_shard,
                         const struct efs_txid *t,
                         const struct efs_txn_parts *parts, int decision,
                         struct efs_kv_item *it, uint8_t *key, uint8_t *val,
                         int *present)
{
    uint32_t klen = 0, n = 0, i;
    int rc;

    if (!kv || !t || !it || !key || !val || !present ||
        (decision != EFS_TXN_COMMIT && decision != EFS_TXN_ABORT))
        return EFS_ERR_INVAL;
    if (parts && parts->n > EFS_TXN_MAX_PART)
        return EFS_ERR_INVAL;
    *present = 0;
    rc = dec_lookup(kv, coord_shard, t, present);
    if (rc == EFS_OK)
        return EFS_OK; /* already decided: *present is the verdict, no item */
    *present = 0;
    if (rc != EFS_ERR_NOT_FOUND)
        return rc; /* STALE: a reclaimed verdict is never re-minted */
    rc = efs_kv_key_decision(coord_shard, t->bytes, key, &klen);
    if (rc != EFS_OK)
        return rc;
    val[n++] = (uint8_t)decision;
    val[n++] = parts ? parts->n : 0;
    for (i = 0; parts && i < parts->n; i++) {
        efs_store_be32(val + n, parts->shard[i]);
        n += 4;
    }
    *it = (struct efs_kv_item){EFS_KV_PUT, key, klen, val, n};
    return EFS_OK;
}

int efs_txn_decide_parts(struct efs_kv *kv, uint32_t coord_shard,
                         const struct efs_txid *t,
                         const struct efs_txn_parts *parts, int decision)
{
    uint8_t key[KEY_MAX], val[EFS_TXN_DECISION_LIVE_MAX];
    struct efs_kv_item it;
    int rc, have;

    rc = efs_txn_decision_item(kv, coord_shard, t, parts, decision, &it, key, val, &have);
    if (rc != EFS_OK)
        return rc;
    if (have)
        return have == decision ? EFS_OK : EFS_ERR_PROTO;
    return efs_kv_put(kv, it.key, it.klen, it.val, it.vlen);
}

int efs_txn_decision_get(struct efs_kv *kv, uint32_t coord_shard,
                         const struct efs_txid *t, int *decision)
{
    if (!kv || !t || !decision)
        return EFS_ERR_INVAL;
    return dec_lookup(kv, coord_shard, t, decision);
}

/* Reclaim accumulator: the tombstones visited from the cursor. */
struct retire_acc {
    uint64_t now_ns, floor;
    uint32_t shard;
    uint32_t visited, expired;
    uint8_t last[16];
    uint8_t keys[EFS_TXN_RETIRE_SCAN][KEY_MAX];
    uint32_t klen[EFS_TXN_RETIRE_SCAN];
};

static int retire_cb(void *user, const uint8_t *key, uint32_t klen,
                     const uint8_t *val, uint32_t vlen)
{
    struct retire_acc *a = user;
    struct efs_txid t;
    uint64_t retired_at;

    if (klen != 19 || key_shard(key) != a->shard ||
        key[2] != EFS_KV_KIND_DECISION_RETIRED)
        return 0;
    if (a->visited >= EFS_TXN_RETIRE_SCAN)
        return 1;
    a->visited++;
    memcpy(a->last, key + 3, 16);
    if (vlen != DEC_RETIRED_LEN)
        return 0; /* not ours to reinterpret; left for inspection */
    retired_at = rd64(val + 1);
    if (a->now_ns >= retired_at &&
        a->now_ns - retired_at >= EFS_TXN_DECISION_RETAIN_NS) {
        memcpy(a->keys[a->expired], key, klen);
        a->klen[a->expired] = klen;
        a->expired++;
        memcpy(t.bytes, key + 3, 16);
        if (efs_txid_ns(&t) > a->floor)
            a->floor = efs_txid_ns(&t);
    }
    return 0;
}

int efs_txn_retire(struct efs_kv *kv, uint32_t coord_shard,
                   const struct efs_txid *t, uint64_t now_ns)
{
    struct retire_acc *a;
    struct efs_kv_item it[EFS_TXN_RETIRE_SCAN + 3];
    uint8_t lk[KEY_MAX], rk[KEY_MAX], ck[KEY_MAX], sk[KEY_MAX], pref[3];
    uint8_t live[EFS_TXN_DECISION_LIVE_MAX], tomb[DEC_RETIRED_LEN];
    uint8_t cur[16], state[DEC_STATE_MAX];
    uint32_t ll = 0, rl = 0, cl = 0, sl = 0, n = sizeof(live), i, ni = 0, stn;
    uint64_t floor = 0;
    int rc, have_cursor = 0, more;

    if (!kv || !t)
        return EFS_ERR_INVAL;
    rc = dec_keys(coord_shard, t, lk, &ll, rk, &rl);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_key_decision_cursor(coord_shard, ck, &cl);
    if (rc != EFS_OK)
        return rc;
    /* 1. Live -> retired tombstone carrying the verdict. */
    rc = dec_fetch(kv, lk, ll, live, &n);
    if (rc == EFS_OK) {
        tomb[0] = live[0];
        be64(tomb + 1, now_ns);
        it[ni].op = EFS_KV_DEL; it[ni].key = lk; it[ni].klen = ll; ni++;
        it[ni].op = EFS_KV_PUT; it[ni].key = rk; it[ni].klen = rl;
        it[ni].val = tomb; it[ni].vlen = sizeof(tomb); ni++;
    } else if (rc == EFS_ERR_NOT_FOUND) {
        n = sizeof(live);
        rc = dec_fetch(kv, rk, rl, live, &n);
        if (rc != EFS_OK)
            return rc; /* NOT_FOUND: nothing to retire, nothing minted */
    } else {
        return rc;
    }
    /* 2. Reclaim a bounded window of expired tombstones from the cursor. */
    rc = dec_state(kv, coord_shard, &floor, cur, &have_cursor);
    if (rc != EFS_OK)
        return rc;
    a = calloc(1, sizeof(*a));
    if (!a)
        return EFS_ERR_NOMEM;
    a->now_ns = now_ns;
    a->floor = floor;
    a->shard = coord_shard;
    pref[0] = (uint8_t)(coord_shard >> 8);
    pref[1] = (uint8_t)coord_shard;
    pref[2] = EFS_KV_KIND_DECISION_RETIRED;
    if (have_cursor)
        rc = efs_kv_key_decision_retired(coord_shard, cur, sk, &sl);
    if (rc == EFS_OK)
        rc = efs_kv_scan_from(kv, pref, 3, have_cursor ? sk : NULL,
                              have_cursor ? sl : 0, retire_cb, a);
    if (rc != EFS_OK && rc != 1) {
        free(a);
        return rc;
    }
    for (i = 0; i < a->expired; i++) {
        it[ni].op = EFS_KV_DEL; it[ni].key = a->keys[i]; it[ni].klen = a->klen[i];
        ni++;
    }
    /* 3. A full window resumes after its last key (that key itself may be
     * revisited if it was kept: scan_from is inclusive, and a kept key is
     * one of at most RETIRE_SCAN). A short window reached the end of the
     * prefix and wraps to the start. The floor only grows. */
    more = a->visited >= EFS_TXN_RETIRE_SCAN;
    if (more || have_cursor || a->floor != floor) {
        be64(state, a->floor);
        stn = 8;
        if (more) {
            memcpy(state + 8, a->last, 16);
            stn = DEC_STATE_MAX;
        }
        it[ni].op = EFS_KV_PUT; it[ni].key = ck; it[ni].klen = cl;
        it[ni].val = state; it[ni].vlen = stn; ni++;
    }
    rc = ni ? efs_kv_batch(kv, it, ni) : EFS_OK;
    free(a);
    return rc;
}

/* Counting accumulator (efs_txn_decision_count). */
struct dscan_acc {
    uint32_t shard;
    uint32_t live, retired;
};

static int dscan_cb(void *user, const uint8_t *key, uint32_t klen,
                    const uint8_t *val, uint32_t vlen)
{
    struct dscan_acc *a = user;

    (void)val;
    (void)vlen;
    if (klen != 19 || key_shard(key) != a->shard)
        return 0;
    if (key[2] == EFS_KV_KIND_DECISION_RETIRED)
        a->retired++;
    else if (key[2] == EFS_KV_KIND_DECISION)
        a->live++;
    return 0;
}

/* One page of the resumable live-decision scan (R2). Every key the
 * callback is handed is consumed: it becomes the resume point, whether it
 * was returned, skipped as malformed, or not this shard's. */
struct dpage_acc {
    uint32_t shard;
    struct efs_txn_decision_rec *out;
    uint32_t cap, n, work, visited, live;
    uint8_t last[KEY_MAX];
    uint32_t last_len;
};

static int dpage_cb(void *user, const uint8_t *key, uint32_t klen,
                    const uint8_t *val, uint32_t vlen)
{
    struct dpage_acc *a = user;
    struct efs_txn_decision_rec *r;
    uint32_t i;

    if (klen > KEY_MAX)
        return EFS_ERR_PROTO;
    memcpy(a->last, key, klen);
    a->last_len = klen;
    a->visited++;
    if (klen == 19 && key_shard(key) == a->shard && key[2] == EFS_KV_KIND_DECISION) {
        a->live++;
        if (vlen >= 2 && (val[0] == EFS_TXN_COMMIT || val[0] == EFS_TXN_ABORT) &&
            val[1] <= EFS_TXN_MAX_PART && vlen == 2u + 4u * val[1]) {
            r = &a->out[a->n++];
            memset(r, 0, sizeof(*r));
            memcpy(r->t.bytes, key + 3, 16);
            r->decision = val[0];
            r->parts.n = val[1];
            for (i = 0; i < r->parts.n; i++)
                r->parts.shard[i] = efs_load_be32(val + 2 + 4 * i);
        }
    }
    return a->visited >= a->work || a->n >= a->cap;
}

int efs_txn_scan_decisions(struct efs_kv *kv, uint32_t shard,
                           struct efs_txn_decision_scan *sc, uint32_t work,
                           struct efs_txn_decision_rec *out, uint32_t cap,
                           uint32_t *n, struct efs_txn_decision_page *pg)
{
    struct dpage_acc *a;
    uint8_t pref[3], start[KEY_MAX + 1], resume[EFS_KV_KEY_MAX];
    uint32_t slen, rlen = 0;
    int rc, from_start;

    if (!kv || !sc || !out || !n || cap == 0 || work < 2 ||
        sc->cursor_len > sizeof(sc->cursor))
        return EFS_ERR_INVAL;
    *n = 0;
    if (pg)
        memset(pg, 0, sizeof(*pg));
    a = calloc(1, sizeof(*a));
    if (!a)
        return EFS_ERR_NOMEM;
    a->shard = shard;
    a->out = out;
    a->cap = cap;
    a->work = work;
    pref[0] = (uint8_t)(shard >> 8);
    pref[1] = (uint8_t)shard;
    pref[2] = EFS_KV_KIND_DECISION;
    /* Strictly after the cursor: its key followed by a zero byte. */
    from_start = sc->cursor_len == 0;
    slen = from_start ? 0 : sc->cursor_len + 1;
    memcpy(start, sc->cursor, sc->cursor_len);
    start[sc->cursor_len] = 0;
    /* The work bound counts merged keys including LSM tombstones (every
     * retired decision leaves one in this prefix); the callback bounds the
     * visited keys on any store. */
    rc = efs_kv_lsm_scan_work(kv, pref, 3, slen ? start : NULL, slen, work,
                              dpage_cb, a, resume, &rlen);
    if (rc < 0)
        goto out;
    if (rc == 1 && (rlen || a->last_len)) {
        /* Stopped (work bound or page full): resume after the last key
         * consumed. A work stop's own cursor is at or past the callback's. */
        if (rlen) {
            memcpy(sc->cursor, resume, rlen);
            sc->cursor_len = rlen;
        } else {
            memcpy(sc->cursor, a->last, a->last_len);
            sc->cursor_len = a->last_len;
        }
    } else {
        /* End of the prefix: the next call starts over. */
        sc->cursor_len = 0;
        sc->wraps++;
        if (pg)
            pg->complete = from_start;
    }
    sc->visited += a->visited;
    *n = a->n;
    if (pg) {
        pg->live = a->live;
        pg->visited = a->visited;
        pg->from_start = from_start;
    }
    rc = EFS_OK;
out:
    free(a);
    return rc;
}

int efs_txn_decision_count(struct efs_kv *kv, uint32_t shard,
                           uint32_t *live, uint32_t *retired)
{
    struct dscan_acc a;
    uint8_t pref[3];
    int rc;

    if (!kv)
        return EFS_ERR_INVAL;
    memset(&a, 0, sizeof(a));
    a.shard = shard;
    pref[0] = (uint8_t)(shard >> 8);
    pref[1] = (uint8_t)shard;
    pref[2] = EFS_KV_KIND_DECISION;
    rc = efs_kv_scan_prefix(kv, pref, 3, dscan_cb, &a);
    if (rc == EFS_OK) {
        pref[2] = EFS_KV_KIND_DECISION_RETIRED;
        rc = efs_kv_scan_prefix(kv, pref, 3, dscan_cb, &a);
    }
    if (live)
        *live = a.live;
    if (retired)
        *retired = a.retired;
    return rc;
}

static int ask_coord(efs_txn_coord_fn coord, void *ctx, const struct efs_txid *t,
                     const struct efs_txn_parts *p, int *dec)
{
    uint32_t sh;
    int rc;

    sh = efs_txn_coordinator(t, p);
    rc = coord(ctx, t, sh, dec);
    if (rc == EFS_ERR_NOT_FOUND) {
        *dec = EFS_TXN_UNDECIDED;
        return EFS_OK;
    }
    /* STALE: a retired-and-reclaimed decision is unknown, not undecided: the
     * record this reader met is a stale view of a resolved transaction. The
     * caller reads again or answers BUSY; never the old value. */
    if (rc != EFS_OK)
        return (rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY ||
                rc == EFS_ERR_STALE) ? rc : EFS_ERR_IO;
    return EFS_OK;
}

static int decide_visible(efs_txn_coord_fn coord, void *ctx,
                          const struct efs_txid *t, const struct efs_txn_parts *p,
                          int *dec)
{
    int rc;

    rc = ask_coord(coord, ctx, t, p, dec);
    if (rc != EFS_OK)
        return rc;
    if (*dec != EFS_TXN_UNDECIDED)
        return EFS_OK;
    /* Re-check before returning the old value (I17 spanning a decision). */
    return ask_coord(coord, ctx, t, p, dec);
}

static void pend_add(struct efs_txn_pending *p, const struct efs_txid *t,
                       const struct efs_txn_parts *parts);

int efs_txn_read_ex(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                    efs_txn_coord_fn coord, void *ctx, uint8_t *val,
                    uint32_t *vlen, struct efs_txn_pending *pend)
{
    uint8_t ik[KEY_MAX], buf[VAL_MAX];
    uint32_t il = 0, bl = VAL_MAX, nv = 0;
    struct efs_txid t;
    struct efs_txn_parts p;
    const uint8_t *nvp = NULL;
    int op = 0, dec = 0, rc;

    if (!kv || !key || !coord || !vlen)
        return EFS_ERR_INVAL;
    rc = efs_kv_key_intent(key, klen, ik, &il);
    if (rc != EFS_OK)
        return rc;
    int intent;
    rc = efs_kv_lsm_get_first(kv, ik, il, buf, &bl, key, klen, val, vlen, &intent);
    if (rc != EFS_OK || !intent)
        return rc;
    /* The intent is a copy. No read lock spans a coordinator call. */
    rc = parse_excl(buf, bl, &t, &p, &op, &nvp, &nv);
    if (rc != EFS_OK)
        return rc;
    rc = decide_visible(coord, ctx, &t, &p, &dec);
    if (rc != EFS_OK)
        return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;
    if (dec == EFS_TXN_UNDECIDED)
        pend_add(pend, &t, &p);
    if (dec == EFS_TXN_COMMIT) {
        if (op == EFS_TXN_DEL)
            return EFS_ERR_NOT_FOUND;
        if (nv > *vlen) {
            *vlen = nv;
            return EFS_ERR_INVAL;
        }
        if (nv && val)
            memcpy(val, nvp, nv);
        *vlen = nv;
        return EFS_OK;
    }
    return efs_kv_get(kv, key, klen, val, vlen);
}

int efs_txn_read(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                 efs_txn_coord_fn coord, void *ctx, uint8_t *val, uint32_t *vlen)
{
    return efs_txn_read_ex(kv, key, klen, coord, ctx, val, vlen, NULL);
}

/* The records one reduce scan met: their values back to back. */
struct red_acc {
    uint8_t *buf; /* first[] until it outgrows it */
    uint32_t len, cap;
    int rc;
    uint8_t first[1024];
};

static void pend_add(struct efs_txn_pending *p, const struct efs_txid *t,
                     const struct efs_txn_parts *parts)
{
    uint8_t i;

    if (!p)
        return;
    for (i = 0; i < p->n; i++)
        if (memcmp(p->txid[i].bytes, t->bytes, EFS_TXN_ID_LEN) == 0)
            return; /* one transaction can hold intents on several lanes */
    if (p->n >= EFS_TXN_MAX_PENDING) {
        p->overflow = 1;
        return;
    }
    p->txid[p->n] = *t;
    p->parts[p->n] = *parts;
    p->n++;
}

void efs_txn_pending_note(struct efs_txn_pending *pend, const struct efs_txid *t,
                          const struct efs_txn_parts *parts)
{
    if (t && parts)
        pend_add(pend, t, parts);
}

int efs_txn_pending_recheck(const struct efs_txn_pending *pend,
                            efs_txn_coord_fn coord, void *ctx, int *moved)
{
    uint8_t i;
    int dec, rc;

    if (!coord || !moved)
        return EFS_ERR_INVAL;
    *moved = 0;
    if (!pend)
        return EFS_OK;
    if (pend->overflow) {
        *moved = 1;
        return EFS_OK;
    }
    for (i = 0; i < pend->n; i++) {
        rc = ask_coord(coord, ctx, &pend->txid[i], &pend->parts[i], &dec);
        if (rc != EFS_OK) /* unreachable authority is never "absent" (I9) */
            return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;
        if (dec != EFS_TXN_UNDECIDED) {
            *moved = 1;
            return EFS_OK;
        }
    }
    return EFS_OK;
}

/* [txid][parts][reduce payload]: the record's length, 0 for any other shape. */
static uint32_t red_record(const uint8_t *val, uint32_t vlen, struct efs_txid *t,
                           struct efs_txn_parts *p)
{
    uint32_t used = 0;

    if (parse_parts_txid(val, vlen, t, p, &used) != EFS_OK ||
        16 + used + EFS_TXN_REDUCE_WIRE > vlen)
        return 0;
    return 16 + used + EFS_TXN_REDUCE_WIRE;
}

/* Copies only. The scan holds the KV read section, which apply needs and the
 * coordinator's authority may wait on apply, so nothing asks here (K175). */
static int red_cb(void *user, const uint8_t *key, uint32_t klen,
                  const uint8_t *val, uint32_t vlen)
{
    struct red_acc *a = user;
    struct efs_txid t;
    struct efs_txn_parts p;

    (void)key;
    (void)klen;
    if (!vlen || red_record(val, vlen, &t, &p) != vlen)
        return 0;
    if (vlen > EFS_TXN_RED_COLLECT_MAX - a->len) {
        a->rc = EFS_ERR_BUSY;
        return 1;
    }
    if (vlen > a->cap - a->len) {
        uint32_t cap = 2 * a->cap; /* a record is smaller than first[] */
        uint8_t *grown = realloc(a->buf == a->first ? NULL : a->buf, cap);

        if (!grown) {
            a->rc = EFS_ERR_NOMEM;
            return 1;
        }
        if (a->buf == a->first)
            memcpy(grown, a->first, a->len);
        a->buf = grown;
        a->cap = cap;
    }
    memcpy(a->buf + a->len, val, vlen);
    a->len += vlen;
    return 0;
}

/* The decisions of the collected records, in scan order, with no view held. A
 * copy may have been resolved since. Its decision then still answers, and a
 * COMMIT moved the lane's seq; or the decision is already reclaimed, and a
 * caller with `pend` is told to read again (an ABORT moves no seq). Without
 * `pend` that read is BUSY. */
static int red_fold(const struct red_acc *a, efs_txn_coord_fn coord, void *ctx,
                    struct efs_txn_reduce *out, struct efs_txn_pending *pend)
{
    uint32_t off, n;

    for (off = 0; off < a->len; off += n) {
        struct efs_txid t;
        struct efs_txn_parts p;
        const uint8_t *pay;
        int dec = 0, rc;

        n = red_record(a->buf + off, a->len - off, &t, &p);
        if (!n)
            return EFS_ERR_PROTO; /* not reached: red_cb copied whole records */
        rc = decide_visible(coord, ctx, &t, &p, &dec);
        if (rc == EFS_ERR_STALE && pend) {
            pend->overflow = 1; /* the recheck reports moved */
            return EFS_OK;
        }
        if (rc != EFS_OK)
            return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;
        if (dec == EFS_TXN_UNDECIDED)
            pend_add(pend, &t, &p);
        if (dec != EFS_TXN_COMMIT)
            continue;
        pay = a->buf + off + n - EFS_TXN_REDUCE_WIRE;
        if (rd64(pay) > out->max_mtime)
            out->max_mtime = rd64(pay);
        if (rd64(pay + 8) > out->max_ctime)
            out->max_ctime = rd64(pay + 8);
        if (rd64(pay + 16) > out->mtime_gen)
            out->mtime_gen = rd64(pay + 16);
    }
    return EFS_OK;
}

int efs_txn_reduce_read(struct efs_kv *kv, const uint8_t *lane_key, uint32_t klen,
                        efs_txn_coord_fn coord, void *ctx,
                        struct efs_txn_reduce *out)
{
    return efs_txn_reduce_read_ex(kv, lane_key, klen, coord, ctx, out, NULL);
}

int efs_txn_reduce_read_ex(struct efs_kv *kv, const uint8_t *lane_key,
                           uint32_t klen, efs_txn_coord_fn coord, void *ctx,
                           struct efs_txn_reduce *out,
                           struct efs_txn_pending *pend)
{
    uint8_t buf[VAL_MAX];
    uint32_t n = sizeof(buf);
    int value_rc;

    return efs_txn_reduce_read_value_ex(kv, lane_key, klen, coord, ctx, out,
                                        pend, buf, &n, &value_rc);
}

/* A read refused at EFS_TXN_RED_COLLECT_MAX: said at most once a second, with
 * the count since start. */
static void red_over_note(uint32_t shard)
{
    static uint64_t hits, said;
    struct timespec ts = {0};
    uint64_t n = __atomic_add_fetch(&hits, 1, __ATOMIC_RELAXED), sec;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    sec = (uint64_t)ts.tv_sec + 1;
    if (__atomic_exchange_n(&said, sec, __ATOMIC_RELAXED) != sec)
        efs_telemetry_log(0, "reduce-collect-over shard=%u cap=%u read=BUSY "
                          "since_start=%llu\n", shard, EFS_TXN_RED_COLLECT_MAX,
                          (unsigned long long)n);
}

int efs_txn_reduce_read_value_ex(struct efs_kv *kv, const uint8_t *lane_key,
                                 uint32_t klen, efs_txn_coord_fn coord, void *ctx,
                                 struct efs_txn_reduce *out,
                                 struct efs_txn_pending *pend, uint8_t *val,
                                 uint32_t *vlen, int *value_rc)
{
    uint8_t pref[KEY_MAX];
    uint32_t pl = 0;
    struct red_acc a;
    int rc;

    if (!kv || !lane_key || !coord || !out || !val || !vlen || !value_rc)
        return EFS_ERR_INVAL;
    memset(out, 0, sizeof(*out));
    /* Only the leading reduce triple is this layer's business; the lane's
     * owner keeps its own fields after it. The buffer has to fit the WHOLE
     * record even so, because a short buffer is a hard error rather than a
     * truncated read — sizing it to the triple would make every materialized
     * lane unreadable. */
    rc = efs_txn_read_ex(kv, lane_key, klen, coord, ctx, val, vlen, pend);
    *value_rc = rc;
    if (rc == EFS_OK && *vlen >= 24) {
        out->max_end = rd64(val);
        out->max_mtime = rd64(val + 8);
        out->max_ctime = rd64(val + 16);
        if (*vlen >= 48)
            out->mtime_gen = rd64(val + 40);
    } else if (rc != EFS_ERR_NOT_FOUND && rc != EFS_OK) {
        return rc;
    }
    if (rc == EFS_ERR_NOT_FOUND)
        *vlen = 0;
    rc = efs_kv_key_reduce_prefix(lane_key, klen, pref, &pl);
    if (rc != EFS_OK)
        return rc;
    a.buf = a.first;
    a.len = 0;
    a.cap = sizeof(a.first);
    a.rc = EFS_OK;
    rc = efs_kv_scan_prefix(kv, pref, pl, red_cb, &a);
    if (a.rc == EFS_ERR_BUSY)
        red_over_note(key_shard(lane_key)); /* after the scan: no view held */
    if (a.rc != EFS_OK)
        rc = a.rc;
    if (rc == EFS_OK)
        rc = red_fold(&a, coord, ctx, out, pend);
    if (a.buf != a.first)
        free(a.buf);
    return rc;
}

/* K199: every item of one RESOLVE goes into one batch, however many records the transaction left on the shard. The
 * first EFS_TXN_RESOLVE_BLOCK items live in the accumulator; further blocks come from the heap and never move, so
 * the items' key and value pointers stay good. */
struct res_slot {
    uint8_t key[KEY_MAX];
    uint8_t val[VAL_MAX];
};

#define RES_BLOCKS ((EFS_KV_APPLY_KEYS + EFS_TXN_RESOLVE_BLOCK - 1u) / EFS_TXN_RESOLVE_BLOCK)

struct res_acc {
    struct efs_kv *kv;
    struct efs_txid t;
    uint32_t shard;
    int decision;
    struct efs_kv_item *it; /* first_it until the batch grows */
    uint32_t cap;
    uint32_t n;
    int rc; /* sticky: NOMEM is retried; TXN_FULL and TXN_VALUE never apply */
    struct res_slot *more[RES_BLOCKS - 1u]; /* filled in order */
    struct opid_pend pend; /* res_cb's scratch, off its stack; res_add_* copies out of it */
    struct efs_kv_item first_it[EFS_TXN_RESOLVE_BLOCK];
    struct res_slot first[EFS_TXN_RESOLVE_BLOCK]; /* last: an ordinary RESOLVE touches the head of it only */
};

static struct res_slot *res_slot(struct res_acc *a, uint32_t i)
{
    return i < EFS_TXN_RESOLVE_BLOCK ? &a->first[i]
        : &a->more[i / EFS_TXN_RESOLVE_BLOCK - 1u][i % EFS_TXN_RESOLVE_BLOCK];
}

/* The next item with its key copied in, or NULL with a->rc set. */
static struct efs_kv_item *res_add(struct res_acc *a, int op, const uint8_t *key,
                                   uint32_t klen)
{
    uint32_t n = a->n, block = n / EFS_TXN_RESOLVE_BLOCK;
    struct res_slot *slot;

    if (a->rc != EFS_OK)
        return NULL;
    if (n == EFS_KV_APPLY_KEYS) {
        a->rc = EFS_ERR_TXN_FULL;
        return NULL;
    }
    if (n == a->cap) {
        struct efs_kv_item *it = calloc(2u * (size_t)n, sizeof(*it));

        if (!it) {
            a->rc = EFS_ERR_NOMEM;
            return NULL;
        }
        memcpy(it, a->it, n * sizeof(*it));
        if (a->it != a->first_it)
            free(a->it);
        a->it = it;
        a->cap = 2u * n;
    }
    if (block && !a->more[block - 1u]) {
        a->more[block - 1u] = calloc(EFS_TXN_RESOLVE_BLOCK, sizeof(*slot));
        if (!a->more[block - 1u]) {
            a->rc = EFS_ERR_NOMEM;
            return NULL;
        }
    }
    slot = res_slot(a, n);
    memcpy(slot->key, key, klen);
    a->it[n] = (struct efs_kv_item){op, slot->key, klen, NULL, 0}; /* the whole item: first_it is not zeroed */
    a->n++;
    return &a->it[n];
}

static int res_add_del(struct res_acc *a, const uint8_t *key, uint32_t klen)
{
    return res_add(a, EFS_KV_DEL, key, klen) ? 0 : 1;
}

static int res_add_put(struct res_acc *a, const uint8_t *key, uint32_t klen,
                       const uint8_t *val, uint32_t vlen)
{
    struct efs_kv_item *it;
    struct res_slot *slot;

    if (vlen > VAL_MAX) {
        a->rc = EFS_ERR_TXN_VALUE;
        return 1;
    }
    it = res_add(a, EFS_KV_PUT, key, klen);
    if (!it)
        return 1;
    slot = res_slot(a, a->n - 1u);
    memcpy(slot->val, val, vlen);
    if (klen >= 3 && key[2] == EFS_KV_KIND_INODE &&
        vlen >= EFS_META_INO_BYTES && val[56] == EFS_META_LAYOUT_SPLITTING)
        efs_dir_spread_note(rd64(val));
    it->val = slot->val;
    it->vlen = vlen;
    if (klen >= 3 && key[2] == EFS_KV_KIND_INODE) {
        struct efs_meta_row row;
        if (efs_meta_unpack_inode(val, vlen, &row) != EFS_OK) {
            a->rc = EFS_ERR_PROTO; return 1;
        }
        if (!row.nlink) {
            uint8_t orphan[KEY_MAX], generation[8]; uint32_t olen = 0;
            int rc = efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(row.ino)),
                                     row.ino, orphan, &olen);
            if (rc != EFS_OK) { a->rc = rc; return 1; }
            orphan[2] = EFS_KV_KIND_ORPHAN; be64(generation, row.generation);
            return res_add_put(a, orphan, olen, generation, sizeof(generation));
        }
    }
    return 0;
}

/* Queue a version bump for `key` (the post-scan loop reads the current
 * version and writes +1). An EXCL prepared against the pre-fold version
 * must land STALE, or its full image would overwrite the fold. */
static int res_add_ver_bump(struct res_acc *a, const uint8_t *key, uint32_t klen)
{
    uint8_t vk[KEY_MAX], vv[8];
    uint32_t vl = 0;

    be64(vv, 1);
    if (efs_kv_key_ver(key, klen, vk, &vl) != EFS_OK)
        return 0;
    return res_add_put(a, vk, vl, vv, 8);
}

/* COMMIT of a reduce record: fold its payload into the data key as it is
 * NOW. Dispatch on the data key's kind. Missing data key: a lane starts
 * from zero; a dseq starts from zero; an inode row that is gone means the
 * directory was removed after this reduce was prepared, which the BUSY
 * rules prevent — treat as nothing to fold rather than resurrect it. */
static int fold_reduce(struct res_acc *a, const uint8_t *key, uint32_t klen,
                       const uint8_t *pay, uint32_t plen)
{
    uint8_t cur[VAL_MAX];
    uint32_t cn = VAL_MAX;
    int rc;

    if (!a->kv || klen < 3)
        return 0;
    rc = efs_kv_get(a->kv, key, klen, cur, &cn);
    if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND) {
        a->rc = rc;
        return 1;
    }
    if (rc == EFS_ERR_NOT_FOUND)
        cn = 0;
    switch (key[2]) {
    case EFS_KV_KIND_LANE:
    case EFS_KV_KIND_DIR_LANE: {
        /* MAX times + seq++ + mtime_gen MAX in place; max_end and the
         * owner's tail (fenced_epoch, append_bar, ...) are preserved. */
        uint8_t out[VAL_MAX];
        /* K553: utimens compares the complete directory lane image.
         * A REDUCE creating the first stamp must leave the very same
         * zero-filled tail as pack_lane. Keep the file lane rule intact. */
        uint32_t minimum = key[2] == EFS_KV_KIND_DIR_LANE ? EFS_META_LANE_BYTES : 48;
        uint32_t on = cn > minimum ? cn : minimum;
        uint64_t e = 0, mt = 0, ct = 0, seq = 0, gen = 0;

        if (plen != EFS_TXN_REDUCE_WIRE) {
            a->rc = EFS_ERR_PROTO;
            return 1;
        }
        memset(out, 0, on);
        memcpy(out, cur, cn);
        if (cn >= 24) {
            e = rd64(cur);
            mt = rd64(cur + 8);
            ct = rd64(cur + 16);
        }
        if (cn >= 32)
            seq = rd64(cur + 24);
        if (cn >= 48)
            gen = rd64(cur + 40);
        if (rd64(pay) > mt)
            mt = rd64(pay);
        if (rd64(pay + 8) > ct)
            ct = rd64(pay + 8);
        if (rd64(pay + 16) > gen)
            gen = rd64(pay + 16);
        be64(out, e);
        be64(out + 8, mt);
        be64(out + 16, ct);
        be64(out + 24, seq + 1);
        be64(out + 40, gen);
        if (res_add_put(a, key, klen, out, on))
            return 1;
        return res_add_ver_bump(a, key, klen);
    }
    case EFS_KV_KIND_INODE: {
        struct efs_meta_row r;
        struct efs_txn_ino_delta d;
        uint8_t out[EFS_META_INO_BYTES];

        if (plen < EFS_TXN_REDUCE_INO_WIRE || cn == 0 ||
            efs_meta_unpack_inode(cur, cn, &r) != EFS_OK) {
            /* Fence the owning replica on a violated stored lifetime image. */
            a->rc=efs_kv_decode_result(a->kv,key,klen,EFS_ERR_PROTO);
            return 1;
        }
        decode_ino_delta(pay, &d);
        efs_txn_ino_fold(&r, &d);
        if (efs_meta_pack_inode(&r, out, sizeof(out)) != EFS_OK)
            return 0;
        if (res_add_put(a, key, klen, out, sizeof(out)))
            return 1;
        return res_add_ver_bump(a, key, klen);
    }
    case EFS_KV_KIND_DSEQ: {
        uint8_t out[8];
        uint64_t seq = 0;

        if (plen < EFS_TXN_REDUCE_ADD_WIRE)
            return 0;
        if (cn >= 8)
            seq = rd64(cur);
        be64(out, seq + rd64(pay));
        return res_add_put(a, key, klen, out, 8);
    }
    case EFS_KV_KIND_OPID: {
        /* Ack + one verdict folded into the window as it is now; commutes
         * with the log path's read-modify-write of the same window. A
         * window with no room leaves the op unrecorded, never unapplied. */
        struct efs_opid_req q;
        struct efs_opid_reply rep;
        uint8_t out[EFS_OPID_VAL_MAX];
        uint32_t on = sizeof(out);
        int frc;

        if (decode_opid(key, klen, pay, plen, &q, &rep) != EFS_OK)
            return 0;
        /* K150: a seq at or below the acknowledged floor was collected:
         * the op applied, its receipt is dropped (never aborted). */
        frc = efs_session_floor_covers(a->kv, a->shard, q.id.client_uuid,
                                       q.id.session_epoch, EFS_FLOOR_OP, q.id.seq);
        if (frc < 0) {
            a->rc = frc;
            return 1;
        }
        if (frc > 0)
            return 0;
        frc = efs_opid_fold(cur, cn, q.id.client_uuid, q.id.session_epoch, &q,
                            &rep, out, &on);
        if (frc != EFS_OK) {
            /* Only a mount past the 16-id bound, or a window that does not decode, gets here. */
            efs_telemetry_log(0, "txn: receipt not recorded: shard=%u client=%02x%02x%02x%02x/%u seq=%llu "
                    "ack=%llu rc=%d\n", a->shard, q.id.client_uuid[0], q.id.client_uuid[1], q.id.client_uuid[2],
                    q.id.client_uuid[3], q.id.session_epoch, (unsigned long long)q.id.seq,
                    (unsigned long long)q.ack, frc);
            return 0;
        }
        return res_add_put(a, key, klen, out, on);
    }
    default:
        return 0;
    }
}

static int res_cb(void *user, const uint8_t *key, uint32_t klen,
                  const uint8_t *val, uint32_t vlen)
{
    struct res_acc *a = user;
    struct efs_txid have;
    struct efs_txn_parts p;
    uint8_t orig[KEY_MAX], vk[KEY_MAX], vv[8];
    uint32_t olen = 0, vl = 0;
    const uint8_t *nv = NULL;
    uint32_t nvl = 0;
    int op = 0;

    if (klen < 3 || key_shard(key) != a->shard)
        return 0;
    if (key[2] == EFS_KV_KIND_INTENT) {
        if (parse_excl(val, vlen, &have, &p, &op, &nv, &nvl) != EFS_OK)
            return 0;
        if (!same_txid(have.bytes, &a->t))
            return 0;
        if (efs_kv_key_unwrap(key, klen, orig, &olen) != EFS_OK)
            return 0;
        if (a->decision == EFS_TXN_COMMIT) {
            if (op == EFS_TXN_DEL) {
                if (res_add_del(a, orig, olen))
                    return 1;
            } else if (res_add_put(a, orig, olen, nv, nvl)) {
                return 1;
            }
            be64(vv, 1);
            if (efs_kv_key_ver(orig, olen, vk, &vl) == EFS_OK)
                (void)res_add_put(a, vk, vl, vv, 8);
        }
        return res_add_del(a, key, klen);
    }
    if (key[2] == EFS_KV_KIND_GUARD || key[2] == EFS_KV_KIND_REDUCE) {
        if (klen < 16 || memcmp(key + klen - 16, a->t.bytes, 16) != 0)
            return 0;
        if (key[2] == EFS_KV_KIND_REDUCE) {
            struct opid_pend *l = &a->pend;
            int pending = opid_pend_without(a->kv, key, klen, l);

            if (pending < 0) {
                a->rc = efs_kv_decode_result(a->kv, key, klen, pending);
                return 1;
            }
            /* COMMIT and ABORT alike, in the record's batch. */
            if (pending && (l->n ? res_add_put(a, l->key, l->klen, l->val, l->n * OPID_PEND_ENTRY)
                                 : res_add_del(a, l->key, l->klen)))
                return 1;
        }
        if (key[2] == EFS_KV_KIND_REDUCE && a->decision == EFS_TXN_COMMIT) {
            uint32_t used = 0;
            uint8_t orig_k[KEY_MAX];
            uint32_t on = 0;

            if (parse_parts_txid(val, vlen, &have, &p, &used) != EFS_OK)
                return 0;
            if (efs_kv_key_unwrap(key, klen - 16, orig_k, &on) != EFS_OK)
                return 0;
            if (fold_reduce(a, orig_k, on, val + 16 + used, vlen - 16 - used))
                return 1;
        }
        return res_add_del(a, key, klen);
    }
    return 0;
}

static int txn_resolve_acc(struct res_acc *pa, struct efs_kv *kv,
                           const struct efs_txid *t, uint32_t shard,
                           int decision)
{
    int rc, i;

    if (!kv || !t)
        return EFS_ERR_INVAL;
    if (decision != EFS_TXN_COMMIT && decision != EFS_TXN_ABORT)
        return EFS_ERR_INVAL;
    pa->kv = kv;
    pa->t = *t;
    pa->shard = shard;
    pa->decision = decision;
    pa->it = pa->first_it;
    pa->cap = EFS_TXN_RESOLVE_BLOCK;
    rc = txn_scan_kinds(kv, shard, res_cb, pa);
    if (pa->rc != EFS_OK)
        return pa->rc;
    if (rc != EFS_OK)
        return rc;
    /* Bump versions from current, not hardcoded 1. */
    for (i = 0; i < (int)pa->n; i++) {
        uint8_t orig[KEY_MAX];
        uint32_t olen = 0;
        uint64_t ver = 0;

        struct res_slot *slot = res_slot(pa, (uint32_t)i);

        if (pa->it[i].op != EFS_KV_PUT || pa->it[i].klen < 3)
            continue;
        if (slot->key[2] != EFS_KV_KIND_VER)
            continue;
        if (efs_kv_key_unwrap(slot->key, pa->it[i].klen, orig, &olen) != EFS_OK)
            continue;
        rc = efs_txn_ver_get(kv, orig, olen, &ver);
        if (rc != EFS_OK)
            return rc; /* preserve intents/guards until an authoritative read */
        be64(slot->val, ver + 1);
        pa->it[i].vlen = 8;
    }
    if (pa->n == 0)
        return EFS_OK;
    return efs_kv_batch(kv, pa->it, pa->n);
}

/* The accumulator holds EFS_TXN_RESOLVE_BLOCK record-sized values (hundreds
 * of KB): keep it off the 1 MB efsd thread stack. */
int efs_txn_resolve(struct efs_kv *kv, const struct efs_txid *t, uint32_t shard,
                    int decision)
{
    struct res_acc *a = malloc(sizeof(*a));
    int rc;

    if (!a)
        return EFS_ERR_NOMEM;
    /* K238: only the head is zeroed; pend, first_it and first are written before they are read. */
    memset(a, 0, offsetof(struct res_acc, pend));
#ifdef EFS_TEST_POISON_RES_ACC
    memset((char *)a + offsetof(struct res_acc, pend), 0xA5, sizeof(*a) - offsetof(struct res_acc, pend));
#endif
    rc = txn_resolve_acc(a, kv, t, shard, decision);
    for (uint32_t i = 0; i < RES_BLOCKS - 1u && a->more[i]; i++)
        free(a->more[i]);
    if (a->it != a->first_it)
        free(a->it);
    free(a);
    return rc;
}

struct pend_acc {
    uint32_t shard;
    struct efs_txn_pending_rec *out;
    uint32_t cap, n;
    int overflow;
};

static int pend_cb(void *user, const uint8_t *key, uint32_t klen,
                   const uint8_t *val, uint32_t vlen)
{
    struct pend_acc *a = user;
    struct efs_txid t;
    struct efs_txn_parts p;
    uint32_t i, used = 0;

    if (klen < 3 || key_shard(key) != a->shard)
        return 0;
    if (key[2] != EFS_KV_KIND_INTENT && key[2] != EFS_KV_KIND_GUARD &&
        key[2] != EFS_KV_KIND_REDUCE && key[2] != EFS_KV_KIND_PUB_STAGE)
        return 0;
    /* Every record kind starts its value with txid[16] + parts. */
    if (parse_parts_txid(val, vlen, &t, &p, &used) != EFS_OK)
        return 0;
    int pin = key[2] == EFS_KV_KIND_PUB_STAGE && klen == 24u + EFS_TXN_ID_LEN;
    for (i = 0; i < a->n; i++)
        if (same_txid(a->out[i].t.bytes, &t)) {
            if (!pin)
                a->out[i].pin_only = 0;
            return 0;
        }
    if (a->n >= a->cap) {
        a->overflow = 1;
        return 1;
    }
    a->out[a->n].t = t;
    a->out[a->n].parts = p;
    a->out[a->n].pin_only = (uint8_t)pin;
    a->n++;
    return 0;
}

int efs_txn_scan_pending(struct efs_kv *kv, uint32_t shard,
                         struct efs_txn_pending_rec *out, uint32_t cap,
                         uint32_t *n)
{
    struct pend_acc a;
    int rc;

    if (!kv || !out || !n || cap == 0)
        return EFS_ERR_INVAL;
    memset(&a, 0, sizeof(a));
    a.shard = shard;
    a.out = out;
    a.cap = cap;
    rc = txn_scan_kinds(kv, shard, pend_cb, &a);
    *n = a.n;
    if (a.overflow) {
        /* A later record of a returned transaction may be a chunk stage.
         * A partial page cannot certify that it saw pins only. */
        for (uint32_t i = 0; i < a.n; i++)
            out[i].pin_only = 0;
        return EFS_OK; /* a full page; the caller sweeps again */
    }
    return rc;
}
