/* K208: a staged publication set captured before a shrink that cut none of its bytes.
 *
 * Mount A pwrite()s; mount B ftruncate()s the far end of the file between A's capture and A's publication. The set must
 * commit, and once decided COMMIT nothing that happens before its RESOLVE may refuse it: a truncate sweep, the retire
 * of the shrink's history entry, or a newer publication on the same lane (each raises a lane stamp or drops history).
 * An O_APPEND beside the pinned set must be granted past the set's bytes, and must not refuse its commit either (the
 * reservation raises the lane stamps too). A reservation that came first refuses the old set at PREPARE, as any newer
 * stamp does, and the replay at the current epoch commits. A shrink that did cut the bytes still refuses.
 *
 * A stage that outlived its pin (a late copy, K215) must never bring cut bytes or a cut length back.
 * Design (b): docs/status/2026-12/k208-design-20261211.md.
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

/* A's set of chunk 0 and one chunk of lane 1 (`second`: 1, which has a stored row, or 65, which has none yet) at the
 * epoch in f->row: both stages, then the pin. */
static int prepare_at(struct fixture *f, struct set *s, uint64_t n, uint32_t second)
{
    struct efs_meta_pub p0 = pub_of(f, 0, 0xA8, 0xC1), p1 = pub_of(f, second, second == 1 ? 0xB0 : 0, 0xC2);
    p1.new_size = (second + 1ull) * CS;

    mint(&s->t, n);
    s->parts = parts_for(f, &s->t);
    int rc = prep_chunk(f, &s->t, &s->parts, &p0);
    if (rc == EFS_OK)
        rc = prep_chunk(f, &s->t, &s->parts, &p1);
    return rc == EFS_OK ? prep_pin(f, &s->t, &s->parts, f->row.content_epoch) : rc;
}

static int prepare(struct fixture *f, struct set *s, uint64_t n)
{
    return prepare_at(f, s, n, 1);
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

/* The truncate sweep of every active lane for the newest history entry. As the host does, a lane is recorded done only
 * if its stamp shows it swept, and the entry is retired (`retire`) only when all are. Returns the lanes not swept. */
static uint64_t sweep(struct fixture *f, int retire)
{
    struct efs_fence_history h;
    struct efs_meta_row r;

    if (efs_meta_apply_get_inode(f->kv, f->ino, &r) != EFS_OK ||
        efs_meta_get_fence_history(f->kv, f->ino, r.generation, EFS_META_FENCE_INODE, &h) != EFS_OK || !h.count) {
        CHECK(0, "a history entry to sweep");
        return UINT64_MAX;
    }
    uint64_t target = h.entries[h.count - 1].epoch, left = 0;
    for (unsigned lane = 0; lane < EFS_META_LANES; lane++) {
        uint64_t at = 0;
        if (!(r.active_lanes & (1ull << lane)))
            continue;
        CHECK(efs_meta_apply_trunc_sweep(f->kv, f->ino, r.generation, (uint8_t)lane, target, CS, &h) == EFS_OK,
              "sweep a lane");
        if (efs_meta_get_lane_swept(f->kv, f->ino, r.generation, (uint8_t)lane, &at) != EFS_OK || at < target)
            left |= 1ull << lane;
    }
    if (!retire || left)
        return left;
    CHECK(efs_meta_apply_sweep_done(f->kv, f->ino, r.generation, r.active_lanes, target) == EFS_OK, "sweep done");
    CHECK(efs_meta_apply_retire(f->kv, f->ino, r.generation, target) == EFS_OK, "retire the entry");
    return 0;
}

static uint64_t size_now(struct fixture *f)
{
    struct coord_ctx cc = {f->kv, 0};
    struct efs_meta_stat st;
    return efs_meta_apply_getattr(f->kv, f->ino, coord_fn, &cc, &st) == EFS_OK ? st.size : UINT64_MAX;
}

/* How many bytes of chunk ci a read returns from the stored object; the rest of the chunk reads as zeros. */
static uint32_t visible(struct fixture *f, uint32_t ci)
{
    struct coord_ctx cc = {f->kv, 0};
    struct efs_meta_row r;
    struct efs_fence_history h;
    struct efs_meta_chunk_view v;

    if (efs_meta_get_inode_authority_tx(f->kv, f->ino, coord_fn, &cc, &r, &h) != EFS_OK ||
        efs_meta_get_chunk_view_auth(f->kv, f->ino, r.generation, ci, CS, r.content_epoch, &h, &v) != EFS_OK)
        return UINT32_MAX;
    return v.bytes.parts[0].len;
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
        if (what == SWEEP || what == RETIRE) /* both lanes hold a stage: neither is swept, nothing is retired */
            CHECK(sweep(&f, what == RETIRE) == 3, "the sweep waits for the staged lanes");
        if (what == RETIRE) /* a resent PREPARE of the standing pin is not judged against the shortened history */
            CHECK(prep_pin(&f, &s.t, &s.parts, f.row.content_epoch) == EFS_OK, "the pin re-PREPAREs");
        if (what == NEWER)
            newer_publications(&f);
        resolve(&f, &s);
        CHECK(visible(&f, 0) == CS && visible(&f, 1) == CS, "A's bytes read back");
        CHECK(size_now(&f) == FAR - 4096, "st_size is B's");
        if (what == SWEEP || what == RETIRE)
            CHECK(sweep(&f, 1) == 0 && visible(&f, 1) == CS && size_now(&f) == FAR - 4096,
                  "with the stages gone the sweep finishes and changes nothing");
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

/* The claim is the end of A's bytes, the reach the end of its highest chunk. A shrink between the two cuts bytes of a
 * stored chunk (a full image holds the tail too): refused. */
static void cell_reach(void)
{
    struct fixture f;
    int before = failures;

    start(&f);
    CHECK(cut_to(&f, CS + 4096) == EFS_OK, "a shrink past A's last byte, inside A's last chunk");
    for (unsigned i = 0; i < 2; i++) {
        struct efs_txid t;
        uint8_t key[EFS_KV_KEY_MAX], pin[EFS_PUB_PIN_LEN];
        uint32_t kl = 0;
        mint(&t, 40 + i);
        struct efs_txn_parts parts = parts_for(&f, &t);
        efs_meta_pub_pin_encode(f.row.generation, f.row.content_epoch, CS + 100, pin);
        uint64_t reach = i ? 2ull * CS : 0;
        for (unsigned b = 0; b < 8; b++)
            pin[EFS_PUB_PIN_REACH_AT + b] = (uint8_t)(reach >> (56 - 8 * b));
        CHECK(efs_kv_key_inode(f.ish, f.ino, key, &kl) == EFS_OK, "key");
        int rc = efs_txn_apply_prepare(f.kv, EFS_TXN_PUBLISH, &t, &parts, key, kl, pin, sizeof(pin));
        CHECK(rc == (i ? EFS_ERR_STALE : EFS_OK), i ? "the chunk end is cut: refused" : "the claim alone is uncut");
        if (!i)
            CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK &&
                  efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_ABORT) == EFS_OK &&
                  efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "drop it");
    }
    printf("%s: the pin is judged to the end of the highest staged chunk\n", failures == before ? "ok" : "RED");
    efs_kv_mem_free(f.kv);
}

/* A stage on a lane the file never used is not on the sweep's list, so the entry can be retired while it pends. The
 * pin says the set was judged, and the retired shrink cut none of it. */
static void cell_unused_lane(void)
{
    struct fixture f;
    struct efs_txid t;
    int before = failures;

    start(&f);
    CHECK(cut_to(&f, FAR - 4096) == EFS_OK, "a shrink far from A's bytes");
    struct efs_meta_pub p = pub_of(&f, 2, 0, 0xC3);
    p.lane_local = 0;
    p.new_size = 3ull * CS;
    uint32_t lsh2 = efs_kv_lane_shard(f.ino, 2);
    mint(&t, 70);
    struct efs_txn_parts parts = {0};
    parts.shard[parts.n++] = f.ish;
    if (lsh2 != f.ish)
        parts.shard[parts.n++] = lsh2;
    CHECK(efs_raft_shard_group(lsh2) == efs_raft_shard_group(f.ish), "lane 2 is in the inode's group");
    CHECK(prep_chunk(&f, &t, &parts, &p) == EFS_OK && prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_txn_decide_parts(f.kv, efs_txn_coordinator(&t, &parts), &t, &parts, EFS_TXN_COMMIT) == EFS_OK,
          "staged, pinned, decided");
    CHECK(sweep(&f, 1) == 0, "the used lanes are swept and the entry retired");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, lsh2, EFS_TXN_COMMIT) == EFS_OK &&
          (lsh2 == f.ish || efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK), "it commits");
    CHECK(gen_of(&f, 2) == G(2, 0xC3) && visible(&f, 2) == CS && size_now(&f) == FAR - 4096, "and reads back");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    printf("%s: a retire while a set on an unused lane pends\n", failures == before ? "ok" : "RED");
    efs_kv_mem_free(f.kv);
}

/* The one order that could store wrong data: the other group's stage is still there after the pin is gone (the host
 * retires only after every RESOLVE, but a late copy of a stage, K215, lands behind that), B cuts into its chunk, the
 * file is extended again, then the stage commits. Everything beyond the cut must read zeros, and the cut length must
 * not return in st_size. `swept`: the truncate sweep ran at the lane before the commit. `ci`: the stage's chunk, with a
 * stored row (the sweep stops on it by itself) or without one (only efs_meta_pub_staged_below holds the sweep). */
static void cell_late(int swept, uint32_t ci)
{
    uint64_t cut = (uint64_t)ci * CS + 10;
    struct fixture f;
    struct set s;
    int before = failures;

    start(&f);
    CHECK(cut_to(&f, FAR - 4096) == EFS_OK, "a shrink far from A's bytes");
    CHECK(prepare_at(&f, &s, 80 + swept, ci) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &s.t, &s.parts, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &s.t, f.ish, EFS_TXN_COMMIT) == EFS_OK, "decided, one shard resolved");
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &s.t, T0 + 1000) == EFS_OK &&
          efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK, "the pin is gone, a stage remains");
    CHECK(cut_to(&f, cut) == EFS_OK, "B cuts into that stage's chunk");
    if (swept)
        CHECK(sweep(&f, 1) == 2, "the lane holding the stage is not swept, so nothing is retired");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &s.t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK, "the late commit");
    CHECK(gen_of(&f, ci) == G(ci, 0xC2) && visible(&f, ci) == 10, "10 bytes of the chunk, zeros beyond the cut");
    CHECK(size_now(&f) == cut, "st_size stays at the cut");
    struct efs_meta_pub p = pub_of(&f, EFS_META_LANES, 0, 0xE0); /* the file grows again */
    p.content_epoch = epoch_now(&f);
    p.new_size = FAR;
    CHECK(efs_meta_apply_publish(f.kv, &p) == EFS_OK && size_now(&f) == FAR, "extended");
    CHECK(visible(&f, ci) == 10, "still zeros beyond the cut");
    CHECK(sweep(&f, 1) == 0 && visible(&f, ci) == 10 && size_now(&f) == FAR, "and after the sweep and retire");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    printf("%s: a stage that outlived its pin, chunk %u, the lane %s\n", failures == before ? "ok" : "RED", ci,
           swept ? "reached by the sweep first" : "not yet swept");
    efs_kv_mem_free(f.kv);
}

/* The same on a lane in the inode's group (chunk 2, no stored row): the sweep does not wait for the stage, because its
 * commit is judged against the history again and refused. */
static void cell_late_home(int swept)
{
    uint64_t cut = 2ull * CS + 10;
    struct fixture f;
    struct set s;
    int before = failures;

    start(&f);
    uint32_t lsh2 = efs_kv_lane_shard(f.ino, 2);
    CHECK(lsh2 != f.ish && efs_raft_shard_group(lsh2) == efs_raft_shard_group(f.ish) &&
          efs_meta_apply_activate_lanes_at(f.kv, f.ino, 1ull << 2, f.row.content_epoch) == EFS_OK &&
          efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "lane 2, in the inode's group");
    CHECK(cut_to(&f, FAR - 4096) == EFS_OK, "a shrink far from A's bytes");
    struct efs_meta_pub p = pub_of(&f, 2, 0, 0xC2);
    p.new_size = 3ull * CS;
    p.lane_local = 0; /* as the member packs it: only the other group's lanes (pub_of() assumes lane 0 alone) */
    mint(&s.t, 90 + swept);
    s.parts = parts_for(&f, &s.t);
    s.parts.shard[s.parts.shard[0] == f.ish] = lsh2;
    CHECK(prep_chunk(&f, &s.t, &s.parts, &p) == EFS_OK, "stage chunk 2");
    CHECK(prep_pin(&f, &s.t, &s.parts, f.row.content_epoch) == EFS_OK, "pin");
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &s.t, &s.parts, EFS_TXN_COMMIT) == EFS_OK, "decide");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &s.t, f.ish, EFS_TXN_COMMIT) == EFS_OK, "resolve the inode shard");
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &s.t, T0 + 1000) == EFS_OK, "retire: the pin goes, a stage remains");
    CHECK(cut_to(&f, cut) == EFS_OK, "B cuts into that stage's chunk");
    if (swept)
        CHECK(sweep(&f, 1) == 0, "the sweep does not wait for it, and the entry is retired");
    int late = efs_meta_apply_txn_resolve(f.kv, &s.t, lsh2, EFS_TXN_COMMIT);
    CHECK(late == EFS_ERR_STALE, "the late commit is refused");
    CHECK(gen_of(&f, 2) != G(2, 0xC2) && size_now(&f) == cut, "nothing stored, st_size stays at the cut");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    printf("%s: a stage that outlived its pin in the inode's group, %s\n", failures == before ? "ok" : "RED",
           swept ? "after the sweep and retire" : "before any sweep");
    efs_kv_mem_free(f.kv);
}

/* A late stage whose claim ends inside its chunk, and a cut above the claim: the lane is swept, then the stage commits,
 * then the entry is retired. The stored image is a whole chunk, so a commit judged by its claim alone would bring back
 * the bytes beyond the cut. */
static void cell_late_tail(void)
{
    uint64_t claim = 2ull * CS + 100, cut = 2ull * CS + 1000;
    struct fixture f;
    struct set s;
    int before = failures;

    start(&f);
    uint32_t lsh2 = efs_kv_lane_shard(f.ino, 2);
    CHECK(efs_meta_apply_activate_lanes_at(f.kv, f.ino, 1ull << 2, f.row.content_epoch) == EFS_OK &&
          efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "lane 2, in the inode's group");
    CHECK(cut_to(&f, FAR - 4096) == EFS_OK, "a shrink far from A's bytes");
    struct efs_meta_pub p = pub_of(&f, 2, 0, 0xC2);
    p.new_size = claim;
    p.lane_local = 0;
    mint(&s.t, 95);
    s.parts = parts_for(&f, &s.t);
    s.parts.shard[s.parts.shard[0] == f.ish] = lsh2;
    CHECK(prep_chunk(&f, &s.t, &s.parts, &p) == EFS_OK, "stage chunk 2");
    CHECK(prep_pin(&f, &s.t, &s.parts, f.row.content_epoch) == EFS_OK, "pin");
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &s.t, &s.parts, EFS_TXN_COMMIT) == EFS_OK, "decide");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &s.t, f.ish, EFS_TXN_COMMIT) == EFS_OK, "resolve the inode shard");
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &s.t, T0 + 1000) == EFS_OK, "retire: the pin goes, a stage remains");
    CHECK(cut_to(&f, cut) == EFS_OK, "B cuts above the claim, inside the chunk");
    CHECK(sweep(&f, 0) == 0, "the sweep finishes every lane, the entry is not yet retired");
    int late = efs_meta_apply_txn_resolve(f.kv, &s.t, lsh2, EFS_TXN_COMMIT);
    CHECK(sweep(&f, 1) == 0, "the entry is retired");
    uint32_t seen = gen_of(&f, 2) == G(2, 0xC2) ? visible(&f, 2) : 0;
    printf("late commit rc=%d, a read of chunk 2 returns %u stored bytes (cut at %u)\n", late, seen, 1000u);
    CHECK(seen <= 1000, "no stored byte beyond the cut");
    CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    printf("%s: a stage that outlived its pin, cut above its claim inside its chunk\n", failures == before ? "ok" : "RED");
    efs_kv_mem_free(f.kv);
}

/* The direct publication of the same shape, judged by its claim alone: before the sweep it is stored and the cut masks
 * it, then the sweep clips it; after the sweep the lane stamp refuses it. */
static void cell_direct_tail(int swept)
{
    uint64_t claim = 2ull * CS + 100, cut = 2ull * CS + 1000;
    struct fixture f;
    int before = failures;

    start(&f);
    CHECK(efs_meta_apply_activate_lanes_at(f.kv, f.ino, 1ull << 2, f.row.content_epoch) == EFS_OK &&
          efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "lane 2, in the inode's group");
    CHECK(cut_to(&f, FAR - 4096) == EFS_OK, "a shrink far from A's bytes");
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "row");
    struct efs_meta_pub p = pub_of(&f, 2, 0, 0xC2);
    p.new_size = claim;
    p.lane_local = 0;
    CHECK(cut_to(&f, cut) == EFS_OK, "B cuts above the claim, inside the chunk");
    if (swept)
        CHECK(sweep(&f, 0) == 0, "the sweep finishes every lane, the entry is not yet retired");
    int rc = efs_meta_apply_publish(f.kv, &p);
    if (swept) {
        CHECK(rc == EFS_ERR_STALE && gen_of(&f, 2) != G(2, 0xC2), "the lane stamp refuses it");
    } else {
        CHECK(rc == EFS_OK && visible(&f, 2) == 1000, "stored, and a read stops at the cut");
    }
    CHECK(sweep(&f, 1) == 0, "the entry is retired");
    CHECK(gen_of(&f, 2) != G(2, 0xC2) || visible(&f, 2) == 1000, "no stored byte beyond the cut after the retire");
    CHECK(size_now(&f) == cut && efs_meta_apply_check(f.kv) == EFS_OK, "st_size stays at the cut");
    printf("%s: a direct publication cut above its claim inside its chunk, %s\n", failures == before ? "ok" : "RED",
           swept ? "applied after the sweep" : "applied before the sweep");
    efs_kv_mem_free(f.kv);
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
    cell_reach();
    cell_unused_lane();
    cell_late(0, 1);
    cell_late(1, 1);
    cell_late(0, EFS_META_LANES + 1);
    cell_late(1, EFS_META_LANES + 1);
    cell_late_home(0);
    cell_late_home(1);
    cell_late_tail();
    cell_direct_tail(0);
    cell_direct_tail(1);
    cell_append(0, "reserved while pinned");
    cell_append(1, "reserved before the PREPARE");
    printf("K208 old-epoch set: %d failed checks\n", failures);
    return failures != 0;
}
