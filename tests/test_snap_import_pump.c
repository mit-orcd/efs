/* K113: a member importing snapshot X keeps that import when the leader moves
 * on to a newer snapshot Y, and the pump (not the leader's retries) steps the
 * import and installs it in the Raft core. Reuses the fixture of
 * tests/test_snap_import_host.c (raft_host.c is compiled into it); that
 * file's own checks run first, unchanged. */
#define main snap_import_host_main
#include "test_snap_import_host.c"
#include <sys/eventfd.h>
#undef main

/* K113: the pump installs a finished import in the Raft core. */
static int imported_calls;
static uint64_t imported_incl, imported_term;
static int imported_rc = EFS_OK;
/* K119: what the store held when the first sync, the first step and the
 * install ran (obs_h set: observe group 0 of that host). */
static struct efs_raft_host *obs_h;
static int mark_at_sync1, mark_at_step1, mark_at_imported;
static int mark_present_h(struct efs_raft_host *h, int gi);
static uint64_t stub_applied;
#define fixture_make(f) (stub_applied = 0, fixture_make(f)) /* a fresh member has applied nothing */
int __wrap_efs_raft_snap_imported(struct efs_raft *r, uint64_t incl, uint64_t term)
{
    (void)r;
    if (obs_h)
        mark_at_imported = mark_present_h(obs_h, 0);
    imported_calls++;
    imported_incl = incl;
    imported_term = term;
    if (imported_rc == EFS_OK && stub_applied < incl)
        stub_applied = incl; /* the core's install moves applied to the image */
    return imported_rc;
}

/* K119: the n-th efs_kv_lsm_sync_now since sync_calls was zeroed fails (the
 * mark's sync is call 1, the final sync of a one-step import is call 2). */
static int sync_calls, sync_fail_at;
static const struct efs_kv_ops *lsm_ops_real;  /* set while a test swaps the vtable */
int __real_efs_kv_lsm_sync_now(struct efs_kv *);
int __wrap_efs_kv_lsm_sync_now(struct efs_kv *kv)
{
    sync_calls++;
    if (lsm_ops_real && kv->ops != lsm_ops_real) {
        /* A test swapped the vtable to fail one call: efs_kv_lsm_sync_now
         * would return OK without touching the WAL. Run the real sync under
         * the real vtable, so "synced" means the WAL was synced. */
        const struct efs_kv_ops *cur = kv->ops;
        int rc;

        if (obs_h && sync_calls == 1)
            mark_at_sync1 = mark_present_h(obs_h, 0);
        kv->ops = lsm_ops_real;
        rc = sync_fail_at && sync_calls == sync_fail_at ? EFS_ERR_IO : __real_efs_kv_lsm_sync_now(kv);
        kv->ops = cur;
        return rc;
    }
    if (obs_h && sync_calls == 1)
        mark_at_sync1 = mark_present_h(obs_h, 0);
    if (sync_fail_at && sync_calls == sync_fail_at)
        return EFS_ERR_IO;
    return __real_efs_kv_lsm_sync_now(kv);
}
static int mark_present_h(struct efs_raft_host *h, int gi)
{
    uint8_t key[7], v[4];
    uint32_t vl = sizeof(v);

    efs_import_mark_key((uint8_t)gi, key);
    return efs_kv_get(h->kv, key, sizeof(key), v, &vl) == EFS_OK;
}
static int mark_present(struct fixture *f, int gi)
{
    return mark_present_h(f->h, gi);
}

/* K113 round 3: the Raft core's position and role, and the core's record of
 * the dropped image. */
static uint64_t stub_snap_index;
static int stub_role = EFS_RAFT_FOLLOWER;
static int drop_calls;
static int stub_resync_pending;
int __wrap_efs_raft_resync_pending(const struct efs_raft *r)
{
    (void)r;
    return stub_resync_pending;
}
static uint64_t drop_incl, drop_term;
uint64_t __wrap_efs_raft_applied(const struct efs_raft *r)
{
    (void)r;
    return stub_applied;
}
uint64_t __wrap_efs_raft_snap_index(const struct efs_raft *r)
{
    (void)r;
    return stub_snap_index;
}
uint32_t __wrap_efs_raft_voters(const struct efs_raft *r)
{
    (void)r;
    return 7;
}
int __wrap_efs_raft_role(const struct efs_raft *r)
{
    (void)r;
    return stub_role;
}
void __wrap_efs_raft_snap_import_drop(struct efs_raft *r, uint64_t incl, uint64_t term)
{
    (void)r;
    drop_calls++;
    drop_incl = incl;
    drop_term = term;
}

/* K127: host_publish_view reads the core's getters; the fake core answers
 * zeros, which is enough to publish "this replica exists". */
uint64_t __wrap_efs_raft_term(const struct efs_raft *r) { (void)r; return 0; }
int __wrap_efs_raft_apply_failed(const struct efs_raft *r) { (void)r; return 0; } /* K545: r is a stand-in here */
uint64_t __wrap_efs_raft_commit(const struct efs_raft *r) { (void)r; return 0; }
static int leader_peer = -1;
int __wrap_efs_raft_leader(const struct efs_raft *r) { (void)r; return leader_peer; }
uint64_t __wrap_efs_raft_read_round(const struct efs_raft *r) { (void)r; return 0; }
int __wrap_efs_raft_read_pending(const struct efs_raft *r) { (void)r; return 0; }
uint64_t __wrap_efs_raft_read_index(const struct efs_raft *r) { (void)r; return 0; }
uint64_t __wrap_efs_raft_read_context(const struct efs_raft *r) { (void)r; return 0; }
int __wrap_efs_raft_read_quorum(const struct efs_raft *r) { (void)r; return 0; }
int __wrap_efs_raft_read_proven(const struct efs_raft *r, uint64_t *round, uint64_t *index)
{
    (void)r; (void)round; (void)index;
    return 0;
}

/* Run the GC pass with stderr captured into line (the telemetry log). */
static void run_captured(struct efs_raft_host *h, void (*fn)(struct efs_raft_host *),
                         char *line, size_t cap)
{
    char path[EFS_TEST_PATH];
    int fd, saved;
    ssize_t n;

    efs_test_path(path, sizeof(path), "snap-pass-log-XXXXXX");
    fd = efs_test_mkstemp(path);
    CHECK(fd >= 0, "log file");
    fflush(stderr);
    saved = dup(2);
    dup2(fd, 2);
    fn(h);
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    n = pread(fd, line, cap - 1, 0);
    close(fd);
    if (!getenv("EFS_TEST_KEEP_WORK")) unlink(path);
    line[n < 0 ? 0 : n] = 0;
}

static void pass_captured(struct efs_raft_host *h, char *line, size_t cap)
{
    run_captured(h, host_snap_import_pass, line, cap);
}
static void pump_captured(struct efs_raft_host *h, char *line, size_t cap)
{
    run_captured(h, host_snap_import_pump, line, cap);
}

/* The KV refuses the batch (L0 stall): one step per pump call, and the pump
 * goes back to its normal wait instead of polling with timeout 0. */
static int step_busy_left, step_progress_left, step_calls, step_hard_error;
static int resync_calls;
static int wal_dead; /* every fdatasync fails: the KV WAL latches its failure */
static int wal_dies_in_step; /* set wal_dead at the next import step: after the mark, before the final sync */
int __real_fdatasync(int);
int __wrap_fdatasync(int fd)
{
    if (wal_dead) {
        errno = EIO;
        return -1;
    }
    return __real_fdatasync(fd);
}
int __wrap_efs_raft_request_resync(struct efs_raft *r)
{
    (void)r;
    resync_calls++;
    return EFS_OK;
}
int __real_efs_kv_import_step(struct efs_kv_import *, int *);
int __wrap_efs_kv_import_step(struct efs_kv_import *im, int *done)
{
    step_calls++;
    if (wal_dies_in_step) {
        wal_dies_in_step = 0;
        wal_dead = 1;
    }
    if (obs_h && step_calls == 1)
        mark_at_step1 = mark_present_h(obs_h, 0);
    if (step_hard_error) {
        step_hard_error = 0;
        *done = 0;
        return EFS_ERR_IO;
    }
    if (step_busy_left > 0) {
        step_busy_left--;
        *done = 0;
        return EFS_ERR_BUSY;
    }
    if (step_progress_left > 0) {   /* an accepted batch that is not the last */
        step_progress_left--;
        *done = 0;
        return EFS_OK;
    }
    return __real_efs_kv_import_step(im, done);
}

/* 1 if the pump was kicked since the last call (drains the eventfd). */
static int kicked(struct efs_raft_host *h)
{
    uint64_t v;

    return read(h->pump_efd, &v, sizeof(v)) == (ssize_t)sizeof(v);
}

static void test_kv_busy_does_not_spin_the_pump(void)
{
    struct fixture f;
    struct host_group *g;
    int i;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f.h);
    CHECK(g->import_state == SNAP_IMP_DONE, "importer is open");
    f.h->pump_efd = eventfd(0, EFD_NONBLOCK);
    CHECK(f.h->pump_efd >= 0, "eventfd");
    step_busy_left = 5;
    step_progress_left = 1;
    step_calls = 0;
    imported_calls = 0;
    for (i = 1; i <= 5; i++) {
        host_snap_import_pump(f.h);
        CHECK(step_calls == i, "one step per pump call");
        CHECK(kicked(f.h) == 0, "the KV refused the batch: the pump keeps its normal wait");
    }
    CHECK(!imported_calls && g->import_state == SNAP_IMP_DONE, "nothing installed while refused");
    host_snap_import_pump(f.h);
    CHECK(kicked(f.h) == 1, "an accepted step that is not the last: the next cycle runs at once");
    for (i = 0; i < 64 && !imported_calls; i++)
        host_snap_import_pump(f.h);
    CHECK(imported_calls == 1 && converged(&f), "the import finishes once the KV accepts");
    close(f.h->pump_efd);
    fixture_free(&f);
}

static void test_newer_chunk_keeps_import_and_pump_installs(void)
{
    struct fixture f;
    struct host_group *g;
    struct efs_kv_import *im;
    uint32_t steps0;
    int i;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;           /* only passed to the wrapped install */
    f.h->pump_efd = -1;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "chunk of X queues the import");
    host_snap_import_pass(f.h);
    CHECK(g->import_state == SNAP_IMP_DONE && g->import_im, "X's importer is open");
    im = g->import_im;
    /* the leader moved on: chunk 0 of a newer image Y, one-chunk and multi-chunk */
    CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, (uint32_t)f.img_len, 1) == EFS_ERR_AGAIN,
          "closing chunk of Y at offset 0 is refused");
    CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, 16, 0) == EFS_ERR_AGAIN,
          "first chunk of Y is refused");
    CHECK(g->import_state == SNAP_IMP_DONE && g->import_im == im &&
          g->import_incl == INCL && access(g->import_path, F_OK) == 0,
          "X's import and its .part are untouched");
    CHECK(__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE), "applies stay blocked");
    /* no leader retry of X: only the pump runs */
    steps0 = g->import_steps;
    for (i = 0; i < 64 && !imported_calls; i++)
        host_snap_import_pump(f.h);
    CHECK(g->import_steps > steps0, "the pump advances the import without a retry");
    CHECK(imported_calls == 1 && imported_incl == INCL && imported_term == 1,
          "X is installed in the Raft core by the pump");
    CHECK(g->import_state == SNAP_IMP_IDLE && !g->import_im &&
          !__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE), "import finished, applies unblocked");
    CHECK(converged(&f), "KV is exactly X's image");
    CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, 16, 0) == EFS_OK,
          "Y is accepted once X is installed");
    fixture_free(&f);
}

/* A hard step error: the importer is dropped, the pump logs the failure and
 * asks for a resync, does not kick itself, and a chunk at offset 0 starts a
 * fresh import instead of being refused for good. */
static void test_hard_error_requests_resync(void)
{
    struct fixture f;
    struct host_group *g;
    char path[EFS_TEST_PATH];
    char line[512] = "";
    int fd, saved, i;
    ssize_t n;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = eventfd(0, EFD_NONBLOCK);
    CHECK(f.h->pump_efd >= 0, "eventfd");
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f.h);
    CHECK(g->import_state == SNAP_IMP_DONE, "importer is open");
    efs_test_path(path, sizeof(path), "snap-pump-log-XXXXXX");
    fd = efs_test_mkstemp(path);
    CHECK(fd >= 0, "log file");
    fflush(stderr);
    saved = dup(2);
    dup2(fd, 2);
    step_hard_error = 1;
    imported_calls = 0;
    resync_calls = 0;
    host_snap_import_pump(f.h);
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    n = pread(fd, line, sizeof(line) - 1, 0);
    close(fd);
    if (!getenv("EFS_TEST_KEEP_WORK")) unlink(path);
    if (n < 0) n = 0;
    line[n] = 0;
    CHECK(strstr(line, "raft-snap: import failed group=0 incl=") != NULL &&
          strstr(line, "rc=-1") != NULL, "the failure is logged");
    CHECK(strstr(line, ": store changed, waiting for an image\n") != NULL, "the dirty log text");
    CHECK(mark_present(&f, 0), "the durable mark stays");
    CHECK(resync_calls == 1, "a resync is requested");
    CHECK(!imported_calls, "nothing is installed");
    CHECK(kicked(f.h) == 0, "no kick after a hard error");
    CHECK(g->import_state == SNAP_IMP_IDLE && !g->import_im &&
          !__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE),
          "the failed importer is dropped");
    /* K119: batches may be in the store: applies and elections stay off. */
    CHECK(g->import_dirty && host_apply(g, 1, 1, NULL, 0) == EFS_ERR_BUSY,
          "applies stay blocked on a store that may be partly at the image");
    CHECK(snap_import_pending(f.h, g), "the election veto stays on");
    for (i = 0; i < 4; i++)
        host_snap_import_pump(f.h);
    CHECK(resync_calls == 1, "the pump does not ask again");
    CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, 16, 0) == EFS_OK,
          "a chunk at offset 0 is accepted afterwards");
    CHECK(access(g->import_path, F_OK) != 0, "the failed image file is unlinked");
    CHECK(g->import_dirty, "a started import does not clear the dirty store");
    /* the new image completes: dirty is cleared, the store is the image */
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "the full image is queued");
    host_snap_import_pass(f.h);
    for (i = 0; i < 64 && !imported_calls; i++)
        host_snap_import_pump(f.h);
    CHECK(imported_calls == 1 && !g->import_dirty && !snap_import_pending(f.h, g) &&
          !__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE),
          "a completed import repairs the store and lifts the block and the veto");
    close(f.h->pump_efd);
    fixture_free(&f);
}

/* K119: the pass fails before any store write (the local export). One pump
 * cycle clears FAIL, applies and elections resume, no resync is requested;
 * the pump does not spin; a new image is accepted and completes. */
static void test_pre_write_failure_clears(void)
{
    struct fixture f;
    struct host_group *g;
    char line[1024], path[EFS_MAX_PATH];
    int i;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = eventfd(0, EFD_NONBLOCK);
    CHECK(f.h->pump_efd >= 0, "eventfd");
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    snprintf(path, sizeof(path), "%s", g->import_path);
    flush_fail_rc = EFS_ERR_IO;
    host_snap_import_pass(f.h);
    flush_fail_rc = 0;
    CHECK(g->import_state == SNAP_IMP_FAIL && snap_import_pending(f.h, g) &&
          __atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE), "the pass failed: FAIL, applies blocked");
    CHECK(!converged(&f), "the store is untouched");
    resync_calls = 0;
    pump_captured(f.h, line, sizeof(line));
    CHECK(g->import_state == SNAP_IMP_IDLE && !__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE) &&
          !g->import_dirty, "one pump cycle: IDLE, applies unblocked");
    CHECK(access(path, F_OK) != 0, "the image file is gone");
    CHECK(strstr(line, "raft-snap: import failed group=0 incl=10 rc=-1: cleared\n") != NULL,
          "the failure is logged");
    CHECK(resync_calls == 0, "no resync: the store is untouched, the member is an ordinary follower");
    CHECK(host_apply(g, 1, 1, NULL, 0) == EFS_OK, "an ordinary apply is accepted after the clear");
    CHECK(!snap_import_pending(f.h, g), "the election veto input is off");
    /* no leader chunk: nothing more happens, no spin */
    for (i = 0; i < 8; i++)
        host_snap_import_pump(f.h);
    CHECK(resync_calls == 0 && kicked(f.h) == 0 && g->import_state == SNAP_IMP_IDLE,
          "later pump cycles do nothing: no resync, no kick");
    /* a new image is accepted and completes */
    imported_calls = 0;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "a chunk at offset 0 of a new image is accepted");
    host_snap_import_pass(f.h);
    for (i = 0; i < 64 && !imported_calls; i++)
        host_snap_import_pump(f.h);
    CHECK(imported_calls == 1 && converged(&f), "the new image completes");
    close(f.h->pump_efd);
    fixture_free(&f);
}

/* Drive the pump until one import is installed or max cycles. */
static void pump_until_installed(struct fixture *f, int max)
{
    for (int i = 0; i < max && !imported_calls; i++)
        host_snap_import_pump(f->h);
}

/* K119 (a): the final sync fails after the last batch: dirty, resync. */
static void test_final_sync_failure_is_dirty(void)
{
    struct fixture f;
    struct host_group *g;
    char line[1024];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f.h);
    imported_calls = 0;
    resync_calls = 0;
    sync_calls = 0;
    sync_fail_at = 2;               /* 1 = the mark, 2 = the final sync */
    pump_captured(f.h, line, sizeof(line));
    sync_fail_at = 0;
    CHECK(sync_calls >= 2, "the final sync ran");
    CHECK(g->import_dirty && mark_present(&f, 0), "the store may hold the image: dirty, mark kept");
    CHECK(host_apply(g, 1, 1, NULL, 0) == EFS_ERR_BUSY, "applies refused");
    CHECK(snap_import_pending(f.h, g), "veto on");
    CHECK(resync_calls == 1 && !imported_calls, "one resync, nothing installed");
    CHECK(strstr(line, "rc=-1: store changed, waiting for an image") != NULL, "dirty log text");
    fixture_free(&f);
}

/* K119 (b): a step error met by the leader's retry of the closing chunk is
 * reported by the pump's import_failed branch (log and one resync). */
static void test_retry_step_error_is_reported_by_pump(void)
{
    struct fixture f;
    struct host_group *g;
    char line[1024];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f.h);
    step_hard_error = 1;
    resync_calls = 0;
    CHECK(send_chunk(&f) == EFS_ERR_IO, "the retry meets the step error");
    CHECK(g->import_failed && g->import_dirty && resync_calls == 0, "recorded, not yet reported");
    pump_captured(f.h, line, sizeof(line));
    CHECK(!g->import_failed && resync_calls == 1, "the pump reports it once and asks for an image");
    CHECK(strstr(line, "store changed, waiting for an image") != NULL, "dirty log text");
    host_snap_import_pump(f.h);
    CHECK(resync_calls == 1, "not again");
    CHECK(host_apply(g, 1, 1, NULL, 0) == EFS_ERR_BUSY, "applies refused");
    fixture_free(&f);
}

static int host_mark_set_for_test(struct fixture *f) { return snap_import_mark_set(f->h, &f->h->g[0]); }

/* A failed KV WAL can take no image, and a resync-pending member rejects every entry: none is asked for. The WAL
 * fails inside the step that reports the failure, so the pump has not marked the group halted yet. */
static void test_wal_failure_asks_no_image(int at_settle)
{
    struct fixture f;
    struct host_group *g;
    char line[1024];
    int covered;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    if (at_settle != 2) {
        CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
        host_snap_import_pass(f.h);
    }
    resync_calls = 0;
    if (at_settle == 2) { /* installed, then a late cursor cannot be lowered */
        uint8_t key[7], v[16];

        CHECK(drive(&f, 8) == EFS_OK, "the retry path completes the import");
        host_kv_cursor(0, INCL + 5, key, v);
        CHECK(efs_kv_put(f.h->kv, key, sizeof(key), v, sizeof(v)) == EFS_OK, "late cursor");
        stub_snap_index = stub_applied = INCL;
        resync_calls = 0;
        wal_dead = 1;
        pump_captured(f.h, line, sizeof(line));
        stub_snap_index = stub_applied = 0;
    } else if (at_settle) { /* installed, then the mark cannot be removed */
        imported_calls = 0;
        pump_until_installed(&f, 64);
        __atomic_store_n(&g->import_dirty, 1, __ATOMIC_RELEASE);
        g->import_settle = 1;
        g->import_settle_incl = imported_incl;
        CHECK(host_mark_set_for_test(&f) == EFS_OK, "a mark to clear");
        wal_dead = 1;
        stub_snap_index = stub_applied = INCL; /* installed, and no cursor to lower */
        pump_captured(f.h, line, sizeof(line));
        stub_snap_index = stub_applied = 0;
    } else { /* the import's final sync meets the failed WAL */
        wal_dies_in_step = 1;
        pump_captured(f.h, line, sizeof(line));
    }
    CHECK(efs_kv_lsm_sync_covered(f.h->kv, 0, &covered) == EFS_ERR_IO, "the KV WAL has failed");
    CHECK(g->import_dirty, "the store stays dirty: not served");
    CHECK(g->halt_txn == 0, "not yet marked halted");
    CHECK(resync_calls == 0, "no image is asked for");
    CHECK(!strstr(line, "waiting for an image"), "the line does not say one is awaited");
    CHECK(strstr(line, EFS_HALT_REBUILD_WHY), "the line names the way back: a WAL EIO marks the store bad, status 3");
    CHECK(!strstr(line, "restart"), "one instruction");
    wal_dead = 0;
    fixture_free(&f);
}

/* Status 1, an unreadable block: the rebuild is the one instruction. */
static void test_damaged_store_names_the_rebuild(void)
{
    struct fixture f;
    struct host_group *g;
    char line[1024];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f.h);
    g->halt_txn = EFS_ERR_STORE;
    step_hard_error = 1;
    pump_captured(f.h, line, sizeof(line));
    CHECK(strstr(line, "efsd --rebuild-kv STORAGE"), "status 1 names the rebuild");
    CHECK(!strstr(line, "then restart efsd"), "and not the restart");
    CHECK(strstr(line, "store changed, this group is halted, no image is asked for\n") && !strstr(line, "waiting for an image"),
          "the import line promises no image");
    fixture_free(&f);
}

/* K119 (d): the core refuses the install although the store is at the image. */
static void test_failed_install_stays_dirty(void)
{
    struct fixture f;
    struct host_group *g;
    char line[1024];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f.h);
    imported_calls = 0;
    resync_calls = 0;
    imported_rc = EFS_ERR_INVAL;
    pump_captured(f.h, line, sizeof(line));
    imported_rc = EFS_OK;
    CHECK(imported_calls == 1 && converged(&f), "the store is at the image");
    CHECK(g->import_dirty && mark_present(&f, 0), "dirty, mark kept");
    CHECK(host_apply(g, 1, 1, NULL, 0) == EFS_ERR_BUSY && snap_import_pending(f.h, g),
          "applies refused, veto on");
    CHECK(resync_calls == 1, "one resync");
    CHECK(strstr(line, "not installed: store changed, waiting for an image") != NULL, "log text");
    fixture_free(&f);
}

static int bad_get(void *ctx, const uint8_t *key, uint32_t klen, uint8_t *val, uint32_t *vlen)
{
    (void)ctx;(void)key;(void)klen;(void)val;(void)vlen;
    return EFS_ERR_IO;
}
static int bad_put(void *ctx, const uint8_t *key, uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    (void)ctx;(void)key;(void)klen;(void)val;(void)vlen;
    return EFS_ERR_IO;
}

/* K119 (e): the durable mark. */
static void test_durable_mark(void)
{
    struct fixture f;
    struct host_group *g;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = eventfd(0, EFD_NONBLOCK);
    CHECK(f.h->pump_efd >= 0, "eventfd");
    /* a failed mark write leaves the import unstarted and the store untouched */
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f.h);
    sync_calls = 0;
    sync_fail_at = 1;
    resync_calls = 0;
    step_calls = 0;
    host_snap_import_pump(f.h);
    sync_fail_at = 0;
    CHECK(step_calls == 0 && !converged(&f) && !mark_present(&f, 0) && !g->import_dirty,
          "mark write failed: no step, store untouched, no mark");
    CHECK(g->import_state == SNAP_IMP_IDLE && !g->import_failed, "import dropped, failure reported");
    host_snap_import_pump(f.h);
    CHECK(resync_calls == 0 && host_apply(g, 1, 1, NULL, 0) == EFS_OK,
          "cleared: no resync, applies accepted");
    /* the mark is present after the first step, absent after the install */
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued again");
    host_snap_import_pass(f.h);
    step_progress_left = 2;      /* three batches */
    imported_calls = 0;
    sync_calls = 0;
    step_calls = 0;
    obs_h = f.h;
    mark_at_sync1 = mark_at_step1 = mark_at_imported = -1;
    host_snap_import_pump(f.h);
    CHECK(mark_present(&f, 0) && g->import_dirty && !imported_calls, "mark present after the first step");
    CHECK(mark_at_step1 == 1, "the mark is in the store when the first batch is written");
    pump_until_installed(&f, 64);
    obs_h = NULL;
    CHECK(step_calls >= 3, "the import took several batches");
    CHECK(sync_calls == 2, "one sync for the mark and one final sync: the mark is synced once per import");
    CHECK(mark_at_sync1 == 1, "the first sync runs after the mark's put (put, then sync)");
    CHECK(mark_at_imported == 1, "the mark is still present when the core installs");
    CHECK(imported_calls == 1 && converged(&f) && !mark_present(&f, 0) && !g->import_dirty &&
          !snap_import_pending(f.h, g), "mark and flag gone after the install");
    /* an unreadable mark counts as present (fail closed) */
    {
        struct efs_kv_ops bad = *f.h->kv->ops;
        const struct efs_kv_ops *good = f.h->kv->ops;

        bad.get = bad_get;
        f.h->kv->ops = &bad;
        resync_calls = 0;
        CHECK(snap_import_mark_load(f.h, g) == EFS_OK && g->import_dirty && resync_calls == 1,
              "unreadable mark: dirty, one resync");
        f.h->kv->ops = good;
        CHECK(snap_import_mark_clear(f.h, g) == EFS_OK && !g->import_dirty, "reset");
    }
    /* restart with the mark in the store: dirty, one resync, a new image repairs it */
    stub_resync_pending = 1; /* the image below is a resync's: the fake core does not record the request */
    {
        uint8_t key[7], one = 1;

        efs_import_mark_key(0, key);
        CHECK(efs_kv_put(f.h->kv, key, sizeof(key), &one, 1) == EFS_OK, "plant the mark");
    }
    resync_calls = 0;
    CHECK(snap_import_mark_load(f.h, g) == EFS_OK, "load");
    CHECK(g->import_dirty && resync_calls == 1 && snap_import_pending(f.h, g) &&
          host_apply(g, 1, 1, NULL, 0) == EFS_ERR_BUSY, "restart: dirty, one resync, applies refused");
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "an image is accepted");
    host_snap_import_pass(f.h);
    imported_calls = 0;
    pump_until_installed(&f, 64);
    CHECK(imported_calls == 1 && !mark_present(&f, 0) && !g->import_dirty &&
          host_apply(g, 1, 1, NULL, 0) == EFS_OK, "the completed import clears mark and flag");
    stub_resync_pending = 0;
    close(f.h->pump_efd);
    fixture_free(&f);
}

/* K119: the leader's retry of the closing chunk completes the import; the
 * pump then confirms the core's install (snapshot index) before the mark goes. */
static void test_retry_completion_settles(uint64_t applied, int expect_clear)
{
    struct fixture f;
    struct host_group *g;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    resync_calls = 0;
    CHECK(drive(&f, 8) == EFS_OK, "the retry path completes the import");
    CHECK(g->import_dirty && mark_present(&f, 0), "still marked until the install is confirmed");
    stub_snap_index = applied;
    host_snap_import_pump(f.h);
    stub_snap_index = 0;
    CHECK(expect_clear ? (!g->import_dirty && !mark_present(&f, 0) && resync_calls == 0)
                       : (g->import_dirty && mark_present(&f, 0) && resync_calls == 1),
          "settled by the core's snapshot index");
    host_snap_import_pump(f.h);
    CHECK(resync_calls == (expect_clear ? 0 : 1), "once");
    fixture_free(&f);
}

/* K127: an install that rolled the core back below the node-local cursor
 * lowers the cursor to the core's applied index before the mark goes; a
 * forward install (cursor below applied) leaves it alone. */
static uint64_t cursor_of(struct fixture *f)
{
    uint8_t key[7], v[16];
    uint32_t vl = sizeof(v);

    host_kv_cursor(0, 0, key, v);
    return efs_kv_get(f->h->kv, key, sizeof(key), v, &vl) == EFS_OK ? rd64be(v) : 0;
}

static void test_settle_rewinds_cursor(uint64_t cursor, uint64_t applied, uint64_t want)
{
    struct fixture f;
    struct host_group *g;
    uint8_t key[7], v[16];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    host_kv_cursor(0, cursor, key, v);
    CHECK(efs_kv_put(f.h->kv, key, sizeof(key), v, sizeof(v)) == EFS_OK, "cursor planted");
    CHECK(drive(&f, 8) == EFS_OK, "the retry path completes the import");
    if (cursor > applied) /* the import wrote its own cursor: this is a job dispatched before it, writing late */
        CHECK(efs_kv_put(f.h->kv, key, sizeof(key), v, sizeof(v)) == EFS_OK, "late cursor");
    stub_snap_index = INCL;
    stub_applied = applied;
    host_snap_import_pump(f.h);
    stub_snap_index = 0;
    stub_applied = 0;
    CHECK(!g->import_dirty && !mark_present(&f, 0), "settled and cleared");
    CHECK(cursor_of(&f) == want, "cursor after the settle");
    fixture_free(&f);
}

/* K127: the cursor cannot be lowered (its sync fails): the mark stays, the
 * member stays dirty and asks for an image again. */
static void test_settle_rewind_failure_keeps_mark(void)
{
    struct fixture f;
    struct host_group *g;
    uint8_t key[7], v[16];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    CHECK(drive(&f, 8) == EFS_OK, "the retry path completes the import");
    /* the import wrote its own cursor: this is a job dispatched before it, writing late */
    host_kv_cursor(0, INCL + 5, key, v);
    CHECK(efs_kv_put(f.h->kv, key, sizeof(key), v, sizeof(v)) == EFS_OK, "cursor planted");
    stub_snap_index = INCL;
    stub_applied = INCL;
    resync_calls = 0;
    sync_calls = 0; sync_fail_at = 1;
    host_snap_import_pump(f.h);
    sync_fail_at = 0;
    stub_snap_index = 0;
    stub_applied = 0;
    CHECK(g->import_dirty && mark_present(&f, 0) && resync_calls == 1,
          "lowering failed: still marked, dirty, a new image is requested");
    fixture_free(&f);
}

/* K127: the rewind also lowers the applied.N checkpoint file, the in-memory
 * marks and the published durable cursor; without a published view it cannot
 * write applied.N, so it fails closed (mark stays, image requested again). */
static uint64_t applied_file_of(struct fixture *f)
{
    char path[EFS_MAX_PATH];
    uint8_t buf[16];
    int fd;
    ssize_t n;

    applied_path(f->h, 0, path, sizeof(path));
    fd = open(path, O_RDONLY);
    if (fd < 0)
        return 0;
    n = read(fd, buf, sizeof(buf));
    close(fd);
    return n == (ssize_t)sizeof(buf) ? rd64be(buf) : 0;
}

static void test_settle_rewinds_applied_file(int has_view)
{
    struct fixture f;
    struct host_group *g;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    g->applied_fd = -1;
    g->applied_saved = INCL + 5;
    g->cursor_durable = INCL + 5;
    group_view_init(&f.h->gv);
    if (has_view)
        host_publish_view(&f.h->gv, 0, g->r);
    CHECK(drive(&f, 8) == EFS_OK, "the retry path completes the import");
    stub_snap_index = INCL;
    stub_applied = INCL;
    resync_calls = 0;
    host_snap_import_pump(f.h);
    stub_snap_index = 0;
    stub_applied = 0;
    if (has_view) {
        CHECK(!g->import_dirty && !mark_present(&f, 0), "settled and cleared");
        CHECK(g->applied_saved == INCL && applied_file_of(&f) == INCL, "applied.N lowered");
        CHECK(g->cursor_durable == INCL, "durable cursor mark lowered");
    } else {
        CHECK(g->import_dirty && mark_present(&f, 0) && resync_calls == 1,
              "no view: applied.N cannot be lowered, fail closed and ask again");
        CHECK(applied_file_of(&f) == 0, "nothing written");
    }
    if (g->applied_fd >= 0)
        close(g->applied_fd);
    fixture_free(&f);
}

/* K127: the rewind waits for a KV-barrier or checkpoint job dispatched before
 * the install. The fakes stay busy until the settle is seen blocked in
 * pthread_cond_wait on their mutex (or, without a quiesce, has returned). */
static struct host_kv_worker q_kv;
static struct host_checkpoint_worker q_ck;
static int q_saw_kv, q_saw_ck, q_done;
int __real_pthread_cond_wait(pthread_cond_t *, pthread_mutex_t *);
int __wrap_pthread_cond_wait(pthread_cond_t *c, pthread_mutex_t *m)
{
    if (m == &q_kv.mu)
        __atomic_store_n(&q_saw_kv, 1, __ATOMIC_RELEASE);
    if (m == &q_ck.mu)
        __atomic_store_n(&q_saw_ck, 1, __ATOMIC_RELEASE);
    return __real_pthread_cond_wait(c, m);
}

/* One releaser per worker, so a settle that skips one of them still ends. */
struct q_rel { struct host_kv_worker *kv; struct host_checkpoint_worker *ck; int *saw; };
static void *q_release(void *arg)
{
    struct q_rel *q = arg;
    pthread_mutex_t *mu = q->kv ? &q->kv->mu : &q->ck->mu;
    pthread_cond_t *cv = q->kv ? &q->kv->cv : &q->ck->cv;

    while (!__atomic_load_n(q->saw, __ATOMIC_ACQUIRE) && !__atomic_load_n(&q_done, __ATOMIC_ACQUIRE))
        sched_yield();
    pthread_mutex_lock(mu);
    if (q->kv)
        q->kv->busy = 0;
    else
        q->ck->busy = 0;
    pthread_cond_broadcast(cv);
    pthread_mutex_unlock(mu);
    return NULL;
}

static void test_settle_quiesces_workers(void)
{
    struct fixture f;
    pthread_t t1, t2;
    struct q_rel r1 = {&q_kv, NULL, &q_saw_kv}, r2 = {NULL, &q_ck, &q_saw_ck};

    fixture_make(&f);
    f.h->g[0].r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    memset(&q_kv, 0, sizeof(q_kv));
    memset(&q_ck, 0, sizeof(q_ck));
    pthread_mutex_init(&q_kv.mu, NULL);
    pthread_cond_init(&q_kv.cv, NULL);
    pthread_mutex_init(&q_ck.mu, NULL);
    pthread_cond_init(&q_ck.cv, NULL);
    q_kv.started = q_kv.busy = q_ck.started = q_ck.busy = 1;
    q_saw_kv = q_saw_ck = q_done = 0;
    f.h->kv_worker_p = &q_kv;
    f.h->ckpt_worker_p = &q_ck;
    CHECK(drive(&f, 8) == EFS_OK, "the retry path completes the import");
    CHECK(pthread_create(&t1, NULL, q_release, &r1) == 0 && pthread_create(&t2, NULL, q_release, &r2) == 0,
          "release threads");
    stub_snap_index = INCL;
    stub_applied = INCL;
    host_snap_import_pump(f.h);
    stub_snap_index = 0;
    stub_applied = 0;
    __atomic_store_n(&q_done, 1, __ATOMIC_RELEASE);
    pthread_join(t1, NULL);
    pthread_join(t2, NULL);
    CHECK(q_saw_kv, "the settle waited for the busy KV-barrier worker");
    CHECK(q_saw_ck, "the settle waited for the busy checkpoint worker");
    f.h->kv_worker_p = NULL;
    f.h->ckpt_worker_p = NULL;
    fixture_free(&f);
}

/* K119 round 3: a settle left over from image N must not clear the mark over
 * a store that image N2 has since written to. N completes through the leader's
 * retry (settle pending, installed), N2 is accepted in the same drain, N2's
 * first step fails. The mark and the dirty flag must survive every cycle. */
static void test_stale_settle_cannot_clear_mixed_store(void)
{
    struct fixture f;
    struct host_group *g;
    char line[1024];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    CHECK(drive(&f, 8) == EFS_OK, "image N completes on the retry path");
    CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, f.img_len, 1) == EFS_ERR_BUSY,
          "image N2 is accepted and queued");
    stub_snap_index = INCL;           /* the core did install N */
    host_snap_import_pump(f.h);
    host_snap_import_pass(f.h);
    step_hard_error = 1;
    host_snap_import_pump(f.h);       /* N2 writes batches and fails */
    pump_captured(f.h, line, sizeof(line));
    host_snap_import_pump(f.h);
    stub_snap_index = 0;
    CHECK(g->import_dirty && mark_present(&f, 0),
          "the mark survives: the store is partly at N2");
    CHECK(host_apply(g, 1, 1, NULL, 0) == EFS_ERR_BUSY, "applies stay off");
    fixture_free(&f);
}

/* K119 round 4 (1): an unreadable mark makes the member dirty AND writes the
 * mark (dirty skips the next import's own mark write). The first batch of the
 * next image then finds the mark synced in the store. An attach whose mark
 * cannot be written fails. */
static void test_unreadable_mark_is_written(void)
{
    struct fixture f;
    struct host_group *g;
    char line[2048];
    struct efs_kv_ops bad;
    const struct efs_kv_ops *good;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    good = f.h->kv->ops;
    bad = *good;
    bad.get = bad_get;
    f.h->kv->ops = &bad;
    lsm_ops_real = good;     /* the wrapped sync runs the real WAL sync */
    sync_calls = 0;
    resync_calls = 0;
    CHECK(snap_import_mark_load(f.h, g) == EFS_OK, "load survives an unreadable mark");
    f.h->kv->ops = good;
    CHECK(g->import_dirty && mark_present(&f, 0) && sync_calls >= 1 && resync_calls == 1,
          "dirty, resync requested, and the mark is in the store after a real WAL sync");
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "an image is accepted");
    host_snap_import_pass(f.h);
    imported_calls = 0; step_calls = 0; sync_calls = 0;
    obs_h = f.h;
    mark_at_step1 = mark_at_imported = -1;
    pump_captured(f.h, line, sizeof(line));
    obs_h = NULL;
    CHECK(step_calls >= 1 && mark_at_step1 == 1, "the first batch finds the mark on disk");
    CHECK(imported_calls == 1 && !g->import_dirty && !mark_present(&f, 0) &&
          strstr(line, "could not be removed") == NULL,
          "install clears mark and flag, no 'mark could not be removed'");
    /* an attach whose mark cannot be written fails, and never deletes a mark
     * that exists but could not be read */
    {
        uint8_t key[7], one = 1;

        efs_import_mark_key(0, key);
        CHECK(efs_kv_put(f.h->kv, key, sizeof(key), &one, 1) == EFS_OK, "plant the mark");
    }
    bad.put = bad_put;
    f.h->kv->ops = &bad;
    resync_calls = 0;
    CHECK(snap_import_mark_load(f.h, g) != EFS_OK, "unreadable mark and unwritable: attach fails");
    f.h->kv->ops = good;
    lsm_ops_real = NULL;
    CHECK(mark_present(&f, 0), "the unreadable mark is still in the store");
    CHECK(g->import_dirty && resync_calls == 1, "dirty with the resync already requested");
    fixture_free(&f);
}

/* K119 round 5 (2a, 2b): dirty with no mark on disk (whatever caused it) must
 * not let a batch run unmarked. */
static void test_dirty_without_mark_marks_before_first_batch(void)
{
    struct fixture f;
    struct host_group *g;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    __atomic_store_n(&g->import_dirty, 1, __ATOMIC_RELEASE);
    CHECK(!mark_present(&f, 0), "dirty, no mark in the store");
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "an image is accepted");
    host_snap_import_pass(f.h);
    /* (b) the mark's sync fails: no step runs, the member stays dirty */
    sync_calls = 0; sync_fail_at = 1; step_calls = 0; resync_calls = 0;
    host_snap_import_pump(f.h);
    sync_fail_at = 0;
    CHECK(step_calls == 0 && !converged(&f), "mark set failed: no batch written");
    CHECK(g->import_dirty, "still dirty");
    host_snap_import_pump(f.h);     /* reports the failure */
    CHECK(resync_calls == 1, "the dirty member asks for an image");
    /* (a) a new image: the mark is in the store at the first sync and the
     * first step; the install ends clean with no resync */
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "an image is accepted again");
    host_snap_import_pass(f.h);
    imported_calls = 0; step_calls = 0; sync_calls = 0; resync_calls = 0;
    obs_h = f.h;
    mark_at_sync1 = mark_at_step1 = -1;
    pump_until_installed(&f, 64);
    obs_h = NULL;
    CHECK(mark_at_sync1 == 1 && mark_at_step1 == 1,
          "the mark is in the store at the first sync and at the first step");
    CHECK(imported_calls == 1 && converged(&f) && !g->import_dirty && !mark_present(&f, 0) &&
          resync_calls == 0, "install ends clean, no resync");
    fixture_free(&f);
}

/* K119 round 5 (2): the settle's delete of an already absent mark counts as
 * cleared: no 'could not be removed' line, no resync. */
static void test_settle_absent_mark_is_cleared(void)
{
    struct fixture f;
    struct host_group *g;
    

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    __atomic_store_n(&g->import_dirty, 1, __ATOMIC_RELEASE);
    g->import_settle = 1;
    g->import_settle_incl = INCL;
    resync_calls = 0;
    CHECK(snap_import_settle(f.h, g, 1, EFS_OK) == 1 && !g->import_dirty && resync_calls == 0,
          "absent mark: cleared, no resync");
    fixture_free(&f);
}

/* K119 round 5 follow-up: dirty with a real mark, the next image's mark sync
 * fails. The mark must stay (it protects the possibly partly written store),
 * the member stays dirty and no batch runs. */
static void test_failed_mark_set_keeps_existing_mark(void)
{
    struct fixture f;
    struct host_group *g;
    uint8_t key[7], one = 1;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    efs_import_mark_key(0, key);
    CHECK(efs_kv_put(f.h->kv, key, sizeof(key), &one, 1) == EFS_OK, "plant the mark");
    CHECK(snap_import_mark_load(f.h, g) == EFS_OK && g->import_dirty, "load: dirty");
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "an image is accepted");
    host_snap_import_pass(f.h);
    sync_calls = 0; sync_fail_at = 1; step_calls = 0;
    host_snap_import_pump(f.h);
    sync_fail_at = 0;
    CHECK(step_calls == 0, "no step ran");
    CHECK(g->import_dirty && mark_present(&f, 0), "dirty, and the existing mark is still in the store");
    fixture_free(&f);
}

/* K119 round 4 (2): the poll half of the settle. N completes on a retry, N2
 * is queued, N2's retry hits a failing step. */
static void test_poll_settles_before_next_import_writes(void)
{
    struct fixture f;
    struct host_group *g;
    int i;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    CHECK(drive(&f, 8) == EFS_OK, "N completes on the retry path");
    CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, (uint32_t)f.img_len, 1) == EFS_ERR_BUSY,
          "N2 queued");
    host_snap_import_pass(f.h);
    stub_snap_index = INCL;
    step_hard_error = 1;
    (void)host_snap_chunk(g, INCL + 1, 1, 0, f.img, (uint32_t)f.img_len, 1);
    for (i = 0; i < 3; i++)
        host_snap_import_pump(f.h);
    stub_snap_index = 0;
    CHECK(g->import_dirty && mark_present(&f, 0), "dirty with the mark after N2's failed step");
    fixture_free(&f);
}

/* K119 round 4 (5): N2 fails before writing anything while N's settle is
 * pending: N is installed, the store is whole, no resync, the mark goes. */
static void test_prewrite_fail_after_installed_settle(void)
{
    struct fixture f;
    struct host_group *g;
    char line[2048], line2[2048];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    CHECK(drive(&f, 8) == EFS_OK, "N completes on the retry path");
    CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, (uint32_t)f.img_len, 1) == EFS_ERR_BUSY,
          "N2 queued");
    flush_fail_rc = EFS_ERR_IO;
    host_snap_import_pass(f.h);
    flush_fail_rc = 0;
    stub_snap_index = INCL;
    resync_calls = 0;
    pump_captured(f.h, line, sizeof(line));
    pump_captured(f.h, line2, sizeof(line2));
    stub_snap_index = 0;
    CHECK(resync_calls == 0 && !g->import_dirty && !mark_present(&f, 0) &&
          strstr(line, "store changed") == NULL && strstr(line2, "store changed") == NULL,
          "no resync, mark cleared, no cycle called a changed store");
    fixture_free(&f);
}

/* K119 round 5 follow-up: the follower read gate refuses an import-dirty
 * group with the same hint as for a damaged replica, and passes a clean one. */
static void test_read_gate_refuses_dirty(void)
{
    struct fixture f;
    struct host_group *g;
    int hint = 77, hint_damaged = 77;

    fixture_make(&f);
    g = &f.h->g[0];
    g->group = EFS_RAFT_GROUP_SHARD;
    CHECK(read_proof_host_gate(f.h, EFS_RAFT_GROUP_SHARD, &hint) == 0 && hint == 77,
          "clean: passes, hint untouched");
    __atomic_store_n(&g->damaged_row, 1, __ATOMIC_RELEASE);
    CHECK(read_proof_host_gate(f.h, EFS_RAFT_GROUP_SHARD, &hint_damaged) == 1, "damaged: refused");
    __atomic_store_n(&g->damaged_row, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g->import_dirty, 1, __ATOMIC_RELEASE);
    CHECK(read_proof_host_gate(f.h, EFS_RAFT_GROUP_SHARD, &hint) == 1 && hint == hint_damaged,
          "dirty: refused with the damaged replica's hint");
    __atomic_store_n(&g->import_dirty, 0, __ATOMIC_RELEASE);
    fixture_free(&f);
}

/* K119 round 4 (4): the real host_query_capable refuses while dirty. */
static void test_query_capable_refuses_dirty(void)
{
    struct fixture f;
    struct host_group *g;

    fixture_make(&f);
    g = &f.h->g[0];
    f.h->g[0].r = f.h->g[1].r = (struct efs_raft *)&f;
    f.h->g[0].group = EFS_RAFT_GROUP_SHARD;
    f.h->g[1].group = EFS_RAFT_GROUP_SHARD2;
    f.h->g[0].hosted = f.h->g[1].hosted = 1;
    CHECK(host_query_capable(f.h) == 1, "baseline: clean and hosted, capable");
    __atomic_store_n(&g->import_dirty, 1, __ATOMIC_RELEASE);
    CHECK(host_query_capable(f.h) == 0, "dirty: refused");
    __atomic_store_n(&g->import_dirty, 0, __ATOMIC_RELEASE);
    fixture_free(&f);
}

/* C1/C2: an image still QUEUED when the member has applied past it (or leads)
 * is dropped before the KV is touched; below it, the import runs as before. */
static int cancel_then_fail(void)
{
    (void)cancel_during_flush();
    return 1;
}

/* K468: a job cancelled while it flushes says nothing, though the flush fails. */
static void test_cancelled_flush_says_nothing(void)
{
    struct fixture f;
    char line[4096];

    fixture_make(&f);
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    late = &f;
    in_job_flush = cancel_then_fail;
    pass_captured(f.h, line, sizeof(line));
    CHECK(!in_job_flush && f.h->g[0].import_state == SNAP_IMP_IDLE, "cancelled during the flush");
    CHECK(strstr(line, "raft-snap:") == NULL, "nothing is reported");
    fixture_free(&f);
}

static void test_queued_import_dropped(uint64_t applied, int role, int expect_drop)
{
    struct fixture f;
    struct host_group *g;
    char line[4096];
    char path[EFS_MAX_PATH];

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    stub_applied = applied;
    stub_role = role;
    drop_calls = 0;
    import_open_calls = 0;
    step_calls = 0;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "chunk of X queues the import");
    snprintf(path, sizeof(path), "%s", g->import_path);
    CHECK(access(path, F_OK) == 0, "the image file exists");
    char handed[64], at[EFS_MAX_PATH + 64] = "";
    snprintf(handed, sizeof(handed), "/proc/self/fd/%d", g->import_fd1 - 1);
    pass_captured(f.h, line, sizeof(line));
    CHECK(strstr(line, "raft-snap: import file flush group=0 incl=10 rc=0") != NULL, "a current job logs its flush");
    CHECK(!g->import_fd1 && (readlink(handed, at, sizeof(at) - 1) < 0 || !strstr(at, ".part")),
          "the pass closed the handed-over descriptor");
    if (expect_drop) {
        CHECK(import_open_calls == 0 && step_calls == 0, "the KV import was never called");
        CHECK(!converged(&f) && !g->import_im, "the KV is untouched");
        CHECK(g->import_state == SNAP_IMP_IDLE, "state is IDLE");
        CHECK(!__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE), "import_block is clear");
        CHECK(access(path, F_OK) != 0, "the image file is gone");
        CHECK(strstr(line, "raft-snap: import dropped group=0 incl=10 applied=") != NULL,
              "the drop is logged");
        CHECK(drop_calls == 1 && drop_incl == INCL && drop_term == 1,
              "the core is told to forget the record");
        CHECK(host_snap_chunk(g, INCL + 1, 1, 0, f.img, 16, 0) == EFS_OK,
              "a chunk at offset 0 is accepted afterwards");
    } else {
        CHECK(import_open_calls == 1 && g->import_state == SNAP_IMP_DONE && g->import_im,
              "applied below X: the import runs");
        CHECK(!drop_calls && strstr(line, "import dropped") == NULL, "nothing is dropped");
        CHECK(__atomic_load_n(&g->import_block, __ATOMIC_ACQUIRE), "applies stay blocked");
    }
    stub_applied = 0;
    stub_role = EFS_RAFT_FOLLOWER;
    stub_resync_pending = 0;
    if (g->import_im)
        snap_import_free_diff(g);
    fixture_free(&f);
}

/* K199: one entry takes any number of a transaction's records up to the apply ceiling; past it the group halts with one
 * line naming the entry, the transaction and the cause, and nothing of the entry reaches the store. A failed allocation
 * is still retried, and DROP takes any number of records. */
static __thread unsigned calloc_countdown; /* this thread's n-th calloc from now fails */
static __thread int calloc_failed;
static __thread unsigned grow_blocks_failed, grow_items_failed; /* failed allocations that grow a RESOLVE batch */
void *__real_calloc(size_t, size_t);
void *__wrap_calloc(size_t n, size_t sz)
{
    if (calloc_countdown && !--calloc_countdown) {
        calloc_failed = 1;
        grow_blocks_failed += n == EFS_TXN_RESOLVE_BLOCK && sz > EFS_TXN_RECORD_MAX;
        grow_items_failed += (n == 2u * EFS_TXN_RESOLVE_BLOCK || n == 4u * EFS_TXN_RESOLVE_BLOCK) &&
                             sz == sizeof(struct efs_kv_item);
        return NULL;
    }
    return __real_calloc(n, sz);
}

static struct efs_txid k199_txid(uint8_t id)
{
    struct efs_txid t = {{0}};
    t.bytes[0] = id;
    t.bytes[15] = 0x99;
    return t;
}

static void k199_guards(struct efs_raft_host *h, uint8_t id, uint32_t shard, uint32_t n)
{
    struct efs_txid t = k199_txid(id);
    struct efs_txn_parts p = {0};
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;

    p.n = 1;
    p.shard[0] = shard;
    for (uint32_t i = 0; i < n; i++)
        CHECK(efs_kv_key_inode(shard, 100000u * id + i, key, &kl) == EFS_OK &&
                  efs_txn_prepare_guard(h->kv, &t, &p, key, kl, 0) == EFS_OK, "K199 prepare a guard");
}

static uint32_t k199_pending(struct efs_raft_host *h, uint8_t id, uint32_t shard, uint32_t n)
{
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0, left = 0;

    for (uint32_t i = 0; i < n; i++) {
        CHECK(efs_kv_key_inode(shard, 100000u * id + i, key, &kl) == EFS_OK, "K199 key");
        left += efs_txn_key_guarded(h->kv, key, kl) != EFS_OK;
    }
    return left;
}

static int k199_cursor(struct efs_raft_host *h, uint64_t index)
{
    uint8_t key[7], want[16], got[16];
    uint32_t n = sizeof(got);

    host_kv_cursor(0, index, key, want);
    return efs_kv_get(h->kv, key, sizeof(key), got, &n) == EFS_OK && n == 16 && !memcmp(got, want, 16);
}

static uint32_t k199_batch(uint8_t *out, const uint8_t ids[2], const uint32_t shards[2])
{
    uint32_t at = 4;

    out[0] = EFS_MD_CMD_TXN_BATCH;
    out[1] = EFS_MD_CMD_RESOLVE;
    out[2] = 0;
    out[3] = 2;
    for (int i = 0; i < 2; i++) {
        struct efs_txid t = k199_txid(ids[i]);
        out[at++] = 0;
        out[at++] = 22;
        pack_resolve(out + at, &t, shards[i], EFS_TXN_COMMIT);
        at += 22;
    }
    return at;
}

/* host_apply with stderr captured into line */
static int k199_apply(struct host_group *g, uint64_t index, const uint8_t *cmd, uint32_t clen, char *line, size_t cap)
{
    char path[EFS_TEST_PATH];
    int fd, saved, rc;
    ssize_t n;

    efs_test_path(path, sizeof(path), "k199-apply-log-XXXXXX");
    fd = efs_test_mkstemp(path);
    CHECK(fd >= 0, "K199 capture file");
    fflush(stderr);
    saved = dup(2);
    dup2(fd, 2);
    rc = host_apply(g, index, 1, cmd, clen);
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    n = pread(fd, line, cap - 1, 0);
    close(fd);
    if (!getenv("EFS_TEST_KEEP_WORK")) unlink(path);
    line[n < 0 ? 0 : n] = 0;
    return rc;
}

/* A host with an empty store: the snapshot fixture's image and seeded rows are not needed here. */
static void k199_make(struct fixture *f)
{
    struct efs_kv_lsm_cfg nosync = {.sync_mode = EFS_KV_LSM_NOSYNC};
    char sub[EFS_TEST_PATH + 16];

    memset(f, 0, sizeof(*f));
    efs_test_path(f->dir, sizeof(f->dir), "efs-k199-XXXXXX");
    CHECK(efs_test_mkdtemp(f->dir) != NULL, "tmpdir");
    f->h = calloc(1, sizeof(*f->h));
    CHECK(f->h != NULL, "host");
    f->h->s = calloc(1, sizeof(*f->h->s)); /* zeroed: a normal member */
    CHECK(f->h->s != NULL, "server");
    snprintf(sub, sizeof(sub), "%s/host", f->dir);
    f->h->kv = efs_kv_lsm_open(sub, &nosync);
    CHECK(f->h->kv != NULL && pthread_mutex_init(&f->h->mu, NULL) == 0, "open host kv");
    for (int i = 0; i < HOST_NGROUPS; i++) {
        f->h->g[i].host = f->h;
        f->h->g[i].group = (uint8_t)i;
        f->h->g[i].part_fd = -1;
    }
}

static void k199_reopen(struct fixture *f)
{
    struct efs_kv_lsm_cfg nosync = {.sync_mode = EFS_KV_LSM_NOSYNC};
    char sub[EFS_TEST_PATH + 16];

    efs_kv_lsm_close(f->h->kv);
    snprintf(sub, sizeof(sub), "%s/host", f->dir);
    f->h->kv = efs_kv_lsm_open(sub, &nosync);
    CHECK(f->h->kv != NULL, "reopen");
}

static void test_k199_resolve_halt(void)
{
    struct fixture f;
    struct host_group *g;
    struct efs_txid t;
    uint8_t cmd[64];
    char line[2048];

    /* Several hundred records on one shard: one entry, applied whole, also across a restart before and after. */
    k199_make(&f);
    g = &f.h->g[0];
    t = k199_txid(1);
    k199_guards(f.h, 1, 1, 600);
    k199_reopen(&f);
    pack_resolve(cmd, &t, 1, EFS_TXN_COMMIT);
    CHECK(k199_apply(g, 1, cmd, 22, line, sizeof(line)) == EFS_OK && !g->incompatible && k199_cursor(f.h, 1) &&
          !k199_pending(f.h, 1, 1, 600), "600 records apply");
    k199_reopen(&f);
    CHECK(k199_cursor(f.h, 1) && !k199_pending(f.h, 1, 1, 600), "and stay applied");
    fixture_free(&f);

    /* One batch whose two RESOLVEs each fit but together write more than the apply scope takes: halt, nothing applied. */
    uint8_t ids[2] = {3, 4};
    uint32_t shards[2] = {1, 3}; /* odd shards are group 0 */
    const uint32_t half = EFS_KV_APPLY_KEYS / 2u + 100u;

    k199_make(&f);
    g = &f.h->g[0];
    k199_guards(f.h, 3, 1, half);
    k199_guards(f.h, 4, 3, half);
    CHECK(k199_apply(g, 1, cmd, k199_batch(cmd, ids, shards), line, sizeof(line)) == EFS_ERR_TXN_FULL &&
          g->incompatible && !k199_cursor(f.h, 1), "a batch over the ceiling halts");
    CHECK(strstr(line, "raft-host: group=0 INCOMPATIBLE entry index=1 term=1 tag=") != NULL &&
          strstr(line, "txid=04000000000000000000000000000099 shard=3: the entry writes more than one apply takes "
                       "(32768 keys, 67108864 bytes); apply halted, group not served\n") != NULL,
          "the line names the entry, the transaction and the cause");
    CHECK(k199_pending(f.h, 3, 1, half) == half && k199_pending(f.h, 4, 3, half) == half, "nothing of it applied");
    CHECK(k199_apply(g, 1, cmd, k199_batch(cmd, ids, shards), line, sizeof(line)) == EFS_ERR_UNSUPPORTED && !line[0],
          "sticky, logged once");
    fixture_free(&f);

    /* One RESOLVE of more items than the ceiling: the accumulator stops there. */
    k199_make(&f);
    g = &f.h->g[0];
    t = k199_txid(2);
    k199_guards(f.h, 2, 1, EFS_KV_APPLY_KEYS + 1u);
    pack_resolve(cmd, &t, 1, EFS_TXN_COMMIT);
    CHECK(k199_apply(g, 1, cmd, 22, line, sizeof(line)) == EFS_ERR_TXN_FULL && g->incompatible &&
          !k199_cursor(f.h, 1) && strstr(line, "shard=1: the entry writes more than one apply takes") != NULL &&
          k199_pending(f.h, 2, 1, EFS_KV_APPLY_KEYS + 1u) == EFS_KV_APPLY_KEYS + 1u, "one RESOLVE over the ceiling");
    fixture_free(&f);

    /* DROP of three pages of records applies. */
    k199_make(&f);
    g = &f.h->g[0];
    t = k199_txid(5);
    k199_guards(f.h, 5, 1, 70);
    pack_drop(cmd, &t, 1);
    CHECK(k199_apply(g, 1, cmd, 21, line, sizeof(line)) == EFS_OK && !g->incompatible && k199_cursor(f.h, 1) &&
          !k199_pending(f.h, 5, 1, 70), "DROP takes 70 records");
    fixture_free(&f);

    /* Each allocation of a RESOLVE apply that grows its batch fails once: never a halt, nothing of it visible, and the
     * same index then applies. A failure after the commit's WAL append makes the store refuse writes (I/O error) until
     * it is reopened, as a restart does. */
    uint32_t refused = 0, reopened = 0, k;

    grow_blocks_failed = grow_items_failed = 0;
    for (k = 1; k < 512; k++) {
        k199_make(&f);
        g = &f.h->g[0];
        t = k199_txid(6);
        k199_guards(f.h, 6, 1, 100);
        pack_resolve(cmd, &t, 1, EFS_TXN_COMMIT);
        calloc_failed = 0;
        calloc_countdown = k;
        int rc = k199_apply(g, 2, cmd, 22, line, sizeof(line));
        calloc_countdown = 0;
        CHECK(!g->incompatible, "a failed allocation does not halt");
        if (!calloc_failed) {
            CHECK(rc == EFS_OK, "no allocation left to fail");
            fixture_free(&f);
            break;
        }
        CHECK(rc == EFS_ERR_NOMEM && !k199_cursor(f.h, 2) && k199_pending(f.h, 6, 1, 100) == 100,
              "refused, nothing applied, to be retried");
        rc = k199_apply(g, 2, cmd, 22, line, sizeof(line));
        if (rc == EFS_ERR_IO) {
            reopened++;
            k199_reopen(&f);
            rc = k199_apply(g, 2, cmd, 22, line, sizeof(line));
        }
        CHECK(rc == EFS_OK && !g->incompatible && k199_cursor(f.h, 2) && !k199_pending(f.h, 6, 1, 100),
              "the retried entry applied");
        refused++;
        fixture_free(&f);
    }
    printf("K199 allocation failures tried: %u (%u value blocks, %u item arrays), %u needed the store reopened\n",
           refused, grow_blocks_failed, grow_items_failed, reopened);
    /* 100 records: value blocks 2 and 3, one doubled item array past 48 and one past 96 */
    CHECK(k < 512 && grow_blocks_failed == 2 && grow_items_failed == 2, "every allocation was tried, each growth one");
}

/* K591: an undecided intent of an odd (group 0) shard, born now. */
#define K591_SHARD 5u
static void put_intent(struct efs_kv *src)
{
    static const uint8_t pay[14];
    struct efs_txn_parts p = { .n = 1, .shard = { K591_SHARD } };
    struct efs_txid t;
    struct timespec ts;
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    uint64_t ns;

    clock_gettime(CLOCK_REALTIME, &ts);
    ns = (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
    memset(&t, 7, sizeof(t));
    memcpy(t.bytes, &ns, sizeof(ns));
    CHECK(efs_kv_key_dentry(K591_SHARD, 7, "held", key, &kl) == EFS_OK, "key");
    CHECK(efs_txn_apply_prepare(src, EFS_TXN_EXCL, &t, &p, key, kl, pay, sizeof(pay)) == EFS_OK, "prepare");
}

/* The member never applied the PREPARE of an intent that came in an image: the install marks every shard, so the
 * recovery pass of a member that then leads looks at it. */
static void test_imported_intent_is_swept(void)
{
    struct fixture f;

    fixture_extra = put_intent;
    fixture_make(&f);
    fixture_extra = NULL;
    f.h->g[0].r = (struct efs_raft *)&f;
    f.h->g[0].hosted = 1;
    f.h->running = 1;
    f.h->pump_efd = -1;
    imported_calls = 0;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "chunk queues the import");
    host_snap_import_pass(f.h);
    pump_until_installed(&f, 64);
    CHECK(imported_calls == 1, "the image is installed");
    /* the member then leads, an age period later */
    for (uint32_t s = 0; s <= EFS_KV_SHARD_MASK; s++)
        if (f.h->rec_mark[s])
            f.h->rec_mark[s] = 1;
    f.h->rec_cold_next = K591_SHARD;
    stub_role = EFS_RAFT_LEADER;
    host_txn_recover_pass(f.h);
    stub_role = EFS_RAFT_FOLLOWER;
    imported_calls = 0;
    CHECK(f.h->rec_observed[K591_SHARD], "the pass finds the intent the image brought");
    fixture_free(&f);
}

/* D173: a metadata-only member refuses, with one line, a row or command its mode never writes: an image is not
 * applied, a log entry is not stepped, and either way the replica takes no more raft messages. */
static int stepped, stood_down;
int __wrap_efs_raft_recv_batch(struct efs_raft *r, const struct efs_raft_msg *msgs, uint32_t n)
{
    (void)r; (void)msgs;
    stepped += (int)n;
    return EFS_OK;
}
void __wrap_efs_raft_allow_campaign(struct efs_raft *r, int allow) { (void)r; (void)allow; }
void __wrap_efs_raft_step_down(struct efs_raft *r) { (void)r; stood_down++; }

static int lines(const char *log, const char *word)
{
    int n = 0;
    for (const char *p = log; (p = strstr(p, word)) != NULL; p += strlen(word))
        n++;
    return n;
}

static void metadata_member(struct fixture *f)
{
    struct host_group *g = &f->h->g[0];
    f->h->s->member_mode = EFS_MEMBER_MODE_METADATA;
    g->r = calloc(1, 1u << 20); /* never dereferenced beyond zeros: every raft call here is wrapped or a getter */
    g->hosted = 1;
    f->h->pump_efd = eventfd(0, EFD_NONBLOCK);
    CHECK(g->r && f->h->pump_efd >= 0, "metadata member");
    CHECK(pthread_mutex_init(&f->h->inbox_mu, NULL) == 0, "inbox mutex");
}

static void feed(struct efs_raft_host *h, uint8_t type, uint8_t tag, uint8_t sub);

static void test_metadata_member_image(uint8_t kind)
{
    struct fixture f;
    struct host_group *g;
    char line[4096], line2[4096];

    extra_kind = kind;
    fixture_make(&f);
    extra_kind = 0;
    metadata_member(&f);
    g = &f.h->g[0];
    leader_peer = 2;
    imported_calls = resync_calls = 0;
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "queued");
    pass_captured(f.h, line, sizeof(line));
    pump_captured(f.h, line2, sizeof(line2));
    for (int i = 0; i < 64; i++)
        host_snap_import_pump(f.h);
    if (!kind) {
        CHECK(imported_calls == 1 && converged(&f) && !g->incompatible, "a metadata image is installed");
    } else {
        CHECK(!imported_calls, "not installed");
        for (uint32_t i = 1; i <= N_HOST_HI; i++) {
            uint8_t k[64], v[VLEN + 8], want[VLEN];
            uint32_t kl, vl = sizeof(v);
            int rc;
            CHECK(efs_kv_key_inode(1, i, k, &kl) == EFS_OK, "key");
            rc = efs_kv_get(f.h->kv, k, kl, v, &vl);
            memset(want, (int)(i + 1), sizeof(want));
            CHECK(i < N_HOST_LO ? rc == EFS_ERR_NOT_FOUND : rc == EFS_OK && vl == VLEN && !memcmp(v, want, VLEN),
                  "the store holds what it held before");
        }
        CHECK(lines(line, "REFUSED") + lines(line2, "REFUSED") == 1, "one line");
        CHECK(strstr(line2, "REFUSED group=0 from peer=2 index=10 term=1 ") && strstr(line2, "kind="),
              "it names the group, the sender, the index, the term and the kind");
        CHECK(g->mode_kind == kind && !g->mode_tag, "status shows the kind");
        CHECK(g->incompatible && g->import_state == SNAP_IMP_IDLE && !g->import_dirty && !g->import_block &&
              !snap_import_pending(f.h, g) && access(g->import_path, F_OK) && !resync_calls,
              "halted; the image is gone, nothing is pending and no new one is asked for");
        /* the leader goes on sending: none of it reaches the core */
        stepped = 0;
        feed(f.h, EFS_RAFT_MSG_SNAP_REQ, 1, 0);
        run_captured(f.h, drain_inbox, line, sizeof(line));
        feed(f.h, EFS_RAFT_MSG_AE_REQ, EFS_MD_CMD_CREATE, 0);
        run_captured(f.h, drain_inbox, line2, sizeof(line2));
        CHECK(!stepped && g->import_state == SNAP_IMP_IDLE && g->part_fd < 0 && !lines(line, "REFUSED") &&
              !lines(line2, "REFUSED"), "a resent image or entry is dropped without a line");
    }
    leader_peer = -1;
    close(f.h->pump_efd);
    free(g->r);
    fixture_free(&f);
}

static void feed(struct efs_raft_host *h, uint8_t type, uint8_t tag, uint8_t sub)
{
    static struct efs_raft_msg m;
    static uint8_t cmd[8];
    uint8_t wire[512], *buf;
    uint32_t len = 0;

    memset(&m, 0, sizeof(m));
    cmd[0] = tag;
    cmd[1] = sub;
    m.type = type;
    m.from = 2;
    m.term = 3;
    m.prev_index = 40;
    m.prev_term = 3;
    m.nentries = 1;
    m.entries[0].term = 3;
    m.entries[0].cmd = cmd;
    m.entries[0].clen = sizeof(cmd);
    CHECK(efs_wire_raft_encode(&m, wire, sizeof(wire), &len) == EFS_OK, "encode");
    buf = malloc(len);
    CHECK(buf != NULL, "frame");
    memcpy(buf, wire, len);
    h->inbox[0] = (struct host_inbox_item){.buf = buf, .len = len};
    h->inbox_n = 1;
    h->inbox_bytes = len;
}

static void test_metadata_member_entry(void)
{
    struct fixture f;
    char line[4096], again[4096];

    fixture_make(&f);
    metadata_member(&f);
    stepped = stood_down = 0;
    feed(f.h, EFS_RAFT_MSG_AE_REQ, EFS_MD_CMD_CREATE, 0);
    run_captured(f.h, drain_inbox, line, sizeof(line));
    CHECK(stepped == 1 && !lines(line, "REFUSED"), "an ordinary entry is stepped");
    feed(f.h, EFS_RAFT_MSG_AE_REQ, EFS_MD_CMD_SESSION, EFS_MD_SESS_DELEGATE);
    run_captured(f.h, drain_inbox, line, sizeof(line));
    CHECK(stepped == 1 && lines(line, "REFUSED") == 1 && stood_down == 1, "refused once, halted");
    CHECK(f.h->g[0].mode_tag == EFS_MD_CMD_SESSION && f.h->g[0].mode_sub == EFS_MD_SESS_DELEGATE, "status shows it");
    CHECK(strstr(line, "REFUSED group=0 from peer=2 index=41 term=3 ") && strstr(line, "sub=23"),
          "it names the sender, the group, the index and the sub");
    feed(f.h, EFS_RAFT_MSG_AE_REQ, EFS_MD_CMD_SESSION, EFS_MD_SESS_DELEGATE);
    run_captured(f.h, drain_inbox, line, sizeof(line));
    feed(f.h, EFS_RAFT_MSG_AE_REQ, EFS_MD_CMD_CREATE, 0);
    run_captured(f.h, drain_inbox, again, sizeof(again));
    CHECK(stepped == 1 && !lines(line, "REFUSED") && !lines(again, "REFUSED"),
          "nothing more is stepped or printed for the group");
    close(f.h->pump_efd);
    free(f.h->g[0].r);
    fixture_free(&f);
}

/* D173: a PREPARE that cannot be decoded halts too, and the line says that, not that the mode never writes it. */
static void test_metadata_member_undecodable_entry(void)
{
    struct fixture f;
    char line[4096];

    fixture_make(&f);
    metadata_member(&f);
    stepped = 0;
    feed(f.h, EFS_RAFT_MSG_AE_REQ, EFS_MD_CMD_PREPARE, 0);
    run_captured(f.h, drain_inbox, line, sizeof(line));
    CHECK(!stepped && lines(line, "REFUSED") == 1 && strstr(line, "the command could not be decoded") &&
          !strstr(line, "never holds it"), "halted, and it says the command is damaged");
    close(f.h->pump_efd);
    free(f.h->g[0].r);
    fixture_free(&f);
}

/* D173: an image that cannot be read is a failed import as on any member, asked for again and never a refusal. */
static void test_metadata_member_unreadable_image(uint8_t kind)
{
    struct fixture f;
    struct host_group *g;
    char line[4096];

    extra_kind = kind;
    fixture_make(&f);
    extra_kind = 0;
    metadata_member(&f);
    g = &f.h->g[0];
    imported_calls = 0;
    /* damage: the tail cut off, or, with a refused row in the image, bytes after its last row (that row sorts last) */
    uint8_t *bad = calloc(1, f.img_len + 5);
    CHECK(bad != NULL, "image copy");
    memcpy(bad, f.img, f.img_len);
    CHECK(host_snap_chunk(g, INCL, 1, 0, bad, (uint32_t)(kind ? f.img_len + 5 : f.img_len - 5), 1) == EFS_ERR_BUSY,
          "queued");
    free(bad);
    pass_captured(f.h, line, sizeof(line));
    pump_captured(f.h, line, sizeof(line));
    CHECK(strstr(line, "raft-snap: import failed group=0 incl=10 ") && !lines(line, "REFUSED") &&
          !g->incompatible && !g->mode_refused && g->import_state == SNAP_IMP_IDLE && !g->import_block,
          "a failed import, not a refusal");
    CHECK(send_chunk(&f) == EFS_ERR_BUSY, "the image is taken again");
    host_snap_import_pass(f.h);
    for (int i = 0; i < 64 && !imported_calls; i++)
        host_snap_import_pump(f.h);
    if (!kind)
        CHECK(imported_calls == 1 && converged(&f), "and installed");
    close(f.h->pump_efd);
    free(g->r);
    fixture_free(&f);
}

#ifndef SNAP_PUMP_NO_MAIN /* tests/test_k631_resync_view.c includes this fixture */
int main(void)
{
    CHECK(snap_import_host_main() == 0, "tests/test_snap_import_host.c checks");
    test_imported_intent_is_swept();
    test_newer_chunk_keeps_import_and_pump_installs();
    imported_calls = 0;
    test_kv_busy_does_not_spin_the_pump();
    test_hard_error_requests_resync();
    test_pre_write_failure_clears();
    test_wal_failure_asks_no_image(0);
    test_wal_failure_asks_no_image(1);
    test_wal_failure_asks_no_image(2);
    test_damaged_store_names_the_rebuild();
    test_final_sync_failure_is_dirty();
    test_retry_step_error_is_reported_by_pump();
    test_failed_install_stays_dirty();
    test_durable_mark();
    test_retry_completion_settles(INCL, 1);
    test_retry_completion_settles(INCL - 1, 0);
    test_settle_rewinds_cursor(INCL + 5, INCL, INCL);
    test_settle_rewinds_cursor(INCL - 3, INCL, INCL); /* the import itself raises an older cursor to the image */
    test_settle_rewind_failure_keeps_mark();
    test_settle_rewinds_applied_file(1);
    test_settle_rewinds_applied_file(0);
    test_settle_quiesces_workers();
    test_metadata_member_entry();
    test_metadata_member_undecodable_entry();
    test_metadata_member_image(0);
    test_metadata_member_image(EFS_KV_KIND_DELEGATION);
    /* no wrapper carries a refused kind past the check */
    int (*wraps[])(const uint8_t *, uint32_t, uint8_t *, uint32_t *) = {
        efs_kv_key_ver, efs_kv_key_intent, efs_kv_key_guard_prefix, efs_kv_key_reduce_prefix,
    };
    for (size_t i = 0; i < sizeof(wraps) / sizeof(wraps[0]); i++) {
        extra_wrap = wraps[i];
        test_metadata_member_image(EFS_KV_KIND_DELEGATION);
    }
    extra_wrap = NULL;
    test_metadata_member_unreadable_image(0);
    test_metadata_member_unreadable_image(EFS_KV_KIND_DELEGATION); /* damage wins over a refused row before it */
    test_stale_settle_cannot_clear_mixed_store();
    test_unreadable_mark_is_written();
    test_dirty_without_mark_marks_before_first_batch();
    test_settle_absent_mark_is_cleared();
    test_failed_mark_set_keeps_existing_mark();
    test_poll_settles_before_next_import_writes();
    test_prewrite_fail_after_installed_settle();
    test_query_capable_refuses_dirty();
    test_read_gate_refuses_dirty();
    test_cancelled_flush_says_nothing();
    test_queued_import_dropped(INCL, EFS_RAFT_FOLLOWER, 1);
    test_queued_import_dropped(INCL + 5, EFS_RAFT_FOLLOWER, 1);
    test_queued_import_dropped(INCL - 1, EFS_RAFT_LEADER, 1);
    test_queued_import_dropped(INCL - 1, EFS_RAFT_FOLLOWER, 0);
    /* K127: with a resync pending, an image at or below the applied index runs */
    stub_resync_pending = 1;
    test_queued_import_dropped(INCL, EFS_RAFT_FOLLOWER, 0);
    stub_resync_pending = 1;
    test_queued_import_dropped(INCL + 5, EFS_RAFT_FOLLOWER, 0);
    stub_resync_pending = 1;
    test_queued_import_dropped(INCL, EFS_RAFT_LEADER, 1);
    test_k199_resolve_halt();
    printf("PASS K199: an over-full RESOLVE halts the group with the line; DROP pages; a failed allocation is retried\n");
    printf("PASS K113: newer snapshot chunk keeps the import, the pump steps and installs it without a leader retry\n");
    return 0;
}
#endif
