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

int main(void)
{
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
