/* K547 red unit: a member applies a write, a chmod and a setxattr from a session that has no open of the file.
 * A owns f (0600). B's create carries f's number, as through a damaged leader; a sound member finds it live,
 * gives B another one and puts B's open there. B then publishes to f (ticketed and fresh, as every REPORT
 * record) chmods it and sets an xattr, and all are applied. The calls are those of apply_activate_lane_cmd(),
 * apply_report_publish_cmd() apply_setattr_cmd() and apply_xattr_cmd(). Exit 1 while they apply.
 * Not in the Makefile: red until K547 is fixed. libefs.a does not build on a Mac (log_ts.c), so, from the root:
 *   echo 'int efs_log_timestamps_enabled(void){return 0;}' > /tmp/logstub.c
 *   cc -std=c99 -D_GNU_SOURCE -w -Iinclude -Isrc/common -Ideps/blake3 -I. -o /tmp/k547 tests/test_k547_grant.c \
 *     src/meta/*.c src/meta/meta_apply/*.c src/kv/*.c src/common/{common,publication,publication_ack,packed_segment,\
 *     pack_ledger,packed_reader,frag_record,telemetry,settings,record_decode,request_receipt,metrics,batch_obs,\
 *     checksum,membership,version}.c src/data/erasure.c src/sim/opid.c /tmp/logstub.c deps/blake3/blake3.c \
 *     deps/blake3/blake3_dispatch.c deps/blake3/blake3_portable.c deps/blake3/blake3_neon.c && /tmp/k547 */
#include "efs/common.h"
#include "efs/delegation.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/put_ticket.h"
#include "efs/raft.h"
#include "efs/session.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

#define T0 1000000000000000000ull

static int no_coord(void *ctx, const struct efs_txid *t, uint32_t shard, int *decision)
{
    (void)ctx, (void)t, (void)shard, (void)decision;
    return EFS_ERR_NOT_FOUND;
}

int main(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    const struct efs_meta_attrs owner = {1000, 1000, T0};
    const uint8_t b[EFS_OPID_UUID_LEN] = {0xbb};
    struct efs_opid sender = {.session_epoch = 1, .seq = 1};
    memcpy(sender.client_uuid, b, sizeof(b));
    efs_ino_t ino = 0, mine = 0;
    assert(kv && efs_meta_apply_init(kv, T0) == EFS_OK);
    assert(efs_meta_apply_create_file(kv, &owner, EFS_ROOT_INO, S_IFREG | 0600, "f", &ino) == EFS_OK);
    uint32_t dsh = efs_kv_dentry_shard(EFS_ROOT_INO, "new", EFS_META_LAYOUT_LOCAL);
    assert(efs_session_establish(kv, dsh, b, 1) == EFS_OK);
    const struct efs_meta_attrs stranger = {1001, 1001, T0 + 1};
    assert(efs_meta_apply_create_file_log_lease(kv, &stranger, EFS_ROOT_INO, S_IFREG | 0600, "new", ino,
                                                EFS_META_LAYOUT_LOCAL, NULL, b, 1, &mine) == EFS_OK);
    int foreign = 0, held = efs_lease_membership(kv, ino, 1, &sender, &foreign);
    printf("create by B carrying f's number %llu: B got %llu; B's open of f: rc %d\n",
           (unsigned long long)ino, (unsigned long long)mine, held);
    assert(mine != ino && held == EFS_ERR_STALE); /* STALE: no open row */
    int applied = 0;
    /* Chunk 1 is what K543 wrote (offset 131072): its lane is in the other group. Chunk 2: the inode's group. */
    for (uint32_t ci = 1; ci <= 2; ci++) {
        uint32_t shard = efs_kv_lane_shard(ino, ci % EFS_META_LANES), ish = efs_kv_inode_shard(ino);
        int other = efs_raft_shard_group(shard) != efs_raft_shard_group(ish);
        int est = efs_session_establish(kv, shard, b, 1);
        assert(est == EFS_OK || efs_session_accept(kv, shard, b, 1) == EFS_OK);
        assert(efs_session_accept(kv, ish, b, 1) == EFS_OK || efs_session_establish(kv, ish, b, 1) == EFS_OK);
        struct efs_meta_row row = {0};
        assert(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK);
        int act = efs_meta_apply_activate_lanes_at(kv, ino, 1ULL << ci, row.content_epoch);
        struct efs_meta_pub p = {.ino = ino, .chunk_index = ci, .now = T0 + 9, .new_size = (uint64_t)ci * 131072 + 16,
                                 .coding_profile_id = EFS_META_PROFILE_K2F1, .inode_gen = 1,
                                 .ticketed = 1, .fresh_object = 1, .put_fragment_len = 1u << 16, .put_member_mask = 7};
        p.put_id = (struct efs_opid){.session_epoch = 1, .seq = 100 + ci};
        memcpy(p.put_id.client_uuid, b, sizeof(b));
        p.publication_id = p.put_id;
        p.candidate_gen = efs_meta_candidate_gen(b, 1, p.put_id.seq, ci, 0);
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            p.ch.nodes[i] = (efs_node_id_t)(i + 1);
        struct efs_put_ticket t;
        assert(efs_put_ticket_from_pub(&p, &t) == EFS_OK && efs_put_ticket_admit(kv, &t) == EFS_OK);
        /* The other group decides from the mirrored rights, which a new file does not have there yet. */
        int rc = efs_delegation_publish_group(kv, efs_raft_shard_group(shard), ino, 1, &p.put_id, 0);
        if (!rc)
            rc = efs_meta_apply_publish(kv, &p);
        struct efs_meta_stat st = {0};
        assert(efs_meta_apply_getattr(kv, ino, no_coord, NULL, &st) == EFS_OK);
        printf("B's write to f, %s group, chunk %u: activate rc %d, publish rc %d, size %llu\n",
               other ? "other" : "inode's", ci, act, rc, (unsigned long long)st.size);
        applied += rc == EFS_OK;
    }
    struct efs_meta_setattr sa = {.mask = EFS_META_SET_MODE, .mode = 0666, .request = {.id = sender}};
    sa.request.id.seq = 5;
    int rc = efs_meta_apply_setattr(kv, ino, T0 + 10, &sa);
    struct efs_meta_row row = {0};
    assert(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK);
    printf("B's chmod 0666 of f (0600): rc %d, mode %o\n", rc, row.mode & 07777);
    applied += rc == EFS_OK;
    struct efs_opid_req q = {.id = sender, .ack = 0};
    q.id.seq = 6;
    rc = efs_meta_apply_xattr_op(kv, ino, T0 + 11, EFS_XATTR_SET, 0, (const uint8_t *)"user.k547", 9,
                                 (const uint8_t *)"B", 1, &q);
    printf("B's setxattr on f: rc %d\n", rc);
    applied += rc == EFS_OK;
    efs_kv_mem_free(kv);
    printf(applied ? "FAIL: %d of 4 changes applied without rights\n" : "PASS%.0d\n", applied);
    return applied != 0;
}
