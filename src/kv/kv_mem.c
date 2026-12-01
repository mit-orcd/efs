#include "kv_order.h"
#include "efs/kv.h"
#include <stdlib.h>
#include <string.h>

#define KV_MEM_MAGIC 0x4B564D31u /* KVM1 */

struct kv_rec {
    uint8_t *key;
    uint32_t klen;
    uint8_t *val;
    uint32_t vlen;
    struct kv_rec *next;
};

struct kv_mem {
    uint32_t magic;
    int fail_next_batch;
    uint64_t batches; /* write calls: non-empty batches, puts, deletes (tests: one entry, one write) */
    struct kv_rec *head;
};


static struct kv_rec **find_slot(struct kv_mem *m, const uint8_t *key, uint32_t klen)
{
    struct kv_rec **pp = &m->head;
    while (*pp) {
        int c = kv_key_cmp((*pp)->key, (*pp)->klen, key, klen);
        if (c >= 0)
            return pp;
        pp = &(*pp)->next;
    }
    return pp;
}

static void free_list(struct kv_rec *r)
{
    while (r) {
        struct kv_rec *n = r->next;
        free(r->key);
        free(r->val);
        free(r);
        r = n;
    }
}

static int dup_bytes(const uint8_t *src, uint32_t n, uint8_t **out)
{
    uint8_t *p;

    *out = NULL;
    if (n == 0)
        return EFS_OK;
    p = malloc(n);
    if (!p)
        return EFS_ERR_NOMEM;
    memcpy(p, src, n);
    *out = p;
    return EFS_OK;
}

static int mem_put(void *ctx, const uint8_t *key, uint32_t klen,
                   const uint8_t *val, uint32_t vlen)
{
    struct kv_mem *m = ctx;
    struct kv_rec **pp;

    if (m)
        m->batches++;
    struct kv_rec *r;
    uint8_t *kcopy = NULL, *vcopy = NULL;

    if (!m || !key || klen == 0 || (vlen > 0 && !val))
        return EFS_ERR_INVAL;
    if (dup_bytes(key, klen, &kcopy) != EFS_OK)
        return EFS_ERR_NOMEM;
    if (dup_bytes(val, vlen, &vcopy) != EFS_OK) {
        free(kcopy);
        return EFS_ERR_NOMEM;
    }
    pp = find_slot(m, key, klen);
    if (*pp && kv_key_cmp((*pp)->key, (*pp)->klen, key, klen) == 0) {
        free((*pp)->key);
        free((*pp)->val);
        (*pp)->key = kcopy;
        (*pp)->klen = klen;
        (*pp)->val = vcopy;
        (*pp)->vlen = vlen;
        return EFS_OK;
    }
    r = calloc(1, sizeof(*r));
    if (!r) {
        free(kcopy);
        free(vcopy);
        return EFS_ERR_NOMEM;
    }
    r->key = kcopy;
    r->klen = klen;
    r->val = vcopy;
    r->vlen = vlen;
    r->next = *pp;
    *pp = r;
    return EFS_OK;
}

static int mem_get(void *ctx, const uint8_t *key, uint32_t klen,
                   uint8_t *val, uint32_t *vlen)
{
    struct kv_mem *m = ctx;
    struct kv_rec **pp;
    uint32_t need;

    if (!m || !key || klen == 0 || !vlen)
        return EFS_ERR_INVAL;
    pp = find_slot(m, key, klen);
    if (!*pp || kv_key_cmp((*pp)->key, (*pp)->klen, key, klen) != 0)
        return EFS_ERR_NOT_FOUND;
    need = (*pp)->vlen;
    if (*vlen < need || (need > 0 && !val)) {
        *vlen = need;
        return EFS_ERR_INVAL;
    }
    if (need > 0)
        memcpy(val, (*pp)->val, need);
    *vlen = need;
    return EFS_OK;
}

static int mem_del(void *ctx, const uint8_t *key, uint32_t klen)
{
    struct kv_mem *m = ctx;
    struct kv_rec **pp;

    if (m)
        m->batches++;
    struct kv_rec *r;

    if (!m || !key || klen == 0)
        return EFS_ERR_INVAL;
    pp = find_slot(m, key, klen);
    if (!*pp || kv_key_cmp((*pp)->key, (*pp)->klen, key, klen) != 0)
        return EFS_ERR_NOT_FOUND;
    r = *pp;
    *pp = r->next;
    free(r->key);
    free(r->val);
    free(r);
    return EFS_OK;
}

static int mem_scan(void *ctx,
                    int (*cb)(void *user, const uint8_t *key, uint32_t klen,
                              const uint8_t *val, uint32_t vlen),
                    void *user)
{
    struct kv_mem *m = ctx;
    struct kv_rec *r;

    if (!m || !cb)
        return EFS_ERR_INVAL;
    for (r = m->head; r; r = r->next) {
        int rc = cb(user, r->key, r->klen, r->val, r->vlen);
        if (rc != 0)
            return rc;
    }
    return EFS_OK;
}

static int mem_scan_from(void *ctx, const uint8_t *prefix, uint32_t plen,
                         const uint8_t *start, uint32_t slen,
                         int (*cb)(void *user, const uint8_t *key, uint32_t klen,
                                   const uint8_t *val, uint32_t vlen),
                         void *user)
{
    struct kv_mem *m = ctx;
    struct kv_rec *r;

    if (!m || !cb || (plen > 0 && !prefix) || (slen > 0 && !start))
        return EFS_ERR_INVAL;
    for (r = m->head; r; r = r->next) {
        int past;
        int rc;

        if (slen && kv_key_cmp(r->key, r->klen, start, slen) < 0)
            continue;
        if (plen == 0 || (r->klen >= plen && memcmp(r->key, prefix, plen) == 0)) {
            rc = cb(user, r->key, r->klen, r->val, r->vlen);
            if (rc != 0)
                return rc;
            continue;
        }
        past = kv_key_cmp(r->key, r->klen < plen ? r->klen : plen, prefix, plen);
        if (past > 0)
            break;
    }
    return EFS_OK;
}

static int mem_scan_prefix(void *ctx, const uint8_t *prefix, uint32_t plen,
                           int (*cb)(void *user, const uint8_t *key, uint32_t klen,
                                     const uint8_t *val, uint32_t vlen),
                           void *user)
{
    return mem_scan_from(ctx, prefix, plen, NULL, 0, cb, user);
}

/* Prepare every input byte before touching the store. Only the batch's
 * records are copied; unrelated records stay in place. The commit phase
 * allocates nothing, so any validation/allocation failure leaves the whole
 * store unchanged, including when a batch repeats a key. */
static int mem_batch(void *ctx, const struct efs_kv_item *items, uint32_t n)
{
    struct kv_mem *m = ctx;
    struct prepared_item {
        uint8_t op;
        struct kv_rec *rec;
    } *prepared;
    uint32_t i;
    int rc = EFS_OK;

    if (!m || (n > 0 && !items))
        return EFS_ERR_INVAL;
    if (m->fail_next_batch) {
        m->fail_next_batch = 0;
        return EFS_ERR_IO;
    }
    if (n == 0)
        return EFS_OK;
    m->batches++;
    prepared = calloc(n, sizeof(*prepared));
    if (!prepared)
        return EFS_ERR_NOMEM;
    for (i = 0; i < n; i++) {
        const struct efs_kv_item *it = &items[i];
        struct kv_rec *r;

        if ((it->op != EFS_KV_PUT && it->op != EFS_KV_DEL) ||
            !it->key || it->klen == 0 ||
            (it->op == EFS_KV_PUT && it->vlen > 0 && !it->val)) {
            rc = EFS_ERR_INVAL;
            goto out;
        }
        prepared[i].op = it->op;
        r = calloc(1, sizeof(*r));
        if (!r) {
            rc = EFS_ERR_NOMEM;
            goto out;
        }
        prepared[i].rec = r;
        rc = dup_bytes(it->key, it->klen, &r->key);
        if (rc != EFS_OK)
            goto out;
        r->klen = it->klen;
        if (it->op == EFS_KV_PUT) {
            rc = dup_bytes(it->val, it->vlen, &r->val);
            if (rc != EFS_OK)
                goto out;
            r->vlen = it->vlen;
        }
    }
    /* Apply in input order: PUT/DEL/PUT on one key leaves the last PUT.
     * Copied keys also make inputs borrowed from existing records safe. */
    for (i = 0; i < n; i++) {
        struct kv_rec *r = prepared[i].rec;
        struct kv_rec **pp = find_slot(m, r->key, r->klen);
        struct kv_rec *old = *pp;

        if (old && kv_key_cmp(old->key, old->klen, r->key, r->klen) == 0) {
            *pp = old->next;
            old->next = NULL;
            free_list(old);
        }
        if (prepared[i].op == EFS_KV_PUT) {
            r->next = *pp;
            *pp = r;
            prepared[i].rec = NULL; /* store owns this record now */
        }
    }
out:
    for (i = 0; i < n; i++)
        free_list(prepared[i].rec);
    free(prepared);
    return rc;
}

static void mem_destroy(void *ctx)
{
    struct kv_mem *m = ctx;

    if (!m)
        return;
    free_list(m->head);
    free(m);
}

static const struct efs_kv_ops mem_ops = {
    .put = mem_put,
    .get = mem_get,
    .del = mem_del,
    .scan = mem_scan,
    .scan_prefix = mem_scan_prefix,
    .scan_from = mem_scan_from,
    .batch = mem_batch,
    .destroy = mem_destroy,
};

struct efs_kv *efs_kv_mem_create(void)
{
    struct efs_kv *kv = calloc(1, sizeof(*kv));
    struct kv_mem *m;

    if (!kv)
        return NULL;
    m = calloc(1, sizeof(*m));
    if (!m) {
        free(kv);
        return NULL;
    }
    m->magic = KV_MEM_MAGIC;
    kv->ops = &mem_ops;
    kv->ctx = m;
    return kv;
}

void efs_kv_mem_free(struct efs_kv *kv)
{
    if (!kv)
        return;
    efs_kv_destroy(kv);
    free(kv);
}

int efs_kv_mem_fail_next_batch(struct efs_kv *kv)
{
    struct kv_mem *m;

    if (!kv || !kv->ctx)
        return EFS_ERR_INVAL;
    m = kv->ctx;
    if (m->magic != KV_MEM_MAGIC)
        return EFS_ERR_INVAL;
    m->fail_next_batch = 1;
    return EFS_OK;
}

uint64_t efs_kv_mem_batches(struct efs_kv *kv)
{
    struct kv_mem *m = kv ? kv->ctx : NULL;

    return m && m->magic == KV_MEM_MAGIC ? m->batches : 0;
}
