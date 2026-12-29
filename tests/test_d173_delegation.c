/* D173: a metadata-only member never offers or creates a delegation. Both arms drive the four places that write
 * delegation rows (a create's adopting open, a close that leaves one holder, unlink, reap): a full member writes
 * them (the control), a metadata-only member writes none and takes an identified SETATTR without a size. */
#include "efs/delegation.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/session.h"
#include "../src/server/metadata_only.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#define CHECK(c) do { if (!(c)) { fprintf(stderr, "FAIL line %d (metadata-only %d)\n", __LINE__, never); exit(1); } } while (0)

static int never;
static const struct efs_meta_attrs at = {1000, 1000, 1000000000ull};
static unsigned kinds[256];

static int count(void *ctx, const uint8_t *key, uint32_t len, const uint8_t *value, uint32_t vlen)
{
    (void)ctx; (void)value; (void)vlen;
    if (len >= 3) kinds[key[2]]++;
    return 0;
}
static unsigned rows(struct efs_kv *kv, unsigned kind)
{
    memset(kinds, 0, sizeof(kinds));
    CHECK(efs_kv_scan_prefix(kv, NULL, 0, count, NULL) == EFS_OK);
    return kinds[kind];
}

/* Operation `seq` of mount `who`. */
static struct efs_opid_req op(int who, uint64_t seq)
{
    struct efs_opid_req q = {0};
    q.id.client_uuid[0] = (uint8_t)who;
    q.id.session_epoch = 1;
    q.id.seq = seq;
    q.ack = seq - 1;
    return q;
}
static struct efs_kv *cluster(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    CHECK(kv && efs_meta_apply_init(kv, at.now) == EFS_OK);
    for (int who = 1; who <= 2; who++) {
        struct efs_opid_req q = op(who, 1);
        CHECK(efs_session_create(kv, q.id.client_uuid, 1) == EFS_OK);
        for (uint32_t shard = 1; shard <= 2; shard++) {
            CHECK(efs_session_register(kv, q.id.client_uuid, 1, shard) == EFS_OK);
            CHECK(efs_session_establish(kv, shard, q.id.client_uuid, 1) == EFS_OK);
        }
    }
    return kv;
}
/* A create that keeps the file open, adopted by the creator's first open (session.c: created). */
static efs_ino_t create_open(struct efs_kv *kv, const char *name, uint64_t *gen)
{
    struct efs_opid_req q = op(1, 2), adopt = op(1, 3);
    struct efs_meta_row row;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_create_file_log_pending(kv, &at, EFS_ROOT_INO, S_IFREG | 0600, name, 0, -1, &q,
                                                 q.id.client_uuid, 1, &ino) == EFS_OK);
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK);
    *gen = row.generation;
    CHECK(efs_lease_guarded_edge(kv, ino, *gen, &adopt, EFS_LEASE_EDGE_OPEN | EFS_LEASE_EDGE_CLEAR_PENDING,
                                 q.id.seq) == EFS_OK);
    return ino;
}
/* What the two groups' commits do after a grant, so that an unlink may take the rights back. */
static void mirror(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    struct efs_delegation d;
    CHECK(efs_delegation_get(kv, ino, gen, &d) == EFS_OK);
    if (!d.mirror_pending) return;
    uint8_t cmd[EFS_MD_DELEG_MIRROR_LEN];
    efs_delegation_mirror_command(ino, gen, &d, cmd);
    cmd[1] = EFS_MD_SESS_DELEG_MIRROR;
    CHECK(efs_delegation_mirror_apply(kv, cmd) == EFS_OK);
    cmd[1] = EFS_MD_SESS_DELEG_SYNC;
    CHECK(efs_delegation_mirror_apply(kv, cmd) == EFS_OK);
}

int main(void)
{
    /* a mount's delegation calls go through the session command; the other sub-commands stay */
    uint8_t call[2] = {EFS_MD_CMD_SESSION, EFS_MD_SESS_DELEGATE};
    CHECK(metadata_only_command_refused(call, 2));
    call[1] = EFS_MD_SESS_DELEG_SYNC;
    CHECK(metadata_only_command_refused(call, 2));
    call[1] = EFS_MD_SESS_DELEGATE - 1;
    CHECK(!metadata_only_command_refused(call, 2));
    call[1] = EFS_MD_SESS_DELEG_SYNC + 1;
    CHECK(!metadata_only_command_refused(call, 2));
    call[1] = EFS_MD_SESS_REGISTER;
    CHECK(!metadata_only_command_refused(call, 2));
    for (never = 0; never < 2; never++) {
        efs_delegation_never = never;
        uint64_t gen;

        /* 1. created: then chmod by the creator, naming its operation. */
        struct efs_kv *kv = cluster();
        efs_ino_t ino = create_open(kv, "made", &gen);
        CHECK((rows(kv, EFS_KV_KIND_DELEGATION) == 0) == never);
        struct efs_meta_setattr sa = {.request = op(1, 4), .mask = EFS_META_SET_MODE, .mode = 0640};
        CHECK(efs_meta_apply_setattr(kv, ino, at.now + 1, &sa) == (never ? EFS_OK : EFS_ERR_STALE));

        /* 2. unlink of the closed file (namespace.c: reclaim). */
        mirror(kv, ino, gen);
        CHECK((rows(kv, EFS_KV_KIND_DELEGATION_MIRROR) == 0) == never);
        struct efs_opid_req shut = op(1, 5);
        CHECK(efs_lease_guarded_edge(kv, ino, gen, &shut, EFS_LEASE_EDGE_CLOSE, 0) == EFS_OK);
        CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "made", at.now + 2) == EFS_OK);
        CHECK((rows(kv, EFS_KV_KIND_DELEGATION_EVENT) == 0) == never);

        /* 3. reap: unlinked while open, reclaimed after the close (reclaim.c). */
        efs_kv_mem_free(kv);
        kv = cluster();
        ino = create_open(kv, "held", &gen);
        mirror(kv, ino, gen);
        CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "held", at.now + 2) == EFS_OK);
        CHECK(!rows(kv, EFS_KV_KIND_DELEGATION_EVENT));
        shut = op(1, 5);
        CHECK(efs_lease_guarded_edge(kv, ino, gen, &shut, EFS_LEASE_EDGE_CLOSE, 0) == EFS_OK);
        CHECK(efs_meta_apply_orphan_reclaim(kv, ino, gen) == EFS_OK);
        CHECK((rows(kv, EFS_KV_KIND_DELEGATION_EVENT) == 0) == never);

        /* 4. a close that leaves one holder (session.c: offer). */
        efs_kv_mem_free(kv);
        kv = cluster();
        CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0600, "shared", &ino) == EFS_OK);
        struct efs_meta_row row;
        CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK);
        struct efs_opid_req a = op(1, 2), b = op(2, 2), a_shut = op(1, 3);
        CHECK(efs_lease_guarded_edge(kv, ino, row.generation, &a, EFS_LEASE_EDGE_OPEN, 0) == EFS_OK);
        CHECK(efs_lease_guarded_edge(kv, ino, row.generation, &b, EFS_LEASE_EDGE_OPEN, 0) == EFS_OK);
        CHECK(efs_lease_guarded_edge(kv, ino, row.generation, &a_shut, EFS_LEASE_EDGE_CLOSE, 0) == EFS_OK);
        CHECK((rows(kv, EFS_KV_KIND_DELEGATION_EVENT) == 0) == never);
        CHECK((rows(kv, EFS_KV_KIND_DELEGATION) == 0) == never);
        CHECK(!rows(kv, EFS_KV_KIND_DELEGATION_MIRROR));
        efs_kv_mem_free(kv);
        printf("%s member PASS\n", never ? "metadata-only" : "full");
    }
    return 0;
}
