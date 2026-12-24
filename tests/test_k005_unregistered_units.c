/* K005 unit gap: session-owned metadata mutations on an UNREGISTERED identity
 * and on a FENCED epoch are refused by the apply entry point, with nothing
 * changed. The mounted cell (test_k005_fenced_mutations.py) covers FENCED
 * only; these cases put the unregistered epoch into setattr (chmod), utimens,
 * unlink and rmdir by name, the four entry points that take an opid request.
 * The server applies link() and rename() as transactions, never through
 * efs_meta_apply_link/rename: their session check at apply is the PREPARE of the
 * transaction's op-id row (efs_txn_prepare_opid). Refused there means refused
 * with no row written. The host's own admission above it needs a running member
 * and is not driven here; the mounted cells are.
 */
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "efs/kv_lsm.h"
#include "efs/kv_key.h"
#include "efs/txn.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, m); return 1; } } while (0)

static int lookup_is(struct efs_kv *kv, const char *name, efs_ino_t want)
{
    struct efs_meta_dentry d;
    return efs_meta_apply_lookup(kv, 1, name, &d) == EFS_OK && d.ino == want;
}

static int mode_is(struct efs_kv *kv, efs_ino_t ino, uint32_t want)
{
    struct efs_meta_row row;
    return efs_meta_apply_get_parent_row(kv, ino, &row) == EFS_OK && (row.mode & 07777) == want;
}

static int mtime_is(struct efs_kv *kv, efs_ino_t ino, uint64_t want)
{
    struct efs_meta_row row;
    return efs_meta_apply_get_parent_row(kv, ino, &row) == EFS_OK && row.base_mtime == want;
}

static void req_for(struct efs_opid_req *q, uint8_t who, uint64_t seq, uint64_t ack)
{
    memset(q, 0, sizeof(*q));
    q->id.session_epoch = 1;
    q->id.seq = seq;
    q->ack = ack;
    q->id.client_uuid[15] = who;
}

/* PREPARE of the op-id row a link() (one shard) or rename() (two) transaction carries, on the first. */
static int ns_prepare(struct efs_kv *kv, uint8_t txn, int two_shards, const struct efs_opid_req *q, efs_ino_t ino)
{
    uint32_t sh = efs_kv_inode_shard(1);
    struct efs_txid t = {{txn}};
    struct efs_txn_parts p = {.n = two_shards ? 2 : 1, .shard = {sh, sh + 1}};
    struct efs_opid_reply reply = {.seq = q->id.seq, .rc = EFS_OK, .ino = ino};
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t n = 0;
    int rc = efs_kv_key_opid(sh, q->id.client_uuid, q->id.session_epoch, key, &n);
    return rc ? rc : efs_txn_prepare_opid(kv, &t, &p, key, n, q, &reply);
}

/* K005's named exception (ruled Dec 23): lane bootstrap. Its request carries no session, so "from a fenced
 * session" means: the file's only session is fenced when the member runs the transaction. */
static int decided(void *kv, const struct efs_txid *t, uint32_t sh, int *d) { return efs_txn_decision_get(kv, sh, t, d); }

/* the steps server_raft_host_lane_bootstrap proposes, on one store */
static int lane_bootstrap(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, uint32_t ci, uint8_t txn)
{
    struct efs_meta_lane_bootstrap q;
    int rc = efs_meta_capture_lane_bootstrap(kv, ino, gen, ci, EFS_MIN_CHUNK_SIZE, decided, kv, &q);
    if (rc)
        return rc;
    struct efs_txid t = {{txn}};
    struct efs_txn_parts p = {.n = 1, .shard = {efs_kv_inode_shard(ino)}};
    uint32_t lsh = efs_kv_lane_shard(ino, q.lane);
    if (lsh != p.shard[0])
        p.shard[p.n++] = lsh;
    for (int i = 0; i < 2 && !rc; i++) {
        uint8_t key[EFS_KV_KEY_MAX], pay[EFS_META_LANE_BOOTSTRAP_BYTES];
        uint32_t kl = 0;
        rc = efs_meta_encode_lane_bootstrap(&q, i ? q.lane : EFS_META_FENCE_INODE, key, &kl, pay);
        if (!rc)
            rc = efs_txn_apply_prepare(kv, EFS_TXN_LANE_BOOTSTRAP, &t, &p, key, kl, pay, sizeof(pay));
    }
    if (!rc)
        rc = efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, EFS_TXN_COMMIT);
    for (unsigned i = 0; i < p.n && !rc; i++)
        rc = efs_txn_resolve(kv, &t, p.shard[i], EFS_TXN_COMMIT);
    return rc;
}

struct rows { uint64_t names_and_chunks; unsigned kind[256]; };

static int add_row(void *user, const uint8_t *key, uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    struct rows *r = user;
    if (klen < 3)
        return 0;
    r->kind[key[2]]++;
    if (key[2] != EFS_KV_KIND_DENTRY && key[2] != EFS_KV_KIND_CHUNK)
        return 0;
    for (uint32_t i = 0; i < klen; i++)
        r->names_and_chunks = (r->names_and_chunks ^ key[i]) * 1099511628211u;
    for (uint32_t i = 0; i < vlen; i++)
        r->names_and_chunks = (r->names_and_chunks ^ val[i]) * 1099511628211u;
    return 0;
}

static int lane_bootstrap_case(int registered)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_attrs at = {.now = 1};
    struct efs_opid_req a;
    struct efs_meta_row row;
    struct efs_meta_stat before, after;
    struct efs_meta_writer_view view;
    efs_ino_t f = 0;
    CHECK(kv && !efs_meta_apply_init(kv, 1), "init");
    req_for(&a, 127, 1, 0);
    if (registered) {
        CHECK(!efs_session_create(kv, a.id.client_uuid, 1) && !efs_session_register(kv, a.id.client_uuid, 1, 1) &&
              !efs_session_establish(kv, 1, a.id.client_uuid, 1), "session");
        CHECK(!efs_meta_apply_create_file_log_op(kv, &at, 1, S_IFREG | 0644, "f", 0, -1, &a, &f), "create f");
    } else {
        CHECK(!efs_meta_apply_create_file(kv, &at, 1, S_IFREG | 0644, "f", &f), "create f");
    }
    CHECK(!efs_meta_apply_get_inode(kv, f, &row), "row");
    /* bytes to keep: a published chunk on lane 17 */
    CHECK(!lane_bootstrap(kv, f, row.generation, 17, 1), "bootstrap lane 17");
    struct efs_meta_pub pub = {.ino = f, .inode_gen = row.generation, .chunk_index = 17, .lane_local = 1,
                               .new_size = 1, .now = 500, .candidate_gen = 70,
                               .coding_profile_id = EFS_META_PROFILE_K2F1};
    for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; i++)
        pub.ch.nodes[i] = i + 1;
    CHECK(!efs_meta_apply_publish(kv, &pub), "publish chunk 17");
    if (registered)
        CHECK(!efs_session_begin_fence(kv, a.id.client_uuid) && !efs_session_fence_local(kv, 1, a.id.client_uuid, 2),
              "fence");
    /* the fence (or the missing session) is in force: the same identity's PREPARE is refused and writes nothing */
    CHECK(ns_prepare(kv, 9, 0, &a, f) == (registered ? EFS_ERR_FENCED : EFS_ERR_UNREGISTERED),
          "a session-carrying change from this identity was not refused");
    struct rows r0 = {0}, r1 = {0};
    CHECK(!efs_meta_apply_getattr(kv, f, decided, kv, &before) && !efs_kv_scan(kv, add_row, &r0), "before");
    CHECK(efs_meta_get_lane_writer_view(kv, f, row.generation, 18, EFS_MIN_CHUNK_SIZE, &view) == EFS_ERR_NOT_FOUND,
          "lane 18 has a row already: nothing to show");
    CHECK(!lane_bootstrap(kv, f, row.generation, 18, 2), "bootstrap lane 18 after the fence");
    CHECK(!efs_meta_apply_getattr(kv, f, decided, kv, &after) && !efs_kv_scan(kv, add_row, &r1), "after");
    CHECK(before.size == after.size && before.mtime == after.mtime && before.ctime == after.ctime &&
          before.mode == after.mode && before.nlink == after.nlink && before.uid == after.uid &&
          before.gid == after.gid && before.alloc == after.alloc, "lane bootstrap changed the attributes");
    CHECK(r0.names_and_chunks == r1.names_and_chunks && lookup_is(kv, "f", f), "it changed a name or a chunk row");
    CHECK(before.size == 1 && r0.kind[EFS_KV_KIND_DENTRY] && r0.kind[EFS_KV_KIND_CHUNK], "nothing was hashed");
    /* everything the commit adds: the lane row, its authority and content history, the transaction's decision
     * record, three version sidecars, and the lane's bit on the inode */
    for (int k = 0; k < 256; k++) {
        unsigned more = k == EFS_KV_KIND_LANE || k == EFS_KV_KIND_LANE_AUTHORITY || k == EFS_KV_KIND_CONTENT_FENCE ||
                        k == EFS_KV_KIND_DECISION ? 1 : k == EFS_KV_KIND_VER ? 3 : 0;
        CHECK(r1.kind[k] == r0.kind[k] + more, "rows the commit should not have added or removed");
    }
    CHECK(after.lanes == before.lanes + 1, "active lanes");
    /* the second one proposes nothing: server_raft_host_lane_bootstrap (raft_host.c) goes to done unless this view
     * is NOT_FOUND; and a chunk index
     * EFS_META_LANES further on is the same lane, so the same row */
    CHECK(!efs_meta_get_lane_writer_view(kv, f, row.generation, 18, EFS_MIN_CHUNK_SIZE, &view) &&
          !efs_meta_get_lane_writer_view(kv, f, row.generation, 18 + EFS_META_LANES, EFS_MIN_CHUNK_SIZE, &view),
          "the row is not found again");
    efs_kv_mem_free(kv);
    printf("K005 lane bootstrap, %s session: one lane added; size, times, names and chunk rows unchanged\n",
           registered ? "fenced" : "never registered");
    return 0;
}

int main(void)
{
    if (lane_bootstrap_case(1) || lane_bootstrap_case(0))
        return 1;
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_attrs at = {.now = 1};
    struct efs_opid_req a, b;
    efs_ino_t f = 0, d = 0;
    CHECK(kv, "kv");
    CHECK(!efs_meta_apply_init(kv, 1), "init");
    /* A is registered and established; B is never created anywhere. */
    req_for(&a, 127, 1, 0);
    CHECK(!efs_session_create(kv, a.id.client_uuid, 1), "session create");
    CHECK(!efs_session_register(kv, a.id.client_uuid, 1, 1), "session register");
    CHECK(!efs_session_establish(kv, 1, a.id.client_uuid, 1), "session establish");
    CHECK(!efs_meta_apply_create_file_log_op(kv, &at, 1, S_IFREG | 0644, "f", 0, -1, &a, &f), "create f");
    CHECK(!efs_meta_apply_mkdir(kv, &at, 1, S_IFDIR | 0755, "d", &d), "mkdir d");
    {
        /* control: the registered identity's own chmod applies, so the mode check can see a change */
        struct efs_meta_setattr sa = {.mask = EFS_META_SET_MODE, .mode = 0640};
        req_for(&a, 127, 2, 1);
        sa.request = a;
        CHECK(efs_meta_apply_setattr(kv, f, 2, &sa) == EFS_OK, "control chmod by registered identity");
        CHECK(mode_is(kv, f, 0640), "control chmod did not change the mode: the check is blind");
    }
    req_for(&b, 128, 1, 0); /* UNREGISTERED: no session row anywhere */

    /* control: the registered identity's PREPARE is accepted and writes; aborted so the fence below is not BUSY */
    uint32_t root_sh = efs_kv_inode_shard(1); /* where the op-id rows below go */
    if (root_sh != 1) {
        CHECK(!efs_session_register(kv, a.id.client_uuid, 1, root_sh), "register root shard");
        CHECK(!efs_session_establish(kv, root_sh, a.id.client_uuid, 1), "establish root shard");
    }
    for (int two = 0; two < 2; two++) {
        struct efs_opid_req q;
        struct efs_txid t = {{(uint8_t)(10 + two)}};
        req_for(&q, 127, 2, 1);
        uint64_t writes = efs_kv_mem_batches(kv);
        CHECK(ns_prepare(kv, 10 + two, two, &q, f) == EFS_OK, "control link/rename prepare by registered identity");
        CHECK(efs_kv_mem_batches(kv) > writes, "control prepare wrote nothing: the check is blind");
        CHECK(!efs_txn_resolve(kv, &t, efs_kv_inode_shard(1), EFS_TXN_ABORT), "abort control prepare");
    }

    /* --- UNREGISTERED identity: each refused with nothing changed --- */
    {
        struct efs_meta_setattr sa = {.mask = EFS_META_SET_MODE, .mode = 0600, .request = b};
        CHECK(efs_meta_apply_setattr(kv, f, 2, &sa) == EFS_ERR_UNREGISTERED, "setattr by unregistered");
        CHECK(mode_is(kv, f, 0640), "setattr by unregistered changed the mode");
    }
    {
        struct efs_meta_utimens u = {.mask = EFS_META_SET_MTIME, .mtime = 12345, .request = b};
        CHECK(efs_meta_apply_utimens(kv, f, 2, &u) == EFS_ERR_UNREGISTERED, "utimens by unregistered");
        CHECK(!mtime_is(kv, f, 12345), "utimens by unregistered changed the mtime");
    }
    CHECK(efs_meta_apply_unlink_op(kv, 1, "f", 2, &b) == EFS_ERR_UNREGISTERED, "unlink by unregistered");
    CHECK(lookup_is(kv, "f", f), "unlink by unregistered removed the name");
    CHECK(efs_meta_apply_rmdir_op(kv, 1, "d", 2, &b) == EFS_ERR_UNREGISTERED, "rmdir by unregistered");
    CHECK(lookup_is(kv, "d", d), "rmdir by unregistered removed the name");
    for (int two = 0; two < 2; two++) {
        uint64_t writes = efs_kv_mem_batches(kv);
        CHECK(ns_prepare(kv, 20 + two, two, &b, f) == EFS_ERR_UNREGISTERED,
              two ? "rename by unregistered" : "link by unregistered");
        CHECK(efs_kv_mem_batches(kv) == writes, "refused link/rename by unregistered wrote");
    }

    /* --- FENCED epoch of A: each refused with nothing changed --- */
    CHECK(!efs_session_begin_fence(kv, a.id.client_uuid), "begin fence");
    CHECK(!efs_session_fence_local(kv, 1, a.id.client_uuid, 2), "fence local");
    CHECK(root_sh == 1 || !efs_session_fence_local(kv, root_sh, a.id.client_uuid, 2), "fence local root shard");
    req_for(&a, 127, 3, 2);
    {
        struct efs_meta_setattr sa = {.mask = EFS_META_SET_MODE, .mode = 0600, .request = a};
        CHECK(efs_meta_apply_setattr(kv, f, 3, &sa) == EFS_ERR_FENCED, "setattr on fenced epoch");
        CHECK(mode_is(kv, f, 0640), "setattr on fenced epoch changed the mode");
    }
    {
        struct efs_meta_utimens u = {.mask = EFS_META_SET_MTIME, .mtime = 12345, .request = a};
        CHECK(efs_meta_apply_utimens(kv, f, 3, &u) == EFS_ERR_FENCED, "utimens on fenced epoch");
        CHECK(!mtime_is(kv, f, 12345), "utimens on fenced epoch changed the mtime");
    }
    CHECK(efs_meta_apply_unlink_op(kv, 1, "f", 3, &a) == EFS_ERR_FENCED, "unlink on fenced epoch");
    CHECK(lookup_is(kv, "f", f), "unlink on fenced epoch removed the name");
    CHECK(efs_meta_apply_rmdir_op(kv, 1, "d", 3, &a) == EFS_ERR_FENCED, "rmdir on fenced epoch");
    CHECK(lookup_is(kv, "d", d), "rmdir on fenced epoch removed the name");
    for (int two = 0; two < 2; two++) {
        uint64_t writes = efs_kv_mem_batches(kv);
        CHECK(ns_prepare(kv, 30 + two, two, &a, f) == EFS_ERR_FENCED,
              two ? "rename on fenced epoch" : "link on fenced epoch");
        CHECK(efs_kv_mem_batches(kv) == writes, "refused link/rename on fenced epoch wrote");
    }
    efs_kv_mem_free(kv);
    puts("K005 unit gap: setattr, utimens, unlink, rmdir by name, link and rename refuse an UNREGISTERED and a FENCED epoch with nothing changed");
    return 0;
}
