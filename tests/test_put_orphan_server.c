/* D31 + K133 member side: actual frame decoder, durable stream sequence floor
 * and delete order of server_put_orphan_delete; mock disk. */
#include "../src/server/put_fence.c"
#include "../src/server/put_orphan.c"
#include "efs/put_orphan.h"
#include <assert.h>
#include "test_tmpdir.h"
static struct efsd_server server;
static struct efs_put_ticket expected;
static uint8_t expected_wire[EFS_PUT_TICKET_WIRE_LEN];
static int delete_rc, deletes, cleanups, syncs, sync_rc, deletes_at_sync;
/* K139: the group's answer to the member's one proof query per request. */
static int proof_rc, proof_calls;
static uint64_t proof_mask = 1;
int server_raft_host_put_orphan_proof(const struct efs_put_ticket *t, const uint32_t *at, unsigned n, uint64_t *mask)
{
    assert(n && n <= EFS_PUT_ORPHAN_BATCH_MAX && !memcmp(t[at[0]].checksums, expected.checksums, sizeof(expected.checksums)));
    proof_calls++;
    *mask = proof_rc == EFS_OK ? proof_mask : 0;
    return proof_rc;
}
__thread uint64_t efs_tls_chunk_gen;
/* The verdict of a one-item request: the request's, else the item's. */
static int del(const uint8_t *frame, uint32_t len)
{
    struct efs_msg_put_orphan_delete_reply r;
    int rc = server_put_orphan_delete(&server, frame, len, &r);
    assert(rc == r.rc);
    return rc != EFS_OK ? rc : r.item_rc[0];
}
static uint64_t stream_floor(void)
{
    uint64_t f = 0;
    assert(!server_put_stream_floor(&server, expected.id.client_uuid, expected.id.session_epoch,
                                    efs_kv_lane_shard(expected.ino, expected.ci % EFS_META_LANES), &f));
    return f;
}
int server_delete_fragment_if_sum_deferred(struct efsd_server *s, struct efs_export *ex, efs_ino_t ino,
                                           uint32_t ci, uint32_t fi, const uint8_t sum[EFS_HASH_SIZE])
{
    /* The delete names exactly this ticket's object and checksum. */
    assert(s == &server && ex->id == 1 && ino == expected.ino && ci == expected.ci && fi == 0);
    /* d: nothing is deleted before this member sealed the stream at the ticket's seq. */
    assert(stream_floor() >= expected.id.seq);
    assert(efs_tls_chunk_gen == expected.object && !memcmp(sum, expected.checksums[0], EFS_HASH_SIZE));
    deletes++;
    return delete_rc;
}
int server_gc_superseded_delete(struct efsd_server *s, efs_export_id_t eid, efs_ino_t ino,
                                uint32_t ci, uint32_t fi, uint64_t gen,
                                const uint8_t sum[EFS_HASH_SIZE], int durable)
{
    assert(s == &server && eid == 1 && ino == expected.ino && ci == expected.ci && fi == 0 &&
           gen == expected.object && !durable && !memcmp(sum, expected.checksums[0], EFS_HASH_SIZE));
    cleanups++;
    return EFS_OK;
}
/* K133: the batch's unlinks are made durable by one syncfs after every delete. */
int server_gc_sync_roots(struct efsd_server *s)
{
    assert(s == &server);
    syncs++;
    deletes_at_sync = deletes;
    return sync_rc;
}
int main(void)
{
    char root[EFS_TEST_PATH];
    efs_test_path(root, sizeof(root), "efs-put-orphan-XXXXXX");
    assert(efs_test_mkdtemp(root));
    server.storage_path_count = 1;
    server.id = 1;
    strcpy(server.storage_paths[0], root);
    pthread_mutex_init(&server.lock, NULL);
    struct efs_meta_pub p = {.ino = 4097, .inode_gen = 7, .chunk_index = 3,
                             .coding_profile_id = EFS_META_PROFILE_K2F1, .fresh_object = 1,
                             .put_fragment_len = EFS_MIN_CHUNK_SIZE / 2, .put_member_mask = 7};
    p.put_id.client_uuid[0] = 5;
    p.put_id.session_epoch = 3;
    p.put_id.seq = 11;
    p.publication_id = p.put_id;
    p.candidate_gen = efs_meta_candidate_gen(p.put_id.client_uuid, 3, 11, 3, 0);
    for (unsigned i = 0; i < 3; i++) {
        p.ch.nodes[i] = i + 1;
        memset(p.ch.checksums[i], (int)(40 + i), EFS_HASH_SIZE);
    }
    assert(!efs_put_ticket_from_pub(&p, &expected));
    assert(!efs_put_ticket_encode(&expected, expected_wire));
    uint8_t frame[EFS_PUT_ORPHAN_DELETE_LEN(2) + 1];
    efs_put_upload_wr32(frame, 1);
    efs_put_upload_wr32(frame + 4, 1);
    efs_put_upload_wr32(frame + 8, 0);
    memcpy(frame + 12, expected_wire, sizeof(expected_wire));
    const uint32_t len = EFS_PUT_ORPHAN_DELETE_LEN(1);
    /* Malformed or not ours: refused before any seal or disk work. */
    assert(del(frame, len - 1) == EFS_ERR_INVAL);
    assert(del(frame, len + 1) == EFS_ERR_INVAL);
    efs_put_upload_wr32(frame + 4, 0);
    assert(del(frame, len) == EFS_ERR_INVAL); /* n = 0 */
    efs_put_upload_wr32(frame + 4, EFS_PUT_ORPHAN_DELETE_MAX + 1);
    assert(del(frame, len) == EFS_ERR_INVAL);
    efs_put_upload_wr32(frame + 4, 1);
    frame[3] = 2;
    assert(del(frame, len) == EFS_ERR_INVAL);
    frame[3] = 1;
    frame[11] = 3;
    assert(del(frame, len) == EFS_ERR_INVAL);
    frame[11] = 1; /* fragment 1 lives on node 2 */
    assert(del(frame, len) == EFS_ERR_INVAL);
    frame[11] = 0;
    frame[12 + 16] ^= 0xff; /* epoch: the object name no longer derives */
    assert(del(frame, len) == EFS_ERR_INVAL);
    frame[12 + 16] ^= 0xff;
    assert(!deletes && !stream_floor() && !proof_calls); /* malformed items are never queried */
    /* K139: a well-formed ticket without an orphan record (a forged or stale ticket of a live
     * fragment) is refused before the seal and the delete; no answer from the group is no proof. */
    proof_mask = 0;
    assert(del(frame, len) == EFS_ERR_STALE && proof_calls == 1);
    proof_rc = EFS_ERR_BUSY;
    proof_mask = 1;
    assert(del(frame, len) == EFS_ERR_BUSY && proof_calls == 2);
    assert(!deletes && !cleanups && !stream_floor());
    proof_rc = EFS_OK;
    /* K133: a seal that fails deletes nothing (the certificate directory cannot be made). */
    {
        char blk[EFS_MAX_PATH + 80];
        snprintf(blk, sizeof(blk), "%s/meta", root);
        assert(!mkdir(blk, 0755));
        strcat(blk, "/put-stream");
        int bf = open(blk, O_WRONLY | O_CREAT, 0644);
        assert(bf >= 0 && !close(bf));
        delete_rc = EFS_OK;
        assert(del(frame, len) == EFS_ERR_IO && !deletes && !cleanups);
        assert(!unlink(blk));
    }
    /* Another body under this object name: kept and not acknowledged. */
    delete_rc = EFS_ERR_EXIST;
    efs_tls_chunk_gen = 99;
    assert(del(frame, len) == EFS_ERR_PROTO && deletes == 1 && !cleanups);
    assert(efs_tls_chunk_gen == 99);
    delete_rc = EFS_ERR_IO;
    assert(del(frame, len) == EFS_ERR_IO && !cleanups);
    /* Deleted (or already absent): durable, directories cleaned. Retries
     * repeat the same checks and answer OK again. */
    delete_rc = EFS_OK;
    syncs = 0;
    assert(del(frame, len) == EFS_OK && cleanups == 1);
    assert(syncs == 1 && deletes_at_sync == deletes); /* one sync, after the delete */
    /* A failed sync: the unlink is not known durable, so the item is not OK (nothing is acknowledged). */
    sync_rc = EFS_ERR_IO;
    assert(del(frame, len) == EFS_ERR_IO && syncs == 2);
    sync_rc = EFS_OK;
    cleanups = 1;
    assert(del(frame, len) == EFS_OK && cleanups == 2);
    assert(efs_tls_chunk_gen == 99);
    /* The member now refuses this ticket's own late PUT and any earlier one of the stream
     * (and still takes a later one); a live client needs no revocation for that. */
    struct efs_put_storage_guard g = {0};
    uint32_t sh = efs_kv_lane_shard(expected.ino, expected.ci % EFS_META_LANES);
    assert(stream_floor() == expected.id.seq);
    assert(server_put_stream_begin(&server, expected.id.client_uuid, 3, sh, expected.id.seq, &g) == EFS_ERR_STALE);
    assert(server_put_stream_begin(&server, expected.id.client_uuid, 3, sh, 1, &g) == EFS_ERR_STALE);
    assert(!server_put_stream_begin(&server, expected.id.client_uuid, 3, sh, expected.id.seq + 1, &g));
    server_put_session_end(&g);
    /* One request, two items: each answered on its own (K133 batch). Item 1 is
     * node 2's fragment: refused, and it does not disturb item 0. */
    uint8_t two[EFS_PUT_ORPHAN_DELETE_LEN(2)];
    efs_put_upload_wr32(two, 1);
    efs_put_upload_wr32(two + 4, 2);
    for (unsigned i = 0; i < 2; i++) {
        efs_put_upload_wr32(two + 8 + i * EFS_PUT_ORPHAN_ITEM_LEN, i);
        memcpy(two + 12 + i * EFS_PUT_ORPHAN_ITEM_LEN, expected_wire, sizeof(expected_wire));
    }
    struct efs_msg_put_orphan_delete_reply br;
    assert(server_put_orphan_delete(&server, two, sizeof(two), &br) == EFS_OK && br.rc == EFS_OK);
    assert(br.item_rc[0] == EFS_OK && br.item_rc[1] == EFS_ERR_INVAL);
    assert(syncs == 4); /* one per request, whatever its item count */
    /* One proof query per request, and each item needs its own bit: item 0 has no record. */
    for (unsigned i = 0; i < 2; i++)
        efs_put_upload_wr32(two + 8 + i * EFS_PUT_ORPHAN_ITEM_LEN, 0);
    proof_calls = 0;
    proof_mask = 2;
    deletes = 0;
    assert(server_put_orphan_delete(&server, two, sizeof(two), &br) == EFS_OK);
    assert(proof_calls == 1 && br.item_rc[0] == EFS_ERR_STALE && br.item_rc[1] == EFS_OK && deletes == 1);
    char cert[EFS_MAX_PATH + 80];
    pthread_mutex_t *mu;
    assert(!stream_floor_path(&server, expected.id.client_uuid, 3, sh, cert, &mu));
    assert(!unlink(cert));
    *strrchr(cert, '/') = 0;
    assert(!rmdir(cert));
    *strrchr(cert, '/') = 0;
    assert(!rmdir(cert));
    assert(!rmdir(root));
    puts("D31 member delete: own fragment only, the orphan record is proven by one batched group query before any seal or delete (K139), stream floor sealed before the checksum-guarded durable delete, late PUT "
         "refused afterwards, idempotent retry PASS");
    return 0;
}
