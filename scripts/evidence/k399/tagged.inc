/* K399 proposal only. Tick even the node whose inbox is cut. */
static void k399_direct(struct net *n)
{
    for (int i = 0; i < 3; ++i)
        CHECK(efs_raft_tick(n->r[i]) == EFS_OK, "K399 tick");
}

static int k399_tag(struct net *n, struct app *app, int leader, int mask,
                    uint8_t tag, int budget)
{
    int before[3];
    uint64_t ix = 0, floor = efs_raft_commit(n->r[leader]);
    uint64_t term = efs_raft_term(n->r[leader]);
    for (int i = 0; i < 3; ++i) {
        before[i] = app[i].n;
        if (app[i].last == tag) return 0;
    }
    if (efs_raft_propose(n->r[leader], &tag, 1, &ix) != EFS_OK || ix <= floor)
        return 0;
    for (int t = 0; t <= budget; ++t) {
        int seen = 0;
        if (efs_raft_role(n->r[leader]) != EFS_RAFT_LEADER ||
            efs_raft_term(n->r[leader]) != term) return 0;
        for (int i = 0; i < 3; ++i)
            if (efs_raft_commit(n->r[i]) >= ix && efs_raft_applied(n->r[i]) >= ix &&
                app[i].n > before[i] && app[i].last == tag)
                seen |= 1 << i;
        if ((seen & mask) == mask) {
            fprintf(stderr, "applied mode=%d tag=%c leader=%d term=%llu mask=%x ix=%llu\n",
                    ack_window_fixture_mode, tag, leader, (unsigned long long)term,
                    seen, (unsigned long long)ix);
            return 1;
        }
        if (t < budget) k399_direct(n);
    }
    return 0;
}

static void test_k399_tagged_progress(void)
{
    enum { SILENT, INBOUND, BOTH };
    for (int cut = SILENT; cut <= BOTH; ++cut) {
        struct net n;
        struct app app[3];
        struct efs_raft_store *st[3];
        struct efs_raft_cfg cfg;
        boot_n(&n, st, app, &cfg, 3, 7);
        for (int t = 0; t < 100; ++t) k399_direct(&n);
        int old = -1, count = 0;
        for (int i = 0; i < 3; ++i)
            if (efs_raft_role(n.r[i]) == EFS_RAFT_LEADER) {
                old = i;
                ++count;
            }
        CHECK(count == 1, "K399 initial election");
        if (count != 1) { free_n(&n, st, 3); continue; }
        int w = 2 * (4 + 4 * old), a = (old + 1) % 3, b = (old + 2) % 3;
        int healthy = k399_tag(&n, app, old, 7, 'H', 100);
        CHECK(healthy, "K399 healthy applied H");
        if (!healthy) { free_n(&n, st, 3); continue; }
        uint64_t term = efs_raft_term(n.r[old]);
        if (cut == SILENT) {
            n.isolate[a] = 1;
        } else {
            n.drop[old] = 1;
            n.isolate[old] = cut == BOTH;
            uint64_t ix = 0, floor = efs_raft_commit(n.r[old]);
            CHECK(efs_raft_propose(n.r[old], (const uint8_t *)"X", 1, &ix) == EFS_OK &&
                  ix > floor, "K399 original admitted X");
        }
        for (int t = 0; t < w; ++t) k399_direct(&n);
        int role = efs_raft_role(n.r[old]);
        uint64_t at = efs_raft_term(n.r[old]);
        fprintf(stderr, "K399 mode=%d cut=%d old=%d W=%d role=%d term=%llu->%llu\n",
                ack_window_fixture_mode, cut, old, w, role,
                (unsigned long long)term, (unsigned long long)at);
        if (cut == SILENT) {
            CHECK(role == EFS_RAFT_LEADER && at == term, "K399 retain healthy majority");
            CHECK(k399_tag(&n, app, old, 7 ^ (1 << a), 'S', 100),
                  "K399 majority applied S");
        } else {
            CHECK(role == EFS_RAFT_FOLLOWER && at == term, "K399 step down by W");
            int next = -1;
            for (int t = 0; t <= 100; ++t) {
                int la = efs_raft_role(n.r[a]) == EFS_RAFT_LEADER;
                int lb = efs_raft_role(n.r[b]) == EFS_RAFT_LEADER;
                if (la != lb) { next = la ? a : b; break; }
                if (t < 100) k399_direct(&n);
            }
            fprintf(stderr, "replacement mode=%d cut=%d next=%d roles=%d,%d terms=%llu,%llu\n",
                    ack_window_fixture_mode, cut, next, efs_raft_role(n.r[a]), efs_raft_role(n.r[b]),
                    (unsigned long long)efs_raft_term(n.r[a]), (unsigned long long)efs_raft_term(n.r[b]));
            CHECK(next >= 0, "K399 replacement elected before healing");
            if (next >= 0) {
                CHECK(efs_raft_term(n.r[next]) > term, "K399 replacement term");
                CHECK(k399_tag(&n, app, next, 7 ^ (1 << old), 'R', 100),
                      "K399 both connected voters applied fresh R before healing");
            }
        }
        free_n(&n, st, 3);
    }
}
