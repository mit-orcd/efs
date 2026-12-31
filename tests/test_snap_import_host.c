/* K108 follow-up: the real raft_host.c snapshot-import path (host_snap_chunk,
 * host_snap_import_pass, snap_import_poll), driven by hand on one thread over
 * LSM stores. raft_host.c is compiled into this file like tests/decoders/apply.c.
 *
 *  1. a failed importer is discarded: a one-chunk image whose importer fails
 *     is not retried forever, the resend queues a fresh import and converges;
 *  2. the last import batch is durable when the chunk is acked, even under the
 *     pump's KV WAL hold (the ack saves the Raft snapshot record at once);
 *  3. an import cancelled while its open runs leaves import_block clear;
 *  4. the pass waits out a running apply (h->mu) before it exports;
 *  5. K468: a group this member leads keeps its leader and term across the
 *     final chunk, whose flush to disk outlasts an election timeout;
 *  6. K468: a job whose flush fails late, after a cancel and a new image at the same
 *     index, touches neither the new file nor its state. */
#include "../src/server/raft_host.c"
#include "efs/kv_lsm.h"
#include "test_tmpdir.h"

#include <assert.h>

#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, m); exit(1); } } while (0)

#define N_SRC 200u          /* image keys: inodes 1..200 */
#define N_HOST_LO 101u      /* host keys: inodes 101..300, other values */
#define N_HOST_HI 300u
#define VLEN 4096u          /* ~800 KB image: larger than the importer's 256 KiB window, under one 4 MiB chunk */
#define INCL 10u

/* test_cancel_in_open: cancel the import from inside its open, as a
 * newer InstallSnapshot would while the GC thread scans. */
static struct efs_raft_host *cancel_host;
static int import_open_calls;
int __real_efs_kv_import_open(struct efs_kv *, uint8_t, const char *, const char *,
                              struct efs_kv_import **);
int __wrap_efs_kv_import_open(struct efs_kv *kv, uint8_t group, const char *in,
                              const char *local, struct efs_kv_import **out)
{
    import_open_calls++;
    if (cancel_host) {
        snap_import_cancel(cancel_host, &cancel_host->g[0]);
        cancel_host = NULL;
    }
    return __real_efs_kv_import_open(kv, group, in, local, out);
}

/* The pass must take h->mu (the lock every raft apply runs under) after it
 * blocks applies and before it flushes and exports the local store. */
/* Read by the KV threads' lock wrapper while the test thread sets it: atomic. */
static _Atomic(struct efs_raft_host *) watch_host;
static _Atomic int watch_locks;
int __real_pthread_mutex_lock(pthread_mutex_t *);
int __wrap_pthread_mutex_lock(pthread_mutex_t *m)
{
    struct efs_raft_host *h = watch_host; /* one load: the test thread may clear it */
    if (h && m == &h->mu)
        watch_locks++;
    return __real_pthread_mutex_lock(m);
}
int __real_efs_kv_lsm_flush(struct efs_kv *);
int flush_fail_rc;      /* K119: the local export's flush fails (before any store write) */
int __wrap_efs_kv_lsm_flush(struct efs_kv *kv)
{
    if (flush_fail_rc)
        return flush_fail_rc;
    if (watch_host) /* reads only: the check itself is not a race */
        CHECK(watch_locks > 0, "the pass waits out a running apply (h->mu) before its export");
    return __real_efs_kv_lsm_flush(kv);
}

static void put_ino(struct efs_kv *kv, uint32_t i, uint8_t variant)
{
    uint8_t k[64], v[VLEN];
    uint32_t kl;

    CHECK(efs_kv_key_inode(1, i, k, &kl) == EFS_OK, "key");
    memset(v, (int)(i + variant), sizeof(v));
    CHECK(efs_kv_put(kv, k, kl, v, VLEN) == EFS_OK, "put");
}

/* D173: a row of this kind added to the next fixture's image (0: none). */
static uint8_t extra_kind;
/* ...inside this wrapper (an intent, guard or reduce key), when set. */
static int (*extra_wrap)(const uint8_t *, uint32_t, uint8_t *, uint32_t *);

struct fixture {
    char dir[EFS_TEST_PATH], img_path[EFS_TEST_PATH + 16];
    struct efs_raft_host *h;
    uint8_t *img;
    size_t img_len;
};

/* What else the leader's store holds, set by a caller of fixture_make (tests/test_snap_import_pump.c). */
static void (*fixture_extra)(struct efs_kv *src);

static void fixture_make(struct fixture *f)
{
    char sub[EFS_TEST_PATH + 16];
    struct efs_kv *src;
    struct efs_kv_lsm_view *view;
    struct efs_kv_lsm_cfg nosync = {.sync_mode = EFS_KV_LSM_NOSYNC};
    FILE *fp;

    memset(f, 0, sizeof(*f));
    efs_test_path(f->dir, sizeof(f->dir), "efs-snaphost-XXXXXX");
    CHECK(efs_test_mkdtemp(f->dir) != NULL, "tmpdir");
    /* the leader's store, exported as the snapshot image */
    snprintf(sub, sizeof(sub), "%s/src", f->dir);
    src = efs_kv_lsm_open(sub, &nosync);    /* only its export is used */
    CHECK(src != NULL, "open src");
    for (uint32_t i = 1; i <= N_SRC; i++)
        put_ino(src, i, 0);
    if (fixture_extra)
        fixture_extra(src);
    if (extra_kind) {
        uint8_t k[64];
        uint32_t kl;
        CHECK(efs_kv_key_inode(1, 7, k, &kl) == EFS_OK, "extra key");
        k[2] = extra_kind;
        if (extra_wrap) {
            uint8_t w[64];
            CHECK(extra_wrap(k, kl, w, &kl) == EFS_OK, "wrap");
            memcpy(k, w, kl);
        }
        CHECK(efs_kv_put(src, k, kl, (const uint8_t *)"x", 1) == EFS_OK, "extra row");
    }
    CHECK(efs_kv_lsm_flush(src) == EFS_OK, "flush src");
    CHECK(efs_kv_lsm_view_pin(src, &view) == EFS_OK, "pin");
    snprintf(f->img_path, sizeof(f->img_path), "%s/img.kvx", f->dir);
    CHECK(efs_kv_lsm_view_export(view, 0, f->img_path) == EFS_OK, "export");
    efs_kv_lsm_view_unpin(view);
    efs_kv_lsm_close(src);
    fp = fopen(f->img_path, "rb");
    CHECK(fp != NULL, "open img");
    fseek(fp, 0, SEEK_END);
    f->img_len = (size_t)ftell(fp);
    rewind(fp);
    f->img = malloc(f->img_len);
    CHECK(f->img && fread(f->img, 1, f->img_len, fp) == f->img_len, "read img");
    fclose(fp);
    /* the rejoining member */
    f->h = calloc(1, sizeof(*f->h));
    CHECK(f->h != NULL, "host");
    f->h->s = calloc(1, sizeof(*f->h->s)); /* zeroed: a normal member */
    CHECK(f->h->s != NULL, "server");
    snprintf(sub, sizeof(sub), "%s/host", f->dir);
    f->h->kv = efs_kv_lsm_open(sub, NULL);
    CHECK(f->h->kv != NULL, "open host kv");
    CHECK(efs_kv_lsm_sync_hold(f->h->kv) == EFS_OK, "seed hold");  /* one fsync, not 200 */
    for (uint32_t i = N_HOST_LO; i <= N_HOST_HI; i++)
        put_ino(f->h->kv, i, 1);
    CHECK(efs_kv_lsm_sync_release(f->h->kv) == EFS_OK, "seed release");
    snprintf(f->h->mdraft, sizeof(f->h->mdraft), "%s", f->dir);
    f->h->gc_running = 1;
    CHECK(pthread_mutex_init(&f->h->snap_mu, NULL) == 0 &&
          pthread_mutex_init(&f->h->mu, NULL) == 0, "mutex");
    for (int i = 0; i < HOST_NGROUPS; i++) {
        f->h->g[i].host = f->h;
        f->h->g[i].group = (uint8_t)i;
        f->h->g[i].part_fd = -1;
    }
}

static void fixture_free(struct fixture *f)
{
    for (int i = 0; i < HOST_NGROUPS; i++)
        if (f->h->g[i].part_fd >= 0)
            close(f->h->g[i].part_fd);
    free(f->img);
    efs_kv_lsm_close(f->h->kv);
    free(f->h->s);
    free(f->h);
}

/* The host holds exactly the image's keys, with the image's values. */
static int converged(struct fixture *f)
{
    uint8_t k[64], v[VLEN + 8], want[VLEN];
    uint32_t kl, vl;

    for (uint32_t i = 1; i <= N_HOST_HI; i++) {
        int rc;

        CHECK(efs_kv_key_inode(1, i, k, &kl) == EFS_OK, "key");
        vl = sizeof(v);
        rc = efs_kv_get(f->h->kv, k, kl, v, &vl);
        if (i > N_SRC) {
            if (rc != EFS_ERR_NOT_FOUND)
                return 0;
            continue;
        }
        memset(want, (int)i, sizeof(want));
        if (rc != EFS_OK || vl != VLEN || memcmp(v, want, VLEN) != 0)
            return 0;
    }
    return 1;
}

static int send_chunk(struct fixture *f)
{
    return host_snap_chunk(&f->h->g[0], INCL, 1, 0, f->img, (uint32_t)f->img_len, 1);
}

/* Leader retries until OK; the GC thread's pass runs between the retries. */
static int drive(struct fixture *f, int max)
{
    int rc = EFS_ERR_BUSY;

    for (int i = 0; i < max && rc == EFS_ERR_BUSY; i++) {
        rc = send_chunk(f);
        if (rc == EFS_ERR_BUSY)
            host_snap_import_pass(f->h);
    }
    return rc;
}

static void test_failed_importer_is_discarded(void)
{
    struct fixture f;
    struct host_group *g;
    int rc;

    fixture_make(&f);
    g = &f.h->g[0];
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "chunk queues the import");
    watch_host = f.h;
    host_snap_import_pass(f.h);
    watch_host = NULL;
    CHECK(g->import_state == SNAP_IMP_DONE && g->import_im, "importer is open");
    /* the image is cut after open, past the importer's window: the first
     * step fails, stickily */
    CHECK(truncate(g->import_path, (off_t)(f.img_len / 2)) == 0, "truncate");
    rc = send_chunk(&f);
    CHECK(rc != EFS_OK && rc != EFS_ERR_BUSY, "the step error reaches the leader");
    CHECK(g->import_state == SNAP_IMP_IDLE && !g->import_im,
          "the failed importer is discarded");
    CHECK(!__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE),
          "import_block is clear after the failure (import_dirty holds applies)");
    /* the leader's resend (offset 0, done = 1, whole image) starts afresh */
    CHECK(drive(&f, 8) == EFS_OK, "the resend converges");
    CHECK(converged(&f), "KV is exactly the image");
    fixture_free(&f);
}

static void test_last_batch_durable_under_hold(void)
{
    struct fixture f;
    uint64_t prefix = 0;
    int covered = 0;

    fixture_make(&f);
    CHECK(efs_kv_lsm_sync_hold(f.h->kv) == EFS_OK, "pump hold");
    CHECK(drive(&f, 8) == EFS_OK, "import acked");
    /* This is the instant snap_installed would save the Raft record. */
    CHECK(efs_kv_lsm_sync_detach(f.h->kv, &prefix) == EFS_OK && prefix, "detach");
    CHECK(efs_kv_lsm_sync_covered(f.h->kv, prefix, &covered) == EFS_OK && covered,
          "every import batch is fsynced before the ack");
    CHECK(converged(&f), "KV is exactly the image");
    fixture_free(&f);
}

static void test_cancel_during_open_clears_block(void)
{
    struct fixture f;
    struct host_group *g;

    fixture_make(&f);
    g = &f.h->g[0];
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    cancel_host = f.h;
    host_snap_import_pass(f.h);
    CHECK(!cancel_host, "the cancel ran inside open");
    CHECK(g->import_state == SNAP_IMP_IDLE && !g->import_im, "cancelled import dropped");
    CHECK(!__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE),
          "a cancelled run whose open succeeded leaves applies unblocked");
    CHECK(drive(&f, 8) == EFS_OK, "the next InstallSnapshot converges");
    CHECK(converged(&f), "KV is exactly the image");
    fixture_free(&f);
}

/* K468: group 1 as three real raft members over memory stores, member 0 being this
 * one. Its pump is this thread: it runs both group 1 and host_snap_chunk. A flush of
 * the image file made on the pump takes PART_FSYNC_TICKS of everyone else's time
 * (4.8 s of 5 ms ticks, as measured), in which member 0 neither sends nor hears. */
#define PART_FSYNC_TICKS 960
static struct efs_raft *peer[3];
static int on_pump, pump_stuck;

static int peer_send(void *net, const struct efs_raft_msg *m)
{
    (void)net;
    if (!(pump_stuck && (m->to == 0 || m->from == 0)))
        (void)efs_raft_recv(peer[m->to], m);
    return 0;
}
static int peer_apply(void *app, uint64_t index, uint64_t term, const uint8_t *cmd, uint32_t len)
{
    (void)app; (void)index; (void)term; (void)cmd; (void)len;
    return EFS_OK;
}
static struct efs_raft_host *flush_host;  /* off the pump, the flush holds neither lock the pump takes */
int __real_fsync(int);
static int is_part(int fd)
{
    char link[64], to[EFS_TEST_PATH + 64];
    ssize_t n;

    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    n = readlink(link, to, sizeof(to));
    return n > 5 && memcmp(to + n - 5, ".part", 5) == 0;
}
static int (*in_job_flush)(void);         /* runs inside the job's flush; nonzero: the flush fails */
int __wrap_fsync(int fd)
{
    if (in_job_flush && !on_pump && is_part(fd)) {
        int (*hook)(void) = in_job_flush;

        in_job_flush = NULL;
        if (hook()) {
            errno = EIO;
            return -1;
        }
    }
    if (flush_host && !on_pump && is_part(fd)) {
        pthread_mutex_t *mu[2] = {&flush_host->mu, &flush_host->snap_mu};

        for (int i = 0; i < 2; i++) {
            CHECK(pthread_mutex_trylock(mu[i]) == 0, "the image is flushed holding no lock the pump takes");
            pthread_mutex_unlock(mu[i]);
        }
    }
    if (on_pump && is_part(fd)) {
        on_pump = 0;
        pump_stuck = 1;
        for (int t = 0; t < PART_FSYNC_TICKS; t++) {
            (void)efs_raft_tick(peer[1]);
            (void)efs_raft_tick(peer[2]);
        }
        pump_stuck = 0;
    }
    return __real_fsync(fd);
}

__attribute__((unused)) static void test_led_group_keeps_its_leader(void)
{
    struct efs_raft_store *st[3];
    struct efs_raft_cfg cfg = {.n = 3, .send = peer_send, .apply = peer_apply, .heartbeat_ticks = 20};
    struct fixture f;
    uint64_t term;
    int rc;

    for (int i = 0; i < 3; i++) {
        CHECK((st[i] = efs_raft_mem_create()) != NULL, "store");
        cfg.id = i;
        cfg.group = 1;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(HOST_ELECT_BASE * (i + 1)); /* member 0 campaigns first */
        CHECK((peer[i] = efs_raft_new(&cfg)) != NULL, "raft");
    }
    for (int t = 0; t < 10 * HOST_ELECT_BASE && efs_raft_role(peer[0]) != EFS_RAFT_LEADER; t++)
        for (int i = 0; i < 3; i++)
            (void)efs_raft_tick(peer[i]);
    CHECK(efs_raft_role(peer[0]) == EFS_RAFT_LEADER, "this member leads group 1");
    term = efs_raft_term(peer[0]);

    fixture_make(&f);
    flush_host = f.h;
    on_pump = 1;
    rc = send_chunk(&f);            /* the final chunk, on the pump */
    on_pump = 0;
    CHECK(rc == EFS_ERR_BUSY, "the final chunk queues the import");
    host_snap_import_pass(f.h);     /* the import thread: the pump keeps running */
    for (int t = 0; t < 2 * HOST_ELECT_BASE; t++)
        for (int i = 0; i < 3; i++)
            (void)efs_raft_tick(peer[i]);
    CHECK(efs_raft_role(peer[0]) == EFS_RAFT_LEADER && efs_raft_term(peer[0]) == term,
          "the group this member leads keeps its leader across the final chunk");
    CHECK(drive(&f, 8) == EFS_OK && converged(&f), "the import converges");
    flush_host = NULL;
    fixture_free(&f);
    for (int i = 0; i < 3; i++) {
        efs_raft_free(peer[i]);
        efs_raft_mem_free(st[i]);
    }
}

/* K468: the ways a job can be cancelled or fail between QUEUED and the end of its flush. */
static struct fixture *late;

static ino_t image_ino(struct host_group *g)
{
    struct stat st;

    CHECK(stat(g->import_path, &st) == 0, "the image is there");
    return st.st_ino;
}

/* a cancel, then a new image at the same index, while the old job flushes */
static int new_image_during_flush(void)
{
    struct host_group *g = &late->h->g[0];
    struct stat before, after;
    ino_t old;

    CHECK(stat(g->import_path, &before) == 0, "the image is there");
    /* a leader's next image, or a newer leader's after a step-down: refused before it opens anything */
    CHECK(host_snap_chunk(g, INCL + 1, 1, 0, late->img, 100, 0) == EFS_ERR_AGAIN, "refused while the job runs");
    CHECK(host_snap_chunk(g, INCL, 2, 0, late->img, 100, 0) == EFS_ERR_AGAIN, "a newer leader's is too");
    CHECK(stat(g->import_path, &after) == 0 && after.st_ino == before.st_ino && after.st_size == before.st_size,
          "the image being imported is untouched");
    old = before.st_ino;
    /* only a direct caller can cancel a running job; the old job still holds its file */
    snap_import_cancel(late->h, g);
    CHECK(send_chunk(late) == EFS_ERR_BUSY, "the same index is queued again");
    CHECK(image_ino(g) != old, "the new image is another file");
    return 1;                       /* and the old job's flush fails, late */
}

__attribute__((unused)) static void test_late_flush_failure_spares_the_new_image(void)
{
    struct fixture f;
    struct host_group *g;
    ino_t ino;

    fixture_make(&f);
    g = &f.h->g[0];
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    late = &f;
    in_job_flush = new_image_during_flush;
    host_snap_import_pass(f.h);     /* the old job */
    CHECK(!in_job_flush, "the job flushes the image");
    CHECK(g->import_state == SNAP_IMP_QUEUED && g->import_fd1, "the old job's failure is not the new image's");
    ino = image_ino(g);
    host_snap_import_pass(f.h);
    CHECK(g->import_state == SNAP_IMP_DONE && image_ino(g) == ino, "the new image keeps its file and opens");
    CHECK(drive(&f, 8) == EFS_OK && converged(&f), "the new image converges");
    fixture_free(&f);
}

static int cancel_during_flush(void)
{
    snap_import_cancel(late->h, &late->h->g[0]);
    return 0;
}

/* a cancel while QUEUED, and one during a flush that then succeeds */
__attribute__((unused)) static void test_cancelled_job_writes_nothing(void)
{
    for (int during = 0; during < 2; during++) {
        struct fixture f;
        struct host_group *g;
        char path[EFS_MAX_PATH];
        int fd, opens;

        fixture_make(&f);
        g = &f.h->g[0];
        CHECK(send_chunk(&f) == EFS_ERR_BUSY && g->import_fd1, "queued with the descriptor");
        fd = g->import_fd1 - 1;
        snprintf(path, sizeof(path), "%s", g->import_path);
        opens = import_open_calls;
        if (during) {
            late = &f;
            in_job_flush = cancel_during_flush;
        } else {
            snap_import_cancel(f.h, g);
        }
        host_snap_import_pass(f.h);
        CHECK(!in_job_flush, "the hook ran");
        CHECK(fcntl(fd, F_GETFD) == -1 && errno == EBADF, "the descriptor is closed");
        CHECK(access(path, F_OK) == -1, "the name is gone");
        CHECK(g->import_state == SNAP_IMP_IDLE && !g->import_failed &&
              !__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE), "nothing is reported, applies run");
        CHECK(import_open_calls == opens && !converged(&f), "nothing is read or written");
        fixture_free(&f);
    }
}

static int flush_fails(void) { return 1; }

/* a current job's flush fails: FAIL with EIO before the store is touched; a later image starts at offset 0 */
__attribute__((unused)) static void test_current_flush_failure_is_eio(void)
{
    for (int next = 0; next < 2; next++) {
        struct fixture f;
        struct host_group *g;
        int opens;

        fixture_make(&f);
        g = &f.h->g[0];
        CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
        opens = import_open_calls;
        in_job_flush = flush_fails;
        host_snap_import_pass(f.h);
        CHECK(g->import_state == SNAP_IMP_FAIL && g->import_rc == EFS_ERR_IO, "FAIL with EIO");
        CHECK(import_open_calls == opens && !converged(&f) && !g->import_dirty, "the store is untouched");
        if (!next) {
            CHECK(send_chunk(&f) == EFS_ERR_IO, "the leader's retry gets the error");
            pthread_mutex_lock(&f.h->mu);
            CHECK(snap_import_failed(f.h, g), "the pump reports it");
            pthread_mutex_unlock(&f.h->mu);
            CHECK(g->import_state == SNAP_IMP_IDLE && access(g->import_path, F_OK) == -1, "cleared");
            CHECK(send_chunk(&f) == EFS_ERR_BUSY, "sent again from offset 0");
        } else {                    /* the next image arrives before the pump looks */
            CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, (uint32_t)f.img_len, 1) == EFS_ERR_BUSY, "queued");
        }
        for (int i = 0; i < 8 && g->import_state != SNAP_IMP_IDLE; i++) {
            host_snap_import_pass(f.h);
            (void)host_snap_chunk(g, g->import_incl, 1, 0, f.img, (uint32_t)f.img_len, 1);
        }
        CHECK(converged(&f), "the next image converges");
        fixture_free(&f);
    }
}

/* stop: the import thread has left, so a queued image keeps its descriptor until the host closes it */
__attribute__((unused)) static void test_stop_closes_a_queued_image(void)
{
    struct fixture f;
    struct host_group *g;
    int fd;

    fixture_make(&f);
    g = &f.h->g[0];
    CHECK(send_chunk(&f) == EFS_ERR_BUSY && g->import_fd1, "queued");
    fd = g->import_fd1 - 1;
    f.h->gc_running = 0;
    host_snap_import_pass(f.h);
    CHECK(g->import_state == SNAP_IMP_QUEUED && fcntl(fd, F_GETFD) != -1, "not taken while stopping");
    snap_import_close_fd(g);        /* server_raft_host_stop's call */
    CHECK(fcntl(fd, F_GETFD) == -1 && errno == EBADF && !g->import_fd1, "closed");
    fixture_free(&f);
}

int main(void)
{
    test_failed_importer_is_discarded();
    test_last_batch_durable_under_hold();
    test_cancel_during_open_clears_block();
#ifndef main /* the pump test includes this file and wraps the raft calls a real group needs */
    test_led_group_keeps_its_leader();
    test_late_flush_failure_spares_the_new_image();
    test_cancelled_job_writes_nothing();
    test_current_flush_failure_is_eio();
    test_stop_closes_a_queued_image();
#endif
    printf("PASS snapshot import host path: failed importer discarded, last batch durable, cancel clears the block\n");
    return 0;
}
