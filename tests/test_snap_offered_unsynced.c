/* The second path of the log cut (raft.c, on_snap_req "already applied"): an InstallSnapshot offered to a follower at
 * snap_idx < incl <= last_applied makes it save a SNAP record at incl while the pump still holds the KV WAL's fsync, so
 * the core asks cfg.snap_barrier (host_snap_barrier) first. With the KV's fdatasync failing: no record, no success
 * answer, one line over two offers, and the rows come back from the log.
 *
 * Real, beyond test_snap_cut_unsynced.c (whose power-loss shim and stand-ins this includes): drain_inbox, the wire
 * decode, efs_raft_recv_batch, on_snap_req, snap_installed; a follower of three voters.
 * Stands in for: the handler that fills h->inbox; the leader (node 1), whose frames are built here; host_pump's hold
 * and release; host_receive_persist (cfg.recv_persist is unset, so the receive keeps h->mu). */
#define main cut_main
#include "test_snap_cut_unsynced.c"
#undef main

static void offer(struct efs_raft_host *h, const struct efs_raft_msg *m)
{
    static uint8_t buf[64 * 1024];
    uint32_t len = 0;
    MUST(efs_wire_raft_encode(m, buf, sizeof(buf), &len) == EFS_OK);
    MUST((h->inbox[h->inbox_n].buf = malloc(len)) != NULL);
    memcpy(h->inbox[h->inbox_n].buf, buf, len);
    h->inbox[h->inbox_n].len = len;
    h->inbox_bytes += len;
    h->inbox_n++;
}

static struct efs_raft_msg from_leader(uint8_t type)
{
    struct efs_raft_msg m = {0};
    m.type = type;
    m.group = EFS_RAFT_GROUP_SHARD;
    m.from = 1;
    m.to = 0;
    m.term = 1;
    m.boot_id = 1;
    return m;
}

static void drain(struct efs_raft_host *h)
{
    pthread_mutex_lock(&h->mu);
    drain_inbox(h);
    pthread_mutex_unlock(&h->mu);
}

/* image: 0 none, 1 offered under the same hold as the applies (one drain), 2 offered after the release, 3 offered twice
 * under the hold with the KV sync failing. */
static unsigned offered(int image, unsigned *bad)
{
    static struct efs_raft_host h; /* large */
    static struct efsd_server server = {.member_mode = EFS_MEMBER_MODE_FULL};
    static uint32_t cmd[ROWS];
    uint64_t applied = 0;
    unsigned missing = 0;

    snprintf(live, sizeof(live), "%s/live%d", base, image);
    snprintf(lost, sizeof(lost), "%s/lost%d", base, image);
    snprintf(kept, sizeof(kept), "%s/kept%d", base, image);
    MUST(mkdir(live, 0700) == 0 && mkdir(kept, 0700) == 0);
    struct efs_raft_disk *d = start(&h, live);
    h.s = &server; /* drain_inbox checks this member's mode after decoding. */
    MUST(pthread_mutex_init(&h.mu, NULL) == 0 && pthread_mutex_init(&h.inbox_mu, NULL) == 0);
    MUST(nftw(live, walk_base, 16, FTW_PHYS) == 0);

    struct efs_raft_msg ae = from_leader(EFS_RAFT_MSG_AE_REQ);
    ae.leader_commit = ROWS;
    ae.nentries = ROWS;
    for (uint32_t i = 0; i < ROWS; i++) {
        cmd[i] = i + 1;
        ae.entries[i] = (struct efs_raft_entry){1, 4, (const uint8_t *)&cmd[i]};
    }
    struct efs_raft_msg snap = from_leader(EFS_RAFT_MSG_SNAP_REQ);
    snap.last_log_index = ROWS; /* incl */
    snap.last_log_term = 1;
    snap.leader_commit = ROWS;

    set_armed(1);
    MUST(efs_kv_lsm_sync_hold(h.kv) == EFS_OK);
    offer(&h, &ae);
    if (image == 1)
        offer(&h, &snap);
    if (image == 3) {
        char path[EFS_MAX_PATH + 16], line[256];
        unsigned said = 0;
        offer(&h, &snap);
        offer(&h, &snap);
        snprintf(path, sizeof(path), "%s/offer.err", base);
        int err = dup(2), out = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        MUST(err >= 0 && out >= 0 && dup2(out, 2) == 2);
        set_fail(1);
        drain(&h);
        MUST(dup2(err, 2) == 2);
        close(err);
        close(out);
        FILE *f = fopen(path, "r");
        MUST(f != NULL);
        while (fgets(line, sizeof(line), f))
            if (strstr(line, "kv wal sync failed, log not cut"))
                said++;
        fclose(f);
        printf("image=3: lines logged=%u\n", said);
        if (said != 1)
            (*bad)++;
    } else
        drain(&h);
    MUST(efs_raft_applied(h.g[0].r) == ROWS);
    if (image == 2) {
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_OK);
        offer(&h, &snap);
        drain(&h);
    }
    printf("image=%d: before the loss log snap=%llu, image acks=%u\n", image,
           (unsigned long long)efs_raft_snap_index(h.g[0].r), image_acks);
    /* an offer is answered with success exactly when its record was written */
    unsigned want = image == 1 || image == 2;
    if (image_acks != want || efs_raft_snap_index(h.g[0].r) != (want ? ROWS : 0))
        (*bad)++;
    image_acks = 0;
    MUST(nftw(live, walk_lose, 16, FTW_PHYS) == 0); /* power goes here */
    set_armed(0);
    if (image == 3)
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_ERR_IO);
    else if (image != 2)
        MUST(efs_kv_lsm_sync_release(h.kv) == EFS_OK);
    set_fail(0);
    stop(&h, d);
    kept[0] = 0;

    d = start(&h, lost);
    h.s = &server; /* start clears the whole host on restart. */
    MUST(pthread_mutex_init(&h.mu, NULL) == 0 && pthread_mutex_init(&h.inbox_mu, NULL) == 0);
    uint64_t snap_idx = efs_raft_snap_index(h.g[0].r);
    MUST(load_applied(&h, 0, &applied) == EFS_OK);
    uint64_t cursor = applied;
    if (applied > 0)
        MUST(efs_raft_restore_applied(h.g[0].r, applied) == EFS_OK);
    struct efs_raft_msg hb = from_leader(EFS_RAFT_MSG_AE_REQ); /* the leader says again what is committed */
    hb.prev_index = ROWS;
    hb.prev_term = 1;
    hb.leader_commit = ROWS;
    offer(&h, &hb);
    drain(&h);
    for (uint32_t i = 1; i <= ROWS; i++) {
        uint8_t v[4];
        uint32_t n = sizeof(v);
        if (efs_kv_get(h.kv, (const uint8_t *)&i, 4, v, &n) != EFS_OK)
            missing++;
    }
    printf("image=%d: after the loss kv cursor=%llu log snap=%llu member applied=%llu rows missing=%u of %u\n", image,
           (unsigned long long)cursor, (unsigned long long)snap_idx,
           (unsigned long long)efs_raft_applied(h.g[0].r), missing, ROWS);
    stop(&h, d);
    return missing;
}

int main(void)
{
    main_thread = pthread_self();
    start_voters = 3;
    efs_test_path(base, sizeof(base), "snapoffer-XXXXXX");
    MUST(efs_test_mkdtemp(base) != NULL);
    unsigned bad = 0;
    unsigned none = offered(0, &bad), after = offered(2, &bad);
    MUST(none == 0 && after == 0); /* the loss model and the log replay are sound */
    unsigned inside = offered(1, &bad), failed = offered(3, &bad);
    if (inside || failed || bad) {
        printf("FAIL: applied rows gone with nothing reporting it: image offered under the hold %u, sync failing %u;"
               " %u broken expectations (files under %s)\n", inside, failed, bad, base);
        return 1;
    }
    printf("PASS\n");
    return 0;
}
