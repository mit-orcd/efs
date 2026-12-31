/* Isolated single-shard Raft SM. No sockets. */
#include "efs/raft.h"
#include "efs/common.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures = 0;
static int ack_window_fixture_mode;
static struct efs_raft *test_raft_new(const struct efs_raft_cfg *cfg)
{
    struct efs_raft_cfg copy=*cfg;
    if (ack_window_fixture_mode) copy.preserve_ack_window=1;
    return efs_raft_new(&copy);
}


#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, msg);     \
            failures++;                                                       \
        }                                                                     \
    } while (0)

struct net {
    struct efs_raft *r[EFS_RAFT_MAX_PEERS];
    int n;
    int drop[EFS_RAFT_MAX_PEERS];
    int isolate[EFS_RAFT_MAX_PEERS]; /* drop everything this peer sends */
    int ae_requests[EFS_RAFT_MAX_PEERS]; /* every append/commit probe, including empty */
    int batches[EFS_RAFT_MAX_PEERS]; /* AE_REQ with entries delivered/dropped per peer */
    struct efs_raft_msg *keep;       /* deep copy of the last AE_REQ to keep_to */
    int keep_to;
    int keep_on;
    int snap_chunks;
    int late_on, late_to; /* messages to one member arrive a round later */
    int snap_hold;
    int snap_hold_to;
    int snap_hold_left;
    uint64_t snap_held_off;
    int snap_restart_watch;
    uint64_t snap_restart_off;
    int snap_restart_seen;
    int flow_zero_probe, flow_refuse_data; /* transport pressure fixture */
    int hold_ae_replies; /* deliver append bytes but delay their acknowledgements */
    int capture_read;
    struct efs_raft_msg *read_req[EFS_RAFT_MAX_PEERS], *read_reply[EFS_RAFT_MAX_PEERS];
    int hold_transfer;
    int refuse_transfer;
    struct efs_raft_msg *transfer;
    int cap_rep;          /* record AE_REP match_index */
    int cap_n;
    int cap_ok;
    uint64_t cap_match, cap_read_context;
    /* K29 two-lane outbox model: entry batches to defer_to wait in
     * deferred[] while empty AppendEntries are delivered at once. */
    int defer_on, defer_to, ndeferred;
    struct efs_raft_msg *deferred[64];
};

static void msg_free_deep(struct efs_raft_msg *m)
{
    uint32_t i;

    if (!m)
        return;
    for (i = 0; i < m->nentries; i++)
        free((void *)m->entries[i].cmd);
    free(m);
}

static struct efs_raft_msg *msg_copy_deep(const struct efs_raft_msg *src)
{
    struct efs_raft_msg *m = malloc(sizeof(*m));
    uint32_t i;

    if (!m)
        return NULL;
    *m = *src;
    for (i = 0; i < m->nentries; i++) {
        uint8_t *c = malloc(src->entries[i].clen ? src->entries[i].clen : 1);
        if (c && src->entries[i].clen)
            memcpy(c, src->entries[i].cmd, src->entries[i].clen);
        m->entries[i].cmd = c;
    }
    return m;
}

struct app {
    int refuse_image;
    int n;
    int park_apply, apply_eio, eio_tries, apply_nomem;
    void (*hold)(struct app *); /* K545: the apply's read blocks before it answers */
    int k545_g; /* K545: the state machine's storage has failed */
    int hold_snapshot, snapshot_busy_calls;
    uint64_t apply_limit;
    uint8_t last;
    uint8_t first_commands[8];
    uint64_t snap_at;
    int wide; /* 40-byte snapshot so a small chunk size spans ≥ 3 chunks */
    uint8_t *part;
    uint32_t part_len;
    uint32_t part_resets;
    int part_applied;
    int drop_blob; /* next snap_open fails once; the retry re-exports */
    uint64_t missing_at; /* W147: snap_open of this index always fails (file gone) */
    int opens;           /* W147: successful snap_open calls (exports) */
};

struct snap_mem {
    uint8_t *p;
    uint32_t len;
};

static void wr32_t(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}

static uint32_t rd32_t(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static int snap_open(void *app_, uint64_t incl, void **handle, uint64_t *total)
{
    struct app *a = app_;
    struct snap_mem *b;
    uint32_t len = a->wide ? 40u : 5u;

    if (a->drop_blob) {
        a->drop_blob = 0;
        return EFS_ERR_NOT_FOUND;
    }
    if (a->missing_at && incl == a->missing_at)
        return EFS_ERR_NOT_FOUND;
    a->opens++;
    b = calloc(1, sizeof(*b));
    if (!b)
        return EFS_ERR_NOMEM;
    b->p = calloc(1, len);
    if (!b->p) {
        free(b);
        return EFS_ERR_NOMEM;
    }
    b->len = len;
    b->p[0] = a->last;
    wr32_t(b->p + 1, (uint32_t)a->n);
    *handle = b;
    *total = len;
    a->snap_at = incl;
    return EFS_OK;
}

static int snap_read(void *handle, uint64_t offset, uint8_t *buf, uint32_t n,
                     uint32_t *got)
{
    struct snap_mem *b = handle;

    if (!b || offset > b->len)
        return EFS_ERR_INVAL;
    if (offset + n > b->len)
        n = b->len - (uint32_t)offset;
    if (n)
        memcpy(buf, b->p + offset, n);
    *got = n;
    return EFS_OK;
}

static void snap_close(void *handle)
{
    struct snap_mem *b = handle;

    if (!b)
        return;
    free(b->p);
    free(b);
}

static int snap_chunk(void *app_, uint64_t incl, uint64_t incl_term,
                      uint64_t offset, const uint8_t *data, uint32_t len,
                      int done)
{
    struct app *a = app_;
    uint8_t *p;

    (void)incl_term;
    if (a->refuse_image) /* EFS_ERR_STORE: for good; anything else passes */
        return a->refuse_image;
    if (done && a->hold_snapshot) {
        a->snapshot_busy_calls++;
        return EFS_ERR_BUSY;
    }
    if (done && a->snapshot_busy_calls) a->park_apply=0;
    if (offset == 0) {
        free(a->part);
        a->part = NULL;
        a->part_len = 0;
        a->part_resets++;
    } else if (offset != a->part_len) {
        return EFS_ERR_INVAL;
    }
    if (len) {
        p = realloc(a->part, a->part_len + len);
        if (!p)
            return EFS_ERR_NOMEM;
        if (data)
            memcpy(p + a->part_len, data, len);
        a->part = p;
        a->part_len += len;
    }
    if (!done)
        return EFS_OK;
    if (!a->part || a->part_len < 5) {
        free(a->part);
        a->part = NULL;
        a->part_len = 0;
        return EFS_ERR_INVAL;
    }
    a->last = a->part[0];
    a->n = (int)rd32_t(a->part + 1);
    a->snap_at = incl;
    a->part_applied = 1;
    free(a->part);
    a->part = NULL;
    a->part_len = 0;
    return EFS_OK;
}

static int send_now(void *net, const struct efs_raft_msg *msg)
{
    struct net *n = net;

    if (n->capture_read && msg->last_log_index && msg->type==EFS_RAFT_MSG_AE_REQ) {
        msg_free_deep(n->read_req[msg->to]);
        n->read_req[msg->to]=msg_copy_deep(msg);
        return EFS_OK;
    }
    if (n->capture_read && msg->last_log_index && msg->type==EFS_RAFT_MSG_AE_REP) {
        msg_free_deep(n->read_reply[msg->from]);
        n->read_reply[msg->from]=msg_copy_deep(msg);
        return EFS_OK;
    }
    if (msg->type == EFS_RAFT_MSG_TIMEOUT_NOW && n->refuse_transfer)
        return EFS_ERR_IO;
    if (msg->type == EFS_RAFT_MSG_TIMEOUT_NOW && n->hold_transfer) {
        msg_free_deep(n->transfer);
        n->transfer = msg_copy_deep(msg);
        return EFS_OK;
    }
    if(msg->type==EFS_RAFT_MSG_AE_REQ && msg->to>=0 && msg->to<EFS_RAFT_MAX_PEERS)
        n->ae_requests[msg->to]++;
    if (n->late_on && msg->to == n->late_to &&
        (msg->type == EFS_RAFT_MSG_AE_REQ || msg->type == EFS_RAFT_MSG_SNAP_REQ)) {
        struct efs_raft_msg *m = msg_copy_deep(msg);
        if (!m || n->ndeferred >= 64) { msg_free_deep(m); return EFS_OK; }
        m->wire = NULL;
        m->wire_len = 0;
        if (msg->type == EFS_RAFT_MSG_SNAP_REQ)
            n->snap_chunks++;
        n->deferred[n->ndeferred++] = m;
        return EFS_OK;
    }
    if (msg->to >= 0 && msg->to < EFS_RAFT_MAX_PEERS &&
        msg->type == EFS_RAFT_MSG_AE_REQ && msg->nentries > 0) {
        n->batches[msg->to]++;
        if (n->keep_on && msg->to == n->keep_to) {
            msg_free_deep(n->keep);
            n->keep = msg_copy_deep(msg);
        }
        if (n->defer_on && msg->to == n->defer_to && n->ndeferred < 64) {
            struct efs_raft_msg *m = msg_copy_deep(msg);
            if (!m)
                return EFS_ERR_NOMEM;
            m->wire = NULL;
            m->wire_len = 0;
            n->deferred[n->ndeferred++] = m;
            return EFS_OK;
        }
    }
    if (msg->type == EFS_RAFT_MSG_AE_REP && n->cap_rep) {
        n->cap_n++;
        n->cap_ok = msg->success;
        n->cap_match = msg->match_index;
        n->cap_read_context = msg->last_log_index;
    }
    if (msg->type == EFS_RAFT_MSG_SNAP_REQ) {
        n->snap_chunks++;
        if (n->snap_restart_watch && !n->snap_restart_seen) {
            n->snap_restart_off = msg->prev_index;
            n->snap_restart_seen = 1;
        }
        if (n->snap_hold && msg->to == n->snap_hold_to) {
            if (n->snap_hold_left > 0)
                n->snap_hold_left--;
            else {
                n->snap_held_off = msg->prev_index;
                return EFS_OK;
            }
        }
    }
    if (n->hold_ae_replies && msg->type == EFS_RAFT_MSG_AE_REP)
        return EFS_OK;
    if (n->drop[msg->to])
        return EFS_OK;
    if (msg->from >= 0 && msg->from < EFS_RAFT_MAX_PEERS && n->isolate[msg->from])
        return EFS_OK;
    if (msg->to < 0 || msg->to >= n->n || !n->r[msg->to])
        return EFS_ERR_INVAL;
    if (n->flow_refuse_data && msg->type==EFS_RAFT_MSG_AE_REQ && msg->nentries)
        return EFS_OK; /* transport refusal cannot earn an AE_REP */
    if (n->flow_zero_probe && msg->type==EFS_RAFT_MSG_AE_REQ && !msg->nentries) {
        struct efs_raft_msg probe=*msg;
        probe.prev_index=probe.prev_term=probe.last_log_term=probe.match_index=0;
        probe.vote_granted=1;
        return efs_raft_recv(n->r[probe.to],&probe);
    }
    /* Synchronous delivery: the sender's entry buffers stay valid for the
     * whole recv and recv copies each entry into the log store, so no
     * detach copy is needed (this also covers batched multi-entry AEs). */
    /* Model the host with pending inbox work: observe read quorum first,
     * then retain every reply for ordinary ordered replication bookkeeping. */
    if(getenv("EFS_TEST_EARLY_READ_ACK") && msg->type==EFS_RAFT_MSG_AE_REP)
        (void)efs_raft_read_control(n->r[msg->to],msg);
    return efs_raft_recv(n->r[msg->to], msg);
}

static int apply_cmd(void *app, uint64_t index, uint64_t term, const uint8_t *cmd,
                     uint32_t clen)
{
    struct app *a = app;
    if (a->apply_eio) { a->eio_tries++; if (a->hold) a->hold(a); return EFS_ERR_IO; }
    if (a->apply_nomem) return EFS_ERR_NOMEM;
    if (a->park_apply || (a->apply_limit && index > a->apply_limit)) return EFS_ERR_BUSY;
    (void)index;
    (void)term;
    if (clen && (unsigned)a->n < sizeof(a->first_commands))
        a->first_commands[a->n] = cmd[0];
    a->n++;
    if (clen)
        a->last = cmd[0];
    return EFS_OK;
}

static int elect(struct net *n, int ticks)
{
    int t, i, leaders;

    for (t = 0; t < ticks; t++) {
        for (i = 0; i < n->n; i++) {
            if (!n->r[i] || n->drop[i])
                continue;
            if (efs_raft_tick(n->r[i]) != EFS_OK)
                return -1;
        }
    }
    leaders = 0;
    for (i = 0; i < n->n; i++) {
        if (!n->r[i] || n->drop[i])
            continue;
        if (efs_raft_role(n->r[i]) == EFS_RAFT_LEADER)
            leaders++;
    }
    return leaders;
}

static int leader_id(struct net *n)
{
    int i;
    for (i = 0; i < n->n; i++) {
        if (!n->r[i] || n->drop[i])
            continue;
        if (efs_raft_role(n->r[i]) == EFS_RAFT_LEADER)
            return i;
    }
    return -1;
}

static void test_election_i1(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, leaders;
    uint64_t term = 0;

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        CHECK(st[i] != NULL, "store");
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
        CHECK(n.r[i] != NULL, "raft");
    }
    leaders = elect(&n, 20);
    CHECK(leaders == 1, "I1 one leader");
    i = leader_id(&n);
    CHECK(i >= 0, "leader id");
    term = efs_raft_term(n.r[i]);
    CHECK(term >= 1, "term");
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}

static void test_replicate_and_readindex(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid;
    uint8_t cmd = 'A';
    uint64_t idx = 0;

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK && idx > 0, "propose");
    elect(&n, 8); /* heartbeats + catch-up */
    CHECK(efs_raft_commit(n.r[lid]) >= idx, "committed");
    CHECK(app[0].n + app[1].n + app[2].n >= 3, "applied somewhere");
    {
        uint64_t want = efs_raft_commit(n.r[lid]);
        /* A write quorum predating a request cannot authorize that read. */
        CHECK(!efs_raft_read_covers(n.r[lid], want), "write quorum is not fresh read authority");
        CHECK(!efs_raft_read_covers(n.r[lid], want + 1), "not a later index");
        /* Hold followers back and inject successful replies from an older
         * round. They must not satisfy the new request's quorum. */
        for (i = 0; i < 3; i++)
            n.drop[i] = (i != lid);
        CHECK(efs_raft_read_begin(n.r[lid]) == EFS_OK, "read begin");
        CHECK(efs_raft_read_pending(n.r[lid]), "round pending after begin");
        CHECK(!efs_raft_read_ready(n.r[lid]), "not ready without a quorum");
        {
            struct efs_raft_msg delayed = {0};
            delayed.type = EFS_RAFT_MSG_AE_REP;
            delayed.to = lid;
            delayed.term = efs_raft_term(n.r[lid]);
            delayed.success = 1;
            delayed.match_index = want;
            delayed.last_log_index = efs_raft_read_round(n.r[lid]) - 1;
            for (i = 0; i < 3; i++) {
                if (i == lid)
                    continue;
                delayed.from = i;
                CHECK(efs_raft_recv(n.r[lid], &delayed) == EFS_OK, "deliver delayed reply");
            }
            CHECK(!efs_raft_read_ready(n.r[lid]), "old replies cannot authorize new round");
        }
        CHECK(!efs_raft_read_covers(n.r[lid], want), "pending round covers nothing");
        for (i = 0; i < 3; i++)
            n.drop[i] = 0;
        elect(&n, 4);
        CHECK(efs_raft_read_ready(n.r[lid]), "ReadIndex");
        CHECK(!efs_raft_read_pending(n.r[lid]), "round done");
        CHECK(efs_raft_read_covers(n.r[lid], want), "finished round covers want");
        CHECK(efs_raft_read_covers(n.r[lid], want - 1), "and anything older");
    }
    CHECK(efs_raft_read_current(n.r[lid]), "ReadIndex still current");
    cmd = 'B';
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose 2");
    elect(&n, 8);
    CHECK(!efs_raft_read_current(n.r[lid]), "new commit needs another read round");
    CHECK(!efs_raft_read_covers(n.r[lid], idx), "old round cannot cover new commit");
    CHECK(efs_raft_read_begin(n.r[lid]) == EFS_OK, "fresh round after write");
    elect(&n, 4);
    CHECK(efs_raft_read_current(n.r[lid]), "fresh quorum covers new commit");
    {
        uint64_t completed = efs_raft_read_round(n.r[lid]);
        uint64_t proof_round=0, proof_index=0;
        CHECK(efs_raft_read_proven(n.r[lid],&proof_round,&proof_index) && proof_round==completed && proof_index>=idx,"current fresh quorum exposed");
        struct efs_raft_msg delayed = {0};
        for (i = 0; i < 3; i++)
            n.drop[i] = (i != lid);
        CHECK(efs_raft_read_begin(n.r[lid]) == EFS_OK, "partitioned leader begins fresh read");
        CHECK(efs_raft_read_proven(n.r[lid],&proof_round,&proof_index) &&
              proof_round==completed && proof_index>=idx,
              "late admitted waiter retains completed proof during next pending round");
        CHECK(proof_round < efs_raft_read_round(n.r[lid]),
              "old proof cannot satisfy newer pre-send admission");
        CHECK(!efs_raft_read_proven(n.r[lid],NULL,&proof_index),"invalid proof output refused");

        delayed.type = EFS_RAFT_MSG_AE_REP;
        delayed.to = lid;
        delayed.term = efs_raft_term(n.r[lid]);
        delayed.success = 1;
        delayed.match_index = idx;
        delayed.last_log_index = completed;
        for (i = 0; i < 3; i++) {
            if (i == lid)
                continue;
            delayed.from = i;
            CHECK(efs_raft_recv(n.r[lid], &delayed) == EFS_OK, "old completed-round reply");
        }
        CHECK(!efs_raft_read_ready(n.r[lid]), "partition cannot reuse completed authority");
        CHECK(efs_raft_step_down(n.r[lid])==EFS_OK,"same-term voluntary role transition");
        CHECK(!efs_raft_read_proven(n.r[lid],&proof_round,&proof_index),"same-term stepdown forgets retained proof");
        delayed.term++;
        CHECK(efs_raft_recv(n.r[lid], &delayed) == EFS_OK, "higher term fences read");
        CHECK(!efs_raft_read_done(n.r[lid]), "stepped-down leader has no read authority");
        CHECK(!efs_raft_read_proven(n.r[lid],&proof_round,&proof_index) && !proof_round && !proof_index,"higher term invalidates retained proof");
    }
    CHECK(!efs_raft_read_pending(n.r[0] == n.r[lid] ? n.r[1] : n.r[0]),
          "follower never reports a pending round");
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}

/* A mapping command can be proven committed while KV apply is unavailable.
 * Such proof must never authorize a KV read or reuse a pre-request quorum. */
static void test_read_quorum_before_apply(void)
{
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};
    cfg.n=3;cfg.send=send_now;cfg.net=&n;cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=4+i*4;cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"proof fixture elects");
    int leader=leader_id(&n);uint64_t index=0;uint8_t cmd='P';
    for(int i=0;i<3;i++)app[i].park_apply=1;
    (void)efs_raft_propose(n.r[leader],&cmd,1,&index);elect(&n,4);
    CHECK(index && efs_raft_commit(n.r[leader])>=index,"mapping committed under parked apply");
    CHECK(efs_raft_applied(n.r[leader])<index,"mapping not applied");
    for(int i=0;i<3;i++)n.drop[i]=(i!=leader);
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"proof read starts");
    CHECK(!efs_raft_read_quorum(n.r[leader]),"no proof from older write quorum");
    struct efs_raft_msg old={0};old.type=EFS_RAFT_MSG_AE_REP;old.to=leader;
    old.term=efs_raft_term(n.r[leader]);old.success=1;old.match_index=index;
    old.last_log_index=efs_raft_read_round(n.r[leader])-1;
    for(int i=0;i<3;i++)if(i!=leader){old.from=i;(void)efs_raft_recv(n.r[leader],&old);}
    CHECK(!efs_raft_read_quorum(n.r[leader]),"old round replies cannot prove current request");
    old.last_log_index=efs_raft_read_round(n.r[leader]);
    for(int i=0;i<3;i++)if(i!=leader){old.from=i;
        CHECK(efs_raft_read_control(n.r[leader],&old)==2,"early read ACK noted with apply parked");}
    CHECK(efs_raft_read_quorum(n.r[leader]) && !efs_raft_read_ready(n.r[leader]),
          "early quorum never bypasses required apply");
    uint64_t retained_round=efs_raft_read_round(n.r[leader]),retained_index=0,got_round=0;
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"new round supersedes quorum with own apply parked");
    CHECK(efs_raft_read_proven(n.r[leader],&got_round,&retained_index) &&
          got_round==retained_round && retained_index==index &&
          efs_raft_applied(n.r[leader])<retained_index,
          "retained quorum still cannot grant unapplied KV authority");
    CHECK(!efs_raft_read_quorum(n.r[leader]),"retained proof is not current raw quorum");
    for(int i=0;i<3;i++)n.drop[i]=0;
    elect(&n,4);
    CHECK(efs_raft_read_quorum(n.r[leader]),"fresh quorum proof independent of apply");
    CHECK(!efs_raft_read_ready(n.r[leader]) && !efs_raft_read_covers(n.r[leader],index),
          "proof is not KV read authority");
    for(int i=0;i<3;i++)app[i].park_apply=0;
    elect(&n,4);
    CHECK(efs_raft_read_ready(n.r[leader]) && efs_raft_applied(n.r[leader])>=index,
          "release permits authoritative reads");
    old.term++;old.from=(leader+1)%3;(void)efs_raft_recv(n.r[leader],&old);
    CHECK(!efs_raft_read_quorum(n.r[leader]),"stepdown invalidates proof authority");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* Newer completed quorums cannot move an admitted reader's own-apply target
 * forever. Exercise actual Raft, bounded apply and repeated write/read bursts. */
static void test_read_applied_floor(void)
{
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};cfg.n=3;cfg.send=send_now;cfg.net=&n;
    cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++){
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=4+i*4;cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"apply-floor fixture elects");
    int leader=leader_id(&n);uint64_t first=0,round=0,got=0,idx=0,last=0;
    app[leader].park_apply=1;
    uint8_t cmd='F';(void)efs_raft_propose(n.r[leader],&cmd,1,&first);elect(&n,4);
    CHECK(first && efs_raft_commit(n.r[leader])>=first,"floor committed");
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"floor proof begins");
    elect(&n,2);round=efs_raft_read_round(n.r[leader]);
    CHECK(efs_raft_read_quorum(n.r[leader]),"floor quorum while apply parked");
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"retain first unfinished floor");
    for(int j=0;j<12;j++){
        cmd=(uint8_t)('a'+j);(void)efs_raft_propose(n.r[leader],&cmd,1,&last);elect(&n,2);
        CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"burst fresh proof");elect(&n,2);
        CHECK(efs_raft_read_quorum(n.r[leader]),"burst quorum completes");
    }
    CHECK(last>first && efs_raft_applied(n.r[leader])<first,"later writes remain unapplied");
    app[leader].park_apply=0;app[leader].apply_limit=first;elect(&n,2);
    CHECK(efs_raft_applied(n.r[leader])==first,"apply reaches only original floor");
    CHECK(efs_raft_read_proven(n.r[leader],&got,&idx) && got==round && idx==first,
          "newer quorums preserve applied original proof");
    uint64_t fresh=efs_raft_read_round(n.r[leader])+1;
    CHECK(got<fresh && idx<last,"fresh arrival and newer bytes cannot reuse floor");
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"rollover promotes original applied proof");
    elect(&n,2);
    CHECK(efs_raft_read_proven(n.r[leader],&got,&idx) && got==round && idx==first,
          "applied floor survives new unfinished record");
    app[leader].apply_limit=0;elect(&n,2);
    CHECK(efs_raft_read_proven(n.r[leader],&got,&idx) && got>=fresh && idx>=last,
          "fresh arrival completes after its own apply");
    CHECK(efs_raft_step_down(n.r[leader])==EFS_OK,"floor role invalidation");
    CHECK(!efs_raft_read_proven(n.r[leader],&got,&idx),"both bounded records invalidated");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* Handler-side fsync completion records only its proven watermark. It
 * must not synchronously commit/apply KV while holding the host mutex. */
static void test_note_durable_without_apply(void)
{
    struct net n={.n=2};struct app app[2]={0};struct efs_raft_store *store[2];
    struct efs_raft_cfg cfg={0};cfg.n=2;cfg.send=send_now;cfg.net=&n;
    cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<2;i++) {
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=4+i*4;cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"durable-note fixture elects");
    int leader=leader_id(&n),follower=1-leader;uint64_t index=0;
    int before=app[leader].n;uint64_t commit=efs_raft_commit(n.r[leader]);
    efs_raft_arm_durable(n.r[leader]);uint8_t cmd='N';
    CHECK(efs_raft_propose_local(n.r[leader],&cmd,1,&index)==EFS_OK,"durable-note local append");
    CHECK(efs_raft_submit(n.r[leader],index)==EFS_OK && efs_raft_flush(n.r[leader])==EFS_OK,
          "peer ACK arrives before local fsync");
    CHECK(efs_raft_commit(n.r[leader])==commit && app[leader].n==before,
          "uncovered own vote cannot commit");
    CHECK(efs_raft_note_durable(n.r[leader],index)==EFS_OK,
          "completed fsync notes checked local prefix");
    CHECK(efs_raft_note_durable(n.r[leader],commit)==EFS_OK,
          "older prefix cannot lower durable watermark");
    CHECK(efs_raft_commit(n.r[leader])==commit && app[leader].n==before,
          "noting durability never calls apply or advances commit");
    CHECK(efs_raft_durable(n.r[leader],commit)==EFS_OK && efs_raft_commit(n.r[leader])>=index &&
          app[leader].n==before+1 && app[leader].last=='N',
          "pump commits/applies same exact command from monotonic watermark");
    CHECK(efs_raft_commit(n.r[follower])>=index && app[follower].n==before+1,
          "a durable-path commit reaches the follower at once, not with the next heartbeat");
    CHECK(efs_raft_note_durable(n.r[follower],index)==EFS_ERR_NOT_PRIMARY,
          "follower cannot acquire a durable leader vote");
    CHECK(efs_raft_note_durable(NULL,index)==EFS_ERR_INVAL,"null durable-note refusal");
    for(int i=0;i<2;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* The first ack commits an entry and the push that follows reaches the
 * other follower as a probe below the entry (its match at the time), which
 * on_ae_req caps: that follower learned the commit only from the next
 * heartbeat (50 ms of apply-sleep per forwarded command on a loopback
 * cluster with the two metadata leaders on different nodes). Its own ack
 * must carry the commit to it. */
/* K567: a member applies no further than its own store has synced, whoever committed the entry. */
static struct efs_raft_store k567_store[3];
static uint64_t k567_synced[3];
static uint64_t k567_get(int i){return k567_synced[i];}
static uint64_t k567_d0(void *c){(void)c;return k567_get(0);}
static uint64_t k567_d1(void *c){(void)c;return k567_get(1);}
static uint64_t k567_d2(void *c){(void)c;return k567_get(2);}
static void test_k567_apply_waits_for_own_sync(void)
{
    static uint64_t (*const d[3])(void *)={k567_d0,k567_d1,k567_d2};
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};cfg.n=3;cfg.send=send_now;cfg.net=&n;
    cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        store[i]=efs_raft_mem_create();k567_store[i]=*store[i];k567_store[i].durable_index=d[i];
        k567_synced[i]=UINT64_MAX;cfg.id=i;cfg.store=&k567_store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=4+i*4;cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"k567 fixture elects");
    for(int who=0;who<2;who++) { /* 0: the leader's own sync is late; 1: a follower's */
        int lid=leader_id(&n),m=who?(lid+1)%3:lid,before=app[m].n;uint64_t index=0;uint8_t cmd='K';
        k567_synced[m]=efs_raft_applied(n.r[m]);
        CHECK(efs_raft_propose(n.r[lid],&cmd,1,&index)==EFS_OK,"k567 propose");
        elect(&n,3);
        CHECK(efs_raft_commit(n.r[m])>=index,"k567 committed");
        CHECK(efs_raft_applied(n.r[m])<index && app[m].n==before,
              who?"follower applies nothing it has not synced":"leader applies nothing it has not synced");
        k567_synced[m]=UINT64_MAX;elect(&n,3);
        CHECK(efs_raft_applied(n.r[m])>=index && app[m].n==before+1,"the sync releases the apply");
    }
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* A truncation must lower the leader's synced mark: the mark left above the cut tail lets a later leadership count its
 * own vote for entries it has not synced, so one follower's copy is then the only synced one. */
static void test_truncate_lowers_durable_mark(void)
{
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};cfg.n=3;cfg.send=send_now;cfg.net=&n;
    cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=4+i*4;cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"mark fixture elects");
    int a=leader_id(&n),f=(a+1)%3,g=(a+2)%3;uint64_t high=0,index=0;uint8_t cmd='M';
    efs_raft_arm_durable(n.r[a]);
    n.drop[f]=n.drop[g]=1;
    for(int j=0;j<10;j++)CHECK(efs_raft_propose_local(n.r[a],&cmd,1,&high)==EFS_OK,"mark tail");
    CHECK(efs_raft_note_durable(n.r[a],high)==EFS_OK,"tail synced on the old leader only");
    n.drop[f]=n.drop[g]=0;n.drop[a]=1;n.isolate[a]=1;
    elect(&n,80);
    CHECK(leader_id(&n)>=0 && leader_id(&n)!=a,"the other two elect");
    n.drop[a]=0;n.isolate[a]=0;elect(&n,8);
    int b=leader_id(&n);
    CHECK(b>=0 && b!=a && efs_raft_transfer(n.r[b],a)==EFS_OK,"hand back");
    elect(&n,8);
    CHECK(leader_id(&n)==a,"old leader leads again");
    n.drop[g]=1; /* one follower is behind: the quorum is this leader plus f */
    CHECK(efs_raft_propose_local(n.r[a],&cmd,1,&index)==EFS_OK && index<=high,"new entry below the old mark");
    CHECK(efs_raft_submit(n.r[a],index)==EFS_OK && efs_raft_flush(n.r[a])==EFS_OK,"mark send");
    elect(&n,3);
    CHECK(efs_raft_commit(n.r[a])<index,"one synced copy of three does not commit");
    CHECK(efs_raft_durable(n.r[a],index)==EFS_OK && efs_raft_commit(n.r[a])>=index,"the own sync then commits");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

static void test_second_ack_commit_probe(void)
{
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};cfg.n=3;cfg.send=send_now;cfg.net=&n;
    cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=(uint32_t)(4+i*4);cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"second-ack fixture elects");
    int lid=leader_id(&n),a=(lid+1)%3,b=(lid+2)%3;uint64_t idx=0;uint8_t cmd='S';
    n.hold_ae_replies=1;   /* both followers append the entry; neither ack arrives */
    CHECK(efs_raft_propose(n.r[lid],&cmd,1,&idx)==EFS_OK && idx>0,"propose with acks held");
    n.hold_ae_replies=0;
    CHECK(efs_raft_commit(n.r[lid])<idx,"no ack, no commit");
    struct efs_raft_msg rep={0};rep.type=EFS_RAFT_MSG_AE_REP;rep.to=lid;
    rep.term=efs_raft_term(n.r[lid]);rep.success=1;rep.match_index=idx;
    rep.from=a;
    CHECK(efs_raft_recv(n.r[lid],&rep)==EFS_OK && efs_raft_commit(n.r[lid])==idx,"first ack commits");
    CHECK(efs_raft_commit(n.r[a])==idx,"the first acker gets the commit with the push");
    CHECK(efs_raft_commit(n.r[b])<idx,"the push reached the second acker below its entry");
    rep.from=b;
    CHECK(efs_raft_recv(n.r[lid],&rep)==EFS_OK,"second ack");
    CHECK(efs_raft_commit(n.r[b])==idx && app[b].n==app[lid].n,
          "the second acker learns the commit from its own ack, before any heartbeat");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* The network can service a pure current read round while the pump is in
 * an unrelated durability tail. No term/config/log/apply work may bypass it. */
static void test_readindex_control(void)
{
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};
    cfg.n=3;cfg.send=send_now;cfg.net=&n;cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=4+i*4;cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"control fixture elects");
    int leader=leader_id(&n),follower=(leader+1)%3;
    uint64_t index=0;uint8_t cmd='C';
    CHECK(efs_raft_propose(n.r[leader],&cmd,1,&index)==EFS_OK,"control write");
    elect(&n,8);n.hold_ae_replies=1;
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"control fresh round begins");
    CHECK(!efs_raft_read_ready(n.r[leader]),"control read waits for live ACK");
    struct efs_raft_msg probe={0};probe.type=EFS_RAFT_MSG_AE_REQ;
    probe.from=leader;probe.to=follower;probe.boot_id=1;
    probe.term=efs_raft_term(n.r[leader]);probe.prev_index=index;
    probe.prev_term=probe.term;probe.leader_commit=index;
    probe.last_log_index=efs_raft_read_round(n.r[leader]);
    int applied=app[follower].n;n.cap_rep=1;n.cap_n=0;
    CHECK(efs_raft_read_control(n.r[follower],&probe)==1,"known applied pure probe handled");
    CHECK(n.cap_n==1 && n.cap_ok && n.cap_match==index,"control ACK exact matched prefix");
    CHECK(app[follower].n==applied,"pure probe never applies");
    probe.leader_commit=index+1;
    CHECK(efs_raft_read_control(n.r[follower],&probe)==2,
          "fresh matched-prefix ACK precedes deferred follower commit/apply");
    CHECK(app[follower].n==applied,"early follower ACK does not apply");
    probe.leader_commit=index;probe.prev_term++;
    CHECK(!efs_raft_read_control(n.r[follower],&probe),"unmatched prefix stays on pump");
    probe.prev_term--;probe.term++;
    CHECK(!efs_raft_read_control(n.r[follower],&probe),"term transition stays on pump");
    probe.term--;probe.boot_id=2;
    CHECK(!efs_raft_read_control(n.r[follower],&probe),"new boot stays on pump");
    probe.boot_id=1;probe.nentries=1;
    CHECK(!efs_raft_read_control(n.r[follower],&probe),"log bytes stay on pump");
    probe.nentries=0;probe.last_log_index=0;
    CHECK(efs_raft_read_control(n.r[follower],&probe)==1,
          "fully applied ordinary heartbeat has no deferred bookkeeping");
    struct efs_raft_msg reply={0};reply.type=EFS_RAFT_MSG_AE_REP;
    reply.from=follower;reply.to=leader;reply.term=efs_raft_term(n.r[leader]);
    reply.boot_id=1;reply.success=1;reply.match_index=index;
    reply.last_log_index=efs_raft_read_round(n.r[leader])-1;
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && !efs_raft_read_ready(n.r[leader]),
          "accounted zero-context heartbeat never grants read authority");
    reply.last_log_index++;
    reply.success=0;
    CHECK(!efs_raft_read_control(n.r[leader],&reply),"failed/pressure ACK is not authority");
    reply.success=1;reply.boot_id=2;
    CHECK(!efs_raft_read_control(n.r[leader],&reply),"new boot ACK stays on pump");
    reply.boot_id=1;reply.term++;
    CHECK(!efs_raft_read_control(n.r[leader],&reply),"new term ACK stays on pump");
    reply.term--;reply.group=EFS_RAFT_GROUP_SHARD2;
    CHECK(!efs_raft_read_control(n.r[leader],&reply),"different group cannot grant authority");
    reply.group=0;
    uint64_t commit=efs_raft_commit(n.r[leader]);applied=app[leader].n;
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1,"current accounted heartbeat fully handled");
    CHECK(efs_raft_read_ready(n.r[leader]),"fresh quorum unblocks applied read");
    CHECK(efs_raft_commit(n.r[leader])==commit && app[leader].n==applied,
          "early read ACK neither advances replication commit nor applies");
    CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK,"normal reply bookkeeping retained");
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"next request begins independent round");
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && !efs_raft_read_ready(n.r[leader]),
          "prior accounted completed round cannot authorize next request");
    /* Fully accounted probes can be consumed without queuing old round
     * bookkeeping; each new independent request still needs its own ACK. */
    reply.vote_granted=1;
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && !efs_raft_read_ready(n.r[leader]),
          "old accounted probe consumed without authorizing new round");
    reply.last_log_index=efs_raft_read_round(n.r[leader]);
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && efs_raft_read_ready(n.r[leader]),
          "current accounted probe supplies fresh authority without inbox work");
    for(int round=0;round<10;round++) {
        CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"sequential fresh control read");
        CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && !efs_raft_read_ready(n.r[leader]),
              "previous sequential probe never supplies fresh authority");
        reply.last_log_index=efs_raft_read_round(n.r[leader]);
        CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && efs_raft_read_ready(n.r[leader]),
              "sequential exact prefix needs no deferred bookkeeping");
        CHECK(efs_raft_commit(n.r[leader])==commit && app[leader].n==applied,
              "consumed control ACK never commits or applies");
    }
    /* Replacing an obsolete queued prefix-zero vote never lends its
     * authority to the new round or changes replication progress. */
    reply.match_index=0;reply.vote_granted=1;
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"zero-prefix old round begins");
    reply.last_log_index=efs_raft_read_round(n.r[leader]);
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"newer zero-prefix round supersedes old");
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && !efs_raft_read_ready(n.r[leader]),
          "obsolete zero-prefix vote cannot contribute current quorum");
    CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK && !efs_raft_read_ready(n.r[leader]),
          "obsolete normal receive cannot grant current authority");
    /* Sending only the newest canonical request after queue supersession
     * returns exactly its context, without borrowing an old round or apply. */
    struct efs_raft_msg zero_probe=probe;
    zero_probe.prev_index=zero_probe.prev_term=zero_probe.leader_commit=0;
    zero_probe.vote_granted=1;zero_probe.last_log_index=efs_raft_read_round(n.r[leader]);
    int follower_applied=app[follower].n;n.cap_n=0;
    CHECK(efs_raft_read_control(n.r[follower],&zero_probe)==1 && n.cap_n==1 &&
          n.cap_ok && !n.cap_match && n.cap_read_context==zero_probe.last_log_index,
          "latest-only zero-prefix request echoes its own independent context");
    CHECK(app[follower].n==follower_applied,"request supersession never applies follower entries");
    reply.last_log_index=n.cap_read_context;
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && efs_raft_read_ready(n.r[leader]),
          "newer zero-prefix vote proves exactly current round");
    CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK && efs_raft_read_ready(n.r[leader]),
          "latest vote retains normal ordered bookkeeping");
    CHECK(efs_raft_commit(n.r[leader])==commit && app[leader].n==applied,
          "zero-prefix supersession never advances commit or apply");
    reply.match_index=index;
    /* Even a probe must retain normal bookkeeping when a local suffix can
     * advance replication or commit. Hold replies so the suffix stays live. */
    CHECK(efs_raft_propose(n.r[leader],&cmd,1,&index)==EFS_OK,"control uncommitted suffix");
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"fresh read during outstanding suffix");
    reply.last_log_index=efs_raft_read_round(n.r[leader]);
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1,
          "known prefix probe consumes no unrelated suffix bookkeeping");
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"another suffix round");
    CHECK(efs_raft_read_control(n.r[leader],&reply)==1 && !efs_raft_read_ready(n.r[leader]),"old known prefix may retire without fresh authority");
    reply.match_index=index;reply.last_log_index=efs_raft_read_round(n.r[leader]);
    CHECK(efs_raft_read_control(n.r[leader],&reply)==2,"new suffix progress retains normal receive");
    CHECK(efs_raft_commit(n.r[leader])==commit && app[leader].n==applied,
          "noted progress cannot commit or apply before ordered receive");
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"independent round after noted progress");
    reply.last_log_index=efs_raft_read_round(n.r[leader])-1;
    /* A prefix-zero vote has no append/progress bookkeeping to re-drive.
     * In ordered receive, even an obsolete vote must not produce another
     * commit probe for an outstanding data window. */
    reply.match_index=0;
    int append_sends=n.ae_requests[follower];
    uint64_t suffix_commit=efs_raft_commit(n.r[leader]);
    CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK && !efs_raft_read_ready(n.r[leader]),
          "obsolete pure vote in ordered receive lends no fresh authority");
    CHECK(n.ae_requests[follower]==append_sends,
          "pure read vote must not re-drive replication or commit probes");
    reply.last_log_index=efs_raft_read_round(n.r[leader]);
    CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK && efs_raft_read_ready(n.r[leader]),
          "current ordered pure vote proves only its own fully applied read");
    CHECK(n.ae_requests[follower]==append_sends &&
          efs_raft_commit(n.r[leader])==suffix_commit &&
          efs_raft_applied(n.r[leader])==suffix_commit,
          "pure vote preserves outstanding suffix without replication progress");
    int before_duplicate_apply=app[leader].n;
    CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK &&
          efs_raft_recv(n.r[leader],&reply)==EFS_OK &&
          efs_raft_read_ready(n.r[leader]) &&
          n.ae_requests[follower]==append_sends &&
          efs_raft_commit(n.r[leader])==suffix_commit &&
          efs_raft_applied(n.r[leader])==suffix_commit &&
          app[leader].n==before_duplicate_apply,
          "identical pure votes remain idempotent with outstanding suffix");
    reply.match_index=index;
    n.hold_ae_replies=0;elect(&n,4);
    /* A queued ordinary heartbeat is still contact from the known leader.
     * It must suppress a spurious election while its advertised commit
     * work is queued; no ACK, read proof or state-machine progress is owed
     * by this liveness-only inspection. Drive far beyond an election window. */
    struct efs_raft_msg contact=probe;
    contact.term=efs_raft_term(n.r[leader]);contact.prev_index=efs_raft_applied(n.r[follower]);
    contact.prev_term=contact.term;contact.nentries=0;contact.last_log_index=0;
    contact.leader_commit=contact.prev_index+1;
    CHECK(efs_raft_commit(n.r[follower])==efs_raft_applied(n.r[follower]),"contact fixture has no local apply backlog");
    int contact_applies=app[follower].n;
    uint64_t contact_term=efs_raft_term(n.r[follower]);
    uint64_t contact_commit=efs_raft_commit(n.r[follower]);
    uint64_t contact_applied=efs_raft_applied(n.r[follower]);
    int contact_replies=n.cap_n;
    for(unsigned tick=0;tick<200;tick++) {
        CHECK(!efs_raft_read_control(n.r[follower],&contact),"queued heartbeat remains owned by receive");
        CHECK(!efs_raft_tick(n.r[follower]),"queued heartbeat follower tick");
    }
    CHECK(efs_raft_role(n.r[follower])==EFS_RAFT_FOLLOWER &&
          efs_raft_leader(n.r[follower])==leader &&
          efs_raft_term(n.r[follower])==contact_term,
          "queued known-leader heartbeats suppress false election");
    CHECK(efs_raft_commit(n.r[follower])==contact_commit &&
          efs_raft_applied(n.r[follower])==contact_applied &&
          app[follower].n==contact_applies && n.cap_n==contact_replies,
          "liveness-only inspection earns no commit/apply or reply authority");
    for(unsigned invalid=0;invalid<3;invalid++) {
        struct efs_raft_msg wrong=contact;
        if(invalid==0)wrong.boot_id++;
        else if(invalid==1)wrong.term++;
        else wrong.from=3-leader-follower; /* configured, but not the known leader */
        for(unsigned tick=0;tick<200;tick++) {
            CHECK(!efs_raft_read_control(n.r[follower],&wrong),"invalid contact stays on ordered path");
            CHECK(!efs_raft_tick(n.r[follower]),"invalid contact tick");
        }
        CHECK(efs_raft_leader(n.r[follower])!=leader,
              "wrong boot/term/leader cannot suppress election timeout");
        CHECK(!efs_raft_recv(n.r[follower],&contact) &&
              efs_raft_leader(n.r[follower])==leader,
              "normal valid heartbeat restores known leader after timeout");
    }
    app[follower].park_apply=1;
    CHECK(efs_raft_propose(n.r[leader],&cmd,1,&index)==EFS_OK,"follower parked new durable prefix");
    elect(&n,4);n.hold_ae_replies=1;
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"fresh round with parked follower apply");
    probe.prev_index=index;probe.prev_term=efs_raft_term(n.r[leader]);
    probe.leader_commit=index;probe.last_log_index=efs_raft_read_round(n.r[leader]);
    probe.nentries=0;probe.term=efs_raft_term(n.r[leader]);
    applied=app[follower].n;
    CHECK(efs_raft_applied(n.r[follower])<index,"follower's apply really remains parked");
    CHECK(efs_raft_read_control(n.r[follower],&probe)==2 && app[follower].n==applied,
          "durable matched prefix votes early but retains queued apply work");
    uint64_t fresh_context=probe.last_log_index;probe.last_log_index=0;
    CHECK(!efs_raft_read_control(n.r[follower],&probe),
          "ordinary heartbeat still queues parked commit/apply work");
    probe.last_log_index=fresh_context;
    reply.last_log_index=probe.last_log_index;reply.match_index=index;
    reply.term=probe.term;reply.vote_granted=1;
    CHECK(efs_raft_read_control(n.r[leader],&reply)>0 && efs_raft_read_ready(n.r[leader]) &&
          efs_raft_applied(n.r[leader])>=index,
          "parked follower can vote; leader still proves its own applied read barrier");
    probe.prev_term++;
    CHECK(!efs_raft_read_control(n.r[follower],&probe),"unproven parked prefix cannot vote");
    probe.prev_term--;app[follower].park_apply=0;
    CHECK(efs_raft_recv(n.r[follower],&probe)==EFS_OK && efs_raft_applied(n.r[follower])>=index,
          "queued original request completes follower commit/apply after early ACK");
    n.hold_ae_replies=0;elect(&n,4);
    /* Installing an uncommitted joint configuration disables this path,
     * even before the committed configuration switches. */
    for(int i=0;i<3;i++)n.drop[i]=(i!=leader);
    CHECK(efs_raft_change(n.r[leader],7u&~(1u<<((leader+2)%3)))==EFS_OK,
          "control fixture has pending joint configuration");
    uint64_t proof_round=0,proof_index=0;
    CHECK(!efs_raft_read_proven(n.r[leader],&proof_round,&proof_index),"configuration change invalidates retained proof");
    CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"joint read begins normal quorum round");
    reply.last_log_index=efs_raft_read_round(n.r[leader]);
    CHECK(!efs_raft_read_control(n.r[leader],&reply),"pending joint configuration stays on pump");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* A fresh read must send its own context even when an older data batch
 * remains outstanding. No timer tick or extra entry batch may be required. */
static void test_readindex_outstanding_batch(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3] = {{0}};
    struct efs_raft_cfg cfg = {0};
    uint8_t cmd = 'R';
    uint64_t idx = 0;
    int i, lid, batches[3];
    cfg.n=3;cfg.send=send_now;cfg.net=&n;cfg.apply=apply_cmd;
    cfg.heartbeat_ticks=1;
    for (i=0;i<3;i++) {
        st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];
        cfg.store_ctx=st[i];cfg.app=&app[i];cfg.election_ticks=4+i*4;
        n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"elect outstanding read fixture");
    lid=leader_id(&n);
    efs_raft_arm_durable(n.r[lid]);
    CHECK(efs_raft_propose_local(n.r[lid],&cmd,1,&idx)==EFS_OK,"append local");
    CHECK(efs_raft_submit(n.r[lid],idx)==EFS_OK,"submit local");
    CHECK(efs_raft_durable(n.r[lid],idx)==EFS_OK,"local durable");
    n.hold_ae_replies=1;
    CHECK(efs_raft_flush(n.r[lid])==EFS_OK,"send outstanding batch");
    for (i=0;i<3;i++) batches[i]=n.batches[i];
    n.hold_ae_replies=0;
    CHECK(efs_raft_read_begin(n.r[lid])==EFS_OK,"begin fresh round behind batch");
    CHECK(efs_raft_read_ready(n.r[lid]),"fresh quorum completes without heartbeat tick");
    for (i=0;i<3;i++) {
        CHECK(n.batches[i]==batches[i],"fresh read does not resend outstanding entries");
        efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);
    }
}

static unsigned read_term_gets;
static int (*read_term_get_original)(void *,uint64_t,uint64_t *,uint8_t *,uint32_t *);
static int read_term_get_count(void *ctx,uint64_t i,uint64_t *t,uint8_t *c,uint32_t *n)
{
    read_term_gets++;
    return read_term_get_original(ctx,i,t,c,n);
}

/* Read quorum contacts must not require persisting the next write suffix.
 * Read storms also must not keep resetting the ordinary replication timer. */
static void test_read_probe_committed_prefix(void)
{
    for (int group=0;group<=2;group+=2) {
        struct net n={.n=3};struct app app[3]={{0}};
        struct efs_raft_store *st[3];struct efs_raft_cfg cfg={0};
        cfg.n=3;cfg.group=(uint8_t)group;cfg.send=send_now;cfg.net=&n;
        cfg.apply=apply_cmd;cfg.heartbeat_ticks=4;
        for(int i=0;i<3;i++) {
            st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
            cfg.app=&app[i];cfg.election_ticks=8+i*8;n.r[i]=efs_raft_new(&cfg);
        }
        CHECK(elect(&n,40)==1,"read prefix fixture elects");
        int lid=leader_id(&n);uint64_t committed=efs_raft_commit(n.r[lid]),index=0;
        int applied=app[lid].n;uint8_t cmd='Q';
        efs_raft_arm_durable(n.r[lid]);
        CHECK(efs_raft_propose_local(n.r[lid],&cmd,1,&index)==EFS_OK,"prefix queues unrelated local tail");
        CHECK(efs_raft_submit(n.r[lid],index)==EFS_OK &&
              efs_raft_durable(n.r[lid],index)==EFS_OK,"prefix tail admitted durable but unsent");
        CHECK(index>committed && efs_raft_commit(n.r[lid])==committed,"prefix tail not yet committed");
        n.capture_read=1;
        CHECK(efs_raft_read_begin(n.r[lid])==EFS_OK,"pure fresh read begins");
        CHECK(!efs_raft_read_quorum(n.r[lid]),"captured requests alone grant no proof");
        for(int i=0;i<3;i++)if(i!=lid) {
            struct efs_raft_msg *p=n.read_req[i];
            CHECK(p && !p->nentries && p->vote_granted && p->prev_index<=committed &&
                  !p->prev_index && !p->prev_term && !p->leader_commit &&
                  p->last_log_index==efs_raft_read_round(n.r[lid]),"leadership-only contact carries no follower commit work");
            if(p && !p->nentries) {
                CHECK(efs_raft_read_control(n.r[i],p)>0,"known durable prefix votes without new log work");
                struct efs_raft_msg *reply=n.read_reply[i];
                CHECK(reply && reply->last_log_index==p->last_log_index,"fresh prefix vote correlated");
                if(reply) {
                    CHECK(efs_raft_read_control(n.r[lid],reply)==1,
                          "known prefix reply leaves no queued replication work");
                    CHECK(efs_raft_commit(n.r[lid])==committed,
                          "known prefix reply cannot commit unrelated suffix");
                }
            }
        }
        CHECK(efs_raft_read_ready(n.r[lid]) && efs_raft_read_index(n.r[lid])==committed,
              "fresh committed-prefix quorum serves already applied rows");
        CHECK(efs_raft_commit(n.r[lid])==committed && app[lid].n==applied,
              "fresh contact neither commits nor applies unrelated write tail");
        read_term_get_original=st[lid]->get;st[lid]->get=read_term_get_count;read_term_gets=0;
        for(unsigned repeat=0;repeat<1000;repeat++) {
            uint64_t round=0,floor=0;
            CHECK(efs_raft_read_quorum(n.r[lid]) &&
                  efs_raft_read_proven(n.r[lid],&round,&floor) && floor==committed,
                  "completed current-term certificate retains committed fact");
        }
        CHECK(!read_term_gets,"read proof inspection avoids unrelated disk-log serialization");
        CHECK(efs_raft_read_begin(n.r[lid])==EFS_OK &&
              !efs_raft_read_quorum(n.r[lid]) && !efs_raft_read_ready(n.r[lid]),
              "retained own-term fact cannot replace fresh majority contact");
        CHECK(!read_term_gets,"new admission reuses only committed term evidence");
        st[lid]->get=read_term_get_original;
        /* Keep starting read rounds just before ticks. Data progress must
         * still happen by the ordinary heartbeat interval, not be postponed. */
        for(int t=0;t<4;t++) {
            n.capture_read=1;
            CHECK(efs_raft_read_begin(n.r[lid])==EFS_OK,"read storm begins fresh contact");
            n.capture_read=0;
            CHECK(efs_raft_tick(n.r[lid])==EFS_OK,"ordinary heartbeat tick continues");
        }
        CHECK(efs_raft_commit(n.r[lid])>=index,"read storm cannot starve ordinary data replication");
        for(int i=0;i<3;i++) {
            msg_free_deep(n.read_req[i]);msg_free_deep(n.read_reply[i]);
            efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);
        }
    }
}

static void test_read_context_epoch(void)
{
    struct net n={.n=3};struct app app[3]={{0}};
    struct efs_raft_store *st[3];struct efs_raft_cfg cfg={0};
    cfg.n=3;cfg.send=send_now;cfg.net=&n;cfg.apply=apply_cmd;
    for(int i=0;i<3;i++) {
        st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=8+i*8;n.r[i]=efs_raft_new(&cfg);
    }
    CHECK(elect(&n,40)==1,"read context fixture elects");
    int lid=leader_id(&n);uint64_t initial=efs_raft_read_context(n.r[lid]);
    CHECK(initial && !efs_raft_read_context(NULL),"healthy leader has invalidation stamp");
    for(int i=0;i<3;i++) {
        CHECK(efs_raft_read_begin(n.r[lid])==EFS_OK,"independent context read begins");
        CHECK(efs_raft_read_context(n.r[lid])==initial,"fresh rounds do not invalidate earlier admitted proof");
    }
    CHECK(efs_raft_change(n.r[lid],3)==EFS_OK,"first context configuration transition");
    elect(&n,40);uint64_t changed=efs_raft_read_context(n.r[lid]);
    CHECK(changed>initial && efs_raft_voters(n.r[lid])==3,"configuration invalidates parked proof");
    CHECK(efs_raft_change(n.r[lid],7)==EFS_OK,"restore original voter mask");
    elect(&n,40);
    CHECK(efs_raft_read_context(n.r[lid])>changed && efs_raft_voters(n.r[lid])==7,
          "configuration ABA cannot restore old proof identity");
    CHECK(efs_raft_step_down(n.r[lid])==EFS_OK && !efs_raft_read_context(n.r[lid]),
          "stepdown refuses parked leader proof");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);}
}

static int pressure_send_ready(void *net, int peer, uint8_t group)
{ (void)peer;(void)group;return !((struct net *)net)->flow_refuse_data; }

static void test_transport_pressure_zero_probe(void)
{
    for (int group=0;group<=2;group+=2) {
        struct net n={.n=3};struct efs_raft_store *st[3];struct app app[3]={{0}};
        struct efs_raft_cfg cfg={0};uint8_t cmd='F';uint64_t idx=0;
        cfg.n=3;cfg.group=(uint8_t)group;cfg.send=send_now;cfg.net=&n;
        cfg.send_ready=pressure_send_ready;
        cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
        for(int i=0;i<3;i++) {
            st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
            cfg.app=&app[i];cfg.election_ticks=4+i*4;n.r[i]=test_raft_new(&cfg);
        }
        CHECK(elect(&n,20)==1,"elect transport-pressure fixture");
        int lid=leader_id(&n);uint64_t committed=efs_raft_commit(n.r[lid]);
        n.flow_refuse_data=n.flow_zero_probe=1;
        efs_raft_arm_durable(n.r[lid]);
        CHECK(efs_raft_propose_local(n.r[lid],&cmd,1,&idx)==EFS_OK,"pressure append local");
        CHECK(efs_raft_submit(n.r[lid],idx)==EFS_OK,"pressure submit local");
        CHECK(efs_raft_durable(n.r[lid],idx)==EFS_OK,"pressure local durable");
        int builds=0;for(int i=0;i<3;i++)builds+=n.batches[i];
        CHECK(efs_raft_flush(n.r[lid])==EFS_OK,"transport refuses data");
        int after=0;for(int i=0;i<3;i++)after+=n.batches[i];
        CHECK(builds==after,"unavailable host queue defers entry frame construction");
        CHECK(efs_raft_commit(n.r[lid])==committed && idx>committed,"transport handling cannot commit refused tail");
        CHECK(efs_raft_read_begin(n.r[lid])==EFS_OK,"pressure fresh read starts");
        CHECK(efs_raft_read_ready(n.r[lid]),"zero-prefix current-term fresh probes establish read quorum");
        CHECK(efs_raft_commit(n.r[lid])==committed,"fresh probe quorum does not replicate refused data");
        n.flow_refuse_data=n.flow_zero_probe=0;
        for(int t=0;t<5;t++)for(int i=0;i<3;i++)efs_raft_tick(n.r[i]);
        CHECK(efs_raft_commit(n.r[lid])>=idx,"Raft retries refused tail after pressure clears");
        for(int i=0;i<3;i++){CHECK(efs_raft_applied(n.r[i])>=idx,"both groups catch up refused work");efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);}
    }
}
static void test_read_before_uncommitted_suffix(void)
{
    for (int group=0;group<=2;group+=2) {
        struct net n={.n=3};struct efs_raft_store *st[3];struct app app[3]={{0}};
        struct efs_raft_cfg cfg={0};uint8_t cmd='F';uint64_t idx=0;
        cfg.n=3;cfg.group=(uint8_t)group;cfg.send=send_now;cfg.net=&n;
        cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
        for(int i=0;i<3;i++) {
            st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
            cfg.app=&app[i];cfg.election_ticks=4+i*4;n.r[i]=efs_raft_new(&cfg);
        }
        CHECK(elect(&n,20)==1,"elect transport-pressure fixture");
        int lid=leader_id(&n);uint64_t committed=efs_raft_commit(n.r[lid]);
        int applied[3];for(int i=0;i<3;i++)applied[i]=app[i].n;
        n.flow_refuse_data=1;n.flow_zero_probe=0;
        efs_raft_arm_durable(n.r[lid]);
        CHECK(efs_raft_propose_local(n.r[lid],&cmd,1,&idx)==EFS_OK,"pressure append local");
        CHECK(efs_raft_submit(n.r[lid],idx)==EFS_OK,"pressure submit local");
        CHECK(efs_raft_durable(n.r[lid],idx)==EFS_OK,"pressure local durable");
        int builds=0;for(int i=0;i<3;i++)builds+=n.batches[i];
        CHECK(efs_raft_flush(n.r[lid])==EFS_OK,"transport refuses data");
        int after=0;for(int i=0;i<3;i++)after+=n.batches[i];
        CHECK(after>=builds,"ordinary transport owns refused batch");
        CHECK(efs_raft_commit(n.r[lid])==committed && idx>committed,"transport handling cannot commit refused tail");
        CHECK(efs_raft_read_begin(n.r[lid])==EFS_OK,"pressure fresh read starts");
        CHECK(efs_raft_read_ready(n.r[lid]),"fresh read proves committed prefix without refused suffix");
        CHECK(efs_raft_commit(n.r[lid])==committed,"fresh probe quorum does not replicate refused data");
        for(int i=0;i<3;i++)CHECK(app[i].n==applied[i],"fresh probe never applies refused command");
        n.flow_refuse_data=n.flow_zero_probe=0;
        for(int t=0;t<5;t++)for(int i=0;i<3;i++)efs_raft_tick(n.r[i]);
        CHECK(efs_raft_commit(n.r[lid])>=idx,"Raft retries refused tail after pressure clears");
        for(int i=0;i<3;i++){CHECK(efs_raft_applied(n.r[i])>=idx,"both groups catch up refused work");efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);}
    }
}

static void test_i3_i4_and_restart(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid;
    uint8_t cmd = 'B';
    uint64_t idx = 0, term;
    struct efs_raft_msg fence;

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    term = efs_raft_term(n.r[lid]);

    /* I3: a higher-term vote request fences the leader. */
    memset(&fence, 0, sizeof(fence));
    fence.type = EFS_RAFT_MSG_VOTE_REQ;
    fence.from = (lid + 1) % 3;
    fence.to = lid;
    fence.term = term + 5;
    fence.last_log_index = 10;
    fence.last_log_term = term + 5;
    CHECK(efs_raft_recv(n.r[lid], &fence) == EFS_OK, "fence");
    CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_FOLLOWER, "I3 stepped down");
    CHECK(efs_raft_term(n.r[lid]) == term + 5, "term jumped");
    efs_raft_free(n.r[lid]);
    cfg.id = lid;
    cfg.store = st[lid];
    cfg.store_ctx = st[lid];
    cfg.app = &app[lid];
    n.r[lid] = test_raft_new(&cfg);
    CHECK(n.r[lid] && efs_raft_term(n.r[lid]) == term + 5, "restart term");

    /* I4: drop follower traffic — the partitioned leader cannot
     * ack a new proposal (quorum is 2). */
    {
        uint64_t before;
        struct net *pn = &n;
        /* Re-elect on a fresh group for a live leader, then partition. */
        for (i = 0; i < 3; i++) {
            efs_raft_free(n.r[i]);
            efs_raft_mem_free(st[i]);
            st[i] = efs_raft_mem_create();
            cfg.id = i;
            cfg.n = 3;
            cfg.store = st[i];
            cfg.store_ctx = st[i];
            cfg.net = &n;
            cfg.election_ticks = (uint32_t)(4 + i * 4);
            cfg.app = &app[i];
            n.drop[i] = 0;
            n.r[i] = test_raft_new(&cfg);
        }
        CHECK(elect(&n, 20) == 1, "re-elect");
        lid = leader_id(&n);
        before = efs_raft_commit(n.r[lid]);
        for (i = 0; i < 3; i++) {
            if (i != lid)
                pn->drop[i] = 1;
        }
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose part");
        for (i = 0; i < 6; i++)
            CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "leader tick");
        CHECK(efs_raft_commit(n.r[lid]) == before, "I4 no quorum commit");
    }
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}

static void test_snapshot(void)
{
    struct net n = { .n = 1 };
    struct efs_raft_store *st = efs_raft_mem_create();
    struct app app = { 0 };
    struct efs_raft_cfg cfg;
    struct efs_raft *r;
    uint8_t cmd = 'S';
    uint64_t idx = 0;

    memset(&cfg, 0, sizeof(cfg));
    cfg.id = 0;
    cfg.n = 1;
    cfg.store = st;
    cfg.store_ctx = st;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    cfg.app = &app;
    cfg.election_ticks = 1;
    r = test_raft_new(&cfg);
    n.r[0] = r;
    CHECK(r, "new");
    CHECK(efs_raft_tick(r) == EFS_OK, "tick1");
    if (efs_raft_role(r) != EFS_RAFT_LEADER)
        CHECK(efs_raft_tick(r) == EFS_OK, "tick2");
    CHECK(efs_raft_role(r) == EFS_RAFT_LEADER, "solo leader");
    CHECK(efs_raft_propose(r, &cmd, 1, &idx) == EFS_OK, "solo propose");
    CHECK(efs_raft_applied(r) >= idx, "applied");
    CHECK(efs_raft_snapshot(r) == EFS_OK, "snap");
    efs_raft_free(r);
    r = test_raft_new(&cfg);
    CHECK(r && efs_raft_applied(r) >= 1, "reload snap idx");
    efs_raft_free(r);
    efs_raft_mem_free(st);
}

static int retracts;
static void count_retract(void *net, uint8_t group) { (void)net; (void)group; retracts++; }

static void boot_n(struct net *n, struct efs_raft_store **st, struct app *app,
                  struct efs_raft_cfg *cfg, int npeers, uint32_t voters)
{
    int i;

    memset(n, 0, sizeof(*n));
    n->n = npeers;
    memset(app, 0, sizeof(struct app) * npeers);
    memset(cfg, 0, sizeof(*cfg));
    cfg->n = 3;
    cfg->voters = voters;
    cfg->send = send_now;
    cfg->net = n;
    cfg->apply = apply_cmd;
    cfg->boot_id = 1;
    cfg->retract = count_retract;
    for (i = 0; i < npeers; i++) {
        st[i] = efs_raft_mem_create();
        cfg->id = i;
        cfg->store = st[i];
        cfg->store_ctx = st[i];
        cfg->election_ticks = (uint32_t)(4 + i * 4);
        cfg->heartbeat_ticks = 1;
        cfg->app = &app[i];
        n->r[i] = test_raft_new(cfg);
        CHECK(n->r[i] != NULL, "raft new");
    }
}

static void free_n(struct net *n, struct efs_raft_store **st, int npeers)
{
    int i;
    msg_free_deep(n->transfer);
    n->transfer = NULL;
    for (i = 0; i < npeers; i++) {
        efs_raft_free(n->r[i]);
        n->r[i] = NULL;
        efs_raft_mem_free(st[i]);
        st[i] = NULL;
    }
}

static void test_step_down_no_campaign(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int lid;

    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 30) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    efs_raft_allow_campaign(n.r[lid], 0);
    CHECK(efs_raft_step_down(n.r[lid]) == EFS_OK, "step down");
    CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_FOLLOWER, "now follower");
    CHECK(elect(&n, 40) == 1, "other leader");
    CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_FOLLOWER, "hollow stays out");
    CHECK(leader_id(&n) != lid, "someone else");
    free_n(&n, st, 3);
}

/* K399, red before the fix (check-quorum step-down not built). POSIX terms: every metadata call routed to the group
 * (open(O_CREAT), mkdir(), rename(), fsync() of a new file) waits for a commit that never comes and ends in EIO after the
 * 30 s no-progress budget, while the leader keeps sending heartbeats that the followers answer. Here every message TO the
 * leader is lost (the followers cannot dial it): its heartbeats still reach them, so they never campaign. The invariant
 * (docs/status/k/K399.md): a leader that heard no majority for 2 * election_ticks steps down (its term does not move)
 * and the followers elect a leader that commits the entry the old leader proposed. A local file system never returns EIO
 * for a healthy majority, so this must hold within the window plus one heartbeat. */
static void test_k399_leader_without_quorum(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int lid, i, t, nl;
    uint8_t cmd = 'K';
    uint64_t idx = 0;
    uint32_t window;

    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 30) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    if (lid < 0) {
        free_n(&n, st, 3);
        return;
    }
    window = 2u * (uint32_t)(4 + lid * 4);   /* 2 * election_ticks of that member (boot_n) */
    n.drop[lid] = 1;                         /* nothing reaches the leader; it still sends */
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK && idx > 0, "propose");
    for (t = 0; t < (int)window + 2; t++)    /* window plus one heartbeat and one stamp of slack */
        for (i = 0; i < 3; i++)
            CHECK(efs_raft_tick(n.r[i]) == EFS_OK, "tick");
    CHECK(efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER,
          "the leader heard from no peer for a whole window and is still leader (EIO for every call to the group)");
    for (t = 0; t < 60; t++)
        for (i = 0; i < 3; i++)
            if (i != lid)
                CHECK(efs_raft_tick(n.r[i]) == EFS_OK, "tick");
    nl = -1;
    for (i = 0; i < 3; i++)
        if (i != lid && efs_raft_role(n.r[i]) == EFS_RAFT_LEADER)
            nl = i;
    CHECK(nl >= 0, "a follower was elected after the old leader left");
    if (nl >= 0)
        CHECK(efs_raft_commit(n.r[nl]) >= idx, "the new leader commits the entry the old one proposed");
    free_n(&n, st, 3);
}

static int wait_voters(struct net *n, uint32_t want, int ticks)
{
    int t, lid;

    for (t = 0; t < ticks; t++) {
        lid = leader_id(n);
        if (lid >= 0) {
            efs_raft_change(n->r[lid], want);
            if (efs_raft_voters(n->r[lid]) == want && !efs_raft_joint(n->r[lid]))
                return lid;
        }
        if (elect(n, 1) < 0)
            return -1;
    }
    return -1;
}

static void test_solo_durable_cap_then_grow(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    struct efs_raft_msg rejected;
    uint8_t cmd = 'Q';
    uint64_t idx = 0;
    int lid;

    boot_n(&n, st, app, &cfg, 3, 0x1);
    CHECK(elect(&n, 30) == 1, "solo election");
    lid = leader_id(&n);
    CHECK(lid == 0, "configured solo leader");
    efs_raft_arm_durable(n.r[lid]);
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK,
          "solo synchronous append");
    CHECK(efs_raft_applied(n.r[lid]) >= idx, "solo entry committed");
    n.drop[1] = n.drop[2] = 1;
    n.keep_on = 1; n.keep_to = 1;
    CHECK(efs_raft_change(n.r[lid], 0x7) == EFS_ERR_BUSY,
          "new learners must catch up first");
    memset(&rejected, 0, sizeof(rejected));
    rejected.type = EFS_RAFT_MSG_AE_REP;
    rejected.from = 1; rejected.to = lid;
    rejected.term = efs_raft_term(n.r[lid]);
    rejected.match_index = idx - 1;
    CHECK(efs_raft_recv(n.r[lid], &rejected) == EFS_OK, "learner requests tail");
    CHECK(n.keep && n.keep->prev_index + n.keep->nentries >= idx,
          "committed solo tail is included in learner batch");
    n.keep_on = 0; msg_free_deep(n.keep); n.keep = NULL;
    free_n(&n, st, 3);
}

static void test_grow_3_to_5(void)
{
    struct net n;
    struct efs_raft_store *st[5];
    struct app app[5];
    struct efs_raft_cfg cfg;
    int lid;
    uint8_t cmd = 'G';
    uint64_t idx = 0;

    boot_n(&n, st, app, &cfg, 5, 0x7);
    CHECK(elect(&n, 20) == 1, "elect 3 of 5");
    lid = wait_voters(&n, 0x1f, 80);
    CHECK(lid >= 0, "grew to 5");
    CHECK(efs_raft_voters(n.r[lid]) == 0x1f, "voters 0x1f");
    CHECK(!efs_raft_joint(n.r[lid]), "cold");
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose 5");
    elect(&n, 8);
    CHECK(efs_raft_commit(n.r[lid]) >= idx, "commit after grow");
    CHECK(efs_raft_snapshot(n.r[3]) == EFS_OK, "snap joiner");
    efs_raft_free(n.r[3]);
    cfg.id = 3;
    cfg.store = st[3];
    cfg.store_ctx = st[3];
    cfg.app = &app[3];
    cfg.voters = 0x7;
    cfg.n = 3;
    n.r[3] = test_raft_new(&cfg);
    CHECK(n.r[3] && efs_raft_voters(n.r[3]) == 0x1f, "cfg survives snap");
    free_n(&n, st, 5);
}


/* Snapshot installation may overtake a previously queued AppendEntries.
 * Refusing its compacted prefix must leave the replica able to take the
 * leader's correctly rebased suffix, in both single and batched receive. */
static void test_snapshot_rejects_delayed_compacted_prefix(void)
{
    for (int batched = 0; batched < 2; batched++) {
        for (int kind = 0; kind < 4; kind++) {
            struct net n = { .n = 3, .cap_rep = 1 };
            struct app app = {0};
            struct efs_raft_cfg cfg = {0};
            struct efs_raft_store *st = efs_raft_mem_create();
            struct efs_raft_msg m;
            uint8_t image[13] = {0}, bytes[] = "ABCDE";
            CHECK(st != NULL, "compacted-prefix store");
            if (!st) continue;
            cfg.n = 3; cfg.id = 1; cfg.voters = 7;
            cfg.store = st; cfg.store_ctx = st; cfg.send = send_now; cfg.net = &n;
            cfg.apply = apply_cmd; cfg.app = &app; cfg.snap_chunk = snap_chunk;
            cfg.election_ticks = 10; cfg.heartbeat_ticks = 2;
            n.drop[0] = 1;
            n.r[1] = test_raft_new(&cfg);
            CHECK(n.r[1] != NULL, "compacted-prefix follower");
            if (!n.r[1]) { efs_raft_mem_free(st); continue; }
            wr32_t(image, 7); image[8] = 'D'; wr32_t(image + 9, 4);
            memset(&m, 0, sizeof(m));
            m.type = EFS_RAFT_MSG_SNAP_REQ; m.from = 0; m.to = 1; m.term = 1;
            m.last_log_index = 4; m.last_log_term = 1; m.leader_commit = 4;
            m.success = 1; m.nentries = 1;
            m.entries[0].cmd = image; m.entries[0].clen = sizeof(image);
            CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && app.snap_at == 4,
                  "snapshot installs before the delayed prefix arrives");
            memset(&m, 0, sizeof(m));
            m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 1;
            m.leader_commit = 5;
            m.nentries = kind == 0 ? 2 : kind == 1 ? 5 : 0;
            if (kind == 3) { m.prev_index = 4; m.prev_term = 2; }
            for (uint32_t i = 0; i < m.nentries; i++) {
                m.entries[i].term = 1; m.entries[i].cmd = bytes + i;
                m.entries[i].clen = 1;
            }
            n.cap_n = 0;
            int rc = batched ? efs_raft_recv_batch(n.r[1], &m, 1) : efs_raft_recv(n.r[1], &m);
            CHECK(rc == EFS_OK && n.cap_n == 1 && !n.cap_ok && n.cap_match == 4,
                  "compacted prefix refused with snapshot rebase hint");
            CHECK(efs_raft_applied(n.r[1]) == 4 && app.n == 4 && app.last == 'D',
                  "delayed prefix never changes the installed image");
            memset(&m, 0, sizeof(m));
            m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 1;
            m.prev_index = 4; m.prev_term = 1; m.leader_commit = 5; m.nentries = 1;
            m.entries[0].cmd = bytes + 4; m.entries[0].clen = 1; m.entries[0].term = 1;
            rc = batched ? efs_raft_recv_batch(n.r[1], &m, 1) : efs_raft_recv(n.r[1], &m);
            CHECK(rc == EFS_OK && n.cap_ok && n.cap_match == 5 &&
                  efs_raft_applied(n.r[1]) == 5 && app.n == 5 && app.last == 'E',
                  "valid suffix still replicates after compacted-prefix rejection");
            efs_raft_free(n.r[1]); efs_raft_mem_free(st);
        }
    }
}

/* K103: the leader's zero-prefix ReadIndex contact proves only leadership,
 * so a follower whose log starts above index 1 (snap_idx > 0) must answer it
 * as an acknowledgement. Rejecting it as "prev-compacted" made the leader
 * count a log mismatch, rewrite next_index to snap_idx + 1 and resend entries
 * the follower already held, once per read round. Delivery here goes through
 * efs_raft_recv, not efs_raft_read_control (which never had the problem). */
static void read_probe_fixture(struct net *n, struct efs_raft_store **st,
                               struct app *app, struct efs_raft_cfg *cfg,
                               int tail)
{
    uint8_t cmd = 'K';
    uint64_t idx = 0;
    int lid, i, f;

    boot_n(n, st, app, cfg, 3, 7);
    CHECK(elect(n, 20) == 1, "k103 fixture elects");
    lid = leader_id(n);
    for (i = 0; i < 5; i++)
        CHECK(efs_raft_propose(n->r[lid], &cmd, 1, &idx) == EFS_OK, "k103 early entry");
    elect(n, 8);
    for (f = 0; f < 3; f++)
        if (f != lid)
            CHECK(efs_raft_snapshot(n->r[f]) == EFS_OK, "k103 follower compacts");
    for (i = 0; i < 5; i++)
        CHECK(efs_raft_propose(n->r[lid], &cmd, 1, &idx) == EFS_OK, "k103 late entry");
    elect(n, 8);
    if (tail) {
        /* An unrelated local tail the leader has not sent: a probe reply must
         * not be the thing that ships it. */
        efs_raft_arm_durable(n->r[lid]);
        CHECK(efs_raft_propose_local(n->r[lid], &cmd, 1, &idx) == EFS_OK &&
              efs_raft_submit(n->r[lid], idx) == EFS_OK &&
              efs_raft_durable(n->r[lid], idx) == EFS_OK, "k103 unsent leader tail");
    }
}

static void test_read_probe_compacted_follower(void)
{
    for (int tail = 0; tail < 2; tail++) {
        struct net n;
        struct efs_raft_store *st[3];
        struct app app[3];
        struct efs_raft_cfg cfg;
        struct efs_raft_peer_progress pb[3], pa[3];
        struct efs_raft_log_progress lb[3], la[3];
        int lid, f, batches[3], ae[3];
        uint64_t commit;

        read_probe_fixture(&n, st, app, &cfg, tail);
        lid = leader_id(&n);
        commit = efs_raft_commit(n.r[lid]);
        n.snap_chunks = 0;
        for (f = 0; f < 3; f++) {
            if (f == lid) continue;
            CHECK(efs_raft_log_progress(n.r[f], &lb[f]) == EFS_OK && lb[f].snap_index > 0 &&
                  lb[f].snap_index < lb[f].last_index, "k103 follower is compacted below its tail");
            CHECK(efs_raft_peer_progress(n.r[lid], f, &pb[f]) == EFS_OK, "k103 progress before");
            batches[f] = n.batches[f];
            ae[f] = n.ae_requests[f];
        }
        CHECK(efs_raft_read_begin(n.r[lid]) == EFS_OK, "k103 read round begins");
        CHECK(efs_raft_read_ready(n.r[lid]), "k103 read completes on the probe replies alone");
        for (f = 0; f < 3; f++) {
            if (f == lid) continue;
            CHECK(efs_raft_log_progress(n.r[f], &la[f]) == EFS_OK &&
                  efs_raft_peer_progress(n.r[lid], f, &pa[f]) == EFS_OK, "k103 progress after");
            CHECK(la[f].rejects_sent == lb[f].rejects_sent, "k103 follower logs no prev-compacted rejection");
            CHECK(pa[f].rejects == pb[f].rejects, "k103 leader counts no peer rejection");
            CHECK(pa[f].next_index == pb[f].next_index && pa[f].match_index == pb[f].match_index,
                  "k103 probe reply leaves match and next unchanged");
            CHECK(n.batches[f] == batches[f] && pa[f].batches_sent == pb[f].batches_sent,
                  "k103 no AppendEntries with entries follows the probe");
            CHECK(n.ae_requests[f] == ae[f] + 1, "k103 exactly the probe went to the follower");
        }
        CHECK(n.snap_chunks == 0, "k103 no snapshot follows the probe");
        CHECK(efs_raft_commit(n.r[lid]) == commit, "k103 probe reply does not move commit");
        free_n(&n, st, 3);
    }
}

/* The follower's answer, delivered whole and batched, for the exact probe the
 * leader builds, and the requests that must still be refused. */
static void test_read_probe_compacted_reply(void)
{
    for (int batched = 0; batched < 2; batched++) {
        for (int kind = 0; kind < 4; kind++) {
            struct net n = { .n = 3, .cap_rep = 1 };
            struct app app = {0};
            struct efs_raft_cfg cfg = {0};
            struct efs_raft_store *st = efs_raft_mem_create();
            struct efs_raft_log_progress lp;
            struct efs_raft_msg m;
            uint8_t image[13] = {0};
            int rc;

            CHECK(st != NULL, "k103 reply store");
            if (!st) continue;
            /* kind 3: the follower is already in a newer term than the probe. */
            if (kind == 3) CHECK(st->save_hard(st, 3, -1) == EFS_OK, "k103 newer term");
            cfg.n = 3; cfg.id = 1; cfg.voters = 7;
            cfg.store = st; cfg.store_ctx = st; cfg.send = send_now; cfg.net = &n;
            cfg.apply = apply_cmd; cfg.app = &app; cfg.snap_chunk = snap_chunk;
            cfg.election_ticks = 10; cfg.heartbeat_ticks = 2;
            n.drop[0] = 1;
            n.r[1] = test_raft_new(&cfg);
            CHECK(n.r[1] != NULL, "k103 reply follower");
            if (!n.r[1]) { efs_raft_mem_free(st); continue; }
            if (kind != 3) {
                wr32_t(image, 7); image[8] = 'D'; wr32_t(image + 9, 4);
                memset(&m, 0, sizeof(m));
                m.type = EFS_RAFT_MSG_SNAP_REQ; m.from = 0; m.to = 1; m.term = 1;
                m.last_log_index = 4; m.last_log_term = 1; m.leader_commit = 4;
                m.success = 1; m.nentries = 1;
                m.entries[0].cmd = image; m.entries[0].clen = sizeof(image);
                CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && app.snap_at == 4, "k103 snapshot installs");
            } else {
                CHECK(efs_raft_term(n.r[1]) == 3, "k103 follower term 3");
            }
            memset(&m, 0, sizeof(m));
            m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 1;
            m.vote_granted = 1; m.last_log_index = 9; /* the read round's marker */
            if (kind == 1) m.vote_granted = 0;        /* ordinary empty AppendEntries */
            if (kind == 2) m.leader_commit = 4;       /* commit probe at a compacted prefix */
            n.cap_n = 0;
            rc = batched ? efs_raft_recv_batch(n.r[1], &m, 1) : efs_raft_recv(n.r[1], &m);
            CHECK(rc == EFS_OK && n.cap_n == 1, "k103 probe is answered");
            CHECK(efs_raft_log_progress(n.r[1], &lp) == EFS_OK, "k103 reply progress");
            if (kind == 0) {
                CHECK(n.cap_ok && n.cap_match == 0 && n.cap_read_context == 9 && lp.rejects_sent == 0,
                      "k103 compacted follower acknowledges the read probe");
            } else if (kind == 3) {
                CHECK(!n.cap_ok && lp.rejects_sent == 1 && efs_raft_term(n.r[1]) == 3,
                      "k103 stale-term probe is still refused");
            } else {
                CHECK(!n.cap_ok && n.cap_match == 4 && lp.rejects_sent == 1,
                      "k103 ordinary and commit AppendEntries at a compacted prefix still refused with the rebase hint");
            }
            efs_raft_free(n.r[1]); efs_raft_mem_free(st);
        }
    }
}

/* A follower in a newer term refuses the probe and the leader steps down. */
static void test_read_probe_newer_term_steps_down(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    struct efs_raft_msg m;
    int lid, f;

    read_probe_fixture(&n, st, app, &cfg, 0);
    lid = leader_id(&n);
    f = (lid + 1) % 3;
    /* A higher-term message from the third member moves f past the leader. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = (lid + 2) % 3; m.to = f;
    m.term = efs_raft_term(n.r[lid]) + 1;
    CHECK(efs_raft_recv(n.r[f], &m) == EFS_OK && efs_raft_term(n.r[f]) == m.term,
          "k103 follower moves to a newer term");
    n.capture_read = 1;
    CHECK(efs_raft_read_begin(n.r[lid]) == EFS_OK && n.read_req[f] && n.read_req[f]->vote_granted,
          "k103 probe captured for the newer-term follower");
    CHECK(efs_raft_recv(n.r[f], n.read_req[f]) == EFS_OK && n.read_reply[f] &&
          !n.read_reply[f]->success && n.read_reply[f]->term == m.term,
          "k103 newer-term follower refuses the probe and reports its term");
    CHECK(efs_raft_recv(n.r[lid], n.read_reply[f]) == EFS_OK &&
          efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER, "k103 leader steps down on the refusal");
    for (int i = 0; i < 3; i++) { msg_free_deep(n.read_req[i]); msg_free_deep(n.read_reply[i]); }
    free_n(&n, st, 3);
}

/* Resync withdraws election eligibility until a verified image installs.
 * A transfer/grant already queued before the operator's request must not
 * promote the very replica whose local state is being repaired. */
static void test_resync_fences_elections(void)
{
    for (int kind = 0; kind < 3; kind++) {
        struct net n;
        struct efs_raft_store *st[3];
        struct app app[3];
        struct efs_raft_cfg cfg;
        boot_n(&n, st, app, &cfg, 3, 0x7);
        CHECK(elect(&n, 40) == 1, "resync election fixture elected");
        int lid = leader_id(&n);
        if (lid < 0) { free_n(&n, st, 3); continue; }
        int target = (lid + 1) % 3;
        n.hold_transfer = 1;
        CHECK(efs_raft_transfer(n.r[lid], target) == EFS_OK && n.transfer,
              "resync fixture captured delayed transfer");
        if (!n.transfer) { free_n(&n, st, 3); continue; }
        if (kind == 2) {
            n.isolate[target] = 1;
            CHECK(efs_raft_recv(n.r[target], n.transfer) == EFS_OK &&
                  efs_raft_role(n.r[target]) == EFS_RAFT_CANDIDATE,
                  "candidate awaiting grants before resync");
        }
        uint64_t term = efs_raft_term(n.r[target]);
        CHECK(efs_raft_request_resync(n.r[target]) == EFS_OK &&
              efs_raft_resync_pending(n.r[target]), "resync requested");
        if (kind == 0)
            CHECK(efs_raft_recv(n.r[target], n.transfer) == EFS_OK,
                  "delayed transfer delivered while resync pending");
        else if (kind == 1) {
            n.isolate[target] = 1;
            for (int tick = 0; tick < 200; tick++)
                CHECK(efs_raft_tick(n.r[target]) == EFS_OK, "resync election timer");
        } else {
            struct efs_raft_msg grant;
            memset(&grant, 0, sizeof(grant));
            grant.type = EFS_RAFT_MSG_VOTE_REP;
            grant.from = lid; grant.to = target; grant.term = term;
            grant.vote_granted = 1;
            CHECK(efs_raft_recv(n.r[target], &grant) == EFS_OK,
                  "old candidate's delayed grant delivered after resync");
        }
        CHECK(efs_raft_role(n.r[target]) == EFS_RAFT_FOLLOWER &&
              efs_raft_term(n.r[target]) == term &&
              efs_raft_resync_pending(n.r[target]),
              "pending resync fences transfer, timer and delayed-grant elections");
        free_n(&n, st, 3);
    }
}

/* K548: a rebuilt member keeps its cut log over an empty store. It starts at its own snapshot index, not 0, so
 * only the resync request (from the import mark) holds it; an image older than that index is not installed, and the
 * one the leader cuts once asked is. */
static void test_resync_cut_log_empty_store(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    uint8_t cmd = 'a';
    uint64_t idx = 0;
    boot_n(&n, st, app, &cfg, 3, 0x7);
    cfg.snap_open = snap_open; cfg.snap_read = snap_read; cfg.snap_close = snap_close; cfg.snap_chunk = snap_chunk;
    for (int i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        cfg.id = i; cfg.store = cfg.store_ctx = st[i]; cfg.app = &app[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        n.r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(&n, 40) == 1, "k548 fixture elected");
    int lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    int f = (lid + 1) % 3;
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "k548 write 1");
    elect(&n, 4);
    CHECK(efs_raft_snapshot(n.r[lid]) == EFS_OK, "leader cuts early");
    cmd = 'b';
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "k548 write 2");
    elect(&n, 4);
    CHECK(efs_raft_snapshot(n.r[f]) == EFS_OK &&
          efs_raft_snap_index(n.r[f]) > efs_raft_snap_index(n.r[lid]), "member's cut is past the leader's");
    uint64_t cut = efs_raft_snap_index(n.r[f]);

    efs_raft_free(n.r[f]);
    memset(&app[f], 0, sizeof(app[f]));
    cfg.id = f; cfg.store = cfg.store_ctx = st[f]; cfg.app = &app[f];
    cfg.election_ticks = (uint32_t)(4 + f * 4);
    n.r[f] = test_raft_new(&cfg);
    CHECK(n.r[f] && efs_raft_applied(n.r[f]) == cut && app[f].n == 0,
          "a cut log attaches at its snapshot index over an empty store");
    CHECK(efs_raft_request_resync(n.r[f]) == EFS_OK, "the import mark's request");
    elect(&n, 20);
    CHECK(efs_raft_resync_pending(n.r[f]) && app[f].n == 0 && app[f].part_resets == 0,
          "an image older than the member's cut is not installed");
    CHECK(efs_raft_snap_wanted(n.r[lid]), "the leader is asked for a newer image");
    CHECK(efs_raft_snapshot(n.r[lid]) == EFS_OK && efs_raft_snap_index(n.r[lid]) >= cut, "leader cuts again");
    elect(&n, 40);
    CHECK(!efs_raft_resync_pending(n.r[f]) && app[f].n == app[lid].n && app[f].last == app[lid].last &&
          app[f].n > 0, "the current image installs");
    free_n(&n, st, 3);
}

/* K106: a member whose listener cannot accept refuses the leader's hand-over, and still campaigns on its own timer. */
static void test_listener_starved(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 40) == 1, "starved fixture elected");
    int lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    int target = (lid + 1) % 3;
    n.hold_transfer = 1;
    CHECK(efs_raft_transfer(n.r[lid], target) == EFS_OK && n.transfer, "starved fixture captured the hand-over");
    if (!n.transfer) { free_n(&n, st, 3); return; }
    uint64_t term = efs_raft_term(n.r[target]);
    efs_raft_set_listener_starved(n.r[target], 1);
    CHECK(efs_raft_recv(n.r[target], n.transfer) == EFS_OK &&
          efs_raft_role(n.r[target]) == EFS_RAFT_FOLLOWER && efs_raft_term(n.r[target]) == term,
          "a starved member refuses the hand-over and does not campaign");
    for (int tick = 0; tick < 400; tick++)
        CHECK(efs_raft_tick(n.r[target]) == EFS_OK, "starved election timer");
    CHECK(efs_raft_term(n.r[target]) > term,
          "a starved member campaigns on its own timer when no leader is heard");
    free_n(&n, st, 3);
    /* The leader learns a follower's starvation from its append replies and hands nothing over to it. */
    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 40) == 1, "advertise fixture elected");
    lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    target = (lid + 1) % 3;
    efs_raft_set_listener_starved(n.r[target], 1);
    elect(&n, 8);
    CHECK(efs_raft_transfer(n.r[lid], target) == EFS_ERR_BUSY && efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER,
          "no hand-over to a follower that reports a starved listener");
    /* The report and the liveness of the ack that carried it end together: at no tick is the target live and not starved. */
    n.drop[target] = 1;
    int edge_ok = 1;
    for (int tick = 0; tick < 60 && edge_ok; tick++) {
        edge_ok = efs_raft_tick(n.r[lid]) == EFS_OK && efs_raft_transfer(n.r[lid], target) != EFS_OK;
        if (efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER) edge_ok = 0;
    }
    CHECK(edge_ok, "a starved report never expires before the ack that carried it");
    n.drop[target] = 0;
    efs_raft_set_listener_starved(n.r[target], 0);
    elect(&n, 8);
    CHECK(efs_raft_transfer(n.r[lid], target) == EFS_OK, "hand-over resumes once the report clears");
    free_n(&n, st, 3);
    /* A starved leader hands over only on replies that arrived after it was starved. */
    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 40) == 1, "fresh-reply fixture elected");
    lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    CHECK(efs_raft_starved_peers_known(n.r[lid]), "healthy leader: nothing to wait for");
    efs_raft_set_listener_starved(n.r[lid], 1);
    CHECK(!efs_raft_starved_peers_known(n.r[lid]), "replies from before the flag are not an answer");
    elect(&n, 8);
    CHECK(efs_raft_starved_peers_known(n.r[lid]), "every voter has answered since the flag went up");
    free_n(&n, st, 3);
}

/* K399: a leader whose followers cannot reach it (every message TO it is dropped, its own appends and
 * heartbeats still arrive) must stop leading, or metadata calls routed to the group return EIO for as long as
 * its heartbeats keep the followers from campaigning. */
static void tick_all(struct net *n, int ticks)
{
    for (int t = 0; t < ticks; t++)
        for (int i = 0; i < n->n; i++) (void)efs_raft_tick(n->r[i]);
}

/* K545: a leader whose apply fails with EIO keeps its heartbeats, so nobody else is elected and no change is ever
 * applied where clients read it. It must give the group up, and lead again only once it applies. */
static void test_k545_apply_eio_leader_gives_up(void)
{
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};
    cfg.n=3;cfg.send=send_now;cfg.net=&n;cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=4+i*4;cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"k545 elects");
    int sick=leader_id(&n);uint64_t index=0;uint8_t cmd='K';
    app[sick].apply_eio=1;
    (void)efs_raft_propose(n.r[sick],&cmd,1,&index);
    tick_all(&n,200);
    int now=leader_id(&n);
    CHECK(now>=0 && now!=sick,"k545 a member that cannot apply gives up leadership");
    if(now>=0 && now!=sick) {
        CHECK(efs_raft_applied(n.r[now])>=index,"k545 the new leader applied the entry");
        tick_all(&n,200);
        CHECK(leader_id(&n)==now,"k545 the sick member does not take the group back");
    }
    /* every member sick: nobody leads; the storage comes back: somebody does */
    for(int i=0;i<3;i++)app[i].apply_eio=1;
    now=leader_id(&n);
    if(now>=0)(void)efs_raft_propose(n.r[now],&cmd,1,&index);
    tick_all(&n,200);
    CHECK(leader_id(&n)<0,"k545 no leader while no member can apply");
    for(int i=0;i<3;i++)app[i].apply_eio=0;
    tick_all(&n,200);
    now=leader_id(&n);
    CHECK(now>=0 && efs_raft_applied(n.r[now])>=index,"k545 a leader again once apply works");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* K545/K507: a failed apply is retried once per election timeout, not on every message: the store counts attempts over
 * a time, and a member must not spin on a drive that fails. It applies again within a timeout of the fault ending. */
static void test_k545_apply_retry_paced(void)
{
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};
    cfg.n=3;cfg.send=send_now;cfg.net=&n;cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;cfg.election_ticks=20;
    for(int i=0;i<3;i++) {
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,200)==1,"k545 pace elects");
    int lead=leader_id(&n),sick=(lead+1)%3;uint64_t index=0;uint8_t cmd='K';
    app[sick].apply_eio=1;
    (void)efs_raft_propose(n.r[lead],&cmd,1,&index);
    tick_all(&n,400);
    CHECK(app[sick].eio_tries>=3 && app[sick].eio_tries<=400/20+1,"k545 one apply retry per election timeout");
    CHECK(efs_raft_apply_failed(n.r[sick]),"k545 reads are refused while the apply fails");
    app[sick].apply_eio=0;
    tick_all(&n,40);
    CHECK(efs_raft_applied(n.r[sick])>=index,"k545 the member applies again within a timeout");
    CHECK(!efs_raft_apply_failed(n.r[sick]),"k545 reads are back on after the first good apply");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* K545 (e): a leader that cannot apply for lack of memory gives the group up like one with a failed drive, but its
 * store is sound: efs_raft_apply_failed stays 0, which is what keeps the host's reads and reclaim deleter running. */
static void test_k545_apply_nomem_leader_gives_up(void)
{
    struct net n={.n=3};struct app app[3]={0};struct efs_raft_store *store[3];
    struct efs_raft_cfg cfg={0};
    cfg.n=3;cfg.send=send_now;cfg.net=&n;cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        store[i]=efs_raft_mem_create();cfg.id=i;cfg.store=store[i];cfg.store_ctx=store[i];
        cfg.election_ticks=4+i*4;cfg.app=&app[i];n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"k545 nomem elects");
    int sick=leader_id(&n);uint64_t index=0;uint8_t cmd='K';
    app[sick].apply_nomem=1;
    (void)efs_raft_propose(n.r[sick],&cmd,1,&index);
    tick_all(&n,200);
    int now=leader_id(&n);
    CHECK(now>=0 && now!=sick,"k545 a member out of memory for apply gives up leadership");
    CHECK(!efs_raft_apply_failed(n.r[sick]),"k545 lack of memory stops no reads and no reclaim");
    app[sick].apply_nomem=0;
    tick_all(&n,200);
    CHECK(efs_raft_applied(n.r[sick])>=index,"k545 it applies again once memory is there");
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(store[i]);}
}

/* K545: what the leader's pump does not do while its apply read blocks: nothing is sent and nothing arrives, for both
 * groups it leads; the other two members run on. */
static struct { struct net *n[2]; int sick[2], ticks, elected[2], tries_leading, tries; } k545_h;

static void k545_hold(struct app *a)
{
    int g = a->k545_g;
    struct efs_raft *me = k545_h.n[g]->r[k545_h.sick[g]];
    k545_h.tries_leading += efs_raft_role(me) == EFS_RAFT_LEADER;
    if (k545_h.tries++) return; /* only the first read blocks */
    for (int i = 0; i < 2; i++) k545_h.n[i]->drop[k545_h.sick[i]] = 1;
    for (int t = 1; t <= k545_h.ticks; t++)
        for (int i = 0; i < 2; i++) {
            struct net *n = k545_h.n[i];
            for (int m = 0; m < n->n; m++)
                if (m != k545_h.sick[i]) (void)efs_raft_tick(n->r[m]);
            int now = leader_id(n);
            if (!k545_h.elected[i] && now >= 0 && now != k545_h.sick[i]) k545_h.elected[i] = t;
        }
    /* stays cut off until the unit has looked: no reply with a newer term may be what takes its lead */
}

/* Two groups led by member 0: heartbeat 10, election timeout 100 ticks there, 120 and 140 on the others; 5 ms a tick. */
static void k545_boot(struct net *n, struct efs_raft_store **store, struct efs_raft_store *wrap, struct app *app)
{
    struct efs_raft_cfg cfg = {0};
    cfg.n = 3; cfg.send = send_now; cfg.net = n; cfg.apply = apply_cmd; cfg.heartbeat_ticks = 10;
    for (int i = 0; i < 3; i++) {
        store[i] = efs_raft_mem_create(); wrap[i] = *store[i]; cfg.id = i; cfg.store = &wrap[i];
        cfg.store_ctx = store[i]; cfg.election_ticks = i ? 100 + i * 20 : 100; cfg.app = &app[i];
        n->r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(n, 400) == 1 && leader_id(n) == 0, "k545 member 0 leads");
}

/* K545: the first apply read that fails on a leader ends its lead at once; the other tries are made as a follower. */
static void test_k545_first_failed_read_steps_down(void)
{
    static struct net n[2];
    struct efs_raft_store *store[2][3], wrap[2][3];
    struct app app[2][3];
    uint64_t at[2] = {0, 0};
    uint8_t cmd = 'K';

    memset(n, 0, sizeof(n)); memset(app, 0, sizeof(app)); memset(&k545_h, 0, sizeof(k545_h));
    for (int i = 0; i < 3; i++) app[1][i].k545_g = 1;
    for (int i = 0; i < 2; i++) { n[i].n = 3; k545_boot(&n[i], store[i], wrap[i], app[i]); k545_h.n[i] = &n[i]; }
    /* Commit the entry with the apply parked, so both followers hold it; then one reply handed to the leader as its
     * own receive runs the failing read (not nested in a follower's send). */
    app[0][0].park_apply = 1;
    (void)efs_raft_propose(n[0].r[0], &cmd, 1, &at[0]);
    for (int t = 0; t < 20; t++) tick_all(&n[0], 1);
    CHECK(efs_raft_commit(n[0].r[0]) >= at[0] && efs_raft_applied(n[0].r[1]) >= at[0] &&
          efs_raft_applied(n[0].r[2]) >= at[0], "k545 both followers hold the entry");
    app[0][0].park_apply = 0; app[0][0].apply_eio = 1; app[0][0].hold = k545_hold;
    k545_h.ticks = 600; /* H: 3 s */
    struct efs_raft_msg rep = {0};
    rep.type = EFS_RAFT_MSG_AE_REP; rep.from = 1; rep.to = 0; rep.term = efs_raft_term(n[0].r[0]);
    rep.success = 1; rep.match_index = at[0];
    (void)efs_raft_recv(n[0].r[0], &rep);
    CHECK(k545_h.tries == 1, "k545 the read blocked once");
    CHECK(efs_raft_role(n[0].r[0]) != EFS_RAFT_LEADER, "k545 it no longer leads when the failed read returns");
    for (int g = 0; g < 2; g++) n[g].drop[0] = 0;
    printf("    k545 hold 600 ticks: the others elected after %d ticks (group A), %d (group B); 5 ms a tick\n",
           k545_h.elected[0], k545_h.elected[1]);
    for (int t = 0; t < 1000 && k545_h.tries < 3; t++) tick_all(&n[0], 1);
    CHECK(k545_h.tries >= 3 && k545_h.tries_leading == 1, "k545 tries two and three are made as a follower");
    int now = leader_id(&n[0]);
    CHECK(now > 0, "k545 another member leads");
    if (now > 0) {
        CHECK(!efs_raft_propose(n[0].r[now], &cmd, 1, &at[0]), "k545 a proposal is taken");
        for (int t = 0; t < 20; t++) tick_all(&n[0], 1);
        CHECK(efs_raft_applied(n[0].r[now]) >= at[0], "k545 the proposal succeeds");
    }
    /* "Works again": the same command applies; the member may lead again without a restart. */
    app[0][0].apply_eio = 0;
    for (int t = 0; t < 400; t++) tick_all(&n[0], 1);
    CHECK(!efs_raft_apply_failed(n[0].r[0]), "k545 a read that failed once ends when the command applies");
    /* And it may lead again, without a restart. */
    if (now > 0) n[0].drop[now] = 1;
    for (int t = 0; t < 2000 && leader_id(&n[0]) != 0; t++) tick_all(&n[0], 1);
    CHECK(leader_id(&n[0]) == 0, "k545 the member leads again");
    for (int g = 0; g < 2; g++)
        for (int i = 0; i < 3; i++) { efs_raft_free(n[g].r[i]); efs_raft_mem_free(store[g][i]); }
}

static int k545_appends;
static int k545_append_fails(void *ctx, uint64_t index, uint64_t term, const uint8_t *cmd, uint32_t clen)
{
    (void)ctx; (void)index; (void)term; (void)cmd; (void)clen;
    k545_appends++;
    return EFS_ERR_IO;
}

/* K545: a leader whose log append fails leaves at once; io_failed lasts until a restart. */
static void test_k545_append_failed_leader_leaves(void)
{
    static struct net n;
    struct efs_raft_store *store[3], wrap[3];
    struct app app[3];
    uint64_t at = 0;
    uint8_t cmd = 'K';

    memset(&n, 0, sizeof(n)); memset(app, 0, sizeof(app)); k545_appends = 0;
    n.n = 3; k545_boot(&n, store, wrap, app);
    wrap[0].append = k545_append_fails;
    CHECK(efs_raft_propose(n.r[0], &cmd, 1, &at) == EFS_ERR_IO, "k545 the append fails");
    CHECK(efs_raft_role(n.r[0]) != EFS_RAFT_LEADER, "k545 it steps down in the same call");
    CHECK(efs_raft_propose(n.r[0], &cmd, 1, &at) == EFS_ERR_NOT_PRIMARY && k545_appends == 1,
          "k545 a later proposal is refused, the log not tried again");
    n.drop[0] = 1; /* the test's transport hands a fenced member's refusal back to the sender; a wire does not */
    int now = -1;
    for (int t = 0; t < 1000 && (now = leader_id(&n)) <= 0; t++) tick_all(&n, 1);
    CHECK(now > 0, "k545 another member leads");
    if (now > 0) {
        CHECK(!efs_raft_propose(n.r[now], &cmd, 1, &at), "k545 a proposal is taken after the append failure");
        for (int t = 0; t < 20; t++) tick_all(&n, 1);
        CHECK(efs_raft_applied(n.r[now]) >= at, "k545 and it succeeds");
    }
    for (int i = 0; i < 3; i++) { efs_raft_free(n.r[i]); efs_raft_mem_free(store[i]); }
}

static void k399_reply_m(struct net *n, int lid, int from, int success, uint64_t match)
{
    struct efs_raft_msg m;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP;
    m.from = from;
    m.to = lid;
    m.group = 0;
    m.term = efs_raft_term(n->r[lid]);
    m.boot_id = 1;
    m.success = success;
    m.match_index = match;
    (void)efs_raft_recv(n->r[lid], &m);
}

static void k399_reply(struct net *n, int lid, int from, int success)
{
    k399_reply_m(n, lid, from, success, 0);
}

/* K399: a refusal (the follower's log is behind) proves the link works, so it keeps the leader. */
static void test_k399_refusal_counts_as_heard(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 40) == 1, "k399 refusal fixture elected");
    int lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    n.drop[lid] = 1;
    for (int t = 0; t < 3000; t++) {
        if (t % 2 == 0) { /* every two ticks: inside any window */
            k399_reply(&n, lid, (lid + 1) % 3, 0);
            k399_reply(&n, lid, (lid + 2) % 3, 0);
        }
        (void)efs_raft_tick(n.r[lid]);
    }
    CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER, "k399: refusals keep a leader whose followers answer");
    free_n(&n, st, 3);
}

/* K399: one follower heard every gap ticks. The leader keeps its role at a gap of 2*election_ticks
 * and steps down at one more tick. */
static void test_k399_window_edge(void)
{
    for (int pass = 0; pass < 2; pass++) {
        struct net n;
        struct efs_raft_store *st[3];
        struct app app[3];
        struct efs_raft_cfg cfg;
        boot_n(&n, st, app, &cfg, 3, 0x7);
        CHECK(elect(&n, 40) == 1, "k399 window fixture elected");
        int lid = leader_id(&n);
        if (lid < 0) { free_n(&n, st, 3); return; }
        uint32_t et = (uint32_t)(4 + lid * 4);
        uint32_t gap = 2u * et + (uint32_t)pass;
        int stepped = 0;
        n.drop[lid] = 1;
        for (uint32_t t = 0; t < 20u * gap; t++) {
            if (t % gap == 0)
                k399_reply(&n, lid, (lid + 1) % 3, 1);
            (void)efs_raft_tick(n.r[lid]);
            if (efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER) { stepped = 1; break; }
        }
        if (pass == 0)
            CHECK(!stepped, "k399: a reply exactly 2*election_ticks old keeps the leader");
        else
            CHECK(stepped, "k399: a reply older than 2*election_ticks no longer keeps the leader");
        free_n(&n, st, 3);
    }
}

/* K399: during a joint change (3 -> 4) the leader needs a majority of both sets: old 2 of 3 and
 * new 3 of 4. Replies are held so the joint entry stays uncommitted; the learner's catch-up is
 * injected by hand. One follower heard is not enough; two followers heard are. */
static void test_k399_joint_needs_both_sets(void)
{
    for (int two = 0; two < 2; two++) {
        struct net n;
        struct efs_raft_store *st[4];
        struct app app[4];
        struct efs_raft_cfg cfg;
        boot_n(&n, st, app, &cfg, 4, 0x7);
        CHECK(elect(&n, 40) == 1, "k399 joint fixture elected");
        int lid = leader_id(&n);
        if (lid < 0) { free_n(&n, st, 4); return; }
        n.hold_ae_replies = 1;
        int joint = 0;
        for (int t = 0; t < 200 && !joint; t++) {
            k399_reply_m(&n, lid, 3, 1, efs_raft_commit(n.r[lid])); /* learner caught up */
            if (efs_raft_change(n.r[lid], 0xf) == EFS_OK)
                joint = 1; /* appended, not committed: ticks start only after this */
            else
                elect(&n, 1);
        }
        CHECK(joint, "k399 joint change began");
        CHECK(joint && efs_raft_change(n.r[lid], 0xf) == EFS_ERR_BUSY,
              "k399 joint entry is in the log (a second change is refused while it is pending)");
        if (!joint) { free_n(&n, st, 4); continue; }
        int lead = lid;
        n.drop[lid] = 1;
        for (int t = 0; t < 40; t++) {
            if (t % 2 == 0) {
                if (!two) k399_reply(&n, lead, (lead + 1) % 3, 1);
                else {
                    k399_reply(&n, lead, (lead + 1) % 3, 1);
                    k399_reply(&n, lead, (lead + 2) % 3, 1);
                }
            }
            (void)efs_raft_tick(n.r[lead]);
        }
        if (two)
            CHECK(efs_raft_role(n.r[lead]) == EFS_RAFT_LEADER,
                  "k399 joint: a majority of both sets keeps the leader");
        else
            CHECK(efs_raft_role(n.r[lead]) != EFS_RAFT_LEADER,
                  "k399 joint: a majority of the old set alone does not keep the leader");
        free_n(&n, st, 4);
    }
}

/* K399 window edge: a reply delivered just before the tick, after a
 * gap of 2*election_ticks-1, keeps the leader. This does NOT test a stalled inbox:
 * the harness has no queued inbox, so the stall case is untested (K399 page). */
static void test_k399_reply_at_window_edge_before_tick(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 40) == 1, "k399 window-edge fixture elected");
    int lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    n.drop[lid] = 1;
    uint32_t et = (uint32_t)(4 + lid * 4);
    for (int w = 0; w < 10; w++) {
        for (uint32_t t = 0; t + 1 < 2u * et; t++)
            (void)efs_raft_tick(n.r[lid]);
        /* delivery is synchronous here: the reply is applied at once, before the next tick */
        k399_reply(&n, lid, (lid + 1) % 3, 1);
        (void)efs_raft_tick(n.r[lid]);
        CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER, "k399 window edge: a reply just before the tick keeps the leader");
        if (efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER) break;
    }
    free_n(&n, st, 3);
}

static void k399_reply_from(struct net *n, int lid, int from, int success, uint64_t boot)
{
    struct efs_raft_msg m;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP;
    m.from = from;
    m.to = lid;
    m.group = 0;
    m.term = efs_raft_term(n->r[lid]);
    m.boot_id = boot;
    m.success = success;
    (void)efs_raft_recv(n->r[lid], &m);
}

/* K399: only a current voter's reply is contact. Node 3 is booted but not a voter; its replies
 * alone must not keep the leader. */
static void test_k399_nonvoter_reply_not_contact(void)
{
    struct net n;
    struct efs_raft_store *st[4];
    struct app app[4];
    struct efs_raft_cfg cfg;
    boot_n(&n, st, app, &cfg, 4, 0x7);
    n.drop[3] = 1;
    CHECK(elect(&n, 40) == 1, "k399 nonvoter fixture elected");
    int lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 4); return; }
    n.drop[3] = 0;
    n.drop[lid] = 1;
    for (int t = 0; t < 3000; t++) {
        if (t % 2 == 0)
            k399_reply_from(&n, lid, 3, 1, 1);
        (void)efs_raft_tick(n.r[lid]);
    }
    CHECK(efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER,
          "k399: a non-voter's replies do not keep the leader");
    free_n(&n, st, 4);
}

/* K399: a reply from a stale incarnation of a voter is not contact. The voter first announces boot 2,
 * then only boot 1 replies arrive. */
static void test_k399_stale_incarnation_not_contact(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 40) == 1, "k399 incarnation fixture elected");
    int lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    int f = (lid + 1) % 3;
    n.drop[lid] = 1;
    k399_reply_from(&n, lid, f, 1, 2); /* the new incarnation */
    for (int t = 0; t < 3000; t++) {
        if (t % 2 == 0)
            k399_reply_from(&n, lid, f, 1, 1); /* the old incarnation, delayed */
        (void)efs_raft_tick(n.r[lid]);
    }
    CHECK(efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER,
          "k399: a stale-incarnation reply does not keep the leader");
    free_n(&n, st, 3);
}

/* K399 stated limit: a delayed same-term duplicate from a current voter counts as contact while the
 * leader still leads, because no reply type carries a send-window echo. A duplicate arriving after
 * the leader has stepped down cannot bring it back. */
/* K399 duplicates: a same-term ACK repeated by a current voter while the leader still
 * leads counts again (the stated limit: a delayed same-term duplicate inside the window
 * refreshes contact). Without the duplicate the leader steps down by window+2. */
static void test_k399_duplicate_limit(void)
{
    for (int dup = 0; dup < 2; dup++) {
        struct net n;
        struct efs_raft_store *st[3];
        struct app app[3];
        struct efs_raft_cfg cfg;
        boot_n(&n, st, app, &cfg, 3, 0x7);
        CHECK(elect(&n, 40) == 1, "k399 duplicate fixture elected");
        int lid = leader_id(&n);
        if (lid < 0) { free_n(&n, st, 3); return; }
        uint32_t window = 2u * (uint32_t)(4 + lid * 4);
        int f = (lid + 1) % 3;
        n.drop[lid] = 1;
        k399_reply_from(&n, lid, f, 1, 1); /* the fresh reply */
        for (uint32_t t = 1; t <= window + 2; t++) {
            if (dup && t == window - 1)
                k399_reply_from(&n, lid, f, 1, 1); /* same-term duplicate while leading */
            (void)efs_raft_tick(n.r[lid]);
        }
        if (dup)
            CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER,
                  "k399: a same-term duplicate from a current voter inside the window still counts");
        else
            CHECK(efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER,
                  "k399: a single reply steps the leader down within one window");
        free_n(&n, st, 3);
    }
}

/* K399: a delayed reply from an older term is not contact, even from a voter at its current
 * incarnation: a leader that hears only that reply steps down as if it heard nobody. */
static void test_k399_old_term_not_contact(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    /* Two voters, nodes 0 and 1; node 2 is a non-voter. starved_peers_known returns 0
     * while any live voter has not answered since the flag went up, and it skips
     * non-voters (raft.c:3063). With a third live voter silent, the probe could not
     * flip the result, so the third node is kept out of the voter set. */
    boot_n(&n, st, app, &cfg, 3, 0x3);
    CHECK(elect(&n, 40) == 1, "k399 old-term fixture elected");
    int lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    /* the sender must be a voter, or the probe is dropped and the checks pass vacuously */
    CHECK(lid == 0 || lid == 1, "k399 old-term: the leader is a voter");
    int f = lid == 0 ? 1 : 0;
    uint64_t cur = efs_raft_term(n.r[lid]);
    CHECK(cur >= 1, "k399 old-term fixture has a term");
    n.drop[lid] = 1;
    /* Before any tick: a stale-term probe must not move the ack state or the read round.
     * starved_peers_known reads peer_ack_bits/peer_ack_tick/peer_reply_seq; read_pending
     * and read_ready read read_in_flight (a quorum would turn 1 into 2 and show in
     * read_ready). This cell does not separately check read_acks. */
    efs_raft_set_listener_starved(n.r[lid], 0);
    efs_raft_set_listener_starved(n.r[lid], 1); /* a fresh transition snapshots starved_seq */
    int starved0 = efs_raft_starved_peers_known(n.r[lid]);
    CHECK(efs_raft_read_begin(n.r[lid]) == EFS_OK, "k399 old-term: a read round begins");
    CHECK(efs_raft_read_pending(n.r[lid]) == 1, "k399 old-term: the round is in flight");
    int ready0 = efs_raft_read_ready(n.r[lid]);
    struct efs_raft_msg stale;
    memset(&stale, 0, sizeof(stale));
    stale.type = EFS_RAFT_MSG_AE_REP;
    stale.from = f;
    stale.to = lid;
    stale.group = 0;
    stale.term = cur - 1;
    stale.boot_id = 1;
    stale.success = 1;
    stale.vote_granted = 1;
    stale.match_index = 0;
    stale.last_log_index = efs_raft_read_round(n.r[lid]);
    (void)efs_raft_read_control(n.r[lid], &stale);
    CHECK(efs_raft_starved_peers_known(n.r[lid]) == starved0,
          "k399 old-term: a stale-term reply does not change peer_ack_bits");
    CHECK(efs_raft_read_pending(n.r[lid]) == 1 && efs_raft_read_ready(n.r[lid]) == ready0,
          "k399 old-term: a stale-term reply does not change read_in_flight");
    for (int t = 0; t < 3000; t++) {
        if (t % 2 == 0) {
            struct efs_raft_msg m;
            memset(&m, 0, sizeof(m));
            m.type = EFS_RAFT_MSG_AE_REP;
            m.from = f;
            m.to = lid;
            m.group = 0;
            m.term = cur - 1; /* the old term */
            m.boot_id = 1;
            m.success = 1;
            m.vote_granted = 1; /* a probe ACK: a stamp needs match <= known match */
            m.match_index = 0;
            (void)efs_raft_read_control(n.r[lid], &m); /* the stamp path: an old-term probe ACK */
        }
        (void)efs_raft_tick(n.r[lid]);
    }
    CHECK(efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER,
          "k399: an old-term reply does not keep the leader");
    free_n(&n, st, 3);
}

static void test_k399_deaf_leader(void)
{
    for (int both = 0; both < 2; both++) {
        struct net n;
        struct efs_raft_store *st[3];
        struct app app[3];
        struct efs_raft_cfg cfg;
        boot_n(&n, st, app, &cfg, 3, 0x7);
        CHECK(elect(&n, 40) == 1, "k399 fixture elected");
        int lid = leader_id(&n);
        if (lid < 0) { free_n(&n, st, 3); return; }
        tick_all(&n, 100);
        uint64_t term = efs_raft_term(n.r[lid]), idx = 0;
        n.drop[lid] = 1;
        n.isolate[lid] = both;
        CHECK(efs_raft_propose(n.r[lid], (const uint8_t *)"x", 1, &idx) == EFS_OK, "k399 propose");
        tick_all(&n, 3000);
        int others_lead = 0;
        uint64_t others_term = 0, others_commit = 0;
        for (int i = 0; i < 3; i++) {
            if (i == lid || efs_raft_role(n.r[i]) != EFS_RAFT_LEADER) continue;
            others_lead++;
            others_term = efs_raft_term(n.r[i]);
            others_commit = efs_raft_commit(n.r[i]);
        }
        CHECK(others_lead == 1 && others_term == term + 1,
              "k399: the followers elect at the next term");
        CHECK(others_commit >= idx, "k399: the proposal's index commits on the new leader");
        if (!both)
            CHECK(efs_raft_term(n.r[lid]) == term, "k399: a deaf leader's term does not move");
        CHECK(efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER,
              both ? "k399 control: the cut-off leader stops leading"
                   : "k399: a leader that hears no follower stops leading");
        free_n(&n, st, 3);
    }
}

/* K367: the frame another thread may send for a leader, and every way it is withdrawn. */
static void test_beat_probe(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    struct efs_raft_msg m;
    uint8_t cmd = 'B';
    uint64_t term, commit;
    int lid, a, b;

    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 30) == 1, "elect");
    lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    a = (lid + 1) % 3;
    b = (lid + 2) % 3;
    CHECK(!efs_raft_beat(n.r[lid], lid, &m), "no probe to self");
    CHECK(!efs_raft_beat(n.r[a], b, &m), "a follower has no probe");
    n.drop[a] = 1;
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, NULL) == EFS_OK, "write without a");
    elect(&n, 4);
    commit = efs_raft_commit(n.r[lid]);
    CHECK(efs_raft_beat(n.r[lid], a, &m) == 1, "probe to a lagging peer");
    CHECK(m.prev_index < commit && m.nentries == 0 && m.last_log_index == 0, "probe at the peer's match");
    n.drop[a] = 0;
    term = efs_raft_term(n.r[lid]);
    CHECK(efs_raft_recv(n.r[a], &m) == EFS_OK, "follower takes the probe");
    CHECK(leader_id(&n) == lid && efs_raft_term(n.r[a]) == term, "nothing moved");

    retracts = 0;
    CHECK(efs_raft_step_down(n.r[lid]) == EFS_OK, "step down");
    CHECK(retracts == 1 && !efs_raft_beat(n.r[lid], a, &m), "step down retracts");
    free_n(&n, st, 3);

    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 30) == 1, "elect again");
    lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    a = (lid + 1) % 3;
    b = (lid + 2) % 3;
    retracts = 0;
    CHECK(wait_voters(&n, 0x7u & ~(1u << b), 60) == lid, "remove b");
    CHECK(retracts >= 1 && !efs_raft_beat(n.r[lid], b, &m), "removed peer has no probe");
    CHECK(efs_raft_beat(n.r[lid], a, &m) == 1, "the other keeps one");
    retracts = 0;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP;
    m.group = cfg.group;
    m.from = a;
    m.to = lid;
    m.term = efs_raft_term(n.r[lid]) + 1;
    m.boot_id = 1;
    CHECK(efs_raft_recv(n.r[lid], &m) == EFS_OK, "newer term");
    CHECK(retracts == 1 && !efs_raft_beat(n.r[lid], a, &m), "newer term retracts");
    free_n(&n, st, 3);
}

static void test_leadership_transfer(void)
{
    for (int count = 3; count <= 4; count++) {
        struct net n;
        struct efs_raft_store *st[4];
        struct app app[4];
        struct efs_raft_cfg cfg;
        uint8_t cmd = 'T';
        uint64_t idx = 0, term;
        int lid, target;
        boot_n(&n, st, app, &cfg, count, (1u << count)-1);
        CHECK(elect(&n, 40) == 1, "transfer fixture elected");
        lid = leader_id(&n);
        if (lid < 0) { free_n(&n, st, count); return; }
        target = (lid+1)%count;
        CHECK(efs_raft_transfer(n.r[lid], lid) == EFS_ERR_INVAL, "self transfer refused");
        CHECK(efs_raft_transfer(n.r[lid], EFS_RAFT_MAX_PEERS-1) == EFS_ERR_INVAL,
              "nonvoter transfer refused");
        CHECK(efs_raft_transfer(n.r[target], lid) == EFS_ERR_NOT_PRIMARY,
              "follower cannot transfer leadership");
        n.drop[target] = 1;
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "write while target behind");
        elect(&n, 8);
        CHECK(efs_raft_commit(n.r[lid]) >= idx, "quorum write without target");
        CHECK(efs_raft_transfer(n.r[lid], target) == EFS_ERR_BUSY,
              "behind target cannot receive transfer");
        CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER, "refused transfer retains leader");
        n.drop[target] = 0; elect(&n, 8);
        CHECK(efs_raft_read_begin(n.r[lid]) == EFS_OK && efs_raft_read_ready(n.r[lid]),
              "old leader has read authority before transfer");
        term = efs_raft_term(n.r[lid]);
        CHECK(efs_raft_transfer(n.r[lid], target) == EFS_OK, "caught-up transfer submitted");
        CHECK(leader_id(&n) == target && efs_raft_term(n.r[target]) > term,
              "target wins a new quorum election");
        CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_FOLLOWER &&
              !efs_raft_read_ready(n.r[lid]), "old leader read authority fenced");
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, NULL) == EFS_ERR_NOT_PRIMARY,
              "old leader refuses new writes");
        CHECK(efs_raft_commit(n.r[target]) >= idx && app[target].last == cmd,
              "new leader preserves committed bytes");
        free_n(&n, st, count);
    }
    {
        struct net n;
        struct efs_raft_store *st[4];struct app app[4];struct efs_raft_cfg cfg;
        uint8_t cmd='Q';uint64_t idx=0;int lid,target;
        boot_n(&n,st,app,&cfg,4,0xf);elect(&n,40);lid=leader_id(&n);
        if(lid<0){CHECK(0,"partition transfer leader");free_n(&n,st,4);return;}
        target=(lid+1)%4;
        CHECK(efs_raft_propose(n.r[lid],&cmd,1,&idx)==EFS_OK,"partition source write");elect(&n,8);
        for(int i=0;i<4;i++)if(i!=lid&&i!=target)n.drop[i]=1;
        CHECK(efs_raft_transfer(n.r[lid],target)==EFS_OK,"partition transfer submitted");
        CHECK(elect(&n,40)==0,"two voters cannot win transfer election");
        CHECK(!efs_raft_read_quorum(n.r[target]),"transfer cannot manufacture read quorum");
        CHECK(efs_raft_commit(n.r[target])==idx,"partition transfer cannot advance commit");
        for(int i=0;i<4;i++)n.drop[i]=0;
        CHECK(elect(&n,60)==1,"quorum recovery after failed transfer");
        lid=leader_id(&n);CHECK(lid>=0 && efs_raft_commit(n.r[lid])>=idx && app[lid].last==cmd,
                                  "failed transfer preserved committed history");
        free_n(&n,st,4);
    }
    {
        struct net n;struct efs_raft_store *st[3];struct app app[3];struct efs_raft_cfg cfg;
        uint8_t cmd='L';uint64_t idx=0,term;int lid,target;
        boot_n(&n,st,app,&cfg,3,0x7);elect(&n,30);lid=leader_id(&n);
        if(lid<0){CHECK(0,"delayed transfer leader");free_n(&n,st,3);return;}
        target=(lid+1)%3;efs_raft_propose(n.r[lid],&cmd,1,&idx);elect(&n,8);
        n.hold_transfer=1;
        CHECK(efs_raft_transfer(n.r[lid],target)==EFS_OK && n.transfer,"lost trigger captured");
        CHECK(efs_raft_role(n.r[lid])==EFS_RAFT_FOLLOWER,"lost trigger still fences source");
        term=efs_raft_term(n.r[target]);
        if(n.transfer) {
            struct efs_raft_msg bad=*n.transfer;
            bad.last_log_index++;
            CHECK(efs_raft_recv(n.r[target],&bad)==EFS_OK && efs_raft_term(n.r[target])==term,
                  "wrong tail trigger cannot campaign");
            bad=*n.transfer;bad.prev_index=0xf;
            CHECK(efs_raft_recv(n.r[target],&bad)==EFS_OK && efs_raft_term(n.r[target])==term,
                  "wrong membership trigger cannot campaign");
            bad=*n.transfer;bad.from=(target+1)%3;
            if(bad.from==lid)bad.from=(bad.from+1)%3;
            CHECK(efs_raft_recv(n.r[target],&bad)==EFS_OK && efs_raft_term(n.r[target])==term,
                  "nonleader trigger cannot campaign");
        }
        CHECK(elect(&n,60)==1,"lost trigger recovers by normal election");
        term=efs_raft_term(n.r[target]);
        CHECK(n.transfer && efs_raft_recv(n.r[target],n.transfer)==EFS_OK &&
              efs_raft_term(n.r[target])==term,"delayed stale trigger cannot bump term");
        if(n.transfer){struct efs_raft_msg forged=*n.transfer;forged.term=term+100;
            CHECK(efs_raft_recv(n.r[target],&forged)==EFS_OK && efs_raft_term(n.r[target])==term,
                  "future-term nonleader trigger cannot start election");}
        free_n(&n,st,3);
    }
    {
        struct net n;struct efs_raft_store *st[3];struct app app[3];struct efs_raft_cfg cfg;
        int lid,target;boot_n(&n,st,app,&cfg,3,0x7);elect(&n,30);lid=leader_id(&n);
        if(lid<0){CHECK(0,"unavailable transfer leader");free_n(&n,st,3);return;}
        target=(lid+1)%3;n.drop[target]=1;
        elect(&n,8);
        CHECK(efs_raft_transfer(n.r[lid],target)==EFS_ERR_BUSY &&
              efs_raft_role(n.r[lid])==EFS_RAFT_LEADER,
              "idle stale match cannot hand off to unavailable preferred peer");
        n.drop[target]=0;elect(&n,8);
        CHECK(efs_raft_transfer(n.r[lid],target)==EFS_OK && leader_id(&n)==target,
              "rejoined caught-up peer becomes eligible after fresh response");
        free_n(&n,st,3);
    }
    for (int fence = 0; fence < 3; fence += 2) {
        struct net n;struct efs_raft_store *st[3];struct app app[3];struct efs_raft_cfg cfg;
        int lid,target;uint64_t term;
        boot_n(&n,st,app,&cfg,3,0x7);elect(&n,30);lid=leader_id(&n);
        if(lid<0){CHECK(0,"fenced transfer leader");free_n(&n,st,3);return;}
        target=(lid+1)%3;term=efs_raft_term(n.r[target]);
        if(fence==0)efs_raft_allow_campaign(n.r[target],0);
        if(fence==2)n.refuse_transfer=1;
        CHECK(efs_raft_transfer(n.r[lid],target)==(fence==2?EFS_ERR_IO:EFS_OK),
              "transfer observes transport refusal or submits fenced trigger");
        CHECK(efs_raft_role(n.r[lid])==EFS_RAFT_FOLLOWER && !efs_raft_read_ready(n.r[lid]),
              "ambiguous or fenced trigger cannot restore source authority");
        CHECK(efs_raft_term(n.r[target])==term && efs_raft_role(n.r[target])==EFS_RAFT_FOLLOWER,
              "transfer respects campaign fence");
        CHECK(elect(&n,60)==1,"normal quorum election recovers fenced transfer");
        free_n(&n,st,3);
    }
    {
        struct net n;struct efs_raft_store *st[3];struct app app[3];struct efs_raft_cfg cfg;
        int lid,target;boot_n(&n,st,app,&cfg,3,0x7);elect(&n,30);lid=leader_id(&n);
        if(lid<0){CHECK(0,"joint transfer leader");free_n(&n,st,3);return;}
        target=(lid+1)%3;n.hold_ae_replies=1;
        CHECK(efs_raft_change(n.r[lid],(1u<<lid)|(1u<<target))==EFS_OK,"joint transition pending");
        CHECK(efs_raft_transfer(n.r[lid],target)==EFS_ERR_BUSY,"joint transfer refused");
        free_n(&n,st,3);
    }
}

static int discard_send(void *net, const struct efs_raft_msg *msg)
{
    (void)net; (void)msg;
    return EFS_OK;
}

/* A solo proposal commits immediately. Count only reads of that entry. */
static struct {
    struct efs_raft_store *store;
    uint64_t index;
    uint32_t size;
    unsigned gets, fail_at, applied;
    int error;
    uint8_t payload[4096];
} short_apply;

static int short_apply_get(void *ctx, uint64_t index, uint64_t *term,
                           uint8_t *cmd, uint32_t *clen)
{
    if (index == short_apply.index) {
        short_apply.gets++;
        CHECK(cmd && *clen == (short_apply.gets == 1 ? 128 : short_apply.size),
              "apply uses local storage first and exact allocation on retry");
        if (short_apply.gets == short_apply.fail_at)
            return short_apply.error;
    }
    return short_apply.store->get(ctx, index, term, cmd, clen);
}

static int short_apply_check(void *app, uint64_t index, uint64_t term,
                             const uint8_t *cmd, uint32_t clen)
{
    (void)app;
    CHECK(index == short_apply.index && term && clen == short_apply.size &&
          cmd && memcmp(cmd, short_apply.payload, clen) == 0, "exact apply payload");
    short_apply.applied++;
    return EFS_OK;
}

static void test_short_apply(void)
{
    static const struct { uint32_t size; unsigned fail_at; int error; } cases[] = {
        {0, 0, EFS_OK}, {1, 0, EFS_OK}, {128, 0, EFS_OK}, {129, 0, EFS_OK},
        {4096, 0, EFS_OK}, {8, 1, EFS_ERR_INVAL}, {128, 1, EFS_ERR_IO},
        {129, 2, EFS_ERR_IO}
    };
    struct efs_raft_store *st = efs_raft_mem_create(), ops;
    struct efs_raft_cfg cfg = {0};
    struct efs_raft *r;
    CHECK(st != NULL, "short apply store");
    if (!st) return;
    short_apply.store = st;
    short_apply.index = 0;
    ops = *st;
    ops.get = short_apply_get;
    cfg.id = 0; cfg.n = 1; cfg.voters = 1; cfg.store = &ops;
    cfg.store_ctx = st; cfg.send = discard_send; cfg.apply = short_apply_check;
    cfg.election_ticks = 2; cfg.heartbeat_ticks = 1;
    r = test_raft_new(&cfg);
    CHECK(r != NULL, "short apply fixture");
    if (!r) { efs_raft_mem_free(st); return; }
    for (int i = 0; i < 8; i++) efs_raft_tick(r);
    for (size_t i = 0; i < sizeof(short_apply.payload); i++)
        short_apply.payload[i] = (uint8_t)(i + 1);
    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        uint64_t idx = 0;
        short_apply.index = efs_raft_applied(r) + 1;
        short_apply.size = cases[i].size;
        short_apply.fail_at = cases[i].fail_at;
        short_apply.error = cases[i].error;
        short_apply.gets = short_apply.applied = 0;
        CHECK(efs_raft_propose(r, short_apply.payload, short_apply.size, &idx)
              == cases[i].error, "apply propagates store result");
        CHECK(idx == short_apply.index && efs_raft_commit(r) == idx, "committed");
        if (short_apply.fail_at) {
            CHECK(short_apply.gets == short_apply.fail_at && !short_apply.applied &&
                  efs_raft_applied(r) == idx - 1, "failed get leaves entry pending");
            short_apply.gets = short_apply.fail_at = 0;
            CHECK(efs_raft_propose(r, NULL, 0, &idx) == EFS_OK, "retry via no-op");
        }
        CHECK(short_apply.gets == (short_apply.size <= 128 ? 1u : 2u),
              "one read for short commands, two for larger commands");
        CHECK(short_apply.applied == (short_apply.size != 0) &&
              efs_raft_applied(r) == idx, "apply once in order, skip no-op");
    }
    efs_raft_free(r);
    efs_raft_mem_free(st);
}

static int fail_cfg_save(void *ctx, uint32_t old, uint32_t next)
{
    (void)ctx; (void)old; (void)next;
    return EFS_ERR_IO;
}
static int fail_cfg_load(void *ctx, uint32_t *old, uint32_t *next)
{
    (void)ctx; (void)old; (void)next;
    return EFS_ERR_IO;
}
static void test_membership_persistence(void)
{
    struct efs_raft_store *st = efs_raft_mem_create();
    struct efs_raft_cfg cfg = {0};
    struct efs_raft *r;
    struct app app = {0};
    uint64_t idx = 0, snap = 0, term = 0;
    uint8_t cmd = 'M';
    int i;
    cfg.id = 0; cfg.n = 1; cfg.voters = 1; cfg.store = st;
    cfg.store_ctx = st; cfg.send = discard_send; cfg.apply = apply_cmd;
    cfg.app = &app; cfg.election_ticks = 2; cfg.heartbeat_ticks = 1;
    r = test_raft_new(&cfg);
    CHECK(r != NULL, "membership persistence fixture");
    if (!r) { efs_raft_mem_free(st); return; }
    for (i = 0; i < 8; i++) efs_raft_tick(r);
    CHECK(efs_raft_propose(r, &cmd, 1, &idx) == EFS_OK, "solo command committed");
    st->save_cfg = fail_cfg_save;
    CHECK(efs_raft_snapshot(r) == EFS_ERR_IO, "snapshot reports membership save failure");
    CHECK(st->load_snap(st, &snap, &term) == EFS_OK && snap == 0,
          "failed membership save cannot discard log prefix");
    CHECK(efs_raft_tick(r) == EFS_ERR_IO, "failed membership save fences replica");
    CHECK(efs_raft_role(r) == EFS_RAFT_FOLLOWER, "fenced replica loses leadership");
    efs_raft_free(r); efs_raft_mem_free(st);

    st = efs_raft_mem_create(); cfg.store = st; cfg.store_ctx = st;
    CHECK(st->save_cfg(st, 0, 0) == EFS_OK, "seed invalid empty membership");
    r = test_raft_new(&cfg);
    CHECK(r == NULL, "cold bootstrap rejects invalid stored membership");
    efs_raft_free(r);
    CHECK(st->save_cfg(st, 1, 1u << EFS_RAFT_MAX_PEERS) == EFS_OK,
          "seed invalid joint membership");
    r = test_raft_new(&cfg);
    CHECK(r == NULL, "cold bootstrap rejects invalid stored joint membership");
    efs_raft_free(r);
    st->load_cfg = fail_cfg_load;
    r = test_raft_new(&cfg);
    CHECK(r == NULL, "membership load IO cannot silently use bootstrap config");
    efs_raft_free(r); efs_raft_mem_free(st);

    st = efs_raft_mem_create(); cfg.store = st; cfg.store_ctx = st;
    cfg.id = 1; cfg.n = 4; cfg.voters = 0x7; cfg.snap_chunk = snap_chunk;
    r = test_raft_new(&cfg);
    CHECK(r != NULL, "follower membership fixture");
    if (r) {
        struct efs_raft_msg m = {0};
        struct efs_raft_entry *entry = &m.entries[0];
        uint8_t payload[13] = {0};
        m.type = EFS_RAFT_MSG_SNAP_REQ; m.from = 0; m.to = 1;
        m.term = 1; m.boot_id = 1; m.last_log_index = 10;
        m.last_log_term = 1; m.leader_commit = 10; m.success = 1;
        m.nentries = 1;
        entry->cmd = payload; entry->clen = sizeof(payload); entry->term = 1;
        wr32_t(payload, 0); wr32_t(payload+4, 0);
        CHECK(efs_raft_recv(r, &m) == EFS_OK, "malformed snapshot gets rejection response");
        CHECK(app.part_resets == 0 && !app.part_applied,
              "invalid snapshot membership rejected before importing user state");
        CHECK(efs_raft_voters(r) == 0x7, "invalid snapshot preserves original membership");
        /* An ordinary committed membership entry must persist before apply
         * advancement or a successful replication response. */
        m.type = EFS_RAFT_MSG_AE_REQ; m.last_log_index = 0;
        m.last_log_term = 0; m.leader_commit = 1; m.success = 0;
        payload[0] = EFS_RAFT_CMD_JOINT;
        wr32_t(payload+1, 0x7); wr32_t(payload+5, 0xf); entry->clen = 9;
        st->save_cfg = fail_cfg_save;
        CHECK(efs_raft_recv(r, &m) == EFS_ERR_IO, "applied membership IO is propagated");
        CHECK(efs_raft_applied(r) == 0, "failed membership does not advance apply");
        CHECK(efs_raft_tick(r) == EFS_ERR_IO, "membership apply IO fences follower");
        efs_raft_free(r);
    }
    efs_raft_mem_free(st);
}

/* Four-voter engine support is staged. These memory-store checks establish
 * replication and quorum behavior, not recoverable commit certificates or
 * production D36 protection. In particular two survivors cannot elect. */
static void test_four_voters(void)
{
    int omitted, lost_a, lost_b;

    CHECK(!efs_raft_voters_valid(0), "empty membership rejected");
    CHECK(!efs_raft_voters_valid(1u << EFS_RAFT_MAX_PEERS),
          "out-of-range membership rejected");
    CHECK(!efs_raft_voters_valid(0xffffffffu), "invalid high bits rejected");
    CHECK(efs_raft_voters_valid(0xf), "four voters accepted");
    for (omitted = 0; omitted < 4; omitted++) {
        struct net n;
        struct efs_raft_store *st[4];
        struct app app[4];
        struct efs_raft_cfg cfg;
        uint8_t cmd = '4';
        uint64_t idx = 0, term = 0;
        int lid, i, copies = 0;

        boot_n(&n, st, app, &cfg, 4, 0xf);
        for (i = 0; i < 4; i++) {
            if (!n.r[i]) {
                free_n(&n, st, 4);
                return;
            }
        }
        n.drop[omitted] = 1;
        CHECK(elect(&n, 40) == 1, "three of four elect with any node absent");
        lid = leader_id(&n);
        if (lid < 0) {
            free_n(&n, st, 4);
            return;
        }
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK,
              "four-voter proposal");
        CHECK(elect(&n, 8) == 1, "four-voter leader stable");
        CHECK(efs_raft_commit(n.r[lid]) >= idx, "three of four commit");
        for (i = 0; i < 4; i++) {
            uint8_t got = 0;
            uint32_t len = 1;
            if (st[i]->get(st[i], idx, &term, &got, &len) == EFS_OK &&
                len == 1 && got == cmd)
                copies++;
        }
        CHECK(copies == 3, "exact command copied to three reachable stores");
        /* Independently inspect every two-loss pair: at least one command
         * copy remains, even when the unavailable replica is a survivor. */
        for (lost_a = 0; lost_a < 4; lost_a++) {
            for (lost_b = lost_a + 1; lost_b < 4; lost_b++) {
                int retained = 0;
                for (i = 0; i < 4; i++) {
                    uint8_t got = 0;
                    uint32_t len = 1;
                    if (i != lost_a && i != lost_b &&
                        st[i]->get(st[i], idx, &term, &got, &len) == EFS_OK &&
                        len == 1 && got == cmd)
                        retained++;
                }
                CHECK(retained >= 1, "every two-loss pair retains a log copy");
            }
        }
        /* A pending read and write must not earn authority from just two
         * voters. Keep the old leader reachable to test stale leadership. */
        for (i = 0; i < 4; i++) {
            if (i != lid && i != omitted) {
                n.drop[i] = 1;
                break;
            }
        }
        {
            uint64_t before = efs_raft_commit(n.r[lid]);
            uint64_t pending = 0;
            CHECK(efs_raft_read_begin(n.r[lid]) == EFS_OK,
                  "read admitted before quorum loss is detected");
            CHECK(!efs_raft_read_quorum(n.r[lid]) &&
                  !efs_raft_read_ready(n.r[lid]), "two voters cannot authorize read");
            CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &pending) == EFS_OK,
                  "isolated leader may enqueue but cannot commit");
            CHECK(elect(&n, 40) >= 0, "two-voter ticks succeed");
            CHECK(efs_raft_commit(n.r[lid]) == before,
                  "two voters cannot acknowledge a new write");
            CHECK(!efs_raft_read_quorum(n.r[lid]), "no quorum after timeout");
        }
        /* Cold restart all surviving stores with the same four-voter config:
         * no implicit quorum override or survivor promotion. */
        for (i = 0; i < 4; i++) {
            efs_raft_free(n.r[i]);
            n.r[i] = NULL;
        }
        for (i = 0; i < 4; i++) {
            if (n.drop[i])
                continue;
            cfg.id = i; cfg.store = st[i]; cfg.store_ctx = st[i];
            cfg.app = &app[i]; cfg.boot_id++;
            n.r[i] = test_raft_new(&cfg);
            CHECK(n.r[i] != NULL, "cold four-voter restart");
        }
        CHECK(elect(&n, 60) == 0, "two cold survivors cannot elect a leader");
        free_n(&n, st, 4);
    }
}

static void test_grow_3_to_4(void)
{
    struct net n;
    struct efs_raft_store *st[4];
    struct app app[4];
    struct efs_raft_cfg cfg;
    uint8_t cmd = 'J';
    uint64_t idx = 0;
    int lid;

    boot_n(&n, st, app, &cfg, 4, 0x7);
    CHECK(elect(&n, 20) == 1, "elect before four-voter reconfiguration");
    lid = wait_voters(&n, 0xf, 80);
    CHECK(lid >= 0, "joint consensus grows three to four");
    if (lid < 0) {
        free_n(&n, st, 4);
        return;
    }
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK,
          "propose after four-voter reconfiguration");
    elect(&n, 8);
    CHECK(efs_raft_commit(n.r[lid]) >= idx, "four-voter configuration commits");
    CHECK(efs_raft_snapshot(n.r[3]) == EFS_OK, "snapshot four-voter membership");
    efs_raft_free(n.r[3]);
    cfg.id = 3; cfg.store = st[3]; cfg.store_ctx = st[3]; cfg.app = &app[3];
    n.r[3] = test_raft_new(&cfg); /* Bootstrap says three; snapshot is authoritative. */
    CHECK(n.r[3] && efs_raft_voters(n.r[3]) == 0xf,
          "cold snapshot restores four-voter membership");
    lid = wait_voters(&n, 0x7, 80);
    CHECK(lid >= 0, "joint consensus shrinks four to three");
    free_n(&n, st, 4);
}

static void test_i18_joint_quorum(void)
{
    struct net n;
    struct efs_raft_store *st[5];
    struct app app[5];
    struct efs_raft_cfg cfg;
    int lid, i;
    uint64_t before;
    uint8_t cmd = 'X';
    uint64_t idx = 0;

    boot_n(&n, st, app, &cfg, 5, 0x7);
    CHECK(elect(&n, 20) == 1, "elect");
    lid = wait_voters(&n, 0x1f, 80);
    CHECK(lid >= 0, "grow first");
    n.drop[3] = 1;
    n.drop[4] = 1;
    if (elect(&n, 20) != 1) {
        CHECK(0, "re-elect among 0-2");
        free_n(&n, st, 5);
        return;
    }
    lid = leader_id(&n);
    CHECK(lid >= 0 && lid <= 2, "leader in reachable set");
    before = efs_raft_commit(n.r[lid]);
    CHECK(efs_raft_change(n.r[lid], 0x1c) == EFS_OK ||
              efs_raft_change(n.r[lid], 0x1c) == EFS_ERR_BUSY,
          "change started");
    for (i = 0; i < 8; i++)
        CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "leader tick");
    CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK ||
              efs_raft_role(n.r[lid]) != EFS_RAFT_LEADER,
          "propose or stepped");
    for (i = 0; i < 8; i++) {
        if (efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER)
            efs_raft_tick(n.r[lid]);
    }
    if (efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER)
        CHECK(efs_raft_commit(n.r[lid]) == before, "I18 no disjoint commit");
    n.drop[3] = 0;
    n.drop[4] = 0;
    lid = wait_voters(&n, 0x1c, 80);
    CHECK(lid >= 0, "heal completes shrink");
    if (lid >= 0)
        CHECK(efs_raft_voters(n.r[lid]) == 0x1c, "actual {2,3,4}");
    free_n(&n, st, 5);
}

static void test_stale_boot_id(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    struct efs_raft_msg stale;
    int lid;
    uint64_t term;

    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    term = efs_raft_term(n.r[lid]);
    efs_raft_free(n.r[1]);
    cfg.id = 1;
    cfg.store = st[1];
    cfg.store_ctx = st[1];
    cfg.app = &app[1];
    cfg.boot_id = 2;
    cfg.n = 3;
    cfg.voters = 0x7;
    n.r[1] = test_raft_new(&cfg);
    CHECK(n.r[1], "restart boot 2");
    elect(&n, 6);
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader after restart");
    memset(&stale, 0, sizeof(stale));
    stale.type = EFS_RAFT_MSG_VOTE_REQ;
    stale.from = 1;
    stale.to = lid;
    stale.term = term + 9;
    stale.boot_id = 1;
    stale.last_log_index = 10;
    stale.last_log_term = term + 9;
    CHECK(efs_raft_recv(n.r[lid], &stale) == EFS_OK, "stale recv");
    CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER, "stale incarnation dropped");
    CHECK(efs_raft_term(n.r[lid]) < term + 9, "term not fenced by stale");
    free_n(&n, st, 3);
}

/* A partitioned follower falls 200 entries behind; after it is reachable
 * again a handful of leader ticks must close the gap. That only happens
 * if send_ae batches (one-entry-per-AE would need 200 RTTs). */
static void test_ae_batch_catchup(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid, fol, other;
    uint64_t last = 0;

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    fol = (lid + 1) % 3;
    other = (lid + 2) % 3;
    n.drop[fol] = 1;
    for (i = 0; i < 200; i++) {
        uint8_t cmd = (uint8_t)i;
        uint64_t idx = 0;
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose");
        last = idx;
        CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "ltick");
        CHECK(efs_raft_tick(n.r[other]) == EFS_OK, "otick");
    }
    CHECK(efs_raft_commit(n.r[lid]) >= last, "quorum committed 200");
    CHECK(efs_raft_applied(n.r[fol]) + 50 < last, "follower is behind");
    n.drop[fol] = 0;
    /* Leader heartbeats only: send_now delivers the AE batch (and the
     * success path immediately sends the next batch) without the
     * follower needing to tick. */
    for (i = 0; i < 4; i++)
        CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "catch tick");
    CHECK(efs_raft_applied(n.r[fol]) >= last, "batched AE caught up");
    CHECK(efs_raft_commit(n.r[fol]) >= last, "follower commit");
    free_n(&n, st, 3);
}

/* Counting wrapper around the mem store's append (follower dedupe test). */
static int (*g_orig_append)(void *, uint64_t, uint64_t, const uint8_t *, uint32_t);
static int g_append_calls;

static int counting_append(void *ctx, uint64_t index, uint64_t term,
                           const uint8_t *cmd, uint32_t clen)
{
    g_append_calls++;
    return g_orig_append(ctx, index, term, cmd, clen);
}

/* Catch-up flow control (fcstor005, Sep 19 2026). (1) Leader: while a
 * behind follower has an unanswered entry batch, proposes must not resend
 * that window — one batch per heartbeat interval, not one per propose.
 * (2) Follower: an AE whose entries it already holds (same index+term)
 * must not rewrite them to the store (that was a pwrite+fsync per entry,
 * ~30 ms of pump time per duplicated 128-entry batch). */
static void test_ae_catchup_flow_control(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct efs_raft_store wrap;
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid, fol, other, before, calls;
    uint64_t last = 0;

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    fol = (lid + 1) % 3;
    other = (lid + 2) % 3;

    /* Follower store: count appends. Rebuild fol on a wrapped store so its
     * SM calls counting_append (the SM caches the store pointer). */
    wrap = *st[fol];
    g_orig_append = wrap.append;
    wrap.append = counting_append;
    efs_raft_free(n.r[fol]);
    cfg.id = fol;
    cfg.store = &wrap;
    cfg.store_ctx = st[fol];
    cfg.election_ticks = 100; /* never campaigns during the test */
    cfg.app = &app[fol];
    n.r[fol] = test_raft_new(&cfg);
    CHECK(n.r[fol] != NULL, "fol re-new");

    /* (1) Drop fol, propose 200 WITHOUT ticking: exactly one batch may be
     * sent to fol (the first propose's), the rest are gated on its reply. */
    n.drop[fol] = 1;
    before = n.batches[fol];
    for (i = 0; i < 200; i++) {
        uint8_t cmd = (uint8_t)i;
        uint64_t idx = 0;
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose");
        last = idx;
    }
    CHECK(n.batches[fol] - before <= 2, "at most one catch-up batch per window while unanswered");
    CHECK(efs_raft_commit(n.r[lid]) >= last, "quorum committed without fol");
    /* One tick ages the outstanding batch past heartbeat_ticks=1 → the
     * next send (tick heartbeat) retransmits. */
    before = n.batches[fol];
    CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "tick");
    CHECK(n.batches[fol] - before >= 1, "aged batch is retransmitted on heartbeat");

    /* Undrop: catch-up proceeds one batch per reply, record the last batch. */
    n.drop[fol] = 0;
    n.keep_on = 1;
    n.keep_to = fol;
    for (i = 0; i < 4; i++)
        CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "catch tick");
    CHECK(efs_raft_applied(n.r[fol]) >= last, "fol caught up");
    CHECK(n.keep != NULL, "recorded a batch");
    (void)other;

    /* (2) Re-deliver the recorded batch: fol already holds every entry at
     * the same term → zero store appends, reply still success. */
    if (n.keep) {
        calls = g_append_calls;
        CHECK(efs_raft_recv(n.r[fol], n.keep) == EFS_OK, "dup AE recv");
        CHECK(g_append_calls == calls, "duplicate batch rewrote nothing");
        CHECK(efs_raft_applied(n.r[fol]) >= last, "fol still caught up");
    }
    n.keep_on = 0;
    msg_free_deep(n.keep);
    n.keep = NULL;
    free_n(&n, st, 3);
}

/* Leader compacts 40 entries, then grows 0x7 → 0x1f. Learners 3/4 have
 * an empty log, so AE cannot start at index 1. InstallSnapshot must
 * carry the frozen SM (snap_get at compact time). */
static void test_install_snapshot(void)
{
    struct net n;
    struct efs_raft_store *st[5];
    struct app app[5];
    struct efs_raft_cfg cfg;
    int i, lid;
    uint64_t snap_at = 0;

    boot_n(&n, st, app, &cfg, 5, 0x7);
    cfg.snap_open = snap_open;
    cfg.snap_read = snap_read;
    cfg.snap_close = snap_close;
    cfg.snap_chunk = snap_chunk;
    for (i = 0; i < 5; i++) {
        efs_raft_free(n.r[i]);
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.app = &app[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        n.r[i] = test_raft_new(&cfg);
        CHECK(n.r[i] != NULL, "raft with snap hooks");
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    for (i = 0; i < 40; i++) {
        uint8_t cmd = (uint8_t)('A' + (i % 26));
        uint64_t idx = 0;

        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose");
        if (elect(&n, 2) < 0)
            CHECK(0, "elect during propose");
        lid = leader_id(&n);
        CHECK(lid >= 0, "leader still");
    }
    CHECK(efs_raft_applied(n.r[lid]) >= 40, "leader applied 40");
    CHECK(efs_raft_snapshot(n.r[lid]) == EFS_OK, "leader snap");
    snap_at = app[lid].snap_at;
    CHECK(snap_at >= 40, "snap captured SM");
    lid = wait_voters(&n, 0x1f, 80);
    CHECK(lid >= 0, "grew via InstallSnapshot");
    CHECK(app[3].snap_at == snap_at, "learner 3 installed snap");
    CHECK(app[4].snap_at == snap_at, "learner 4 installed snap");
    CHECK(efs_raft_applied(n.r[3]) >= snap_at, "learner 3 applied");
    CHECK(efs_raft_applied(n.r[4]) >= snap_at, "learner 4 applied");
    CHECK(app[3].n >= 40 && app[3].last == app[lid].last, "learner 3 SM");
    free_n(&n, st, 5);
}

/* A delayed pre-compaction entry batch can finish while the receiver is
 * preparing the snapshot's KV import. Its ACK proves log bytes, not that
 * the pending image has installed. Continue polling the final chunk until
 * the import completes; abandoning it leaves application apply blocked. */
static void test_snapshot_busy_survives_delayed_append(void)
{
    struct net n; struct efs_raft_store *st[3]; struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n,st,app,&cfg,3,7);
    cfg.snap_open=snap_open;cfg.snap_read=snap_read;
    cfg.snap_close=snap_close;cfg.snap_chunk=snap_chunk;
    for(int i=0;i<3;i++) {
        efs_raft_free(n.r[i]);cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=10+(uint32_t)i*10;cfg.heartbeat_ticks=1;
        n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,40)==1,"pending import election");
    int leader=leader_id(&n);
    if(leader<0){free_n(&n,st,3);return;}
    int follower=(leader+1)%3;
    app[follower].park_apply=1;app[follower].hold_snapshot=1;
    n.defer_on=1;n.defer_to=follower;
    uint8_t cmd=73;uint64_t index=0;
    CHECK(!efs_raft_propose(n.r[leader],&cmd,1,&index),"queue original append");
    CHECK(n.ndeferred>0,"original append delayed");
    CHECK(efs_raft_commit(n.r[leader])>=index,"other voter commits entry");
    CHECK(!efs_raft_snapshot(n.r[leader]),"compact before delayed append arrives");
    for(int i=0;i<5;i++)(void)efs_raft_tick(n.r[leader]);
    CHECK(app[follower].snapshot_busy_calls>0,"receiver prepares import");
    /* K475: an import that only repeats its offset is being imported, not stalled, however long it runs */
    struct efs_raft_peer_progress imp;
    for(int i=0;i<900;i++)(void)efs_raft_tick(n.r[leader]);
    CHECK(!efs_raft_peer_progress(n.r[leader],follower,&imp) && imp.image==3 && imp.match_age<400,
          "a held import reads as importing");
    n.drop[follower]=1;
    for(int i=0;i<500;i++)(void)efs_raft_tick(n.r[leader]);
    CHECK(!efs_raft_peer_progress(n.r[leader],follower,&imp) && imp.match_age>=400 && imp.match_age!=UINT64_MAX,
          "no reply at all: the import ages");
    n.drop[follower]=0;
    for(int i=0;i<3;i++)(void)efs_raft_tick(n.r[leader]);
    CHECK(!efs_raft_peer_progress(n.r[leader],follower,&imp) && imp.image==3 && imp.match_age<400,
          "replies again: importing");
    n.defer_on=0;
    for(int i=0;i<n.ndeferred;i++) {
        CHECK(!efs_raft_recv(n.r[follower],n.deferred[i]),"delayed append reaches pending importer");
        msg_free_deep(n.deferred[i]);n.deferred[i]=NULL;
    }
    n.ndeferred=0;
    CHECK(efs_raft_applied(n.r[follower])<index,"log ACK is not completed import");
    struct efs_raft_msg stale={0};
    stale.type=EFS_RAFT_MSG_SNAP_REP;stale.from=follower;stale.to=leader;
    stale.term=efs_raft_term(n.r[leader]);stale.boot_id=1;
    stale.success=1;stale.vote_granted=1;stale.match_index=index-1;
    CHECK(!efs_raft_recv(n.r[leader],&stale),"older image ACK is consumed without releasing current import");
    app[follower].hold_snapshot=0;
    for(int i=0;i<10;i++)(void)efs_raft_tick(n.r[leader]);
    CHECK(app[follower].part_applied,"pending final chunk is retried after log ACK");
    CHECK(efs_raft_applied(n.r[follower])>=index,"pending importer reaches committed prefix");
    CHECK(app[follower].n==app[leader].n && app[follower].last==app[leader].last,
          "imported state matches leader exactly");
    free_n(&n,st,3);
}

/* K545: a member that can take no image says so: the leader then only heartbeats it, sends no image and does not
 * answer its refusals at once. A passing refusal is retried as before, and a restarted member catches up. */
/* The host's write path: a local append, submit, and the pump's data-only flush. It must not take the probe's turn. */
static void refused_write(struct efs_raft *r, uint8_t *cmd)
{
    uint64_t at=0;
    if(efs_raft_propose_local(r,cmd,1,&at)==EFS_OK) (void)efs_raft_submit(r,at);
    (void)efs_raft_flush(r);
}

static void test_snapshot_refused(int refusal)
{
    struct net n; struct efs_raft_store *st[3]; struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n,st,app,&cfg,3,7);
    cfg.snap_open=snap_open;cfg.snap_read=snap_read;
    cfg.snap_close=snap_close;cfg.snap_chunk=snap_chunk;
    for(int i=0;i<3;i++) {
        efs_raft_free(n.r[i]);cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=40+(uint32_t)i*40;cfg.heartbeat_ticks=10;
        n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,200)==1,"refused image election");
    int leader=leader_id(&n);
    if(leader<0){free_n(&n,st,3);return;}
    int follower=(leader+1)%3;
    n.drop[follower]=1;
    uint8_t cmd=73;uint64_t index=0;
    CHECK(!efs_raft_propose(n.r[leader],&cmd,1,&index),"an entry the follower misses");
    for(int i=0;i<30;i++)(void)efs_raft_tick(n.r[leader]);
    CHECK(!efs_raft_snapshot(n.r[leader]),"compacted past the follower");
    app[follower].refuse_image=refusal;
    n.drop[follower]=0;
    n.snap_chunks=0;n.ae_requests[follower]=0;
    /* An append takes a tenth of a tick on the wire and an image chunk one tick: a heartbeat then meets a chunk not
     * yet due again. */
    n.late_on=1;n.late_to=follower;
    for(int i=0;i<1000;i++) {
        struct efs_raft_msg *chunk[64];
        int chunks=0,left=0;
        for(int m=0;m<n.ndeferred;m++) /* chunks sent before this tick */
            if(n.deferred[m]->type==EFS_RAFT_MSG_SNAP_REQ) chunk[chunks++]=n.deferred[m];
            else n.deferred[left++]=n.deferred[m];
        n.ndeferred=left;
        (void)efs_raft_tick(n.r[leader]);
        refused_write(n.r[leader],&cmd);
        for(int m=0;m<chunks;m++){(void)efs_raft_recv(n.r[follower],chunk[m]);msg_free_deep(chunk[m]);}
        for(int round=0;round<10;round++) {
            struct efs_raft_msg *now[64];
            int cnt=0; left=0;
            for(int m=0;m<n.ndeferred;m++)
                if(n.deferred[m]->type==EFS_RAFT_MSG_SNAP_REQ) n.deferred[left++]=n.deferred[m];
                else now[cnt++]=n.deferred[m];
            n.ndeferred=left;
            for(int m=0;m<cnt;m++){(void)efs_raft_recv(n.r[follower],now[m]);msg_free_deep(now[m]);}
        }
    }
    for(int m=0;m<n.ndeferred;m++){msg_free_deep(n.deferred[m]);n.deferred[m]=NULL;}
    n.ndeferred=0;n.late_on=0;
    printf("refused image (%d): %d chunks, %d AEs in 1000 ticks, heartbeat 10\n",
           refusal,n.snap_chunks,n.ae_requests[follower]);
    if(refusal==EFS_ERR_STORE) {
        CHECK(n.snap_chunks<=2,"refused for good: the image is not sent again");
        CHECK(n.ae_requests[follower]<=120,"refused for good: heartbeats only");
        CHECK(n.ae_requests[follower]>=50,"refused for good: it is still heartbeated while writes go on");
        app[follower].refuse_image=0;
        efs_raft_free(n.r[follower]);cfg.id=follower;cfg.store=st[follower];cfg.store_ctx=st[follower];
        cfg.app=&app[follower];cfg.election_ticks=400;n.r[follower]=test_raft_new(&cfg);
    } else
        app[follower].refuse_image=0;
    for(int i=0;i<100;i++){refused_write(n.r[leader],&cmd);(void)efs_raft_tick(n.r[leader]);}
    CHECK(efs_raft_applied(n.r[follower])>=index,"catches up once it can take the image");
    free_n(&n,st,3);
}

static void test_snapshot_refused_for_good(void) { test_snapshot_refused(EFS_ERR_STORE); }
static void test_snapshot_refused_passing(void) { test_snapshot_refused(EFS_ERR_NOMEM); }

/* K113: the leader moves on without retrying the closing chunk; the host
 * installs the finished import itself. */
static void test_snapshot_imported_without_retry(void)
{
    struct net n; struct efs_raft_store *st[3]; struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n,st,app,&cfg,3,7);
    cfg.snap_open=snap_open;cfg.snap_read=snap_read;
    cfg.snap_close=snap_close;cfg.snap_chunk=snap_chunk;
    for(int i=0;i<3;i++) {
        efs_raft_free(n.r[i]);cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=10+(uint32_t)i*10;cfg.heartbeat_ticks=1;
        n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,40)==1,"imported election");
    int leader=leader_id(&n);
    if(leader<0){free_n(&n,st,3);return;}
    int follower=(leader+1)%3;
    app[follower].park_apply=1;app[follower].hold_snapshot=1;
    n.defer_on=1;n.defer_to=follower;
    uint8_t cmd=73;uint64_t index=0;
    CHECK(!efs_raft_propose(n.r[leader],&cmd,1,&index),"queue original append");
    CHECK(!efs_raft_snapshot(n.r[leader]),"compact");
    for(int i=0;i<5;i++)(void)efs_raft_tick(n.r[leader]);
    CHECK(app[follower].snapshot_busy_calls>0,"receiver prepares import");
    uint64_t incl=efs_raft_snap_index(n.r[leader]),term=efs_raft_term(n.r[leader]);
    CHECK(efs_raft_snap_imported(n.r[follower],incl+1,term)==EFS_ERR_INVAL,"not the closed image");
    CHECK(efs_raft_applied(n.r[follower])<incl,"not applied before");
    CHECK(efs_raft_snap_imported(n.r[follower],incl,term)==EFS_OK,"install without a retry");
    CHECK(efs_raft_applied(n.r[follower])==incl&&efs_raft_snap_index(n.r[follower])==incl,
          "snapshot and applied index are the image's");
    CHECK(efs_raft_snap_imported(n.r[follower],incl,term)==EFS_ERR_INVAL,"installed once");
    for(int i=0;i<n.ndeferred;i++){msg_free_deep(n.deferred[i]);n.deferred[i]=NULL;}
    n.ndeferred=0;
    free_n(&n,st,3);
}

static void test_k545_import_keeps_failed_state(void)
{
    struct net n; struct efs_raft_store *st[3]; struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n,st,app,&cfg,3,7);
    cfg.snap_open=snap_open;cfg.snap_read=snap_read;
    cfg.snap_close=snap_close;cfg.snap_chunk=snap_chunk;
    for(int i=0;i<3;i++) {
        efs_raft_free(n.r[i]);cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=10+(uint32_t)i*10;cfg.heartbeat_ticks=1;
        n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,40)==1,"imported election");
    int leader=leader_id(&n);
    if(leader<0){free_n(&n,st,3);return;}
    int follower=(leader+1)%3;
    uint8_t first=72;uint64_t at=0;
    app[follower].apply_eio=1; /* the store fails */
    CHECK(!efs_raft_propose(n.r[leader],&first,1,&at),"entry the follower cannot apply");
    for(int i=0;i<3;i++)tick_all(&n,1);
    CHECK(efs_raft_apply_failed(n.r[follower]),"follower's store has failed");
    app[follower].park_apply=1;app[follower].hold_snapshot=1;
    n.defer_on=1;n.defer_to=follower;
    uint8_t cmd=73;uint64_t index=0;
    CHECK(!efs_raft_propose(n.r[leader],&cmd,1,&index),"queue original append");
    CHECK(!efs_raft_snapshot(n.r[leader]),"compact");
    for(int i=0;i<5;i++)(void)efs_raft_tick(n.r[leader]);
    CHECK(app[follower].snapshot_busy_calls>0,"receiver prepares import");
    uint64_t incl=efs_raft_snap_index(n.r[leader]),term=efs_raft_term(n.r[leader]);
    CHECK(efs_raft_snap_imported(n.r[follower],incl,term)==EFS_OK,"the running import finishes");
    /* The store answers again and a later entry applies: the member stays failed until it is rebuilt. */
    app[follower].apply_eio=0;app[follower].park_apply=0;n.defer_on=0;
    uint8_t after=74;
    CHECK(!efs_raft_propose(n.r[leader],&after,1,&at),"entry after the image");
    for(int i=0;i<200;i++)tick_all(&n,1);
    CHECK(efs_raft_applied(n.r[follower])>=at,"later entries still apply");
    CHECK(efs_raft_apply_failed(n.r[follower]),"k545 an import does not end the failed state");
    for(int i=0;i<n.ndeferred;i++){msg_free_deep(n.deferred[i]);n.deferred[i]=NULL;}
    n.ndeferred=0;
    free_n(&n,st,3);
}

/* K113 round 2: the host answers the refusal code to chunk 0 of a newer image
 * while another one is still importing. The core must keep the image whose
 * closing chunk it queued. */
#ifndef K113_REFUSE
#define K113_REFUSE EFS_ERR_AGAIN
#endif
struct k113_app { uint64_t busy_for; uint64_t refuse_for; int calls; };
static int k113_from;

static int k113_chunk(void *app_, uint64_t incl, uint64_t incl_term,
                      uint64_t offset, const uint8_t *data, uint32_t len,
                      int done)
{
    struct k113_app *a = app_;

    (void)incl_term; (void)data; (void)len;
    a->calls++;
    if (offset == 0 && incl == a->refuse_for)
        return K113_REFUSE;
    if (done && incl == a->busy_for)
        return EFS_ERR_BUSY;
    return EFS_OK;
}

static int k113_send(struct efs_raft *r, uint64_t incl, uint64_t off, int done,
                     uint32_t voters, uint8_t *buf)
{
    struct efs_raft_msg m = {0};

    memset(buf, 0, 16);
    if (off == 0) wr32_t(buf, voters);
    m.type = EFS_RAFT_MSG_SNAP_REQ; m.from = k113_from; m.to = 1 - k113_from; m.term = 1;
    m.last_log_index = incl; m.last_log_term = 1; m.leader_commit = incl;
    m.prev_index = off; m.success = done; m.nentries = 1;
    m.entries[0].cmd = buf; m.entries[0].clen = off == 0 ? 11 : 3;
    return efs_raft_recv(r, &m);
}

static void k113_fixture(struct efs_raft_cfg *cfg, struct efs_raft_store **st,
                         struct k113_app *app, uint32_t n)
{
    memset(cfg, 0, sizeof(*cfg));
    *st = efs_raft_mem_create();
    k113_from = n == 1 ? 1 : 0;
    cfg->n = n == 1 ? 2 : n; cfg->id = 1 - k113_from; cfg->voters = n == 1 ? 1 : 7;
    cfg->store = *st; cfg->store_ctx = *st; cfg->send = discard_send;
    cfg->apply = apply_cmd; cfg->app = app; cfg->snap_chunk = k113_chunk;
    cfg->election_ticks = 10; cfg->heartbeat_ticks = 2;
}

static void test_snapshot_refused_image_keeps_import(void)
{
    struct efs_raft_cfg cfg; struct efs_raft_store *st;
    struct k113_app app = { .busy_for = 5, .refuse_for = 9 };
    struct efs_raft *r;
    uint8_t buf[16];

    k113_fixture(&cfg, &st, &app, 3);
    r = test_raft_new(&cfg);
    CHECK(r != NULL, "k113 fixture");
    if (!r) { efs_raft_mem_free(st); return; }
    CHECK(k113_send(r, 5, 0, 0, 7, buf) == EFS_OK, "X chunk 0");
    CHECK(k113_send(r, 5, 3, 0, 7, buf) == EFS_OK, "X chunk 1");
    CHECK(k113_send(r, 5, 6, 1, 7, buf) == EFS_OK, "X closing chunk queued (BUSY)");
    CHECK(k113_send(r, 9, 0, 1, 7, buf) == EFS_OK, "Y one-chunk image refused");
    CHECK(efs_raft_snap_index(r) == 0, "nothing installed yet");
    CHECK(efs_raft_snap_imported(r, 9, 1) == EFS_ERR_INVAL, "Y was not queued");
    CHECK(efs_raft_snap_imported(r, 5, 1) == EFS_OK, "X installs after Y was refused");
    CHECK(efs_raft_snap_index(r) == 5 && efs_raft_applied(r) == 5,
          "snapshot and applied index are X's");
    CHECK(efs_raft_snap_imported(r, 5, 1) == EFS_ERR_INVAL, "installed once");
    efs_raft_free(r); efs_raft_mem_free(st);

    /* b: a refusal does not break the retry of X's closing chunk */
    app.busy_for = 5; app.refuse_for = 9;
    k113_fixture(&cfg, &st, &app, 3);
    r = test_raft_new(&cfg);
    if (!r) { efs_raft_mem_free(st); return; }
    (void)k113_send(r, 5, 0, 0, 7, buf);
    (void)k113_send(r, 5, 3, 0, 7, buf);
    (void)k113_send(r, 5, 6, 1, 7, buf);
    (void)k113_send(r, 9, 0, 1, 7, buf);
    app.busy_for = 0;
    CHECK(k113_send(r, 5, 6, 1, 7, buf) == EFS_OK && efs_raft_snap_index(r) == 5,
          "retry of X's closing chunk after the refusal installs X");
    efs_raft_free(r); efs_raft_mem_free(st);
}

/* K127: a member that asked for a resync at its own applied index gets the
 * image at that index installed by the host; without the request the same
 * image is acknowledged without a host call. */
static void test_resync_same_index_image(void)
{
    struct efs_raft_cfg cfg; struct efs_raft_store *st;
    struct k113_app app = { 0 };
    struct efs_raft *r;
    uint8_t buf[16];

    k113_fixture(&cfg, &st, &app, 3);
    r = test_raft_new(&cfg);
    CHECK(r != NULL, "k127 fixture");
    if (!r) { efs_raft_mem_free(st); return; }
    CHECK(k113_send(r, 5, 0, 1, 7, buf) == EFS_OK && efs_raft_applied(r) == 5, "image 5 installed");
    CHECK(app.calls == 1, "host imported image 5");
    CHECK(k113_send(r, 5, 0, 1, 7, buf) == EFS_OK && app.calls == 1,
          "clean member: same-index image acknowledged without the host");
    CHECK(efs_raft_request_resync(r) == EFS_OK && efs_raft_resync_pending(r), "resync requested");
    CHECK(k113_send(r, 5, 0, 1, 7, buf) == EFS_OK, "same-index image accepted");
    CHECK(app.calls == 2, "host called for the same-index image");
    CHECK(!efs_raft_resync_pending(r), "resync cleared by the install");
    CHECK(efs_raft_applied(r) == 5 && efs_raft_snap_index(r) == 5, "applied and snapshot index unchanged");
    /* an older image never repairs: it is still acknowledged unseen */
    CHECK(efs_raft_request_resync(r) == EFS_OK, "resync again");
    CHECK(k113_send(r, 4, 0, 1, 7, buf) == EFS_OK && app.calls == 2, "older image not imported");
    CHECK(efs_raft_resync_pending(r), "older image does not clear the request");
    efs_raft_free(r); efs_raft_mem_free(st);

    /* closing chunk answered BUSY: the host's later install at the same index */
    app.busy_for = 5; app.calls = 0;
    k113_fixture(&cfg, &st, &app, 3);
    r = test_raft_new(&cfg);
    if (!r) { efs_raft_mem_free(st); return; }
    app.busy_for = 0;
    (void)k113_send(r, 5, 0, 1, 7, buf);
    (void)efs_raft_request_resync(r);
    app.busy_for = 5;
    CHECK(k113_send(r, 5, 0, 1, 7, buf) == EFS_OK && efs_raft_resync_pending(r), "queued, not installed");
    CHECK(efs_raft_snap_imported(r, 5, 1) == EFS_OK && !efs_raft_resync_pending(r),
          "host install at the applied index clears the request");
    CHECK(efs_raft_snap_imported(r, 5, 1) == EFS_ERR_INVAL, "installed once");
    efs_raft_free(r); efs_raft_mem_free(st);
}

/* K127 review: an image strictly between snap_idx and applied is never
 * imported (applied must not move back), the one at applied is, and the
 * install guard of efs_raft_snap_imported is reached with applied == incl and
 * no resync. */
static struct efs_raft *k127_member(struct app *app, struct efs_raft_store **st,
                                    struct efs_raft_cfg *cfg)
{
    memset(cfg, 0, sizeof(*cfg));
    *st = efs_raft_mem_create();
    cfg->n = 3; cfg->id = 1; cfg->voters = 7;
    cfg->store = *st; cfg->store_ctx = *st; cfg->send = discard_send;
    cfg->apply = apply_cmd; cfg->app = app; cfg->snap_chunk = snap_chunk;
    cfg->election_ticks = 10; cfg->heartbeat_ticks = 2;
    return test_raft_new(cfg);
}

static int k127_image(struct efs_raft *r, uint64_t incl, uint8_t last, uint32_t n)
{
    struct efs_raft_msg m = {0};
    uint8_t image[13] = {0};

    wr32_t(image, 7); image[8] = last; wr32_t(image + 9, n);
    m.type = EFS_RAFT_MSG_SNAP_REQ; m.from = 0; m.to = 1; m.term = 1;
    m.last_log_index = incl; m.last_log_term = 1; m.leader_commit = incl;
    m.success = 1; m.nentries = 1;
    m.entries[0].cmd = image; m.entries[0].clen = sizeof(image);
    return efs_raft_recv(r, &m);
}

static int k127_ae(struct efs_raft *r, uint64_t prev, uint32_t nent, uint64_t commit)
{
    struct efs_raft_msg m = {0};
    static const uint8_t bytes[] = "ABCDE";

    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 1;
    m.prev_index = prev; m.prev_term = 1; m.leader_commit = commit; m.nentries = nent;
    for (uint32_t i = 0; i < nent; i++) {
        m.entries[i].term = 1; m.entries[i].cmd = bytes + i; m.entries[i].clen = 1;
    }
    return efs_raft_recv(r, &m);
}

static void test_resync_between_snapshot_and_applied(void)
{
    struct efs_raft_cfg cfg; struct efs_raft_store *st;
    struct app app = {0};
    struct efs_raft *r = k127_member(&app, &st, &cfg);

    CHECK(r != NULL, "k127 member");
    if (!r) { efs_raft_mem_free(st); return; }
    CHECK(k127_image(r, 5, 'A', 5) == EFS_OK && app.snap_at == 5, "image 5");
    CHECK(k127_ae(r, 5, 3, 7) == EFS_OK && efs_raft_applied(r) == 7, "entries 6..8, commit 7");
    /* K127 below applied: a clean member never moves back (image 6 only
     * compacts its log), a member with a resync pending is rolled back to
     * the image and replays the log after it. */
    CHECK(k127_image(r, 6, 'B', 6) == EFS_OK && app.snap_at == 5 && efs_raft_applied(r) == 7 &&
          efs_raft_snap_index(r) == 6, "clean member: image 6 not imported, applied stays 7");
    efs_raft_free(r); efs_raft_mem_free(st);
    memset(&app, 0, sizeof(app));
    r = k127_member(&app, &st, &cfg);
    if (!r) { efs_raft_mem_free(st); return; }
    (void)k127_image(r, 5, 'A', 5);
    CHECK(k127_ae(r, 5, 3, 7) == EFS_OK && efs_raft_applied(r) == 7, "entries 6..8, commit 7");
    CHECK(efs_raft_request_resync(r) == EFS_OK, "resync");
    CHECK(k127_image(r, 4, 'Z', 4) == EFS_OK && app.snap_at == 5 && efs_raft_resync_pending(r),
          "image 4 (below the snapshot index, log gap) stays unseen");
    CHECK(k127_image(r, 6, 'B', 6) == EFS_OK && app.snap_at == 6 && efs_raft_applied(r) == 6 &&
          !efs_raft_resync_pending(r), "image 6 (below applied 7) imported, applied rolled back to 6");
    int n6 = app.n;
    CHECK(k127_ae(r, 8, 0, 8) == EFS_OK && efs_raft_applied(r) == 8 && app.n == n6 + 2,
          "entries 7 and 8 replay from the kept log");
    efs_raft_free(r); efs_raft_mem_free(st);

    /* the rollback drops commit to the image: the member's applied entry 7
     * came from a log the new leader does not share; the leader's entry 7
     * (term 2) replaces it instead of hitting a conflict at or below commit */
    memset(&app, 0, sizeof(app));
    r = k127_member(&app, &st, &cfg);
    if (!r) { efs_raft_mem_free(st); return; }
    (void)k127_image(r, 5, 'A', 5);
    (void)k127_ae(r, 5, 3, 7);
    (void)efs_raft_request_resync(r);
    CHECK(k127_image(r, 6, 'B', 6) == EFS_OK && efs_raft_applied(r) == 6, "image 6 imported");
    {
        struct efs_raft_msg m = {0};
        static const uint8_t bytes[] = "XY";
        m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 2;
        m.prev_index = 6; m.prev_term = 1; m.leader_commit = 7; m.nentries = 1;
        m.entries[0].term = 2; m.entries[0].cmd = bytes; m.entries[0].clen = 1;
        int n0 = app.n;
        CHECK(efs_raft_recv(r, &m) == EFS_OK && efs_raft_applied(r) == 7 && app.n == n0 + 1,
              "the leader's entry 7 replaces the member's and applies (no conflict below commit)");
    }
    efs_raft_free(r); efs_raft_mem_free(st);

    /* closing chunk answered BUSY below applied: the host's later install */
    memset(&app, 0, sizeof(app));
    r = k127_member(&app, &st, &cfg);
    if (!r) { efs_raft_mem_free(st); return; }
    (void)k127_image(r, 5, 'A', 5);
    (void)k127_ae(r, 5, 3, 7);
    app.hold_snapshot = 1;
    CHECK(k127_image(r, 6, 'B', 6) == EFS_OK, "image 6 queued without a resync");
    CHECK(efs_raft_snap_imported(r, 6, 1) == EFS_ERR_INVAL && efs_raft_applied(r) == 7,
          "no resync: a late host install below applied is refused");
    efs_raft_free(r); efs_raft_mem_free(st);
    memset(&app, 0, sizeof(app));
    r = k127_member(&app, &st, &cfg);
    if (!r) { efs_raft_mem_free(st); return; }
    (void)k127_image(r, 5, 'A', 5);
    (void)k127_ae(r, 5, 3, 7);
    (void)efs_raft_request_resync(r);
    app.hold_snapshot = 1;
    CHECK(k127_image(r, 6, 'B', 6) == EFS_OK && efs_raft_resync_pending(r), "image 6 queued with a resync");
    CHECK(efs_raft_snap_imported(r, 6, 1) == EFS_OK && efs_raft_applied(r) == 6 &&
          !efs_raft_resync_pending(r), "host install below applied rolls back and clears the request");
    efs_raft_free(r); efs_raft_mem_free(st);

    /* the install guard: closing chunk queued at 7, applied reaches 7 by
     * AppendEntries, no resync: the late host install is refused */
    memset(&app, 0, sizeof(app));
    r = k127_member(&app, &st, &cfg);
    if (!r) { efs_raft_mem_free(st); return; }
    (void)k127_image(r, 5, 'A', 5);
    app.hold_snapshot = 1;
    CHECK(k127_image(r, 7, 'C', 7) == EFS_OK && efs_raft_applied(r) == 5, "image 7 queued");
    CHECK(k127_ae(r, 5, 2, 7) == EFS_OK && efs_raft_applied(r) == 7, "applied reaches 7");
    CHECK(!efs_raft_resync_pending(r), "no resync");
    CHECK(efs_raft_snap_imported(r, 7, 1) == EFS_ERR_INVAL, "equal-index install without resync refused");
    efs_raft_free(r); efs_raft_mem_free(st);
}

/* K127 gap 2: a resync asked for while the receive owner is persisting
 * (BUSY) is kept and applied when the persist ends. */
static struct efs_raft *persist_hook_r;
static int persist_hook_rc = -1, persist_hook_pending = -1;
static int resync_persist_hook(void *net, int (*persist)(void *), void *ctx)
{
    (void)net;
    if (persist_hook_rc == -1) { /* one-shot: the first persist of the receive */
        persist_hook_rc = efs_raft_request_resync(persist_hook_r);
        persist_hook_pending = efs_raft_resync_pending(persist_hook_r);
    }
    return persist(ctx);
}

static void test_resync_during_persist_is_kept(void)
{
    struct efs_raft_cfg cfg; struct efs_raft_store *st;
    struct app app = {0};
    struct efs_raft *r;

    memset(&cfg, 0, sizeof(cfg));
    st = efs_raft_mem_create();
    cfg.n = 3; cfg.id = 1; cfg.voters = 7;
    cfg.store = st; cfg.store_ctx = st; cfg.send = discard_send;
    cfg.apply = apply_cmd; cfg.app = &app; cfg.snap_chunk = snap_chunk;
    cfg.election_ticks = 10; cfg.heartbeat_ticks = 2;
    cfg.recv_persist = resync_persist_hook;
    r = test_raft_new(&cfg);
    CHECK(r != NULL, "persist fixture");
    if (!r) { efs_raft_mem_free(st); return; }
    persist_hook_r = r; persist_hook_rc = -1; persist_hook_pending = -1;
    CHECK(k127_ae(r, 0, 1, 0) == EFS_OK, "entry appended through the persist hook");
    CHECK(persist_hook_rc == EFS_ERR_BUSY && persist_hook_pending == 0,
          "the request made inside the persist is BUSY and not yet pending");
    CHECK(efs_raft_resync_pending(r), "the request is pending once the persist ended");
    efs_raft_free(r); efs_raft_mem_free(st);
}

static void test_snap_imported_guards(void)
{
    struct efs_raft_cfg cfg; struct efs_raft_store *st;
    struct k113_app app = { .busy_for = 5 };
    struct efs_raft *r;
    uint8_t buf[16];

    /* single voter: it leads again after the snapshot chunks, and
     * a leader never installs a host import */
    k113_fixture(&cfg, &st, &app, 1);
    r = test_raft_new(&cfg);
    CHECK(r != NULL, "k113 leader fixture");
    if (!r) { efs_raft_mem_free(st); return; }
    CHECK(k113_send(r, 5, 0, 0, 1, buf) == EFS_OK, "chunk 0");
    CHECK(k113_send(r, 5, 3, 0, 1, buf) == EFS_OK, "chunk 1");
    CHECK(k113_send(r, 5, 6, 1, 1, buf) == EFS_OK, "closing chunk queued");
    for (int i = 0; i < 40 && efs_raft_role(r) != EFS_RAFT_LEADER; i++)
        (void)efs_raft_tick(r);
    CHECK(efs_raft_role(r) == EFS_RAFT_LEADER, "member leads");
    CHECK(efs_raft_snap_imported(r, 5, 1) == EFS_ERR_INVAL, "a leader refuses the import");
    efs_raft_free(r); efs_raft_mem_free(st);
}

/* K113 round 3: send hook that counts, records the last message and can fail. */
static int k113_sent, k113_send_rc;
static struct efs_raft_msg k113_last;
static int k113_counting_send(void *net, const struct efs_raft_msg *msg)
{
    (void)net;
    k113_sent++;
    k113_last = *msg;
    k113_last.nentries = 0;
    return k113_send_rc;
}

static struct efs_raft *k113_follower(struct efs_raft_cfg *cfg,
                                      struct efs_raft_store **st,
                                      struct k113_app *app)
{
    struct efs_raft *r;
    uint8_t buf[16];

    k113_fixture(cfg, st, app, 3);
    cfg->send = k113_counting_send;
    r = test_raft_new(cfg);
    CHECK(r != NULL, "k113 follower fixture");
    if (!r) { efs_raft_mem_free(*st); return NULL; }
    (void)k113_send(r, 5, 0, 0, 7, buf);
    (void)k113_send(r, 5, 3, 0, 7, buf);
    return r;
}

static void test_snap_imported_send_and_leader(void)
{
    struct efs_raft_cfg cfg; struct efs_raft_store *st;
    struct k113_app app = { .busy_for = 5, .refuse_for = 9 };
    struct efs_raft *r;
    uint8_t buf[16];
    int before, i;

    /* c: the install succeeded, the ack send failed: the result is the install */
    r = k113_follower(&cfg, &st, &app);
    if (!r) return;
    k113_send_rc = EFS_OK;
    CHECK(k113_send(r, 5, 6, 1, 7, buf) == EFS_OK, "closing chunk queued");
    k113_send_rc = EFS_ERR_IO;
    k113_sent = 0;
    CHECK(efs_raft_snap_imported(r, 5, 1) == EFS_OK, "installed although the ack send fails");
    CHECK(k113_sent == 1 && efs_raft_snap_index(r) == 5 && efs_raft_applied(r) == 5,
          "the ack was tried and the image is installed");
    CHECK(k113_last.type == EFS_RAFT_MSG_SNAP_REP && k113_last.to == 0 &&
          k113_last.success == 1 && k113_last.match_index == 5, "the ack names the image");
    k113_send_rc = EFS_OK;
    efs_raft_free(r); efs_raft_mem_free(st);

    /* d: no known leader: installed, nothing sent */
    r = k113_follower(&cfg, &st, &app);
    if (!r) return;
    CHECK(k113_send(r, 5, 6, 1, 7, buf) == EFS_OK, "closing chunk queued");
    for (i = 0; i < 40 && efs_raft_leader(r) >= 0; i++)
        (void)efs_raft_tick(r);
    CHECK(efs_raft_leader(r) < 0, "the leader is unknown");
    before = k113_sent;
    CHECK(efs_raft_snap_imported(r, 5, 1) == EFS_OK, "installed without a leader");
    CHECK(k113_sent == before, "no message is sent");
    CHECK(efs_raft_snap_index(r) == 5, "snapshot index is X's");
    efs_raft_free(r); efs_raft_mem_free(st);

    /* the refusal reply of a chunk 0 the host refuses */
    r = k113_follower(&cfg, &st, &app);
    if (!r) return;
    CHECK(k113_send(r, 5, 6, 1, 7, buf) == EFS_OK, "closing chunk queued");
    k113_sent = 0;
    CHECK(k113_send(r, 9, 0, 1, 7, buf) == EFS_OK, "Y refused");
    CHECK(k113_sent == 1 && k113_last.type == EFS_RAFT_MSG_SNAP_REP && k113_last.to == 0 &&
          k113_last.success == 1 && k113_last.vote_granted == 0 &&
          k113_last.prev_index == 0, "refusal reply: success, no vote, prev_index = offset");
    efs_raft_free(r); efs_raft_mem_free(st);
}

/* The host's election veto (efs_raft_set_pressure while an import is not
 * IDLE): no campaign starts under it, and it can campaign again after. */
static void test_pressure_vetoes_campaign(void)
{
    struct efs_raft_cfg cfg; struct efs_raft_store *st;
    struct k113_app app = { .busy_for = 5 };
    struct efs_raft *r;
    uint8_t buf[16];
    int i, base;

    r = k113_follower(&cfg, &st, &app);
    if (!r) return;
    CHECK(k113_send(r, 5, 6, 1, 7, buf) == EFS_OK, "closing chunk queued");
    k113_send_rc = EFS_OK;
    efs_raft_set_pressure(r, 1);
    base = k113_sent;
    for (i = 0; i < 100; i++)
        (void)efs_raft_tick(r);
    CHECK(k113_sent == base && efs_raft_leader(r) == 0, "no campaign while the import runs");
    CHECK(efs_raft_snap_imported(r, 5, 1) == EFS_OK, "install");
    efs_raft_set_pressure(r, 0);
    for (i = 0; i < 100 && k113_last.type != EFS_RAFT_MSG_PREVOTE_REQ; i++)
        (void)efs_raft_tick(r);
    CHECK(k113_last.type == EFS_RAFT_MSG_PREVOTE_REQ, "it campaigns again after the install");
    efs_raft_free(r); efs_raft_mem_free(st);
}

/* Compacting without a snap_get blob must not skip a learner ahead.
 * wait_voters stays BUSY — match never reaches commit. */
static void test_install_snapshot_needs_blob(void)
{
    struct net n;
    struct efs_raft_store *st[5];
    struct app app[5];
    struct efs_raft_cfg cfg;
    int i, lid;

    boot_n(&n, st, app, &cfg, 5, 0x7);
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    for (i = 0; i < 20; i++) {
        uint8_t cmd = (uint8_t)i;
        uint64_t idx = 0;

        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose");
        if (elect(&n, 2) < 0)
            CHECK(0, "elect during propose");
        lid = leader_id(&n);
        CHECK(lid >= 0, "leader still");
    }
    CHECK(efs_raft_snapshot(n.r[lid]) == EFS_OK, "metadata-only snap");
    CHECK(wait_voters(&n, 0x1f, 40) < 0, "empty snap cannot skip apply");
    CHECK(efs_raft_applied(n.r[3]) == 0, "learner 3 still empty");
    CHECK(app[3].snap_at == 0, "learner 3 no snap_put");
    free_n(&n, st, 5);
}

/* Leader compacts, then its PROCESS restarts before any learner has
 * installed: the store reloads snap_idx/snap_term but the snapshot blob is
 * memory-only and is gone. A restarted leader must still serve
 * InstallSnapshot by re-exporting the app state at its current applied
 * index — otherwise a follower behind snap_idx rejects the metadata-only
 * SNAP forever and can never catch up (observed live: fcstor005 starved at
 * applied=249 after a rolling restart of the compacted leader). */
static void test_install_snapshot_restarted_leader(void)
{
    struct net n;
    struct efs_raft_store *st[5];
    struct app app[5];
    struct efs_raft_cfg cfg;
    int i, lid, t;
    uint64_t snap_at = 0;

    boot_n(&n, st, app, &cfg, 5, 0x7);
    cfg.snap_open = snap_open;
    cfg.snap_read = snap_read;
    cfg.snap_close = snap_close;
    cfg.snap_chunk = snap_chunk;
    for (i = 0; i < 5; i++) {
        efs_raft_free(n.r[i]);
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.app = &app[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        n.r[i] = test_raft_new(&cfg);
        CHECK(n.r[i] != NULL, "raft with snap hooks");
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    for (i = 0; i < 40; i++) {
        uint8_t cmd = (uint8_t)('A' + (i % 26));
        uint64_t idx = 0;

        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose");
        if (elect(&n, 2) < 0)
            CHECK(0, "elect during propose");
        lid = leader_id(&n);
        CHECK(lid >= 0, "leader still");
    }
    CHECK(efs_raft_applied(n.r[lid]) >= 40, "leader applied 40");
    CHECK(efs_raft_snapshot(n.r[lid]) == EFS_OK, "leader snap");
    snap_at = app[lid].snap_at;
    CHECK(snap_at >= 40, "snap captured SM");

    /* Process restart: same store (snap_idx survives), fresh efs_raft
     * (blob gone). Win the next election with the smallest deadline. */
    efs_raft_free(n.r[lid]);
    app[lid].drop_blob = 1;
    cfg.id = lid;
    cfg.store = st[lid];
    cfg.store_ctx = st[lid];
    cfg.app = &app[lid];
    cfg.election_ticks = 2;
    cfg.heartbeat_ticks = 1;
    cfg.voters = 0x7;
    cfg.n = 3;
    n.r[lid] = test_raft_new(&cfg);
    CHECK(n.r[lid] != NULL, "leader restarted");
    for (t = 0; t < 60 && leader_id(&n) != lid; t++)
        if (elect(&n, 1) < 0)
            break;
    CHECK(leader_id(&n) == lid, "restarted node re-elected");

    lid = wait_voters(&n, 0x1f, 80);
    CHECK(lid >= 0, "grew via InstallSnapshot from restarted leader");
    CHECK(app[3].snap_at >= snap_at, "learner 3 installed regenerated snap");
    CHECK(app[4].snap_at >= snap_at, "learner 4 installed regenerated snap");
    CHECK(efs_raft_applied(n.r[3]) >= app[3].snap_at, "learner 3 applied");
    CHECK(efs_raft_applied(n.r[4]) >= app[4].snap_at, "learner 4 applied");
    CHECK(app[3].n == app[lid].n && app[3].last == app[lid].last,
          "learner 3 SM matches");
    free_n(&n, st, 5);
}

/* A snapshot larger than one chunk. A follower whose log was truncated
 * behind the snap point catches up across ≥ 3 chunks. A leader change
 * mid-transfer restarts at offset 0. Freeing the follower after the first
 * chunk leaves the partial image unapplied. */
static void test_snap_chunks(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid, fol, keep;
    uint32_t resets;

    boot_n(&n, st, app, &cfg, 3, 0x7);
    cfg.snap_open = snap_open;
    cfg.snap_read = snap_read;
    cfg.snap_close = snap_close;
    cfg.snap_chunk = snap_chunk;
    cfg.snap_chunk_bytes = 16;
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        app[i].wide = 1;
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.app = &app[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        n.r[i] = test_raft_new(&cfg);
        CHECK(n.r[i] != NULL, "raft with chunked snap");
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    for (i = 0; i < 8; i++) {
        uint8_t cmd = (uint8_t)('a' + i);
        uint64_t idx = 0;

        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose");
        if (elect(&n, 2) < 0)
            CHECK(0, "elect during propose");
        lid = leader_id(&n);
    }
    for (i = 0; i < 3; i++)
        CHECK(efs_raft_snapshot(n.r[i]) == EFS_OK, "snapshot voter");
    fol = (lid + 1) % 3;
    keep = (lid + 2) % 3;
    efs_raft_free(n.r[fol]);
    efs_raft_mem_free(st[fol]);
    st[fol] = efs_raft_mem_create();
    cfg.id = fol;
    cfg.store = st[fol];
    cfg.store_ctx = st[fol];
    cfg.app = &app[fol];
    cfg.election_ticks = 40;
    cfg.voters = 0x7;
    cfg.n = 3;
    n.r[fol] = test_raft_new(&cfg);
    CHECK(n.r[fol] != NULL, "empty follower");
    efs_raft_allow_campaign(n.r[fol], 0);
    n.snap_chunks = 0;
    n.snap_hold = 1;
    n.snap_hold_to = fol;
    n.snap_hold_left = 1;
    CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "first chunks");
    CHECK(n.snap_chunks >= 2, "at least two chunks sent");
    CHECK(app[fol].part_applied == 0, "partial snap not applied");
    CHECK(app[fol].part_len > 0, "partial bytes staged");
    resets = app[fol].part_resets;
    CHECK(resets >= 1, "offset 0 started a part");
    n.drop[fol] = 1;
    efs_raft_free(n.r[fol]);
    n.r[fol] = NULL;
    CHECK(app[fol].part_applied == 0, "crash leaves the part unapplied");
    efs_raft_mem_free(st[fol]);
    st[fol] = efs_raft_mem_create();
    cfg.store = st[fol];
    cfg.store_ctx = st[fol];
    n.r[fol] = test_raft_new(&cfg);
    CHECK(n.r[fol] != NULL, "follower after crash");
    efs_raft_allow_campaign(n.r[fol], 0);
    efs_raft_allow_campaign(n.r[lid], 0);
    CHECK(efs_raft_step_down(n.r[lid]) == EFS_OK, "step down mid-transfer");
    CHECK(elect(&n, 40) == 1, "new leader");
    CHECK(leader_id(&n) == keep, "survivor leads");
    lid = keep;
    n.drop[fol] = 0;
    n.snap_hold = 0;
    n.snap_chunks = 0;
    n.snap_restart_watch = 1;
    n.snap_restart_seen = 0;
    for (i = 0; i < 8; i++)
        CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "resume snap");
    CHECK(n.snap_restart_seen, "new leader sent a snapshot");
    CHECK(n.snap_restart_off == 0, "transfer restarts at offset 0");
    CHECK(n.snap_chunks >= 3, "catch-up spans at least 3 chunks");
    CHECK(app[fol].part_resets > resets, "offset 0 reopened the part");
    CHECK(app[fol].part_applied == 1, "done imports the snapshot");
    CHECK(app[fol].n == app[lid].n && app[fol].last == app[lid].last,
          "follower SM matches");
    free(app[0].part);
    free(app[1].part);
    free(app[2].part);
    free_n(&n, st, 3);
}

/* W147 (orcd-mini, 2026-10-22): the leader's stored snapshot point had no
 * file, so every send_snap re-exported at the CURRENT applied index. While
 * the group kept committing, each export got a new index, the peer's offset
 * went back to 0, and a 5.2 GB transfer never finished. A transfer must keep
 * the image it started while the leader commits between chunks. */
static void test_snap_transfer_survives_commits(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid, fol, keep;

    boot_n(&n, st, app, &cfg, 3, 0x7);
    cfg.snap_open = snap_open;
    cfg.snap_read = snap_read;
    cfg.snap_close = snap_close;
    cfg.snap_chunk = snap_chunk;
    cfg.snap_chunk_bytes = 16;
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        app[i].wide = 1;
        cfg.id = i; cfg.store = st[i]; cfg.store_ctx = st[i]; cfg.app = &app[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        n.r[i] = test_raft_new(&cfg);
        CHECK(n.r[i] != NULL, "raft with chunked snap");
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    for (i = 0; i < 8; i++) {
        uint8_t cmd = (uint8_t)('a' + i);
        uint64_t idx = 0;
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose");
        if (elect(&n, 2) < 0)
            CHECK(0, "elect during propose");
        lid = leader_id(&n);
    }
    CHECK(lid >= 0 && efs_raft_snapshot(n.r[lid]) == EFS_OK, "leader snapshot");
    fol = (lid + 1) % 3;
    keep = (lid + 2) % 3;
    /* Restart the leader: its stored snap point survives in the store, but
     * the file for it is gone for good (as on orcd-mini). */
    app[lid].missing_at = efs_raft_snap_index(n.r[lid]);
    efs_raft_free(n.r[lid]);
    cfg.id = lid; cfg.store = st[lid]; cfg.store_ctx = st[lid]; cfg.app = &app[lid];
    cfg.election_ticks = 2; cfg.heartbeat_ticks = 1; cfg.voters = 0x7; cfg.n = 3;
    n.r[lid] = test_raft_new(&cfg);
    CHECK(n.r[lid] != NULL, "leader restarted");
    efs_raft_allow_campaign(n.r[keep], 0);
    efs_raft_allow_campaign(n.r[fol], 0);
    for (i = 0; i < 60 && leader_id(&n) != lid; i++)
        if (elect(&n, 1) < 0)
            break;
    CHECK(leader_id(&n) == lid, "restarted node leads again");
    app[lid].opens = 0;
    efs_raft_free(n.r[fol]);
    efs_raft_mem_free(st[fol]);
    st[fol] = efs_raft_mem_create();
    cfg.id = fol; cfg.store = st[fol]; cfg.store_ctx = st[fol]; cfg.app = &app[fol];
    cfg.election_ticks = 400; cfg.voters = 0x7; cfg.n = 3;
    n.r[fol] = test_raft_new(&cfg);
    CHECK(n.r[fol] != NULL, "empty follower needs a snapshot");
    efs_raft_allow_campaign(n.r[fol], 0);
    n.snap_hold = 1;
    n.snap_hold_to = fol;
    /* One chunk per tick, and a fresh commit before every tick. */
    for (i = 0; i < 40 && !app[fol].part_applied; i++) {
        uint8_t cmd = (uint8_t)('A' + (i % 26));
        uint64_t idx = 0;
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "commit during transfer");
        n.snap_hold_left = 1;
        CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "tick");
    }
    n.snap_hold = 0;
    CHECK(app[fol].part_applied, "snapshot transfer completes while the leader commits");
    CHECK(app[lid].opens <= 2, "the leader keeps one export instead of one per send");
    free(app[0].part);
    free(app[1].part);
    free(app[2].part);
    free_n(&n, st, 3);
}

/* Empty AppendEntries that matches prev must not report a stale
 * uncommitted tail as replicated. */
static void test_ae_reply_match_stops_at_prev(void)
{
    struct net n = { .n = 3, .cap_rep = 1 };
    struct efs_raft_store *st;
    struct app app;
    struct efs_raft_cfg cfg;
    struct efs_raft_msg ae;
    uint8_t prefix = 'C', junk = 'S';

    memset(&app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    st = efs_raft_mem_create();
    CHECK(st && st->append(st, 1, 1, &prefix, 1) == EFS_OK, "prefix");
    CHECK(st->append(st, 2, 1, &junk, 1) == EFS_OK, "stale tail");
    CHECK(st->save_hard(st, 1, -1) == EFS_OK, "hard");
    cfg.n = 3;
    cfg.id = 1;
    cfg.store = st;
    cfg.store_ctx = st;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    cfg.app = &app;
    cfg.election_ticks = 10;
    cfg.heartbeat_ticks = 2;
    n.drop[0] = 1;
    n.r[1] = test_raft_new(&cfg);
    CHECK(n.r[1] != NULL, "follower");
    efs_raft_allow_campaign(n.r[1], 0);
    memset(&ae, 0, sizeof(ae));
    ae.type = EFS_RAFT_MSG_AE_REQ;
    ae.from = 0;
    ae.to = 1;
    ae.term = 4;
    ae.prev_index = 1;
    ae.prev_term = 1;
    ae.leader_commit = 2; /* Leader committed its own replacement at index 2. */
    CHECK(efs_raft_recv(n.r[1], &ae) == EFS_OK, "empty ae");
    CHECK(n.cap_n == 1, "one reply");
    CHECK(n.cap_ok == 1, "prev matched");
    CHECK(n.cap_match == 1, "match stops at prev, not the stale tail");
    CHECK(app.last != 'S', "stale command was not applied");
    CHECK(efs_raft_commit(n.r[1])==1 && app.n==1,"commit stops at request-proven prefix");
    ae.nentries=1;ae.entries[0].term=4;ae.entries[0].cmd=(const uint8_t*)"R";ae.entries[0].clen=1;
    CHECK(efs_raft_recv(n.r[1],&ae)==EFS_OK && efs_raft_commit(n.r[1])==2 && app.last=='R',
          "matched replacement commits after stale tail truncation");
    ae.nentries=0;ae.leader_commit=3;
    CHECK(efs_raft_recv(n.r[1],&ae)==EFS_OK && efs_raft_commit(n.r[1])==2,
          "short-prefix probe never rolls commit backward");
    ae.prev_term=99;
    CHECK(efs_raft_recv(n.r[1],&ae)==EFS_ERR_PROTO,"reject conflict with committed prev without truncation");
    ae.prev_term=1;ae.nentries=1;ae.entries[0].term=99;
    CHECK(efs_raft_recv(n.r[1],&ae)==EFS_ERR_PROTO,"reject replacement of committed entry");
    uint64_t last_index=0,last_term=0;
    CHECK(st->last(st,&last_index,&last_term)==EFS_OK && last_index==2 && last_term==4,
          "committed bytes remain intact after malformed conflicts");
    efs_raft_free(n.r[1]);
    efs_raft_mem_free(st);
}

/* W145 (orcd-mini n2, 2026-10-22): a deposed leader kept an unreplicated
 * tail from its old term. The new leader sent it an older snapshot; the
 * already-applied install path then committed min(leader_commit, own log
 * tail) and applied the follower's OWN unproven entry at an index the
 * cluster had committed differently. Every later AppendEntries conflicted
 * "at or below commit" and was refused for good. A snapshot proves only
 * its own last index; the tail waits for a matching AppendEntries. */
static void test_snapshot_commit_stops_at_snapshot(void)
{
    struct net n = { .n = 3, .cap_rep = 1 };
    struct efs_raft_store *st;
    struct app app;
    struct efs_raft_cfg cfg;
    struct efs_raft_msg m;
    const uint8_t *cmds = (const uint8_t *)"ABCXY";

    memset(&app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    st = efs_raft_mem_create();
    for (uint64_t i = 0; i < 5; i++)
        CHECK(st && st->append(st, i + 1, 1, cmds + i, 1) == EFS_OK, "seed log");
    CHECK(st->save_hard(st, 1, -1) == EFS_OK, "hard");
    cfg.n = 3; cfg.id = 1; cfg.store = st; cfg.store_ctx = st;
    cfg.send = send_now; cfg.net = &n; cfg.apply = apply_cmd; cfg.app = &app;
    cfg.snap_chunk = snap_chunk; cfg.election_ticks = 10; cfg.heartbeat_ticks = 2;
    n.drop[0] = 1;
    n.r[1] = test_raft_new(&cfg);
    CHECK(n.r[1] != NULL, "follower");
    if (!n.r[1]) { efs_raft_mem_free(st); return; }
    efs_raft_allow_campaign(n.r[1], 0);
    /* New leader (term 2) proves the common prefix 1..3. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.prev_index = 3; m.prev_term = 1; m.leader_commit = 3;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && efs_raft_commit(n.r[1]) == 3 &&
          app.last == 'C', "proven prefix commits and applies");
    /* An older snapshot (incl 2) with the leader's commit at 5. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_SNAP_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.last_log_index = 2; m.last_log_term = 1; m.leader_commit = 5; m.success = 1;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK, "older snapshot accepted");
    CHECK(efs_raft_commit(n.r[1]) == 3, "snapshot does not commit the unproven tail");
    CHECK(app.last == 'C' && efs_raft_applied(n.r[1]) == 3,
          "follower's own stale entries 4..5 are not applied");
    /* The leader's entries at 4..5 replace the stale tail and commit. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.prev_index = 3; m.prev_term = 1; m.leader_commit = 5; m.nentries = 2;
    m.entries[0].term = 2; m.entries[0].cmd = (const uint8_t *)"R"; m.entries[0].clen = 1;
    m.entries[1].term = 2; m.entries[1].cmd = (const uint8_t *)"S"; m.entries[1].clen = 1;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && efs_raft_commit(n.r[1]) == 5 &&
          app.last == 'S', "leader's entries replace the stale tail and commit");
    efs_raft_free(n.r[1]);
    efs_raft_mem_free(st);
}

/* K1/W145 (orcd-mini, 2026-10-22): the new group-2 leader sent a 4.7 GB
 * snapshot to n2, 12 entries behind. Right after an election no window is
 * outstanding, so a commit probe carries prev_index 0 and its reply match
 * 0. The success path set next_index = match + 1 = 1, below the log floor,
 * and the next send was an InstallSnapshot. A success must never lower
 * next_index; the near follower gets AppendEntries. */
static void test_probe_ack_keeps_next_index(void)
{
    struct net n;
    struct efs_raft_store *st;
    struct app app;
    struct efs_raft_cfg cfg;
    struct efs_raft_msg m;
    struct efs_raft_peer_progress pp;
    uint64_t term = 0;
    int t;

    memset(&n, 0, sizeof(n));
    memset(&app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    n.n = 3;
    st = efs_raft_mem_create();
    for (uint64_t i = 1; i <= 10; i++)
        CHECK(st && st->append(st, i, 1, (const uint8_t *)"A", 1) == EFS_OK, "seed log");
    CHECK(st->save_hard(st, 1, -1) == EFS_OK, "hard");
    CHECK(st->save_snap(st, 5, 1) == EFS_OK, "snapshot at 5: log floor 6");
    cfg.n = 3; cfg.id = 0; cfg.voters = 0x7; cfg.store = st; cfg.store_ctx = st;
    cfg.send = send_now; cfg.net = &n; cfg.apply = apply_cmd; cfg.app = &app;
    cfg.snap_open = snap_open; cfg.snap_read = snap_read; cfg.snap_close = snap_close;
    cfg.snap_chunk = snap_chunk; cfg.election_ticks = 2; cfg.heartbeat_ticks = 1;
    cfg.boot_id = 1;
    n.drop[1] = n.drop[2] = 1;
    n.r[0] = test_raft_new(&cfg);
    CHECK(n.r[0] != NULL, "leader-to-be");
    if (!n.r[0]) { efs_raft_mem_free(st); return; }
    for (t = 0; t < 10; t++)
        (void)efs_raft_tick(n.r[0]);
    CHECK(efs_raft_term(n.r[0]) == 1, "pre-vote keeps the term");
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_PREVOTE_REP; m.from = 1; m.to = 0; m.term = 1;
    m.prev_term = 2; m.vote_granted = 1; m.boot_id = 1;
    CHECK(efs_raft_recv(n.r[0], &m) == EFS_OK &&
          efs_raft_role(n.r[0]) == EFS_RAFT_CANDIDATE, "campaigns after a pre-vote quorum");
    CHECK(st->load_hard(st, &term, &(int32_t){0}) == EFS_OK && term == 2, "term 2");
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_VOTE_REP; m.from = 1; m.to = 0; m.term = term;
    m.vote_granted = 1; m.boot_id = 1;
    CHECK(efs_raft_recv(n.r[0], &m) == EFS_OK &&
          efs_raft_role(n.r[0]) == EFS_RAFT_LEADER, "elected");
    CHECK(efs_raft_peer_progress(n.r[0], 1, &pp) == EFS_OK && pp.next_index == 11,
          "next_index after election is the old tail + 1");
    /* Reply to a commit/read probe sent with prev_index 0. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP; m.from = 1; m.to = 0; m.term = term; m.boot_id = 1;
    m.success = 1; m.vote_granted = 1; m.match_index = 0;
    n.snap_chunks = 0;
    CHECK(efs_raft_recv(n.r[0], &m) == EFS_OK, "probe ack accepted");
    CHECK(efs_raft_peer_progress(n.r[0], 1, &pp) == EFS_OK && pp.next_index == 11,
          "a match-0 probe ack does not drop next_index below the log floor");
    for (t = 0; t < 4; t++)
        (void)efs_raft_tick(n.r[0]);
    CHECK(n.snap_chunks == 0, "near follower gets AppendEntries, not InstallSnapshot");
    /* A rejection with a hint above the floor still walks back by hint. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP; m.from = 1; m.to = 0; m.term = term; m.boot_id = 1;
    m.success = 0; m.match_index = 7;
    CHECK(efs_raft_recv(n.r[0], &m) == EFS_OK &&
          efs_raft_peer_progress(n.r[0], 1, &pp) == EFS_OK && pp.next_index == 8 &&
          n.snap_chunks == 0, "reject hint 7 sets next_index 8, no snapshot");
    efs_raft_free(n.r[0]);
    efs_raft_mem_free(st);
}

/* K1/W145 term hint: a deposed leader's unreplicated tail (term 1 entries
 * 4..8 above commit 3) conflicts with the new leader. The rejection hints
 * below the whole uncommitted run of the conflicting term, so the tail walks
 * back in one round trip instead of one index per round trip. The walk
 * never goes below commit. */
static void test_conflict_hint_skips_term_run(void)
{
    struct net n = { .n = 3, .cap_rep = 1 };
    struct efs_raft_store *st;
    struct app app;
    struct efs_raft_cfg cfg;
    struct efs_raft_msg m;
    uint64_t li = 0, lt = 0;

    memset(&app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    st = efs_raft_mem_create();
    for (uint64_t i = 1; i <= 8; i++)
        CHECK(st && st->append(st, i, 1, (const uint8_t *)"A", 1) == EFS_OK, "seed log");
    CHECK(st->save_hard(st, 1, -1) == EFS_OK, "hard");
    cfg.n = 3; cfg.id = 1; cfg.voters = 0x7; cfg.store = st; cfg.store_ctx = st;
    cfg.send = send_now; cfg.net = &n; cfg.apply = apply_cmd; cfg.app = &app;
    cfg.election_ticks = 10; cfg.heartbeat_ticks = 2;
    n.drop[0] = 1;
    n.r[1] = test_raft_new(&cfg);
    CHECK(n.r[1] != NULL, "follower");
    if (!n.r[1]) { efs_raft_mem_free(st); return; }
    efs_raft_allow_campaign(n.r[1], 0);
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 1;
    m.prev_index = 3; m.prev_term = 1; m.leader_commit = 3;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && efs_raft_commit(n.r[1]) == 3, "commit 3");
    /* New leader (term 2): its entry 8 is term 2. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.prev_index = 8; m.prev_term = 2; m.leader_commit = 3;
    n.cap_n = 0;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && n.cap_n == 1 && !n.cap_ok,
          "conflict rejected");
    CHECK(n.cap_match == 3, "hint skips the conflicting term run down to commit");
    CHECK(st->last(st, &li, &lt) == EFS_OK && li == 7, "only prev and after truncated");
    /* The leader's next AE from the hint replaces the tail in one batch. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.prev_index = 3; m.prev_term = 1; m.leader_commit = 5; m.nentries = 2;
    m.entries[0].term = 1; m.entries[0].cmd = (const uint8_t *)"A"; m.entries[0].clen = 1;
    m.entries[1].term = 2; m.entries[1].cmd = (const uint8_t *)"N"; m.entries[1].clen = 1;
    n.cap_n = 0;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && n.cap_ok && n.cap_match == 5 &&
          efs_raft_commit(n.r[1]) == 5 && app.last == 'N', "tail replaced and committed");
    CHECK(st->last(st, &li, &lt) == EFS_OK && li == 5 && lt == 2, "stale tail gone");
    efs_raft_free(n.r[1]);
    efs_raft_mem_free(st);
}

/* K1/W145 (orcd-mini, 2026-10-22): every restart ran hundreds of elections
 * (group 2: term 923 -> 1121 in one restart). Each node starts its groups
 * before its peers listen and campaigned alone, one term per election
 * timeout; the late node then deposed the healthy leader on contact.
 * With pre-vote an isolated node keeps its term, and a staggered restart of
 * all three nodes costs a bounded number of elections. */
static void restart_node(struct net *n, struct efs_raft_store **st, struct app *app,
                         struct efs_raft_cfg *cfg, int i)
{
    efs_raft_free(n->r[i]);
    cfg->id = i;
    cfg->store = st[i];
    cfg->store_ctx = st[i];
    cfg->app = &app[i];
    cfg->election_ticks = 4;
    cfg->heartbeat_ticks = 1;
    cfg->rng_seed = 1000u + (uint64_t)i;
    n->r[i] = test_raft_new(cfg);
    n->drop[i] = 0;
}

static void test_restart_elections_bounded(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    uint64_t t0, lt;
    int i, lid, t;

    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 40) == 1, "initial leader");
    lid = leader_id(&n);
    for (i = 0; i < 5 && lid >= 0; i++) {
        uint8_t cmd = (uint8_t)('a' + i);
        uint64_t idx = 0;
        CHECK(efs_raft_propose(n.r[lid], &cmd, 1, &idx) == EFS_OK, "propose");
        CHECK(elect(&n, 3) >= 0, "replicate");
    }
    t0 = efs_raft_term(n.r[0]);
    for (i = 0; i < 3; i++)
        if (efs_raft_term(n.r[i]) > t0)
            t0 = efs_raft_term(n.r[i]);

    /* Full stop: no node runs. */
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        n.r[i] = NULL;
        n.drop[i] = 1;
    }
    /* n1 restarts first and runs alone for 100 minimum election timeouts. */
    restart_node(&n, st, app, &cfg, 0);
    CHECK(n.r[0] != NULL, "n1 restarted");
    CHECK(elect(&n, 400) == 0, "a lone node cannot lead");
    CHECK(efs_raft_term(n.r[0]) == t0,
          "a lone restarted node does not raise its term (pre-vote)");
    /* n2 comes up: one election. */
    restart_node(&n, st, app, &cfg, 1);
    CHECK(elect(&n, 100) == 1, "n1+n2 elect one leader");
    lid = leader_id(&n);
    CHECK(lid >= 0 && efs_raft_term(n.r[lid]) <= t0 + 2,
          "the first quorum costs at most two elections");
    lt = lid >= 0 ? efs_raft_term(n.r[lid]) : 0;
    /* n3 restarts but cannot reach anyone for 400 election timeouts
     * (still in its storage inventory, or not yet listening). */
    restart_node(&n, st, app, &cfg, 2);
    n.isolate[2] = 1;
    n.drop[2] = 1;
    for (t = 0; t < 1600; t++) {
        CHECK(efs_raft_tick(n.r[2]) == EFS_OK, "isolated tick");
        CHECK(elect(&n, 1) == 1, "leader holds");
    }
    CHECK(efs_raft_term(n.r[2]) <= lt, "an isolated node does not raise its term");
    n.isolate[2] = 0;
    n.drop[2] = 0;
    CHECK(elect(&n, 100) == 1, "one leader after n3 joins");
    CHECK(leader_id(&n) == lid && efs_raft_term(n.r[lid]) == lt,
          "the late node does not depose the leader");
    CHECK(efs_raft_term(n.r[2]) == lt, "the late node adopts the leader's term");
    CHECK(efs_raft_role(n.r[2]) == EFS_RAFT_FOLLOWER, "the late node follows");
    free_n(&n, st, 3);
}

/* Pre-vote never moves a receiver's term or vote, and a live leader's
 * followers refuse it. */
static void test_prevote_does_not_disturb(void)
{
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    struct efs_raft_msg m;
    uint64_t term;
    int lid, f;

    boot_n(&n, st, app, &cfg, 3, 0x7);
    CHECK(elect(&n, 40) == 1, "leader");
    lid = leader_id(&n);
    if (lid < 0) { free_n(&n, st, 3); return; }
    f = (lid + 1) % 3;
    term = efs_raft_term(n.r[f]);
    CHECK(elect(&n, 1) == 1, "heartbeat");
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_PREVOTE_REQ; m.from = (lid + 2) % 3; m.to = f;
    m.term = term; m.prev_term = term + 5; m.boot_id = 1;
    m.last_log_index = 1000; m.last_log_term = term;
    n.drop[m.from] = 1; /* the reply is not delivered */
    CHECK(efs_raft_recv(n.r[f], &m) == EFS_OK, "prevote request handled");
    CHECK(efs_raft_term(n.r[f]) == term && efs_raft_role(n.r[f]) == EFS_RAFT_FOLLOWER,
          "a prevote request leaves term and role unchanged");
    n.drop[m.from] = 0;
    CHECK(elect(&n, 20) == 1 && leader_id(&n) == lid &&
          efs_raft_term(n.r[lid]) == term, "leader undisturbed");
    free_n(&n, st, 3);
}

/* W145 repair: a follower whose COMMITTED entry conflicts with the leader
 * (orcd-mini n2 before the snap_installed fix) refuses silently. After an
 * operator resync request it asks for the leader's snapshot instead
 * (rejection with match 0), installs it over its state and log, and then
 * follows normally. Without the request nothing changes. */
static void test_resync_replaces_diverged_follower(void)
{
    struct net n = { .n = 3, .cap_rep = 1 };
    struct efs_raft_store *st;
    struct app app;
    struct efs_raft_cfg cfg;
    struct efs_raft_msg m;
    uint8_t snap[13];
    uint64_t li = 0, lt = 0;

    memset(&app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    st = efs_raft_mem_create();
    CHECK(st && st->append(st, 1, 1, (const uint8_t *)"A", 1) == EFS_OK &&
          st->append(st, 2, 1, (const uint8_t *)"B", 1) == EFS_OK &&
          st->append(st, 3, 1, (const uint8_t *)"X", 1) == EFS_OK, "seed diverged log");
    CHECK(st->save_hard(st, 1, -1) == EFS_OK, "hard");
    cfg.n = 3; cfg.id = 1; cfg.voters = 0x7; cfg.store = st; cfg.store_ctx = st;
    cfg.send = send_now; cfg.net = &n; cfg.apply = apply_cmd; cfg.app = &app;
    cfg.snap_chunk = snap_chunk; cfg.election_ticks = 10; cfg.heartbeat_ticks = 2;
    n.drop[0] = 1;
    n.r[1] = test_raft_new(&cfg);
    CHECK(n.r[1] != NULL, "follower");
    if (!n.r[1]) { efs_raft_mem_free(st); return; }
    efs_raft_allow_campaign(n.r[1], 0);
    /* The stray entry X at index 3 gets committed and applied (the bug). */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 1;
    m.prev_index = 3; m.prev_term = 1; m.leader_commit = 3;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && efs_raft_commit(n.r[1]) == 3 &&
          app.last == 'X', "stray entry committed and applied");
    /* The real leader (term 2) holds a different entry at 3. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.prev_index = 3; m.prev_term = 2; m.leader_commit = 5;
    n.cap_n = 0;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_ERR_PROTO && n.cap_n == 0,
          "without resync the conflict at commit is refused with no reply");
    CHECK(!efs_raft_resync_pending(n.r[1]) && efs_raft_request_resync(n.r[1]) == EFS_OK &&
          efs_raft_resync_pending(n.r[1]), "resync requested on the follower");
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && n.cap_n == 1 && n.cap_ok == 0 &&
          n.cap_match == 0, "with resync the conflict asks for a snapshot (match 0)");
    /* Leader's snapshot through index 5: membership 0x7, image (last 'E', n 5). */
    memset(snap, 0, sizeof(snap));
    wr32_t(snap, 0x7); wr32_t(snap + 4, 0);
    snap[8] = 'E'; wr32_t(snap + 9, 5);
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_SNAP_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.last_log_index = 5; m.last_log_term = 2; m.leader_commit = 5; m.success = 1;
    m.prev_index = 0; m.nentries = 1;
    m.entries[0].cmd = snap; m.entries[0].clen = sizeof(snap); m.entries[0].term = 2;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK, "leader snapshot accepted");
    CHECK(app.snap_at == 5 && app.last == 'E' && efs_raft_applied(n.r[1]) == 5 &&
          efs_raft_commit(n.r[1]) >= 5, "snapshot replaces the diverged state");
    CHECK(!efs_raft_resync_pending(n.r[1]), "resync request cleared by the install");
    CHECK(st->last(st, &li, &lt) == EFS_OK && li == 5 && lt == 2,
          "diverged log replaced by the snapshot point");
    /* Normal replication resumes from the snapshot. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.prev_index = 5; m.prev_term = 2; m.leader_commit = 6; m.nentries = 1;
    m.entries[0].term = 2; m.entries[0].cmd = (const uint8_t *)"F"; m.entries[0].clen = 1;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK && efs_raft_commit(n.r[1]) == 6 &&
          app.last == 'F', "follower replicates normally after the resync");
    efs_raft_allow_campaign(n.r[1], 1);
    n.drop[2] = 1; /* This fixture instantiates only replica 1. */
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_TIMEOUT_NOW; m.from = 0; m.to = 1; m.term = 2;
    m.prev_index = 0x7; m.last_log_index = 6; m.last_log_term = 2;
    m.leader_commit = 6;
    CHECK(efs_raft_recv(n.r[1], &m) == EFS_OK &&
          efs_raft_role(n.r[1]) == EFS_RAFT_CANDIDATE &&
          efs_raft_term(n.r[1]) == 3,
          "verified snapshot restores resync replica's election eligibility");
    efs_raft_free(n.r[1]);
    efs_raft_mem_free(st);
}

/* A resync survives leader replacement even before that leader has a
 * successful match for this voter. Its zero-prefix rejection must request
 * an image, rather than loop forever through log replay it refuses. */
static void test_resync_new_leader_without_match(void)
{
    struct net n={.n=3};struct efs_raft_store *st[3];struct app app[3]={{0}};
    struct efs_raft_cfg cfg={0};
    cfg.n=3;cfg.voters=7;cfg.boot_id=1;cfg.send=send_now;cfg.net=&n;
    cfg.apply=apply_cmd;cfg.snap_open=snap_open;cfg.snap_read=snap_read;
    cfg.snap_close=snap_close;cfg.snap_chunk=snap_chunk;
    cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=4u+(uint32_t)i*4;
        n.r[i]=test_raft_new(&cfg);CHECK(n.r[i]!=NULL,"resync election fixture");
    }
    CHECK(elect(&n,40)==1,"initial resync leader");
    int old=leader_id(&n);if(old<0){free_n(&n,st,3);return;}
    uint8_t data='A';uint64_t idx=0;
    CHECK(efs_raft_propose(n.r[old],&data,1,&idx)==EFS_OK && elect(&n,4)==1,
          "initial committed payload");
    int follower=(old+1)%3;
    CHECK(efs_raft_request_resync(n.r[follower])==EFS_OK,"request resync before transfer");
    n.drop[follower]=1;
    efs_raft_allow_campaign(n.r[old],0);
    CHECK(efs_raft_step_down(n.r[old])==EFS_OK && elect(&n,60)==1,"replacement leader");
    int leader=leader_id(&n);
    if(leader<0){free_n(&n,st,3);return;}
    CHECK(leader!=old && leader!=follower,"new leader elected without resync peer");
    struct efs_raft_peer_progress peer;
    CHECK(efs_raft_peer_progress(n.r[leader],follower,&peer)==EFS_OK &&
          peer.match_index==0,"new leader has no established peer prefix");
    uint64_t term=efs_raft_term(n.r[leader]);
    struct efs_raft_msg m={0};m.type=EFS_RAFT_MSG_AE_REQ;
    m.from=leader;m.to=follower;m.term=term;m.boot_id=1;
    n.drop[leader]=1;n.cap_rep=1;n.cap_n=0;
    CHECK(efs_raft_recv(n.r[follower],&m)==EFS_OK && n.cap_n==1 &&
          !n.cap_ok && !n.cap_match,"resync peer emits genuine zero rejection");
    n.drop[leader]=0;n.cap_rep=0;
    memset(&m,0,sizeof(m));m.type=EFS_RAFT_MSG_AE_REP;m.from=follower;
    m.to=leader;m.term=term;m.boot_id=1;m.success=1;
    CHECK(efs_raft_recv(n.r[leader],&m)==EFS_OK && !efs_raft_snap_wanted(n.r[leader]),
          "a successful prefix-zero read vote never requests an image");
    m.success=0;m.busy=1;
    CHECK(efs_raft_recv(n.r[leader],&m)==EFS_OK && !efs_raft_snap_wanted(n.r[leader]),
          "capacity BUSY does not request an image");
    m.busy=0;
    CHECK(efs_raft_recv(n.r[leader],&m)==EFS_OK && efs_raft_snap_wanted(n.r[leader]),
          "zero rejection requests image without previous match knowledge");
    CHECK(efs_raft_snapshot(n.r[leader])==EFS_OK,"pump exports requested image");
    n.drop[follower]=0;
    CHECK(efs_raft_recv(n.r[leader],&m)==EFS_OK &&
          !efs_raft_resync_pending(n.r[follower]) && app[follower].last=='A' &&
          efs_raft_applied(n.r[follower])==efs_raft_applied(n.r[leader]),
          "image heals resync peer after leader change");
    data='B';
    CHECK(efs_raft_propose(n.r[leader],&data,1,&idx)==EFS_OK && elect(&n,6)==1 &&
          app[follower].last=='B',"ordinary replication resumes after image");
    free_n(&n,st,3);
}

/* New leader's no-op is above the send cap armed at attach. A follower
 * that still holds a stale tail at that index must receive the no-op,
 * and the leader must not commit it off the stale reply. */
static void test_noop_over_stale_tail(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid, stale = 1;
    uint64_t last = 0, lterm = 0, et = 0;
    uint32_t clen;
    uint8_t buf[8];
    uint8_t prefix = 'C', junk = 'S';

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    cfg.heartbeat_ticks = 1;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        CHECK(st[i] && st[i]->append(st[i], 1, 1, &prefix, 1) == EFS_OK, "prefix");
        CHECK(st[i]->save_hard(st[i], 1, -1) == EFS_OK, "hard");
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
        CHECK(n.r[i] != NULL, "raft");
        efs_raft_arm_durable(n.r[i]);
    }
    CHECK(st[stale]->append(st[stale], 2, 1, &junk, 1) == EFS_OK, "stale tail");
    n.drop[stale] = 1;
    CHECK(elect(&n, 30) == 1, "elect without the stale node");
    lid = leader_id(&n);
    CHECK(lid >= 0 && lid != stale, "leader is not the stale node");
    CHECK(st[lid]->last(st[lid], &last, &lterm) == EFS_OK, "leader last");
    CHECK(last == 2, "leader appended the no-op");
    CHECK(lterm == efs_raft_term(n.r[lid]), "no-op is in the leader term");
    n.drop[stale] = 0;
    CHECK(elect(&n, 8) == 1, "heartbeats");
    CHECK(efs_raft_durable(n.r[lid], last) == EFS_OK, "durable");
    CHECK(elect(&n, 4) == 1, "after durable");
    clen = sizeof(buf);
    CHECK(st[stale]->get(st[stale], 2, &et, buf, &clen) == EFS_OK, "stale get");
    CHECK(et == efs_raft_term(n.r[lid]), "stale tail replaced by the no-op");
    CHECK(clen == 0, "no-op carries no command");
    CHECK(app[stale].last != 'S', "stale command was not applied");
    CHECK(efs_raft_commit(n.r[lid]) >= last, "no-op committed");
    for (i = 0; i < 3; i++) {
        uint64_t et2 = 0;
        uint32_t c2 = sizeof(buf);
        CHECK(st[i]->get(st[i], last, &et2, buf, &c2) == EFS_OK, "no-op present");
        CHECK(et2 == lterm && c2 == 0, "every log has this no-op");
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}

/* Sep 30 2026: with the durable ceiling armed, a propose that extends
 * send_idx past the outstanding batch re-sends that window (the Sep 29
 * latency rule). When the window already hit EFS_RAFT_AE_BYTES the resend
 * carries the same entries again: 300 KiB entries × N proposes to a
 * silent follower must stay at one window per heartbeat interval, not
 * one per propose. Small entries keep the replacement behaviour. */
/* A duplicate old prefix ACK must not retire the newer window that the
 * first ACK already started. Delayed replies are normal pipelined traffic. */
static void test_ae_duplicate_ack_preserves_newer_window(void)
{
    for (int protect=0; protect<2; protect++) {
        struct net n = {.n=3};
        struct efs_raft_store *st[3];
        struct app app[3] = {{0}};
        struct efs_raft_cfg cfg = {0};
        cfg.n=3;cfg.send=send_now;cfg.net=&n;cfg.apply=apply_cmd;
        cfg.heartbeat_ticks=1;cfg.preserve_ack_window=protect;
        for (int i=0;i<3;i++) {
            st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
            cfg.election_ticks=(uint32_t)(4+i*4);cfg.app=&app[i];
            n.r[i]=efs_raft_new(&cfg);CHECK(n.r[i]!=NULL,"ack window raft");
        }
        CHECK(elect(&n,20)==1,"ack window election");
        int leader=leader_id(&n),follower=(leader+1)%3;
        n.hold_ae_replies=1;
        uint8_t a='a',b='b';uint64_t first=0,last=0;
        CHECK(efs_raft_propose(n.r[leader],&a,1,&first)==EFS_OK,"first pending window");
        CHECK(efs_raft_propose(n.r[leader],&b,1,&last)==EFS_OK&&last>first,"extended window");
        struct efs_raft_msg reply={0};reply.type=EFS_RAFT_MSG_AE_REP;
        reply.from=follower;reply.to=leader;reply.term=efs_raft_term(n.r[leader]);
        reply.boot_id=1;reply.success=1;reply.match_index=first;
        int before=n.batches[follower];
        CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK,"partial ACK advances window");
        CHECK(n.batches[follower]>before,"remaining suffix sent after partial ACK");
        before=n.batches[follower];uint64_t committed=efs_raft_commit(n.r[leader]);
        CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK,"duplicate older ACK received");
        CHECK(protect ? n.batches[follower]==before : n.batches[follower]>before,
              "duplicate preserves newer window when enabled; default retires");
        CHECK(efs_raft_commit(n.r[leader])==committed,"duplicate does not advance commit");
        before=n.batches[follower];
        CHECK(efs_raft_tick(n.r[leader])==EFS_OK && n.batches[follower]>before,
              "lost newer-window ACK still retransmits at original heartbeat age");
        reply.match_index=last;
        CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK&&
              efs_raft_commit(n.r[leader])==last&&efs_raft_applied(n.r[leader])==last,
              "covering ACK retains replication and apply progress");
        CHECK(efs_raft_read_begin(n.r[leader])==EFS_OK,"fresh read after window");
        CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK&&!efs_raft_read_ready(n.r[leader]),
              "old-context ACK does not grant fresh read authority");
        reply.last_log_index=efs_raft_read_round(n.r[leader]);
        CHECK(efs_raft_recv(n.r[leader],&reply)==EFS_OK&&efs_raft_read_ready(n.r[leader]),
              "current context still grants fully applied quorum read");
        for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);}
    }
}

/* K29: the host outbox sends empty AppendEntries (heartbeats, commit
 * probes) from its priority lane ahead of entry batches queued in the
 * entry lane. A commit probe that names the end of a batch still queued
 * behind it as its prev_index reached the follower first; the follower
 * rejected it (prev-beyond-log), and the leader cleared the window,
 * rewound next_index and rebuilt the batch. Under sustained appends every
 * commit advance did this (K15 live gates, Oct 23). A probe must claim only
 * the follower's acknowledged prefix. */
/* Single-entry small arenas must preserve exact bytes at and above their
 * boundary, including a command larger than the usual catch-up window. */
static void test_single_entry_arena_boundaries(void)
{
    struct net n = {.n=3};
    struct efs_raft_store *st[3];
    struct app app[3] = {{0}};
    struct efs_raft_cfg cfg = {0};
    cfg.n=3; cfg.send=send_now; cfg.net=&n; cfg.apply=apply_cmd;
    cfg.heartbeat_ticks=1;
    for(int i=0;i<3;i++) {
        st[i]=efs_raft_mem_create(); cfg.id=i; cfg.store=st[i]; cfg.store_ctx=st[i];
        cfg.election_ticks=(uint32_t)(4+i*4); cfg.app=&app[i];
        n.r[i]=test_raft_new(&cfg); CHECK(n.r[i]!=NULL,"arena raft");
    }
    CHECK(elect(&n,20)==1,"arena election");
    int leader=leader_id(&n);
    const uint32_t sizes[]={1,4084,4085,4096,8192,EFS_RAFT_AE_BYTES+1};
    for(unsigned k=0;k<sizeof(sizes)/sizeof(sizes[0]);k++) {
        uint32_t size=sizes[k]; uint64_t idx=0;
        uint8_t *data=malloc(size), *got=malloc(size);
        CHECK(data && got,"arena allocation");
        for(uint32_t j=0;j<size;j++)data[j]=(uint8_t)(j*37u+k);
        CHECK(efs_raft_propose(n.r[leader],data,size,&idx)==EFS_OK,"arena propose");
        CHECK(elect(&n,4)==1,"arena settle");
        for(int i=0;i<3;i++) {
            uint64_t term=0; uint32_t len=size;
            CHECK(st[i]->get(st[i],idx,&term,got,&len)==EFS_OK && len==size &&
                  !memcmp(data,got,size),"arena exact replicated bytes");
            CHECK(efs_raft_commit(n.r[i])>=idx,"arena committed");
        }
        free(data);free(got);
    }
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);}
}

/* Mixed-size queued entries exercise reallocating an arena with existing
 * command pointers, then the ordinary byte-window and oversized-first paths. */
static void test_multi_entry_arena_growth(void)
{
    struct net n={.n=3};struct efs_raft_store *st[3];struct app app[3]={{0}};
    struct efs_raft_cfg cfg={0};cfg.n=3;cfg.send=send_now;cfg.net=&n;
    cfg.apply=apply_cmd;cfg.heartbeat_ticks=1;cfg.send_ready=pressure_send_ready;
    for(int i=0;i<3;i++) {
        st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=4+i*4;n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,20)==1,"multi arena election");int leader=leader_id(&n);
    const uint32_t sizes[]={1,4084,4085,4096,8192,131072,600000,EFS_RAFT_AE_BYTES+1};
    uint64_t indexes[sizeof(sizes)/sizeof(sizes[0])];
    n.flow_refuse_data=1;
    for(unsigned k=0;k<sizeof(sizes)/sizeof(sizes[0]);k++) {
        uint8_t *data=malloc(sizes[k]);CHECK(data!=NULL,"multi arena data");
        for(uint32_t j=0;j<sizes[k];j++)data[j]=(uint8_t)(k+j*37u);
        CHECK(efs_raft_propose(n.r[leader],data,sizes[k],&indexes[k])==EFS_OK,"multi arena queue");free(data);
    }
    n.flow_refuse_data=0;CHECK(efs_raft_flush(n.r[leader])==EFS_OK,"multi arena flush");
    CHECK(elect(&n,20)==1,"multi arena settle");
    for(unsigned k=0;k<sizeof(sizes)/sizeof(sizes[0]);k++) {
        uint8_t *got=malloc(sizes[k]);CHECK(got!=NULL,"multi arena read");
        for(int i=0;i<3;i++) {
            uint64_t term=0;uint32_t len=sizes[k];
            CHECK(st[i]->get(st[i],indexes[k],&term,got,&len)==EFS_OK&&len==sizes[k],"multi arena replicated length");
            for(uint32_t j=0;j<len;j++)if(got[j]!=(uint8_t)(k+j*37u)){CHECK(0,"multi arena replicated bytes");break;}
            CHECK(efs_raft_commit(n.r[i])>=indexes[k],"multi arena committed");
        }
        free(got);
    }
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);}
}

static void test_commit_probe_overtakes_batch(void)
{
    struct net n = {.n = 3};
    struct efs_raft_store *st[3];
    struct app app[3] = {{0}};
    struct efs_raft_cfg cfg = {0};
    struct efs_raft_log_progress before, after;
    struct efs_raft_peer_progress pb, pa;
    uint64_t idx = 0;
    uint8_t c = 'k';
    int i, leader, slow;

    cfg.n = 3; cfg.send = send_now; cfg.net = &n; cfg.apply = apply_cmd;
    cfg.heartbeat_ticks = 1;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create(); cfg.id = i; cfg.store = st[i];
        cfg.store_ctx = st[i]; cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
        CHECK(n.r[i] != NULL, "probe order raft");
    }
    CHECK(elect(&n, 20) == 1, "probe order election");
    leader = leader_id(&n);
    slow = (leader + 1) % 3;
    for (i = 0; i < 4; i++)
        CHECK(efs_raft_tick(n.r[leader]) == EFS_OK, "settle after election");
    CHECK(efs_raft_log_progress(n.r[slow], &before) == EFS_OK, "follower progress");
    CHECK(efs_raft_peer_progress(n.r[leader], slow, &pb) == EFS_OK, "leader progress");
    n.defer_on = 1; n.defer_to = slow;
    for (i = 0; i < 6; i++)
        CHECK(efs_raft_propose(n.r[leader], &c, 1, &idx) == EFS_OK, "propose");
    CHECK(efs_raft_commit(n.r[leader]) == idx, "the other follower commits every entry");
    CHECK(n.ndeferred >= 1, "entry batches wait behind the probes");
    CHECK(efs_raft_log_progress(n.r[slow], &after) == EFS_OK, "follower progress after");
    CHECK(efs_raft_peer_progress(n.r[leader], slow, &pa) == EFS_OK, "leader progress after");
    CHECK(after.rejects_sent == before.rejects_sent,
          "a probe overtaking its batch is not rejected prev-beyond-log");
    CHECK(pa.rejects == pb.rejects, "leader sees no rejection from the slow follower");
    CHECK(pa.next_index >= pb.next_index, "next_index is not rewound by a probe");
    n.defer_on = 0;
    for (i = 0; i < n.ndeferred; i++) {
        CHECK(efs_raft_recv(n.r[slow], n.deferred[i]) == EFS_OK, "late batch delivered");
        msg_free_deep(n.deferred[i]);
    }
    n.ndeferred = 0;
    for (i = 0; i < 4; i++)
        CHECK(efs_raft_tick(n.r[leader]) == EFS_OK, "tick after delivery");
    CHECK(efs_raft_applied(n.r[slow]) == idx, "slow follower applies every committed entry");
    CHECK(efs_raft_log_progress(n.r[slow], &after) == EFS_OK &&
          after.rejects_sent == before.rejects_sent, "no rejection after delivery either");
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}

/* K256: one batch is outstanding per follower. Only follower `fol` is reachable, so every commit needs it, and its
 * entry batches wait in n->deferred[] until the test delivers them; empty AppendEntries pass at once. */
struct ack_clock {
    struct net n;
    struct efs_raft_store *st[3];
    struct app app[3];
    int lid, fol;
};

static void ack_clock_start(struct ack_clock *a)
{
    struct efs_raft_cfg cfg = {0};
    int i;

    memset(a, 0, sizeof(*a));
    a->n.n = 3;
    cfg.n = 3; cfg.send = send_now; cfg.net = &a->n; cfg.apply = apply_cmd;
    cfg.heartbeat_ticks = 2;
    for (i = 0; i < 3; i++) {
        a->st[i] = efs_raft_mem_create(); cfg.id = i; cfg.store = a->st[i];
        cfg.store_ctx = a->st[i]; cfg.election_ticks = (uint32_t)(8 + i * 8);
        cfg.app = &a->app[i];
        a->n.r[i] = test_raft_new(&cfg);
        CHECK(a->n.r[i] != NULL, "ack clock raft");
    }
    CHECK(elect(&a->n, 40) == 1, "ack clock election");
    a->lid = leader_id(&a->n);
    a->fol = (a->lid + 1) % 3;
    for (i = 0; i < 4; i++)
        CHECK(efs_raft_tick(a->n.r[a->lid]) == EFS_OK, "settle after election");
    efs_raft_arm_durable(a->n.r[a->lid]);
    a->n.drop[(a->lid + 2) % 3] = 1;
    a->n.defer_on = 1;
    a->n.defer_to = a->fol;
}

/* The host's sequence for one proposal. */
static uint64_t ack_clock_command(struct ack_clock *a, uint8_t c)
{
    uint64_t idx = 0;
    struct efs_raft *r = a->n.r[a->lid];

    CHECK(efs_raft_propose_local(r, &c, 1, &idx) == EFS_OK, "propose_local");
    CHECK(efs_raft_submit(r, idx) == EFS_OK, "submit");
    CHECK(efs_raft_durable(r, idx) == EFS_OK, "durable");
    CHECK(efs_raft_flush(r) == EFS_OK, "flush");
    return idx;
}

static uint64_t ack_clock_propose(struct ack_clock *a)
{
    return ack_clock_command(a, 'a');
}

static void ack_clock_deliver(struct ack_clock *a, int k)
{
    CHECK(k < a->n.ndeferred, "a batch is waiting");
    if (k < a->n.ndeferred)
        CHECK(efs_raft_recv(a->n.r[a->fol], a->n.deferred[k]) == EFS_OK, "batch delivered");
}

static unsigned ack_clock_entries(const struct ack_clock *a)
{
    unsigned sum = 0;
    for (int i = 0; i < a->n.ndeferred; i++)
        sum += a->n.deferred[i]->nentries;
    return sum;
}

static void ack_clock_end(struct ack_clock *a)
{
    for (int i = 0; i < a->n.ndeferred; i++)
        msg_free_deep(a->n.deferred[i]);
    for (int i = 0; i < 3; i++) {
        efs_raft_free(a->n.r[i]);
        efs_raft_mem_free(a->st[i]);
    }
}

/* A is delayed until the replacement ABCD is one tick old. The only
 * reachable voter then proves A, but has not yet seen B, C or D. */
static void ack_clock_suffix(struct ack_clock *a, int restart, int lose)
{
    struct efs_raft_peer_progress p;
    struct efs_raft *r;
    uint64_t first;
    int f;

    ack_clock_start(a);
    r = a->n.r[a->lid];
    f = a->fol;
    first = ack_clock_command(a, 'A');
    for (int i = 1; i < 4; i++)
        CHECK(ack_clock_command(a, 'A' + i) == first + i, "consecutive proposals");
    for (int i = 0; i < 3; i++)
        CHECK(efs_raft_tick(r) == EFS_OK, "age replacement one tick");
    CHECK(a->n.ndeferred == 2 && a->n.deferred[0]->nentries == 1 &&
          a->n.deferred[1]->nentries == 4 && a->n.deferred[1]->prev_index == first - 1,
          "wire holds A and ABCD");
    ack_clock_deliver(a, 0);
    CHECK(efs_raft_peer_progress(r, f, &p) == EFS_OK && p.match_index == first &&
          p.next_index == first + 1 && efs_raft_commit(r) == first, "only A has quorum");
    if (ack_window_fixture_mode) {
        CHECK(p.inflight == first + 1 && p.inflight_end == first + 3 && a->n.ndeferred == 2,
              "late A retains outstanding BCD without a new send");
        CHECK(p.inflight_age == 1, "partial reply keeps original retry age");
    }
    if (restart) {
        uint64_t applied = efs_raft_applied(a->n.r[f]);
        struct efs_raft_cfg cfg = {0};
        efs_raft_free(a->n.r[f]);
        cfg.n = 3; cfg.id = f; cfg.send = send_now; cfg.net = &a->n;
        cfg.apply = apply_cmd; cfg.app = &a->app[f];
        cfg.store = a->st[f]; cfg.store_ctx = a->st[f];
        cfg.heartbeat_ticks = 2; cfg.election_ticks = (uint32_t)(8 + f * 8);
        a->n.r[f] = test_raft_new(&cfg);
        CHECK(a->n.r[f] && efs_raft_restore_applied(a->n.r[f], applied) == EFS_OK,
              "restart with the saved prefix and its application state");
    }
    if (lose) {
        int before = a->n.ndeferred;
        CHECK(efs_raft_tick(r) == EFS_OK, "original retry deadline");
        if (ack_window_fixture_mode)
            CHECK(a->n.ndeferred == before + 1 && a->n.deferred[before]->prev_index == first &&
                  a->n.deferred[before]->nentries == 3, "retry BCD at the original deadline");
        if (a->n.ndeferred == before)
            CHECK(efs_raft_tick(r) == EFS_OK, "allow original policy its extra tick");
        ack_clock_deliver(a, a->n.ndeferred - 1);
    } else {
        CHECK(ack_clock_command(a, 'E') == first + 4, "queue E behind suffix");
        ack_clock_deliver(a, 0);
        ack_clock_deliver(a, 1);
        if (ack_window_fixture_mode)
            CHECK(a->n.ndeferred == 3 && ack_clock_entries(a) == 6 &&
                  a->n.deferred[2]->prev_index == first + 3 && a->n.deferred[2]->nentries == 1,
                  "only E follows ABCD, all entries sent without replaying BCD");
        ack_clock_deliver(a, a->n.ndeferred - 1);
    }
    CHECK(efs_raft_commit(r) == first + (lose ? 3 : 4), "suffix reaches quorum");
    ack_clock_deliver(a, 1); /* a late duplicate cannot apply commands twice */
    for (int i = 0; i < 2; i++) {
        int id = i ? f : a->lid;
        CHECK(efs_raft_applied(a->n.r[id]) == first + (lose ? 3 : 4) &&
              a->app[id].n == (lose ? 4 : 5), "each command applied exactly once");
        CHECK(memcmp(a->app[id].first_commands, "ABCDE", lose ? 4 : 5) == 0,
              "commands applied in proposal order");
    }
    ack_clock_end(a);
}

static void test_ae_partial_reply_with_new_work(void)
{
    struct ack_clock a;
    ack_clock_suffix(&a, 0, 0);
}

static void test_ae_partial_reply_retry(void)
{
    struct ack_clock a;
    ack_clock_suffix(&a, 0, 1);
}

static void test_ae_partial_reply_restart(void)
{
    struct ack_clock a;
    ack_clock_suffix(&a, 1, 1);
}

/* A slow follower is sent each entry once, whatever the number proposed while it has not answered. Re-sending the
 * longer window per proposal sent N(N+1)/2 entries for N. */
static void test_ae_slow_follower_gets_each_entry_once(void)
{
    for (unsigned count = 8; count <= 32; count *= 4) {
        struct ack_clock a;
        uint64_t last = 0;

        ack_clock_start(&a);
        for (unsigned i = 0; i < count; i++)
            last = ack_clock_propose(&a);
        printf("slow follower: %u proposals, %d batches carrying %u entries before its first reply\n",
               count, a.n.ndeferred, ack_clock_entries(&a));
        CHECK(a.n.ndeferred == 1 && ack_clock_entries(&a) == 1,
              "nothing more is sent while the first batch is unanswered");
        ack_clock_deliver(&a, 0);
        CHECK(a.n.ndeferred == 2 && ack_clock_entries(&a) == count,
              "the reply sends the rest as one batch, each entry once");
        ack_clock_deliver(&a, 1);
        CHECK(efs_raft_commit(a.n.r[a.lid]) == last, "all committed without a tick");
        CHECK(efs_raft_applied(a.n.r[a.fol]) == last, "follower applied without a tick");
        ack_clock_end(&a);
    }
}

/* The slow follower beside a fast one: the entries are already committed when its reply arrives, so no commit push
 * follows and only the reply's own send can carry the rest. */
static void test_ae_second_acker_gets_the_rest_on_its_reply(void)
{
    struct ack_clock a;
    uint64_t last = 0;

    ack_clock_start(&a);
    a.n.drop[(a.lid + 2) % 3] = 0;
    for (int i = 0; i < 8; i++)
        last = ack_clock_propose(&a);
    CHECK(efs_raft_commit(a.n.r[a.lid]) == last, "committed by the fast follower");
    CHECK(a.n.ndeferred == 1, "one batch outstanding to the slow one");
    ack_clock_deliver(&a, 0);
    CHECK(a.n.ndeferred == 2 && ack_clock_entries(&a) == 8,
          "its reply sends the rest as one batch, each entry once");
    ack_clock_deliver(&a, 1);
    CHECK(efs_raft_applied(a.n.r[a.fol]) == last, "slow follower applied without a tick");
    ack_clock_end(&a);
}

/* An entry appended while a batch is out, and not yet submitted when the reply is processed, goes with the next
 * flush: it is never left for the heartbeat. */
static void test_ae_entry_behind_batch_needs_no_tick(void)
{
    struct ack_clock a;
    uint8_t c = 'b';
    uint64_t idx = 0;

    ack_clock_start(&a);
    (void)ack_clock_propose(&a);
    CHECK(efs_raft_propose_local(a.n.r[a.lid], &c, 1, &idx) == EFS_OK, "append behind the batch");
    ack_clock_deliver(&a, 0);
    CHECK(a.n.ndeferred == 1, "an unsubmitted entry is not sent");
    CHECK(efs_raft_submit(a.n.r[a.lid], idx) == EFS_OK, "submit");
    CHECK(efs_raft_durable(a.n.r[a.lid], idx) == EFS_OK, "durable");
    CHECK(efs_raft_flush(a.n.r[a.lid]) == EFS_OK, "flush");
    ack_clock_deliver(&a, 1);
    CHECK(efs_raft_applied(a.n.r[a.fol]) == idx, "applied without a tick");
    ack_clock_end(&a);
}

/* A lost reply: the batch is resent when it is one heartbeat interval old, with what was proposed since. */
static void test_ae_lost_reply_resent_at_heartbeat_age(void)
{
    struct ack_clock a;
    uint64_t last;

    ack_clock_start(&a);
    (void)ack_clock_propose(&a);
    a.n.hold_ae_replies = 1;
    ack_clock_deliver(&a, 0);
    a.n.hold_ae_replies = 0;
    last = ack_clock_propose(&a);
    CHECK(a.n.ndeferred == 1, "a new proposal does not resend");
    CHECK(efs_raft_tick(a.n.r[a.lid]) == EFS_OK && a.n.ndeferred == 1, "not resent before its age");
    CHECK(efs_raft_tick(a.n.r[a.lid]) == EFS_OK && a.n.ndeferred == 2, "resent at heartbeat age");
    ack_clock_deliver(&a, 1);
    CHECK(efs_raft_commit(a.n.r[a.lid]) == last, "committed after the resend");
    CHECK(efs_raft_applied(a.n.r[a.fol]) == last, "follower applied");
    ack_clock_end(&a);
}

/* K256 guards: what re-sends a batch whose reply never comes, whichever way it is lost. Each cell sends nothing new
 * (no proposal) after the batch, so only the leader's own reset or timer can resume sending. */

/* The reply is lost, the follower restarted, or the connection was replaced and the frame went with it: the leader
 * cannot tell these apart, and resends at the batch's age, never later than one heartbeat interval after the tick
 * that finds it that old. The batch is sent one tick after a heartbeat broadcast, the worst phase. */
static void test_ae_unanswered_batch_resent_within_one_interval(void)
{
    for (int phase = 0; phase < 2; phase++) { /* the batch is sent 0 or 1 tick after a heartbeat broadcast */
        struct ack_clock a;
        struct efs_raft *r;
        int ticks = 0;

        ack_clock_start(&a);
        r = a.n.r[a.lid];
        for (int i = 0; i < 4 + phase; i++)
            CHECK(efs_raft_tick(r) == EFS_OK, "tick");
        (void)ack_clock_propose(&a); /* the batch: never delivered */
        CHECK(a.n.ndeferred == 1, "one batch outstanding");
        while (a.n.ndeferred == 1 && ticks < 10) {
            CHECK(efs_raft_tick(r) == EFS_OK, "tick");
            ticks++;
        }
        printf("unanswered batch, phase %d: resent after %d ticks (heartbeat_ticks 2)\n", phase, ticks);
        CHECK(a.n.ndeferred == 2 && ticks <= 2, "resent within one heartbeat interval of being sent");
        ack_clock_end(&a);
    }
}

/* The connection is replaced with the batch outstanding: the frame is lost with the old connection, and the old
 * connection's late copy may still arrive after the resend. Sending resumes at heartbeat age with no new proposal,
 * and the duplicate does no harm. */
static void test_ae_connection_replaced_with_batch_out(void)
{
    struct ack_clock a;
    uint64_t last = 0;

    ack_clock_start(&a);
    for (int i = 0; i < 3; i++)
        last = ack_clock_propose(&a);
    CHECK(a.n.ndeferred == 1, "one batch outstanding");
    for (int i = 0; i < 2; i++)
        CHECK(efs_raft_tick(a.n.r[a.lid]) == EFS_OK, "tick");
    CHECK(a.n.ndeferred == 2, "resent on the new connection at heartbeat age");
    ack_clock_deliver(&a, 1);
    ack_clock_deliver(&a, 0); /* the old connection's copy, late */
    CHECK(efs_raft_commit(a.n.r[a.lid]) == last, "committed");
    CHECK(efs_raft_applied(a.n.r[a.fol]) == last, "follower applied once, in order");
    ack_clock_end(&a);
}

/* The follower restarts with the batch outstanding: its log is still in the store, the batch is gone. The resend
 * reaches the new instance and it applies. */
static void test_ae_follower_restart_with_batch_out(void)
{
    struct ack_clock a;
    struct efs_raft_cfg cfg = {0};
    uint64_t last = 0;

    ack_clock_start(&a);
    for (int i = 0; i < 3; i++)
        last = ack_clock_propose(&a);
    efs_raft_free(a.n.r[a.fol]);
    cfg.n = 3; cfg.send = send_now; cfg.net = &a.n; cfg.apply = apply_cmd; cfg.heartbeat_ticks = 2;
    cfg.id = a.fol; cfg.store = a.st[a.fol]; cfg.store_ctx = a.st[a.fol];
    cfg.election_ticks = (uint32_t)(8 + a.fol * 8); cfg.app = &a.app[a.fol];
    memset(&a.app[a.fol], 0, sizeof(a.app[a.fol]));
    a.n.r[a.fol] = test_raft_new(&cfg);
    CHECK(a.n.r[a.fol] != NULL, "follower restarted");
    CHECK(a.n.ndeferred == 1, "the batch sent before the restart is the only one out");
    for (int i = 0; i < 2; i++)
        CHECK(efs_raft_tick(a.n.r[a.lid]) == EFS_OK, "tick");
    CHECK(a.n.ndeferred == 2, "resent at heartbeat age");
    ack_clock_deliver(&a, 1);
    CHECK(efs_raft_commit(a.n.r[a.lid]) == last, "committed after the restart");
    ack_clock_end(&a);
}

/* The follower rejects the batch (its log does not hold the entry before it): the reply moves next_index back and the
 * resend goes out in the same call, with no tick and no new proposal. The batch's prev_index is bumped to force the
 * rejection; the rejected position equals the outstanding one, so only clearing the mark lets the resend through. */
static void test_ae_rejected_batch_resent_at_once(void)
{
    struct ack_clock a;

    ack_clock_start(&a);
    (void)ack_clock_propose(&a);
    CHECK(a.n.ndeferred == 1, "one batch outstanding");
    a.n.deferred[0]->prev_index += 5;
    ack_clock_deliver(&a, 0);
    CHECK(a.n.ndeferred == 2 && a.n.deferred[1]->nentries >= 1, "the rejection is answered by a resend at once");
    ack_clock_deliver(&a, 1);
    CHECK(efs_raft_applied(a.n.r[a.fol]) >= efs_raft_commit(a.n.r[a.lid]), "follower caught up");
    ack_clock_end(&a);
}

/* A term change while a batch is out: the leader steps down and is elected again. The new term's first send does not
 * wait for the old term's mark. */
static void test_ae_term_change_with_batch_out(void)
{
    struct ack_clock a;
    uint64_t term;

    ack_clock_start(&a);
    (void)ack_clock_propose(&a);
    CHECK(a.n.ndeferred == 1, "one batch outstanding");
    term = efs_raft_term(a.n.r[a.lid]);
    CHECK(efs_raft_step_down(a.n.r[a.lid]) == EFS_OK, "step down");
    for (int t = 0; t < 60 && efs_raft_term(a.n.r[a.lid]) == term; t++)
        for (int i = 0; i < 3; i++)
            (void)efs_raft_tick(a.n.r[i]);
    CHECK(efs_raft_term(a.n.r[a.lid]) > term || leader_id(&a.n) >= 0, "a new term began");
    a.lid = leader_id(&a.n);
    CHECK(a.lid >= 0, "a leader again");
    if (a.lid >= 0) {
        int before = a.n.ndeferred;
        (void)ack_clock_propose(&a);
        printf("term change: leader %d, %d batches before, %d after the first proposal\n", a.lid, before, a.n.ndeferred);
        CHECK(a.n.ndeferred > before || a.lid != a.fol, "the new term sends without waiting for the old batch");
    }
    ack_clock_end(&a);
}

static void test_ae_full_window_not_resent_per_propose(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid, fol, before;
    uint64_t idx = 0;
    static uint8_t big[300u * 1024u];

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    cfg.heartbeat_ticks = 1;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
        CHECK(n.r[i] != NULL, "raft");
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(lid >= 0, "leader");
    fol = (lid + 1) % 3;
    efs_raft_arm_durable(n.r[lid]);
    memset(big, 'b', sizeof(big));
    n.drop[fol] = 1;
    /* Fill one window (3 × 300 KiB < 1 MiB, the 4th does not fit), then
     * keep proposing: each propose_local + submit + durable + flush is
     * the pump's sequence. */
    before = n.batches[fol];
    for (i = 0; i < 12; i++) {
        CHECK(efs_raft_propose_local(n.r[lid], big, sizeof(big), &idx) == EFS_OK,
              "propose_local");
        CHECK(efs_raft_submit(n.r[lid], idx) == EFS_OK, "submit");
        CHECK(efs_raft_durable(n.r[lid], idx) == EFS_OK, "durable");
        CHECK(efs_raft_flush(n.r[lid]) == EFS_OK, "flush");
    }
    /* The first batch is unanswered: proposes 2..12 add no send. */
    CHECK(n.batches[fol] - before == 1,
          "full window is not re-sent on every propose");
    n.drop[fol] = 0;
    for (i = 0; i < 6; i++)
        CHECK(efs_raft_tick(n.r[lid]) == EFS_OK, "tick");
    CHECK(efs_raft_applied(n.r[fol]) >= idx, "fol caught up after undrop");
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}


/* Durable follower request batching: callbacks must never see pending bytes. */
static struct {
    struct efs_raft_store original;
    unsigned depth, barriers, replies, applies, first_ack_applies;
    int fail_end, fail_append, fail_hard, fail_truncate, fail_apply;
    uint64_t durable, read_context;
} recv_test;
static int recv_test_truncate(void *ctx,uint64_t index)
{
    if(recv_test.fail_truncate)return EFS_ERR_IO;
    return recv_test.original.truncate_from(ctx,index);
}
static int recv_test_hard(void *ctx,uint64_t term,int32_t voted)
{
    if(recv_test.fail_hard)return EFS_ERR_IO;
    return recv_test.original.save_hard(ctx,term,voted);
}
static int recv_test_begin(void *ctx)
{
    (void)ctx;recv_test.depth++;return EFS_OK;
}
static int recv_test_end(void *ctx)
{
    uint64_t term;
    CHECK(recv_test.depth > 0, "balanced receive batch");
    if (--recv_test.depth) return EFS_OK;
    recv_test.barriers++;
    if (recv_test.fail_end) return EFS_ERR_IO;
    return recv_test.original.last(ctx, &recv_test.durable, &term);
}
static int recv_test_append(void *ctx,uint64_t index,uint64_t term,
                            const uint8_t *cmd,uint32_t len)
{
    if(recv_test.fail_append)return EFS_ERR_IO;
    int rc=recv_test.original.append(ctx,index,term,cmd,len);
    if(rc==EFS_OK && !recv_test.depth){recv_test.durable=index;recv_test.barriers++;}
    return rc;
}
static int recv_test_send(void *ctx,const struct efs_raft_msg *m)
{
    (void)ctx;
    CHECK(!recv_test.depth,"no ACK before persistence");
    CHECK(!m->success || m->match_index<=recv_test.durable,"ACK covers durable bytes only");
    if (!recv_test.replies) recv_test.first_ack_applies=recv_test.applies;
    recv_test.replies++;
    recv_test.read_context=m->last_log_index;
    return EFS_OK;
}
static int recv_test_apply(void *ctx,uint64_t index,uint64_t term,
                           const uint8_t *cmd,uint32_t len)
{
    (void)ctx;(void)term;(void)cmd;(void)len;
    CHECK(!recv_test.depth && index<=recv_test.durable,"apply after durable boundary");
    if(recv_test.fail_apply) {
        int phase=recv_test.fail_apply--;
        return phase==2?EFS_ERR_IO:EFS_ERR_NOMEM;
    }
    recv_test.applies++;
    return EFS_OK;
}
/* K545: after an EIO the retry waits an election timeout; heartbeats in between must not apply. */
static void apply_retry_wait(struct efs_raft *r, struct efs_raft_msg *m)
{
    for(int t=0;t<9;t++) {
        (void)efs_raft_tick(r);
        CHECK(efs_raft_recv(r,m)==EFS_OK && !efs_raft_applied(r) && !recv_test.applies,"no retry inside the timeout");
    }
    (void)efs_raft_tick(r);
}
static void test_follower_apply_retry(void)
{
    for(unsigned batch=0;batch<2;batch++) {
        memset(&recv_test,0,sizeof(recv_test));
        struct efs_raft_store *store=efs_raft_mem_create();struct efs_raft_store ops=*store;
        recv_test.original=ops;ops.append=recv_test_append;
        ops.batch_begin=recv_test_begin;ops.batch_end=recv_test_end;
        struct efs_raft_cfg cfg={0};cfg.id=1;cfg.n=3;cfg.election_ticks=10;cfg.heartbeat_ticks=1;
        cfg.store=&ops;cfg.store_ctx=store;cfg.send=recv_test_send;cfg.apply=recv_test_apply;
        struct efs_raft *r=test_raft_new(&cfg);CHECK(r!=NULL,"apply retry follower");
        struct efs_raft_msg m={0};m.type=EFS_RAFT_MSG_AE_REQ;m.from=0;m.to=1;m.term=2;
        CHECK(efs_raft_recv(r,&m)==EFS_OK,"retry follower leader");
        m.nentries=1;m.entries[0].term=2;m.entries[0].cmd=(const uint8_t*)"c";m.entries[0].clen=1;m.leader_commit=1;
        recv_test.fail_apply=2;
        int rc=batch?efs_raft_recv_batch(r,&m,1):efs_raft_recv(r,&m);
        CHECK(rc==(batch?EFS_ERR_IO:EFS_OK) && !efs_raft_applied(r) && !recv_test.applies,"IO cannot advance apply or lose durable ACK");
        m.prev_index=1;m.prev_term=2;m.nentries=0;
        apply_retry_wait(r,&m);
        CHECK(efs_raft_recv(r,&m)==EFS_OK && !efs_raft_applied(r) && !recv_test.applies,"unchanged commit retries NOMEM without advancing");
        apply_retry_wait(r,&m);
        CHECK(efs_raft_recv(r,&m)==EFS_OK && efs_raft_applied(r)==1 && recv_test.applies==1,"unchanged heartbeat completes stalled durable entry");
        CHECK(efs_raft_recv(r,&m)==EFS_OK && recv_test.applies==1,"successful apply never repeated");
        efs_raft_free(r);efs_raft_mem_free(store);
    }
}
static void test_recv_batch(void)
{
    for(unsigned failure=0;failure<7;failure++) {
        memset(&recv_test,0,sizeof(recv_test));
        struct efs_raft_store *store=efs_raft_mem_create();
        struct efs_raft_store ops=*store;
        recv_test.original=ops;
        ops.append=recv_test_append;ops.batch_begin=recv_test_begin;ops.batch_end=recv_test_end;
        ops.save_hard=recv_test_hard;ops.truncate_from=recv_test_truncate;
        struct efs_raft_cfg cfg={0};
        cfg.id=1;cfg.n=3;cfg.election_ticks=10;cfg.heartbeat_ticks=1;
        cfg.store=&ops;cfg.store_ctx=store;cfg.send=recv_test_send;cfg.apply=recv_test_apply;
        struct efs_raft *r=test_raft_new(&cfg);
        CHECK(r!=NULL,"receive fixture");
        struct efs_raft_msg msgs[3];memset(msgs,0,sizeof(msgs));
        msgs[0].type=EFS_RAFT_MSG_AE_REQ;msgs[0].from=0;msgs[0].to=1;msgs[0].term=2;
        CHECK(efs_raft_recv(r,&msgs[0])==EFS_OK,"establish stable leader");
        recv_test.replies=recv_test.barriers=0;
        for(unsigned i=0;i<3;i++) {
            if(i) msgs[i]=msgs[0]; /* no self-copy: gcc emits an overlapping memcpy */
            msgs[i].prev_index=i;msgs[i].prev_term=i?2:0;
            msgs[i].nentries=1;msgs[i].entries[0].term=2;
            msgs[i].entries[0].cmd=(const uint8_t*)"a";msgs[i].entries[0].clen=1;
            msgs[i].leader_commit=i+1;msgs[i].last_log_index=10+i;
        }
        recv_test.fail_end=failure==1;recv_test.fail_append=failure==2;
        recv_test.fail_hard=failure==3 || failure==4;
        recv_test.fail_truncate=failure>=5;
        if(failure>=5){
            CHECK(recv_test.original.append(store,1,1,(const uint8_t*)"old",3)==EFS_OK,"conflicting tail seed");
            recv_test.durable=1;
        }
        if(failure==5){msgs[0].prev_index=1;msgs[0].prev_term=9;msgs[0].nentries=0;msgs[0].leader_commit=0;}
        if(failure==3)msgs[0].term=3; /* higher-term persistence fails */
        if(failure==4){msgs[0].type=EFS_RAFT_MSG_VOTE_REQ;msgs[0].from=2;}

        int rc=efs_raft_recv_batch(r,msgs,3);
        if(failure) {
            CHECK(rc==EFS_ERR_IO && !recv_test.replies && !recv_test.applies,
                  "failed batch neither ACKs nor applies");
            recv_test.fail_end=recv_test.fail_append=recv_test.fail_hard=recv_test.fail_truncate=0;
            CHECK(efs_raft_recv(r,&msgs[0])==EFS_ERR_IO && efs_raft_tick(r)==EFS_ERR_IO,
                  "failed persistence fences later heartbeats and elections");
        } else {
            CHECK(rc==EFS_OK && recv_test.barriers==1 && recv_test.replies==3 && recv_test.applies==3,
                  "three requests share one durable boundary");
            CHECK(recv_test.first_ack_applies==0,
                  "durable ACK is not held behind the cohort state-machine apply");
            CHECK(recv_test.read_context==12,"read context preserved");
            unsigned barriers=recv_test.barriers;
            /* Duplicate, then a new append, then a higher-term heartbeat:
             * neither duplicate rewrites nor a term update enters the batch. */
            msgs[0]=msgs[2];
            msgs[1]=msgs[2];msgs[1].prev_index=3;msgs[1].prev_term=2;msgs[1].leader_commit=4;
            msgs[2]=msgs[1];msgs[2].prev_index=4;msgs[2].nentries=0;msgs[2].term=3;
            CHECK(efs_raft_recv_batch(r,msgs,3)==EFS_OK,"flush before duplicate/term boundary");
            CHECK(recv_test.barriers==barriers+2 && recv_test.applies==4 && recv_test.replies==6,
                  "append and higher-term hard state have separate durable boundaries; ACK/apply order retained");
            /* Two 600-KiB requests must not share a >1-MiB hold. */
            uint8_t *big=calloc(1,600*1024);
            CHECK(big!=NULL,"byte-bound fixture");
            if(big) {
                barriers=recv_test.barriers;
                for(unsigned j=0;j<2;j++) {
                    msgs[j]=msgs[2];msgs[j].nentries=1;msgs[j].prev_index=4+j;
                    msgs[j].prev_term=j?3:2;msgs[j].leader_commit=5+j;
                    msgs[j].entries[0].term=3;msgs[j].entries[0].cmd=big;
                    msgs[j].entries[0].clen=600*1024;
                }
                CHECK(efs_raft_recv_batch(r,msgs,2)==EFS_OK && recv_test.barriers==barriers+2,
                      "byte cap forces separate persistence boundaries");
                free(big);
            }
            CHECK(efs_raft_recv_batch(r,msgs,EFS_RAFT_RECV_MAX+1)==EFS_ERR_INVAL,
                  "request bound enforced");
        }
        CHECK(recv_test.depth==0,"all batch holds released");
        efs_raft_free(r);efs_raft_mem_free(store);
    }
}

/* Actual core: data/no-op/data share a barrier only when the middle request
 * proves no log change and carries no fresh read. Failure sends no ACK. */
static void test_recv_batch_noop(void)
{
    for (unsigned kind=0; kind<4; kind++)
    for (unsigned fail=0; fail<2; fail++) {
        memset(&recv_test,0,sizeof(recv_test));
        struct efs_raft_store *store=efs_raft_mem_create();
        struct efs_raft_store ops=*store;recv_test.original=ops;
        ops.append=recv_test_append;ops.batch_begin=recv_test_begin;
        ops.batch_end=recv_test_end;
        struct efs_raft_cfg cfg={0};cfg.id=1;cfg.n=3;cfg.group=2;
        cfg.election_ticks=10;cfg.heartbeat_ticks=1;cfg.store=&ops;
        cfg.store_ctx=store;cfg.send=recv_test_send;cfg.apply=recv_test_apply;
        struct efs_raft *r=test_raft_new(&cfg);CHECK(r!=NULL,"noop fixture");
        struct efs_raft_msg m[3];memset(m,0,sizeof(m));
        m[0].type=EFS_RAFT_MSG_AE_REQ;m[0].from=0;m[0].to=1;
        m[0].group=2;m[0].term=2;
        CHECK(efs_raft_recv(r,&m[0])==EFS_OK,"noop establish leader");
        recv_test.replies=recv_test.barriers=0;
        m[0].nentries=1;m[0].entries[0].term=2;
        m[0].entries[0].cmd=(const uint8_t*)"a";m[0].entries[0].clen=1;
        m[0].leader_commit=1;
        m[1]=m[0];m[1].nentries=0;m[1].vote_granted=1;
        if(kind==1)m[1]=m[0]; /* duplicate of pending data */
        if(kind==2)m[1].last_log_index=9; /* fresh read flushes */
        if(kind==3){m[1].prev_index=1;m[1].prev_term=99;} /* conflict */
        m[2]=m[0];m[2].prev_index=1;m[2].prev_term=2;m[2].leader_commit=2;
        recv_test.fail_end=(int)fail;
        int rc=efs_raft_recv_batch(r,m,3);
        if(fail) {
            CHECK(rc==EFS_ERR_IO && !recv_test.replies && !recv_test.applies,
                  "no-op cohort sync failure never ACKs or applies");
            recv_test.fail_end=0;
            CHECK(efs_raft_tick(r)==EFS_ERR_IO,"noop persistence failure fences election");
        } else if(kind==3) {
            CHECK(rc==EFS_ERR_PROTO,"conflict with committed prefix is not hidden in noop cohort");
        } else {
            CHECK(rc==EFS_OK && recv_test.replies==3 && recv_test.applies==2,
                  "noop replies and committed data preserved");
            CHECK(recv_test.barriers==(kind<2 ? 1u : 2u),
                  "only proven ordinary no-ops remove a durable boundary");
            CHECK(recv_test.first_ack_applies==0,"noop cohort ACK remains ahead of apply");
            /* Recovery: a restart from the same store keeps every ACKed
             * entry and the term the cohort persisted under. */
            efs_raft_free(r);
            r=test_raft_new(&cfg);CHECK(r!=NULL,"noop restart");
            uint64_t last=0,term=0;
            CHECK(store->last(store,&last,&term)==EFS_OK && last==2 && term==2 &&
                  efs_raft_term(r)==2,"noop cohort ACKed log and term survive restart");
        }
        CHECK(!recv_test.depth,"noop hold released on every path");
        efs_raft_free(r);efs_raft_mem_free(store);
    }
}

/* Ordinary data + matching old prefix/new suffix must retain one barrier.
 * Exercise starting and extending holds, fresh reads, conflicts and EIO. */
static void test_recv_batch_overlap(void)
{
    for (unsigned kind=0;kind<10;kind++) {
        if(kind==6)continue; /* former admission-refusal case */
        memset(&recv_test,0,sizeof(recv_test));
        struct efs_raft_store *store=efs_raft_mem_create();
        struct efs_raft_store ops=*store;recv_test.original=ops;
        ops.append=recv_test_append;ops.batch_begin=recv_test_begin;ops.batch_end=recv_test_end;
        struct efs_raft_cfg cfg={0};cfg.id=1;cfg.n=3;cfg.group=2;cfg.election_ticks=10;cfg.heartbeat_ticks=1;
        cfg.store=&ops;cfg.store_ctx=store;cfg.send=recv_test_send;cfg.apply=recv_test_apply;
        struct efs_raft *r=test_raft_new(&cfg);CHECK(r!=NULL,"overlap fixture");
        struct efs_raft_msg m[3];memset(m,0,sizeof(m));
        m[0].type=EFS_RAFT_MSG_AE_REQ;m[0].from=0;m[0].to=1;m[0].group=2;m[0].term=2;m[0].boot_id=2;
        CHECK(efs_raft_recv(r,m)==EFS_OK,"overlap leader established");recv_test.replies=recv_test.barriers=0;
        m[0].nentries=1;m[0].entries[0]=(struct efs_raft_entry){2,1,(const uint8_t*)"a"};m[0].leader_commit=1;
        m[1]=m[0];m[1].nentries=2;m[1].entries[1]=(struct efs_raft_entry){2,1,(const uint8_t*)"b"};m[1].leader_commit=2;
        m[2]=m[0];m[2].prev_index=2;m[2].prev_term=2;m[2].leader_commit=3;
        if(kind==1)m[1].last_log_index=77;
        if(kind==2)m[1].entries[0].term=1; /* committed-prefix conflict */
        if(kind==3)recv_test.fail_end=1;
        if(kind==4){ /* overlapping request starts a hold from a durable seed */
            CHECK(recv_test.original.append(store,1,2,(const uint8_t*)"a",1)==EFS_OK,"overlap seed");
            recv_test.durable=1;
        }
        if(kind==5){m[1].term=3;m[1].entries[1].term=3;} /* changed term cannot join */
        if(kind==7)m[1].boot_id=1; /* delayed frame from a retired incarnation */
        if(kind==8){m[0].leader_commit=0;m[1].entries[0].term=1;} /* uncommitted conflict must flush/truncate */
        uint8_t *big=NULL;
        if(kind==9){
            big=calloc(1,600*1024);CHECK(big!=NULL,"overlap byte fixture");
            m[0].entries[0].cmd=big;m[0].entries[0].clen=600*1024;
            m[1].entries[0]=m[0].entries[0];m[1].entries[1].cmd=big;m[1].entries[1].clen=300*1024;
            m[2].entries[0].cmd=big;m[2].entries[0].clen=300*1024;
        }
        int rc=efs_raft_recv_batch(r,kind==4?m+1:m,kind==4?2:3);
        if(kind==2)CHECK(rc==EFS_ERR_PROTO,"overlap never hides committed conflict");
        else if(kind==3){CHECK(rc==EFS_ERR_IO && !recv_test.replies && !recv_test.applies,"overlap failed sync sends no ACK/apply");CHECK(efs_raft_tick(r)==EFS_ERR_IO,"overlap sync failure fenced");}
        else if(kind==5)CHECK(rc==EFS_OK,"changed term uses normal conflict path");
        else if(kind==7){uint64_t last,term;CHECK(rc==EFS_OK && ops.last(store,&last,&term)==EFS_OK && last==1 && recv_test.applies==1,"retired boot frame cannot enter cohort or advance log");}
        else if(kind==8)CHECK(rc==EFS_OK && recv_test.barriers==3 && recv_test.applies==3,"uncommitted conflict keeps separate persistence/truncation boundaries");
        else {
            CHECK(rc==EFS_OK && recv_test.applies==3,"overlap applies exact committed suffix");
            CHECK(recv_test.barriers==((kind==1||kind==9)?2u:1u),"only verified non-read overlap joins durable boundaries");
            /* Recovery: the suffix-only hold persisted the whole ACKed log. */
            efs_raft_free(r);
            r=test_raft_new(&cfg);CHECK(r!=NULL,"overlap restart");
            uint64_t last=0,term=0;
            CHECK(store->last(store,&last,&term)==EFS_OK && last==3 && term==2 &&
                  efs_raft_term(r)==2,"overlap cohort ACKed log and term survive restart");
        }
        CHECK(!recv_test.depth,"overlap releases every hold");
        efs_raft_free(r);efs_raft_mem_free(store);
        free(big);
    }
}

/* A leader pump runs every 200 ms while followers run every 5 ms.
 * Dropping elapsed tick quanta used to stretch its heartbeat beyond their
 * unchanged 500+ ms election windows. Real core/transport, no time sleeps. */
static void test_wall_heartbeat_coarse_pump(void)
{
    for (int wall_heartbeat = 0; wall_heartbeat < 2; wall_heartbeat++) {
        struct net n = {0}; struct app app[3] = {{0}};
        struct efs_raft_store *st[3]; struct efs_raft_cfg cfg = {0};
        n.n=3;cfg.n=3;cfg.voters=7;cfg.send=send_now;cfg.net=&n;
        cfg.apply=apply_cmd;cfg.boot_id=1;cfg.heartbeat_ticks=10;
        for(int i=0;i<3;i++) {
            st[i]=efs_raft_mem_create();cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
            cfg.app=&app[i];cfg.election_ticks=100+(uint32_t)i*20;
            n.r[i]=test_raft_new(&cfg);CHECK(n.r[i]!=NULL,"coarse pump core");
        }
        CHECK(elect(&n,1000)==1,"coarse pump election");
        int leader=leader_id(&n);CHECK(leader>=0,"coarse pump leader");
        if(leader<0){free_n(&n,st,3);continue;}
        uint64_t term=efs_raft_term(n.r[leader]);int changed=0;
        for(unsigned clock=1;clock<=2000;clock++) {
            if(clock%40==0) {
                (void)efs_raft_tick(n.r[leader]);
                if(wall_heartbeat)(void)efs_raft_heartbeat(n.r[leader]);
            }
            for(int i=0;i<3;i++)if(i!=leader)(void)efs_raft_tick(n.r[i]);
            if(leader_id(&n)!=leader || efs_raft_term(n.r[leader])!=term)changed=1;
        }
        if(!wall_heartbeat)CHECK(changed,"old one-tick slow pump loses leadership (negative control)");
        else {
            CHECK(!changed,"wall-clock heartbeats keep healthy coarse leader stable");
            /* With no leader heartbeat, ordinary follower timers still elect
             * a replacement; the fix never raises an election duration. */
            for(unsigned clock=0;clock<1000;clock++)
                for(int i=0;i<3;i++)if(i!=leader)(void)efs_raft_tick(n.r[i]);
            int next=leader_id(&n);CHECK(next>=0&&next!=leader,"real pause still fails over");
            if(next>=0) {
                uint8_t cmd=29;uint64_t ix=0,commit=efs_raft_commit(n.r[next]);
                n.hold_ae_replies=1;
                CHECK(!efs_raft_propose(n.r[next],&cmd,1,&ix),"outstanding data");
                int batches[3];memcpy(batches,n.batches,sizeof(batches));
                for(unsigned repeat=0;repeat<10;repeat++)
                    CHECK(!efs_raft_heartbeat(n.r[next]),"empty heartbeat send");
                CHECK(!memcmp(batches,n.batches,sizeof(batches)),"heartbeats never duplicate data window");
                CHECK(efs_raft_commit(n.r[next])==commit,"unanswered probes earn no commit");
                /* Extra wall probes cannot reset the logical timer and
                 * postpone an unanswered data batch's normal retry. */
                for(unsigned tick=0;tick<10;tick++) {
                    (void)efs_raft_heartbeat(n.r[next]);
                    (void)efs_raft_tick(n.r[next]);
                }
                int retried=0;
                for(int i=0;i<3;i++)if(n.batches[i]>batches[i])retried=1;
                CHECK(retried,"wall probes preserve ordinary data retry aging");
                for(int i=0;i<3;i++)if(i!=next)
                    CHECK(efs_raft_heartbeat(n.r[i])==EFS_ERR_NOT_PRIMARY,"follower cannot send heartbeat");
            }
        }
        free_n(&n,st,3);
    }
}

/* Case filter: with no argument every case runs; otherwise a case runs when
 * some argument is a substring of its name.  --list prints the case names and
 * exits 0; an argument that matches no case exits 2, so a misspelling is not
 * a silent pass. */
static int g_argc, g_list;
static char **g_argv;
static char *g_used;

static void run_init(int argc, char **argv)
{
    g_argc = argc;
    g_argv = argv;
    g_list = argc == 2 && !strcmp(argv[1], "--list");
    g_used = calloc((size_t)argc, 1);
    if (!g_used)
        abort();
}

static int run_case(const char *name)
{
    int hit = g_argc == 1;

    if (g_list) {
        puts(name);
        return 0;
    }
    for (int i = 1; i < g_argc; i++)
        if (strstr(name, g_argv[i]))
            hit = g_used[i] = 1;
    return hit;
}
#define RUN(fn) do { if (run_case(#fn)) fn(); } while (0)

static int run_unmatched(void)
{
    int bad = 0;

    for (int i = 1; i < g_argc && !g_list; i++)
        if (!g_used[i]) {
            fprintf(stderr, "%s: no case matches '%s' (see --list)\n", g_argv[0], g_argv[i]);
            bad = 1;
        }
    return bad;
}


/* The Raft mechanism behind the K389 route 3 hold (raft_host.c host_propose_impl): an entry appended with
 * efs_raft_propose_local is not sent and does not commit until efs_raft_submit covers it; heartbeats then commit it. */
#if EFS_FAULTS
/* K389 release units (EFS_FAULTS): a held entry at ia is proposed in term T, the leader is cut off and a
 * higher term elects another node, then the old leader sees it and steps down. */
static void k389_three(struct net *n, struct efs_raft_store *st[3], struct app app[3])
{
    struct efs_raft_cfg cfg;
    int i;

    memset(app, 0, sizeof(struct app) * 3);
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n->r[i] = test_raft_new(&cfg);
    }
}

static void k389_free(struct net *n, struct efs_raft_store *st[3])
{
    int i;
    for (i = 0; i < 3; i++) {
        efs_raft_free(n->r[i]);
        efs_raft_mem_free(st[i]);
    }
}

/* Holds index ia on the leader, then cuts it off and elects another node. Returns the old leader's id. */
static int k389_step_down(struct net *n, uint64_t *ia, uint64_t *term)
{
    uint8_t c0 = 'J', c = 'K';
    uint64_t i0 = 0;
    int lid, nid;

    CHECK(elect(n, 20) == 1, "elect");
    lid = leader_id(n);
    CHECK(efs_raft_propose(n->r[lid], &c0, 1, &i0) == EFS_OK && i0 > 0, "committed append before the hold");
    elect(n, 8);
    CHECK(efs_raft_propose_local(n->r[lid], &c, 1, ia) == EFS_OK && *ia >= 2, "held append at index 2 or more");
    *term = efs_raft_term(n->r[lid]);
    CHECK(efs_raft_fault_cap(n->r[lid], *ia) == EFS_OK, "hold caps the ceiling");
    n->drop[lid] = 1;
    n->isolate[lid] = 1;
    CHECK(elect(n, 30) == 1, "the other two elect a leader while the old one is cut off");
    nid = leader_id(n);
    CHECK(nid != -1 && nid != lid, "the new leader is not the cut-off node");
    n->drop[lid] = 0;
    n->isolate[lid] = 0;
    elect(n, 4);
    CHECK(efs_raft_role(n->r[lid]) != EFS_RAFT_LEADER, "old leader steps down on the higher term");
    /* The new leader's entries replace the held one on the old node (its log now matches the third node's). */
    elect(n, 8);
    return lid;
}

/* (a) release after a step-down: refused at a follower, the cap is lifted, so after a re-election a fresh entry commits. */
static void test_k389_release_after_step_down(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    uint64_t ia = 0, term = 0, iz = 0;
    int lid, nid;
    uint8_t cz = 'Z';

    k389_three(&n, st, app);
    lid = k389_step_down(&n, &ia, &term);
    CHECK(efs_raft_fault_release(n.r[lid], ia, term) == EFS_ERR_NOT_PRIMARY, "release at a follower is refused");
    nid = leader_id(&n);
    n.drop[nid] = 1;
    n.isolate[nid] = 1;
    CHECK(elect(&n, 30) == 1 && leader_id(&n) == lid, "old node is re-elected in a later term");
    n.drop[nid] = 0;
    n.isolate[nid] = 0;
    CHECK(efs_raft_propose(n.r[lid], &cz, 1, &iz) == EFS_OK && iz > ia, "fresh append after re-election");
    elect(&n, 8);
    CHECK(efs_raft_commit(n.r[lid]) >= iz, "fresh append commits: the cap was lifted at release, not left to clamp sends");
    k389_free(&n, st);
}

/* (b) a term change during the hold: a node re-elected in a later term is refused, and the cap is lifted. */
static void test_k389_term_change_refused(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    uint64_t ia = 0, term = 0, iz = 0;
    int lid, nid;
    uint8_t cz = 'Z';

    k389_three(&n, st, app);
    lid = k389_step_down(&n, &ia, &term);
    nid = leader_id(&n);
    n.drop[nid] = 1;
    n.isolate[nid] = 1;
    CHECK(elect(&n, 30) == 1 && leader_id(&n) == lid, "old node is leader again in a later term");
    n.drop[nid] = 0;
    n.isolate[nid] = 0;
    CHECK(efs_raft_term(n.r[lid]) != term, "the re-election moved the term");
    CHECK(efs_raft_role(n.r[lid]) == EFS_RAFT_LEADER, "still leader when the hold releases");
    CHECK(efs_raft_fault_release(n.r[lid], ia, term) == EFS_ERR_NOT_PRIMARY, "release with the held term is refused after a term change");
    CHECK(efs_raft_propose(n.r[lid], &cz, 1, &iz) == EFS_OK && iz > ia, "fresh append after the refused release");
    elect(&n, 8);
    CHECK(efs_raft_commit(n.r[lid]) >= iz, "fresh append commits: the refused release lifted the cap");
    k389_free(&n, st);
}

/* K389 clamp (EFS_FAULTS): with the cap left on, a fresh append on the leader is clamped below the held index and does
 * not commit; lifting the cap sends it (the pending index is raised at the lift). A no-op lift leaves it clamped. */
static void test_k389_cap_clamps_until_lifted(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    uint64_t ia = 0, iz = 0;
    int lid;
    uint8_t ch = 'H', cz = 'Z';
    char msg[160];

    k389_three(&n, st, app);
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(efs_raft_propose_local(n.r[lid], &ch, 1, &ia) == EFS_OK && ia >= 2, "held append at index 2 or more");
    CHECK(efs_raft_fault_cap(n.r[lid], ia) == EFS_OK, "hold caps the ceiling");
    CHECK(efs_raft_propose(n.r[lid], &cz, 1, &iz) == EFS_OK && iz > ia, "fresh append above the held index");
    elect(&n, 8);
    snprintf(msg, sizeof(msg), "fresh append %llu committed while the cap is on (commit %llu)",
             (unsigned long long)iz, (unsigned long long)efs_raft_commit(n.r[lid]));
    CHECK(efs_raft_commit(n.r[lid]) < iz, msg);
    CHECK(efs_raft_fault_ceiling(n.r[lid], 0) == EFS_OK, "lift the cap");
    elect(&n, 8);
    CHECK(efs_raft_commit(n.r[lid]) >= iz, "fresh append commits once the cap is lifted");
    k389_free(&n, st);
}

/* K389 hold check at index 1 (EFS_FAULTS): efs_raft_fault_cap refuses held_ix <= 1 (the cap would be 0, which lifts
 * it), so the caller submits at once: the entry commits without any release, and no cap is left set. */
static void test_k389_cap_index_one_refused(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid;
    uint8_t c = 'J';
    uint64_t idx = 0;

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(efs_raft_fault_cap(n.r[lid], 1) == EFS_ERR_INVAL, "a hold at index 1 is refused");
    CHECK(efs_raft_propose_local(n.r[lid], &c, 1, &idx) == EFS_OK && idx > 0, "append for the refused hold");
    CHECK(efs_raft_submit(n.r[lid], idx) == EFS_OK, "refused hold submits at once");
    elect(&n, 8);
    CHECK(efs_raft_commit(n.r[lid]) >= idx, "entry commits with no release and no cap left set");
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}

/* K389 hold cap (EFS_FAULTS): while the first entry is held, a second proposal submitted on the group must not send or
 * commit it. The ceiling stays below the held index; releasing lifts it, and both commit in order. */
static void test_k389_ceiling_holds_second(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid;
    uint8_t ca = 'G', cb = 'H';
    uint64_t ia = 0, ib = 0;
    char msg[160];

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(efs_raft_propose_local(n.r[lid], &ca, 1, &ia) == EFS_OK && ia > 0, "first held append");
    CHECK(efs_raft_fault_ceiling(n.r[lid], ia - 1) == EFS_OK, "cap below the held index");
    CHECK(efs_raft_propose_local(n.r[lid], &cb, 1, &ib) == EFS_OK && ib == ia + 1, "second append");
    CHECK(efs_raft_submit(n.r[lid], ib) == EFS_OK, "submit of the second while the first is held");
    elect(&n, 8);
    snprintf(msg, sizeof(msg), "held index %llu committed while held (commit %llu)",
             (unsigned long long)ia, (unsigned long long)efs_raft_commit(n.r[lid]));
    CHECK(efs_raft_commit(n.r[lid]) < ia, msg);
    CHECK(efs_raft_fault_ceiling(n.r[lid], 0) == EFS_OK, "release lifts the cap");
    CHECK(efs_raft_submit(n.r[lid], ia) == EFS_OK, "submit of the held entry");
    elect(&n, 8);
    CHECK(efs_raft_commit(n.r[lid]) >= ib, "both commit after release");
    CHECK(app[lid].last == cb, "second applied last, after the first");
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}

#endif

static void test_propose_local_submit_commits(void)
{
    struct net n = { .n = 3 };
    struct efs_raft_store *st[3];
    struct app app[3];
    struct efs_raft_cfg cfg;
    int i, lid;
    uint8_t cmd = 'G';
    uint64_t idx = 0;

    memset(app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    cfg.n = 3;
    cfg.send = send_now;
    cfg.net = &n;
    cfg.apply = apply_cmd;
    for (i = 0; i < 3; i++) {
        st[i] = efs_raft_mem_create();
        cfg.id = i;
        cfg.store = st[i];
        cfg.store_ctx = st[i];
        cfg.election_ticks = (uint32_t)(4 + i * 4);
        cfg.heartbeat_ticks = 1;
        cfg.app = &app[i];
        n.r[i] = test_raft_new(&cfg);
    }
    CHECK(elect(&n, 20) == 1, "elect");
    lid = leader_id(&n);
    CHECK(efs_raft_propose_local(n.r[lid], &cmd, 1, &idx) == EFS_OK && idx > 0, "appended, not sent");
    CHECK(efs_raft_commit(n.r[lid]) < idx, "not committed before submit");
    CHECK(efs_raft_submit(n.r[lid], idx) == EFS_OK, "submit");
    elect(&n, 8); /* heartbeats replicate and commit */
    CHECK(efs_raft_commit(n.r[lid]) >= idx, "committed after submit");
    for (i = 0; i < 3; i++) {
        efs_raft_free(n.r[i]);
        efs_raft_mem_free(st[i]);
    }
}

/* K475: the leader's view of a member's progress. The age runs only while the member lacks entries, starts when
 * it falls behind, restarts on each rise; a new leader has heard nobody; a needed or running image is said. */
static void k475_ack(struct net *n, uint64_t term, int from, uint64_t match)
{
    struct efs_raft_msg m;

    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP; m.from = from; m.to = 0; m.term = term; m.boot_id = 1;
    m.success = 1; m.vote_granted = 1; m.match_index = match;
    (void)efs_raft_recv(n->r[0], &m);
}

static void test_k475_match_age(void)
{
    struct net n;
    struct efs_raft_store *st;
    struct app app;
    struct efs_raft_cfg cfg;
    struct efs_raft_msg m;
    struct efs_raft_peer_progress pp;
    uint64_t term, last, idx;
    int t;

    memset(&n, 0, sizeof(n));
    memset(&app, 0, sizeof(app));
    memset(&cfg, 0, sizeof(cfg));
    n.n = 3;
    st = efs_raft_mem_create();
    for (uint64_t i = 1; i <= 10; i++)
        CHECK(st && st->append(st, i, 1, (const uint8_t *)"A", 1) == EFS_OK, "seed log");
    CHECK(st->save_hard(st, 1, -1) == EFS_OK, "hard");
    CHECK(st->save_snap(st, 5, 1) == EFS_OK, "snapshot at 5: log floor 6");
    cfg.n = 3; cfg.id = 0; cfg.voters = 0x7; cfg.store = st; cfg.store_ctx = st;
    cfg.send = send_now; cfg.net = &n; cfg.apply = apply_cmd; cfg.app = &app;
    cfg.snap_open = snap_open; cfg.snap_read = snap_read; cfg.snap_close = snap_close;
    cfg.snap_chunk = snap_chunk; cfg.election_ticks = 2; cfg.heartbeat_ticks = 1;
    cfg.boot_id = 1;
    n.drop[1] = n.drop[2] = 1;
    n.r[0] = test_raft_new(&cfg);
    CHECK(n.r[0] != NULL, "leader-to-be");
    if (!n.r[0]) { efs_raft_mem_free(st); return; }
    for (t = 0; t < 10; t++)
        (void)efs_raft_tick(n.r[0]);
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_PREVOTE_REP; m.from = 1; m.to = 0; m.term = 1;
    m.prev_term = 2; m.vote_granted = 1; m.boot_id = 1;
    (void)efs_raft_recv(n.r[0], &m);
    term = 2;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_VOTE_REP; m.from = 1; m.to = 0; m.term = term;
    m.vote_granted = 1; m.boot_id = 1;
    CHECK(efs_raft_recv(n.r[0], &m) == EFS_OK && efs_raft_role(n.r[0]) == EFS_RAFT_LEADER, "elected");
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.ack_age == UINT64_MAX &&
          pp.match_age == UINT64_MAX && pp.image == 0, "a new leader has heard nobody and aged nobody");
    CHECK(efs_raft_transfer(n.r[0], 2) == EFS_ERR_BUSY && efs_raft_role(n.r[0]) == EFS_RAFT_LEADER,
          "no hand-over in the first ticks to a peer nobody has heard");
    /* the image states: below the floor and none can be opened: needed; sent: receiving, over chunk replies and
     * ticks; acknowledged: neither */
    app.missing_at = 5;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP; m.from = 2; m.to = 0; m.term = term; m.boot_id = 1;
    m.success = 0; m.match_index = 1;
    (void)efs_raft_recv(n.r[0], &m);
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.next_index < 6 && pp.image == 1,
          "below the log floor, no image sent yet");
    app.missing_at = 0;
    for (t = 0; t < 3; t++)
        (void)efs_raft_tick(n.r[0]);
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.image == 2 && pp.ack_age == UINT64_MAX,
          "image sent: receiving, though no append was answered");
    /* no image ack for longer than the bound: the age says so; an ack that moves the image restarts it */
    for (t = 0; t < 500; t++) {
        (void)efs_raft_tick(n.r[0]);
        k475_ack(&n, term, 1, 11);
    }
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.image == 2 && pp.match_age >= 400 &&
          pp.match_age != UINT64_MAX, "a stalled transfer ages");
    /* a late reply without progress does not restart the window, however late: else a member that stores nothing and
     * answers rarely would never age. A new boot does (below) */
    k475_ack(&n, term, 2, 1);
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.match_age >= 400,
          "a slow poll's reply leaves the age");
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_SNAP_REP; m.from = 2; m.to = 0; m.term = term; m.boot_id = 1;
    m.success = 1; m.vote_granted = 1; m.match_index = 5;
    (void)efs_raft_recv(n.r[0], &m);
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.image == 0, "image acknowledged");
    last = 11; /* its no-op */
    k475_ack(&n, term, 1, last);
    k475_ack(&n, term, 2, 8);
    /* frozen: heartbeats answered, match does not move */
    for (t = 0; t < 500; t++) {
        (void)efs_raft_tick(n.r[0]);
        k475_ack(&n, term, 1, last);
        k475_ack(&n, term, 2, 8);
    }
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.ack_age == 0 && pp.match_age >= 400 &&
          pp.match_age != UINT64_MAX, "answering but frozen: ages");
    CHECK(efs_raft_peer_progress(n.r[0], 1, &pp) == EFS_OK && pp.match_age == UINT64_MAX, "caught up: no age");
    /* caught up, then idle for long: never ages */
    k475_ack(&n, term, 2, last);
    for (t = 0; t < 5000; t++) {
        (void)efs_raft_tick(n.r[0]);
        k475_ack(&n, term, 1, last);
        k475_ack(&n, term, 2, last);
    }
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.match_age == UINT64_MAX, "idle: no age");
    /* the clock starts when it falls behind, not at its last rise */
    for (int i = 0; i < 40; i++)
        CHECK(efs_raft_propose(n.r[0], (const uint8_t *)"B", 1, &idx) == EFS_OK, "propose");
    (void)efs_raft_tick(n.r[0]);
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.match_age <= 1, "just behind: young");
    /* slow but moving, far behind: never reaches the limit */
    for (t = 0; t < 2000; t++) {
        (void)efs_raft_tick(n.r[0]);
        k475_ack(&n, term, 1, last + 40);
        if (t % 100 == 0)
            k475_ack(&n, term, 2, last + 1 + (uint64_t)t / 100);
        CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.match_age < 400, "slow: not stuck");
    }
    /* away past the bound and back under a new boot: no time to show progress yet, so no age */
    for (t = 0; t < 500; t++) {
        (void)efs_raft_tick(n.r[0]);
        k475_ack(&n, term, 1, last + 40);
    }
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP; m.from = 2; m.to = 0; m.term = term; m.boot_id = 2;
    m.success = 1; m.vote_granted = 1; m.match_index = 1;
    (void)efs_raft_recv(n.r[0], &m);
    CHECK(efs_raft_peer_progress(n.r[0], 2, &pp) == EFS_OK && pp.match_age < 400,
          "a restarted member is not stalled by the time it was away");
    efs_raft_free(n.r[0]);
    efs_raft_mem_free(st);
}


/* K653: a member that answers every piece of its image has answered: right after the install its ack_age is young,
 * although image replies did not renew it and no append was answered meanwhile. */
static void test_k653_image_reply_is_answer(void)
{
    struct net n; struct efs_raft_store *st[3]; struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n,st,app,&cfg,3,7);
    cfg.snap_open=snap_open;cfg.snap_read=snap_read;
    cfg.snap_close=snap_close;cfg.snap_chunk=snap_chunk;
    for(int i=0;i<3;i++) {
        efs_raft_free(n.r[i]);cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=10+(uint32_t)i*10;cfg.heartbeat_ticks=1;
        n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,40)==1,"k653 election");
    int leader=leader_id(&n);
    if(leader<0){free_n(&n,st,3);return;}
    int follower=(leader+1)%3;
    n.drop[follower]=1;
    for(int i=0;i<40;i++) {
        uint8_t cmd=(uint8_t)('a'+i%26); uint64_t idx=0;
        CHECK(efs_raft_propose(n.r[leader],&cmd,1,&idx)==EFS_OK,"k653 propose");
        for(int t=0;t<2;t++) for(int j=0;j<3;j++) if(j!=follower) (void)efs_raft_tick(n.r[j]);
    }
    CHECK(efs_raft_snapshot(n.r[leader])==EFS_OK,"k653 leader snapshot");
    n.drop[follower]=0;
    struct efs_raft_peer_progress pp; int installed=0;
    for(int t=0;t<400 && !installed;t++) {
        for(int j=0;j<3;j++) (void)efs_raft_tick(n.r[j]);
        if(leader_id(&n)!=leader) break;
        CHECK(efs_raft_peer_progress(n.r[leader],follower,&pp)==EFS_OK,"k653 progress");
        if(app[follower].snap_at && pp.image==0 && efs_raft_applied(n.r[follower])>=app[follower].snap_at) installed=1;
    }
    CHECK(installed,"k653 the follower installed the image");
    if(installed) {
        printf("K653 after install: image=%llu ack_age=%llu match_age=%llu\n",(unsigned long long)pp.image,
               (unsigned long long)pp.ack_age,(unsigned long long)pp.match_age);
        CHECK(pp.ack_age!=UINT64_MAX && pp.ack_age<20,"k653 image replies count as answers: ack_age young after the install");
    }
    free_n(&n,st,3);
}

static void test_k653_starved_leader_with_image_under_way(void)
{
    struct net n; struct efs_raft_store *st[3]; struct app app[3];
    struct efs_raft_cfg cfg;
    boot_n(&n,st,app,&cfg,3,7);
    cfg.snap_open=snap_open;cfg.snap_read=snap_read;
    cfg.snap_close=snap_close;cfg.snap_chunk=snap_chunk;
    for(int i=0;i<3;i++) {
        efs_raft_free(n.r[i]);cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.app=&app[i];cfg.election_ticks=10+(uint32_t)i*10;cfg.heartbeat_ticks=1;
        n.r[i]=test_raft_new(&cfg);
    }
    CHECK(elect(&n,40)==1,"k653 election");
    int leader=leader_id(&n);
    if(leader<0){free_n(&n,st,3);return;}
    int follower=(leader+1)%3;
    n.drop[follower]=1;
    for(int i=0;i<40;i++) {
        uint8_t cmd=(uint8_t)('a'+i%26); uint64_t idx=0;
        CHECK(efs_raft_propose(n.r[leader],&cmd,1,&idx)==EFS_OK,"k653 propose");
        for(int t=0;t<2;t++) for(int j=0;j<3;j++) if(j!=follower) (void)efs_raft_tick(n.r[j]);
    }
    CHECK(efs_raft_snapshot(n.r[leader])==EFS_OK,"k653 leader snapshot");
    app[follower].hold_snapshot=1; /* the import stays under way: every piece is answered, no append is */
    n.drop[follower]=0;
    struct efs_raft_peer_progress pp={0};
    for(int t=0;t<400 && !app[follower].snapshot_busy_calls;t++)
        for(int j=0;j<3;j++) (void)efs_raft_tick(n.r[j]);
    CHECK(app[follower].snapshot_busy_calls,"k653 starved: the image reached its import");
    efs_raft_set_listener_starved(n.r[leader],1);
    for(int t=0;t<10;t++) for(int j=0;j<3;j++) (void)efs_raft_tick(n.r[j]);
    CHECK(efs_raft_peer_progress(n.r[leader],follower,&pp)==EFS_OK && pp.image,"k653 starved: the image is under way");
    printf("K653 starved: image=%llu ack_age=%llu peers_known=%d\n",(unsigned long long)pp.image,
           (unsigned long long)pp.ack_age,efs_raft_starved_peers_known(n.r[leader]));
    CHECK(efs_raft_starved_peers_known(n.r[leader]),"k653 starved: a member that answers its image does not hold the hand-over back");
    app[follower].hold_snapshot=0;
    free_n(&n,st,3);
}

int main(int argc, char **argv)
{
    run_init(argc, argv);
    RUN(test_propose_local_submit_commits);
    RUN(test_k475_match_age);
#if EFS_FAULTS
    RUN(test_k389_ceiling_holds_second);
    RUN(test_k389_cap_index_one_refused);
    RUN(test_k389_release_after_step_down);
    RUN(test_k389_term_change_refused);
    RUN(test_k389_cap_clamps_until_lifted);
#endif
    for (ack_window_fixture_mode=0;ack_window_fixture_mode<(g_list?1:2);ack_window_fixture_mode++) {
        RUN(test_wall_heartbeat_coarse_pump);
        RUN(test_note_durable_without_apply);
        RUN(test_k567_apply_waits_for_own_sync);
        RUN(test_truncate_lowers_durable_mark);
        RUN(test_second_ack_commit_probe);
        RUN(test_readindex_control);
        RUN(test_read_quorum_before_apply);
        RUN(test_read_applied_floor);
        RUN(test_short_apply);
        RUN(test_follower_apply_retry);
        RUN(test_recv_batch);
        RUN(test_recv_batch_noop);
        RUN(test_recv_batch_overlap);
        RUN(test_election_i1);
        RUN(test_ae_duplicate_ack_preserves_newer_window);
        RUN(test_ae_partial_reply_with_new_work);
        RUN(test_ae_partial_reply_retry);
        RUN(test_ae_partial_reply_restart);
        RUN(test_ae_full_window_not_resent_per_propose);
        RUN(test_commit_probe_overtakes_batch);
        RUN(test_ae_slow_follower_gets_each_entry_once);
        RUN(test_ae_second_acker_gets_the_rest_on_its_reply);
        RUN(test_ae_entry_behind_batch_needs_no_tick);
        RUN(test_ae_lost_reply_resent_at_heartbeat_age);
        RUN(test_ae_unanswered_batch_resent_within_one_interval);
        RUN(test_ae_connection_replaced_with_batch_out);
        RUN(test_ae_follower_restart_with_batch_out);
        RUN(test_ae_rejected_batch_resent_at_once);
        RUN(test_ae_term_change_with_batch_out);
        RUN(test_single_entry_arena_boundaries);
        RUN(test_multi_entry_arena_growth);
        RUN(test_step_down_no_campaign);
        RUN(test_k399_leader_without_quorum);
        RUN(test_k545_apply_eio_leader_gives_up);
        RUN(test_k545_apply_retry_paced);
        RUN(test_k545_apply_nomem_leader_gives_up);
        RUN(test_k545_import_keeps_failed_state);
        RUN(test_k545_first_failed_read_steps_down);
        RUN(test_k545_append_failed_leader_leaves);
    RUN(test_k545_apply_retry_paced);
        RUN(test_replicate_and_readindex);
        RUN(test_readindex_outstanding_batch);
        RUN(test_read_probe_committed_prefix);
        RUN(test_read_context_epoch);
        RUN(test_read_before_uncommitted_suffix);
        RUN(test_transport_pressure_zero_probe);
        RUN(test_i3_i4_and_restart);
        RUN(test_snapshot);
        RUN(test_grow_3_to_5);
        RUN(test_four_voters);
        RUN(test_membership_persistence);
        RUN(test_leadership_transfer);
        RUN(test_beat_probe);
        RUN(test_listener_starved);
        RUN(test_k399_deaf_leader);
        RUN(test_k399_refusal_counts_as_heard);
        RUN(test_k399_window_edge);
        RUN(test_k399_joint_needs_both_sets);
        RUN(test_k399_reply_at_window_edge_before_tick);
        RUN(test_k399_nonvoter_reply_not_contact);
        RUN(test_k399_stale_incarnation_not_contact);
        RUN(test_k399_duplicate_limit);
        RUN(test_k399_old_term_not_contact);
        RUN(test_resync_fences_elections);
        RUN(test_resync_cut_log_empty_store);
        RUN(test_snapshot_rejects_delayed_compacted_prefix);
        RUN(test_read_probe_compacted_follower);
        RUN(test_read_probe_compacted_reply);
        RUN(test_read_probe_newer_term_steps_down);
        RUN(test_grow_3_to_4);
        RUN(test_solo_durable_cap_then_grow);
        RUN(test_i18_joint_quorum);
        RUN(test_stale_boot_id);
        RUN(test_ae_reply_match_stops_at_prev);
        RUN(test_snapshot_commit_stops_at_snapshot);
        RUN(test_resync_replaces_diverged_follower);
        RUN(test_resync_new_leader_without_match);
        RUN(test_probe_ack_keeps_next_index);
        RUN(test_conflict_hint_skips_term_run);
        RUN(test_restart_elections_bounded);
        RUN(test_prevote_does_not_disturb);
        RUN(test_noop_over_stale_tail);
        RUN(test_ae_batch_catchup);
        RUN(test_ae_catchup_flow_control);
        RUN(test_snapshot_busy_survives_delayed_append);
        RUN(test_k653_image_reply_is_answer);
        RUN(test_k653_starved_leader_with_image_under_way);
        RUN(test_snapshot_imported_without_retry);
        RUN(test_snapshot_refused_for_good);
        RUN(test_snapshot_refused_passing);
        RUN(test_snapshot_refused_image_keeps_import);
        RUN(test_snap_imported_guards);
        RUN(test_resync_same_index_image);
        RUN(test_resync_between_snapshot_and_applied);
        RUN(test_resync_during_persist_is_kept);
        RUN(test_snap_imported_send_and_leader);
        RUN(test_pressure_vetoes_campaign);
        RUN(test_install_snapshot);
        RUN(test_install_snapshot_needs_blob);
        RUN(test_install_snapshot_restarted_leader);
        RUN(test_snap_chunks);
        RUN(test_snap_transfer_survives_commits);
    }
    if (g_list)
        return 0;
    if (run_unmatched())
        return 2;
    if (failures) {
        fprintf(stderr, "test_raft: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_raft: OK\n");
    return 0;
}
