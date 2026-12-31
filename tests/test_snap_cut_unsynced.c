/* A log cut while the KV WAL's barrier is still owed: host_maybe_snapshot() runs under the pump's KV WAL hold and
 * cuts at last_applied. Power loss between the durable SNAP record and the pump's release must not lose applied rows.
 *
 * Real: raft_host.c compiled in (host_maybe_snapshot, host_snap_open, host_kv_cursor, load_applied), raft.c, raft_disk,
 * the LSM store in EFS_KV_LSM_SYNC, one voter.
 * Stands in for:
 *   scenario()'s hold / propose / cut / release  the pump's cycle, host_pump: efs_kv_lsm_sync_hold, drain_inbox,
 *                                                host_maybe_snapshot, efs_kv_lsm_sync_release
 *   row_apply()      host_apply's scope: efs_kv_lsm_apply_begin, puts, efs_kv_lsm_apply_end with host_kv_cursor
 *   start()          attach_group's efs_raft_cfg (cfg.apply, snap_open, snap_read, snap_close)
 *   the two lines after the restart  attach_group: load_applied, efs_raft_restore_applied
 *   the log-bytes wrap   efs_raft_log_new_bytes as host_maybe_snapshot reads it: the 512 MiB window is full
 *   the power loss   a copy of the directory in which every file holds only what an fsync/fdatasync had made
 *                    durable (names are taken as durable); the flusher's barriers are held during the window
 * No efsd is started. Controls: the same loss with no cut, and with the cut after the barrier. Arms: the freeze in
 * host_snap_open refused (a flush already running): nothing is queued, so nothing is recorded or cut; the KV WAL's
 * fdatasync failing at the cut, so no SNAP record may be written, one line is logged over two cycles and the rows come
 * back from the log; and that failure with the freeze refused too, where the open stops the cut before the barrier.
 * Then: a freeze refused for 100 passes says so once and pays no barrier, and the pass after it can freeze records
 * the snap point. Last: the export is queued and the barrier then fails (the stand-in says so; a real failed fdatasync
 * stays failed): nothing is recorded, and once it works again the ended export is recorded with its file. */
#include "../src/server/raft_host.c"
#include "efs/kv_lsm.h"
#include "test_tmpdir.h"
#include <ftw.h>

#define ROWS 100u
#define MUST(c) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); exit(2); } } while (0)

static char base[EFS_MAX_PATH], live[EFS_MAX_PATH + 16], lost[EFS_MAX_PATH + 16], kept[EFS_MAX_PATH + 16];
static pthread_t main_thread;
static pthread_mutex_t shim_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t shim_cv = PTHREAD_COND_INITIALIZER;
static int armed, window_full, fail_kv;

static void copy_file(const char *from, const char *to)
{
    char b[65536];
    ssize_t n;
    int in = open(from, O_RDONLY), out = open(to, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    MUST(out >= 0);
    while (in >= 0 && (n = read(in, b, sizeof(b))) > 0)
        MUST(write(out, b, (size_t)n) == n);
    if (in >= 0) close(in);
    close(out);
}

/* What is durable of a file is its content at its last barrier: kept/<inode>. */
static void durable(int fd)
{
    struct stat st;
    char from[64], to[EFS_MAX_PATH + 64];
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode))
        return;
    snprintf(from, sizeof(from), "/proc/self/fd/%d", fd);
    snprintf(to, sizeof(to), "%s/%llu", kept, (unsigned long long)st.st_ino);
    copy_file(from, to);
}

static int barrier(int fd, int (*real)(int))
{
    pthread_mutex_lock(&shim_mu);
    while (armed && !pthread_equal(pthread_self(), main_thread))
        pthread_cond_wait(&shim_cv, &shim_mu);
    int rc;
    char link[64], path[EFS_MAX_PATH] = {0};
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    if (fail_kv && readlink(link, path, sizeof(path) - 1) > 0 && strstr(path, "/kv/")) {
        errno = EIO;
        rc = -1;
    } else
        rc = real(fd);
    if (rc == 0 && kept[0])
        durable(fd);
    pthread_mutex_unlock(&shim_mu);
    return rc;
}
int __real_fsync(int);
int __real_fdatasync(int);
int __wrap_fsync(int fd) { return barrier(fd, __real_fsync); }
int __wrap_fdatasync(int fd) { return barrier(fd, __real_fdatasync); }
uint64_t __real_efs_raft_log_new_bytes(const struct efs_raft *);
uint64_t __wrap_efs_raft_log_new_bytes(const struct efs_raft *r)
{
    return window_full ? UINT64_MAX : __real_efs_raft_log_new_bytes(r);
}

static void set_armed(int on)
{
    pthread_mutex_lock(&shim_mu);
    armed = on;
    pthread_cond_broadcast(&shim_cv);
    pthread_mutex_unlock(&shim_mu);
}

static void set_fail(int on)
{
    pthread_mutex_lock(&shim_mu); /* a flusher's barrier may be reading it */
    fail_kv = on;
    pthread_mutex_unlock(&shim_mu);
}

static int walk_base(const char *p, const struct stat *st, int type, struct FTW *f)
{
    (void)st; (void)f;
    if (type == FTW_F) {
        int fd = open(p, O_RDONLY);
        MUST(fd >= 0);
        durable(fd);
        close(fd);
    }
    return 0;
}

static int walk_lose(const char *p, const struct stat *st, int type, struct FTW *f)
{
    char to[2 * EFS_MAX_PATH], from[2 * EFS_MAX_PATH];
    (void)f;
    snprintf(to, sizeof(to), "%s%s", lost, p + strlen(live));
    if (type == FTW_D) {
        MUST(mkdir(to, 0700) == 0);
    } else if (type == FTW_F) {
        snprintf(from, sizeof(from), "%s/%llu", kept, (unsigned long long)st->st_ino);
        copy_file(from, to); /* never synced: empty */
    }
    return 0;
}

static int row_apply(void *app, uint64_t index, uint64_t term, const uint8_t *cmd, uint32_t clen)
{
    struct host_group *g = app;
    struct efs_kv *kv = g->host->kv;
    uint8_t key[7], value[16];
    (void)term;
    MUST(efs_kv_lsm_apply_begin(kv) == EFS_OK);
    if (clen == 4)
        MUST(efs_kv_put(kv, cmd, 4, cmd, 4) == EFS_OK);
    host_kv_cursor(g->group, index, key, value);
    struct efs_kv_item cursor = {EFS_KV_PUT, key, sizeof(key), value, sizeof(value)};
    MUST(efs_kv_lsm_apply_end(kv, &cursor) == EFS_OK);
    return EFS_OK;
}

static uint32_t start_voters = 1; /* test_snap_offered_unsynced.c: a follower of 3 */

static unsigned barriers; /* calls of the core's snap_barrier */
static int fail_barrier;

static int counted_barrier(void *app)
{
    barriers++;
    return fail_barrier ? EFS_ERR_IO : host_snap_barrier(app);
}

static unsigned image_acks; /* replies that say "I hold the state at ROWS" */

static int no_send(void *net, const struct efs_raft_msg *m)
{
    (void)net;
    if (m->type == EFS_RAFT_MSG_SNAP_REP && m->success && m->vote_granted && m->match_index == ROWS)
        image_acks++;
    return EFS_OK;
}

static struct efs_raft_disk *start(struct efs_raft_host *h, const char *root)
{
    char kvdir[EFS_MAX_PATH + 32], logdir[EFS_MAX_PATH + 32];
    struct efs_kv_lsm_cfg kc = {.sync_mode = EFS_KV_LSM_SYNC};
    struct efs_raft_cfg cfg = {0};

    snprintf(kvdir, sizeof(kvdir), "%s/kv", root);
    snprintf(logdir, sizeof(logdir), "%s/log", root);
    mkdir(logdir, 0700);
    memset(h, 0, sizeof(*h));
    MUST(pthread_mutex_init(&h->snap_mu, NULL) == 0);
    snprintf(h->mdraft, sizeof(h->mdraft), "%s", logdir);
    MUST(kc.sync_mode == EFS_KV_LSM_SYNC); /* with NOSYNC efs_kv_lsm_sync_now syncs nothing */
    MUST((h->kv = efs_kv_lsm_open(kvdir, &kc)) != NULL);
    struct efs_raft_disk *d = efs_raft_disk_open(logdir, EFS_RAFT_DISK_SYNC);
    MUST(d != NULL);
    struct efs_raft_store *st = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    MUST(st != NULL);
    h->g[0].host = h;
    h->g[0].group = EFS_RAFT_GROUP_SHARD;
    h->g[0].hosted = 1;
    h->g[0].snap_fd = -1;
    cfg.n = (int)start_voters;
    cfg.voters = (1u << start_voters) - 1;
    cfg.election_ticks = 5;
    cfg.heartbeat_ticks = 1;
    cfg.boot_id = 1;
    cfg.rng_seed = 1;
    cfg.group = EFS_RAFT_GROUP_SHARD;
    cfg.store = st;
    cfg.store_ctx = st;
    cfg.send = no_send;
    cfg.apply = row_apply;
    cfg.app = &h->g[0];
    cfg.snap_open = host_snap_open;
    cfg.snap_read = host_snap_read;
    cfg.snap_close = host_snap_close;
    cfg.snap_barrier = counted_barrier;
    MUST((h->g[0].r = efs_raft_new(&cfg)) != NULL);
    return d;
}

static void stop(struct efs_raft_host *h, struct efs_raft_disk *d)
{
    if (h->g[0].snap_view)
        efs_kv_lsm_view_unpin(h->g[0].snap_view);
    efs_raft_free(h->g[0].r);
    efs_raft_disk_close(d);
    efs_kv_lsm_close(h->kv);
}

static void lead(struct efs_raft *r)
{
    for (int i = 0; i < 100 && efs_raft_role(r) != EFS_RAFT_LEADER; i++)
        MUST(efs_raft_tick(r) == EFS_OK);
    MUST(efs_raft_role(r) == EFS_RAFT_LEADER);
}

/* `passes` pump cycles' cut: rc[] gets the first and last answer; returns how many of the lines with `needle` were
 * logged. No export pass here: an export waits for the flusher, which the caller is holding. */
static unsigned cut_logged(struct efs_raft_host *h, unsigned passes, const char *needle, int *rc)
{
    char path[EFS_MAX_PATH + 16], line[256];
    unsigned said = 0;
    snprintf(path, sizeof(path), "%s/cut.err", base);
    int err = dup(2), out = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    MUST(err >= 0 && out >= 0 && dup2(out, 2) == 2);
    for (unsigned i = 0; i < passes; i++) {
        rc[i ? 1 : 0] = host_maybe_snapshot(h, 0);
    }
    MUST(dup2(err, 2) == 2);
    close(err);
    close(out);
    FILE *f = fopen(path, "r");
    MUST(f != NULL);
    while (fgets(line, sizeof(line), f))
        if (strstr(line, needle))
            said++;
    fclose(f);
    return said;
}

/* cut: 0 none, 1 inside the hold (the pump's order), 2 after the release, 3 inside the hold with the KV sync failing,
 * 4 inside the hold with the freeze refused, 5 as 3 with the freeze refused. Returns rows missing after the loss; *bad counts broken expectations. */
static unsigned scenario(int cut, unsigned *bad)
{
    static struct efs_raft_host h; /* large */
    uint64_t idx = 0, applied = 0;
    unsigned missing = 0;

    snprintf(live, sizeof(live), "%s/live%d", base, cut);
    snprintf(lost, sizeof(lost), "%s/lost%d", base, cut);
    snprintf(kept, sizeof(kept), "%s/kept%d", base, cut);
    MUST(mkdir(live, 0700) == 0 && mkdir(kept, 0700) == 0);
    struct efs_raft_disk *d = start(&h, live);
    lead(h.g[0].r);
    MUST(nftw(live, walk_base, 16, FTW_PHYS) == 0); /* a clean start: all of it durable */

    set_armed(1);
    MUST(efs_kv_lsm_sync_hold(h.kv) == EFS_OK);
    for (uint32_t i = 1; i <= ROWS; i++) {
        MUST(efs_raft_propose(h.g[0].r, (const uint8_t *)&i, 4, &idx) == EFS_OK);
        if ((cut == 4 || cut == 5) && i == ROWS / 2) /* half frozen, its flush held in the flusher's barrier */
            MUST(efs_kv_lsm_flush_nowait(h.kv) == EFS_OK);
    }
    if (cut == 4 || cut == 5)
        MUST(efs_kv_lsm_flush_nowait(h.kv) == EFS_ERR_BUSY); /* what host_snap_open will get */
    MUST(efs_raft_tick(h.g[0].r) == EFS_OK);
    MUST(efs_raft_applied(h.g[0].r) == idx);
    if (cut == 2)
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_OK);
    if (cut == 3 || cut == 5) {
        int rc[2];
        window_full = 1;
        set_fail(1);
        unsigned said = cut_logged(&h, 2, "kv wal sync failed, log not cut", rc);
        window_full = 0;
        printf("cut=%d: cut returned %d then %d, snap=%llu, lines logged=%u\n", cut, rc[0], rc[1],
               (unsigned long long)efs_raft_snap_index(h.g[0].r), said);
        /* 3: the export is queued, the barrier fails, the next cycle finds the export queued and does nothing.
         * 5: the refused freeze answers first; the barrier is never reached. */
        int first = cut == 3 ? EFS_ERR_IO : EFS_ERR_AGAIN, next = cut == 3 ? EFS_OK : EFS_ERR_AGAIN;
        if (rc[0] != first || rc[1] != next || efs_raft_snap_index(h.g[0].r) != 0 || said != (cut == 3 ? 1u : 0u))
            (*bad)++;
    } else if (cut == 4) {
        window_full = 1;
        MUST(host_maybe_snapshot(&h, 0) == EFS_ERR_AGAIN);
        window_full = 0;
        MUST(efs_raft_snap_index(h.g[0].r) == 0);
    } else if (cut) {
        window_full = 1;
        MUST(host_maybe_snapshot(&h, 0) == EFS_OK);
        window_full = 0;
        MUST(efs_raft_snap_index(h.g[0].r) == idx);
    }
    MUST(nftw(live, walk_lose, 16, FTW_PHYS) == 0); /* power goes here */
    set_armed(0);
    if (cut == 3 || cut == 5) /* the failure stays: the pump's release reports it */
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_ERR_IO);
    else if (cut != 2)
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_OK);
    set_fail(0);
    stop(&h, d);
    kept[0] = 0;

    d = start(&h, lost);
    uint64_t snap = efs_raft_snap_index(h.g[0].r);
    if ((cut == 3 || cut == 5) && snap != 0) /* a SNAP record reached the disk */
        (*bad)++;
    MUST(load_applied(&h, 0, &applied) == EFS_OK); /* as attach_group does */
    uint64_t cursor = applied;
    if (applied > 0)
        MUST(efs_raft_restore_applied(h.g[0].r, applied) == EFS_OK);
    lead(h.g[0].r);
    for (int i = 0; i < 4; i++)
        MUST(efs_raft_tick(h.g[0].r) == EFS_OK);
    for (uint32_t i = 1; i <= ROWS; i++) {
        uint8_t v[4];
        uint32_t n = sizeof(v);
        if (efs_kv_get(h.kv, (const uint8_t *)&i, 4, v, &n) != EFS_OK)
            missing++;
    }
    printf("cut=%d: after the loss kv cursor=%llu log snap=%llu member applied=%llu rows missing=%u of %u\n", cut,
           (unsigned long long)cursor, (unsigned long long)snap,
           (unsigned long long)efs_raft_applied(h.g[0].r), missing, ROWS);
    stop(&h, d);
    return missing;
}

/* The freeze refused over and over (its flush held in the flusher's barrier), then possible again. */
static void refused_then_queued(unsigned *bad)
{
    static struct efs_raft_host h; /* large */
    uint64_t idx = 0;
    int rc[2];

    snprintf(live, sizeof(live), "%s/live6", base);
    MUST(mkdir(live, 0700) == 0);
    kept[0] = 0;
    struct efs_raft_disk *d = start(&h, live);
    lead(h.g[0].r);
    set_armed(1);
    MUST(efs_kv_lsm_sync_hold(h.kv) == EFS_OK);
    for (uint32_t i = 1; i <= ROWS; i++) {
        MUST(efs_raft_propose(h.g[0].r, (const uint8_t *)&i, 4, &idx) == EFS_OK);
        if (i == ROWS / 2)
            MUST(efs_kv_lsm_flush_nowait(h.kv) == EFS_OK);
    }
    MUST(efs_raft_tick(h.g[0].r) == EFS_OK);
    MUST(efs_raft_applied(h.g[0].r) == idx);
    barriers = 0;
    window_full = 1;
    unsigned said = cut_logged(&h, 100, "raft-snap: kv store busy, no image started", rc);
    uint64_t snap = efs_raft_snap_index(h.g[0].r);
    printf("refused 100 passes: answers %d..%d, snap=%llu, barriers=%u, lines=%u\n", rc[0], rc[1],
           (unsigned long long)snap, barriers, said);
    if (rc[0] != EFS_ERR_AGAIN || rc[1] != EFS_ERR_AGAIN || snap != 0 || barriers != 0 || said != 1)
        (*bad)++;
    set_armed(0);
    int last = EFS_ERR_AGAIN;
    for (time_t end = time(NULL) + 30; last == EFS_ERR_AGAIN && time(NULL) < end; sched_yield())
        last = host_maybe_snapshot(&h, 0);
    window_full = 0;
    snap = efs_raft_snap_index(h.g[0].r);
    printf("then: answer %d, snap=%llu of %llu, barriers=%u\n", last, (unsigned long long)snap,
           (unsigned long long)idx, barriers);
    if (last != EFS_OK || snap != idx || barriers != 1)
        (*bad)++;
    MUST(efs_kv_lsm_sync_release(h.kv) == EFS_OK);
    h.gc_running = 1;
    host_snap_export_pass(&h);
    stop(&h, d);
}

/* The export queued (BUSY), then the barrier fails; later it works and the export has ended. */
static void queued_then_barrier_fails(unsigned *bad)
{
    static struct efs_raft_host h; /* large */
    uint64_t idx = 0;

    snprintf(live, sizeof(live), "%s/live7", base);
    MUST(mkdir(live, 0700) == 0);
    kept[0] = 0;
    struct efs_raft_disk *d = start(&h, live);
    lead(h.g[0].r);
    for (uint32_t i = 1; i <= ROWS; i++)
        MUST(efs_raft_propose(h.g[0].r, (const uint8_t *)&i, 4, &idx) == EFS_OK);
    MUST(efs_raft_tick(h.g[0].r) == EFS_OK);
    MUST(efs_raft_applied(h.g[0].r) == idx);
    window_full = 1;
    int first = EFS_ERR_AGAIN;
    fail_barrier = 1;
    for (time_t end = time(NULL) + 30; first == EFS_ERR_AGAIN && time(NULL) < end; sched_yield())
        first = host_maybe_snapshot(&h, 0);
    uint64_t snap = efs_raft_snap_index(h.g[0].r);
    int queued = h.g[0].snap_exporting;
    printf("barrier fails: answer %d, snap=%llu, export queued=%d\n", first, (unsigned long long)snap, queued);
    if (first != EFS_ERR_IO || snap != 0 || !queued)
        (*bad)++;
    h.gc_running = 1;
    host_snap_export_pass(&h);
    fail_barrier = 0;
    int then = host_maybe_snapshot(&h, 0);
    window_full = 0;
    snap = efs_raft_snap_index(h.g[0].r);
    printf("works again: answer %d, snap=%llu of %llu, file ready=%d for %llu\n", then, (unsigned long long)snap,
           (unsigned long long)idx, h.g[0].snap_ready, (unsigned long long)h.g[0].snap_incl);
    if (then != EFS_OK || snap != idx || !h.g[0].snap_ready || h.g[0].snap_incl != idx)
        (*bad)++;
    stop(&h, d);
}

/* Stop after the durable cut but before the queued image can be published.
 * Reopen on the same disk and serve a new image from the applied state. */
static void stop_queued_export(void)
{
    static struct efs_raft_host h;
    uint64_t idx = 0, applied = 0, bytes = 0;
    void *handle = NULL;
    snprintf(live, sizeof(live), "%s/stop-export", base);
    MUST(mkdir(live, 0700) == 0);
    kept[0] = 0;
    struct efs_raft_disk *d = start(&h, live);
    lead(h.g[0].r);
    for (uint32_t i = 1; i <= ROWS; i++)
        MUST(efs_raft_propose(h.g[0].r, (const uint8_t *)&i, 4, &idx) == EFS_OK);
    MUST(efs_raft_tick(h.g[0].r) == EFS_OK);
    MUST(efs_raft_applied(h.g[0].r) == idx);
    int rc = EFS_ERR_AGAIN;
    for (time_t end = time(NULL) + 30; rc == EFS_ERR_AGAIN && time(NULL) < end; sched_yield())
        rc = efs_raft_snapshot(h.g[0].r);
    MUST(rc == EFS_OK && efs_raft_snap_index(h.g[0].r) == idx && h.g[0].snap_exporting);
    h.gc_running = 1;
    h.stopping = 1;
    host_snap_export_pass(&h);
    MUST(!h.g[0].snap_view && !h.g[0].snap_ready && !h.g[0].snap_exporting);
    MUST(access(h.g[0].snap_path, F_OK) == -1 && errno == ENOENT);
    stop(&h, d);

    d = start(&h, live);
    MUST(efs_raft_snap_index(h.g[0].r) == idx);
    MUST(load_applied(&h, 0, &applied) == EFS_OK && applied == idx);
    MUST(efs_raft_restore_applied(h.g[0].r, applied) == EFS_OK);
    for (uint32_t i = 1; i <= ROWS; i++) {
        uint32_t v = 0, n = sizeof(v);
        MUST(efs_kv_get(h.kv, (const uint8_t *)&i, 4, (uint8_t *)&v, &n) == EFS_OK && n == 4 && v == i);
    }
    MUST(host_snap_open(&h.g[0], idx, &handle, &bytes) == EFS_ERR_BUSY);
    h.gc_running = 1;
    host_snap_export_pass(&h);
    MUST(host_snap_open(&h.g[0], idx, &handle, &bytes) == EFS_OK && bytes > 0);
    host_snap_close(handle);
    close(h.g[0].snap_fd);
    h.g[0].snap_fd = -1;
    stop(&h, d);
    printf("stopped export: recovered %u rows at cut %llu, rebuilt image\n", ROWS, (unsigned long long)idx);
}

int main(void)
{
    main_thread = pthread_self();
    efs_test_path(base, sizeof(base), "snapcut-XXXXXX");
    MUST(efs_test_mkdtemp(base) != NULL);
    unsigned bad = 0;
    unsigned none = scenario(0, &bad), after = scenario(2, &bad);
    MUST(none == 0 && after == 0); /* the loss model and the log replay are sound */
    unsigned inside = scenario(1, &bad), busy = scenario(4, &bad), failed = scenario(3, &bad), both = scenario(5, &bad);
    refused_then_queued(&bad);
    queued_then_barrier_fails(&bad);
    stop_queued_export();
    if (inside || busy || failed || both || bad) {
        printf("FAIL: applied rows gone with nothing reporting it: pump order %u, freeze refused %u, sync failing %u,"
               " both %u; %u broken expectations (files under %s)\n", inside, busy, failed, both, bad, base);
        return 1;
    }
    printf("PASS\n");
    return 0;
}
