/* A log cut while the KV WAL's barrier is still owed: host_maybe_snapshot() runs under the pump's KV WAL hold and
 * cuts at last_applied. Power loss between the durable SNAP record and the pump's release must not lose applied rows.
 *
 * Real raft_host.c (compiled in, for host_maybe_snapshot, host_snap_open, host_kv_cursor, load_applied), real
 * raft_disk, real LSM store, one voter. The power loss is a copy of the directory in which every file holds only what
 * an fsync/fdatasync had made durable (names are assumed durable). The flusher thread's barriers are held during the
 * window: a flush that has not finished yet. The attach lines that restore the applied index are repeated here.
 * Controls: the same loss with no cut, and with the cut after the barrier. Last arm: the KV WAL's fdatasync fails
 * at the cut, so no SNAP record may be written and the rows come back from the log. */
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

static int no_send(void *net, const struct efs_raft_msg *m) { (void)net; (void)m; return EFS_OK; }

static struct efs_raft_disk *start(struct efs_raft_host *h, const char *root)
{
    char kvdir[EFS_MAX_PATH + 32], logdir[EFS_MAX_PATH + 32];
    struct efs_kv_lsm_cfg kc = {0};
    struct efs_raft_cfg cfg = {0};

    snprintf(kvdir, sizeof(kvdir), "%s/kv", root);
    snprintf(logdir, sizeof(logdir), "%s/log", root);
    mkdir(logdir, 0700);
    memset(h, 0, sizeof(*h));
    MUST(pthread_mutex_init(&h->snap_mu, NULL) == 0);
    snprintf(h->mdraft, sizeof(h->mdraft), "%s", logdir);
    MUST((h->kv = efs_kv_lsm_open(kvdir, &kc)) != NULL);
    struct efs_raft_disk *d = efs_raft_disk_open(logdir, EFS_RAFT_DISK_SYNC);
    MUST(d != NULL);
    struct efs_raft_store *st = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    MUST(st != NULL);
    h->g[0].host = h;
    h->g[0].group = EFS_RAFT_GROUP_SHARD;
    h->g[0].hosted = 1;
    h->g[0].snap_fd = -1;
    cfg.n = 1;
    cfg.voters = 1;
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

/* cut: 0 none, 1 inside the hold (the pump's order), 2 after the release, 3 inside the hold with the KV sync failing.
 * Returns rows missing after the loss. */
static unsigned scenario(int cut)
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
    for (uint32_t i = 1; i <= ROWS; i++)
        MUST(efs_raft_propose(h.g[0].r, (const uint8_t *)&i, 4, &idx) == EFS_OK);
    MUST(efs_raft_tick(h.g[0].r) == EFS_OK);
    MUST(efs_raft_applied(h.g[0].r) == idx);
    if (cut == 2)
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_OK);
    if (cut == 3) {
        window_full = 1;
        set_fail(1);
        MUST(host_maybe_snapshot(&h, 0) == EFS_ERR_IO);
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
    if (cut == 3) /* the failure stays: the pump's release reports it */
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_ERR_IO);
    else if (cut != 2)
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_OK);
    set_fail(0);
    stop(&h, d);
    kept[0] = 0;

    d = start(&h, lost);
    uint64_t snap = efs_raft_snap_index(h.g[0].r);
    MUST(cut != 3 || snap == 0); /* no SNAP record reached the disk */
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

int main(void)
{
    main_thread = pthread_self();
    efs_test_path(base, sizeof(base), "snapcut-XXXXXX");
    MUST(efs_test_mkdtemp(base) != NULL);
    unsigned none = scenario(0), after = scenario(2), inside = scenario(1);
    MUST(none == 0 && after == 0); /* the loss model and the log replay are sound */
    if (inside) {
        printf("FAIL: the cut outran the KV WAL: %u applied rows are gone and nothing reports it (files under %s)\n",
               inside, base);
        return 1;
    }
    MUST(scenario(3) == 0);
    printf("PASS\n");
    return 0;
}
