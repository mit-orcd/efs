/* K547 red unit: a member applies a write, and a chmod, from a session that never had the file open.
 * B holds no lease on A's 0600 file and was offered no rights, and both changes are applied. The write goes
 * through the calls apply_report_publish_cmd() makes for one record (session, delegation, publish; the PUT
 * ticket is not run), the chmod through apply_setattr_cmd()'s two (session, setattr). Exit 1 while they apply.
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
    efs_ino_t ino = 0;
    assert(kv && efs_meta_apply_init(kv, T0) == EFS_OK);
    assert(efs_meta_apply_create_file(kv, &owner, EFS_ROOT_INO, S_IFREG | 0600, "f", &ino) == EFS_OK);
    int applied = 0;
    /* One record on a lane of the inode's own group and one on a lane of the other group. */
    for (uint8_t want = 0; want < 2; want++) {
        uint32_t home = efs_raft_shard_group(efs_kv_inode_shard(ino)), ci = 1;
        while ((efs_raft_shard_group(efs_kv_lane_shard(ino, ci % EFS_META_LANES)) != home) != want)
            ci++;
        uint32_t shard = efs_kv_lane_shard(ino, ci % EFS_META_LANES);
        assert(efs_session_establish(kv, shard, b, 1) == EFS_OK);
        struct efs_meta_pub p = {.ino = ino, .chunk_index = ci, .now = T0 + 9, .candidate_gen = 77 + want,
                                 .new_size = (uint64_t)ci * 131072 + 16,
                                 .coding_profile_id = EFS_META_PROFILE_K2F1, .inode_gen = 1};
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            p.ch.nodes[i] = (efs_node_id_t)(i + 1);
        assert(efs_session_accept(kv, shard, b, 1) == EFS_OK);
        /* The other group decides from the mirrored rights, which a new file does not have there yet. */
        int rc = efs_delegation_publish_group(kv, efs_raft_shard_group(shard), ino, 1, &sender, 0);
        if (!rc)
            rc = efs_meta_apply_publish(kv, &p);
        struct efs_meta_stat st = {0};
        assert(efs_meta_apply_getattr(kv, ino, no_coord, NULL, &st) == EFS_OK);
        printf("write by a session with no open, %s group, chunk %u: rc %d, size %llu\n",
               want ? "other" : "inode's", ci, rc, (unsigned long long)st.size);
        applied += rc == EFS_OK;
    }
    uint32_t shard = efs_kv_inode_shard(ino);
    assert(efs_session_establish(kv, shard, b, 1) == EFS_OK || efs_session_accept(kv, shard, b, 1) == EFS_OK);
    struct efs_meta_setattr sa = {.mask = EFS_META_SET_MODE, .mode = 0666};
    int rc = efs_meta_apply_setattr(kv, ino, T0 + 10, &sa);
    struct efs_meta_row row = {0};
    assert(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK);
    printf("chmod 0666 of the 0600 file by that session: rc %d, mode %o\n", rc, row.mode & 07777);
    applied += rc == EFS_OK;
    efs_kv_mem_free(kv);
    printf(applied ? "FAIL: %d of 3 changes applied without rights\n" : "PASS%.0d\n", applied);
    return applied != 0;
}
