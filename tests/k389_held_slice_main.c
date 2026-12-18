/* K389 host-path slice (test only). The held branch of host_propose_impl, src/server/raft_host.c lines
 * 7198-7237, is inserted verbatim at /*@SLICE@*\/ by tests/test_k389_held_slice.py. The stubs below stand in for the
 * host functions the slice calls; the generator checks each stub's signature against its definition in raft_host.c.
 * Everything else (efs_raft_*) is the real raft code in libefs.a, built with EFS_FAULTS=1. */
#include "efs/raft.h"
#include "efs/common.h"
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define main raft_unit_main
#include "test_raft.c"   /* CHECK, struct net, send_now, elect, leader_id, k389_three, k389_free */
#undef main

struct efs_raft_host { pthread_mutex_t mu; };

static struct efs_raft *g_cur;
static struct net *g_net;
static uint64_t *g_idx;
static int g_retired, g_hold_calls;
static int g_capped_checked, g_capped_ok;   /* the cap witness, taken in the unlock window */

/* STUB group_raft: static struct efs_raft *group_raft(struct efs_raft_host *h, uint8_t group) */
static struct efs_raft *group_raft(struct efs_raft_host *h, uint8_t group)
{
    (void)h; (void)group;
    return g_cur;
}

/* STUB host_group_retired: static int host_group_retired(struct efs_raft_host *h, uint8_t group) */
static int host_group_retired(struct efs_raft_host *h, uint8_t group)
{
    (void)h; (void)group;
    return g_retired;
}

/* STUB host_giveup_held: static int host_giveup_held(const uint8_t *cmd, uint32_t clen) */
static int host_giveup_held(const uint8_t *cmd, uint32_t clen)
{
    (void)cmd; (void)clen;
    return 1;
}

/* STUB host_fault_hold_file: static void host_fault_hold_file(const char *env);
 * Runs in the unlock window, where the retire happens: the replica is retired (flag set, no campaign) and steps down. */
static void host_fault_hold_file(const char *env)
{
    (void)env;
    g_hold_calls++;
    /* Cap witness: the hold set the cap, so a fresh append on the still-leading replica is clamped below its index and
     * does not commit. A cap setter that does nothing lets it commit, and the slice fails here. */
    if (g_idx && efs_raft_role(g_cur) == EFS_RAFT_LEADER) {
        uint8_t cq = 'Q';
        uint64_t iq = 0;

        g_capped_checked = 1;
        if (efs_raft_propose(g_cur, &cq, 1, &iq) == EFS_OK && iq > *g_idx) {
            elect(g_net, 8);
            g_capped_ok = efs_raft_commit(g_cur) < iq;
        }
    }
    g_retired = 1;
    efs_raft_allow_campaign(g_cur, 0);
    if (efs_raft_role(g_cur) == EFS_RAFT_LEADER)
        efs_raft_step_down(g_cur);
}

/* The sliced held branch, verbatim from raft_host.c: uses h, group, r, solo, cmd, clen, idx, term, rc. */
static int held_slice(struct efs_raft_host *h, uint8_t group, struct efs_raft *r, int solo,
                      const uint8_t *cmd, uint32_t clen, uint64_t *idx, uint64_t *term)
{
    int rc = EFS_OK;
    /*@SLICE@*/
    return rc;
}

int main(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_host h;
    uint64_t c0 = 0, idx = 0, term = 0, iz = 0;
    uint8_t cz = 'Z', cmd = 'K';
    int lid, rc;

    pthread_mutex_init(&h.mu, NULL);
    g_net = &n;
    k389_three(&n, st, app);
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(efs_raft_propose(n.r[lid], &cz, 1, &c0) == EFS_OK && c0 > 0, "committed append before the hold");
    elect(&n, 8);
    g_cur = n.r[lid];
    g_retired = 0;
    g_idx = &idx;
    pthread_mutex_lock(&h.mu);
    rc = held_slice(&h, 0, g_cur, 0, &cmd, 1, &idx, &term);
    pthread_mutex_unlock(&h.mu);
    CHECK(g_hold_calls == 1, "the hold ran in the unlock window");
    CHECK(g_capped_checked, "the hold ran while the replica still led");
    CHECK(g_capped_ok, "while the hold is in place a fresh append does not commit (the hold capped the leader)");
    CHECK(rc == EFS_ERR_NOT_PRIMARY, "a replica retired during the hold returns NOT_PRIMARY");
    CHECK(efs_raft_role(g_cur) != EFS_RAFT_LEADER, "the retire stepped the replica down");
    /* re-activate: the replica may campaign again and wins back with its log */
    g_retired = 0;
    efs_raft_allow_campaign(g_cur, 1);
    CHECK(elect(&n, 30) == 1 && leader_id(&n) == lid, "re-activated replica is elected again");
    CHECK(efs_raft_propose(n.r[lid], &cz, 1, &iz) == EFS_OK && iz > idx, "fresh append after re-activation");
    elect(&n, 8);
    CHECK(efs_raft_commit(n.r[lid]) >= iz, "fresh append commits: the retired release lifted the cap");
    k389_free(&n, st);
    if (failures) {
        printf("test_k389_held_slice: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_k389_held_slice: OK\n");
    return 0;
}
