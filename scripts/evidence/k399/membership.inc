/* Only public calls and the upstream synchronous transport. A failed setup
 * is distinct from a failed fresh-contact assertion. */
#define REQUIRE(x) do { if (!(x)) { fprintf(stderr,"CONTROL line=%d %s\n",__LINE__,#x); exit(2); } } while (0)

enum contact { ABSENT, FRESH, REFUSAL, OLD_TERM, AGED, NEW_ONLY };

static void membership_cell(int rejoin, enum contact reply)
{
    struct net n;
    struct efs_raft_store *st[4];
    struct app app[4];
    struct efs_raft_cfg cfg;
    struct efs_raft_peer_progress before, after;
    struct efs_raft_log_progress log;
    boot_n(&n, st, app, &cfg, 4, rejoin ? 15 : 13);
    REQUIRE(elect(&n, 24) == 1 && leader_id(&n) == 0);
    struct efs_raft *r = n.r[0];
    REQUIRE(efs_raft_term(r) == 1 && efs_raft_no_quorum_count(r) == 0);
    /* Only tick the leader after election. Place entry at a fixed age;
     * move the preceding contact earlier for the aged control. */
    int gap = reply == AGED ? 9 : 2;
    for (int t = 0; t < 12 - gap; t++)
        REQUIRE(efs_raft_tick(r) == EFS_OK);
    if (rejoin) {
        REQUIRE(efs_raft_change(r, 13) == EFS_OK);
    } else {
        REQUIRE(efs_raft_change(r, 3) == EFS_ERR_BUSY);
    }
    REQUIRE(efs_raft_peer_progress(r, 1, &before) == EFS_OK);
    fprintf(stderr,"prior rejoin=%d mask=%x joint=%d age=%llu commit=%llu match=%llu ack_age=%llu\n",
            rejoin,efs_raft_voters(r),efs_raft_joint(r),before.lead_age,
            efs_raft_commit(r),before.match_index,before.ack_age);
    REQUIRE(efs_raft_voters(r) == 13 && !efs_raft_joint(r));
    REQUIRE(before.match_index == efs_raft_commit(r) && !before.ack_age);
    n.isolate[1] = 1;
    for (int t = 0; t < gap; t++)
        REQUIRE(efs_raft_tick(r) == EFS_OK);
    REQUIRE(efs_raft_peer_progress(r, 1, &before) == EFS_OK && before.ack_age == (uint64_t)gap);
    uint64_t commit = efs_raft_commit(r);
    REQUIRE(efs_raft_change(r, 3) == EFS_OK);
    REQUIRE(efs_raft_log_progress(r, &log) == EFS_OK && log.last_index == commit + 1);
    REQUIRE(efs_raft_change(r, 3) == EFS_ERR_BUSY); /* pending joint */
    REQUIRE(efs_raft_no_quorum_count(r) == 0);
    if (reply == NEW_ONLY)
        n.isolate[2] = n.isolate[3] = 1;
    if (reply == FRESH || reply == REFUSAL || reply == OLD_TERM || reply == NEW_ONLY) {
        /* A public AE reply for the already proven prefix. Never acknowledge
         * the pending joint entry: vary contact independently of commitment. */
        struct efs_raft_msg m = {.type=EFS_RAFT_MSG_AE_REP, .from=1, .to=0,
            .boot_id=1, .term=reply==OLD_TERM ? 0 : 1, .success=reply!=REFUSAL,
            .match_index=before.match_index};
        REQUIRE(efs_raft_recv(r, &m) == EFS_OK);
    }
    REQUIRE(efs_raft_peer_progress(r, 1, &after) == EFS_OK);
    REQUIRE(after.match_index == before.match_index && efs_raft_commit(r) == commit);
    REQUIRE(after.rejects == before.rejects + (reply == REFUSAL));
    REQUIRE(after.ack_age == ((reply == FRESH || reply == NEW_ONLY) ? 0 : before.ack_age));
    int first = 0;
    for (int t = 1; t <= 10; t++) {
        REQUIRE(efs_raft_tick(r) == EFS_OK);
        if (reply == NEW_ONLY && t == 3) {
            struct efs_raft_msg m = {.type=EFS_RAFT_MSG_AE_REP, .from=1, .to=0,
                .boot_id=1, .term=1, .success=1, .match_index=commit};
            REQUIRE(efs_raft_recv(r, &m) == EFS_OK);
        }
        REQUIRE(efs_raft_voters(r) == 13 && !efs_raft_joint(r) && efs_raft_commit(r) == commit);
        REQUIRE(efs_raft_role(r) == EFS_RAFT_LEADER && efs_raft_term(r) == 1);
        if (!first && efs_raft_no_quorum_count(r)) first = t;
    }
    REQUIRE(efs_raft_no_quorum_count(r) == 1);
    int expected = reply == FRESH || reply == REFUSAL || reply == NEW_ONLY ? 8 : 1;
    fprintf(stderr,"cell mode=%d rejoin=%d reply=%d age=%llu gap=%d match=%llu ack_age=%llu first=%d expected=%d count=1\n",
            ack_window_fixture_mode,rejoin,reply,before.lead_age,gap,after.match_index,after.ack_age,first,expected);
    if (reply == ABSENT || reply == OLD_TERM)
        CHECK(first == expected, "K399 require fresh contact in the new voting interval");
    else
        REQUIRE(first == expected);
    free_n(&n, st, 4);
}

static void test_k399_membership(void)
{
    for (int rejoin = 0; rejoin <= 1; rejoin++)
        for (int reply = ABSENT; reply <= NEW_ONLY; reply++)
            membership_cell(rejoin, reply);
}
#undef REQUIRE
