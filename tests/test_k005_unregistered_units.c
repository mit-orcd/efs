/* K005 unit gap: session-owned metadata mutations on an UNREGISTERED identity
 * and on a FENCED epoch are refused by the apply entry point, with nothing
 * changed. The mounted cell (test_k005_fenced_mutations.py) covers FENCED
 * only; these cases put the unregistered epoch into setattr (chmod), utimens,
 * unlink and rmdir by name, the four entry points that take an opid request.
 * link and rename take no request at the apply entry (their session check is
 * above it, in the host), so no unit here drives them.
 */
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "efs/kv_lsm.h"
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

    /* --- FENCED epoch of A: each refused with nothing changed --- */
    CHECK(!efs_session_begin_fence(kv, a.id.client_uuid), "begin fence");
    CHECK(!efs_session_fence_local(kv, 1, a.id.client_uuid, 2), "fence local");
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
    efs_kv_mem_free(kv);
    puts("K005 unit gap: setattr, utimens, unlink and rmdir by name refuse an UNREGISTERED and a FENCED epoch with nothing changed");
    return 0;
}
