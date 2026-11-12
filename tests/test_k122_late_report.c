/* K122 (apply layer): a late first copy of a REPORT record for an older object (X1, ticket T1 still ADMITTED) arrives
 * after a newer object (X2, ticket T2) of the same chunk was published. Invariant: the chunk keeps X2.
 *
 * Case 1: both records carry a base generation (a CAS image): the chunk CAS (publish_inner_as, PUB_STALE
 *         EFS_PUB_STALE_BASE_CAS) refuses X1 whatever the ticket says. The guard exists.
 * Case 2: both records are aligned whole-chunk overwrites (EFS_CHUNK_BASE_UNCOND, p.unconditional = 1): the apply takes
 *         the committed generation as its expectation, so the CAS passes; only the ticket state guards. With T1 still
 *         ADMITTED the apply publishes X1 over X2. This case FAILS BY DESIGN while K122 is open (not in the Makefile).
 * Cases with a span X1 (dfull, dtwo-full): the APPLY layer has no guard when X2 is a whole-chunk image (the span is
 *         appended over it). The host (raft_host.c host_pub_pack_inner, 'span-base') refuses a span whose base_gen is not
 *         the current chunk generation before the entry is proposed, so these two fail here and pass live; this test
 *         calls the apply directly and does not run that host check.
 * Control: with T1 settled first the same record is STALE (the ticket floor).
 *
 * Usage: test_k122_late_report [case name, see cases[]]  (no argument: all) */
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

/* who: the client (session uuid byte); delta: a span record of [0,16) instead of a chunk image */
static struct efs_meta_pub rec(const struct fx *f, uint8_t who, uint64_t seq, int uncond, uint64_t expected, int delta)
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
    p.put_id.client_uuid[0] = who;
    if (delta) {
        p.delta_off = 0;
        p.delta_len = 16;
    }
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
    uint32_t sh = efs_kv_lane_shard(f->ino, 0);
    for (uint8_t who = 93; who <= 94; who++) { /* client A = 93, client B = 94 */
        struct efs_meta_pub p = rec(f, who, 1, 0, 0, 0);
        CHECK(efs_session_create(f->kv, p.put_id.client_uuid, 1) == EFS_OK, "session");
        CHECK(efs_session_register(f->kv, p.put_id.client_uuid, 1, sh) == EFS_OK, "register");
        CHECK(efs_session_establish(f->kv, sh, p.put_id.client_uuid, 1) == EFS_OK, "establish");
    }
    return 0;
}

static int admit(struct fx *f, const struct efs_meta_pub *p)
{
    struct efs_put_ticket t;
    CHECK(efs_put_ticket_from_pub(p, &t) == EFS_OK, "ticket from pub");
    CHECK(efs_put_ticket_admit(f->kv, &t) == EFS_OK, "admit seq %llu", (unsigned long long)p->put_id.seq);
    return 0;
}

/* X1 (T1, client A) and X2 (T2, client A or B) admitted; X2 published; then the late X1. settle_first: settle T1 before
 * the late copy. x1d/x2d: the record is a span, not a chunk image. uncond: whole-chunk image (base not compared). */
static int run(const char *name, int two, int uncond, int x1d, int x2d, int settle_first)
{
    struct fx f;
    if (setup(&f))
        return 1;
    /* CAS images: X1 and X2 were both built on the empty chunk (base 0); UNCOND: the base is not compared. */
    uint8_t b = two ? 94 : 93;
    struct efs_meta_pub x1 = rec(&f, 93, 1, uncond, 0, x1d), x2 = rec(&f, b, two ? 1 : 2, uncond, 0, x2d);
    struct efs_meta_chunk ch;
    struct efs_put_ticket t1;
    CHECK(efs_put_ticket_from_pub(&x1, &t1) == EFS_OK, "t1");
    if (admit(&f, &x1) || admit(&f, &x2))
        return 1;
    CHECK(efs_meta_apply_publish(f.kv, &x2) == EFS_OK, "REPORT(X2) applies");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK, "chunk readable");
    if (settle_first)
        CHECK(efs_put_ticket_settle(f.kv, &t1) == EFS_OK, "settle T1");
    int rc = efs_meta_apply_publish(f.kv, &x1); /* the late first copy */
    struct efs_meta_chunk after;
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &after) == EFS_OK, "chunk readable");
    /* for a span X1 the loss shows as rc OK (the older span is appended over X2); for an image as the generation */
    int lost = rc == EFS_OK && (x1d ? 1 : after.generation == x1.candidate_gen);
    printf("%s: late REPORT(X1) rc=%d -> %s\n", name, rc, lost ? "X1 PUBLISHED OVER X2 (newer data lost)" : "X2 stands");
    CHECK(rc == EFS_ERR_STALE, "late REPORT(X1) must be STALE, got %d", rc);
    efs_kv_mem_free(f.kv);
    return 0;
}

static const struct { const char *name; int two, uncond, x1d, x2d, settle; } cases[] = {
    {"cas", 0, 0, 0, 0, 0},                 /* same client, CAS images: guard exists */
    {"control", 0, 1, 0, 0, 1},             /* same client, whole-chunk, T1 settled first */
    {"uncond", 0, 1, 0, 0, 0},              /* (a) same client, whole-chunk */
    {"dsame", 0, 0, 1, 1, 0},               /* same client, spans of one range: overlap guard */
    {"dfull", 0, 1, 1, 0, 0},               /* (b) same client, X1 span, X2 whole-chunk image */
    {"two", 1, 1, 0, 0, 0},                 /* (c) two clients, whole-chunk */
    {"dtwo-same", 1, 0, 1, 1, 0},           /* two clients, spans of one range: overlap guard */
    {"dtwo-full", 1, 1, 1, 0, 0},           /* (d) two clients, X1 span, X2 whole-chunk image */
};

int main(int argc, char **argv)
{
    const char *which = argc > 1 ? argv[1] : "";
    int rc = 0;
    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++)
        if (!*which || !strcmp(which, cases[i].name))
            rc |= run(cases[i].name, cases[i].two, cases[i].uncond, cases[i].x1d, cases[i].x2d, cases[i].settle);
    if (!rc)
        puts("K122 late REPORT at the apply layer: PASS");
    return rc;
}
