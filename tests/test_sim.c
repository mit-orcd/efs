/* Deterministic simulator: RF=3 Raft + KV apply SM + mem store/loop.
 * Same seed must replay the same history. */
#include "efs/sim.h"
#include "efs/opid.h"
#include "efs/common.h"
#include "efs/kv_key.h"
#include "efs/txn.h"
#include "efs/lock.h"
#include "efs/meta_apply.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static int failures = 0;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, msg);     \
            failures++;                                                       \
        }                                                                     \
    } while (0)

static struct efs_sim *mk(uint64_t seed)
{
    struct efs_sim_cfg cfg = { .seed = seed, .nservers = 3, .nclients = 2 };
    return efs_sim_new(&cfg);
}

static void test_replay(void)
{
    struct efs_sim *a = mk(42);
    struct efs_sim *b = mk(42);
    efs_ino_t ia = 0, ib = 0;
    uint64_t ha, hb;

    CHECK(a && b, "create");
    CHECK(efs_sim_create(a, 0, EFS_ROOT_INO, S_IFREG | 0644, "f", &ia) == EFS_OK,
          "a create");
    CHECK(efs_sim_create(b, 0, EFS_ROOT_INO, S_IFREG | 0644, "f", &ib) == EFS_OK,
          "b create");
    CHECK(ia == ib && ia != 0, "same ino");
    ha = efs_sim_history(a);
    hb = efs_sim_history(b);
    CHECK(ha == hb && ha != 0, "history");
    efs_sim_free(a);
    efs_sim_free(b);
}

static void test_table(void)
{
    struct efs_sim *s = mk(7);
    efs_ino_t a = 0, b = 0, g = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "a", &a) == EFS_OK,
          "create a");
    CHECK(efs_sim_create(s, 1, EFS_ROOT_INO, S_IFREG | 0644, "b", &b) == EFS_OK,
          "create b");
    CHECK(a && b && a != b, "unique inos");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "a", &g) == EFS_ERR_EXIST,
          "dup name");
    CHECK(efs_sim_lookup(s, 1, EFS_ROOT_INO, "a", &g) == EFS_OK && g == a, "lookup");
    CHECK(efs_sim_unlink(s, 0, EFS_ROOT_INO, "a") == EFS_OK, "unlink");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "a", &g) == EFS_ERR_NOT_FOUND,
          "gone");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_export_mkfs(void)
{
    struct efs_sim *s = mk(91);
    struct efs_meta_stat st;
    efs_ino_t f = 0, g = 0;
    int lid;

    CHECK(s, "mk");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK, "root getattr");
    CHECK(S_ISDIR(st.mode) && st.nlink == 2 && st.ino == EFS_ROOT_INO, "root");
    CHECK(efs_sim_mkfs(s) == EFS_OK, "idempotent mkfs");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK && st.nlink == 2,
          "root after retry");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "f", &f) == EFS_OK,
          "create");
    lid = efs_sim_meta_leader(s);
    CHECK(lid >= 0, "leader");
    CHECK(efs_sim_crash(s, lid) == EFS_OK, "crash leader");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK && S_ISDIR(st.mode),
          "root after crash");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "f", &g) == EFS_OK && g == f,
          "file after crash");
    CHECK(efs_sim_restart(s, lid) == EFS_OK, "restart");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK && st.nlink == 2,
          "root after restart");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "f", &g) == EFS_OK && g == f,
          "file after restart");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static const char *salt_differs(efs_ino_t parent, uint64_t salt)
{
    static char buf[16];
    int i;

    for (i = 0; i < 4096; i++) {
        snprintf(buf, sizeof(buf), "s%d", i);
        if (efs_kv_mkdir_shard(parent, buf, 0) !=
            efs_kv_mkdir_shard(parent, buf, salt))
            return buf;
    }
    return "s0";
}

static void test_export_salt(void)
{
    const uint64_t salt = 0x9e3779b97f4a7c15ULL;
    struct efs_sim_cfg cfg = {
        .seed = 92, .nservers = 3, .nclients = 2, .export_salt = salt
    };
    struct efs_sim *s = efs_sim_new(&cfg);
    uint64_t got = 0;
    efs_ino_t ino = 0, ino2 = 0;
    const char *nm;
    int lid;

    CHECK(s, "mk");
    CHECK(efs_sim_export_salt(s, &got) == EFS_OK && got == salt, "salt");
    nm = salt_differs(EFS_ROOT_INO, salt);
    CHECK(efs_kv_mkdir_shard(EFS_ROOT_INO, nm, 0) !=
              efs_kv_mkdir_shard(EFS_ROOT_INO, nm, salt),
          "scatter differs");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, nm, &ino) == EFS_OK && ino, "mkdir");
    CHECK(efs_kv_inode_shard(ino) == efs_kv_mkdir_shard(EFS_ROOT_INO, nm, salt),
          "placed by salt");
    lid = efs_sim_meta_leader(s);
    CHECK(lid >= 0, "leader");
    CHECK(efs_sim_crash(s, lid) == EFS_OK, "crash");
    CHECK(efs_sim_restart(s, lid) == EFS_OK, "restart");
    CHECK(efs_sim_export_salt(s, &got) == EFS_OK && got == salt, "salt after restart");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "t", &ino2) == EFS_OK && ino2,
          "mkdir after restart");
    CHECK(efs_kv_inode_shard(ino2) ==
              efs_kv_mkdir_shard(EFS_ROOT_INO, "t", salt),
          "still salted");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_restart(void)
{
    struct efs_sim *s = mk(9);
    efs_ino_t a = 0, g = 0;
    int lid;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "keep", &a) == EFS_OK,
          "create");
    lid = efs_sim_meta_leader(s);
    CHECK(lid >= 0, "leader");
    CHECK(efs_sim_crash(s, lid) == EFS_OK, "crash leader");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "keep", &g) == EFS_OK && g == a,
          "I2/I10 majority");
    CHECK(efs_sim_crash(s, (lid + 1) % 3) == EFS_OK, "crash second");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "keep", &g) == EFS_ERR_BUSY,
          "no quorum");
    CHECK(efs_sim_restart(s, lid) == EFS_OK, "restart");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "keep", &g) == EFS_OK && g == a,
          "reloaded");
    efs_sim_free(s);
}

static void fill(uint8_t *p, uint32_t n)
{
    uint32_t i;
    for (i = 0; i < n; i++)
        p[i] = (uint8_t)(0xA0 + (i * 17));
}

static void test_publish_roundtrip(void)
{
    struct efs_sim *s = mk(11);
    efs_ino_t ino = 0;
    uint8_t src[64], got[64];

    CHECK(s, "mk");
    fill(src, sizeof(src));
    memset(got, 0, sizeof(got));
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "d", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_put_stripe(s, 0, ino, 0, src, sizeof(src), -1) == EFS_OK,
          "put");
    CHECK(efs_sim_publish(s, 0, ino, 0, sizeof(src)) == EFS_OK, "publish");
    CHECK(efs_sim_read_chunk(s, ino, 0, got, sizeof(got)) == EFS_OK, "read");
    CHECK(memcmp(src, got, sizeof(src)) == 0, "bytes");
    efs_sim_free(s);
}

static void test_orphan(void)
{
    struct efs_sim *s = mk(13);
    efs_ino_t ino = 0;
    uint8_t src[32], got[32];
    struct efs_frag_id id;

    CHECK(s, "mk");
    fill(src, sizeof(src));
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "o", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_put_stripe(s, 0, ino, 0, src, sizeof(src), -1) == EFS_OK,
          "put");
    CHECK(efs_sim_frag_id(s, 0, ino, 0, 0, 0, 0, &id) == EFS_OK, "id");
    CHECK(efs_sim_frag_present(s, &id) == 1, "orphan on disk");
    CHECK(efs_sim_read_chunk(s, ino, 0, got, sizeof(got)) == EFS_ERR_NOT_FOUND,
          "unpublished");
    CHECK(efs_sim_crash(s, EFS_SIM_META) == EFS_OK, "crash");
    CHECK(efs_sim_restart(s, EFS_SIM_META) == EFS_OK, "restart");
    CHECK(efs_sim_read_chunk(s, ino, 0, got, sizeof(got)) == EFS_ERR_NOT_FOUND,
          "still unpublished");
    CHECK(efs_sim_frag_present(s, &id) == 1, "still on disk");
    efs_sim_free(s);
}

static void test_i14(void)
{
    struct efs_sim *s = mk(17);
    efs_ino_t ino = 0;
    uint8_t src[16];

    CHECK(s, "mk");
    fill(src, sizeof(src));
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "p", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_put_stripe(s, 0, ino, 0, src, sizeof(src), 1) == EFS_OK,
          "put skip 1");
    CHECK(efs_sim_publish(s, 0, ino, 0, sizeof(src)) == EFS_ERR_IO, "I14");
    efs_sim_free(s);
}

static void test_i25(void)
{
    struct efs_sim *s = mk(19);
    efs_ino_t ino = 0;
    uint8_t src[48], got[48];
    struct efs_frag_id id;

    CHECK(s, "mk");
    fill(src, sizeof(src));
    memset(got, 0, sizeof(got));
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "c", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_put_stripe(s, 0, ino, 0, src, sizeof(src), -1) == EFS_OK,
          "put");
    CHECK(efs_sim_publish(s, 0, ino, 0, sizeof(src)) == EFS_OK, "publish");
    CHECK(efs_sim_frag_id(s, 0, ino, 0, 2, 0, 0, &id) == EFS_OK, "id");
    CHECK(efs_sim_corrupt(s, 0, &id) == EFS_OK, "corrupt P");
    CHECK(efs_sim_read_chunk(s, ino, 0, got, sizeof(got)) == EFS_OK, "read");
    CHECK(memcmp(src, got, sizeof(src)) == 0, "I25 skipped corrupt");
    efs_sim_free(s);
}

static void test_faults(void)
{
    struct efs_sim_cfg cfg = { .seed = 23, .nservers = 3, .nclients = 1,
                               .drop_per_mille = 1000 };
    struct efs_sim *s = efs_sim_new(&cfg);
    efs_ino_t g = 0;
    struct efs_sim *p;

    /* mkfs is a Raft proposal, so 100% drop cannot elect and cannot create
     * the export. Client ops used to return AGAIN on a locally-seeded ROOT. */
    CHECK(s == NULL, "drop cannot mkfs");
    if (s)
        efs_sim_free(s);

    p = mk(29);
    CHECK(p, "part");
    CHECK(efs_sim_partition(p, 0, 1) == EFS_OK, "part 0");
    CHECK(efs_sim_partition(p, 1, 1) == EFS_OK, "part 1");
    CHECK(efs_sim_create(p, 0, EFS_ROOT_INO, S_IFREG | 0644, "y", &g) == EFS_ERR_BUSY,
          "no quorum");
    CHECK(efs_sim_partition(p, 0, 0) == EFS_OK, "part 0 off");
    CHECK(efs_sim_partition(p, 1, 0) == EFS_OK, "part 1 off");
    CHECK(efs_sim_clock_step(p, 100) == EFS_OK, "clock");
    CHECK(efs_sim_now(p) >= 100, "now");
    CHECK(efs_sim_create(p, 0, EFS_ROOT_INO, S_IFREG | 0644, "y", &g) == EFS_OK,
          "after");
    efs_sim_free(p);
}

static void test_opid_capacity(void)
{
    /* Simulate a single lost reply. Complete from newest to oldest,
     * decoding the persisted value again between each pair of calls. */
    struct efs_opid_req q = { .id = { .client_uuid = {7}, .session_epoch = 3 } };
    uint8_t row[EFS_OPID_VAL_MAX], next[EFS_OPID_VAL_MAX];
    uint32_t len = 0, n;
    struct efs_opid_reply r, got;
    for (unsigned seq = 32; seq; seq--) {
        q.id.seq = seq;
        r = (struct efs_opid_reply){.rc = seq % 2 ? EFS_ERR_EXIST : EFS_OK,
                                     .ino = 100 + seq, .extra = 200 + seq};
        n = sizeof(next);
        int rc = efs_opid_fold(row, len, q.id.client_uuid, 3, &q, &r, next, &n);
        CHECK(rc == EFS_OK, "32 unanswered identities fit on one shard");
        if (rc != EFS_OK)
            return;
        memcpy(row, next, n);
        len = n;
    }
    CHECK(len == 41 + 32 * 28, "exact byte length of the full reply window");
    for (unsigned seq = 1; seq <= 32; seq++) {
        q.id.seq = seq;
        CHECK(efs_opid_probe(row, len, &q.id, &got) == 1 && got.seq == seq &&
              got.rc == (seq % 2 ? EFS_ERR_EXIST : EFS_OK) &&
              got.ino == 100 + seq && got.extra == 200 + seq, "exact retry result");
    }
    q.id.seq = 33;
    n = sizeof(next);
    CHECK(efs_opid_fold(row, len, q.id.client_uuid, 3, &q, &r, next, &n) == EFS_ERR_NOMEM,
          "the next operation cannot evict an unanswered reply");
    q.ack = 1;
    n = len - 1;
    CHECK(efs_opid_fold(row, len, q.id.client_uuid, 3, &q, &r, next, &n) == EFS_ERR_INVAL,
          "one byte short cannot store the full window");
    n = sizeof(next);
    CHECK(efs_opid_fold(row, len, q.id.client_uuid, 3, &q, &r, next, &n) == EFS_OK &&
          n == len && efs_opid_probe(next, n, &q.id, &got) == 1 && got.ino == r.ino,
          "one contiguous acknowledgement makes room for one reply");
    q.id.seq = 2;
    CHECK(efs_opid_probe(next, n, &q.id, &got) == 1 && got.ino == 102,
          "advancing the window retained the oldest unacknowledged reply");
}

static void test_opid_window(void)
{
    struct efs_opid_window w;
    uint8_t uuid[EFS_OPID_UUID_LEN];
    struct efs_opid id;
    struct efs_opid_reply r, got;
    int hit;

    memset(uuid, 0, sizeof(uuid));
    uuid[0] = 9;
    efs_opid_window_init(&w, uuid, 1);
    memset(&id, 0, sizeof(id));
    memcpy(id.client_uuid, uuid, EFS_OPID_UUID_LEN);
    id.session_epoch = 1;
    id.seq = 1;
    CHECK(efs_opid_lookup(&w, &id, &got) == 0, "new");
    r.rc = EFS_OK;
    r.ino = 7;
    r.extra = 0;
    CHECK(efs_opid_complete(&w, &id, &r) == EFS_OK, "complete 1");
    hit = efs_opid_lookup(&w, &id, &got);
    CHECK(hit == 1 && got.ino == 7, "replay 1");
    id.seq = 3;
    CHECK(efs_opid_complete(&w, &id, &r) == EFS_OK, "complete 3");
    CHECK(w.highest_contiguous_seq == 1, "gap");
    id.seq = 2;
    r.ino = 8;
    CHECK(efs_opid_complete(&w, &id, &r) == EFS_OK, "complete 2");
    CHECK(w.highest_contiguous_seq == 3, "folded");
    CHECK(efs_opid_ack(&w, 3) == EFS_OK, "ack");
    CHECK(w.ncache == 0, "reclaimed");
    id.seq = 1;
    hit = efs_opid_lookup(&w, &id, &got);
    CHECK(hit == 1 && got.rc == EFS_OK, "acked stub");
    efs_opid_window_init(&w, w.client_uuid, 2);
    CHECK(w.client_uuid[0] == 9 && w.session_epoch == 2, "reinit alias");
}

static void test_i16(void)
{
    struct efs_sim *s = mk(31);
    struct efs_opid op;
    efs_ino_t a = 0, b = 0, c = 0, g = 0;

    CHECK(s, "mk");
    efs_sim_opid_for(s, 0, 1, &op);
    CHECK(efs_sim_create_op(s, 0, &op, EFS_ROOT_INO, S_IFREG | 0644, "once", &a)
              == EFS_OK && a,
          "first");
    CHECK(efs_sim_create_op(s, 0, &op, EFS_ROOT_INO, S_IFREG | 0644, "once", &b)
              == EFS_OK && b == a,
          "replay same name");
    CHECK(efs_sim_create_op(s, 0, &op, EFS_ROOT_INO, S_IFREG | 0644, "other", &c)
              == EFS_OK && c == a,
          "replay other name");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "other", &g) == EFS_ERR_NOT_FOUND,
          "no second inode");
    efs_sim_opid_for(s, 0, 2, &op);
    CHECK(efs_sim_create_op(s, 0, &op, EFS_ROOT_INO, S_IFREG | 0644, "two", &b)
              == EFS_OK && b && b != a,
          "new seq");
    CHECK(efs_sim_opid_forget(s, 0) == EFS_OK, "forget");
    efs_sim_opid_for(s, 0, 1, &op);
    CHECK(efs_sim_create_op(s, 0, &op, EFS_ROOT_INO, S_IFREG | 0644, "once", &c)
              == EFS_OK && c == a,
          "durable after forget");
    efs_sim_free(s);
}

static void test_i1_one_leader(void)
{
    struct efs_sim *s = mk(41);
    efs_ino_t a = 0;
    int i, n = 0, lid;
    uint64_t term;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "i1", &a) == EFS_OK,
          "create");
    lid = efs_sim_meta_leader(s);
    CHECK(lid >= 0, "leader");
    term = efs_sim_meta_term(s, lid);
    for (i = 0; i < EFS_SIM_RAFT_N; i++) {
        if (efs_sim_meta_role(s, i) == 2) /* EFS_RAFT_LEADER */
            n++;
    }
    CHECK(n == 1, "I1 one leader");
    CHECK(term >= 1, "term");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_i3_term_fence(void)
{
    struct efs_sim *s = mk(43);
    efs_ino_t a = 0, g = 0;
    int i, lid, nlid;
    uint64_t old_term;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "i3", &a) == EFS_OK,
          "create");
    lid = efs_sim_meta_leader(s);
    CHECK(lid >= 0, "leader");
    old_term = efs_sim_meta_term(s, lid);
    CHECK(efs_sim_partition(s, lid, 1) == EFS_OK, "isolate leader");
    nlid = -1;
    for (i = 0; i < 40; i++) {
        efs_sim_meta_tick(s, -1);
        nlid = efs_sim_meta_leader(s);
        if (nlid >= 0 && nlid != lid)
            break;
    }
    CHECK(nlid >= 0 && nlid != lid, "new leader");
    CHECK(efs_sim_meta_term(s, nlid) > old_term, "higher term");
    CHECK(efs_sim_partition(s, lid, 0) == EFS_OK, "heal");
    for (i = 0; i < 20; i++)
        efs_sim_meta_tick(s, -1);
    CHECK(efs_sim_meta_role(s, lid) != 2, "I3 old leader stepped down");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "i3", &g) == EFS_OK && g == a,
          "still there");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_i4_no_quorum_commit(void)
{
    struct efs_sim *s = mk(47);
    efs_ino_t a = 0, g = 0;
    int lid, i;
    uint64_t c0;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "i4", &a) == EFS_OK,
          "create");
    lid = efs_sim_meta_leader(s);
    CHECK(lid >= 0, "leader");
    c0 = efs_sim_meta_commit(s, lid);
    for (i = 0; i < EFS_SIM_RAFT_N; i++) {
        if (i != lid)
            CHECK(efs_sim_partition(s, i, 1) == EFS_OK, "part follower");
    }
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "stuck", &g) ==
              EFS_ERR_BUSY,
          "I4 unacked");
    CHECK(g == 0, "no ino");
    CHECK(efs_sim_meta_commit(s, lid) == c0, "commit frozen");
    for (i = 0; i < EFS_SIM_RAFT_N; i++) {
        if (i != lid)
            efs_sim_partition(s, i, 0);
    }
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "after", &g) ==
              EFS_OK,
          "after quorum");
    CHECK(efs_sim_meta_commit(s, lid) > c0, "commit moved");
    efs_sim_free(s);
}

static void test_readindex(void)
{
    struct efs_sim *s = mk(53);
    efs_ino_t a = 0, g = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "ri", &a) == EFS_OK,
          "create");
    CHECK(efs_sim_lookup(s, 1, EFS_ROOT_INO, "ri", &g) == EFS_OK && g == a,
          "ReadIndex other client");
    efs_sim_free(s);
}

static const char *scatter_nth(efs_ino_t parent, int nth);

static void test_l8_desired_placement(void)
{
    struct efs_sim_cfg cfg = { .seed = 61, .nservers = 5, .nclients = 1 };
    struct efs_sim *s = efs_sim_new(&cfg);
    efs_ino_t a = 0, g = 0, d = 0;
    int lid, lid2;
    const char *sc;

    CHECK(s, "mk5");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "l8", &a) == EFS_OK,
          "create");
    lid = efs_sim_meta_leader(s);
    lid2 = efs_sim_meta2_leader(s);
    CHECK(lid >= 0, "leader");
    CHECK(lid2 >= 0, "g2 leader");
    CHECK(efs_sim_meta_voters(s, lid) == 0x7, "initial RF=3");
    CHECK(efs_sim_meta2_voters(s, lid2) == 0x7, "g2 initial RF=3");
    CHECK(efs_sim_ctrl_desired(s) == 0x7, "desired starts 0x7");
    CHECK(efs_sim_ctrl_set_desired(s, 0x1f) == EFS_OK, "L8 set 0x1f");
    lid = efs_sim_meta_leader(s);
    lid2 = efs_sim_meta2_leader(s);
    CHECK(lid >= 0, "leader after grow");
    CHECK(lid2 >= 0, "g2 leader after grow");
    CHECK(efs_sim_meta_voters(s, lid) == 0x1f, "g0 caught up");
    CHECK(efs_sim_meta2_voters(s, lid2) == 0x1f, "g2 caught up");
    CHECK(!efs_sim_meta_joint(s, lid) && !efs_sim_meta2_joint(s, lid2),
          "not joint");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "l8", &g) == EFS_OK && g == a,
          "lookup after grow");
    sc = scatter_nth(EFS_ROOT_INO, 0);
    CHECK(sc && efs_sim_mkdir(s, 0, EFS_ROOT_INO, sc, &d) == EFS_OK,
          "mkdir other group after grow");
    CHECK(efs_sim_crash(s, 3) == EFS_OK, "crash new voter");
    CHECK(efs_sim_restart(s, 3) == EFS_OK, "restart new voter");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, sc, &g) == EFS_OK && g == d,
          "lookup after voter restart");
    CHECK(efs_sim_crash(s, 1) == EFS_OK, "crash ctrl replica");
    CHECK(efs_sim_restart(s, 1) == EFS_OK, "restart ctrl replica");
    CHECK(efs_sim_ctrl_desired(s) == 0x1f, "desired survives ctrl restart");
    CHECK(efs_sim_ctrl_set_desired(s, 0x7) == EFS_OK, "L8 shrink 0x7");
    lid = efs_sim_meta_leader(s);
    lid2 = efs_sim_meta2_leader(s);
    CHECK(lid >= 0 && lid2 >= 0, "leaders after shrink");
    CHECK(efs_sim_meta_voters(s, lid) == 0x7, "g0 shrunk");
    CHECK(efs_sim_meta2_voters(s, lid2) == 0x7, "g2 shrunk");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "l8", &g) == EFS_OK && g == a,
          "lookup after shrink");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static const char *scatter_nth(efs_ino_t parent, int nth)
{
    static char buf[16];
    int i, found = 0;

    for (i = 0; i < 4096; i++) {
        snprintf(buf, sizeof(buf), "d%d", i);
        if (efs_kv_mkdir_shard(parent, buf, 0) != efs_kv_inode_shard(parent)) {
            if (found == nth)
                return buf;
            found++;
        }
    }
    return "d0";
}

static const char *scatter(efs_ino_t parent)
{
    return scatter_nth(parent, 0);
}

static void test_mkdir_i17(void)
{
    struct efs_sim *s = mk(71);
    efs_ino_t ino = 0, g = 0;
    struct efs_txid t;
    const char *nm;

    CHECK(s, "mk");
    nm = scatter(EFS_ROOT_INO);
    CHECK(efs_kv_mkdir_shard(EFS_ROOT_INO, nm, 0) !=
              efs_kv_inode_shard(EFS_ROOT_INO),
          "two shards");
    CHECK(efs_sim_mkdir_until(s, EFS_ROOT_INO, nm, &t, &ino,
                              EFS_SIM_TXN_PREPARE) == EFS_OK &&
              ino,
          "prepare");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_ERR_NOT_FOUND,
          "I17 no half-apply");
    CHECK(efs_sim_txn_finish(s, &t, 0) == EFS_OK, "L5 abort");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_ERR_NOT_FOUND,
          "aborted");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, nm, &ino) == EFS_OK && ino,
          "mkdir");
    CHECK(efs_sim_lookup(s, 1, EFS_ROOT_INO, nm, &g) == EFS_OK && g == ino,
          "visible");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_mkdir_crash_after_prepare(void)
{
    struct efs_sim *s = mk(73);
    efs_ino_t ino = 0, g = 0;
    struct efs_txid t;
    const char *nm;
    int lid;

    CHECK(s, "mk");
    nm = scatter(EFS_ROOT_INO);
    CHECK(efs_sim_mkdir_until(s, EFS_ROOT_INO, nm, &t, &ino,
                              EFS_SIM_TXN_PREPARE) == EFS_OK,
          "prepare");
    lid = efs_sim_meta_leader(s);
    CHECK(lid >= 0, "leader");
    CHECK(efs_sim_crash(s, lid) == EFS_OK, "crash");
    CHECK(efs_sim_restart(s, lid) == EFS_OK, "restart");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_ERR_NOT_FOUND,
          "still old");
    CHECK(efs_sim_txn_finish(s, &t, 0) == EFS_OK, "recover abort");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_ERR_NOT_FOUND,
          "aborted");
    efs_sim_free(s);
}

static void test_mkdir_visible_at_decision(void)
{
    struct efs_sim *s = mk(79);
    efs_ino_t ino = 0, g = 0;
    struct efs_txid t;
    const char *nm;

    CHECK(s, "mk");
    nm = scatter(EFS_ROOT_INO);
    CHECK(efs_sim_mkdir_until(s, EFS_ROOT_INO, nm, &t, &ino,
                              EFS_SIM_TXN_DECISION) == EFS_OK &&
              ino,
          "decide");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_OK && g == ino,
          "visible at decision");
    CHECK(efs_sim_txn_finish(s, &t, 1) == EFS_OK, "resolve");
    CHECK(efs_sim_lookup(s, 1, EFS_ROOT_INO, nm, &g) == EFS_OK && g == ino,
          "after resolve");
    efs_sim_free(s);
}

static void test_i23_session_fence(void)
{
    struct efs_sim *s = mk(21);
    efs_ino_t ino = 0, b = 0;
    uint8_t src[32], got[32];
    uint32_t i;

    CHECK(s, "mk");
    for (i = 0; i < sizeof(src); i++)
        src[i] = (uint8_t)(0x40 + i);
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "a", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_session_fence_until(s, 0, EFS_SIM_FENCE_LOCAL) == EFS_OK,
          "local");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "b", &b) ==
              EFS_ERR_FENCED,
          "old epoch create");
    CHECK(efs_sim_put_stripe(s, 0, ino, 0, src, sizeof(src), -1) == EFS_OK,
          "PUT after fence");
    CHECK(efs_sim_publish(s, 0, ino, 0, sizeof(src)) == EFS_ERR_FENCED,
          "publish fenced");
    CHECK(efs_sim_session_fence_until(s, 0, EFS_SIM_FENCE_ACTIVE) == EFS_OK,
          "active");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "c", &b) == EFS_OK &&
              b,
          "new epoch");
    CHECK(efs_sim_put_stripe(s, 0, ino, 0, src, sizeof(src), -1) == EFS_OK,
          "re-PUT new epoch");
    CHECK(efs_sim_publish(s, 0, ino, 0, sizeof(src)) == EFS_OK, "publish new");
    memset(got, 0, sizeof(got));
    CHECK(efs_sim_read_chunk(s, ino, 0, got, sizeof(got)) == EFS_OK, "read");
    CHECK(memcmp(src, got, sizeof(src)) == 0, "bytes");
    efs_sim_free(s);
}

static void test_i19_open_unlinked(void)
{
    struct efs_sim *s = mk(22);
    efs_ino_t ino = 0, g = 0;
    uint32_t nlink = 99;
    uint64_t gen = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "o", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_open(s, 0, ino) == EFS_OK, "open");
    CHECK(efs_sim_unlink(s, 0, EFS_ROOT_INO, "o") == EFS_OK, "unlink");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "o", &g) == EFS_ERR_NOT_FOUND,
          "name gone");
    CHECK(efs_sim_inode_nlink(s, ino, &nlink, &gen) == EFS_OK && nlink == 0,
          "orphan");
    CHECK(efs_sim_reclaim(s, ino) == EFS_ERR_BUSY, "lease holds");
    CHECK(efs_sim_close(s, 0, ino) == EFS_OK, "close");
    CHECK(efs_sim_reclaim(s, ino) == EFS_OK, "reclaim");
    CHECK(efs_sim_inode_nlink(s, ino, &nlink, &gen) == EFS_ERR_NOT_FOUND,
          "reclaimed");
    efs_sim_free(s);
}

static void test_i23_barrier_holds_leases(void)
{
    struct efs_sim *s = mk(23);
    efs_ino_t ino = 0;
    uint32_t nlink = 99;
    uint64_t gen = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "p", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_open(s, 0, ino) == EFS_OK, "open");
    CHECK(efs_sim_unlink(s, 0, EFS_ROOT_INO, "p") == EFS_OK, "unlink");
    CHECK(efs_sim_session_fence_until(s, 0, EFS_SIM_FENCE_ACK) == EFS_OK, "ack");
    CHECK(efs_sim_reclaim(s, ino) == EFS_ERR_BUSY, "before ACTIVE");
    CHECK(efs_sim_close(s, 0, ino) == EFS_ERR_FENCED, "close old epoch");
    CHECK(efs_sim_session_fence_until(s, 0, EFS_SIM_FENCE_ACTIVE) == EFS_OK,
          "active drops");
    CHECK(efs_sim_reclaim(s, ino) == EFS_OK, "reclaim after barrier");
    CHECK(efs_sim_inode_nlink(s, ino, &nlink, &gen) == EFS_ERR_NOT_FOUND,
          "gone");
    efs_sim_free(s);
}

static void test_i20_cas(void)
{
    struct efs_sim *s = mk(31);
    efs_ino_t ino = 0;
    uint8_t a[32], b[32], got[32];
    struct efs_frag_id loser;
    uint32_t i;

    CHECK(s, "mk");
    for (i = 0; i < sizeof(a); i++) {
        a[i] = (uint8_t)(0x10 + i);
        b[i] = (uint8_t)(0x80 + i);
    }
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "w", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_put_stripe(s, 0, ino, 0, a, sizeof(a), -1) == EFS_OK, "put A");
    CHECK(efs_sim_put_stripe(s, 1, ino, 0, b, sizeof(b), -1) == EFS_OK, "put B");
    CHECK(efs_sim_publish_cas(s, 0, ino, 0, sizeof(a), 0, 0, 0) == EFS_OK,
          "A wins");
    CHECK(efs_sim_publish_cas(s, 1, ino, 0, sizeof(b), 0, 0, 0) == EFS_ERR_STALE,
          "I20 B loses");
    memset(got, 0, sizeof(got));
    CHECK(efs_sim_read_chunk(s, ino, 0, got, sizeof(got)) == EFS_OK, "read");
    CHECK(memcmp(got, a, sizeof(a)) == 0, "winner bytes");
    CHECK(efs_sim_frag_id(s, 1, ino, 0, 0, 0, 0, &loser) == EFS_OK, "loser id");
    CHECK(efs_sim_frag_present(s, &loser) == 1, "orphan remains");
    efs_sim_free(s);
}

static void test_i13_fileid(void)
{
    struct efs_sim *s = mk(37);
    efs_ino_t ino = 0;
    uint8_t src[16], got[16];
    struct efs_frag_id stale, live;

    CHECK(s, "mk");
    fill(src, sizeof(src));
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "g", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_put_stripe_as(s, 0, ino, 0, src, sizeof(src), -1, 99, 0) ==
              EFS_OK,
          "PUT stale gen");
    CHECK(efs_sim_frag_id(s, 0, ino, 0, 0, 99, 0, &stale) == EFS_OK, "stale id");
    CHECK(efs_sim_frag_present(s, &stale) == 1, "on disk");
    CHECK(efs_sim_frag_id(s, 0, ino, 0, 0, 0, 0, &live) == EFS_OK, "live id");
    CHECK(efs_sim_frag_present(s, &live) == 0, "not live FileID");
    CHECK(efs_sim_publish(s, 0, ino, 0, sizeof(src)) == EFS_ERR_IO, "no live frags");
    CHECK(efs_sim_read_chunk(s, ino, 0, got, sizeof(got)) == EFS_ERR_NOT_FOUND,
          "unpublished");
    efs_sim_free(s);
}

static void test_i22_epoch(void)
{
    struct efs_sim *s = mk(41);
    efs_ino_t ino = 0;
    uint8_t src[24], got[24];

    CHECK(s, "mk");
    fill(src, sizeof(src));
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "t", &ino) == EFS_OK,
          "create");
    CHECK(efs_sim_epoch_fence(s, ino) == EFS_OK, "fence");
    CHECK(efs_sim_put_stripe(s, 0, ino, 0, src, sizeof(src), -1) == EFS_OK,
          "PUT after fence");
    CHECK(efs_sim_publish_cas(s, 0, ino, 0, sizeof(src), 0, 0, 0) ==
              EFS_ERR_STALE,
          "old epoch");
    CHECK(efs_sim_publish(s, 0, ino, 0, sizeof(src)) == EFS_OK, "live epoch");
    memset(got, 0, sizeof(got));
    CHECK(efs_sim_read_chunk(s, ino, 0, got, sizeof(got)) == EFS_OK, "read");
    CHECK(memcmp(src, got, sizeof(src)) == 0, "bytes");
    efs_sim_free(s);
}

static const char *hashed_nm(efs_ino_t parent)
{
    static char buf[16];
    int i;

    for (i = 0; i < 4096; i++) {
        snprintf(buf, sizeof(buf), "h%d", i);
        if (efs_kv_dir_lane(buf) != 0 &&
            efs_kv_dentry_shard(parent, buf, EFS_META_LAYOUT_HASHED) !=
                efs_kv_inode_shard(parent))
            return buf;
    }
    return "h1";
}

static void test_i8_spread(void)
{
    struct efs_sim *s = mk(91);
    efs_ino_t foo = 0, bar = 0, g = 0;
    uint8_t layout = 99;
    const char *nm;
    int rc;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "foo", &foo) ==
              EFS_OK,
          "foo");
    CHECK(efs_sim_dir_begin_split(s, EFS_ROOT_INO) == EFS_OK, "split");
    CHECK(efs_sim_dir_layout(s, EFS_ROOT_INO, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    CHECK(efs_sim_unlink(s, 0, EFS_ROOT_INO, "foo") == EFS_OK, "unlink");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "foo", &g) == EFS_ERR_NOT_FOUND,
          "I8");
    nm = hashed_nm(EFS_ROOT_INO);
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, nm, &bar) ==
              EFS_OK &&
              bar,
          "hashed create");
    CHECK((bar & 0xFFF) ==
              efs_kv_dentry_shard(EFS_ROOT_INO, nm, EFS_META_LAYOUT_HASHED),
          "dentry shard");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_OK && g == bar,
          "lookup");
    while ((rc = efs_sim_dir_migrate(s, EFS_ROOT_INO)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "migrated");
    CHECK(efs_sim_dir_finish_hashed(s, EFS_ROOT_INO) == EFS_OK, "HASHED");
    CHECK(efs_sim_lookup(s, 1, EFS_ROOT_INO, nm, &g) == EFS_OK && g == bar,
          "peer");
    efs_sim_free(s);
}

/* Unlink of a local leftover and of a hashed-during-split name, plus
 * rmdir of an empty LOCAL child, while the parent stays SPLITTING.
 * I8: hashed tombstone wins; migrate must not resurrect. RMDIR of the
 * SPLITTING directory itself stays BUSY. */
static void test_i8_unlink_rmdir(void)
{
    struct efs_sim *s = mk(94);
    efs_ino_t d = 0, e = 0, f = 0, g = 0, bar = 0;
    uint8_t layout = 99;
    const char *nm;
    int rc;

    CHECK(s, "mk");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "d", &d) == EFS_OK && d, "d");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "pre", &f) == EFS_OK && f,
          "pre");
    CHECK(efs_sim_mkdir(s, 0, d, "e", &e) == EFS_OK && e, "e");
    CHECK(efs_sim_dir_begin_split(s, d) == EFS_OK, "split");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    nm = hashed_nm(d);
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, nm, &bar) == EFS_OK && bar,
          "hashed create");
    CHECK(efs_sim_unlink(s, 0, d, nm) == EFS_OK, "unlink hashed");
    CHECK(efs_sim_lookup(s, 0, d, nm, &g) == EFS_ERR_NOT_FOUND, "hashed gone");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, nm, &bar) == EFS_OK,
          "recreate after tombstone");
    CHECK(efs_sim_unlink(s, 0, d, nm) == EFS_OK, "unlink hashed again");
    CHECK(efs_sim_unlink(s, 0, d, "pre") == EFS_OK, "unlink pre");
    CHECK(efs_sim_lookup(s, 0, d, "pre", &g) == EFS_ERR_NOT_FOUND, "I8 pre");
    CHECK(efs_sim_rmdir(s, 0, d, "e") == EFS_OK, "rmdir e");
    CHECK(efs_sim_lookup(s, 0, d, "e", &g) == EFS_ERR_NOT_FOUND, "e gone");
    while ((rc = efs_sim_dir_migrate(s, d)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "migrated");
    CHECK(efs_sim_lookup(s, 0, d, "pre", &g) == EFS_ERR_NOT_FOUND,
          "no resurrect pre");
    CHECK(efs_sim_lookup(s, 0, d, "e", &g) == EFS_ERR_NOT_FOUND,
          "no resurrect e");
    CHECK(efs_sim_lookup(s, 0, d, nm, &g) == EFS_ERR_NOT_FOUND,
          "no resurrect hashed");
    CHECK(efs_sim_rmdir(s, 0, EFS_ROOT_INO, "d") == EFS_ERR_BUSY,
          "SPLITTING child rmdir BUSY");
    efs_sim_free(s);
}

static int hashed_pair(efs_ino_t parent, char *a, char *b)
{
    uint8_t la = 0xff;
    int i;

    a[0] = b[0] = 0;
    for (i = 0; i < 8192; i++) {
        char buf[16];
        uint8_t lane;
        uint32_t sh;

        snprintf(buf, sizeof(buf), "p%d", i);
        lane = efs_kv_dir_lane(buf);
        sh = efs_kv_dentry_shard(parent, buf, EFS_META_LAYOUT_HASHED);
        if (lane == 0 || sh == efs_kv_inode_shard(parent))
            continue;
        if (la == 0xff) {
            snprintf(a, 16, "%s", buf);
            la = lane;
        } else if (lane != la) {
            snprintf(b, 16, "%s", buf);
            return 0;
        }
    }
    return -1;
}

static void test_hashed_dir_stat(void)
{
    struct efs_sim *s = mk(113);
    efs_ino_t fa = 0, fb = 0;
    struct efs_meta_stat st;
    struct efs_meta_setattr sa;
    struct efs_meta_utimens u;
    uint8_t layout = 99;
    char na[16], nb[16];
    uint64_t born, t1, t2;
    int rc;

    CHECK(s, "mk");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "two lanes");
    CHECK(efs_sim_dir_begin_split(s, EFS_ROOT_INO) == EFS_OK, "split");
    while ((rc = efs_sim_dir_migrate(s, EFS_ROOT_INO)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "empty migrate");
    CHECK(efs_sim_dir_finish_hashed(s, EFS_ROOT_INO) == EFS_OK, "HASHED");
    CHECK(efs_sim_dir_layout(s, EFS_ROOT_INO, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_HASHED,
          "layout");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK, "stat empty");
    born = st.mtime;

    CHECK(efs_sim_clock_step(s, 10) == EFS_OK, "tick");
    t1 = efs_sim_now(s);
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, na, &fa) == EFS_OK,
          "create a");
    CHECK(efs_sim_clock_step(s, 10) == EFS_OK, "tick");
    t2 = efs_sim_now(s);
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, nb, &fb) == EFS_OK,
          "create b");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK, "stat");
    CHECK(st.mtime == t2 && st.ctime == t2, "MAX over dir lanes");
    CHECK(st.lanes >= 2, "both lanes");
    CHECK(t2 > t1 && t1 > born, "creates used the simulated clock");

    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0700;
    CHECK(efs_sim_clock_step(s, 5) == EFS_OK, "tick");
    CHECK(efs_sim_setattr(s, 0, EFS_ROOT_INO, &sa) == EFS_OK, "chmod dir");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK, "stat");
    CHECK((st.mode & 07777u) == 0700, "mode");
    CHECK(st.mtime == t2, "chmod left mtime on the lanes");

    memset(&u, 0, sizeof(u));
    u.mask = EFS_META_SET_MTIME;
    u.mtime = born;
    CHECK(efs_sim_utimens(s, 0, EFS_ROOT_INO, &u) == EFS_OK, "utimens dir");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK && st.mtime == born,
          "dir utimens wins over lanes");

    CHECK(efs_sim_crash(s, EFS_SIM_META) == EFS_OK, "crash");
    CHECK(efs_sim_getattr(s, EFS_ROOT_INO, &st) == EFS_OK && st.mtime == born,
          "stat after crash");
    CHECK((st.mode & 07777u) == 0700, "mode after crash");
    efs_sim_free(s);
}

/* HASHED same-dir file rename (apply already covers this; the sim txn
 * must match: dest dentry on the dest dir-lane shard, src gone). */
static void test_rename_hashed(void)
{
    struct efs_sim *s = mk(131);
    efs_ino_t f = 0, g = 0, d = 0;
    uint8_t layout = 99;
    char na[16], nb[16], nd[16];
    int rc, i;

    CHECK(s, "mk");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "pair");
    nd[0] = 0;
    for (i = 0; i < 8192; i++) {
        snprintf(nd, sizeof(nd), "q%d", i);
        if (efs_kv_dir_lane(nd) != 0 &&
            efs_kv_dentry_shard(EFS_ROOT_INO, nd, EFS_META_LAYOUT_HASHED) !=
                efs_kv_inode_shard(EFS_ROOT_INO) &&
            strcmp(nd, na) != 0 && strcmp(nd, nb) != 0)
            break;
    }
    CHECK(nd[0] != 0, "third name");
    CHECK(efs_sim_dir_begin_split(s, EFS_ROOT_INO) == EFS_OK, "split");
    while ((rc = efs_sim_dir_migrate(s, EFS_ROOT_INO)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "migrated");
    CHECK(efs_sim_dir_finish_hashed(s, EFS_ROOT_INO) == EFS_OK, "HASHED");
    CHECK(efs_sim_dir_layout(s, EFS_ROOT_INO, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_HASHED,
          "layout");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, na, &f) == EFS_OK &&
              f,
          "create");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, na, EFS_ROOT_INO, nb) == EFS_OK,
          "same-dir hashed");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, na, &g) == EFS_ERR_NOT_FOUND,
          "old gone");
    CHECK(efs_sim_lookup(s, 1, EFS_ROOT_INO, nb, &g) == EFS_OK && g == f,
          "new name");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, nd, &d) == EFS_OK && d, "dest dir");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, nb, d, na) == EFS_OK,
          "cross hashed");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nb, &g) == EFS_ERR_NOT_FOUND,
          "src gone");
    CHECK(efs_sim_lookup(s, 0, d, na, &g) == EFS_OK && g == f, "in dest");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

/* HASHED last-link unlink + HASHED empty-dir rmdir.
 * RMDIR of a HASHED child is from a LOCAL parent (sim mkdir still writes
 * the parent-home dentry; HASHED-parent mkdir is a later slice). File
 * unlink after HASHED is same-shard (inode allocated on the dentry
 * shard) and uses the single-group UNLINK cmd. */
static void test_unlink_rmdir_hashed(void)
{
    struct efs_sim *s = mk(133);
    efs_ino_t f = 0, g = 0, d = 0;
    uint8_t layout = 99;
    char na[16], nb[16];
    int rc;

    CHECK(s, "mk");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "pair");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, nb, &d) == EFS_OK && d, "mkdir");
    CHECK(efs_sim_dir_begin_split(s, d) == EFS_OK, "split child");
    while ((rc = efs_sim_dir_migrate(s, d)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "child migrated");
    CHECK(efs_sim_dir_finish_hashed(s, d) == EFS_OK, "HASHED child");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_HASHED,
          "child layout");
    CHECK(efs_sim_rmdir(s, 0, EFS_ROOT_INO, nb) == EFS_OK, "rmdir hashed");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nb, &g) == EFS_ERR_NOT_FOUND,
          "dir gone");

    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, na, &f) == EFS_OK &&
              f,
          "create local");
    CHECK(efs_sim_dir_begin_split(s, EFS_ROOT_INO) == EFS_OK, "split");
    while ((rc = efs_sim_dir_migrate(s, EFS_ROOT_INO)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "migrated");
    CHECK(efs_sim_dir_finish_hashed(s, EFS_ROOT_INO) == EFS_OK, "HASHED");
    CHECK(efs_sim_unlink(s, 0, EFS_ROOT_INO, na) == EFS_OK, "migrated unlink");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, na, &g) == EFS_ERR_NOT_FOUND,
          "migrated gone");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, na, &f) == EFS_OK &&
              f,
          "create");
    CHECK(efs_sim_unlink(s, 0, EFS_ROOT_INO, na) == EFS_OK, "hashed unlink");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, na, &g) == EFS_ERR_NOT_FOUND,
          "file gone");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

/* HASHED dest LINK: alias on a distinct off-home lane. */
static void test_link_hashed(void)
{
    struct efs_sim *s = mk(134);
    efs_ino_t f = 0, g = 0;
    uint8_t layout = 99;
    char na[16], nb[16];
    uint32_t nlink = 0;
    int rc;

    CHECK(s, "mk");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "pair");
    CHECK(efs_sim_dir_begin_split(s, EFS_ROOT_INO) == EFS_OK, "split");
    while ((rc = efs_sim_dir_migrate(s, EFS_ROOT_INO)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "migrated");
    CHECK(efs_sim_dir_finish_hashed(s, EFS_ROOT_INO) == EFS_OK, "HASHED");
    CHECK(efs_sim_dir_layout(s, EFS_ROOT_INO, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_HASHED,
          "layout");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, na, &f) == EFS_OK &&
              f,
          "create hashed");
    CHECK(efs_sim_link(s, 0, EFS_ROOT_INO, na, EFS_ROOT_INO, nb) == EFS_OK,
          "hashed link");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nb, &g) == EFS_OK && g == f,
          "alias");
    CHECK(efs_sim_inode_nlink(s, f, &nlink, NULL) == EFS_OK && nlink == 2,
          "nlink 2");
    CHECK(efs_sim_link(s, 0, EFS_ROOT_INO, na, EFS_ROOT_INO, nb) ==
              EFS_ERR_EXIST,
          "dup dest");
    CHECK(efs_sim_unlink(s, 0, EFS_ROOT_INO, na) == EFS_OK, "unlink src");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, na, &g) == EFS_ERR_NOT_FOUND,
          "src gone");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nb, &g) == EFS_OK && g == f,
          "alias lives");
    CHECK(efs_sim_inode_nlink(s, f, &nlink, NULL) == EFS_OK && nlink == 1,
          "nlink 1");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

/* SPLITTING dest LINK writes hashed (same as CREATE). Dest tombstone
 * is absent, not EXIST. Local leftover dest is EXIST. */
static void test_link_splitting(void)
{
    struct efs_sim *s = mk(136);
    efs_ino_t d = 0, f = 0, g = 0, pre = 0;
    uint8_t layout = 99;
    char na[16], nb[16];
    uint32_t nlink = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "d", &d) == EFS_OK && d, "d");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "pre", &pre) == EFS_OK &&
              pre,
          "pre");
    CHECK(efs_sim_dir_begin_split(s, d) == EFS_OK, "split");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    CHECK(hashed_pair(d, na, nb) == 0, "pair");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, na, &f) == EFS_OK && f,
          "hashed create");
    CHECK(efs_sim_link(s, 0, d, na, d, nb) == EFS_OK, "splitting dest link");
    CHECK(efs_sim_lookup(s, 0, d, nb, &g) == EFS_OK && g == f, "alias");
    CHECK(efs_sim_inode_nlink(s, f, &nlink, NULL) == EFS_OK && nlink == 2,
          "nlink 2");
    CHECK(efs_sim_link(s, 0, d, na, d, nb) == EFS_ERR_EXIST, "dup dest");
    CHECK(efs_sim_link(s, 0, d, na, d, "pre") == EFS_ERR_EXIST,
          "local leftover dest");
    CHECK(efs_sim_unlink(s, 0, d, na) == EFS_OK, "unlink hashed src");
    CHECK(efs_sim_lookup(s, 0, d, na, &g) == EFS_ERR_NOT_FOUND, "src gone");
    CHECK(efs_sim_link(s, 0, d, nb, d, na) == EFS_OK, "link onto tombstone");
    CHECK(efs_sim_lookup(s, 0, d, na, &g) == EFS_OK && g == f,
          "tombstone dest");
    CHECK(efs_sim_inode_nlink(s, f, &nlink, NULL) == EFS_OK && nlink == 2,
          "nlink 2 after tombstone dest");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

/* SPLITTING dest RENAME writes hashed. Src drop is I8. Leftover dest
 * is POSIX replace. Tombstone dest is absent so a leftover can move
 * onto the old hashed name. */
static void test_rename_splitting(void)
{
    struct efs_sim *s = mk(137);
    efs_ino_t d = 0, f = 0, q = 0, pre = 0, g = 0;
    uint8_t layout = 99;
    char na[16], nb[16];
    uint32_t nlink = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "d", &d) == EFS_OK && d, "d");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "pre", &pre) == EFS_OK &&
              pre,
          "pre");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "q", &q) == EFS_OK && q,
          "q");
    CHECK(efs_sim_dir_begin_split(s, d) == EFS_OK, "split");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    CHECK(hashed_pair(d, na, nb) == 0, "pair");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, na, &f) == EFS_OK && f,
          "hashed create");
    CHECK(efs_sim_rename(s, 0, d, na, d, nb) == EFS_OK, "hashed dest");
    CHECK(efs_sim_lookup(s, 0, d, na, &g) == EFS_ERR_NOT_FOUND, "src gone");
    CHECK(efs_sim_lookup(s, 0, d, nb, &g) == EFS_OK && g == f, "hashed dest");
    CHECK(efs_sim_rename(s, 0, d, nb, d, "q") == EFS_OK,
          "leftover dest replace");
    CHECK(efs_sim_lookup(s, 0, d, nb, &g) == EFS_ERR_NOT_FOUND, "nb gone");
    CHECK(efs_sim_lookup(s, 0, d, "q", &g) == EFS_OK && g == f,
          "q is hashed src");
    CHECK(efs_sim_inode_nlink(s, q, &nlink, NULL) == EFS_ERR_NOT_FOUND,
          "leftover dest inode retired");
    CHECK(efs_sim_rename(s, 0, d, "q", d, na) == EFS_OK, "onto tombstone dest");
    CHECK(efs_sim_lookup(s, 0, d, "q", &g) == EFS_ERR_NOT_FOUND, "q gone");
    CHECK(efs_sim_lookup(s, 0, d, na, &g) == EFS_OK && g == f, "na restored");
    CHECK(efs_sim_rename(s, 0, d, "pre", d, nb) == EFS_OK, "leftover src");
    CHECK(efs_sim_lookup(s, 0, d, "pre", &g) == EFS_ERR_NOT_FOUND, "pre gone");
    CHECK(efs_sim_lookup(s, 0, d, nb, &g) == EFS_OK && g == pre,
          "leftover at hashed dest");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

/* SPLITTING/HASHED dest MKDIR writes the dentry on the hashed lane shard
 * (not the parent home shard): lookup is hashed-then-local, readdir merges
 * the local leftover, a dup is EXIST, rmdir drops it (I8 tombstone), a
 * recreate over the tombstone succeeds, and the dentry survives the
 * migration to HASHED. */
static int dir_has(struct efs_sim *s, efs_ino_t dir, const char *name);

static void test_mkdir_splitting(void)
{
    struct efs_sim *s = mk(138);
    efs_ino_t d = 0, m = 0, m2 = 0, pre = 0, g = 0;
    uint8_t layout = 99;
    char na[16], nb[16];
    uint32_t nlink = 0;
    int rc;

    CHECK(s, "mk");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "d", &d) == EFS_OK && d, "d");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "pre", &pre) == EFS_OK &&
              pre,
          "pre");
    CHECK(efs_sim_dir_begin_split(s, d) == EFS_OK, "split");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    CHECK(hashed_pair(d, na, nb) == 0, "pair");
    CHECK(efs_sim_mkdir(s, 0, d, na, &m) == EFS_OK && m, "hashed mkdir");
    CHECK(efs_sim_lookup(s, 0, d, na, &g) == EFS_OK && g == m, "lookup");
    CHECK(efs_sim_inode_nlink(s, d, &nlink, NULL) == EFS_OK && nlink == 3,
          "parent nlink");
    CHECK(dir_has(s, d, na) && dir_has(s, d, "pre"), "readdir merge");
    CHECK(efs_sim_mkdir(s, 0, d, na, &m2) == EFS_ERR_EXIST, "dup EXIST");
    CHECK(efs_sim_rmdir(s, 0, d, na) == EFS_OK, "rmdir hashed");
    CHECK(efs_sim_lookup(s, 0, d, na, &g) == EFS_ERR_NOT_FOUND, "gone");
    CHECK(efs_sim_mkdir(s, 0, d, na, &m2) == EFS_OK && m2 && m2 != m,
          "recreate over tombstone");
    CHECK(efs_sim_lookup(s, 0, d, na, &g) == EFS_OK && g == m2,
          "lookup recreated");
    while ((rc = efs_sim_dir_migrate(s, d)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "migrated");
    CHECK(efs_sim_dir_finish_hashed(s, d) == EFS_OK, "HASHED");
    CHECK(efs_sim_lookup(s, 1, d, na, &g) == EFS_OK && g == m2,
          "lookup after HASHED");
    CHECK(efs_sim_mkdir(s, 1, d, nb, &m) == EFS_OK && m, "HASHED mkdir");
    CHECK(efs_sim_lookup(s, 0, d, nb, &g) == EFS_OK && g == m,
          "lookup HASHED");
    CHECK(dir_has(s, d, nb) && dir_has(s, d, na) && dir_has(s, d, "pre"),
          "readdir HASHED");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

/* Populated LOCAL leftovers whose HASHED shard is on the other Raft
 * group migrate as a 2-shard txn (hashed PUT in that group's log).
 * Same-group leftovers stay DIR_MIGRATE. I8: a tombstoned leftover is
 * not resurrected. */
static int cross_group_nm(efs_ino_t parent, char *out)
{
    int i;
    uint32_t psh = efs_kv_inode_shard(parent);

    for (i = 0; i < 8192; i++) {
        snprintf(out, 16, "x%d", i);
        if (efs_kv_dir_lane(out) == 0)
            continue;
        if ((efs_kv_dentry_shard(parent, out, EFS_META_LAYOUT_HASHED) & 1u) !=
            (psh & 1u))
            return 0;
    }
    return -1;
}

static void test_migrate_populated(void)
{
    struct efs_sim *s = mk(139);
    efs_ino_t d = 0, pre = 0, x = 0, bar = 0, g = 0;
    uint8_t layout = 99;
    char xn[16];
    const char *nm;
    int rc;

    CHECK(s, "mk");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "d", &d) == EFS_OK && d, "d");
    CHECK(cross_group_nm(d, xn) == 0, "cross-group name");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "pre", &pre) == EFS_OK &&
              pre,
          "pre");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, xn, &x) == EFS_OK && x,
          "leftover");
    CHECK(efs_sim_dir_begin_split(s, d) == EFS_OK, "split");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    nm = hashed_nm(d);
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, nm, &bar) == EFS_OK && bar,
          "hashed create");
    CHECK(efs_sim_unlink(s, 0, d, "pre") == EFS_OK, "unlink leftover");
    CHECK(efs_sim_lookup(s, 0, d, "pre", &g) == EFS_ERR_NOT_FOUND, "I8 pre");
    while ((rc = efs_sim_dir_migrate(s, d)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "migrated");
    CHECK(efs_sim_lookup(s, 0, d, "pre", &g) == EFS_ERR_NOT_FOUND,
          "no resurrect pre");
    CHECK(efs_sim_lookup(s, 0, d, xn, &g) == EFS_OK && g == x, "moved leftover");
    CHECK(efs_sim_lookup(s, 1, d, xn, &g) == EFS_OK && g == x, "peer leftover");
    CHECK(efs_sim_lookup(s, 0, d, nm, &g) == EFS_OK && g == bar, "hashed stays");
    CHECK(dir_has(s, d, xn) && dir_has(s, d, nm) && !dir_has(s, d, "pre"),
          "readdir after migrate");
    CHECK(efs_sim_dir_finish_hashed(s, d) == EFS_OK, "HASHED");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_HASHED,
          "layout HASHED");
    CHECK(efs_sim_lookup(s, 1, d, xn, &g) == EFS_OK && g == x,
          "leftover after HASHED");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

/* Size trigger: LOCAL nents > EFS_DIR_SPREAD_MIN commits SPLITTING on
 * the parent-row PUT of the crossing create. The background migrator
 * then drains leftovers and FINISHes — no operator migrate. Unlink
 * decrements so a dir that dips back under the bound does not spread. */
static void test_auto_spread(void)
{
    struct efs_sim *s;
    efs_ino_t d = 0, f[5], g = 0;
    uint8_t layout = 99;
    char nm[8];
    int i;
    const char *hashed;

    CHECK(setenv("EFS_FAULT_DIR_SPREAD_MIN", "3", 1) == 0, "setenv");
    s = mk(140);
    CHECK(s, "mk");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "d", &d) == EFS_OK && d, "d");
    for (i = 0; i < 3; i++) {
        snprintf(nm, sizeof(nm), "f%d", i);
        CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, nm, &f[i]) == EFS_OK &&
                  f[i],
              "create below min");
    }
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_LOCAL,
          "still LOCAL at 3");
    CHECK(efs_sim_unlink(s, 0, d, "f2") == EFS_OK, "unlink");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "f2", &f[2]) == EFS_OK,
          "recreate still LOCAL");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_LOCAL,
          "LOCAL after recreate");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "f3", &f[3]) == EFS_OK &&
              f[3],
          "crossing create");
    CHECK(efs_sim_dir_layout(s, d, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_HASHED,
          "auto drain to HASHED");
    hashed = hashed_nm(d);
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, hashed, &f[4]) == EFS_OK &&
              f[4],
          "hashed create after auto-drain");
    CHECK(efs_sim_lookup(s, 1, d, "f0", &g) == EFS_OK && g == f[0], "peer f0");
    CHECK(efs_sim_lookup(s, 1, d, hashed, &g) == EFS_OK && g == f[4],
          "peer hashed");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
    unsetenv("EFS_FAULT_DIR_SPREAD_MIN");
}

/* Rename over an empty HASHED dest dir (never-used, then emptied with
 * used_shards set). Nonempty HASHED dest is NOT_EMPTY, not INVAL. */
static void test_rename_hashed_dir_overwrite(void)
{
    struct efs_sim *s = mk(135);
    efs_ino_t hs = 0, hx = 0, ha = 0, hb = 0, f = 0, g = 0;
    uint8_t layout = 99;
    int rc;

    CHECK(s, "mk");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "hs", &hs) == EFS_OK && hs, "mkdir hs");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "hx", &hx) == EFS_OK && hx, "mkdir hx");
    CHECK(efs_sim_dir_begin_split(s, hx) == EFS_OK, "split hx");
    while ((rc = efs_sim_dir_migrate(s, hx)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "hx migrated");
    CHECK(efs_sim_dir_finish_hashed(s, hx) == EFS_OK, "HASHED hx");
    CHECK(efs_sim_dir_layout(s, hx, &layout, NULL) == EFS_OK &&
              layout == EFS_META_LAYOUT_HASHED,
          "hx HASHED");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, "hs", EFS_ROOT_INO, "hx") == EFS_OK,
          "overwrite empty HASHED");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "hs", &g) == EFS_ERR_NOT_FOUND,
          "hs gone");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "hx", &g) == EFS_OK && g == hs,
          "hx is src");

    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "ha", &ha) == EFS_OK && ha, "mkdir ha");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "hb", &hb) == EFS_OK && hb, "mkdir hb");
    CHECK(efs_sim_dir_begin_split(s, hb) == EFS_OK, "split hb");
    while ((rc = efs_sim_dir_migrate(s, hb)) == EFS_OK)
        ;
    CHECK(rc == EFS_ERR_NOT_FOUND, "hb migrated");
    CHECK(efs_sim_dir_finish_hashed(s, hb) == EFS_OK, "HASHED hb");
    CHECK(efs_sim_create(s, 0, hb, S_IFREG | 0644, "c", &f) == EFS_OK && f,
          "child");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, "ha", EFS_ROOT_INO, "hb") ==
              EFS_ERR_NOT_EMPTY,
          "nonempty HASHED dest");
    CHECK(efs_sim_unlink(s, 0, hb, "c") == EFS_OK, "unlink child");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, "ha", EFS_ROOT_INO, "hb") == EFS_OK,
          "overwrite emptied HASHED");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "ha", &g) == EFS_ERR_NOT_FOUND,
          "ha gone");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "hb", &g) == EFS_OK && g == ha,
          "hb is src");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_lock_conflict_fence(void)
{
    struct efs_sim *s = mk(93);
    efs_ino_t ino = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "lk", &ino) ==
              EFS_OK,
          "create");
    CHECK(efs_sim_lock(s, 0, ino, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
                       EFS_LOCK_PROC, 1) == EFS_OK,
          "A");
    CHECK(efs_sim_lock(s, 1, ino, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
                       EFS_LOCK_PROC, 2) == EFS_ERR_AGAIN,
          "conflict");
    CHECK(efs_sim_lock(s, 1, ino, EFS_LOCK_FLOCK, EFS_LOCK_EX, 0, ~(uint64_t)0,
                       EFS_LOCK_OFD, 9) == EFS_OK,
          "flock");
    CHECK(efs_sim_lockw(s, 1, ino, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
                        EFS_LOCK_PROC, 2) == EFS_ERR_BUSY,
          "queued");
    CHECK(efs_sim_session_fence(s, 1) == EFS_OK, "fence B");
    CHECK(efs_sim_unlock(s, 0, ino, EFS_LOCK_FCNTL, 0, 10, EFS_LOCK_PROC, 1) ==
              EFS_OK,
          "unlock");
    CHECK(efs_sim_lock(s, 0, ino, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
                       EFS_LOCK_PROC, 1) == EFS_OK,
          "A regrant; fenced waiter never granted");
    efs_sim_free(s);
}

static int dir_has(struct efs_sim *s, efs_ino_t dir, const char *name)
{
    struct efs_meta_dir_cursor cur;
    struct efs_meta_dir_ent ents[16];
    uint32_t n = 0, i;

    memset(&cur, 0, sizeof(cur));
    do {
        n = 0;
        if (efs_sim_readdir(s, dir, &cur, ents, 16, &n) != EFS_OK)
            return 0;
        for (i = 0; i < n; i++)
            if (strcmp(ents[i].name, name) == 0)
                return 1;
    } while (!cur.done);
    return 0;
}

static void test_single_shard_ops(void)
{
    struct efs_sim *s = mk(101);
    efs_ino_t f = 0, d = 0, nested = 0, leaf = 0;
    struct efs_meta_stat st;
    struct efs_meta_setattr sa;
    struct efs_meta_path_hop hops[8];
    uint32_t n = 0;
    uint8_t src[64];
    uint64_t mt;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "f", &f) == EFS_OK,
          "create");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && st.size == 0 && st.nlink == 1,
          "stat empty");
    CHECK((st.mode & 07777u) == 0644 && st.uid == 1000, "create attrs");

    fill(src, sizeof(src));
    CHECK(efs_sim_put_stripe(s, 0, f, 0, src, sizeof(src), -1) == EFS_OK, "put");
    CHECK(efs_sim_publish(s, 0, f, 0, sizeof(src)) == EFS_OK, "publish");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && st.size == sizeof(src), "size");
    mt = st.mtime;

    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0600;
    CHECK(efs_sim_setattr(s, 0, f, &sa) == EFS_OK, "chmod");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK, "stat");
    CHECK((st.mode & 07777u) == 0600 && S_ISREG(st.mode), "mode, type held");
    CHECK(st.mtime == mt, "chmod does not move mtime");
    CHECK(st.size == sizeof(src), "size held");

    CHECK(dir_has(s, EFS_ROOT_INO, "f"), "readdir sees f");

    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, "d", &d) == EFS_OK && d, "mkdir");
    CHECK(efs_sim_mkdir(s, 0, d, "n", &nested) == EFS_OK && nested, "nested");
    CHECK(efs_sim_create(s, 0, nested, S_IFREG | 0644, "leaf", &leaf) == EFS_OK,
          "leaf");
    CHECK(dir_has(s, EFS_ROOT_INO, "d"), "readdir sees d");
    CHECK(efs_sim_lookup_path(s, 0, "/d/n/leaf", hops, 8, &n) == EFS_OK && n == 3,
          "path");
    CHECK(hops[0].ino == d && S_ISDIR(hops[0].mode), "hop a");
    CHECK(hops[1].ino == nested && S_ISDIR(hops[1].mode), "hop n");
    CHECK(hops[2].ino == leaf && S_ISREG(hops[2].mode), "hop leaf");

    /* A lost leader must not change a linearizable read: the remaining
     * majority still has the committed setattr and the nested mkdir. */
    CHECK(efs_sim_crash(s, EFS_SIM_META) == EFS_OK, "crash leader");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && (st.mode & 07777u) == 0600,
          "stat after crash");
    CHECK(efs_sim_lookup_path(s, 0, "/d/n/leaf", hops, 8, &n) == EFS_OK &&
              n == 3 && hops[2].ino == leaf,
          "path after crash");
    CHECK(efs_sim_restart(s, EFS_SIM_META) == EFS_OK, "restart");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && st.size == sizeof(src),
          "stat after restart");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_utimens_fence(void)
{
    struct efs_sim *s = mk(103);
    efs_ino_t f = 0;
    struct efs_meta_stat st;
    struct efs_meta_utimens u;
    struct efs_meta_setattr sa;
    uint8_t src[64];
    uint64_t write_mt, after;

    CHECK(s, "mk");
    fill(src, sizeof(src));
    CHECK(efs_sim_clock_step(s, 50) == EFS_OK, "tick");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "f", &f) == EFS_OK,
          "create");
    CHECK(efs_sim_put_stripe(s, 0, f, 0, src, sizeof(src), -1) == EFS_OK, "put0");
    CHECK(efs_sim_publish(s, 0, f, 0, sizeof(src)) == EFS_OK, "pub0");
    CHECK(efs_sim_put_stripe(s, 0, f, 1, src, sizeof(src), -1) == EFS_OK, "put1");
    CHECK(efs_sim_publish(s, 0, f, 1, (uint64_t)EFS_SIM_CHUNK + sizeof(src)) ==
              EFS_OK,
          "pub1");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK, "stat");
    write_mt = st.mtime;
    CHECK(write_mt > 1, "writes stamped a real time");

    memset(&u, 0, sizeof(u));
    u.mask = EFS_META_SET_MTIME | EFS_META_SET_ATIME;
    u.mtime = 1;
    u.atime = 2;
    CHECK(efs_sim_utimens(s, 0, f, &u) == EFS_OK, "utimens");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK, "stat");
    CHECK(st.mtime == 1 && st.atime == 2, "backwards honored");

    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0600;
    CHECK(efs_sim_setattr(s, 0, f, &sa) == EFS_OK, "chmod");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && st.mtime == 1,
          "chmod left utimens mtime");

    u.expect_gen = st.generation + 1;
    CHECK(efs_sim_utimens(s, 0, f, &u) == EFS_ERR_STALE, "stale handle");

    CHECK(efs_sim_crash(s, EFS_SIM_META) == EFS_OK, "crash");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && st.mtime == 1, "after crash");
    CHECK(efs_sim_restart(s, EFS_SIM_META) == EFS_OK, "restart");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && st.mtime == 1, "after restart");

    CHECK(efs_sim_clock_step(s, 10) == EFS_OK, "tick");
    after = efs_sim_now(s);
    CHECK(efs_sim_put_stripe(s, 0, f, 64, src, sizeof(src), -1) == EFS_OK,
          "put after");
    CHECK(efs_sim_publish(s, 0, f, 64,
                          64ull * (uint64_t)EFS_SIM_CHUNK + sizeof(src)) ==
              EFS_OK,
          "pub after");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK, "stat");
    CHECK(st.mtime >= after, "write after fence is visible");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_lock_deadlock(void)
{
    struct efs_sim *s = mk(97);
    efs_ino_t ino = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "dl", &ino) ==
              EFS_OK,
          "create");
    CHECK(efs_sim_lock(s, 0, ino, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
                       EFS_LOCK_PROC, 1) == EFS_OK,
          "A");
    CHECK(efs_sim_lock(s, 1, ino, EFS_LOCK_FCNTL, EFS_LOCK_EX, 10, 20,
                       EFS_LOCK_PROC, 2) == EFS_OK,
          "B");
    CHECK(efs_sim_lockw(s, 0, ino, EFS_LOCK_FCNTL, EFS_LOCK_EX, 10, 20,
                        EFS_LOCK_PROC, 1) == EFS_ERR_BUSY,
          "A waits");
    CHECK(efs_sim_lockw(s, 1, ino, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
                        EFS_LOCK_PROC, 2) == EFS_ERR_DEADLK,
          "EDEADLK");
    efs_sim_free(s);
}

static void test_truncate_range_del(void)
{
    struct efs_sim *s = mk(107);
    efs_ino_t f = 0;
    struct efs_meta_stat st;
    uint8_t src[64], got[64];

    CHECK(s, "mk");
    fill(src, sizeof(src));
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "f", &f) == EFS_OK,
          "create");
    CHECK(efs_sim_put_stripe(s, 0, f, 0, src, sizeof(src), -1) == EFS_OK, "put0");
    CHECK(efs_sim_publish(s, 0, f, 0, sizeof(src)) == EFS_OK, "pub0");
    CHECK(efs_sim_put_stripe(s, 0, f, 64, src, sizeof(src), -1) == EFS_OK, "put64");
    CHECK(efs_sim_publish(s, 0, f, 64, (uint64_t)EFS_SIM_CHUNK + sizeof(src)) ==
              EFS_OK,
          "pub64");
    CHECK(efs_sim_read_chunk(s, f, 0, got, sizeof(got)) == EFS_OK, "read0");
    CHECK(efs_sim_read_chunk(s, f, 64, got, sizeof(got)) == EFS_OK, "read64");

    /* D25: the truncate entry is O(1) and masks; it deletes no row. The
     * sim models no sweep, so the masked rows stay (sweep and reclaim are
     * covered by test_meta_apply and the cluster gates). */
    CHECK(efs_sim_truncate(s, 0, f, 0) == EFS_OK, "truncate zero");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && st.size == 0, "size zero");
    CHECK(efs_sim_read_chunk(s, f, 64, got, sizeof(got)) == EFS_OK,
          "masked row stays until a sweep");

    CHECK(efs_sim_crash(s, EFS_SIM_META) == EFS_OK, "crash");
    CHECK(efs_sim_restart(s, EFS_SIM_META) == EFS_OK, "restart");
    CHECK(efs_sim_getattr(s, f, &st) == EFS_OK && st.size == 0, "durable size");
    CHECK(efs_sim_truncate(s, 0, f, 10) == EFS_OK &&
              efs_sim_getattr(s, f, &st) == EFS_OK && st.size == 10,
          "extend after restart");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_link_i17(void)
{
    struct efs_sim *s = mk(81);
    efs_ino_t f = 0, d = 0, g = 0;
    struct efs_txid t;
    const char *nm;
    uint32_t nlink = 0;

    CHECK(s, "mk");
    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "f", &f) == EFS_OK &&
              f,
          "file");
    nm = scatter(EFS_ROOT_INO);
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, nm, &d) == EFS_OK && d, "dir");
    CHECK(efs_kv_inode_shard(d) != efs_kv_inode_shard(f), "two shards");
    CHECK(efs_sim_link_until(s, EFS_ROOT_INO, "f", d, "alias", &t,
                             EFS_SIM_TXN_PREPARE) == EFS_OK,
          "prepare");
    CHECK(efs_sim_lookup(s, 0, d, "alias", &g) == EFS_ERR_NOT_FOUND,
          "I17 no half-apply");
    CHECK(efs_sim_txn_finish(s, &t, 0) == EFS_OK, "abort");
    CHECK(efs_sim_inode_nlink(s, f, &nlink, NULL) == EFS_OK && nlink == 1,
          "nlink unchanged");
    CHECK(efs_sim_link(s, 0, EFS_ROOT_INO, "f", d, "alias") == EFS_OK, "link");
    CHECK(efs_sim_lookup(s, 1, d, "alias", &g) == EFS_OK && g == f, "visible");
    CHECK(efs_sim_inode_nlink(s, f, &nlink, NULL) == EFS_OK && nlink == 2,
          "nlink 2");
    CHECK(efs_sim_unlink(s, 0, EFS_ROOT_INO, "f") == EFS_OK, "unlink orig");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "f", &g) == EFS_ERR_NOT_FOUND,
          "orig gone");
    CHECK(efs_sim_lookup(s, 0, d, "alias", &g) == EFS_OK && g == f, "alias");
    CHECK(efs_sim_inode_nlink(s, f, &nlink, NULL) == EFS_OK && nlink == 1,
          "nlink 1");
    CHECK(efs_sim_unlink(s, 0, d, "alias") == EFS_OK, "last cross-shard");
    CHECK(efs_sim_lookup(s, 0, d, "alias", &g) == EFS_ERR_NOT_FOUND, "gone");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_rmdir_rename(void)
{
    struct efs_sim *s = mk(83);
    efs_ino_t d = 0, f = 0, g = 0, d2 = 0;
    struct efs_txid t;
    const char *nm;

    CHECK(s, "mk");
    nm = scatter(EFS_ROOT_INO);
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, nm, &d) == EFS_OK && d, "mkdir");
    CHECK(efs_sim_rmdir_until(s, EFS_ROOT_INO, nm, &t, EFS_SIM_TXN_PREPARE) ==
              EFS_OK,
          "rmdir prepare");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_OK && g == d,
          "I17 still there");
    CHECK(efs_sim_txn_finish(s, &t, 0) == EFS_OK, "abort");
    CHECK(efs_sim_create(s, 0, d, S_IFREG | 0644, "x", &f) == EFS_OK, "child");
    CHECK(efs_sim_rmdir(s, 0, EFS_ROOT_INO, nm) == EFS_ERR_NOT_EMPTY, "not empty");
    CHECK(efs_sim_unlink(s, 0, d, "x") == EFS_OK, "unlink child");
    CHECK(efs_sim_rmdir(s, 0, EFS_ROOT_INO, nm) == EFS_OK, "rmdir");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_ERR_NOT_FOUND,
          "dir gone");

    CHECK(efs_sim_create(s, 0, EFS_ROOT_INO, S_IFREG | 0644, "a", &f) == EFS_OK,
          "a");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, "a", EFS_ROOT_INO, "b") == EFS_OK,
          "same-dir");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "a", &g) == EFS_ERR_NOT_FOUND,
          "old");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "b", &g) == EFS_OK && g == f,
          "new");
    nm = scatter(EFS_ROOT_INO);
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, nm, &d2) == EFS_OK, "dest dir");
    CHECK(efs_sim_rename_until(s, EFS_ROOT_INO, "b", d2, "c", &t,
                               EFS_SIM_TXN_DECISION) == EFS_OK,
          "cross decide");
    CHECK(efs_sim_lookup(s, 0, d2, "c", &g) == EFS_OK && g == f,
          "visible at decision");
    CHECK(efs_sim_txn_finish(s, &t, 1) == EFS_OK, "resolve");
    CHECK(efs_sim_lookup(s, 1, EFS_ROOT_INO, "b", &g) == EFS_ERR_NOT_FOUND,
          "src gone");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, nm, EFS_ROOT_INO, "moved") == EFS_OK,
          "dir rename");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, "moved", &g) == EFS_OK && g == d2,
          "moved");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, nm, &g) == EFS_ERR_NOT_FOUND,
          "old dir name");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

static void test_dir_rename(void)
{
    struct efs_sim *s = mk(85);
    efs_ino_t a = 0, b = 0, g = 0;
    struct efs_txid t, t2;
    struct efs_meta_stat st;
    char na[16], nb[16];

    CHECK(s, "mk");
    snprintf(na, sizeof(na), "%s", scatter_nth(EFS_ROOT_INO, 0));
    snprintf(nb, sizeof(nb), "%s", scatter_nth(EFS_ROOT_INO, 1));
    CHECK(strcmp(na, nb) != 0, "two names");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, na, &a) == EFS_OK && a, "mkdir a");
    CHECK(efs_sim_mkdir(s, 0, EFS_ROOT_INO, nb, &b) == EFS_OK && b, "mkdir b");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, na, a, "x") == EFS_ERR_INVAL,
          "into self");
    CHECK(efs_sim_rename_until(s, EFS_ROOT_INO, na, b, "a", &t,
                               EFS_SIM_TXN_PREPARE) == EFS_OK,
          "prepare a into b");
    CHECK(efs_sim_lookup(s, 0, b, "a", &g) == EFS_ERR_NOT_FOUND, "I17");
    CHECK(efs_sim_rename_until(s, EFS_ROOT_INO, nb, a, "b", &t2,
                               EFS_SIM_TXN_PREPARE) == EFS_ERR_BUSY,
          "cycle prepare");
    CHECK(efs_sim_txn_finish(s, &t, 1) == EFS_OK, "commit a into b");
    CHECK(efs_sim_lookup(s, 0, b, "a", &g) == EFS_OK && g == a, "nested");
    CHECK(efs_sim_lookup(s, 0, EFS_ROOT_INO, na, &g) == EFS_ERR_NOT_FOUND,
          "a gone");
    CHECK(efs_sim_getattr(s, b, &st) == EFS_OK && st.nlink == 3, "b nlink");
    CHECK(efs_sim_rename(s, 0, EFS_ROOT_INO, nb, a, "b") == EFS_ERR_INVAL,
          "cycle committed");
    CHECK(efs_sim_check(s) == EFS_OK, "check");
    efs_sim_free(s);
}

/* Case filter: with no argument every case runs; otherwise a case runs when
 * some argument is a substring of its name.  --list prints the case names and
 * exits 0; an argument that matches no case exits 2, so a misspelling is not
 * a silent pass. */
static int g_argc, g_list;
static char **g_argv;
static char *g_used;

static void run_init(int argc, char **argv)
{
    g_argc = argc;
    g_argv = argv;
    g_list = argc == 2 && !strcmp(argv[1], "--list");
    g_used = calloc((size_t)argc, 1);
    if (!g_used)
        abort();
}

static int run_case(const char *name)
{
    int hit = g_argc == 1;

    if (g_list) {
        puts(name);
        return 0;
    }
    for (int i = 1; i < g_argc; i++)
        if (strstr(name, g_argv[i]))
            hit = g_used[i] = 1;
    return hit;
}
#define RUN(fn) do { if (run_case(#fn)) fn(); } while (0)

static int run_unmatched(void)
{
    int bad = 0;

    for (int i = 1; i < g_argc && !g_list; i++)
        if (!g_used[i]) {
            fprintf(stderr, "%s: no case matches '%s' (see --list)\n", g_argv[0], g_argv[i]);
            bad = 1;
        }
    return bad;
}

int main(int argc, char **argv)
{
    run_init(argc, argv);
    RUN(test_replay);
    RUN(test_table);
    RUN(test_export_mkfs);
    RUN(test_export_salt);
    RUN(test_restart);
    RUN(test_publish_roundtrip);
    RUN(test_orphan);
    RUN(test_i14);
    RUN(test_i25);
    RUN(test_faults);
    RUN(test_opid_window);
    RUN(test_opid_capacity);
    RUN(test_i16);
    RUN(test_i1_one_leader);
    RUN(test_i3_term_fence);
    RUN(test_i4_no_quorum_commit);
    RUN(test_readindex);
    RUN(test_l8_desired_placement);
    RUN(test_mkdir_i17);
    RUN(test_mkdir_crash_after_prepare);
    RUN(test_mkdir_visible_at_decision);
    RUN(test_link_i17);
    RUN(test_rmdir_rename);
    RUN(test_dir_rename);
    RUN(test_i23_session_fence);
    RUN(test_i19_open_unlinked);
    RUN(test_i23_barrier_holds_leases);
    RUN(test_i20_cas);
    RUN(test_i13_fileid);
    RUN(test_i22_epoch);
    RUN(test_i8_spread);
    RUN(test_i8_unlink_rmdir);
    RUN(test_hashed_dir_stat);
    RUN(test_rename_hashed);
    RUN(test_unlink_rmdir_hashed);
    RUN(test_link_hashed);
    RUN(test_link_splitting);
    RUN(test_rename_splitting);
    RUN(test_mkdir_splitting);
    RUN(test_migrate_populated);
    RUN(test_auto_spread);
    RUN(test_rename_hashed_dir_overwrite);
    RUN(test_single_shard_ops);
    RUN(test_utimens_fence);
    RUN(test_truncate_range_del);
    RUN(test_lock_conflict_fence);
    RUN(test_lock_deadlock);
    if (g_list)
        return 0;
    if (run_unmatched())
        return 2;
    if (failures) {
        fprintf(stderr, "test_sim: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_sim: OK\n");
    return 0;
}
