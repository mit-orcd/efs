/* K208: a staged publication set captured before a shrink that cut none of its bytes.
 *
 * Mount A pwrite()s; mount B ftruncate()s the far end of the file between A's capture and A's publication. The set must
 * commit, and once decided COMMIT nothing that happens before its RESOLVE may refuse it: a truncate sweep, the retire
 * of the shrink's history entry, or a newer publication on the same lane (each raises a lane stamp or drops history).
 * An O_APPEND beside the pinned set must be granted past the set's bytes, and must not refuse its commit either (the
 * reservation raises the lane stamps too). A reservation that came first refuses the old set at PREPARE, as any newer
 * stamp does, and the replay at the current epoch commits. A shrink that did cut the bytes still refuses.
 *
 * Not in `make test` yet: red until K208's design (b) is built (docs/status/2026-12/k208-design-20261211.md).
 * Same fixtures and entry points as test_pub_stage.c; every shard shares one memory KV. */
#define main pub_stage_main
#include "test_pub_stage.c"
#undef main

#define FAR (100ull * CS) /* the file's size before B's shrinks: far past what A writes */

/* ftruncate(f, size), size below the current one. f->row stays as A captured it. */
static int cut_to(struct fixture *f, uint64_t size)
{
    struct efs_meta_row r;
    struct efs_meta_truncate_lazy t = {0};
    uint64_t e = 0;
    static uint64_t seq = 500;

    if (efs_meta_apply_get_inode(f->kv, f->ino, &r) != EFS_OK)
        return EFS_ERR_IO;
    t.ino = f->ino;
    t.inode_gen = r.generation;
    t.expect_epoch = r.content_epoch;
    t.expect_base_size = r.base_size;
    t.size = size;
    t.mtime_ns = T0 + 100 + seq;
    t.kind = EFS_META_TRUNCATE_SHRINK;
    t.q.id = g_session;
    t.q.id.seq = ++seq;
    t.q.ack = seq - 1;
    return efs_meta_apply_truncate_lazy(f->kv, &t, &e);
}

static uint64_t epoch_now(const struct fixture *f)
{
    struct efs_meta_row r;
    return efs_meta_apply_get_inode(f->kv, f->ino, &r) == EFS_OK ? r.content_epoch : UINT64_MAX;
}

/* A file of FAR bytes with chunks 0 and 1 written, one chunk in each metadata group. */
static void start(struct fixture *f)
{
    setup(f);
    struct efs_meta_pub p = pub_of(f, 0, 0xA0, 0xA8);
    p.new_size = FAR;
    CHECK(efs_meta_apply_publish(f->kv, &p) == EFS_OK, "extend the file");
    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &f->row) == EFS_OK, "row");
}

struct set { struct efs_txid t; struct efs_txn_parts parts; };

/* A's set of chunks 0 and 1 at the epoch in f->row, claiming 2 * CS: both stages, then the pin. */
static int prepare(struct fixture *f, struct set *s, uint64_t n)
{
    struct efs_meta_pub p0 = pub_of(f, 0, 0xA8, 0xC1), p1 = pub_of(f, 1, 0xB0, 0xC2);

    mint(&s->t, n);
    s->parts = parts_for(f, &s->t);
    int rc = prep_chunk(f, &s->t, &s->parts, &p0);
    if (rc == EFS_OK)
        rc = prep_chunk(f, &s->t, &s->parts, &p1);
    return rc == EFS_OK ? prep_pin(f, &s->t, &s->parts, f->row.content_epoch) : rc;
}

/* DECIDE COMMIT is already in; apply it on both shards. */
static void resolve(struct fixture *f, const struct set *s)
{
    CHECK(efs_meta_apply_txn_resolve(f->kv, &s->t, f->lsh1, EFS_TXN_COMMIT) == EFS_OK, "resolve, other group");
    CHECK(efs_meta_apply_txn_resolve(f->kv, &s->t, f->ish, EFS_TXN_COMMIT) == EFS_OK, "resolve, inode's group");
    CHECK(gen_of(f, 0) == G(0, 0xC1) && gen_of(f, 1) == G(1, 0xC2), "both chunks hold A's bytes");
    CHECK(efs_meta_apply_txn_retire(f->kv, f->ish, &s->t, T0 + 1000) == EFS_OK, "retire the transaction");
    CHECK(efs_meta_pub_pinned(f->kv, f->ino, f->row.generation) == EFS_OK, "no pin left");
    CHECK(efs_meta_apply_check(f->kv) == EFS_OK, "check");
}

/* The truncate sweep of every active lane for the newest history entry; with `retire`, the entry is then dropped. */
static void sweep(struct fixture *f, int retire)
{
    struct efs_fence_history h;
    struct efs_meta_row r;

    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &r) == EFS_OK &&
          efs_meta_get_fence_history(f->kv, f->ino, r.generation, EFS_META_FENCE_INODE, &h) == EFS_OK && h.count,
          "a history entry to sweep");
    uint64_t target = h.entries[h.count - 1].epoch;
    for (unsigned lane = 0; lane < EFS_META_LANES; lane++)
        if (r.active_lanes & (1ull << lane))
            CHECK(efs_meta_apply_trunc_sweep(f->kv, f->ino, r.generation, (uint8_t)lane, target, CS, &h) == EFS_OK,
                  "sweep a lane");
    if (!retire)
        return;
    CHECK(efs_meta_apply_sweep_done(f->kv, f->ino, r.generation, r.active_lanes, target) == EFS_OK, "sweep done");
    CHECK(efs_meta_apply_retire(f->kv, f->ino, r.generation, target) == EFS_OK, "retire the entry");
}

/* Another writer's publications at the current epoch on A's two lanes (chunks 64 and 65). */
static void newer_publications(struct fixture *f)
{
    for (uint32_t ci = EFS_META_LANES; ci < EFS_META_LANES + 2; ci++) {
        struct efs_meta_pub p = pub_of(f, ci, 0, 0xD0 + ci);
        p.content_epoch = epoch_now(f);
        p.new_size = (ci + 1ull) * CS;
        CHECK(efs_meta_apply_publish(f->kv, &p) == EFS_OK, "a newer publication on the lane");
    }
}

enum between { NOTHING, SWEEP, RETIRE, NEWER };

static void cell_between(enum between what, const char *name)
{
    struct fixture f;
    struct set s;
    int before = failures;

    start(&f);
    CHECK(cut_to(&f, FAR - 4096) == EFS_OK && epoch_now(&f) == f.row.content_epoch + 1, "a shrink far from A's bytes");
    int rc = prepare(&f, &s, 10 + what);
    CHECK(rc == EFS_OK, "the old-epoch set is staged and pinned");
    if (rc == EFS_OK) {
        CHECK(efs_txn_decide_parts(f.kv, f.ish, &s.t, &s.parts, EFS_TXN_COMMIT) == EFS_OK, "decide commit");
        if (what == SWEEP || what == RETIRE)
            sweep(&f, what == RETIRE);
        if (what == RETIRE) /* a resent PREPARE of the standing pin is not judged against the shortened history */
            CHECK(prep_pin(&f, &s.t, &s.parts, f.row.content_epoch) == EFS_OK, "the pin re-PREPAREs");
        if (what == NEWER)
            newer_publications(&f);
        resolve(&f, &s);
    }
    printf("%s: between PREPARE and RESOLVE, %s\n", failures == before ? "ok" : "RED", name);
    efs_kv_mem_free(f.kv);
}

/* B's shrink cuts the last byte A claims, cuts into A's first chunk, or empties the file: refused. */
static void cell_cut(void)
{
    uint64_t sizes[] = {2ull * CS - 1, CS / 2, 0};
    int before = failures;

    for (unsigned i = 0; i < 3; i++) {
        struct fixture f;
        struct set s;
        start(&f);
        CHECK(cut_to(&f, sizes[i]) == EFS_OK, "a shrink into A's bytes");
        CHECK(prepare(&f, &s, 30 + i) == EFS_ERR_STALE, "a set whose bytes were cut is refused");
        efs_kv_mem_free(f.kv);
    }
    printf("%s: a shrink into A's bytes refuses the set\n", failures == before ? "ok" : "RED");
}

/* O_APPEND beside the pinned old-epoch set. */
static struct efs_opid g_appender;

static int a_prepare(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p,
                     const struct efs_meta_append_image *q)
{
    uint8_t pay[9 + 2 * EFS_OPID_VAL_MAX];
    uint32_t pn = 0;
    int rc = efs_txn_encode_excl_value(pay, sizeof(pay), &pn, q->expected, q->expected_len, q->op,
                                       q->value, q->new_len);
    return rc == EFS_OK ? efs_txn_apply_prepare(ctx, EFS_TXN_EXCL_VALUE, t, p, q->key, q->klen, pay, pn) : rc;
}
static int a_decide(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p, int d)
{
    return efs_txn_decide_parts(ctx, efs_txn_coordinator(t, p), t, p, d);
}
static int a_resolve(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p, int d)
{
    for (unsigned i = 0; i < p->n; i++) {
        int rc = efs_meta_apply_txn_resolve(ctx, t, p->shard[i], d);
        if (rc != EFS_OK)
            return rc;
    }
    return efs_meta_apply_txn_retire(ctx, efs_txn_coordinator(t, p), t, T0 + 1000);
}
static const struct efs_meta_append_ops a_ops = {a_prepare, a_decide, a_resolve};

/* One 100-byte reservation; *off is where it starts. */
static int reserve(struct fixture *f, uint64_t seq, uint64_t *off)
{
    struct coord_ctx cc = {f->kv, 0};
    struct efs_opid_req q = {0};
    struct efs_meta_append_plan *plan = calloc(1, sizeof(*plan));
    struct efs_txid t;

    memset(&g_appender, 0, sizeof(g_appender));
    g_appender.client_uuid[15] = 0x42;
    g_appender.session_epoch = 1;
    (void)efs_session_establish(f->kv, f->ish, g_appender.client_uuid, 1);
    q.id = g_appender;
    q.id.seq = seq;
    int rc = efs_meta_capture_append(f->kv, f->ino, 100, &q, coord_fn, &cc, plan);
    if (rc == EFS_OK) {
        *off = plan->offset;
        mint(&t, 9000 + seq);
        rc = efs_meta_execute_append(plan, &t, &a_ops, f->kv);
    }
    free(plan);
    return rc;
}

static void cell_append(int reservation_first, const char *name)
{
    struct fixture f;
    struct set s;
    uint64_t off = 0;
    int before = failures;

    start(&f);
    /* The tightest legal case: B's shrink ends exactly at A's claim, so the file ends where A's bytes end. */
    CHECK(cut_to(&f, 2ull * CS) == EFS_OK, "a shrink to the end of A's bytes");
    if (reservation_first)
        CHECK(reserve(&f, 1, &off) == EFS_OK && off >= 2ull * CS, "reservation, then the set");
    int rc = prepare(&f, &s, 50 + reservation_first);
    if (reservation_first) {
        CHECK(rc == EFS_ERR_STALE, "the reservation moved the lanes: the old set is refused");
        CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "the replay captures again");
        rc = prepare(&f, &s, 60);
    }
    CHECK(rc == EFS_OK, "the set is staged and pinned");
    if (rc == EFS_OK) {
        if (!reservation_first)
            CHECK(reserve(&f, 1, &off) == EFS_OK && off >= 2ull * CS, "reservation granted past A's claim");
        CHECK(efs_txn_decide_parts(f.kv, f.ish, &s.t, &s.parts, EFS_TXN_COMMIT) == EFS_OK, "decide commit");
        resolve(&f, &s);
    }
    printf("%s: O_APPEND beside the pinned old-epoch set, %s\n", failures == before ? "ok" : "RED", name);
    efs_kv_mem_free(f.kv);
}

int main(void)
{
    cell_between(NOTHING, "nothing");
    cell_between(SWEEP, "a sweep");
    cell_between(RETIRE, "a sweep and the retire");
    cell_between(NEWER, "a newer publication on each lane");
    cell_cut();
    cell_append(0, "reserved while pinned");
    cell_append(1, "reserved before the PREPARE");
    printf("K208 old-epoch set: %d failed checks\n", failures);
    return failures != 0;
}
