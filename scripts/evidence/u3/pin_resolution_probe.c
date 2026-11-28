/* U3 design probe: real txn.c + mem KV, opaque lane-key value.
 * No Raft, publication, filesystem or timing qualification. */
#include "efs/txn.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct fixture {
    struct efs_kv *participant, *coordinator;
    struct efs_txid tx;
    struct efs_txn_parts parts;
    uint8_t key[EFS_KV_KEY_MAX], old[64], newer[64];
    uint32_t kl;
};
static void setup(struct fixture *f)
{
    memset(f, 0, sizeof(*f));
    f->participant = efs_kv_mem_create(); f->coordinator = efs_kv_mem_create();
    assert(f->participant && f->coordinator);
    f->parts.n = 2; f->parts.shard[0] = 1; f->parts.shard[1] = 2;
    for (unsigned i = 1; i < 256; ++i) {
        f->tx.bytes[0] = (uint8_t)i;
        if (efs_txn_coordinator(&f->tx, &f->parts) == 1) break;
    }
    assert(efs_txn_coordinator(&f->tx, &f->parts) == 1);
    assert(efs_kv_key_lane(2, 42, 1, 1, f->key, &f->kl) == EFS_OK);
    f->old[24] = 1; f->newer[24] = 2;
    assert(efs_kv_put(f->participant, f->key, f->kl, f->old, sizeof(f->old)) == EFS_OK);
}
static void pin(struct fixture *f)
{
    assert(efs_txn_prepare_excl_value(f->participant, &f->tx, &f->parts,
        f->key, f->kl, f->old, sizeof(f->old), EFS_TXN_PUT,
        f->old, sizeof(f->old)) == EFS_OK);
}
static void expect(struct fixture *f, const uint8_t *value)
{
    uint8_t got[64]; uint32_t n = sizeof(got);
    assert(efs_kv_get(f->participant, f->key, f->kl, got, &n) == EFS_OK);
    assert(n == sizeof(got) && memcmp(got, value, n) == 0);
}
static void done(struct fixture *f)
{
    efs_kv_mem_free(f->participant); efs_kv_mem_free(f->coordinator);
}
/* Design-only batch facade. txn.c computes its normal real resolution
 * items; the facade retains them instead of writing. The opaque writer item
 * joins that exact batch. This does NOT implement publication validation,
 * remote authority acquisition, Raft admission or production collection API. */
struct captured {
    struct efs_kv_item items[EFS_TXN_RESOLVE_BLOCK + 1];
    uint8_t keys[EFS_TXN_RESOLVE_BLOCK][EFS_KV_KEY_MAX];
    uint8_t values[EFS_TXN_RESOLVE_BLOCK][EFS_TXN_VALUE_MAX];
    uint32_t n;
};
static struct captured *capture;
static int fail_join;
static int retain_batch(void *ctx, const struct efs_kv_item *items, uint32_t n)
{
    (void)ctx;
    assert(capture && !capture->n && n <= EFS_TXN_RESOLVE_BLOCK);
    for (uint32_t i = 0; i < n; ++i) {
        assert(items[i].klen <= EFS_KV_KEY_MAX && items[i].vlen <= EFS_TXN_VALUE_MAX);
        capture->items[i] = items[i];
        memcpy(capture->keys[i], items[i].key, items[i].klen);
        if (items[i].vlen) memcpy(capture->values[i], items[i].val, items[i].vlen);
        capture->items[i].key = capture->keys[i];
        capture->items[i].val = capture->values[i];
    }
    capture->n = n;
    return EFS_OK;
}
static int destination_prepare(struct fixture *f, const uint8_t *key, uint32_t kl,
                               const uint8_t *expected, uint32_t bytes, uint64_t version)
{
#ifdef U3_PROBE_DEST_VERSION
    (void)expected; (void)bytes;
    return efs_txn_prepare_excl(f->participant, &f->tx, &f->parts, key, kl,
                               version, EFS_TXN_PUT, f->old, sizeof(f->old));
#else
    (void)version;
    return efs_txn_prepare_excl_value(f->participant, &f->tx, &f->parts, key, kl,
                                     expected, bytes, EFS_TXN_PUT, f->old, sizeof(f->old));
#endif
}
static int unavailable_get(void *ctx, const uint8_t *key, uint32_t kl,
                            uint8_t *value, uint32_t *length)
{
    (void)ctx; (void)key; (void)kl; (void)value; (void)length;
    return EFS_ERR_IO;
}
static int joined_probe(struct fixture *f)
{
    int decision = 0, rc = efs_txn_decision_get(f->coordinator, 1, &f->tx, &decision);
#ifdef U3_PROBE_UNAVAILABLE_ABORT
    if (rc == EFS_ERR_IO) { decision = EFS_TXN_ABORT; rc = EFS_OK; }
#endif
    if (rc != EFS_OK) return rc; /* absent/unavailable is NOT authorization */
    if (decision != EFS_TXN_COMMIT && decision != EFS_TXN_ABORT) return EFS_ERR_PROTO;
#ifndef U3_PROBE_OWNER_BYPASS
    uint8_t owned[64]; uint32_t on = sizeof(owned);
    rc = efs_txn_owned_excl(f->participant, &f->tx, &f->parts,
                            f->key, f->kl, owned, &on);
    if (rc != EFS_OK) return rc;
    if (on != sizeof(owned) || memcmp(owned, f->old, on)) return EFS_ERR_STALE;
#endif
    struct captured *c = calloc(1, sizeof(*c)); assert(c);
    struct efs_kv_ops ops = *f->participant->ops;
    struct efs_kv facade = {&ops, f->participant->ctx};
    ops.batch = retain_batch; capture = c;
    rc = efs_txn_resolve(&facade, &f->tx, 2, decision);
    capture = NULL;
    if (rc == EFS_OK) {
        struct efs_kv_item pub = {EFS_KV_PUT, f->key, f->kl, f->newer, sizeof(f->newer)};
#ifdef U3_PROBE_SPLIT
        rc = efs_kv_batch(f->participant, c->items, c->n);
        if (rc == EFS_OK) {
            /* Failure boundary between two durable writes is observable. */
            if (fail_join) assert(efs_kv_mem_fail_next_batch(f->participant) == EFS_OK);
            rc = efs_kv_batch(f->participant, &pub, 1);
        }
#else
#ifdef U3_PROBE_WRONG_ORDER
        memmove(c->items + 1, c->items, c->n * sizeof(c->items[0]));
        c->items[0] = pub;
#else
        c->items[c->n] = pub;
#endif
        if (fail_join) assert(efs_kv_mem_fail_next_batch(f->participant) == EFS_OK);
        rc = efs_kv_batch(f->participant, c->items, c->n + 1);
#endif
    }
    free(c); return rc;
}
int main(void)
{
    struct fixture f; int decision = 0;
    /* Exact destination-image regression: unversioned namespace-like writes
     * leave the version sidecar unchanged. Opaque values, not a decoded
     * filesystem dentry or a live rename. */
    for (int absent = 0; absent < 2; ++absent) {
        setup(&f);
        uint8_t dk[EFS_KV_KEY_MAX]; uint32_t dl = 0;
        uint64_t before_version = 0, after_version = 0;
        assert(efs_kv_key_dentry(2, 42, "destination", dk, &dl) == EFS_OK);
        if (!absent) assert(efs_kv_put(f.participant, dk, dl, f.old, sizeof(f.old)) == EFS_OK);
        assert(efs_txn_ver_get(f.participant, dk, dl, &before_version) == EFS_OK);
        assert(efs_kv_put(f.participant, dk, dl, f.newer, sizeof(f.newer)) == EFS_OK);
        assert(efs_txn_ver_get(f.participant, dk, dl, &after_version) == EFS_OK);
        assert(before_version == after_version);
        assert(destination_prepare(&f, dk, dl, absent ? NULL : f.old,
                 absent ? EFS_TXN_ABSENT : sizeof(f.old), before_version) == EFS_ERR_STALE);
        uint8_t got[64]; uint32_t gn = sizeof(got);
        assert(efs_kv_get(f.participant, dk, dl, got, &gn) == EFS_OK);
        assert(gn == sizeof(got) && memcmp(got, f.newer, gn) == 0);
        assert(efs_txn_key_busy(f.participant, dk, dl) == EFS_OK);
        puts(absent ? "PASS: exact absent-destination CAS refuses unversioned creation" :
                       "PASS: exact destination CAS refuses unversioned replacement");
        done(&f);
    }
    setup(&f); pin(&f);
    assert(efs_txn_decide_parts(f.coordinator, 1, &f.tx, &f.parts, EFS_TXN_COMMIT) == EFS_OK);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_ERR_BUSY);
    puts("WITNESS: durable coordinator COMMIT alone does not unblock the foreign pin");
    /* Exact coordinator/txid decision read, then owned participant resolve.
     * This is TWO KV mutations, not atomic assisted publication. */
    assert(efs_txn_decision_get(f.coordinator, 1, &f.tx, &decision) == EFS_OK && decision == EFS_TXN_COMMIT);
    assert(efs_txn_resolve(f.participant, &f.tx, 2, decision) == EFS_OK);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_OK);
    assert(efs_kv_put(f.participant, f.key, f.kl, f.newer, sizeof(f.newer)) == EFS_OK);
    assert(efs_txn_resolve(f.participant, &f.tx, 2, decision) == EFS_OK);
    expect(&f, f.newer);
    puts("PASS: authoritative resolve before writer; duplicate resolve cannot restore old bytes");
    done(&f);

    setup(&f); pin(&f);
    /* Counterexample to bypassing BUSY while deferring the same-value pin's
     * resolution: COMMIT resolution still carries the captured old value. */
    assert(efs_kv_put(f.participant, f.key, f.kl, f.newer, sizeof(f.newer)) == EFS_OK);
    assert(efs_txn_resolve(f.participant, &f.tx, 2, EFS_TXN_COMMIT) == EFS_OK);
    expect(&f, f.old);
    puts("COUNTEREXAMPLE: bypass pin, acknowledge newer bytes, late resolve restores captured old bytes");
    done(&f);

    setup(&f);
    assert(efs_txn_prepare_guard_value(f.participant, &f.tx, &f.parts,
        f.key, f.kl, f.old, sizeof(f.old)) == EFS_OK);
    assert(efs_txn_key_guarded(f.participant, f.key, f.kl) == EFS_ERR_BUSY);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_OK);
    puts("COUNTEREXAMPLE: shared-value guard is invisible to key_busy-only writer admission");
    done(&f);

    setup(&f); pin(&f);
    assert(efs_txn_decision_get(f.participant, 1, &f.tx, &decision) == EFS_ERR_NOT_FOUND);
    assert(efs_txn_decision_get(f.coordinator, 1, &f.tx, &decision) == EFS_ERR_NOT_FOUND);
    /* An unproven ABORT release does not decide the coordinator. A later
     * durable COMMIT is still legal. The prototype must never infer ABORT
     * from absence or from a failed coordinator read. */
    assert(efs_txn_resolve(f.participant, &f.tx, 2, EFS_TXN_ABORT) == EFS_OK);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_OK);
    assert(efs_kv_put(f.participant, f.key, f.kl, f.newer, sizeof(f.newer)) == EFS_OK);
    assert(efs_txn_decide_parts(f.coordinator, 1, &f.tx, &f.parts, EFS_TXN_COMMIT) == EFS_OK);
    expect(&f, f.newer);
    puts("COUNTEREXAMPLE: unproven participant ABORT frees writers while coordinator can still COMMIT");
    done(&f);
    setup(&f); pin(&f);
    struct efs_txid pinned = f.tx;
    for (unsigned i = 1; i < 256; ++i) {
        f.tx.bytes[1] = (uint8_t)i;
        if (efs_txn_coordinator(&f.tx, &f.parts) == 1) break;
    }
    assert(memcmp(&pinned, &f.tx, sizeof(pinned)) != 0);
    assert(efs_txn_decide_parts(f.coordinator, 1, &f.tx, &f.parts, EFS_TXN_COMMIT) == EFS_OK);
    assert(joined_probe(&f) == EFS_ERR_BUSY);
    expect(&f, f.old);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_ERR_BUSY);
    puts("PASS: another transaction's COMMIT cannot release or bypass the pin owner");
    done(&f);

    setup(&f); pin(&f);
    assert(joined_probe(&f) == EFS_ERR_NOT_FOUND);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_ERR_BUSY);
    expect(&f, f.old);
    puts("PASS: absent authoritative decision neither resolves nor writes");
    struct efs_kv *available = f.coordinator;
    struct efs_kv_ops unavailable_ops = *available->ops;
    unavailable_ops.get = unavailable_get;
    struct efs_kv unavailable = {&unavailable_ops, available->ctx};
    uint64_t before_unavailable = efs_kv_mem_batches(f.participant);
    f.coordinator = &unavailable;
    assert(joined_probe(&f) == EFS_ERR_IO);
    f.coordinator = available;
    expect(&f, f.old);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_ERR_BUSY);
    assert(efs_kv_mem_batches(f.participant) == before_unavailable);
    puts("PASS: unavailable coordinator preserves the value, exclusive pin and write count");
    assert(efs_txn_decide_parts(f.coordinator, 1, &f.tx, &f.parts, EFS_TXN_COMMIT) == EFS_OK);
    uint64_t before = efs_kv_mem_batches(f.participant);
    assert(joined_probe(&f) == EFS_OK);
    expect(&f, f.newer);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_OK);
#ifndef U3_PROBE_SPLIT
    assert(efs_kv_mem_batches(f.participant) == before + 1);
#else
    assert(efs_kv_mem_batches(f.participant) == before + 2);
#endif
    assert(efs_txn_resolve(f.participant, &f.tx, 2, EFS_TXN_COMMIT) == EFS_OK);
    expect(&f, f.newer);
    puts("PASS: real resolution items plus opaque writer value commit in ONE atomic KV batch, replay preserves newer bytes");
    done(&f);

    setup(&f); pin(&f);
    assert(efs_txn_decide_parts(f.coordinator, 1, &f.tx, &f.parts, EFS_TXN_ABORT) == EFS_OK);
    assert(efs_txn_decide_parts(f.coordinator, 1, &f.tx, &f.parts, EFS_TXN_COMMIT) == EFS_ERR_PROTO);
    fail_join = 1;
    assert(joined_probe(&f) != EFS_OK);
    fail_join = 0;
    expect(&f, f.old);
    assert(efs_txn_key_busy(f.participant, f.key, f.kl) == EFS_ERR_BUSY);
    assert(joined_probe(&f) == EFS_OK);
    expect(&f, f.newer);
    puts("PASS: failed joined storage write preserves old value AND pin; authoritative ABORT is decide-once");
    done(&f);
    return 0;
}
