/* Appended to the transport fixture prefix from tests/test_raft.c.
 * Real Raft core; synchronous in-memory peers; opaque tagged fixture commands.
 * No ticket admission, filesystem, durable disk or host scheduling is exercised.
 */
#include "efs/meta_cmd.h"
#include "write_prof.h"
#include <assert.h>
static unsigned serial;
static int observed_peer[3] = {0, 1, 2};
static void event(const char *kind, unsigned call, uint64_t index,
                  uint64_t term, unsigned tag, int peer)
{
    printf("{\"seq\":%u,\"kind\":\"%s\",\"call\":%u,\"index\":%llu,"
           "\"term\":%llu,\"tag\":%u,\"peer\":%d,\"group\":0,\"session\":\"fixture-session\",\"epoch\":1}\n",
           ++serial, kind, call, (unsigned long long)index,
           (unsigned long long)term, tag, peer);
}
static int observed_apply(void *ctx, uint64_t index, uint64_t term,
                          const uint8_t *cmd, uint32_t len)
{
    if (len) {
        assert(len == 2);
        event("apply", cmd[1], index, term, cmd[0], *(int *)ctx);
    }
    return EFS_OK;
}
int main(void)
{
    struct net n = {.n = 3};
    struct efs_raft_store *st[3];
    struct efs_raft_cfg cfg = {0};
    cfg.n = 3; cfg.send = send_now; cfg.net = &n; cfg.apply = observed_apply;
    for (int i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create(); assert(st[i]);
        cfg.id = i; cfg.store = st[i]; cfg.store_ctx = st[i];
        cfg.app = &observed_peer[i]; cfg.election_ticks = 4 + i * 4;
        cfg.heartbeat_ticks = 1;
        n.r[i] = test_raft_new(&cfg); assert(n.r[i]);
    }
    assert(elect(&n, 20) == 1);
    int leader = leader_id(&n); assert(leader >= 0);
    /* Explicit harness window: two arrivals queued before either submit.
     * A fixture window is not a measured production leader queue. */
    printf("{\"seq\":%u,\"control\":\"window_open\",\"window\":1}\n", ++serial);
    for (unsigned i = 1; i <= 2; i++)
        event("arrival", i, 0, 0, EFS_MD_CMD_PUT_TICKET_ADMIT, leader);
    printf("{\"seq\":%u,\"control\":\"window_close\",\"window\":1}\n", ++serial);
    for (unsigned i = 1; i <= 4; i++) {
        uint8_t cmd[2] = {EFS_MD_CMD_PUT_TICKET_ADMIT, (uint8_t)i};
        if (i == 3) cmd[0] = EFS_MD_CMD_PUT_TICKET_SETTLE_BATCH;
        uint64_t index = 0;
        /* Last call is accepted locally with no quorum; never count as commit. */
        if (i == 4) for (int j = 0; j < 3; j++) n.drop[j] = j != leader;
        event("call", i, 0, 0, cmd[0], leader);
        assert(efs_raft_propose(n.r[leader], cmd, sizeof(cmd), &index) == EFS_OK);
        event("proposed", i, index, efs_raft_term(n.r[leader]), cmd[0], leader);
        if (i < 4) {
            assert(elect(&n, 2) == 1);
            assert(efs_raft_commit(n.r[leader]) >= index);
        } else assert(efs_raft_commit(n.r[leader]) < index);
    }
    /* Follower refusal: a call without even an accepted proposal. */
    uint8_t cmd[2] = {EFS_MD_CMD_PUT_TICKET_ADMIT, 5}; uint64_t index = 0;
    int follower = (leader + 1) % 3;
    event("call", 5, 0, 0, cmd[0], follower);
    assert(efs_raft_propose(n.r[follower], cmd, sizeof(cmd), &index) != EFS_OK);
    event("refused", 5, 0, 0, cmd[0], follower);
    /* Actual production formatter, deliberately virtual phase samples. */
    struct efs_wprof_hist hs[WP_N] = {0}; char line[2048];
    efs_wprof_add(&hs[WP_PERSIST], 10);
    efs_wprof_add(&hs[WP_COMMIT_APPLY], 30);
    efs_wprof_add(&hs[WP_WAKE], 7);
    assert(efs_wprof_format(line, sizeof(line), hs, 100, 0) > 0);
    printf("{\"seq\":%u,\"phase\":\"%s\"}\n", ++serial, line);
    efs_wprof_add(&hs[WP_PERSIST], 20);
    efs_wprof_add(&hs[WP_COMMIT_APPLY], 50);
    efs_wprof_add(&hs[WP_WAKE], 11);
    assert(efs_wprof_format(line, sizeof(line), hs, 200, 0) > 0);
    printf("{\"seq\":%u,\"phase\":\"%s\"}\n", ++serial, line);
    printf("{\"control\":\"end\",\"events\":%u,\"dropped\":0}\n", serial);
    for (int i = 0; i < 3; i++) { efs_raft_free(n.r[i]); efs_raft_mem_free(st[i]); }
    return failures != 0;
}
