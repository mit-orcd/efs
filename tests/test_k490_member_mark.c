/* K490 (red on devel): a proof that finds a published fragment lost must leave it marked degraded, so the rebuild
 * restores it and a later fsync() returns 0; the member does it, not the client, which writes no mark with fewer
 * than two proven copies.
 *
 * The real put_upload.c (server_data_prove) on the stubs of test_put_upload_server.c.
 * Linux: make tests/test_k490_member_mark && ./tests/test_k490_member_mark */
#define K490_OWN_STORE_PROVE
#define main put_upload_main
#include "test_put_upload_server.c"
#undef main

static uint32_t verdict_of_store;
int server_store_prove(struct efsd_server *s, struct efs_export *ex, struct server_prove_item *it, uint32_t n)
{
    (void)s; (void)ex;
    for (uint32_t k = 0; k < n; k++)
        it[k].verdict = verdict_of_store;
    return EFS_OK;
}
static int marked, mark_answer;
int server_raft_host_recovery_mark(const struct efs_meta_degraded *d)
{
    assert(d->ino == expected.ino && d->object_gen == expected.object && d->missing_mask == 1);
    marked++;
    return mark_answer;
}

static int arm(const char *name, uint32_t store, int answer, int want_marks, uint32_t want)
{
    uint8_t body[sizeof(struct efs_msg_data_prove) + sizeof(struct efs_data_prove_item)] = {0};
    struct efs_msg_data_prove *q = (void *)body;
    struct efs_data_prove_item *it = (void *)(q + 1);
    uint32_t got[1] = {0}, count = 0;
    q->count = 1;
    it->slot = 0;
    memcpy(it->ticket, expected_wire, sizeof(expected_wire));
    verdict_of_store = store;
    mark_answer = answer;
    marked = 0;
    int rc = server_data_prove(&server, body, sizeof(body), got, &count);
    int ok = rc == EFS_OK && count == 1 && got[0] == want && marked == want_marks;
    printf("K490 %-40s verdict %u marks %d, want %u and %d: %s\n", name, got[0], marked, want, want_marks,
           ok ? "ok" : "FAIL");
    return !ok;
}

int main(void)
{
    server.id = 1;
    pthread_mutex_init(&server.lock, NULL);
    export.id = 1;
    export.chunk_size = EFS_DEFAULT_CHUNK_SIZE;
    struct efs_meta_pub p = {.ino = 4097, .inode_gen = 7, .coding_profile_id = EFS_META_PROFILE_K2F1,
                             .fresh_object = 1, .put_fragment_len = EFS_MIN_CHUNK_SIZE / 2, .put_member_mask = 15};
    p.put_id.client_uuid[0] = 1;
    p.put_id.session_epoch = 1;
    p.put_id.seq = 1;
    p.publication_id = p.put_id;
    p.candidate_gen = efs_meta_candidate_gen(p.put_id.client_uuid, 1, 1, 0, 0);
    for (unsigned i = 0; i < 3; i++)
        p.ch.nodes[i] = i + 1;
    assert(!efs_put_ticket_from_pub(&p, &expected) && !efs_put_ticket_encode(&expected, expected_wire));
    authority_state = EFS_PUT_TICKET_PUBLISHED;
    int bad = 0;
    bad |= arm("proven (control)", EFS_PROVE_PROVEN, EFS_OK, 0, EFS_PROVE_PROVEN);
    bad |= arm("lost, mark written", EFS_PROVE_ABSENT, EFS_OK, 1, EFS_PROVE_ABSENT);
    bad |= arm("lost, another slot already marked", EFS_PROVE_ABSENT, EFS_ERR_STALE, 1, EFS_PROVE_ABSENT);
    bad |= arm("lost, object superseded", EFS_PROVE_ABSENT, EFS_ERR_NOT_FOUND, 1, EFS_PROVE_ABSENT);
    bad |= arm("lost, no leader: ask again", EFS_PROVE_ABSENT, EFS_ERR_BUSY, 1, EFS_PROVE_ERROR);
    /* A batch with no leader waits for one once. */
    uint8_t two[sizeof(struct efs_msg_data_prove) + 2 * sizeof(struct efs_data_prove_item)] = {0};
    struct efs_msg_data_prove *q = (void *)two;
    struct efs_data_prove_item *it = (void *)(q + 1);
    uint32_t got[2] = {0}, count = 0;
    q->count = 2;
    for (int i = 0; i < 2; i++)
        memcpy(it[i].ticket, expected_wire, sizeof(expected_wire));
    verdict_of_store = EFS_PROVE_ABSENT;
    mark_answer = EFS_ERR_BUSY;
    marked = 0;
    assert(server_data_prove(&server, two, sizeof(two), got, &count) == EFS_OK && count == 2);
    bad |= !(marked == 1 && got[0] == EFS_PROVE_ERROR && got[1] == EFS_PROVE_ERROR);
    printf("K490 two lost, no leader: marks %d verdicts %u %u\n", marked, got[0], got[1]);
    printf("K490 %s\n", bad ? "FAIL" : "PASS");
    return bad;
}
