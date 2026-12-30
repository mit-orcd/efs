/* K580: a logged batch whose trailing memtable flush is refused is still the
 * batch's success. Raft applies an entry again when its apply answers an
 * error, so an entry that takes "the next N" would take effect twice.
 * The refusal is the kv_imm calloc, once, by the linker wrap. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_lsm.h"
#include "efs/meta_apply.h"
#include "efs/put_ticket.h"
#include "efs/kv_key.h"
#include "efs/session.h"
#include "../src/kv/kv_lsm_internal.h"
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "test_tmpdir.h"

#define CHECK(c, msg) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, msg); exit(1); } } while (0)
#define T0 1000000000000000000ull
#define ROWS 100u

void *__real_calloc(size_t, size_t);
static __thread int refuse; /* the applying thread only: the bloom thread allocates too */
static int refused;
static __thread int slot_countdown; /* refuse the Nth segment-list allocation of a merge */
static int slot_refused;
void *__wrap_calloc(size_t a, size_t b)
{
    if (slot_countdown && b == sizeof(struct seg_slot) && !--slot_countdown) {
        slot_refused++;
        return NULL;
    }
    if (refuse && a == 1 && b == sizeof(struct kv_imm)) {
        refuse = 0;
        refused++;
        return NULL;
    }
    return __real_calloc(a, b);
}


/* K580: the chunk's intent read cannot allocate its block. */
void *__real_malloc(size_t);
int __real_efs_txn_key_exclusive(struct efs_kv *, const uint8_t *, uint32_t);
static __thread int refuse_intent, refuse_block;
static int intent_refused;
void *__wrap_malloc(size_t n)
{
    if (refuse_block) {
        refuse_block = 0;
        intent_refused++;
        return NULL;
    }
    return __real_malloc(n);
}
int __wrap_efs_txn_key_exclusive(struct efs_kv *kv, const uint8_t *key, uint32_t klen)
{
    refuse_block = refuse_intent;
    refuse_intent = 0;
    int rc = __real_efs_txn_key_exclusive(kv, key, klen);
    refuse_block = 0;
    return rc;
}

/* One raft apply: the entry's batches and the cursor row commit as one. */
static int apply(struct efs_kv *kv, int (*entry)(struct efs_kv *, void *), void *ctx)
{
    static const uint8_t ck[7] = {0xff, 0xff, 'z', 'k', '5', '8', '0'};
    struct efs_kv_item cur = {EFS_KV_PUT, ck, sizeof(ck), ck, sizeof(ck)};
    CHECK(efs_kv_lsm_apply_begin(kv) == EFS_OK, "apply begin");
    int rc = entry(kv, ctx);
    int end = efs_kv_lsm_apply_end(kv, rc == EFS_OK ? &cur : NULL);
    return rc != EFS_OK ? rc : end;
}

/* Apply with one refused freeze; on an error apply the same entry again, as raft does. */
static void apply_refused(struct efs_kv *kv, int (*entry)(struct efs_kv *, void *), void *ctx)
{
    refuse = 1;
    int rc = apply(kv, entry, ctx);
    printf("first apply rc=%d refused=%d\n", rc, refused);
    CHECK(refused == 1, "the kv_imm allocation was refused");
    if (rc != EFS_OK)
        CHECK(apply(kv, entry, ctx) == EFS_OK, "second apply");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "the engine takes the flush afterwards");
}

static char dir[EFS_TEST_PATH];

/* Setup runs without flushes; then reopen so every batch wants one. */
static struct efs_kv *reopen_small(struct efs_kv *kv)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 1};
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush setup");
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(kv && efs_kv_lsm_flush(kv) == EFS_OK, "reopen");
    return kv;
}

struct sweep { efs_ino_t ino; uint64_t gen; struct efs_fence_history h; };

static int sweep_entry(struct efs_kv *kv, void *p)
{
    struct sweep *s = p;
    return efs_meta_apply_trunc_sweep(kv, s->ino, s->gen, 0, s->h.entries[s->h.count - 1].epoch,
                                      EFS_MIN_CHUNK_SIZE, &s->h);
}

struct dump { uint8_t *p; size_t n, cap; unsigned keys; };

static int dump_row(void *user, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    struct dump *d = user;
    size_t need = d->n + 8 + kl + vl;
    if (need > d->cap)
        CHECK((d->p = realloc(d->p, d->cap = 2 * need)) != NULL, "dump");
    memcpy(d->p + d->n, &kl, 4);
    memcpy(d->p + d->n + 4, &vl, 4);
    memcpy(d->p + d->n + 8, k, kl);
    memcpy(d->p + d->n + 8 + kl, v, vl);
    d->n = need;
    d->keys++;
    return 0;
}

static int same_rows(struct efs_kv *a, struct efs_kv *b)
{
    struct dump x = {0}, y = {0};
    CHECK(efs_kv_scan_prefix(a, (const uint8_t *)"", 0, dump_row, &x) == EFS_OK &&
          efs_kv_scan_prefix(b, (const uint8_t *)"", 0, dump_row, &y) == EFS_OK && x.keys, "scan");
    int same = x.n == y.n && !memcmp(x.p, y.p, x.n);
    printf("rows: A %u keys, B %u keys, %s\n", x.keys, y.keys, same ? "identical" : "DIFFERENT");
    free(x.p);
    free(y.p);
    return same;
}

static char path_b[EFS_TEST_PATH];
static struct efs_kv *open_b(void)
{
    efs_test_path(path_b, sizeof(path_b), "efs-k580b-XXXXXX");
    CHECK(efs_test_mkdtemp(path_b), "tmpdir B");
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC};
    struct efs_kv *kv = efs_kv_lsm_open(path_b, &cfg);
    CHECK(kv != NULL, "open B");
    return kv;
}

/* A resolved intent leaves a tombstone in a segment, so the read of the absent intent loads a block. */
static void intent_tombstone(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    uint8_t lk[EFS_KV_KEY_MAX], ik[EFS_KV_KEY_MAX + 8];
    uint32_t lkl = 0, il = 0;
    CHECK(efs_kv_key_lane(efs_kv_lane_shard(ino, 0), ino, gen, 0, lk, &lkl) == EFS_OK &&
          efs_kv_key_intent(lk, lkl, ik, &il) == EFS_OK, "intent key");
    /* A segment of its own: its block is not the cached one of the lane row. */
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush before the tombstone");
    CHECK(efs_kv_put(kv, ik, il, (const uint8_t *)"x", 1) == EFS_OK && efs_kv_del(kv, ik, il) == EFS_OK, "tombstone");
}

/* The setup of sweep_case, for the store at path, with the intent tombstone. */
static struct efs_kv *nomemread_setup(struct efs_kv *kv, const char *path, struct sweep *out)
{
    const struct efs_meta_attrs at = {1000, 1000, T0};
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;
    struct sweep s = {0};
    struct efs_meta_row r;
    snprintf(dir, sizeof(dir), "%s", path);
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, "f", &s.ino) == EFS_OK, "create");
    for (uint32_t k = 0; k <= ROWS; k++) {
        struct efs_meta_pub p = {0};
        CHECK(efs_meta_apply_get_inode(kv, s.ino, &r) == EFS_OK, "row");
        p.ino = s.ino;
        p.chunk_index = k * EFS_META_LANES;
        p.new_size = (p.chunk_index + 1ull) * cs;
        p.candidate_gen = 0x100 + k;
        p.coding_profile_id = EFS_META_PROFILE_K2F1;
        p.content_epoch = r.content_epoch;
        p.now = T0 + 1;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            p.ch.nodes[i] = (efs_node_id_t)(i + 1);
            p.ch.checksums[i][0] = (uint8_t)(0x10 + i);
        }
        CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "publish");
    }
    struct efs_meta_truncate_lazy t = {0};
    uint64_t epoch = 0;
    CHECK(efs_meta_apply_get_inode(kv, s.ino, &r) == EFS_OK, "row");
    t.ino = s.ino;
    t.inode_gen = s.gen = r.generation;
    t.expect_epoch = r.content_epoch;
    t.expect_base_size = r.base_size;
    t.size = 100;
    t.mtime_ns = T0 + 100;
    t.kind = EFS_META_TRUNCATE_SHRINK;
    t.q.id.client_uuid[15] = 9;
    t.q.id.session_epoch = 1;
    t.q.id.seq = 1;
    CHECK(efs_session_create(kv, t.q.id.client_uuid, 1) == EFS_OK, "session");
    uint32_t sh = efs_kv_inode_shard(s.ino);
    CHECK(efs_session_register(kv, t.q.id.client_uuid, 1, sh) == EFS_OK &&
          efs_session_establish(kv, sh, t.q.id.client_uuid, 1) == EFS_OK, "establish");
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &epoch) == EFS_OK, "truncate");
    CHECK(efs_meta_get_fence_history(kv, s.ino, s.gen, EFS_META_FENCE_INODE, &s.h) == EFS_OK && s.h.count, "history");
    intent_tombstone(kv, s.ino, s.gen);
    kv = reopen_small(kv);
    *out = s;
    return kv;
}

static void nomemread_case(struct efs_kv *kv)
{
    struct sweep s;
    static char path_a[EFS_TEST_PATH];
    snprintf(path_a, sizeof(path_a), "%s", dir);
    struct efs_kv *b = open_b();
    kv = nomemread_setup(kv, path_a, &s);
    b = nomemread_setup(b, path_b, &s);
    CHECK(apply(kv, sweep_entry, &s) == EFS_OK, "sweep A");
    refuse_intent = 1;
    int rc = apply(b, sweep_entry, &s);
    printf("first apply rc=%d refused=%d\n", rc, intent_refused);
    if (intent_refused != 1) {
        printf("NOTRUN k580: the refusal did not fire\n");
        exit(2);
    }
    if (rc != EFS_OK)
        CHECK(apply(b, sweep_entry, &s) == EFS_OK, "second apply");
    CHECK(same_rows(kv, b), "both members hold the same rows");
    CHECK(rc == EFS_ERR_NOMEM, "the refused read refused the apply with NOMEM");
    efs_kv_lsm_close(b);
    efs_kv_lsm_close(kv);
}

static void sweep_case(struct efs_kv *kv)
{
    const struct efs_meta_attrs at = {1000, 1000, T0};
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;
    struct sweep s = {0};
    struct efs_meta_row r;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, "f", &s.ino) == EFS_OK, "create");
    /* Lane 0 holds chunks 0, 64, 128, ...: chunk 0 stays, ROWS rows die. */
    for (uint32_t k = 0; k <= ROWS; k++) {
        struct efs_meta_pub p = {0};
        CHECK(efs_meta_apply_get_inode(kv, s.ino, &r) == EFS_OK, "row");
        p.ino = s.ino;
        p.chunk_index = k * EFS_META_LANES;
        p.new_size = (p.chunk_index + 1ull) * cs;
        p.candidate_gen = 0x100 + k;
        p.coding_profile_id = EFS_META_PROFILE_K2F1;
        p.content_epoch = r.content_epoch;
        p.now = T0 + 1;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            p.ch.nodes[i] = (efs_node_id_t)(i + 1);
            p.ch.checksums[i][0] = (uint8_t)(0x10 + i);
        }
        CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "publish");
    }
    struct efs_meta_truncate_lazy t = {0};
    uint64_t epoch = 0;
    CHECK(efs_meta_apply_get_inode(kv, s.ino, &r) == EFS_OK, "row");
    t.ino = s.ino;
    t.inode_gen = s.gen = r.generation;
    t.expect_epoch = r.content_epoch;
    t.expect_base_size = r.base_size;
    t.size = 100;
    t.mtime_ns = T0 + 100;
    t.kind = EFS_META_TRUNCATE_SHRINK;
    t.q.id.client_uuid[15] = 9;
    t.q.id.session_epoch = 1;
    t.q.id.seq = 1;
    CHECK(efs_session_create(kv, t.q.id.client_uuid, 1) == EFS_OK, "session");
    uint32_t sh = efs_kv_inode_shard(s.ino);
    CHECK(efs_session_register(kv, t.q.id.client_uuid, 1, sh) == EFS_OK &&
          efs_session_establish(kv, sh, t.q.id.client_uuid, 1) == EFS_OK, "establish");
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &epoch) == EFS_OK, "truncate");
    CHECK(efs_meta_get_fence_history(kv, s.ino, s.gen, EFS_META_FENCE_INODE, &s.h) == EFS_OK && s.h.count, "history");

    kv = reopen_small(kv);
    apply_refused(kv, sweep_entry, &s);
    uint64_t next = 0;
    CHECK(efs_meta_get_lane_sweep_next(kv, s.ino, s.gen, 0, &next) == EFS_OK, "cursor");
    unsigned left = 0;
    for (uint32_t k = 1; k <= ROWS; k++) {
        struct efs_meta_chunk ch;
        left += efs_meta_apply_get_chunk(kv, s.ino, k * EFS_META_LANES, &ch) == EFS_OK;
    }
    printf("sweep: cursor=%llu rows_left=%u (one application: cursor below %u, rows_left %u)\n",
           (unsigned long long)next, left, 65 * EFS_META_LANES, ROWS - 63);
    CHECK(left == ROWS - 63, "one application sweeps 64 rows (chunk 0 and 63 dead ones)");
    efs_kv_lsm_close(kv);
}

/* A merge run by the applying thread (no compactor thread) has its write refused once: what the thread's
 * failure does, this one does too, so it is not tried again by every batch. */
static __thread int refuse_fsync;
static int fsync_refused;
int __real_fsync(int fd);
int __wrap_fsync(int fd)
{
    if (refuse_fsync) {
        refuse_fsync = 0;
        fsync_refused++;
        errno = EIO;
        return -1;
    }
    return __real_fsync(fd);
}

static void merge_case(struct efs_kv *kv)
{
    static const uint8_t k[2] = {'m', 0};
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 1, .l0_max = 2};
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(kv != NULL, "reopen");
    kv_compactor_stop(kv->ctx);
    for (int i = 0; i < 2; i++)
        CHECK(efs_kv_put(kv, k, 2, k, 2) == EFS_OK && efs_kv_lsm_flush(kv) == EFS_OK, "an L0 segment");
    refuse_fsync = 1;
    int rc = efs_kv_put(kv, k, 2, k, 2);
    int next = efs_kv_put(kv, k, 2, k, 2);
    if (!fsync_refused) {
        printf("NOTRUN k580 merge: no inline merge wrote\n");
        exit(2);
    }
    printf("merge: batch rc=%d next batch rc=%d refused=%d\n", rc, next, fsync_refused);
    CHECK(rc == EFS_OK, "the logged batch is OK");
    CHECK(next == EFS_ERR_IO, "a failed inline merge latches the store");
    efs_kv_lsm_close(kv);
}

/* A store whose compactor thread cannot start does not open. open() starts the flusher first, then it. */
static int thread_countdown, thread_refused;
int __real_pthread_create(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
int __wrap_pthread_create(pthread_t *t, const pthread_attr_t *a, void *(*fn)(void *), void *arg)
{
    if (thread_countdown && !--thread_countdown) {
        thread_refused++;
        return EAGAIN;
    }
    return __real_pthread_create(t, a, fn, arg);
}

static void nothread_case(struct efs_kv *kv)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC};
    efs_kv_lsm_close(kv);
    thread_countdown = 2;
    kv = efs_kv_lsm_open(dir, &cfg);
    if (!thread_refused) {
        printf("NOTRUN k580 nothread: the open started fewer than two threads\n");
        exit(2);
    }
    printf("nothread: open %s with the compactor thread refused\n", kv ? "succeeded" : "failed");
    CHECK(kv == NULL, "a store without its compactor does not open");
    kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(kv != NULL, "and opens again once the thread starts");
    efs_kv_lsm_close(kv);
}

/* A merge refused one of its segment lists answers NOMEM and frees each list once. */
static void listalloc_case(struct efs_kv *kv)
{
    static const uint8_t k[2] = {'l', 0};
    for (int i = 0; i < 2; i++)
        CHECK(efs_kv_put(kv, k, 2, k, 2) == EFS_OK && efs_kv_lsm_flush(kv) == EFS_OK, "an L0 segment");
    for (int n = 1;; n++) {
        int before = slot_refused;
        slot_countdown = n;
        int rc = efs_kv_lsm_compact(kv);
        slot_countdown = 0;
        if (slot_refused == before) {
            CHECK(rc == EFS_OK, "the merge with nothing refused");
            break;
        }
        printf("listalloc: allocation %d refused, merge rc=%d\n", n, rc);
        /* BUSY: K545's read-back of the new file had no memory; the inputs are kept and merged again. */
        CHECK(rc == EFS_ERR_NOMEM || rc == EFS_ERR_BUSY, "a refused list is NOMEM");
    }
    if (slot_refused < 2) {
        printf("NOTRUN k580 listalloc: %d list allocations refused\n", slot_refused);
        exit(2);
    }
    efs_kv_lsm_close(kv);
}

struct drain { struct efs_put_stream st; uint32_t moved; };

static int drain_entry(struct efs_kv *kv, void *p)
{
    struct drain *d = p;
    return efs_put_ticket_drain(kv, &d->st, EFS_PUT_TICKET_DRAIN_MAX, &d->moved);
}

static void drain_case(struct efs_kv *kv)
{
    const struct efs_meta_attrs at = {0, 0, 1};
    const uint32_t n = EFS_PUT_TICKET_DRAIN_MAX + 36;
    static struct efs_put_ticket t[EFS_PUT_TICKET_DRAIN_MAX + 36];
    struct efs_meta_row row;
    efs_ino_t ino;
    uint8_t uuid[16] = {93};
    CHECK(efs_meta_apply_init(kv, 1) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0600, "t", &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "row");
    uint32_t sh = efs_kv_lane_shard(ino, 0);
    CHECK(efs_session_create(kv, uuid, 1) == EFS_OK && efs_session_register(kv, uuid, 1, sh) == EFS_OK &&
          efs_session_establish(kv, sh, uuid, 1) == EFS_OK, "session");
    for (uint32_t i = 0; i < n; i++) {
        struct efs_meta_pub p = {0};
        p.ino = ino;
        p.inode_gen = row.generation;
        p.new_size = 64;
        p.coding_profile_id = EFS_META_PROFILE_K2F1;
        p.fresh_object = p.durable_result = p.ticketed = 1;
        p.put_fragment_len = 32;
        p.put_member_mask = 15;
        memcpy(p.put_id.client_uuid, uuid, 16);
        p.put_id.session_epoch = 1;
        p.put_id.seq = i + 1;
        p.publication_id = p.put_id;
        p.candidate_gen = efs_meta_candidate_gen(uuid, 1, i + 1, 0, 0);
        for (unsigned f = 0; f < EFS_NUM_FRAGMENTS; f++) {
            p.ch.nodes[f] = f + 1;
            memset(p.ch.checksums[f], f + 1, EFS_SUM_SIZE);
        }
        CHECK(efs_put_ticket_from_pub(&p, &t[i]) == EFS_OK && efs_put_ticket_admit(kv, &t[i]) == EFS_OK, "admit");
    }
    CHECK(efs_session_begin_fence(kv, uuid) == EFS_OK && efs_session_fence_local(kv, sh, uuid, 2) == EFS_OK, "revoke");
    struct drain d = {0};
    d.st.shard = sh;
    memcpy(d.st.uuid, uuid, 16);
    d.st.epoch = 1;

    kv = reopen_small(kv);
    apply_refused(kv, drain_entry, &d);
    uint32_t left = 0, state;
    for (uint32_t i = 0; i < n; i++)
        left += efs_put_ticket_get(kv, &t[i], &state) == EFS_OK;
    printf("drain: tickets_left=%u (one application: %u)\n", left, n - EFS_PUT_TICKET_DRAIN_MAX);
    CHECK(left == n - EFS_PUT_TICKET_DRAIN_MAX, "one application drains DRAIN_MAX tickets");
    efs_kv_lsm_close(kv);
}

int main(int argc, char **argv)
{
    CHECK(argc == 2, "usage: test_k580_flush_error sweep|drain|merge|nothread|listalloc|nomemread");
    efs_test_path(dir, sizeof(dir), "efs-k580-XXXXXX");
    CHECK(efs_test_mkdtemp(dir), "tmpdir");
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC};
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(kv != NULL, "open");
    if (!strcmp(argv[1], "sweep"))
        sweep_case(kv);
    else if (!strcmp(argv[1], "merge"))
        merge_case(kv);
    else if (!strcmp(argv[1], "nothread"))
        nothread_case(kv);
    else if (!strcmp(argv[1], "listalloc"))
        listalloc_case(kv);
    else if (!strcmp(argv[1], "nomemread"))
        nomemread_case(kv);
    else
        drain_case(kv);
    printf("PASS k580 %s\n", argv[1]);
    return 0;
}
