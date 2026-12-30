/* Three voters of one group, one member's KV WAL fails for good: what the leader then sends it, whether the other two
 * go on, and whether it catches up after a restart on a sound WAL.
 *
 * Real: raft_host.c compiled in (host_halt_marked_groups as the pump calls it, host_apply's refusal of a halted group,
 * host_snap_barrier, host_snap_open/read/chunk, the export and import passes, host_snap_import_pump, load_applied),
 * raft.c, raft_disk, the LSM store in EFS_KV_LSM_SYNC.
 * Stands in for: an in-process router and tick loop for host_pump and its senders (no wall clock, no K367 probe);
 * healthy_apply() for host_apply's scope; start() for attach_replica; a log_floor above the peer for 512 MiB of log
 * written since (EFS_RAFT_SNAP_BYTES).
 *
 * ./test_wal_failed_three          the failed member a follower, then the leader, inside the log window; then the
 *                                  start side: a cut on a no-op entry restarts and serves, a member restarted after an
 *                                  installed image serves, and a store whose cursor is below its log's snapshot point
 *                                  (applied.N left at it) does not serve until an image has repaired it
 * ./test_wal_failed_three image    the failed follower is left below the floor: images must not come every heartbeat */
#include "../src/server/raft_host.c"
#include "efs/kv_lsm.h"
#include "test_tmpdir.h"

#define MUST(c) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); exit(2); } } while (0)
#define HB 10u      /* ticks per heartbeat */
#define QSIZE 4096u

static char base[EFS_TEST_PATH];
static int fail_member = -1; /* 0..2: that member's KV fdatasync fails */

static int barrier(int fd, int (*real)(int))
{
    char link[64], path[EFS_MAX_PATH] = {0}, part[32];
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    if (fail_member >= 0 && readlink(link, path, sizeof(path) - 1) > 0) {
        snprintf(part, sizeof(part), "/m%d/kv/", fail_member);
        if (strstr(path, part)) {
            errno = EIO;
            return -1;
        }
    }
    return real(fd);
}
int __real_fsync(int);
int __real_fdatasync(int);
int __wrap_fsync(int fd) { return barrier(fd, __real_fsync); }
int __wrap_fdatasync(int fd) { return barrier(fd, __real_fdatasync); }

struct member {
    struct efs_raft_host *h;
    struct efsd_server server; /* Each import checks its receiving member's mode. */
    struct efs_raft_disk *disk;
    struct efs_raft_store st; /* a copy of the disk store, for log_floor */
    uint64_t boot;
    int id;
};
static struct member m[3];
static uint64_t floor_at;                    /* nonzero: every member's log floor */
static uint64_t (*real_floor)(void *);
static uint64_t forced_floor(void *ctx) { return floor_at ? floor_at : real_floor(ctx); }

/* the router: what was sent in one tick is delivered in the next */
static struct efs_raft_msg *q;
static unsigned qhead, qtail;
static int watch = -1;                        /* count what is sent to this member */
static uint64_t sent_n[32], sent_bytes[32];

static int route_send(void *net, const struct efs_raft_msg *msg)
{
    (void)net;
    MUST(qtail - qhead < QSIZE);
    struct efs_raft_msg *c = &q[qtail++ % QSIZE];
    *c = *msg;
    c->wire = NULL;
    for (uint32_t i = 0; i < c->nentries; i++) {
        uint8_t *p = malloc(c->entries[i].clen ? c->entries[i].clen : 1);
        MUST(p != NULL);
        if (c->entries[i].clen)
            memcpy(p, msg->entries[i].cmd, c->entries[i].clen);
        c->entries[i].cmd = p;
        if (msg->to == watch)
            sent_bytes[msg->type] += c->entries[i].clen;
    }
    if (msg->to == watch)
        sent_n[msg->type]++;
    return EFS_OK;
}

/* command v adds one inode row of the group, so that the group's image carries it */
static uint32_t row_key(uint32_t v, uint8_t *key)
{
    static uint32_t shard;
    uint32_t len = 0;
    while (efs_raft_shard_group(shard) != EFS_RAFT_GROUP_SHARD)
        shard++;
    MUST(efs_kv_key_inode(shard, 1000u + v, key, &len) == EFS_OK);
    return len;
}

static int member_apply(void *app, uint64_t index, uint64_t term, const uint8_t *cmd, uint32_t clen)
{
    struct host_group *g = app;
    struct efs_kv *kv = g->host->kv;
    uint8_t key[7], value[16];

    /* a halted group or one that imports: the host's own refusal */
    if (g->incompatible || g->import_block || g->import_dirty)
        return host_apply(app, index, term, cmd, clen);
    int rc = efs_kv_lsm_apply_begin(kv);
    if (rc != EFS_OK)
        return rc;
    if (clen == 4) {
        uint8_t row[64];
        uint32_t v;
        memcpy(&v, cmd, 4);
        uint32_t len = row_key(v >> 8, row);
        MUST(efs_kv_put(kv, row, len, cmd, 4) == EFS_OK);
    }
    host_kv_cursor(g->group, index, key, value);
    struct efs_kv_item cursor = {EFS_KV_PUT, key, sizeof(key), value, sizeof(value)};
    return efs_kv_lsm_apply_end(kv, &cursor);
}

static void start(int i)
{
    struct member *x = &m[i];
    char root[EFS_TEST_PATH + 8], kvdir[EFS_TEST_PATH + 16], logdir[EFS_TEST_PATH + 16];
    struct efs_kv_lsm_cfg kc = {.sync_mode = EFS_KV_LSM_SYNC};
    struct efs_raft_cfg cfg = {0};

    snprintf(root, sizeof(root), "%s/m%d", base, i);
    snprintf(kvdir, sizeof(kvdir), "%s/kv", root);
    snprintf(logdir, sizeof(logdir), "%s/log", root);
    mkdir(root, 0700);
    mkdir(logdir, 0700);
    struct efs_raft_host *h = calloc(1, sizeof(*h));
    MUST(h != NULL);
    x->server.member_mode = EFS_MEMBER_MODE_FULL;
    h->s = &x->server;
    x->h = h;
    x->id = i;
    x->boot++;
    MUST(pthread_mutex_init(&h->snap_mu, NULL) == 0 && pthread_mutex_init(&h->mu, NULL) == 0);
    group_view_init(&h->gv);
    h->pump_efd = -1;
    h->gc_running = 1;
    h->raft_id = i;
    snprintf(h->mdraft, sizeof(h->mdraft), "%s", logdir);
    MUST((h->kv = efs_kv_lsm_open(kvdir, &kc)) != NULL);
    MUST((x->disk = efs_raft_disk_open(logdir, EFS_RAFT_DISK_SYNC)) != NULL);
    struct efs_raft_store *st = efs_raft_disk_group(x->disk, EFS_RAFT_GROUP_SHARD);
    MUST(st != NULL);
    x->st = *st;
    real_floor = st->log_floor;
    x->st.log_floor = forced_floor;
    for (int g = 0; g < HOST_NGROUPS; g++) {
        h->g[g].host = h;
        h->g[g].group = (uint8_t)g;
        h->g[g].part_fd = h->g[g].snap_fd = -1;
    }
    h->g[0].group = EFS_RAFT_GROUP_SHARD;
    h->g[0].hosted = 1;
    cfg.id = i;
    cfg.n = 3;
    cfg.voters = 7;
    cfg.election_ticks = 5 * HB;
    cfg.heartbeat_ticks = HB;
    cfg.boot_id = x->boot;
    cfg.rng_seed = (uint64_t)i + 1;
    cfg.group = EFS_RAFT_GROUP_SHARD;
    cfg.store = &x->st;
    cfg.store_ctx = st;
    cfg.send = route_send;
    cfg.apply = member_apply;
    cfg.app = &h->g[0];
    cfg.snap_open = host_snap_open;
    cfg.snap_read = host_snap_read;
    cfg.snap_close = host_snap_close;
    cfg.snap_chunk = host_snap_chunk;
    cfg.snap_barrier = host_snap_barrier;
    MUST((h->g[0].r = efs_raft_new(&cfg)) != NULL);
    uint64_t applied = 0;
    MUST(load_applied(h, 0, &applied) == EFS_OK);
    MUST(efs_raft_restore_applied(h->g[0].r, applied) == EFS_OK);
    MUST(snap_import_mark_load(h, &h->g[0]) == EFS_OK);
}

static void stop(int i)
{
    struct efs_raft_host *h = m[i].h;
    if (h->g[0].snap_view)
        efs_kv_lsm_view_unpin(h->g[0].snap_view);
    if (h->g[0].snap_fd >= 0)
        close(h->g[0].snap_fd);
    efs_raft_free(h->g[0].r);
    efs_raft_disk_close(m[i].disk);
    efs_kv_lsm_close(h->kv);
    free(h);
    m[i].h = NULL;
}

static struct efs_raft *R(int i) { return m[i].h->g[0].r; }
static int halted(int i) { return m[i].h->g[0].incompatible; }

static void tick_without(int gone) /* gone: a stopped member, -1 none */
{
    for (int i = 0; i < 3; i++)
        if (i != gone)
            (void)efs_raft_tick(R(i));
    for (unsigned end = qtail; qhead != end; qhead++) {
        struct efs_raft_msg *c = &q[qhead % QSIZE];
        if (c->to != gone)
            (void)efs_raft_recv(R(c->to), c);
        for (uint32_t i = 0; i < c->nentries; i++)
            free((void *)c->entries[i].cmd);
    }
    for (int i = 0; i < 3; i++) {
        if (i == gone)
            continue;
        host_halt_marked_groups(m[i].h);
        MUST(host_maybe_snapshot(m[i].h, 0) != EFS_ERR_INVAL); /* cuts when the core asks for an image */
        host_snap_import_pump(m[i].h);
        host_snap_export_pass(m[i].h);
        host_snap_import_pass(m[i].h);
    }
}

static void tick(void) { tick_without(-1); }

/* efs_raft_snapshot, retried while the host answers AGAIN (KV flush or an earlier export still running; the tick runs
 * the export pass). gone: a stopped member, -1 none. */
static int cut(int i, int gone)
{
    int rc;
    for (time_t end = time(NULL) + 30; (rc = efs_raft_snapshot(R(i))) == EFS_ERR_AGAIN && time(NULL) < end;)
        tick_without(gone);
    return rc;
}

static int leader(void)
{
    for (int i = 0; i < 3; i++)
        if (efs_raft_role(R(i)) == EFS_RAFT_LEADER && !halted(i))
            return i;
    return -1;
}

static int elect(void)
{
    for (int n = 0; n < 200 * (int)HB && leader() < 0; n++)
        tick();
    MUST(leader() >= 0);
    return leader();
}

static uint32_t next_row;
static int propose_to(int l)
{
    uint8_t cmd[4];
    uint64_t ix;
    uint32_t v = ++next_row << 8 | 0x80; /* first byte 0x80: never a configuration command */
    memcpy(cmd, &v, 4);
    return efs_raft_propose(R(l), cmd, 4, &ix) == EFS_OK;
}

static int propose(void) { return leader() >= 0 && propose_to(leader()); }

static void beats(unsigned n)
{
    for (unsigned i = 0; i < n * HB; i++)
        tick();
}

static void count_from(int victim)
{
    watch = victim;
    memset(sent_n, 0, sizeof(sent_n));
    memset(sent_bytes, 0, sizeof(sent_bytes));
}

static void counted(const char *what, unsigned window)
{
    printf("  %s, %u heartbeats: AppendEntries %llu (%llu entry bytes), InstallSnapshot %llu (%llu bytes)\n", what,
           window, (unsigned long long)sent_n[EFS_RAFT_MSG_AE_REQ], (unsigned long long)sent_bytes[EFS_RAFT_MSG_AE_REQ],
           (unsigned long long)sent_n[EFS_RAFT_MSG_SNAP_REQ],
           (unsigned long long)sent_bytes[EFS_RAFT_MSG_SNAP_REQ]);
    watch = -1;
}

static int dirty(int i) { return __atomic_load_n(&m[i].h->g[0].import_dirty, __ATOMIC_ACQUIRE); }

static uint64_t kv_cursor(int i)
{
    uint8_t key[7], value[16], got[16];
    uint32_t len = sizeof(got);
    host_kv_cursor(EFS_RAFT_GROUP_SHARD, 0, key, value);
    return efs_kv_get(m[i].h->kv, key, sizeof(key), got, &len) == EFS_OK && len == 16 ? rd64be(got) : 0;
}

static int has_row(int i, uint32_t v)
{
    uint8_t key[64], got[64];
    uint32_t len = sizeof(got), klen = row_key(v, key);
    return efs_kv_get(m[i].h->kv, key, klen, got, &len) == EFS_OK;
}

static int cluster_start(void)
{
    efs_test_path(base, sizeof(base), "efs-wal3-XXXXXX");
    MUST(efs_test_mkdtemp(base));
    qhead = qtail = 0;
    floor_at = 0;
    for (int i = 0; i < 3; i++) {
        m[i].boot = 0;
        start(i);
    }
    return elect();
}

static void cluster_stop(void)
{
    for (int i = 0; i < 3; i++)
        stop(i);
    for (unsigned end = qtail; qhead != end; qhead++)
        for (uint32_t i = 0; i < q[qhead % QSIZE].nentries; i++)
            free((void *)q[qhead % QSIZE].entries[i].cmd);
}

static int failures; /* the start-side arms all run before the verdict */

static void verdict(const char *name, int bad)
{
    cluster_stop();
    if (bad) {
        printf("FAIL %s (files under %s)\n", name, base);
        failures++;
    }
}

/* one member halted, then one of the other two is gone: does the group still take writes? */
static void second_loss_arm(int lose_leader, int full) /* full: the halted member is at its unapplied-log bound */
{
    int l = cluster_start(), h = (l + 1) % 3, gone = lose_leader ? l : (l + 2) % 3, now = -1;
    fail_member = h;
    (void)propose();
    beats(30);
    MUST(halted(h));
    if (full) {
        efs_raft_set_max_unapplied(R(h), 2u * EFS_RAFT_AE_MAX);
        for (unsigned i = 0; i < 6u * EFS_RAFT_AE_MAX; i++) {
            MUST(propose());
            tick();
        }
        beats(10);
    }
    for (unsigned t = 0; t < 40u * HB; t++) {
        tick_without(gone);
        if (t % HB == 0) {
            now = -1;
            for (int i = 0; i < 3; i++)
                if (i != gone && efs_raft_role(R(i)) == EFS_RAFT_LEADER)
                    now = i;
            if (now >= 0)
                (void)propose_to(now);
        }
    }
    uint64_t at = now >= 0 ? efs_raft_applied(R(now)) : 0;
    for (unsigned t = 0; t < 10u * HB; t++) {
        tick_without(gone);
        if (t % HB == 0 && now >= 0)
            (void)propose_to(now);
    }
    int takes = now >= 0 && efs_raft_applied(R(now)) > at;
    printf("second loss (%s%s): the leader after it %d, writes go on %d\n", lose_leader ? "the leader" : "a follower",
           full ? ", halted member at its bound" : "", now >= 0, takes);
    fail_member = -1;
    verdict("second loss", takes != !full);
}

/* a cut whose last applied entry is the election's no-op: the apply writes no cursor for it */
static void noop_arm(void)
{
    int l = cluster_start(), f = (l + 1) % 3;
    beats(5);
    MUST(cut(f, -1) == EFS_OK);
    uint64_t snap = efs_raft_snap_index(R(f));
    MUST(snap > 0);
    stop(f);
    start(f);
    printf("noop: cut at %llu, restarted: cursor %llu, refused %d\n", (unsigned long long)snap,
           (unsigned long long)kv_cursor(f), dirty(f));
    verdict("noop", dirty(f) || kv_cursor(f) < snap);
}

/* a member that was away, got an image, and restarts again */
static void install_arm(void)
{
    int l = cluster_start(), f = (l + 1) % 3, bad = 0;
    stop(f);
    for (int i = 0; i < 20; i++) {
        MUST(propose_to(l));
        for (unsigned t = 0; t < HB; t++)
            tick_without(f);
    }
    MUST(cut(l, f) == EFS_OK);
    floor_at = efs_raft_snap_index(R(l)) + 1;
    start(f);
    for (int n = 0; n < 400 * (int)HB && efs_raft_applied(R(f)) < efs_raft_applied(R(l)); n++)
        tick();
    beats(5);
    uint64_t snap = efs_raft_snap_index(R(f));
    MUST(snap > 0 && !dirty(f));
    stop(f);
    start(f);
    printf("install: image at %llu installed, restarted: cursor %llu, refused %d\n", (unsigned long long)snap,
           (unsigned long long)kv_cursor(f), dirty(f));
    bad = dirty(f) || kv_cursor(f) < snap;
    verdict("install", bad);
}

static void behind_arm(int quiet) /* quiet: nothing is proposed after the restart */
{
    int l = cluster_start(), f = (l + 1) % 3, bad = 0;
    for (int i = 0; i < 20; i++) {
        MUST(propose());
        beats(1);
    }
    beats(5);
    uint32_t last = next_row;
    MUST(has_row(f, last) && cut(f, -1) == EFS_OK);
    uint64_t snap = efs_raft_snap_index(R(f));
    /* the store as a loss would leave it: the rows' last one and the cursor gone, applied.N still at the record */
    uint8_t row[64], key[7], value[16];
    uint32_t rlen = row_key(last, row);
    MUST(efs_kv_del(m[f].h->kv, row, rlen) == EFS_OK);
    host_kv_cursor(EFS_RAFT_GROUP_SHARD, 0, key, value);
    MUST(efs_kv_put(m[f].h->kv, key, sizeof(key), value, sizeof(value)) == EFS_OK);
    MUST(efs_kv_lsm_sync_now(m[f].h->kv) == EFS_OK);
    char path[EFS_MAX_PATH];
    uint8_t be[8];
    applied_path(m[f].h, EFS_RAFT_GROUP_SHARD, path, sizeof(path));
    wr64be(be, snap);
    int fd = open(path, O_CREAT | O_TRUNC | O_WRONLY, 0600);
    MUST(fd >= 0 && write(fd, be, sizeof(be)) == sizeof(be) && close(fd) == 0);
    stop(f);
    start(f);
    int refused = dirty(f);
    printf("behind: record at %llu, cursor 0, restarted: refused %d\n", (unsigned long long)snap, refused);
    bad = !refused;
    /* an image repairs it: the leader has one at or above the member's record */
    for (int i = 0; i < (quiet ? 0 : 10); i++) {
        MUST(propose());
        beats(1);
    }
    for (int n = 0; n < 400 * (int)HB && (dirty(f) || !has_row(f, last)); n++)
        tick();
    printf("behind%s: after the leader's image: refused %d, the lost row %d, cursor %llu\n", quiet ? " (quiet)" : "", dirty(f), has_row(f, last),
           (unsigned long long)kv_cursor(f));
    bad |= dirty(f) || !has_row(f, last);
    verdict(quiet ? "behind (quiet)" : "behind", bad);
}

#define W 200u /* heartbeats in a window: 10 s on the host */

static void arm(const char *name, int fail_leader, int image)
{
    int bad = 0;
    efs_test_path(base, sizeof(base), "efs-wal3-XXXXXX");
    MUST(efs_test_mkdtemp(base));
    qhead = qtail = 0;
    floor_at = 0;
    for (int i = 0; i < 3; i++) {
        m[i].boot = 0;
        start(i);
    }
    int l = elect(), victim = fail_leader ? l : (l + 1) % 3;
    for (int i = 0; i < 10; i++) {
        MUST(propose());
        beats(1);
    }
    beats(5);
    printf("%s: member %d fails (%s), image regime %d\n", name, victim, fail_leader ? "leader" : "follower", image);
    fail_member = victim;
    (void)propose();
    beats(30);
    l = leader();
    MUST(l >= 0 && l != victim && halted(victim) && efs_raft_role(R(victim)) != EFS_RAFT_LEADER);
    uint64_t frozen = efs_raft_applied(R(victim)), from = efs_raft_applied(R(l));

    if (image) {
        /* the halted member stops taking entries at its unapplied bound; the leader cuts past it */
        efs_raft_set_max_unapplied(R(victim), 2u * EFS_RAFT_AE_MAX);
        for (unsigned i = 0; i < 6u * EFS_RAFT_AE_MAX; i++) {
            MUST(propose());
            tick();
        }
        beats(10);
        MUST(cut(l, -1) == EFS_OK);
        floor_at = efs_raft_snap_index(R(l)) + 1;
        beats(40);
        count_from(victim);
        beats(W);
        unsigned images = (unsigned)sent_n[EFS_RAFT_MSG_SNAP_REQ];
        counted("below the floor", W);
        if (images > W / 20u + 5u) {
            printf("FAIL %u images in %u heartbeats to a member that cannot take one\n", images, W);
            bad = 1;
        }
    } else {
        count_from(victim);
        for (unsigned i = 0; i < W; i++) {
            MUST(propose());
            beats(1);
        }
        counted("one proposal a heartbeat", W);
        if (sent_n[EFS_RAFT_MSG_SNAP_REQ])
            bad = 1;
        count_from(victim);
        beats(W);
        counted("quiet", W);
        if (sent_n[EFS_RAFT_MSG_SNAP_REQ])
            bad = 1;
    }
    l = leader();
    MUST(l >= 0);
    uint64_t now = efs_raft_applied(R(l));
    printf("  the others: applied %llu -> %llu; halted member stayed at %llu\n", (unsigned long long)from,
           (unsigned long long)now, (unsigned long long)frozen);
    if (now <= from || efs_raft_applied(R(victim)) != frozen)
        bad = 1;

    stop(victim);
    fail_member = -1;
    count_from(victim);
    start(victim);
    for (int n = 0; n < 400 * (int)HB && efs_raft_applied(R(victim)) < now; n++)
        tick();
    printf("  restarted with a sound WAL: applied %llu of %llu, images sent %llu\n",
           (unsigned long long)efs_raft_applied(R(victim)), (unsigned long long)now,
           (unsigned long long)sent_n[EFS_RAFT_MSG_SNAP_REQ]);
    watch = -1;
    if (efs_raft_applied(R(victim)) < now || halted(victim))
        bad = 1;
    for (int i = 0; i < 3; i++)
        stop(i);
    for (unsigned end = qtail; qhead != end; qhead++)
        for (uint32_t i = 0; i < q[qhead % QSIZE].nentries; i++)
            free((void *)q[qhead % QSIZE].entries[i].cmd);
    if (bad) {
        printf("FAIL %s (files under %s)\n", name, base);
        exit(1);
    }
}

int main(int argc, char **argv)
{
    q = calloc(QSIZE, sizeof(*q));
    MUST(q != NULL);
    if (argc > 1 && !strcmp(argv[1], "image"))
        arm("image", 0, 1);
    else {
        arm("follower", 0, 0);
        arm("leader", 1, 0);
        noop_arm();
        install_arm();
        behind_arm(0);
        behind_arm(1);
        for (int k = 0; k < 4; k++)
            second_loss_arm(k & 1, k >> 1);
        if (failures)
            return 1;
    }
    puts("PASS a member with a failed KV WAL: the others go on, and it catches up after a restart");
    return 0;
}
