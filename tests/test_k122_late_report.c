/* K122 (apply layer): a late first copy of a REPORT record for an older object (X1, ticket T1 still ADMITTED)
 * arrives after a newer object (X2, ticket T2) of the same chunk was published. The chunk keeps X2.
 *
 * The guard: the chunk row carries image_stamp (the lane seq at its image's publish) and image_owner (the PUT id that
 * published it); a ticket carries admit_stamp (the lane seq at admission). A ticketed record is refused STALE when the
 * image is newer than its ticket: same session -> the image's seq is higher; else image_stamp > admit_stamp. The
 * refused ticket is REJECTED, so an owner that still waits replays as a newer write.
 *
 * Cases (cases[]): cas, control, uncond (a), dsame, dfull (b), two (c), dtwo-same, dtwo-full (d): late copy refused,
 * X2 stands. Further: pipelined (a rewrite admitted before its predecessor published still publishes; the late
 * copy is refused), stamps (image_owner/image_stamp/admit_stamp values and that a span keeps the image's stamp),
 * admitted_after (a ticket admitted at or after the image's stamp publishes), image_after_span (below), layout (a chunk row or ticket value of another layout is refused, never misread).
 * K205, report_copy: the same record applied again writes nothing after each first verdict, and an old copy never
 * wins; every case of cases[] applies its late and its current record once more with the same check.
 *
 * Usage: test_k122_late_report [case name]  (no argument: all) */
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
        memset(p.ch.checksums[i], (int)(seq * 16 + i + 1), EFS_SUM_SIZE);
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

static int admit_ordered(struct fx *f, const struct efs_meta_pub *p, uint64_t order)
{
    struct efs_put_ticket t;
    CHECK(efs_put_ticket_from_pub(p, &t) == EFS_OK, "ticket from pub");
    t.order = order;
    CHECK(efs_put_ticket_admit(f->kv, &t) == EFS_OK, "admit seq %llu", (unsigned long long)p->put_id.seq);
    return 0;
}

static int admit(struct fx *f, const struct efs_meta_pub *p)
{
    return admit_ordered(f, p, 0);
}

/* Every row of the store, for "this apply changed nothing". */
struct image { uint8_t *b; size_t n, cap; };

static int image_row(void *user, const uint8_t *key, uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    struct image *m = user;
    size_t need = m->n + 8 + klen + vlen;
    if (need > m->cap) {
        m->cap = 2 * need;
        m->b = realloc(m->b, m->cap);
        if (!m->b)
            abort();
    }
    memcpy(m->b + m->n, &klen, 4);
    memcpy(m->b + m->n + 4, &vlen, 4);
    memcpy(m->b + m->n + 8, key, klen);
    memcpy(m->b + m->n + 8 + klen, val, vlen);
    m->n = need;
    return 0;
}

static struct image image_of(struct efs_kv *kv)
{
    struct image m = {0};
    if (efs_kv_scan(kv, image_row, &m) != EFS_OK || !m.n)
        abort();
    return m;
}

/* K205: the command goes in again (a resent copy, or the late first one): verdict `want`, every row as it was. */
static int again(struct fx *f, const struct efs_meta_pub *p, int want, const char *what)
{
    struct image before = image_of(f->kv);
    int rc = efs_meta_apply_publish(f->kv, p);
    struct image after = image_of(f->kv);
    int same = before.n == after.n && !memcmp(before.b, after.b, before.n);
    free(before.b);
    free(after.b);
    CHECK(rc == want, "%s: second apply rc %d, want %d", what, rc, want);
    CHECK(same, "%s: the second apply changed a row", what);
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
    CHECK(!lost, "X1 must not have published");
    if (!settle_first && uncond) { /* the late-image refusal: the object can never publish, its ticket is REJECTED */
        uint32_t st = 0;
        CHECK(efs_put_ticket_get(f.kv, &t1, &st) == EFS_OK && st == EFS_PUT_TICKET_REJECTED,
              "T1 is REJECTED after the refusal, state %u", st);
    }
    if (again(&f, &x1, EFS_ERR_STALE, name) || again(&f, &x2, EFS_OK, name))
        return 1;
    efs_kv_mem_free(f.kv);
    return 0;
}

/* K205: REPORT_PUBLISH may be sent twice, so the same record applies again, in either order with whatever its owner
 * did meanwhile. After each first verdict a second apply writes nothing; after a lost compare the old copy never wins,
 * before or after the owner's retry of the same object on the newer base; a record for a chunk that has no row cannot
 * publish below a truncate. */
static int report_copy(void)
{
    for (int kind = 0; kind < 3; kind++) { /* published: compared image, unconditional image, span */
        struct fx f;
        if (setup(&f))
            return 1;
        struct efs_meta_pub x = rec(&f, 93, 1, kind == 1, 0, kind == 2);
        if (admit(&f, &x))
            return 1;
        CHECK(efs_meta_apply_publish(f.kv, &x) == EFS_OK, "published (kind %d)", kind);
        if (again(&f, &x, EFS_OK, "published"))
            return 1;
        struct efs_put_ticket t;
        CHECK(efs_put_ticket_from_pub(&x, &t) == EFS_OK && efs_put_ticket_settle(f.kv, &t) == EFS_OK, "settle");
        if (again(&f, &x, EFS_ERR_STALE, "published, ticket settled"))
            return 1;
        efs_kv_mem_free(f.kv);
    }
    { /* a lost compare leaves the ticket ADMITTED: x1 was built on an empty chunk that x0 had filled already */
        struct fx f;
        if (setup(&f))
            return 1;
        struct efs_meta_pub x0 = rec(&f, 93, 1, 0, 0, 0), x1 = rec(&f, 93, 2, 0, 0, 0), retry = x1;
        retry.expected_gen = x0.candidate_gen;
        struct efs_put_ticket t1;
        struct efs_meta_chunk ch;
        uint32_t st = 0;
        if (admit(&f, &x0))
            return 1;
        CHECK(efs_meta_apply_publish(f.kv, &x0) == EFS_OK, "X0");
        if (admit(&f, &x1))
            return 1;
        if (again(&f, &x1, EFS_ERR_STALE, "lost compare, first apply") ||
            again(&f, &x1, EFS_ERR_STALE, "lost compare, second apply"))
            return 1;
        CHECK(efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_BASE_CAS, "the compare, why %d",
              efs_meta_apply_publish_stale_why());
        CHECK(efs_put_ticket_from_pub(&x1, &t1) == EFS_OK && efs_put_ticket_get(f.kv, &t1, &st) == EFS_OK &&
              st == EFS_PUT_TICKET_ADMITTED, "T1 stays ADMITTED, state %u", st);
        CHECK(efs_meta_apply_publish(f.kv, &retry) == EFS_OK, "the owner's retry on the newer base");
        CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK && ch.generation == x1.candidate_gen, "chunk");
        if (again(&f, &x1, EFS_OK, "the old copy after the retry"))
            return 1;
        efs_kv_mem_free(f.kv);
    }
    { /* a late image: the first apply rejects the ticket */
        struct fx f;
        if (setup(&f))
            return 1;
        struct efs_meta_pub x1 = rec(&f, 93, 1, 1, 0, 0), x2 = rec(&f, 94, 1, 1, 0, 0);
        if (admit(&f, &x1) || admit(&f, &x2))
            return 1;
        CHECK(efs_meta_apply_publish(f.kv, &x2) == EFS_OK, "X2");
        CHECK(efs_meta_apply_publish(f.kv, &x1) == EFS_ERR_STALE &&
              efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_LATE_IMAGE, "X1 is late");
        if (again(&f, &x1, EFS_ERR_STALE, "late image"))
            return 1;
        efs_kv_mem_free(f.kv);
    }
    { /* BUSY: a lane of the other group before its first stamp */
        struct fx f;
        if (setup(&f))
            return 1;
        struct efs_meta_pub x = rec(&f, 93, 1, 1, 0, 0);
        x.lane_local = 1;
        if (admit(&f, &x))
            return 1;
        if (again(&f, &x, EFS_ERR_BUSY, "busy, first apply") || again(&f, &x, EFS_ERR_BUSY, "busy, second apply"))
            return 1;
        efs_kv_mem_free(f.kv);
    }
    { /* a first write (base 0, no chunk row) that meets a truncate: only the lane's fence refuses it */
        struct fx f;
        if (setup(&f))
            return 1;
        struct efs_meta_pub x = rec(&f, 93, 1, 0, 0, 0);
        struct efs_meta_chunk ch;
        if (admit(&f, &x))
            return 1;
        CHECK(efs_meta_apply_content_fence(f.kv, f.ino, f.igen, 0, f.epoch, f.epoch + 1, 0, 2) == EFS_OK, "fence lane 0");
        CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_ERR_NOT_FOUND, "no chunk row");
        if (again(&f, &x, EFS_ERR_STALE, "below a truncate, first apply") ||
            again(&f, &x, EFS_ERR_STALE, "below a truncate, second apply"))
            return 1;
        CHECK(efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_LANE_EPOCH, "refused by the lane epoch, why %d",
              efs_meta_apply_publish_stale_why());
        efs_kv_mem_free(f.kv);
    }
    { /* a deleted file: the first copy settles the ticket and answers OK, a second answers OK again (K205: the
       * forwarder may send such a command twice); a publish copy after the reject is still refused. */
        struct fx f;
        if (setup(&f))
            return 1;
        struct efs_meta_pub x = rec(&f, 93, 1, 1, 0, 0);
        if (admit(&f, &x))
            return 1;
        CHECK(efs_meta_apply_publish_reject(f.kv, &x, EFS_OK) == EFS_OK, "first reject");
        CHECK(efs_meta_apply_publish_reject(f.kv, &x, EFS_OK) == EFS_OK, "second reject");
        CHECK(efs_meta_apply_publish(f.kv, &x) == EFS_ERR_STALE, "a publish copy after the reject");
        CHECK(efs_meta_apply_publish_reject(f.kv, &x, EFS_OK) == EFS_OK, "a reject copy after that");
        /* The owner's settle retires the REJECTED ticket (it was cut off from the first answer): a copy after
         * that is STALE, where the first answered OK. Known, narrow window (page). */
        struct efs_put_ticket t;
        CHECK(efs_put_ticket_from_pub(&x, &t) == EFS_OK && efs_put_ticket_settle(f.kv, &t) == EFS_OK, "settle");
        CHECK(efs_meta_apply_publish_reject(f.kv, &x, EFS_OK) == EFS_ERR_STALE, "a reject copy after the retirement");
        efs_kv_mem_free(f.kv);
    }
    puts("report_copy: a second apply of a REPORT record writes nothing; a lost compare's old copy never wins");
    return 0;
}


/* A rewrite admitted ahead of its predecessor's publish (T1, T2 admitted; X1 publishes, then X2): both publish, one
 * REPORT each. The late copy of X1 afterwards is refused. */
static int pipelined(void)
{
    struct fx f;
    if (setup(&f))
        return 1;
    struct efs_meta_pub x1 = rec(&f, 93, 1, 1, 0, 0), x2 = rec(&f, 93, 2, 1, 0, 0);
    struct efs_meta_chunk ch;
    if (admit(&f, &x1) || admit(&f, &x2))
        return 1;
    CHECK(efs_meta_apply_publish(f.kv, &x1) == EFS_OK, "REPORT(X1) applies");
    CHECK(efs_meta_apply_publish(f.kv, &x2) == EFS_OK, "REPORT(X2) applies although X1 published after T2 was admitted");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK && ch.generation == x2.candidate_gen, "chunk is X2");
    CHECK(efs_meta_apply_publish(f.kv, &x1) == EFS_OK, "the late copy of the published X1 is a no-op");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK && ch.generation == x2.candidate_gen, "X2 still stands");
    printf("pipelined: X1 and X2 each published by one REPORT, X2 stands after the late copy of X1\n");
    efs_kv_mem_free(f.kv);
    return 0;
}

/* Another client's ticket admitted AFTER an image published must publish (mutant: admit_stamp always 0, which refuses
 * it). Boundary: admission reads the lane seq the image's publish just set, so admit_stamp == image_stamp; that ticket
 * saw the image and publishes (the rule is image_stamp > admit_stamp; a >= would refuse it). A span of the first
 * client moves the lane seq on without touching the image's stamp: admit_stamp > image_stamp, the same result. */
static int admitted_after(void)
{
    for (int span = 0; span <= 1; span++) {
        struct fx f;
        if (setup(&f))
            return 1;
        struct efs_meta_pub x1 = rec(&f, 93, 1, 1, 0, 0), sp = rec(&f, 93, 2, 0, 0, 1), x2 = rec(&f, 94, 1, 1, 0, 0);
        struct efs_meta_chunk ch;
        struct efs_put_ticket t;
        uint64_t astamp = 0;
        if (admit(&f, &x1) || admit(&f, &sp))
            return 1;
        CHECK(efs_meta_apply_publish(f.kv, &x1) == EFS_OK, "X1");
        if (span)
            CHECK(efs_meta_apply_publish(f.kv, &sp) == EFS_OK, "span moves the lane seq on");
        CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK, "chunk");
        uint64_t st = ch.image_stamp;
        CHECK(st > 0, "the image has a stamp");
        if (span) { /* B's image folds the chain it read (fold rule, K38): it saw A's span, so only the stamps decide */
            x2.delta_base_n = 1;
            x2.delta_base_seq = ~0ull;
        }
        if (admit(&f, &x2))
            return 1;
        CHECK(efs_put_ticket_from_pub(&x2, &t) == EFS_OK && efs_put_ticket_admit_stamp(f.kv, &t, &astamp) == EFS_OK,
              "T2 stamp");
        CHECK(span ? astamp > st : astamp == st, "T2 admit_stamp %llu vs image_stamp %llu (span %d)",
              (unsigned long long)astamp, (unsigned long long)st, span);
        int prc = efs_meta_apply_publish(f.kv, &x2);
        CHECK(prc == EFS_OK, "B's X2 admitted after X1 published must publish (span %d), rc %d why %d", span, prc,
              efs_meta_apply_publish_stale_why());
        CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK && ch.generation == x2.candidate_gen, "chunk is X2");
        efs_kv_mem_free(f.kv);
    }
    printf("admitted_after: a ticket admitted at or after the image's stamp publishes\n");
    return 0;
}

/* image_owner / image_stamp / admit_stamp values; a span keeps the image's stamp. */
static int stamps(void)
{
    struct fx f;
    if (setup(&f))
        return 1;
    struct efs_meta_pub x1 = rec(&f, 93, 1, 1, 0, 0), x2 = rec(&f, 94, 1, 1, 0, 0), sp = rec(&f, 93, 2, 0, 0, 1);
    struct efs_meta_chunk ch;
    struct efs_put_ticket t;
    uint64_t seq0 = 99, seq1 = 99, astamp = 99;
    CHECK(efs_meta_apply_lane_seq(f.kv, f.ino, f.igen, 0, &seq0) == EFS_OK, "lane seq before");
    if (admit(&f, &x1) || admit(&f, &x2) || admit(&f, &sp))
        return 1;
    CHECK(efs_put_ticket_from_pub(&x1, &t) == EFS_OK && efs_put_ticket_admit_stamp(f.kv, &t, &astamp) == EFS_OK &&
          astamp == seq0, "T1 admit_stamp is the lane seq at admission (%llu vs %llu)", (unsigned long long)astamp, (unsigned long long)seq0);
    CHECK(efs_meta_apply_publish(f.kv, &x1) == EFS_OK, "X1");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK && ch.image_stamp > seq0 &&
          ch.image_owner.seq == 1 && ch.image_owner.client_uuid[0] == 93, "image stamp and owner after X1");
    uint64_t st1 = ch.image_stamp;
    CHECK(efs_meta_apply_lane_seq(f.kv, f.ino, f.igen, 0, &seq1) == EFS_OK && seq1 == st1, "lane seq is the stamp");
    CHECK(efs_put_ticket_from_pub(&x2, &t) == EFS_OK && efs_put_ticket_admit_stamp(f.kv, &t, &astamp) == EFS_OK &&
          astamp == seq0, "T2 admit_stamp unchanged by the publish of X1");
    /* a span of the same session: not refused, appended, keeps the image's stamp and owner */
    CHECK(efs_meta_apply_publish(f.kv, &sp) == EFS_OK, "span applies");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK && ch.image_stamp == st1 &&
          ch.image_owner.seq == 1, "a span keeps image_stamp and image_owner");
    /* client B's X2 was admitted before X1 published: a different session, stamp older -> refused */
    CHECK(efs_meta_apply_publish(f.kv, &x2) == EFS_ERR_STALE, "B's X2 admitted before X1 published is refused");
    efs_kv_mem_free(f.kv);
    return 0;
}

/* Another layout is refused, never misread: a chunk row without the K122 tail, or with a wrong mark; a ticket value
 * of the old length. */
static int layout(void)
{
    struct fx f;
    if (setup(&f))
        return 1;
    struct efs_meta_pub x1 = rec(&f, 93, 1, 1, 0, 0);
    struct efs_meta_chunk ch;
    uint8_t key[EFS_KV_KEY_MAX], val[1024];
    uint32_t kl = 0, vn = sizeof(val);
    if (admit(&f, &x1))
        return 1;
    CHECK(efs_meta_apply_publish(f.kv, &x1) == EFS_OK, "X1");
    CHECK(efs_kv_key_chunk(efs_kv_lane_shard(f.ino, 0), f.ino, f.igen, 0, 0, key, &kl) == EFS_OK &&
          efs_kv_get(f.kv, key, kl, val, &vn) == EFS_OK && vn > 48, "raw row");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK, "row readable");
    CHECK(efs_kv_put(f.kv, key, kl, val, vn - 48) == EFS_OK, "write the row without the tail");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_ERR_PROTO, "a row of the old length is refused");
    val[vn - 48] ^= 0xff;
    CHECK(efs_kv_put(f.kv, key, kl, val, vn) == EFS_OK, "write the row with a wrong mark");
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_ERR_PROTO, "a row with a wrong mark is refused");
    /* ticket values: the old 180-byte length is refused by the row decoder */
    uint8_t tk[EFS_PUT_TICKET_KEY_LEN] = {0}, tv[EFS_PUT_TICKET_VAL_LEN] = {0};
    struct efs_put_ticket t;
    uint32_t state;
    tk[2] = EFS_KV_KIND_PUT_TICKET;
    tv[3] = 1;
    tv[7] = EFS_PUT_TICKET_ADMITTED;
    CHECK(efs_put_ticket_row_decode(tk, sizeof(tk), tv, EFS_PUT_TICKET_VAL_LEN - 8, &t, &state) == EFS_ERR_PROTO,
          "a ticket value of the old length is refused");
    efs_kv_mem_free(f.kv);
    return 0;
}

/* S3: one session's flushes admit tickets in the order the slot locks drop, not the order the bytes were snapshotted.
 * F1 snapshots the old bytes (order 10) and F2 the newer (order 20); F2 admits seq 100, F1 admits seq 101 and lands. REPORT(F2)
 * publishes; the delayed copy of F1 (seq 101 > 100: the sequence says "newer") must still be refused. */
static int snapshot_order(void)
{
    struct fx f;
    if (setup(&f))
        return 1;
    struct efs_meta_pub newer = rec(&f, 93, 100, 1, 0, 0), older = rec(&f, 93, 101, 1, 0, 0);
    struct efs_meta_chunk ch;
    if (admit_ordered(&f, &newer, 20) || admit_ordered(&f, &older, 10))
        return 1;
    CHECK(efs_meta_apply_publish(f.kv, &newer) == EFS_OK, "REPORT(newer bytes, seq 100) applies");
    int rc = efs_meta_apply_publish(f.kv, &older); /* the delayed copy */
    CHECK(efs_meta_apply_get_chunk(f.kv, f.ino, 0, &ch) == EFS_OK, "chunk readable");
    printf("snapshot_order: delayed REPORT(older bytes, seq 101) rc=%d, chunk is %s\n", rc,
           ch.generation == older.candidate_gen ? "OLDER (bug)" : "NEWER");
    CHECK(rc == EFS_ERR_STALE, "the older snapshot is refused, got %d", rc);
    CHECK(ch.generation == newer.candidate_gen, "the newer bytes stand");
    /* the reverse order (snapshot order agrees with the sequence) still publishes both */
    struct efs_meta_pub a = rec(&f, 94, 5, 1, 0, 0), b = rec(&f, 94, 6, 1, 0, 0);
    if (admit_ordered(&f, &a, 30) || admit_ordered(&f, &b, 40))
        return 1;
    CHECK(efs_meta_apply_publish(f.kv, &a) == EFS_OK && efs_meta_apply_publish(f.kv, &b) == EFS_OK, "ordered pair publishes");
    efs_kv_mem_free(f.kv);
    return 0;
}

/* K512's repair in view: an older whole image (order 2) reaches the host after the same session's newer span (order 3).
 * A span keeps the row's image order, so late_image() lets the older image through; the span list is what refuses it. */
static int image_after_span(void)
{
    static const struct { const char *name; int uncond, names_span, want; } arm[] = {
        {"CAS image built before the span", 0, 0, EFS_ERR_STALE},
        {"unconditional image built before the span", 1, 0, EFS_ERR_STALE},
        {"control: unconditional image whose list number reaches the span's", 1, 1, EFS_OK},
    };
    for (unsigned i = 0; i < sizeof(arm) / sizeof(arm[0]); i++) {
        struct fx f;
        if (setup(&f))
            return 1;
        struct efs_meta_pub base = rec(&f, 93, 1, 1, 0, 0), span = rec(&f, 93, 3, 0, 0, 1);
        struct efs_meta_pub older = rec(&f, 93, 2, arm[i].uncond, base.candidate_gen, 0);
        if (admit_ordered(&f, &base, 1) || admit_ordered(&f, &older, 2) || admit_ordered(&f, &span, 3))
            return 1;
        CHECK(efs_meta_apply_publish(f.kv, &base) == EFS_OK, "base image");
        CHECK(efs_meta_apply_publish(f.kv, &span) == EFS_OK, "newer span");
        if (arm[i].names_span) {
            struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
            uint32_t n = 0;
            CHECK(efs_meta_apply_get_chunk_deltas(f.kv, f.ino, 0, ds, EFS_CHUNK_DELTA_MAX, &n,
                                                  &older.delta_base_seq) == EFS_OK && n == 1, "span list");
        }
        int rc = efs_meta_apply_publish(f.kv, &older);
        printf("image_after_span: %s: rc=%d\n", arm[i].name, rc);
        CHECK(rc == arm[i].want, "%s: rc %d, want %d", arm[i].name, rc, arm[i].want);
        efs_kv_mem_free(f.kv);
    }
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
    if (!*which || !strcmp(which, "pipelined"))
        rc |= pipelined();
    if (!*which || !strcmp(which, "admitted_after"))
        rc |= admitted_after();
    if (!*which || !strcmp(which, "stamps"))
        rc |= stamps();
    if (!*which || !strcmp(which, "layout"))
        rc |= layout();
    if (!*which || !strcmp(which, "snapshot_order"))
        rc |= snapshot_order();
    if (!*which || !strcmp(which, "image_after_span"))
        rc |= image_after_span();
    if (!*which || !strcmp(which, "report_copy"))
        rc |= report_copy();
    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++)
        if (!*which || !strcmp(which, cases[i].name))
            rc |= run(cases[i].name, cases[i].two, cases[i].uncond, cases[i].x1d, cases[i].x2d, cases[i].settle);
    if (!rc)
        puts("K122 late REPORT at the apply layer: PASS");
    return rc;
}
