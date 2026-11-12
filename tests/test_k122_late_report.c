/* K122 (apply layer): a late first copy of a REPORT record for an older object (X1, ticket T1 still ADMITTED) arrives
 * after a newer object (X2, ticket T2) of the same chunk was published. Invariant: the chunk keeps X2.
 *
 * Case 1: both records carry a base generation (a CAS image): the chunk CAS (publish_inner_as, PUB_STALE
 *         EFS_PUB_STALE_BASE_CAS) refuses X1 whatever the ticket says. The guard exists.
 * Case 2: both records are aligned whole-chunk overwrites (EFS_CHUNK_BASE_UNCOND, p.unconditional = 1): the apply takes
 *         the committed generation as its expectation, so the CAS passes; only the ticket state guards. With T1 still
 *         ADMITTED the apply publishes X1 over X2. This case FAILS BY DESIGN while K122 is open (not in the Makefile).
 * Control: with T1 settled first the same record is STALE (the ticket floor).
 *
 * Usage: test_k122_late_report [cas|uncond|control]  (no argument: all, stops at the first failure) */
#include "efs/kv_key.h"
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "efs/session.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#define CHECK(c, ...) do { if (!(c)) { printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); \
                                       printf("\n"); return 1; } } while (0)

struct fx {
    struct efs_kv *kv;
    efs_ino_t ino;
    uint64_t igen, epoch;
};

static struct efs_meta_pub rec(const struct fx *f, uint64_t seq, int uncond, uint64_t expected)
{
    struct efs_meta_pub p = {0};
    p.ino = f->ino;
    p.inode_gen = f->igen;
    p.new_size = 64;
    p.content_epoch = f->epoch;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.fresh_object = 1;
    p.ticketed = 1; /* the REPORT path: publish_ticketed, no durable result */
    p.unconditional = (uint8_t)uncond;
    p.expected_gen = expected;
    p.put_fragment_len = 32;
    p.put_member_mask = 15;
    p.put_id.client_uuid[0] = 93;
    p.put_id.session_epoch = 1;
    p.put_id.seq = seq;
    p.publication_id = p.put_id;
    p.candidate_gen = efs_meta_candidate_gen(p.put_id.client_uuid, 1, seq, 0, 0);
    for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        p.ch.nodes[i] = i + 1;
        memset(p.ch.checksums[i], (int)(seq * 16 + i + 1), EFS_HASH_SIZE);
    }
    return p;
}

static int setup(struct fx *f)
{
    struct efs_meta_attrs a = {0, 0, 1};
    struct efs_meta_row row;
    f->kv = efs_kv_mem_create();
    CHECK(f->kv, "kv");
    CHECK(efs_meta_apply_init(f->kv, 1) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(f->kv, &a, EFS_ROOT_INO, S_IFREG | 0600, "k122", &f->ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &row) == EFS_OK, "inode");
    f->igen = row.generation;
    f->epoch = row.content_epoch;
    struct efs_meta_pub p = rec(f, 1, 0, 0);
    uint32_t sh = efs_kv_lane_shard(f->ino, 0);
    CHECK(efs_session_create(f->kv, p.put_id.client_uuid, 1) == EFS_OK, "session");
    CHECK(efs_session_register(f->kv, p.put_id.client_uuid, 1, sh) == EFS_OK, "register");
    CHECK(efs_session_establish(f->kv, sh, p.put_id.client_uuid, 1) == EFS_OK, "establish");
    return 0;
}

static int admit(struct fx *f, const struct efs_meta_pub *p)
{
    struct efs_put_ticket t;
    CHECK(efs_put_ticket_from_pub(p, &t) == EFS_OK, "ticket from pub");
    CHECK(efs_put_ticket_admit(f->kv, &t) == EFS_OK, "admit seq %llu", (unsigned long long)p->put_id.seq);
    return 0;
}

/* X1 (T1) and X2 (T2) admitted; X2 published; then the late X1. settle_first: settle T1 before the late copy. */
static int run(int uncond, int settle_first, const char *name)
{
    struct fx f;
    if (setup(&f))
        return 1;
    /* CAS images: X1 and X2 were both built on the empty chunk (base 0); UNCOND: the base is not compared. */
    struct efs_meta_pub x1 = rec(&f, 1, uncond, 0), x2 = rec(&f, 2, uncond, 0);
    struct efs_meta_chunk ch;
    struct efs_put_ticket t1;
    CHECK(efs_put_ticket_from_pub(&x1, &t1) == EFS_OK, "t1");
    if (admit(&f, &x1) || admit(&f, &x2))
        return 1;
    CHECK(efs_meta_apply_publish(f.kv, &x2) == EFS_OK, "REPORT(X2) applies");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK && ch.generation == x2.candidate_gen, "chunk is X2");
    if (settle_first)
        CHECK(efs_put_ticket_settle(f.kv, &t1) == EFS_OK, "settle T1");
    int rc = efs_meta_apply_publish(f.kv, &x1); /* the late first copy */
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK, "chunk readable");
    printf("%s: late REPORT(X1) rc=%d, chunk generation is %s\n", name, rc,
           ch.generation == x2.candidate_gen ? "X2 (newer stands)" : ch.generation == x1.candidate_gen ? "X1 (OLDER DATA REPLACED NEWER)" : "other");
    CHECK(rc == EFS_ERR_STALE, "late REPORT(X1) must be STALE, got %d", rc);
    CHECK(ch.generation == x2.candidate_gen, "the chunk must keep X2");
    efs_kv_mem_free(f.kv);
    return 0;
}

int main(int argc, char **argv)
{
    const char *which = argc > 1 ? argv[1] : "";
    int rc = 0;
    if (!*which || !strcmp(which, "cas"))
        rc |= run(0, 0, "cas");
    if (!*which || !strcmp(which, "control"))
        rc |= run(1, 1, "control(uncond, T1 settled)");
    if (!*which || !strcmp(which, "uncond"))
        rc |= run(1, 0, "uncond");
    if (!rc)
        puts("K122 late REPORT at the apply layer: PASS");
    return rc;
}
