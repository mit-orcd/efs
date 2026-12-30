#include "efs/raft.h"
#include "efs/batch_obs.h"
#include "efs/wire.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "efs/telemetry.h"

struct recv_replies {
    struct { int to, success, probe, busy, starved; uint64_t match, read; } reply[EFS_RAFT_RECV_MAX];
    uint32_t n;
    uint64_t term, boot;
    uint64_t commit_before;
    uint64_t obs_started, obs_entries;
};

struct efs_raft {
    int id;
    struct recv_replies *recv_replies; /* stack-owned, only inside recv_batch */
    int recv_persisting; /* group frozen while external serialization is handed off */
    int recv_vote_safe; /* stable ordinary append: leadership contact only */
    uint64_t recv_stable_commit;
    efs_raft_recv_persist_fn recv_persist;
    int storage_failed; /* failed deferred persistence requires restart */
    int preserve_ack_window;
    int role;
    int leader;
    uint8_t group;
    uint64_t boot_id;
    uint64_t current_term;
    int32_t voted_for;
    uint64_t commit_index;
    uint64_t last_applied;
    uint64_t snap_idx;
    uint64_t snap_term;
    uint64_t next_index[EFS_RAFT_MAX_PEERS];
    uint64_t match_index[EFS_RAFT_MAX_PEERS];
    /* Catch-up flow control: first index of the entry batch last sent to
     * this peer and not yet answered (0 = none outstanding). While set,
     * propose/commit-driven broadcasts send this peer NOTHING — the batch
     * already carries every index it can take, and a duplicate 128-entry
     * batch per propose was what buried a behind follower (fcstor005 Sep 19:
     * the same 128-entry window rewritten + fsynced ~30×/s, 128 entries of
     * real progress per ~10 s). A batch older than heartbeat_ticks is
     * retransmitted by the next send (tick heartbeat or propose), so a lost
     * batch or reply still recovers within one heartbeat interval —
     * broadcast_ae resets hb_elapsed, so under load the tick heartbeat
     * itself never fires and cannot be the only retransmit path.
     * ae_inflight_commit is the leader_commit that batch carried. A later
     * commit (the other peer acked) is not in it; suppressing every send
     * then hid the new commit until the 50 ms heartbeat. A moved commit
     * sends an empty probe (no entry rewrite — that was the Sep 19 storm)
     * marked vote_granted so the reply does not drop this batch. */
    uint64_t ae_inflight[EFS_RAFT_MAX_PEERS];
    uint64_t ae_inflight_tick[EFS_RAFT_MAX_PEERS];
    uint64_t ae_inflight_commit[EFS_RAFT_MAX_PEERS];
    uint64_t ae_inflight_end[EFS_RAFT_MAX_PEERS]; /* last index that batch carried */
    /* Tick of a peer's last append reply in this term (0: none). Readers: efs_raft_transfer() and
     * efs_raft_read_starved() behind peer_ack_bits, and ack_age (the host's silent-voter log, raft status, the
     * packer's quiet voters and host_peer_silent()). */
    uint64_t peer_ack_tick[EFS_RAFT_MAX_PEERS];
    /* K475: the peer's last image reply repeated its offset: it is importing, or still importing an earlier one */
    uint8_t snap_importing[EFS_RAFT_MAX_PEERS];
    uint64_t peer_heard_tick[EFS_RAFT_MAX_PEERS]; /* any current-term reply: check-quorum only (K399) */
    uint64_t lead_tick; /* ticks when this replica last became leader */
    /* K475, leader: the tick a peer lacking entries last advanced or fell behind (0: lacks none), and where it was */
    uint64_t peer_lag_tick[EFS_RAFT_MAX_PEERS], peer_lag_match[EFS_RAFT_MAX_PEERS];
    unsigned peer_ack_bits;
    uint64_t ticks; /* efs_raft_tick count, for ae_inflight aging */
    uint64_t peer_boot[EFS_RAFT_MAX_PEERS];
    /* W145: why a peer is (not) catching up; see efs_raft_peer_progress. */
    uint64_t peer_ae_sent[EFS_RAFT_MAX_PEERS];
    uint64_t peer_ae_again[EFS_RAFT_MAX_PEERS];
    uint64_t peer_ae_blocked[EFS_RAFT_MAX_PEERS];
    uint64_t peer_ae_err[EFS_RAFT_MAX_PEERS];
    uint64_t peer_rejects[EFS_RAFT_MAX_PEERS];
    uint64_t peer_reject_hint[EFS_RAFT_MAX_PEERS];
    uint64_t peer_reject_log_tick[EFS_RAFT_MAX_PEERS];
    uint64_t ae_rejects_sent, ae_reject_log_tick, ae_proto_drops;
    /* K22/W23 unapplied-log bound (entries past last_applied; 0 = none).
     * peer_busy_until: the peer reported it is at its bound; entries are
     * withheld from it (heartbeats still go) until this tick or a reply
     * that clears busy. */
    uint64_t max_unapplied;
    uint64_t ae_busy_sent, admit_busy, busy_log_tick;
    uint64_t peer_busy[EFS_RAFT_MAX_PEERS];
    uint64_t peer_busy_until[EFS_RAFT_MAX_PEERS];
    uint64_t reply_seq, starved_seq, peer_reply_seq[EFS_RAFT_MAX_PEERS]; /* K106: append replies counted; the count when the flag went up */
    uint64_t peer_starved_until[EFS_RAFT_MAX_PEERS]; /* K106: ticks until which the peer said its listener cannot accept */
    int pressure;              /* host: state machine at its watermark */
    int image_refused;         /* the host answered an image chunk with EFS_ERR_STORE (K545) */
    int peer_refuses[EFS_RAFT_MAX_PEERS]; /* from each reply: send that peer no image */
    uint64_t refused_probe_tick[EFS_RAFT_MAX_PEERS]; /* and no probe before this tick */
    int listener_starved;      /* host (K106): the member's listener cannot take a connection: it refuses a TimeoutNow */
    int apply_failed, apply_lost; /* apply_lost: an image went over a failing store; only a rebuild ends it */
    uint64_t apply_try_tick;
    int apply_try_io;        /* the last apply returned EIO, or no memory since one did */
    uint64_t pressure_ticks;   /* consecutive low-capacity leader ticks */
    uint64_t campaigns_held, capacity_stepdowns, capacity_log_tick;
    unsigned last_commit_bits; /* W145: quorum that made the last leader commit */
    int resync_requested;      /* W145 repair: see efs_raft_request_resync */
    int resync_deferred;       /* K127: asked while recv_persisting; applied when it ends */
    int snap_want;             /* W130/K6: a resyncing peer pulled match 0; the
                                * pump must export an image outside the byte
                                * cadence so send_snap has one to ship */
    unsigned vote_bits;
    unsigned prevote_bits;      /* K1: pre-vote grants for prevote_term */
    uint64_t prevote_term;      /* current_term + 1 while pre-voting, else 0 */
    uint64_t elect_events, elect_log_tick, elect_log_shown; /* K1 log limiter */
    int elect_log_all; /* cfg.elect_log_all: no limiter */
    uint32_t election_elapsed;
    uint32_t election_ticks;
    uint32_t election_deadline; /* randomized in [election_ticks, 2*election_ticks) */
    uint64_t rng;               /* election-timeout PRNG state (seeded via cfg) */
    uint32_t hb_elapsed;
    uint32_t heartbeat_ticks;
    uint64_t read_index, read_round;
    uint64_t read_epoch; /* advances on every proof-context invalidation */
    uint64_t read_proven_index, read_proven_round, read_proven_term;
    uint32_t read_proven_cfg_old, read_proven_cfg_new;
    uint64_t read_applied_index, read_applied_round, read_applied_term;
    uint32_t read_applied_cfg_old, read_applied_cfg_new;
    uint32_t read_cfg_old, read_cfg_new;
    unsigned read_acks;
    int read_in_flight;
    uint32_t log_old;
    uint32_t log_new;
    uint32_t app_old;
    uint32_t app_new;
    uint32_t learners;
    uint64_t joint_idx;
    uint64_t cold_idx;
    struct efs_raft_store *store;
    void *store_ctx;
    efs_raft_send_fn send;
    efs_raft_send_ready_fn send_ready;
    void (*retract)(void *net, uint8_t group);
    void *net;
    efs_raft_apply_fn apply;
    void *app;
    efs_raft_snap_open_fn snap_open;
    efs_raft_snap_read_fn snap_read;
    efs_raft_snap_close_fn snap_close;
    efs_raft_snap_chunk_fn snap_chunk;
    int (*snap_barrier)(void *app);
    uint32_t snap_chunk_bytes;
    void *snap_handle;
    uint64_t snap_total;
    uint64_t snap_handle_incl;
    uint64_t snap_off[EFS_RAFT_MAX_PEERS];
    uint64_t snap_peer_incl[EFS_RAFT_MAX_PEERS];
    uint8_t snap_pending[EFS_RAFT_MAX_PEERS]; /* final KV import still needs SNAP replies */
    /* No-progress InstallSnapshot ack: do not read another chunk until
     * this tick. Propose wakes were copying the same chunk every time
     * the follower answered BUSY. An empty AppendEntries still goes out. */
    uint64_t snap_retry_tick[EFS_RAFT_MAX_PEERS];
    /* Follower staging cursor. Offset 0 restarts it. */
    uint64_t rx_incl;
    uint64_t rx_term;
    uint64_t rx_off;
    uint32_t rx_old;
    uint32_t rx_new;
    /* The image whose closing chunk the host answered BUSY (its import is
     * running). The host refuses a newer image's chunk 0 (EFS_ERR_AGAIN) while
     * it runs, so rx_* keep describing it; this copy is what the host's later
     * install (efs_raft_snap_imported) is checked against, and what
     * efs_raft_snap_import_drop forgets. */
    uint64_t imp_incl;
    uint64_t imp_term;
    uint32_t imp_old;
    uint32_t imp_new;
    int allow_campaign; /* 0 = do not start elections (hollow KV) */
    /* send_idx may go out in AppendEntries before the leader fsync.
     * durable_idx is what this leader has fsynced; try_commit must not
     * count the leader's own match above it (a follower majority is
     * still a real majority). */
    int ae_capped;
    uint64_t send_idx;
    uint64_t durable_idx;
#if EFS_FAULTS
    /* K389 hold (test only): while nonzero, the send ceiling never rises above it;
     * fault_pending is the highest index submitted above it, sent when the cap lifts. */
    uint64_t fault_ceiling, fault_pending;
#endif
};


static void wr64(uint8_t *p, uint64_t v)
{
    int i;

    for (i = 7; i >= 0; i--) {
        p[i] = (uint8_t)v;
        v >>= 8;
    }
}


static int popc(uint32_t x)
{
    int n = 0;
    while (x) {
        n += (int)(x & 1u);
        x >>= 1;
    }
    return n;
}

static int majority(uint32_t set, unsigned bits)
{
    int need = popc(set) / 2 + 1;
    return popc(set & (uint32_t)bits) >= need;
}

static int quorum_ok(const struct efs_raft *r, unsigned bits)
{
    if (!majority(r->log_old, bits))
        return 0;
    if (r->log_new && !majority(r->log_new, bits))
        return 0;
    return 1;
}

static int solo(const struct efs_raft *r)
{
    return popc(r->log_old) == 1 && r->log_new == 0;
}

static int is_voter(const struct efs_raft *r, int id)
{
    uint32_t bit;

    if (id < 0 || id >= EFS_RAFT_MAX_PEERS)
        return 0;
    bit = 1u << id;
    if (r->log_new)
        return (r->log_old & bit) || (r->log_new & bit);
    return (r->log_old & bit) != 0;
}

static uint32_t peer_mask(const struct efs_raft *r)
{
    /* Include the applied config so a COLD entry still reaches members
     * who are leaving: otherwise they campaign on C_old and livelock
     * elections (I18 disruption). */
    return r->log_old | r->log_new | r->learners | r->app_old | r->app_new;
}

static int in_app_cfg(const struct efs_raft *r, int id)
{
    uint32_t bit;

    if (id < 0 || id >= EFS_RAFT_MAX_PEERS)
        return 0;
    bit = 1u << id;
    if (r->app_new)
        return (r->app_old & bit) || (r->app_new & bit);
    return (r->app_old & bit) != 0;
}

static int is_cfg_cmd(const uint8_t *cmd, uint32_t clen)
{
    if (!cmd || clen < 5)
        return 0;
    if (cmd[0] == EFS_RAFT_CMD_JOINT)
        return clen >= 9;
    if (cmd[0] == EFS_RAFT_CMD_COLD)
        return 1;
    return 0;
}

static void read_proof_forget(struct efs_raft *r)
{
    /* Saturation disables retained host certificates permanently; canonical
     * fresh quorum reads remain available without a wrapping identity. */
    if(r->read_epoch<UINT64_MAX)r->read_epoch++;
    r->read_proven_round = r->read_proven_index = r->read_proven_term = 0;
    r->read_proven_cfg_old = r->read_proven_cfg_new = 0;
    r->read_applied_round = r->read_applied_index = r->read_applied_term = 0;
    r->read_applied_cfg_old = r->read_applied_cfg_new = 0;
}

/* The receive owner retains its cohort or store-call closure on the stack.
 * The hook only releases external serialization for that synchronous store
 * operation. Every protocol mutator/read-authority entry is fenced meanwhile;
 * readonly accounting may still inspect the store under its own lock. */
static int receive_persist(struct efs_raft *r, int (*persist)(void *), void *ctx,
                            uint64_t stable_commit)
{
    struct recv_replies *owner = r->recv_replies;
    uint64_t term = r->current_term, boot = r->boot_id;
    r->recv_stable_commit = stable_commit;
    r->recv_persisting = 1;
    int rc = r->recv_persist ? r->recv_persist(r->net, persist, ctx) : persist(ctx);
    r->recv_persisting = 0;
    if (r->resync_deferred) {
        r->resync_deferred = 0;
        (void)efs_raft_request_resync(r);
    }
    if (r->recv_replies != owner || r->current_term != term || r->boot_id != boot)
        return EFS_ERR_IO;
    return rc;
}

enum receive_store_kind { RECEIVE_APPEND, RECEIVE_TRUNCATE, RECEIVE_END, RECEIVE_HARD };
struct receive_store_call {
    struct efs_raft *r;
    enum receive_store_kind kind;
    int barrier;
    uint64_t index, term;
    int32_t vote;
    const uint8_t *cmd;
    uint32_t len;
};
static int receive_store_run(void *ctx)
{
    struct receive_store_call *c = ctx;
    struct efs_raft *r = c->r;
    int rc;
    if (c->barrier) {
        rc = r->store->batch_begin(r->store_ctx);
        if (rc != EFS_OK) return rc;
    }
    switch (c->kind) {
    case RECEIVE_APPEND:
        rc = r->store->append(r->store_ctx,c->index,c->term,c->cmd,c->len); break;
    case RECEIVE_TRUNCATE:
        rc = r->store->truncate_from(r->store_ctx,c->index); break;
    case RECEIVE_END:
        rc = r->store->batch_end(r->store_ctx); break;
    case RECEIVE_HARD:
        rc = r->store->save_hard(r->store_ctx,c->term,c->vote); break;
    default: rc = EFS_ERR_INVAL; break;
    }
    if (c->barrier) {
        /* This thread's boundary must prove its bytes even when another
         * submitter still owns a shared sync hold. Always balance on error. */
        int ended = r->store->batch_end(r->store_ctx);
        if (rc == EFS_OK) rc = ended;
    }
    return rc;
}

static int receive_store(struct efs_raft *r, enum receive_store_kind kind,
                           uint64_t index, uint64_t term, int32_t vote,
                           const uint8_t *cmd, uint32_t len)
{
    int barrier = r->store->batch_begin && r->store->batch_end &&
        (kind==RECEIVE_HARD || (!r->recv_replies && r->role==EFS_RAFT_FOLLOWER &&
         (kind==RECEIVE_APPEND || kind==RECEIVE_TRUNCATE)));
    struct receive_store_call call = {r,kind,barrier,index,term,vote,cmd,len};
    /* Open cohorts already defer their writes to receive_persist at their
     * final barrier. Leader/election/configuration/snapshot paths retain their
     * existing serialization. Ordinary follower fallback owns its own phase. */
    if (r->recv_persist && r->role==EFS_RAFT_FOLLOWER && !r->recv_replies) {
        r->recv_vote_safe = kind==RECEIVE_APPEND && !is_cfg_cmd(cmd,len);
        int rc=receive_persist(r,receive_store_run,&call,r->commit_index);
        r->recv_vote_safe = 0;
        return rc;
    }
    return receive_store_run(&call);
}

/* K367: a host may send liveness probes for a leader while this core is busy (efs_raft_beat). It must forget
 * them at once when leadership ends or the peers change; set_follower() is the only way back to follower. */
static void beat_retract(struct efs_raft *r)
{
    if (r->retract)
        r->retract(r->net, r->group);
}

static void set_follower(struct efs_raft *r)
{
    if (r->role == EFS_RAFT_LEADER)
        beat_retract(r);
    r->role = EFS_RAFT_FOLLOWER;
}

static void fence_storage_at(struct efs_raft *r, const char *where, int line)
{
    if (!r->storage_failed)
        efs_telemetry_log(0, "raft: group=%u storage fenced at=%s:%d term=%llu "
                "commit=%llu applied=%llu snap=%llu resync=%d\n", r->group,
                where, line, (unsigned long long)r->current_term,
                (unsigned long long)r->commit_index,
                (unsigned long long)r->last_applied,
                (unsigned long long)r->snap_idx, r->resync_requested);
    r->storage_failed = 1;
    r->commit_index = r->last_applied;
    read_proof_forget(r);
    set_follower(r);
    r->leader = -1;
    r->allow_campaign = 0;
    r->read_in_flight = 0;
}

#define fence_storage(r) fence_storage_at((r), __func__, __LINE__)

static int save_hard(struct efs_raft *r)
{
    int rc = receive_store(r,RECEIVE_HARD,0,r->current_term,r->voted_for,NULL,0);
    if (rc != EFS_OK) fence_storage(r);
    return rc;
}

static int save_cfg(struct efs_raft *r)
{
    int rc;
    if (!r->store->save_cfg)
        return EFS_OK;
    rc = r->store->save_cfg(r->store_ctx, r->app_old, r->app_new);
    if (rc != EFS_OK) fence_storage(r);
    return rc;
}

static int last_log(struct efs_raft *r, uint64_t *index, uint64_t *term)
{
    return r->store->last(r->store_ctx, index, term);
}

static int log_term(struct efs_raft *r, uint64_t index, uint64_t *term)
{
    uint32_t clen = 0;
    int rc;

    if (index == 0) {
        *term = 0;
        return EFS_OK;
    }
    rc = r->store->get(r->store_ctx, index, term, NULL, &clen);
    if (rc == EFS_ERR_INVAL)
        return EFS_OK;
    return rc;
}

static void install_log_cfg(struct efs_raft *r, const uint8_t *cmd,
                            uint32_t clen, uint64_t idx)
{
    uint32_t a, b;

    if (!is_cfg_cmd(cmd, clen))
        return;
    a = efs_load_be32(cmd + 1);
    b = cmd[0] == EFS_RAFT_CMD_JOINT ? efs_load_be32(cmd + 5) : 0;
    if (a != r->log_old || b != r->log_new) {
        read_proof_forget(r);
        r->read_in_flight = 0;
        beat_retract(r); /* K367: the peer set may have lost a member */
    }
    if (cmd[0] == EFS_RAFT_CMD_JOINT) {
        b = efs_load_be32(cmd + 5);
        r->log_old = a;
        r->log_new = b;
        r->joint_idx = idx;
        r->learners &= ~(a | b);
    } else {
        r->log_old = a;
        r->log_new = 0;
        r->cold_idx = idx;
        r->learners &= ~a;
    }
}

static int reload_cfg_from_log(struct efs_raft *r)
{
    uint64_t last_i = 0, last_t = 0, idx;

    read_proof_forget(r);
    r->read_in_flight = 0;
    r->log_old = r->app_old;
    r->log_new = r->app_new;
    r->joint_idx = 0;
    r->cold_idx = 0;
    if (last_log(r, &last_i, &last_t) != EFS_OK)
        return EFS_ERR_IO;
    for (idx = r->snap_idx + 1; idx <= last_i; idx++) {
        uint8_t buf[16];
        uint32_t clen = sizeof(buf);
        uint64_t term = 0;
        int rc = r->store->get(r->store_ctx, idx, &term, buf, &clen);
        if (rc == EFS_ERR_INVAL)
            continue;
        if (rc != EFS_OK)
            return rc;
        install_log_cfg(r, buf, clen, idx);
    }
    return EFS_OK;
}

static int send_msg(struct efs_raft *r, struct efs_raft_msg *m)
{
    if (!r->send)
        return EFS_ERR_INVAL;
    if (m->type == EFS_RAFT_MSG_AE_REP || m->type == EFS_RAFT_MSG_SNAP_REP)
        m->refuses_image = r->image_refused;
    m->from = r->id;
    m->term = r->current_term;
    m->group = r->group;
    m->boot_id = r->boot_id;
    /* AE has no last-log-index field semantics. Reuse that fixed wire slot
     * for a read-round context; legacy peers echo zero and fail closed. */
    if (m->type == EFS_RAFT_MSG_AE_REQ)
        m->last_log_index = r->read_in_flight == 1 ? r->read_round : 0;
    if (r->recv_replies) {
        struct recv_replies *q = r->recv_replies;
        if (m->type != EFS_RAFT_MSG_AE_REP || q->n == EFS_RAFT_RECV_MAX)
            return EFS_ERR_INVAL;
        q->reply[q->n].to = m->to;
        q->reply[q->n].success = m->success;
        q->reply[q->n].probe = m->vote_granted;
        q->reply[q->n].busy = m->busy;
        q->reply[q->n].starved = m->starved;
        q->reply[q->n].match = m->match_index;
        q->reply[q->n].read = m->last_log_index;
        q->n++;
        return EFS_OK;
    }
    return r->send(r->net, m);
}

static uint64_t splitmix64(uint64_t *s)
{
    uint64_t z = (*s += 0x9e3779b97f4a7c15ULL);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
    return z ^ (z >> 31);
}

/* Reset the election timer and redraw the deadline uniformly from
 * [election_ticks, 2*election_ticks). The randomization is what guarantees
 * election liveness: with a fixed timeout, synchronized followers campaign at
 * the same term, vote for themselves, and split the quorum indefinitely — and
 * a behind-log candidate with a shorter timeout can perpetually reset an
 * up-to-date follower's timer via maybe_step_down, starving it forever.
 * Seeded per-instance (cfg.rng_seed) so the deterministic simulator replays. */
static void reset_election(struct efs_raft *r)
{
    r->election_elapsed = 0;
    r->election_deadline =
        r->election_ticks + (uint32_t)(splitmix64(&r->rng) % r->election_ticks);
}

/* K1/W145: vote, election and step-down lines are rate limited per group
 * like ae_reject_note: the first event, then one per REJECT_LOG_TICKS
 * (10 s at 5 ms ticks), each with the running count. A restart storm
 * printed hundreds of these per group. */
#define ELECT_LOG_TICKS 2000u
static int elect_note_ok(struct efs_raft *r)
{
    r->elect_events++;
    if (!r->elect_log_all && r->elect_events != 1 &&
        r->ticks - r->elect_log_tick < ELECT_LOG_TICKS)
        return 0;
    r->elect_log_tick = r->ticks;
    return 1;
}

static unsigned long long elect_note_skipped(struct efs_raft *r)
{
    unsigned long long n = r->elect_events - r->elect_log_shown - 1;

    r->elect_log_shown = r->elect_events;
    return n;
}

/* W145: elections and step-downs were invisible. Log a leader leaving
 * office with its commit, tail and every peer's match index. */
static void leader_exit_note(struct efs_raft *r, uint64_t term, const char *why)
{
    uint64_t last_i = 0, last_t = 0;

    if (!elect_note_ok(r))
        return;
    (void)last_log(r, &last_i, &last_t);
    efs_telemetry_log(0, "raft: group=%u leader steps down term=%llu->%llu why=%s commit=%llu "
            "applied=%llu last=%llu/%llu commit_quorum=0x%x match=[%llu,%llu,%llu,%llu,%llu,%llu,%llu] "
            "events=%llu skipped=%llu\n",
            r->group, (unsigned long long)r->current_term, (unsigned long long)term, why,
            (unsigned long long)r->commit_index, (unsigned long long)r->last_applied,
            (unsigned long long)last_i, (unsigned long long)last_t, r->last_commit_bits,
            (unsigned long long)r->match_index[0], (unsigned long long)r->match_index[1],
            (unsigned long long)r->match_index[2], (unsigned long long)r->match_index[3],
            (unsigned long long)r->match_index[4], (unsigned long long)r->match_index[5],
            (unsigned long long)r->match_index[6], (unsigned long long)r->elect_events,
            elect_note_skipped(r));
}

/* Leave the leader role from the tick: the capacity and check-quorum exits. */
static void leader_step_down_now(struct efs_raft *r, const char *why)
{
    leader_exit_note(r, r->current_term, why);
    read_proof_forget(r);
    set_follower(r);
    r->leader = -1;
    r->vote_bits = 0;
    r->read_in_flight = 0;
    reset_election(r);
}

static int maybe_step_down(struct efs_raft *r, uint64_t term)
{
    if (term <= r->current_term)
        return 0;
    if (r->role == EFS_RAFT_LEADER)
        leader_exit_note(r, term, "higher-term");
    r->current_term = term;
    r->voted_for = -1;
    read_proof_forget(r);
    set_follower(r);
    r->leader = -1;
    r->vote_bits = 0;
    r->read_in_flight = 0;
    reset_election(r);
    if (save_hard(r) != EFS_OK) return EFS_ERR_IO;
    return 1;
}

static void maybe_leave(struct efs_raft *r)
{
    if (r->role == EFS_RAFT_LEADER && !in_app_cfg(r, r->id)) {
        read_proof_forget(r);
        set_follower(r);
        r->leader = -1;
        r->vote_bits = 0;
    }
}

/* Once a current-term certificate has proved an own-term commit, that
 * committed fact survives newer ordinary suffix writes. Reuse only this fact,
 * never its quorum contact for a new read. Context/configuration transitions
 * already clear these certificates; index bounds reject a restored lower floor.
 * In particular, view publication must not take the disk-log mutex behind an
 * unrelated fsync just to rediscover the same immutable committed term. */
static int read_own_term_committed(struct efs_raft *r)
{
    if (!r || r->storage_failed || r->role!=EFS_RAFT_LEADER) return 0;
    if ((r->read_in_flight==2 && r->read_cfg_old==r->log_old &&
         r->read_cfg_new==r->log_new && r->read_index<=r->commit_index) ||
        (r->read_applied_round && r->read_applied_term==r->current_term &&
         r->read_applied_cfg_old==r->log_old && r->read_applied_cfg_new==r->log_new &&
         r->read_applied_index<=r->commit_index) ||
        (r->read_proven_round && r->read_proven_term==r->current_term &&
         r->read_proven_cfg_old==r->log_old && r->read_proven_cfg_new==r->log_new &&
         r->read_proven_index<=r->commit_index)) return 1;
    uint64_t term=0;
    return log_term(r,r->commit_index,&term)==EFS_OK && term==r->current_term;
}

/* K545: why the last apply could not run. Only a failed store also stops reads and reclaim (efs_raft_apply_failed);
 * both causes give up the lead. Only a success ends it: another refusal of the same entry is not "works again". */
enum { APPLY_OK, APPLY_IO, APPLY_NOMEM };

static void apply_note(struct efs_raft *r, int rc, uint64_t idx)
{
    int now = rc == EFS_OK ? APPLY_OK : rc == EFS_ERR_IO ? APPLY_IO :
              rc == EFS_ERR_NOMEM && r->apply_failed == APPLY_OK ? APPLY_NOMEM : r->apply_failed;

    if (now == r->apply_failed || r->apply_lost)
        return;
    __atomic_store_n(&r->apply_failed, now, __ATOMIC_RELEASE);
    efs_telemetry_log(0, "raft: group=%u apply %s at index=%llu\n", r->group,
            now == APPLY_IO ? "fails with an I/O error; this member does not lead until it works" :
            now == APPLY_NOMEM ? "fails for lack of memory; this member does not lead until it works" : "works again",
            (unsigned long long)idx);
    if (now == APPLY_OK)
        r->image_refused = 0; /* the leader hears it with the next reply and may send an image */
}

static int apply_committed(struct efs_raft *r)
{
    if (r->recv_replies)
        return EFS_OK;
    uint64_t to = r->commit_index;
    if (r->last_applied < to && r->store->durable_index) {
        uint64_t synced = r->store->durable_index(r->store_ctx); /* K567 */
        if (synced < to) to = synced;
    }
    while (r->last_applied < to) {
        uint64_t idx = r->last_applied + 1;
        uint64_t term = 0;
        uint8_t small[128], *cmd = small, *heap = NULL;
        uint32_t clen = sizeof(small);
        int rc;

        if (idx <= r->snap_idx) {
            r->last_applied = r->snap_idx;
            continue;
        }
        /* Keep short commands local through the callback. A short buffer
         * is the only get error that reports a larger required size. */
        rc = r->store->get(r->store_ctx, idx, &term, cmd, &clen);
        if (rc == EFS_ERR_INVAL && clen > sizeof(small)) {
            heap = malloc(clen);
            if (!heap) {
                apply_note(r, EFS_ERR_NOMEM, idx);
                return EFS_ERR_NOMEM;
            }
            cmd = heap;
            rc = r->store->get(r->store_ctx, idx, &term, cmd, &clen);
        }
        if (rc != EFS_OK) {
            if (heap) free(heap);
            return rc;
        }
        if (is_cfg_cmd(cmd, clen)) {
            if (cmd[0] == EFS_RAFT_CMD_JOINT) {
                __atomic_store_n(&r->app_old, efs_load_be32(cmd + 1), __ATOMIC_RELEASE);
                __atomic_store_n(&r->app_new, efs_load_be32(cmd + 5), __ATOMIC_RELEASE);
            } else {
                __atomic_store_n(&r->app_old, efs_load_be32(cmd + 1), __ATOMIC_RELEASE);
                __atomic_store_n(&r->app_new, 0, __ATOMIC_RELEASE);
            }
            beat_retract(r); /* K367: the peer set may have lost a member */
            rc = save_cfg(r);
            if (rc != EFS_OK) {
                if (heap) free(heap);
                return rc;
            }
            maybe_leave(r);
        } else if (r->apply && clen > 0) {
            /* K545/K507: a failed apply is retried once per election timeout; heartbeats call here far more often. */
            if (r->apply_try_io && r->ticks - r->apply_try_tick < (uint64_t)r->election_ticks) {
                if (heap) free(heap);
                return EFS_ERR_IO;
            }
            r->apply_try_tick = r->ticks;
            rc = r->apply(r->app, idx, term, cmd, clen);
            r->apply_try_io = rc == EFS_ERR_IO || (rc == EFS_ERR_NOMEM && r->apply_try_io); /* no memory after EIO stays throttled */
            apply_note(r, rc, idx);
            if (rc != EFS_OK) {
                if (heap) free(heap);
                /* K545: a failed read on a leader does not wait out low_capacity's dwell: the same read blocking may
                 * reach K507's halt first. The dwell stays for the other causes. */
                if (rc == EFS_ERR_IO && r->role == EFS_RAFT_LEADER && !solo(r)) {
                    efs_telemetry_log(0, "raft: group=%u leader steps down: apply-failed at index=%llu\n", r->group,
                            (unsigned long long)idx); /* unthrottled: leader_exit_note may drop its line */
                    leader_step_down_now(r, "apply-failed");
                }
                return rc;
            }
        }
        if (heap) free(heap);
        r->last_applied = idx;
    }
    if (r->read_in_flight &&
        (r->read_cfg_old != r->log_old || r->read_cfg_new != r->log_new))
        r->read_in_flight = 0;
    if (r->read_in_flight == 1 && r->role == EFS_RAFT_LEADER &&
        r->last_applied >= r->read_index && quorum_ok(r, r->read_acks)) {
        /* A leader must first commit an entry in its own term. */
        if (read_own_term_committed(r))
            r->read_in_flight = 2;
    }
    return EFS_OK;
}

static int append_local(struct efs_raft *r, uint64_t term, const uint8_t *cmd,
                        uint32_t clen, uint64_t *index_out)
{
    uint64_t last_i = 0, last_t = 0;
    uint64_t idx;
    int rc;

    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    idx = last_i + 1;
    rc = r->store->append(r->store_ctx, idx, term, cmd, clen);
    if (rc != EFS_OK) {
        /* K545: a log that cannot be written stays so until a restart, and heartbeats write nothing: leave now,
         * by the follower's path for the same failure. */
        if (rc == EFS_ERR_IO && r->role == EFS_RAFT_LEADER && !solo(r)) {
            efs_telemetry_log(0, "raft: group=%u leader steps down: append-failed at index=%llu\n", r->group,
                    (unsigned long long)idx);
            leader_step_down_now(r, "append-failed");
            fence_storage(r);
        }
        return rc;
    }
    r->match_index[r->id] = idx;
    install_log_cfg(r, cmd, clen, idx);
    if (index_out)
        *index_out = idx;
    return EFS_OK;
}

/* append_local does not move send_idx: a caller that fsyncs first
 * (efs_raft_submit) raises the cap itself. The leader no-op, a cold
 * config entry, and a joint-config entry are appended and broadcast
 * with no submit. Left under the cap, send_ae never ships them, and a
 * follower whose stale tail sits at that index answers match = last_i.
 * try_commit then commits an entry that follower does not hold
 * (Sep 30, group 0 index 437638). */
static void send_ceiling_raise(struct efs_raft *r, uint64_t ix)
{
#if EFS_FAULTS
    if (r->fault_ceiling && ix > r->fault_ceiling) {
        if (ix > r->fault_pending)
            r->fault_pending = ix;
        ix = r->fault_ceiling;
    }
#endif
    if (ix > r->send_idx)
        r->send_idx = ix;
}

static void send_idx_cover(struct efs_raft *r, uint64_t ix)
{
    if (r->ae_capped)
        send_ceiling_raise(r, ix);
}

static void ae_inflight_set(struct efs_raft *r, int to, uint64_t ni,
                            uint64_t end);

static uint32_t snap_chunk_cap(const struct efs_raft *r)
{
    uint32_t n = r->snap_chunk_bytes ? r->snap_chunk_bytes : EFS_RAFT_SNAP_CHUNK;

    if (n > EFS_RAFT_SNAP_CHUNK)
        n = EFS_RAFT_SNAP_CHUNK;
    if (n < 8)
        n = 8;
    return n;
}

/* Open the snapshot for incl. BUSY = export not readable yet (caller
 * retries). NOT_FOUND = this index has no bytes; the caller retries at
 * last_applied (a restarted leader whose file is gone). */
static int snap_ensure(struct efs_raft *r, uint64_t incl)
{
    void *h = NULL;
    uint64_t total = 0;
    int rc;

    if (r->snap_handle && r->snap_handle_incl == incl)
        return EFS_OK;
    if (!r->snap_open) {
        if (r->snap_handle && r->snap_close)
            r->snap_close(r->snap_handle);
        r->snap_handle = NULL;
        r->snap_total = 0;
        r->snap_handle_incl = incl;
        return EFS_OK;
    }
    rc = r->snap_open(r->app, incl, &h, &total);
    if (rc != EFS_OK)
        return rc;
    if (r->snap_handle && r->snap_close)
        r->snap_close(r->snap_handle);
    r->snap_handle = h;
    r->snap_total = total;
    r->snap_handle_incl = incl;
    return EFS_OK;
}

/* One InstallSnapshot chunk. One chunk in flight per peer: the caller
 * sets ae_inflight, and the SNAP_REP advances snap_off. Chunk 0 carries
 * the 8-byte config prefix. EFS_ERR_AGAIN = nothing sent, retry later. */
static int send_snap(struct efs_raft *r, int to)
{
    struct efs_raft_msg m;
    uint8_t *pay = NULL;
    uint64_t incl, incl_t, off, total;
    uint32_t chunk, user_room, user_n, plen, got = 0;
    int done, rc;

    if (r->snap_idx == 0)
        return EFS_OK;
    if (r->peer_refuses[to])
        return EFS_ERR_AGAIN; /* the caller sends an empty AppendEntries at its own pace */
    incl = r->snap_idx;
    incl_t = r->snap_term;
    rc = snap_ensure(r, incl);
    if ((rc == EFS_ERR_NOT_FOUND || rc == EFS_ERR_AGAIN) && r->snap_handle &&
        r->snap_handle_incl > r->snap_idx &&
        log_term(r, r->snap_handle_incl, &incl_t) == EFS_OK) {
        /* W147: an image newer than the stored snap point is already open.
         * Keep sending it. Re-exporting at the moving applied index gave
         * every send a new incl and reset the peer's offset to 0, so a
         * 5.2 GB transfer on orcd-mini never finished while the group
         * committed. */
        incl = r->snap_handle_incl;
        rc = EFS_OK;
    } else if (rc == EFS_ERR_NOT_FOUND || rc == EFS_ERR_AGAIN) {
        /* The stored snap point has no file (process restart). Re-export
         * at the current applied index, which is exactly the state the
         * caller holds the SM lock over. */
        incl = r->last_applied;
        rc = log_term(r, incl, &incl_t);
        /* The applied index was compacted between the two lookups.
         * AGAIN, not NOT_FOUND: the caller sends an empty AppendEntries
         * and retries. NOT_FOUND here used to fail the proposer's RPC,
         * and a client fsync mapped that to EIO. */
        if (rc == EFS_ERR_NOT_FOUND)
            return EFS_ERR_AGAIN;
        if (rc != EFS_OK)
            return rc;
        rc = snap_ensure(r, incl);
    }
    if (rc == EFS_ERR_BUSY)
        return EFS_ERR_AGAIN;
    if (rc != EFS_OK)
        return rc;
    if (r->snap_peer_incl[to] != incl) {
        r->snap_off[to] = 0;
        r->snap_importing[to] = 0;
        r->snap_peer_incl[to] = incl;
        r->snap_retry_tick[to] = 0;
    }
    /* Follower still importing this offset. Skip the pread; the caller
     * sends an empty AppendEntries so the election timer stays quiet. */
    if (r->ticks < r->snap_retry_tick[to])
        return EFS_ERR_AGAIN;
    off = r->snap_off[to];
    total = r->snap_total;
    if (off > total)
        off = 0;
    chunk = snap_chunk_cap(r);
    user_room = (off == 0 && chunk > 8) ? chunk - 8 : (off == 0 ? 0 : chunk);
    if (off >= total)
        user_n = 0;
    else if ((uint64_t)user_room > total - off)
        user_n = (uint32_t)(total - off);
    else
        user_n = user_room;
    done = off + user_n >= total;
    plen = user_n + (off == 0 ? 8u : 0u);
    pay = malloc(plen ? plen : 1);
    if (!pay)
        return EFS_ERR_NOMEM;
    if (off == 0) {
        efs_store_be32(pay, r->app_old);
        efs_store_be32(pay + 4, r->app_new);
    }
    if (user_n) {
        if (!r->snap_read) {
            free(pay);
            return EFS_ERR_INVAL;
        }
        rc = r->snap_read(r->snap_handle, off, pay + (off == 0 ? 8u : 0u),
                          user_n, &got);
        if (rc != EFS_OK || got != user_n) {
            free(pay);
            return rc != EFS_OK ? rc : EFS_ERR_IO;
        }
    }
    if (getenv("EFS_RAFT_DBG"))
        efs_telemetry_log(0, "raft[%u]: send_snap incl=%llu off=%llu n=%u done=%d "
                "to=%d\n", r->group, (unsigned long long)incl,
                (unsigned long long)off, user_n, done, to);
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_SNAP_REQ;
    m.to = to;
    m.last_log_index = incl;
    m.last_log_term = incl_t;
    m.prev_index = off;
    m.success = done ? 1 : 0;
    m.leader_commit = r->commit_index;
    m.nentries = 1;
    m.entries[0].term = incl_t;
    m.entries[0].clen = plen;
    m.entries[0].cmd = pay;
    /* Publish before send: in-process transports may deliver its reply
     * synchronously. Only a completed image ACK releases this ownership;
     * an AppendEntries ACK proves log bytes, never the pending KV import. */
    r->snap_pending[to] = 1;
    rc = send_msg(r, &m);
    free(pay);
    if (rc == EFS_OK)
        /* The reply or one heartbeat retransmits. UINT64_MAX: this is no
         * entry batch, so no reply "covers" it in the batch counters. */
        ae_inflight_set(r, to, r->next_index[to] ? r->next_index[to] : 1,
                        UINT64_MAX);
    if (rc == EFS_ERR_AGAIN) {
        /* Not queued — but the chunk was already read and framed, and no
         * reply will arrive to clear the window. Without a marker the next
         * pump wake pays the same malloc+pread again: a stopped peer with a
         * saturated lane drew ~300 full-chunk attempts per second
         * (~1.2 GB/s of memcpy churn on the leader) and starved client
         * RPCs into timeouts. Back off one heartbeat instead. */
        r->ae_inflight[to] = r->next_index[to] ? r->next_index[to] : 1;
        r->ae_inflight_tick[to] = r->ticks;
        r->ae_inflight_end[to] = UINT64_MAX;
        return EFS_OK;
    }
    return rc;
}

/* 1 if a catch-up send starting at ni to `to` is still outstanding and
 * younger than one heartbeat interval — skip; the reply or the age will
 * trigger the next send. Entries appended meanwhile wait for that reply and
 * go as one batch (on_ae_rep sends it). Re-sending a longer batch for each of
 * them made the bytes grow with the square of the window, and a follower that
 * syncs per batch of a group fell hundreds of ms behind when it received both
 * groups from one leader (K256). */
static int ae_inflight_fresh(const struct efs_raft *r, int to, uint64_t ni)
{
    if (r->ae_inflight[to] != ni)
        return 0;
    return r->ticks - r->ae_inflight_tick[to] < (uint64_t)r->heartbeat_ticks;
}

static void ae_inflight_set(struct efs_raft *r, int to, uint64_t ni,
                            uint64_t end)
{
    r->ae_inflight[to] = ni;
    r->ae_inflight_tick[to] = r->ticks;
    r->ae_inflight_commit[to] = r->commit_index;
    r->ae_inflight_end[to] = end;
}

/* Tell the follower the commit index moved, without resending the
 * outstanding batch. K29: the probe's prefix is the follower's acknowledged
 * match_index, not the end of that batch. The host sends empty
 * AppendEntries from its priority lane ahead of queued entry batches, so a
 * probe naming the batch end reached the follower before the batch: it was
 * rejected prev-beyond-log, and the rejection cleared the window, rewound
 * next_index and rebuilt the batch on every commit advance. The follower
 * may commit only through the probe's prefix; the batch's own
 * acknowledgement triggers the next probe. */
static int send_commit_probe(struct efs_raft *r, int to)
{
    struct efs_raft_msg m;
    uint64_t end, pt = 0;
    int rc;

    end = r->match_index[to];
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ;
    m.to = to;
    m.vote_granted = 1; /* reply must not clear ae_inflight */
    m.prev_index = end;
    rc = log_term(r, end, &pt);
    if (rc != EFS_OK && end != 0)
        return EFS_OK;
    m.prev_term = pt;
    m.leader_commit = r->commit_index;
    rc = send_msg(r, &m);
    if (rc == EFS_OK)
        r->ae_inflight_commit[to] = r->commit_index;
    return EFS_OK;
}

/* Peer is at or behind the snapshot, or a get raced a snapshot and the
 * index is gone. Do not return NOT_FOUND: efs_raft_propose already
 * appended, and that code fails the caller's metadata RPC. A client
 * fsync then returns EIO ("report could not find the inode") and does
 * not retry. Heartbeat / the empty AppendEntries below retries. */
static int send_ae_behind(struct efs_raft *r, int to, int data_only,
                          uint64_t ni)
{
    struct efs_raft_msg m;
    uint64_t last_i = 0, last_t = 0;
    int rc;

    if (ae_inflight_fresh(r, to, ni))
        return EFS_OK;
    if (r->peer_refuses[to] && ni <= r->snap_idx) {
        /* It can take neither the image nor the entries: a heartbeat, not one probe per write. */
        if (data_only || r->ticks < r->refused_probe_tick[to]) /* a data pass must not take the heartbeat's turn */
            return EFS_OK;
        r->refused_probe_tick[to] = r->ticks + r->heartbeat_ticks;
    }
    rc = send_snap(r, to);
    /* snap_idx 0: send_snap sent nothing. Still probe, or this peer
     * gets no AppendEntries and its election timer fires. */
    if (rc == EFS_OK && r->snap_idx == 0)
        rc = EFS_ERR_AGAIN;
    if (rc == EFS_ERR_AGAIN || rc == EFS_ERR_NOT_FOUND) {
        if (data_only)
            return EFS_OK;
        memset(&m, 0, sizeof(m));
        m.type = EFS_RAFT_MSG_AE_REQ;
        m.to = to;
        rc = last_log(r, &last_i, &last_t);
        if (rc != EFS_OK)
            return rc;
        m.prev_index = last_i;
        m.prev_term = last_t;
        m.leader_commit = r->commit_index;
        rc = send_msg(r, &m);
        if (rc == EFS_OK)
            ae_inflight_set(r, to, ni, last_i);
        if (rc == EFS_ERR_AGAIN)
            return EFS_OK;
        return rc;
    }
    return rc;
}

/* Grow only for actual entries, retaining the existing catch-up byte window.
 * realloc may move the arena: every command pointer must move with it. */
static int ae_frame_grow(struct efs_raft_msg *m,uint8_t **frame,uint32_t *cap,
                          uint32_t need)
{
    const uint32_t limit=EFS_WIRE_RAFT_HDR_LEN+EFS_RAFT_AE_BYTES;
    if(need<=*cap || need>limit)return EFS_ERR_INVAL;
    uint32_t next=*cap;
    while(next<need)next=next>limit/2?limit:next*2;
    uint8_t *p=realloc(*frame,next);
    if(!p)return EFS_ERR_NOMEM;
    *frame=p;*cap=next;
    uint32_t off=EFS_WIRE_RAFT_HDR_LEN;
    for(uint32_t i=0;i<m->nentries;i++) {
        m->entries[i].cmd=p+off+12;
        off+=12+m->entries[i].clen;
    }
    return EFS_OK;
}

/* data_only: push entries that are already covered by send_idx. Do not
 * emit an empty heartbeat and do not clear ae_inflight when there is
 * nothing new — a heartbeat does both, and doing that on every propose
 * wake would drop the one-batch cap. */
static int send_ae(struct efs_raft *r, int to, int data_only)
{
    struct efs_raft_msg m;
    uint64_t last_i = 0, last_t = 0, prev_t = 0;
    uint64_t ni;
    int rc;

    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REQ;
    m.to = to;
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    ni = r->next_index[to];
    if (ni == 0)
        ni = 1;
    if (r->snap_pending[to] || ni < efs_raft_log_floor(r)) {
        /* Same one-outstanding rule as the entry batch below: a snapshot
         * per propose to a peer in the snap window is a multi-MiB blob per
         * propose. on_snap_rep clears it; the heartbeat retransmits.
         * The snap file may not be ready yet. Sending nothing lets this
         * peer's election timer fire; its vote request carries a higher
         * term and steps the leader down for the whole export. Group 2
         * did that under 9-host posix (term +200, commit stuck, mkdir
         * EBUSY). send_ae_behind sends an empty AppendEntries in that
         * window. data_only must not: that marks ae_inflight and
         * suppresses the real snapshot for a heartbeat interval on
         * every propose wake. */
        return send_ae_behind(r, to, data_only, ni);
    }
    m.prev_index = ni - 1;
    rc = log_term(r, m.prev_index, &prev_t);
    if (rc == EFS_ERR_NOT_FOUND)
        return send_ae_behind(r, to, data_only, ni);
    if (rc != EFS_OK && m.prev_index != 0)
        return rc;
    m.prev_term = prev_t;
    m.leader_commit = r->commit_index;
    {
        /* Unsynced tail (appended, fsync still in the caller's hands)
         * stays out of this batch. A caught-up peer still gets the
         * empty heartbeat below. */
        uint64_t end = last_i;

        if (r->ae_capped && r->send_idx < end)
            end = r->send_idx;
        /* K22/W23: a peer at its unapplied bound gets no entries, only
         * the heartbeat/commit probe that lets it apply and drain. */
        if (r->peer_busy_until[to] > r->ticks && end >= ni)
            end = ni - 1;
        if (data_only && ni > end) {
            /* Caught up, nothing to ship. A commit that moved since this
             * peer's last send (ae_inflight_set records it on every AE,
             * heartbeat included) is still news: a follower waiting for
             * a forwarded command's index otherwise learns it from the
             * 50 ms heartbeat (Sep 29: fcstor004's apply-sleep sat at
             * 25-100 ms). The probe is an empty AE; the sender lane
             * replaces an older queued heartbeat, so this is one frame
             * per peer per commit advance at most. */
            if (r->commit_index > r->ae_inflight_commit[to])
                return send_commit_probe(r, to);
            return EFS_OK;
        }
        if (ni <= end) {
        /* Batch the catch-up: read up to EFS_RAFT_AE_MAX entries (byte-
         * capped at EFS_RAFT_AE_BYTES) into one arena so a behind follower
         * recovers in one round-trip instead of one-entry-per-AE. Only
         * reached when this follower is behind (ni <= last_i); a caught-up
         * follower gets a bare heartbeat (nentries=0) and no arena. */
        uint32_t off = 0;

        /* One outstanding batch per behind peer. A partial success can
         * leave a suffix outstanding until the original batch is a
         * heartbeat interval old. A commit that landed
         * after the batch was built is pushed as an empty probe so the
         * follower can apply without waiting out the heartbeat. */
        if (ae_inflight_fresh(r, to, ni)) {
            /* A batch sent before read_begin carries an older (or zero)
             * context. Waiting for its reply cannot establish this round's
             * quorum, even when commit has not moved. Send a bounded empty
             * probe without clearing/resending the outstanding data window.
             * The follower must validate prev_index/term before echoing the
             * fresh context; old replies still cannot authorize this read. */
            if (!data_only && (r->commit_index > r->ae_inflight_commit[to] ||
                               r->read_in_flight == 1))
                return send_commit_probe(r, to);
            return EFS_OK;
        }
        /* A pressured host already owns a pending frame for this group.
         * Do not allocate/unpack another one just to refuse it in send().
         * A fresh read still needs its context delivered as an empty probe. */
        if (r->send_ready && !r->send_ready(r->net,to,r->group)) {
            r->peer_ae_blocked[to]++;
            /* An AE_REP's data-only follow-up must not generate another
             * probe: probe ACK -> blocked data -> probe would self-feed. */
            if (!data_only && r->read_in_flight==1) return send_commit_probe(r,to);
            return EFS_OK;
        }
        /* W19: the log read lands in the wire buffer. host_send writes
         * the 80-byte header and queues this pointer. No second copy. */
        {
            /* Even several small commands need no 1 MiB mapping. Grow on
             * demand without reducing the original catch-up byte window. */
            uint32_t cap = EFS_WIRE_RAFT_HDR_LEN + 4096u;
            uint8_t *frame = malloc(cap);

            if (!frame)
                return EFS_ERR_NOMEM;
            off = EFS_WIRE_RAFT_HDR_LEN;
            while (m.nentries < EFS_RAFT_AE_MAX && ni + m.nentries <= end &&
                   off + 12 < EFS_WIRE_RAFT_HDR_LEN + EFS_RAFT_AE_BYTES) {
                if(off+12>=cap) {
                    rc=ae_frame_grow(&m,&frame,&cap,off+13);
                    if(rc!=EFS_OK){free(frame);return rc;}
                }
                uint64_t eterm = 0;
                uint32_t ec = cap - off - 12;
                rc = r->store->get(r->store_ctx, ni + m.nentries, &eterm,
                                   frame + off + 12, &ec);
                if (rc == EFS_ERR_INVAL) {
                    uint32_t need=off+12u+ec;
                    if(need<=EFS_WIRE_RAFT_HDR_LEN+EFS_RAFT_AE_BYTES) {
                        rc=ae_frame_grow(&m,&frame,&cap,need);
                        if(rc!=EFS_OK){free(frame);return rc;}
                        continue;
                    }
                    if (m.nentries == 0) {
                        uint32_t need = EFS_WIRE_RAFT_HDR_LEN + 12u + ec;
                        uint8_t *big = malloc(need);
                        if (!big) {
                            free(frame);
                            return EFS_ERR_NOMEM;
                        }
                        rc = r->store->get(r->store_ctx, ni, &eterm,
                                           big + EFS_WIRE_RAFT_HDR_LEN + 12,
                                           &ec);
                        if (rc == EFS_ERR_NOT_FOUND) {
                            free(big);
                            free(frame);
                            return send_ae_behind(r, to, data_only, ni);
                        }
                        if (rc != EFS_OK) {
                            free(big);
                            free(frame);
                            return rc;
                        }
                        free(frame);
                        frame = big;
                        wr64(frame + EFS_WIRE_RAFT_HDR_LEN, eterm);
                        efs_store_be32(frame + EFS_WIRE_RAFT_HDR_LEN + 8, ec);
                        m.entries[0].term = eterm;
                        m.entries[0].clen = ec;
                        m.entries[0].cmd = big + EFS_WIRE_RAFT_HDR_LEN + 12;
                        m.nentries = 1;
                        off = need;
                    }
                    break;
                }
                if (rc == EFS_ERR_NOT_FOUND) {
                    free(frame);
                    return send_ae_behind(r, to, data_only, ni);
                }
                if (rc != EFS_OK) {
                    free(frame);
                    return rc;
                }
                wr64(frame + off, eterm);
                efs_store_be32(frame + off + 8, ec);
                m.entries[m.nentries].term = eterm;
                m.entries[m.nentries].clen = ec;
                m.entries[m.nentries].cmd = frame + off + 12;
                off += 12u + ec;
                m.nentries++;
            }
            if (m.nentries == 0) {
                free(frame);
                return EFS_ERR_PROTO;
            }
            m.wire = frame;
            m.wire_len = off;
        }
        }
    }
    rc = send_msg(r, &m);
    if (m.nentries) {
        if (rc == EFS_OK) r->peer_ae_sent[to]++;
        else if (rc == EFS_ERR_AGAIN) r->peer_ae_again[to]++;
        else r->peer_ae_err[to]++;
    }
    if (rc == EFS_OK) {
        if (m.nentries && BO_ON()) {
            enum efs_batch_counter why = !r->ae_inflight[to] ? BO_AE_INITIAL :
                r->ticks - r->ae_inflight_tick[to] >= (uint64_t)r->heartbeat_ticks ? BO_AE_TIMEOUT :
                r->ae_inflight[to] == ni && ni + m.nentries - 1 > r->ae_inflight_end[to] ? BO_AE_EXTEND : BO_AE_OTHER;
            BO_COUNT(why);
        }
        ae_inflight_set(r, to, m.nentries ? ni : 0,
                        m.nentries ? ni + m.nentries - 1 : m.prev_index);
    }
    free(m.wire);
    /* The entry is already in the leader log. A full outbox must not
     * fail the proposer's RPC, and must not mark a batch in flight
     * that the sender will never write. */
    if (rc == EFS_ERR_AGAIN)
        return EFS_OK;
    return rc;
}

static int broadcast_ae(struct efs_raft *r)
{
    int i, rc = EFS_OK;
    uint32_t mask = peer_mask(r);
    uint64_t hb = r->heartbeat_ticks;

    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
        if (i == r->id || !(mask & (1u << i)))
            continue;
        rc = send_ae(r, i, 0);
        /* One peer's compacted index must not skip the other peers'
         * heartbeats or fail a propose that already appended. */
        if (rc == EFS_ERR_NOT_FOUND)
            continue;
        if (rc != EFS_OK)
            return rc;
    }
    /* K256: the next broadcast comes when the oldest unanswered batch is a heartbeat interval old, not a whole
     * interval after this one: a batch sent a tick after a broadcast was resent two ticks late. */
    uint64_t wait = hb;
    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++)
        if (r->ae_inflight[i] && r->ticks - r->ae_inflight_tick[i] < hb && hb - (r->ticks - r->ae_inflight_tick[i]) < wait)
            wait = hb - (r->ticks - r->ae_inflight_tick[i]);
    r->hb_elapsed = (uint32_t)(hb - wait);
    return EFS_OK;
}

static int maybe_append_cold(struct efs_raft *r)
{
    uint8_t cmd[5];
    uint64_t ix = 0;
    int rc;

    if (r->role != EFS_RAFT_LEADER || !r->log_new)
        return EFS_OK;
    if (r->commit_index < r->joint_idx)
        return EFS_OK;
    if (r->cold_idx > r->joint_idx)
        return EFS_OK;
    cmd[0] = EFS_RAFT_CMD_COLD;
    efs_store_be32(cmd + 1, r->log_new);
    rc = append_local(r, r->current_term, cmd, 5, &ix);
    if (rc != EFS_OK)
        return rc;
    send_idx_cover(r, ix);
    return broadcast_ae(r);
}

/* Highest index both configs can already have a quorum for. Walking
 * from last_log re-reads every index a lagging match cannot cover. */
static uint64_t commit_ceiling(const struct efs_raft *r, uint64_t last_i)
{
    uint32_t sets[2];
    int ns = 0, s;
    uint64_t start = last_i;

    sets[ns++] = r->log_old;
    if (r->log_new)
        sets[ns++] = r->log_new;
    for (s = 0; s < ns; s++) {
        uint64_t m[EFS_RAFT_MAX_PEERS];
        int n = 0, i, need, a, b;

        need = popc(sets[s]) / 2 + 1;
        for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
            if ((sets[s] & (1u << i)) == 0)
                continue;
            if (r->ae_capped && i == r->id &&
                r->match_index[i] > r->durable_idx)
                m[n++] = r->durable_idx;
            else
                m[n++] = r->match_index[i];
        }
        if (n < need)
            return r->commit_index;
        for (a = 1; a < n; a++) {
            uint64_t v = m[a];
            b = a;
            while (b > 0 && m[b - 1] < v) {
                m[b] = m[b - 1];
                b--;
            }
            m[b] = v;
        }
        if (m[need - 1] < start)
            start = m[need - 1];
    }
    return start;
}

static int try_commit(struct efs_raft *r)
{
    uint64_t last_i = 0, last_t = 0, n, start;
    int rc;

    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    start = commit_ceiling(r, last_i);
    for (n = start; n > r->commit_index; n--) {
        uint64_t t = 0;
        unsigned bits = 0;
        int i;
        if (log_term(r, n, &t) != EFS_OK)
            break;
        if (t != r->current_term)
            break;
        for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
            /* Own match is set at append, before the fsync. Do not let
             * that vote commit an entry this process could still lose. */
            if (r->ae_capped && i == r->id && n > r->durable_idx)
                continue;
            if (r->match_index[i] >= n)
                bits |= 1u << i;
        }
        if (quorum_ok(r, bits)) {
            if (r->role != EFS_RAFT_LEADER)
                efs_telemetry_log(0, "raft: group=%u commit by non-leader role=%d term=%llu %llu->%llu "
                        "quorum=0x%x\n", r->group, r->role, (unsigned long long)r->current_term,
                        (unsigned long long)r->commit_index, (unsigned long long)n, bits);
            r->commit_index = n;
            r->last_commit_bits = bits;
            /* A write quorum is not request-scoped read authority. Keep a
             * pending round's application barrier current, but only its
             * correlated heartbeat responses can complete it. */
            if (r->read_in_flight == 1)
                r->read_index = n;
            break;
        }
    }
    rc = apply_committed(r);
    if (rc != EFS_OK)
        return rc;
    return maybe_append_cold(r);
}

static int become_leader(struct efs_raft *r)
{
    int i;
    uint64_t last_i = 0, last_t = 0;
    uint32_t mask;
    int rc;

    read_proof_forget(r);
    r->lead_tick = r->ticks;
    r->role = EFS_RAFT_LEADER;
    r->leader = r->id;
    r->read_in_flight = 0;
    r->read_index = 0;
    r->read_acks = 0;
    r->peer_ack_bits = 0;
    /* K475: an age from an earlier term says nothing about this one */
    memset(r->peer_ack_tick, 0, sizeof(r->peer_ack_tick));
    memset(r->peer_lag_tick, 0, sizeof(r->peer_lag_tick));
    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++)
        r->peer_heard_tick[i] = r->ticks; /* a new leader gets one full window */
    reset_election(r);
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    mask = peer_mask(r) | (1u << r->id);
    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
        if (!(mask & (1u << i)))
            continue;
        r->next_index[i] = last_i + 1;
        r->match_index[i] = (i == r->id) ? last_i : 0;
    }
    memset(r->snap_pending, 0, sizeof(r->snap_pending));
    memset(r->snap_peer_incl, 0, sizeof(r->snap_peer_incl));
    memset(r->snap_off, 0, sizeof(r->snap_off));
    memset(r->snap_importing, 0, sizeof(r->snap_importing));
    memset(r->snap_retry_tick, 0, sizeof(r->snap_retry_tick));
    memset(r->peer_refuses, 0, sizeof(r->peer_refuses));
    memset(r->refused_probe_tick, 0, sizeof(r->refused_probe_tick));
    memset(r->ae_inflight, 0, sizeof(r->ae_inflight));
    memset(r->ae_inflight_commit, 0, sizeof(r->ae_inflight_commit));
    memset(r->ae_inflight_end, 0, sizeof(r->ae_inflight_end));
    rc = append_local(r, r->current_term, NULL, 0, NULL);
    if (rc != EFS_OK)
        return rc;
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    r->match_index[r->id] = last_i;
    if (elect_note_ok(r))
        efs_telemetry_log(0, "raft: group=%u became leader term=%llu noop=%llu commit=%llu "
                "applied=%llu events=%llu skipped=%llu\n",
                r->group, (unsigned long long)r->current_term, (unsigned long long)last_i,
                (unsigned long long)r->commit_index, (unsigned long long)r->last_applied,
                (unsigned long long)r->elect_events, elect_note_skipped(r));
    send_idx_cover(r, last_i);
    if (solo(r)) {
        r->commit_index = last_i;
        apply_committed(r);
        return maybe_append_cold(r);
    }
    rc = maybe_append_cold(r);
    if (rc != EFS_OK)
        return rc;
    return broadcast_ae(r);
}

#define REJECT_LOG_TICKS 2000u

/* K22/W23: this replica cannot serve as leader now: its state machine is
 * at its watermark, or it cannot apply what is already committed (3/4 of
 * max_unapplied committed past last_applied). The uncommitted part of the
 * tail is not counted. Committing it needs a leader: after a leader loss
 * or a restart with a retained tail every voter may hold one, and a veto
 * on it left all voters followers with nothing sent (review S1, Oct 22).
 * Such a replica may campaign and lead; admission (leader_over_bound,
 * host_admit) still counts the whole tail, so recovery leadership commits
 * its no-op and the tail but admits no new work until they are applied. */
static int low_capacity(const struct efs_raft *r)
{
    if (r->pressure || r->apply_failed)
        return 1;
    if (!r->max_unapplied)
        return 0;
    return (r->commit_index > r->last_applied ? r->commit_index - r->last_applied : 0) >=
           r->max_unapplied / 4u * 3u;
}

/* K22/W23: an up-to-date log is not enough to lead; a replica that
 * cannot apply its committed log would refuse every proposal. Held before
 * pre-vote and before the election itself (a transfer's TimeoutNow
 * included). An uncommitted tail never holds: see low_capacity. */
static int capacity_hold(struct efs_raft *r)
{
    if (solo(r))
        return 0;
    /* Committed entries need no leader to apply. A follower retries a
     * refused apply only on a leader's message; with the leader gone, a
     * backlog that the state machine can now take would hold this replica
     * forever. Retry here, once per election timeout; a refusal leaves
     * the backlog for the next timeout. */
    if (low_capacity(r) && r->commit_index > r->last_applied)
        (void)apply_committed(r);
    if (!low_capacity(r))
        return 0;
    r->campaigns_held++;
    if (r->campaigns_held == 1 || r->ticks - r->capacity_log_tick >= REJECT_LOG_TICKS) {
        r->capacity_log_tick = r->ticks;
        efs_telemetry_log(0, "raft: group=%u election held: low capacity "
                "(pressure=%d applied=%llu commit=%llu held=%llu)\n", r->group,
                r->pressure, (unsigned long long)r->last_applied,
                (unsigned long long)r->commit_index,
                (unsigned long long)r->campaigns_held);
    }
    reset_election(r);
    return 1;
}

static int start_election(struct efs_raft *r)
{
    struct efs_raft_msg m;
    uint64_t last_i = 0, last_t = 0;
    int i, rc;

    if (!is_voter(r, r->id) || !r->allow_campaign || r->resync_requested) {
        reset_election(r);
        return EFS_OK;
    }
    if (capacity_hold(r))
        return EFS_OK;
    r->current_term++;
    r->voted_for = (int32_t)r->id;
    r->prevote_term = 0;
    read_proof_forget(r);
    r->role = EFS_RAFT_CANDIDATE;
    r->leader = -1;
    r->vote_bits = 1u << r->id;
    reset_election(r);
    rc = save_hard(r);
    if (rc != EFS_OK)
        return rc;
    if (solo(r))
        return become_leader(r);
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_VOTE_REQ;
    m.last_log_index = last_i;
    m.last_log_term = last_t;
    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
        if (i == r->id || !is_voter(r, i))
            continue;
        m.to = i;
        rc = send_msg(r, &m);
        if (rc == EFS_ERR_AGAIN)
            continue;
        if (rc != EFS_OK)
            return rc;
    }
    return EFS_OK;
}

static int on_vote_req(struct efs_raft *r, const struct efs_raft_msg *in)
{
    struct efs_raft_msg m;
    uint64_t last_i = 0, last_t = 0;
    int grant = 0;
    int rc;

    if (maybe_step_down(r, in->term) < 0) return EFS_ERR_IO;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_VOTE_REP;
    m.to = in->from;
    if (in->term < r->current_term || !is_voter(r, r->id)) {
        m.vote_granted = 0;
        return send_msg(r, &m);
    }
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    if ((r->voted_for == -1 || r->voted_for == in->from) &&
        (in->last_log_term > last_t ||
         (in->last_log_term == last_t && in->last_log_index >= last_i))) {
        grant = 1;
        r->voted_for = in->from;
        reset_election(r);
        rc = save_hard(r);
        if (rc != EFS_OK)
            return rc;
    }
    m.vote_granted = grant;
    if (elect_note_ok(r))
        efs_telemetry_log(0, "raft: group=%u vote %s for=%d term=%llu cand_last=%llu/%llu "
                "my_last=%llu/%llu voted_for=%d commit=%llu events=%llu skipped=%llu\n",
                r->group, grant ? "granted" : "refused", in->from,
                (unsigned long long)in->term, (unsigned long long)in->last_log_index,
                (unsigned long long)in->last_log_term, (unsigned long long)last_i,
                (unsigned long long)last_t, (int)r->voted_for,
                (unsigned long long)r->commit_index, (unsigned long long)r->elect_events,
                elect_note_skipped(r));
    return send_msg(r, &m);
}

/* K1/W145: restarts ran hundreds of elections per group. A node starts its
 * groups before its peers listen (or while they are still in their storage
 * inventory), and every election timeout raised its term by one: orcd-mini
 * n3 went from term 923 to 1120 in the 33 s before it listened, then
 * deposed the healthy leader on contact. Pre-vote: ask at term+1 without
 * persisting anything; only a quorum of grants starts a real election. */
static int start_prevote(struct efs_raft *r)
{
    struct efs_raft_msg m;
    uint64_t last_i = 0, last_t = 0;
    int i, rc;

    if (!is_voter(r, r->id) || !r->allow_campaign || r->resync_requested) {
        reset_election(r);
        return EFS_OK;
    }
    if (capacity_hold(r))
        return EFS_OK;
    read_proof_forget(r);
    set_follower(r);
    r->leader = -1;
    r->prevote_term = r->current_term + 1;
    r->prevote_bits = 1u << r->id;
    reset_election(r);
    if (quorum_ok(r, r->prevote_bits))
        return start_election(r);
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_PREVOTE_REQ;
    m.prev_term = r->prevote_term;
    m.last_log_index = last_i;
    m.last_log_term = last_t;
    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
        if (i == r->id || !is_voter(r, i))
            continue;
        m.to = i;
        rc = send_msg(r, &m);
        if (rc == EFS_ERR_AGAIN)
            continue;
        if (rc != EFS_OK)
            return rc;
    }
    return EFS_OK;
}

/* No term or vote change on either side. send_msg stamps current_term
 * into term, so the prospective term travels in prev_term both ways. */
static int on_prevote_req(struct efs_raft *r, const struct efs_raft_msg *in)
{
    struct efs_raft_msg m;
    uint64_t last_i = 0, last_t = 0, want = in->prev_term;
    int grant = 0, rc;

    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_PREVOTE_REP;
    m.to = in->from;
    m.prev_term = want;
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    /* A live leader (this node, or one heard from within the minimum
     * election timeout) refuses: the candidate is the one cut off. */
    int leader_live = r->role == EFS_RAFT_LEADER ||
        (r->leader >= 0 && r->election_elapsed < r->election_ticks);
    if (is_voter(r, r->id) && want > r->current_term && !leader_live &&
        (in->last_log_term > last_t ||
         (in->last_log_term == last_t && in->last_log_index >= last_i)))
        grant = 1;
    m.vote_granted = grant;
    if (elect_note_ok(r))
        efs_telemetry_log(0, "raft: group=%u prevote %s for=%d term=%llu cand_last=%llu/%llu "
                "my_last=%llu/%llu my_term=%llu leader=%d events=%llu skipped=%llu\n",
                r->group, grant ? "granted" : "refused", in->from,
                (unsigned long long)want, (unsigned long long)in->last_log_index,
                (unsigned long long)in->last_log_term, (unsigned long long)last_i,
                (unsigned long long)last_t, (unsigned long long)r->current_term,
                r->leader, (unsigned long long)r->elect_events, elect_note_skipped(r));
    return send_msg(r, &m);
}

static int on_prevote_rep(struct efs_raft *r, const struct efs_raft_msg *in)
{
    /* A refusal from a higher term: that term exists, so adopt it (as a
     * normal reply would) and stop pre-voting. A grant never moves terms. */
    if (!in->vote_granted && in->term > r->current_term)
        return maybe_step_down(r, in->term) < 0 ? EFS_ERR_IO : EFS_OK;
    if (!in->vote_granted || r->role != EFS_RAFT_FOLLOWER || r->leader != -1 ||
        !r->prevote_term || r->prevote_term != r->current_term + 1 ||
        in->prev_term != r->prevote_term)
        return EFS_OK;
    if (in->from >= 0 && in->from < EFS_RAFT_MAX_PEERS && is_voter(r, in->from))
        r->prevote_bits |= 1u << in->from;
    if (quorum_ok(r, r->prevote_bits))
        return start_election(r);
    return EFS_OK;
}

static int on_vote_rep(struct efs_raft *r, const struct efs_raft_msg *in)
{
    if (maybe_step_down(r, in->term) < 0) return EFS_ERR_IO;
    if (r->role != EFS_RAFT_CANDIDATE || in->term != r->current_term)
        return EFS_OK;
    if (in->vote_granted) {
        if (in->from >= 0 && in->from < EFS_RAFT_MAX_PEERS)
            r->vote_bits |= 1u << in->from;
        if (quorum_ok(r, r->vote_bits))
            return become_leader(r);
    }
    return EFS_OK;
}

/* W145: a follower that keeps refusing its leader must say so. One line
 * per REJECT_LOG_TICKS (10 s at 5 ms ticks), plus the running count. */
static void ae_reject_note(struct efs_raft *r, const struct efs_raft_msg *in,
                           uint64_t last_i, const char *why)
{
    r->ae_rejects_sent++;
    if (r->ae_rejects_sent != 1 &&
        r->ticks - r->ae_reject_log_tick < REJECT_LOG_TICKS)
        return;
    r->ae_reject_log_tick = r->ticks;
    efs_telemetry_log(0, "raft: group=%u rejecting AE from=%d term=%llu prev=%llu/%llu "
            "last=%llu commit=%llu why=%s rejects=%llu\n", r->group, in->from,
            (unsigned long long)in->term, (unsigned long long)in->prev_index,
            (unsigned long long)in->prev_term, (unsigned long long)last_i,
            (unsigned long long)r->commit_index, why,
            (unsigned long long)r->ae_rejects_sent);
}

/* A conflict at or below commit means this log disagrees with a committed
 * entry: refuse without a reply (EFS_ERR_PROTO), but never silently. */
static int ae_proto_drop(struct efs_raft *r, const struct efs_raft_msg *in,
                         uint64_t idx)
{
    if (r->resync_requested) {
        /* Operator asked to resync: ask for the leader's snapshot. A
         * rejection with match 0 sends next_index below the leader's log
         * floor, so its next send is InstallSnapshot. */
        struct efs_raft_msg m;

        memset(&m, 0, sizeof(m));
        m.type = EFS_RAFT_MSG_AE_REP;
        m.to = in->from;
        m.success = 0;
        m.match_index = 0;
        m.vote_granted = in->vote_granted;
        m.last_log_index = in->last_log_index;
        r->ae_rejects_sent++;
        if (r->ae_rejects_sent == 1 ||
            r->ticks - r->ae_reject_log_tick >= REJECT_LOG_TICKS) {
            r->ae_reject_log_tick = r->ticks;
            efs_telemetry_log(0, "raft: group=%u resync: conflict at index=%llu <= commit=%llu "
                    "from=%d; requesting InstallSnapshot (rejects=%llu)\n", r->group,
                    (unsigned long long)idx, (unsigned long long)r->commit_index,
                    in->from, (unsigned long long)r->ae_rejects_sent);
        }
        return send_msg(r, &m);
    }
    r->ae_proto_drops++;
    efs_telemetry_log(0, "raft: group=%u AE conflict at index=%llu <= commit=%llu "
            "from=%d term=%llu prev=%llu/%llu: refused without reply (drops=%llu)\n",
            r->group, (unsigned long long)idx, (unsigned long long)r->commit_index,
            in->from, (unsigned long long)in->term,
            (unsigned long long)in->prev_index, (unsigned long long)in->prev_term,
            (unsigned long long)r->ae_proto_drops);
    return EFS_ERR_PROTO;
}

/* K22/W23: entries this replica holds past last_applied, if its tail
 * were tail. */
static uint64_t unapplied_at(const struct efs_raft *r, uint64_t tail)
{
    return tail > r->last_applied ? tail - r->last_applied : 0;
}

/* Advisory on any successful reply: a full batch would not fit. */
static int follower_busy(struct efs_raft *r)
{
    uint64_t last_i = 0, last_t = 0;
    if (!r->max_unapplied || last_log(r, &last_i, &last_t) != EFS_OK)
        return 0;
    return unapplied_at(r, last_i) + EFS_RAFT_AE_MAX > r->max_unapplied;
}

/* K103: the zero-prefix leadership contact broadcast_read_probe sends: marked
 * vote_granted, no entries, no prefix, no commit. It proves only that the
 * sender leads this term and names no log position, so a snapshot cannot make
 * its prefix stale and it never asks for a rebase. The read-round context in
 * last_log_index is not part of the test: the leader stamps none once the
 * round has its quorum, and the follower's answer is the same either way. */
static int is_read_probe(const struct efs_raft_msg *in)
{
    return in->vote_granted == 1 && !in->nentries && !in->prev_index &&
           !in->prev_term && !in->leader_commit;
}

static int on_ae_req(struct efs_raft *r, const struct efs_raft_msg *in)
{
    struct efs_raft_msg m;
    uint64_t last_i = 0, last_t = 0, pt = 0;
    int rc;

    if (maybe_step_down(r, in->term) < 0) return EFS_ERR_IO;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_AE_REP;
    m.to = in->from;
    m.vote_granted = in->vote_granted; /* echo a commit probe */
    m.last_log_index = in->last_log_index; /* echo ReadIndex context */
    if (in->term < r->current_term) {
        m.success = 0;
        ae_reject_note(r, in, 0, "stale-term");
        return send_msg(r, &m);
    }
    read_proof_forget(r);
    set_follower(r);
    r->leader = in->from;
    reset_election(r);
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    if (r->resync_requested) {
        /* W130/K6: the operator ordered a resync — this replica's log is
         * untrusted even where it matches (a halted apply cannot replay
         * it). A match=0 rejection pulls the leader's next_index to 1;
         * the leader answers with its snapshot image (snap_want), which is
         * the only state transfer that heals the halted replica. */
        m.success = 0;
        m.match_index = 0;
        ae_reject_note(r, in, last_i, "resync-requested");
        return send_msg(r, &m);
    }
    /* A queued batch may predate an installed snapshot. In particular,
     * prev=0 always matches the virtual log origin, but its entries can
     * already be compacted. Appending that missing prefix would fail the
     * store's index check and permanently fence an otherwise healthy
     * replica. Ask the leader to rebase at the committed snapshot boundary;
     * do not import, append, truncate or apply anything from this request.
     * A zero-prefix read probe carries no entries and no commit (K103): there
     * is nothing to rebase, so it takes the success path below. */
    if (in->prev_index < r->snap_idx && !is_read_probe(in)) {
        m.success = 0;
        m.match_index = r->snap_idx;
        ae_reject_note(r, in, last_i, "prev-compacted");
        return send_msg(r, &m);
    }
    {
        static int ae_dbg[EFS_RAFT_MAX_PEERS];
        int *ctr = &ae_dbg[in->from >= 0 && in->from < EFS_RAFT_MAX_PEERS ? in->from : 0];
        (*ctr)++;
        if (getenv("EFS_RAFT_AE_DBG") && (*ctr <= 5 || *ctr % 1000 == 0))
            efs_telemetry_log(0, "AE_REQ from=%d prev_idx=%llu prev_term=%llu nent=%u my_last=%llu my_term=%llu in_term=%llu\n",
                    in->from, (unsigned long long)in->prev_index,
                    (unsigned long long)in->prev_term, in->nentries,
                    (unsigned long long)last_i, (unsigned long long)r->current_term,
                    (unsigned long long)in->term);
    }
    if (in->prev_index > last_i) {
        if (getenv("EFS_RAFT_AE_DBG"))
            efs_telemetry_log(0, "AE_REQ REJECT prev_idx=%llu > last_i=%llu\n",
                    (unsigned long long)in->prev_index, (unsigned long long)last_i);
        m.success = 0;
        /* W145 repair: while a resync is requested this log's tail is not
         * trusted; a hint at it would pull the leader out of its snapshot
         * transfer and back into the conflicting AppendEntries. */
        m.match_index = r->resync_requested ? 0 : last_i;
        ae_reject_note(r, in, last_i, "prev-beyond-log");
        return send_msg(r, &m);
    }
    rc = log_term(r, in->prev_index, &pt);
    if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND) {
        fence_storage(r);
        return rc;
    }
    if ((in->prev_index > 0 && rc != EFS_OK) || pt != in->prev_term) {
        int conflict_rc = rc;
        if (getenv("EFS_RAFT_AE_DBG"))
            efs_telemetry_log(0, "AE_REQ REJECT prev_term: pt=%llu in_prev_term=%llu rc=%d prev_idx=%llu\n",
                    (unsigned long long)pt, (unsigned long long)in->prev_term, rc,
                    (unsigned long long)in->prev_index);
        if (in->prev_index > r->snap_idx) {
            if (in->prev_index <= r->commit_index)
                return ae_proto_drop(r, in, in->prev_index);
            rc = r->store->truncate_from(r->store_ctx, in->prev_index);
            if (rc == EFS_OK) rc = reload_cfg_from_log(r);
            if (rc != EFS_OK) { fence_storage(r); return rc; }
            /* K601: entries at and above the cut are gone; a synced mark left above it would count this member's
             * own vote for entries it appends later and has not synced. */
            if (r->durable_idx >= in->prev_index)
                r->durable_idx = in->prev_index - 1;
        }
        m.success = 0;
        last_log(r, &last_i, &last_t);
        m.match_index = last_i;
        if (conflict_rc == EFS_OK && in->prev_index > r->snap_idx) {
            /* K1/W145 term hint: entries of the conflicting term pt below
             * prev_index are a deposed leader's tail as likely as not.
             * Hint below the whole uncommitted run of pt, so the leader
             * walks the tail back in one round trip instead of one index
             * per round trip. Entries at or below commit match the leader
             * (Log Matching), so the walk stops there. A hint below a
             * matching entry is safe: the leader resends it and the
             * duplicate is skipped. Only next_index uses the hint. */
            uint64_t h = last_i < in->prev_index - 1 ? last_i : in->prev_index - 1;
            uint64_t stop = r->commit_index > r->snap_idx ? r->commit_index : r->snap_idx;
            uint32_t steps = 0;

            while (h > stop && steps++ < 65536u) {
                uint64_t ht = 0;
                if (log_term(r, h, &ht) != EFS_OK || ht != pt)
                    break;
                h--;
            }
            m.match_index = h;
        }
        ae_reject_note(r, in, m.match_index,
                       conflict_rc == EFS_ERR_NOT_FOUND ? "prev-missing" : "prev-term");
        return send_msg(r, &m);
    }
    if (in->nentries && r->max_unapplied &&
        in->prev_index + (uint64_t)in->nentries > last_i &&
        unapplied_at(r, in->prev_index + (uint64_t)in->nentries) > r->max_unapplied) {
        /* K22/W23: taking this batch would hold more than max_unapplied
         * entries past last_applied. prev matched, so commit may advance
         * to it; apply what we can, then refuse the batch with a busy
         * hint. Nothing is appended or dropped: the leader resends from
         * prev_index+1 once a heartbeat reply clears busy. */
        if (in->leader_commit > r->commit_index && in->prev_index > r->commit_index)
            r->commit_index = in->leader_commit < in->prev_index ?
                              in->leader_commit : in->prev_index;
        rc = apply_committed(r);
        if (r->storage_failed) return rc;
        if (unapplied_at(r, in->prev_index + (uint64_t)in->nentries) > r->max_unapplied) {
            r->ae_busy_sent++;
            if (r->ae_busy_sent == 1 || r->ticks - r->busy_log_tick >= REJECT_LOG_TICKS) {
                r->busy_log_tick = r->ticks;
                efs_telemetry_log(0, "raft: group=%u AE busy: unapplied=%llu max=%llu "
                        "applied=%llu commit=%llu last=%llu busy_sent=%llu\n", r->group,
                        (unsigned long long)unapplied_at(r, last_i),
                        (unsigned long long)r->max_unapplied,
                        (unsigned long long)r->last_applied,
                        (unsigned long long)r->commit_index,
                        (unsigned long long)last_i,
                        (unsigned long long)r->ae_busy_sent);
            }
            m.success = 0;
            m.busy = 1;
            m.starved = r->listener_starved;
            m.match_index = in->prev_index;
            return send_msg(r, &m);
        }
    }
    if (in->nentries) {
        uint64_t idx = in->prev_index + 1;
        uint32_t i;
        int batch = in->nentries > 1 && r->store->batch_begin &&
                    r->store->batch_end;

        if (batch) {
            rc = r->store->batch_begin(r->store_ctx);
            if (rc != EFS_OK) { fence_storage(r); return rc; }
        }
        for (i = 0; i < in->nentries; i++, idx++) {
            uint64_t et = 0;
            rc = log_term(r, idx, &et);
            if (rc == EFS_OK && et == in->entries[i].term)
                /* Already have this entry (duplicate / overlapping batch):
                 * same index + same term ⇒ same command (Log Matching).
                 * Rewriting it costs a pwrite + fsync per entry — a
                 * duplicated 128-entry batch was ~30 ms of pump time under
                 * h->mu, which is how a behind follower fell over. */
                continue;
            if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND) {
                if (batch) (void)receive_store(r,RECEIVE_END,0,0,0,NULL,0);
                fence_storage(r);
                return rc;
            }
            if (rc == EFS_OK) {
                /* Conflict at idx: drop it and everything after, then take
                 * the leader's entry. (Same rule as the single-entry path,
                 * applied per batched entry.) */
                if (idx <= r->commit_index) {
                    if (batch) (void)receive_store(r,RECEIVE_END,0,0,0,NULL,0);
                    return ae_proto_drop(r, in, idx);
                }
                rc = receive_store(r,RECEIVE_TRUNCATE,idx,0,0,NULL,0);
                if (rc == EFS_OK) rc = reload_cfg_from_log(r);
                if (rc == EFS_OK && r->durable_idx >= idx) /* K601: as at the previous-term mismatch above */
                    r->durable_idx = idx - 1;
                if (rc != EFS_OK) {
                    if (batch) (void)receive_store(r,RECEIVE_END,0,0,0,NULL,0);
                    fence_storage(r);
                    return rc;
                }
            }
            rc = receive_store(r,RECEIVE_APPEND,idx,in->entries[i].term,0,
                               in->entries[i].cmd,in->entries[i].clen);
            if (rc != EFS_OK) {
                if (getenv("EFS_RAFT_AE_DBG"))
                    efs_telemetry_log(0, "AE_REQ APPEND FAIL idx=%llu i=%u rc=%d\n",
                            (unsigned long long)idx, i, rc);
                if (batch)
                    (void)receive_store(r,RECEIVE_END,0,0,0,NULL,0);
                fence_storage(r);
                return rc;
            }
            install_log_cfg(r, in->entries[i].cmd, in->entries[i].clen, idx);
        }
        if (batch) {
            rc = receive_store(r,RECEIVE_END,0,0,0,NULL,0);
            if (rc != EFS_OK) { fence_storage(r); return rc; }
        }
        rc = last_log(r, &last_i, &last_t);
        if (rc != EFS_OK) { fence_storage(r); return rc; }
        if (getenv("EFS_RAFT_AE_DBG"))
            efs_telemetry_log(0, "AE_REQ ACCEPT nent=%u new_last=%llu\n",
                    in->nentries, (unsigned long long)last_i);
    }
    if (in->leader_commit > r->commit_index) {
        /* A probe may match only an old prefix while our uncommitted tail
         * differs from the leader. Never apply beyond this request's proof. */
        uint64_t cap = in->prev_index + (uint64_t)in->nentries;
        if (cap > r->commit_index) {
            r->commit_index = in->leader_commit < cap ? in->leader_commit : cap;
        }
    }
    /* A transient state-machine failure leaves last_applied behind commit.
     * Retry even when this heartbeat proves the same committed prefix;
     * otherwise a quiet follower can remain unreadable until a new write.
     * Batched receives still defer apply until their log durability barrier. */
    rc = apply_committed(r);
    if (r->storage_failed) return rc;
    m.success = 1;
    /* prev matched, and every entry in this request is in the log.
     * last_i can still sit past that: an uncommitted tail this request
     * did not replace. Reporting last_i made the leader count those
     * entries as replicated, then commit its own entry at that index
     * on a follower that truncated it on the next heartbeat (Sep 30,
     * group 0 index 437638). A rejection still carries last_i, which
     * is the hint for next_index. */
    m.match_index = in->prev_index + (uint64_t)in->nentries;
    m.busy = follower_busy(r);
    m.starved = r->listener_starved;
    return send_msg(r, &m);
}

/* K399 contact: a reply counts only from a current voter (both sets in a joint change) at its
 * current incarnation. Delayed duplicates are not rejected: no reply type echoes a send
 * window, so a same-term duplicate from a current voter still counts (stated limit). */
static void heard_stamp(struct efs_raft *r, const struct efs_raft_msg *in)
{
    if (in->from < 0 || in->from >= EFS_RAFT_MAX_PEERS || !is_voter(r, in->from))
        return;
    if (in->term != r->current_term)
        return; /* a delayed reply from an older term proves nothing about now */
    if ((in->boot_id ? in->boot_id : 1) != r->peer_boot[in->from])
        return;
    r->peer_heard_tick[in->from] = r->ticks;
}

static int on_ae_rep(struct efs_raft *r, const struct efs_raft_msg *in)
{
    if (maybe_step_down(r, in->term) < 0) return EFS_ERR_IO;
    if (r->role != EFS_RAFT_LEADER || in->term != r->current_term)
        return EFS_OK;
    if (in->from < 0 || in->from >= EFS_RAFT_MAX_PEERS)
        return EFS_OK;
    r->peer_reply_seq[in->from] = ++r->reply_seq;
    heard_stamp(r, in); /* refusals count: the link works */
    r->peer_refuses[in->from] = in->refuses_image;
    /* A commit probe echoes vote_granted. Clearing inflight here would
     * forget an entry batch that is still unanswered. */
    if (!in->vote_granted) {
        int peer = in->from;
        uint64_t first = r->ae_inflight[peer], end = r->ae_inflight_end[peer];
        if (in->success && r->ae_inflight[in->from])
            BO_COUNT(in->match_index < r->ae_inflight_end[in->from] ? BO_REPLY_PARTIAL : BO_REPLY_COVERED);
        /* A late success may cover none or only part of a newer batch.
         * Keep its unconfirmed suffix, original send tick and commit
         * context. Snapshot chunks and behind-floor probes are not data
         * batches. Only the usual reply processing below advances match. */
        if (!r->preserve_ack_window || !in->success || !first)
            r->ae_inflight[peer] = 0;
        else if (in->match_index < first)
            BO_COUNT(BO_ACK_OLDER_WINDOW);
        else if (in->match_index < end && end != UINT64_MAX &&
                 !r->snap_pending[peer] && first >= efs_raft_log_floor(r))
            r->ae_inflight[peer] = in->match_index + 1;
        else
            r->ae_inflight[peer] = 0;
    }
    if (in->success) {
        uint64_t prev_commit = r->commit_index;
        /* K22: busy advisory holds entries back for two heartbeats; a
         * reply without it releases them at once. */
        if (in->busy) {
            r->peer_busy[in->from]++;
            r->peer_busy_until[in->from] = r->ticks + 2u * (uint64_t)r->heartbeat_ticks;
        } else {
            r->peer_busy_until[in->from] = 0;
        }
        r->peer_ack_bits |= 1u << in->from;
        r->peer_ack_tick[in->from] = r->ticks;
        r->peer_starved_until[in->from] = in->starved ? r->ticks + 2u * (uint64_t)r->heartbeat_ticks : 0;
        uint64_t old_match = r->match_index[in->from];
        if (in->match_index > r->match_index[in->from])
            r->match_index[in->from] = in->match_index;
        /* K1/W145: a success proves the log through match_index and says
         * nothing past it. A commit or read probe right after an election
         * goes out with prev_index 0 (no window sent yet), so its reply
         * carries match 0. Setting next_index = match + 1 then dropped it
         * to 1, below the log floor, and the next send was an
         * InstallSnapshot: orcd-mini n1 shipped a 4.7 GB image to n2, a
         * follower 12 entries behind. Only a rejection lowers next_index. */
        if (r->next_index[in->from] < r->match_index[in->from] + 1)
            r->next_index[in->from] = r->match_index[in->from] + 1;
        if (r->read_in_flight == 1 && in->last_log_index == r->read_round &&
            is_voter(r, in->from))
            r->read_acks |= 1u << in->from;
        /* Queue the next batch before apply. The sender thread writes
         * it while apply still holds the lock, so the round trip
         * overlaps the apply. send_ae will not start a second batch
         * while this one is in flight. A probe ack that proves nothing new
         * (K103: every read round's contact, which is a vote_granted echo
         * with no progress) ships nothing: batches go out on the replies,
         * proposals and heartbeats that own them. */
        if (!(in->vote_granted && in->match_index <= old_match) &&
            r->next_index[in->from] <= r->match_index[r->id])
            (void)send_ae(r, in->from, 1);
        try_commit(r);
        apply_committed(r);
        if (r->role != EFS_RAFT_LEADER)
            return EFS_OK; /* K545: a failed apply read ended the lead: send nothing as a leader */
        if (r->commit_index != prev_commit) {
            /* Commit advanced: push the new commit index to every peer NOW.
             * A follower's local apply (and anyone waiting on it, e.g. a
             * client op that landed on that follower) would otherwise stall
             * until the next scheduled heartbeat. */
            broadcast_ae(r);
            return EFS_OK;
        }
        /* The second acker of an already committed entry: the push above
         * went out when the first ack committed it, as a probe whose
         * prev_index was this peer's match at the time, below the entry,
         * so the follower capped its commit there (on_ae_req: never past
         * this request's proof). Only the 50 ms heartbeat then carried
         * the commit, and a forwarded command waiting on this follower's
         * apply sat in apply-sleep for it: mkdir p50 220-520 ms with the
         * two metadata leaders on different nodes, 7 ms with both on one
         * (Nov 4, node9900). This probe's prev_index is the new match. A
         * follower catching up through committed entries gets one empty
         * frame per batch ack as well, beside the data-only send above. */
        if (in->match_index > old_match && r->commit_index > old_match)
            return send_commit_probe(r, in->from);
        return EFS_OK;
    }
    /* Rejection: the follower's reply carries match_index = its last log
     * index (after any conflict truncation). Jump straight there instead of
     * decrementing one index per round trip — a fresh/rejoined follower
     * catching up a long log would otherwise need one RTT per index, and at
     * the heartbeat-gated rate that is minutes of the follower being
     * unusable for quorum reads. match_index is 0 for a term rejection,
     * which safely restarts from index 1.
     * A commit probe sets vote_granted so its reply does not clear
     * ae_inflight on the success path. A rejection must still clear it:
     * the follower does not have the outstanding batch, and leaving
     * inflight set held the resend until the next heartbeat (apply sat
     * one index behind for 50 ms; the wire ACK was ~10 us). */
    r->ae_inflight[in->from] = 0;
    if (in->starved) /* a rejection that predates the flag says nothing: only a success reply clears the mark */
        r->peer_starved_until[in->from] = r->ticks + 2u * (uint64_t)r->heartbeat_ticks;
    if (in->busy) {
        /* K22/W23: the follower is at its unapplied bound and appended
         * nothing. Resend from its proven prefix after it drains; until
         * then it gets heartbeats (commit/apply) only. Not a log
         * rejection: next_index moves only to the proven prefix. */
        r->peer_busy[in->from]++;
        r->peer_busy_until[in->from] = r->ticks + 2u * (uint64_t)r->heartbeat_ticks;
        if (in->match_index + 1 < r->next_index[in->from] &&
            in->match_index >= r->match_index[in->from])
            r->next_index[in->from] = in->match_index + 1;
        return EFS_OK;
    }
    r->peer_rejects[in->from]++;
    r->peer_reject_hint[in->from] = in->match_index;
    if (r->peer_rejects[in->from] == 1 ||
        r->ticks - r->peer_reject_log_tick[in->from] >= REJECT_LOG_TICKS) {
        r->peer_reject_log_tick[in->from] = r->ticks;
        efs_telemetry_log(0, "raft: group=%u AE rejected by peer=%d hint=%llu "
                "next=%llu match=%llu rejects=%llu\n", r->group, in->from,
                (unsigned long long)in->match_index,
                (unsigned long long)r->next_index[in->from],
                (unsigned long long)r->match_index[in->from],
                (unsigned long long)r->peer_rejects[in->from]);
    }
    {
        uint64_t ni = in->match_index + 1, last_i = 0, last_t = 0;
        last_log(r, &last_i, &last_t);
        if (ni > last_i + 1)
            ni = last_i + 1;
        if (ni < 1)
            ni = 1;
        r->next_index[in->from] = ni;
        /* K545: a member that takes no image would refuse the next probe too; the heartbeat asks again. */
        if (r->peer_refuses[in->from] && ni <= r->snap_idx)
            return EFS_OK;
        /* A zero-prefix rejection can be either a fresh empty follower or
         * an operator resync whose log cannot be trusted. A replacement
         * leader has match_index==0 for both: requiring earlier success
         * stranded a resync forever after an election. A valid image is
         * suitable for both cases. Request export outside the byte cadence
         * and send an available image; unavailable exports retain the
         * normal retry/log path. Success replies and capacity BUSY returned
         * above and never trigger this branch. A zero-prefix read probe is
         * answered with a success even by a compacted follower (K103), so
         * its reply never reaches here either; a commit probe with a
         * compacted prefix still can and still rebases the leader. */
        if (ni <= 1) {
            if (r->snap_idx < r->last_applied)
                r->snap_want = 1;
            if (r->snap_idx > 0 &&
                send_snap(r, in->from) == EFS_OK)
                return EFS_OK;
        }
    }
    return send_ae(r, in->from, 0);
}

static int snap_reject(struct efs_raft *r, struct efs_raft_msg *m,
                       uint64_t last_i)
{
    r->rx_off = 0;
    m->success = 0;
    m->vote_granted = 0;
    m->match_index = last_i;
    return send_msg(r, m);
}

static int snap_installed(struct efs_raft *r, struct efs_raft_msg *m,
                          uint64_t incl, uint64_t incl_t, uint32_t cfg_old,
                          uint32_t cfg_new, int take_cfg)
{
    uint64_t last_i = 0, last_t = 0;
    int rc;

    /* K545: an import running when the store failed finishes here; a later good apply must not end the state. */
    if (r->apply_failed == APPLY_IO && !r->apply_lost) {
        r->apply_lost = 1;
        efs_telemetry_log(0, "raft: group=%u snapshot image at index=%llu installed over a failing store; this member "
                "stays out until it is rebuilt: efsd --rebuild-kv STORAGE\n", r->group, (unsigned long long)incl);
    }
    /* Persist membership before save_snap may discard its log entries. */
    if (take_cfg) {
        __atomic_store_n(&r->app_old, cfg_old, __ATOMIC_RELEASE);
        __atomic_store_n(&r->app_new, cfg_new, __ATOMIC_RELEASE);
    }
    /* The install is durable when this returns: a host deletes its durable
     * import mark right after, and that delete must never reach disk before
     * this record. The batch scope syncs even while another thread holds
     * the shared raft-disk sync hold, which save_snap alone would skip. */
    int bracket = r->store->batch_begin && r->store->batch_end;
    if (bracket) {
        rc = r->store->batch_begin(r->store_ctx);
        if (rc != EFS_OK) { fence_storage(r); return rc; }
    }
    rc = save_cfg(r);
    if (rc == EFS_OK)
        rc = r->store->save_snap(r->store_ctx, incl, incl_t);
    if (bracket) {
        int ended = r->store->batch_end(r->store_ctx);
        if (rc == EFS_OK) rc = ended;
    }
    if (rc != EFS_OK) {
        fence_storage(r);
        return rc;
    }
    if (take_cfg) {
        read_proof_forget(r);
        r->read_in_flight = 0;
        if (r->resync_requested)
            efs_telemetry_log(0, "raft: group=%u resync: installed snapshot incl=%llu/%llu "
                    "(applied was %llu)\n", r->group, (unsigned long long)incl,
                    (unsigned long long)incl_t, (unsigned long long)r->last_applied);
        r->resync_requested = 0;
        /* K127: a rollback (image below applied) also drops commit to incl.
         * The log after incl is this member's own, not yet proven against
         * the leader's: AppendEntries proves it again (a conflict above the
         * commit truncates normally) and re-raises commit. */
        int rolled_back = incl < r->last_applied;
        r->last_applied = incl;
        if (rolled_back && r->commit_index > incl)
            r->commit_index = incl;
        r->log_old = cfg_old; __atomic_store_n(&r->app_old, r->log_old, __ATOMIC_RELEASE);
        r->log_new = cfg_new; __atomic_store_n(&r->app_new, r->log_new, __ATOMIC_RELEASE);
    }
    r->snap_idx = incl;
    r->snap_term = incl_t;
    r->rx_off = 0;
    if (r->commit_index < r->last_applied)
        r->commit_index = r->last_applied;
    if (m->leader_commit > r->commit_index) {
        /* W145: a snapshot proves its own last index, nothing after it.
         * Entries this log keeps past incl may be a deposed leader's
         * unreplicated tail; committing up to our own last_i applied one
         * on orcd-mini n2 (group 2, index 30929219, term 62 vs the
         * cluster's 63) and wedged it for good. AppendEntries proves the
         * tail before it commits. */
        uint64_t cap = m->leader_commit < incl ? m->leader_commit : incl;

        last_log(r, &last_i, &last_t);
        if (cap > last_i)
            cap = last_i;
        if (cap > r->commit_index)
            r->commit_index = cap;
        if (r->commit_index < r->last_applied)
            r->commit_index = r->last_applied;
        apply_committed(r);
    }
    rc = reload_cfg_from_log(r);
    if (rc != EFS_OK) {
        fence_storage(r);
        return rc;
    }
    if (r->storage_failed) return EFS_ERR_IO;
    if (getenv("EFS_RAFT_DBG"))
        efs_telemetry_log(0, "raft[%u]: on_snap_req INSTALLED incl=%llu\n",
                r->group, (unsigned long long)incl);
    m->success = 1;
    m->vote_granted = 1;
    m->match_index = incl;
    m->prev_index = r->rx_off;
    if (m->to < 0) /* efs_raft_snap_imported with no known leader: nobody to ack */
        return EFS_OK;
    return send_msg(r, m);
}

static int on_snap_req(struct efs_raft *r, const struct efs_raft_msg *in)
{
    struct efs_raft_msg m;
    uint64_t last_i = 0, last_t = 0, incl, incl_t, offset;
    const uint8_t *pay = NULL, *user = NULL;
    uint32_t plen = 0, ulen = 0;
    uint32_t new_old = 0, new_new = 0;
    int done, rc;

    if (maybe_step_down(r, in->term) < 0) return EFS_ERR_IO;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_SNAP_REP;
    m.to = in->from;
    m.leader_commit = in->leader_commit;
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    if (in->term < r->current_term) {
        m.success = 0;
        m.match_index = last_i;
        return send_msg(r, &m);
    }
    read_proof_forget(r);
    set_follower(r);
    r->leader = in->from;
    reset_election(r);
    incl = in->last_log_index;
    incl_t = in->last_log_term;
    offset = in->prev_index;
    done = in->success ? 1 : 0;
    if (in->nentries >= 1) {
        pay = in->entries[0].cmd;
        plen = in->entries[0].clen;
    }
    if (getenv("EFS_RAFT_DBG"))
        efs_telemetry_log(0, "raft[%u]: on_snap_req from=%d incl=%llu off=%llu "
                "done=%d plen=%u my_applied=%llu my_snap=%llu\n",
                r->group, in->from, (unsigned long long)incl,
                (unsigned long long)offset, done, plen,
                (unsigned long long)r->last_applied,
                (unsigned long long)r->snap_idx);
    /* K127: a member that asked for a resync distrusts its store at every
     * index up to its applied one. An image in [snap_idx, applied] is the
     * repair: the host rewrites the store to the state at incl (the same for
     * every replica), the install sets last_applied to incl and keeps the
     * log after it, which the member then replays. Below snap_idx the log
     * has a gap (the store never moves its snapshot back), so such an image
     * stays unseen. A member with no request never takes this path: its
     * applied index only moves forward. */
    int repair = r->resync_requested && incl >= r->snap_idx &&
                 incl <= r->last_applied;
    if (incl == 0 || incl < r->snap_idx ||
        (!repair && incl <= r->last_applied && incl <= r->snap_idx)) {
        m.success = 1;
        m.vote_granted = 1;
        m.match_index = r->snap_idx ? r->snap_idx : last_i;
        return send_msg(r, &m);
    }
    /* Already applied through incl: truncate, do not import an older
     * image over a newer KV. */
    if (!repair && r->last_applied >= incl) {
        /* The record names rows this member applied; they may not be durable yet. */
        if (r->snap_barrier && (rc = r->snap_barrier(r->app)) != EFS_OK)
            return rc;
        return snap_installed(r, &m, incl, incl_t, 0, 0, 0);
    }
    if (offset == 0) {
        if (plen < 8 || !pay || !r->snap_chunk)
            return snap_reject(r, &m, last_i);
        if (!efs_raft_voters_valid(efs_load_be32(pay)) ||
            (efs_load_be32(pay + 4) && !efs_raft_voters_valid(efs_load_be32(pay + 4))))
            return snap_reject(r, &m, last_i);
        new_old = efs_load_be32(pay);
        new_new = efs_load_be32(pay + 4);
        user = pay + 8;
        ulen = plen - 8;
    } else {
        if (incl != r->rx_incl || incl_t != r->rx_term)
            return snap_reject(r, &m, last_i);
        user = pay;
        ulen = plen;
        if (offset + ulen == r->rx_off) {
            m.success = 1;
            m.prev_index = r->rx_off;
            return send_msg(r, &m);
        }
        if (offset != r->rx_off)
            return snap_reject(r, &m, last_i);
    }
    rc = r->snap_chunk(r->app, incl, incl_t, offset, user, ulen, done);
    r->image_refused = rc == EFS_ERR_STORE;
    if (rc == EFS_ERR_AGAIN || rc == EFS_ERR_STORE) {
        /* The host kept nothing of this chunk: chunk 0 while another image is still importing (the leader retries;
         * rx_* and imp_* stay with the image that is running), or a store that takes no image (the reply says so). */
        m.success = 1;
        m.vote_granted = 0;
        m.prev_index = offset;
        return send_msg(r, &m);
    }
    if (offset == 0) {
        /* The host did not refuse chunk 0: this is the image now. */
        r->rx_incl = incl;
        r->rx_term = incl_t;
        r->rx_off = 0;
        r->rx_old = new_old;
        r->rx_new = new_new;
    }
    if (rc == EFS_ERR_BUSY) {
        /* Chunk is on disk; the KV diff is still running off this thread.
         * Ack this same offset so the leader retries it. snap_reject would
         * clear rx_off and the next chunk would restart from byte 0. */
        if (done) {
            r->imp_incl = incl;
            r->imp_term = incl_t;
            r->imp_old = r->rx_old;
            r->imp_new = r->rx_new;
        }
        m.success = 1;
        m.vote_granted = 0;
        m.prev_index = offset;
        return send_msg(r, &m);
    }
    if (rc != EFS_OK) {
        if (getenv("EFS_RAFT_DBG"))
            efs_telemetry_log(0, "raft[%u]: on_snap_req chunk rc=%d incl=%llu "
                    "off=%llu\n", r->group, rc, (unsigned long long)incl,
                    (unsigned long long)offset);
        return snap_reject(r, &m, last_i);
    }
    r->rx_off = offset + ulen;
    if (!done) {
        m.success = 1;
        m.vote_granted = 0;
        m.prev_index = r->rx_off;
        return send_msg(r, &m);
    }
    return snap_installed(r, &m, incl, incl_t, r->rx_old, r->rx_new, 1);
}

/* The host finished importing the image whose closing chunk it answered BUSY,
 * after the leader stopped retrying that chunk (it moved on to a newer image
 * the host refused meanwhile). Installing an older complete image is valid:
 * the member's state becomes exactly the state at incl, and the log after it
 * (or a newer snapshot) follows. Applies were blocked during the import, so
 * last_applied is at most incl (at or above it only while a resync is
 * pending: K127, the install then rolls last_applied back to incl).
 * The ack goes to the current leader. */
int efs_raft_snap_imported(struct efs_raft *r, uint64_t incl, uint64_t term)
{
    struct efs_raft_msg m;
    int rc, to;

    if (!r || r->role == EFS_RAFT_LEADER || incl == 0 || incl != r->imp_incl ||
        term != r->imp_term || incl < r->snap_idx ||
        (incl <= r->last_applied && !r->resync_requested))
        return EFS_ERR_INVAL;
    memset(&m, 0, sizeof(m));
    m.type = EFS_RAFT_MSG_SNAP_REP;
    m.to = -1; /* snap_installed installs and sends nothing */
    to = r->leader;
    r->imp_incl = 0;
    rc = snap_installed(r, &m, incl, term, r->imp_old, r->imp_new, 1);
    /* The result is the install, not the ack: a lost ack is retried by the
     * leader's next InstallSnapshot, which finds the image already applied. */
    if (rc == EFS_OK && to >= 0) {
        m.to = to;
        (void)send_msg(r, &m);
    }
    return rc;
}

/* The host dropped the queued image (incl, term) without importing it: forget
 * the record so a later image is handled as a fresh one. */
void efs_raft_snap_import_drop(struct efs_raft *r, uint64_t incl, uint64_t term)
{
    if (r && incl && r->imp_incl == incl && r->imp_term == term)
        r->imp_incl = 0;
}

static int on_snap_rep(struct efs_raft *r, const struct efs_raft_msg *in)
{
    int rc;

    if (maybe_step_down(r, in->term) < 0) return EFS_ERR_IO;
    if (r->role != EFS_RAFT_LEADER || in->term != r->current_term)
        return EFS_OK;
    if (in->from < 0 || in->from >= EFS_RAFT_MAX_PEERS)
        return EFS_OK;
    heard_stamp(r, in);
    /* K653: a reply to an image is an answer too; ack_age (the silent-voter log) counted only append and read replies.
     * It counts for K106 as well, or a starved leader waits for an append reply that an image holds back. A member
     * that takes an image is no transfer target (match_index), so its missing starved bit is never used. */
    if ((in->boot_id ? in->boot_id : 1) == r->peer_boot[in->from]) {
        r->peer_ack_bits |= 1u << in->from;
        r->peer_ack_tick[in->from] = r->ticks;
        r->peer_reply_seq[in->from] = ++r->reply_seq;
    }
    r->peer_refuses[in->from] = in->refuses_image;
    r->ae_inflight[in->from] = 0;
    if (!in->success) {
        if (getenv("EFS_RAFT_DBG"))
            efs_telemetry_log(0, "raft[%u]: on_snap_rep REJECT from=%d match=%llu "
                    "snap_idx=%llu\n", r->group, in->from,
                    (unsigned long long)in->match_index,
                    (unsigned long long)r->snap_idx);
        r->snap_off[in->from] = 0;
        r->snap_importing[in->from] = 0;
        r->snap_retry_tick[in->from] = 0;
        if (r->snap_idx)
            r->next_index[in->from] = r->snap_idx;
        return EFS_OK;
    }
    if (!in->vote_granted) {
        /* Same offset: the follower is still importing. One chunk is
         * already in flight; the next heartbeat retries. Propose wakes
         * must not pread the chunk again. */
        if (in->prev_index == r->snap_off[in->from]) {
            uint32_t hb = r->heartbeat_ticks ? r->heartbeat_ticks : 1;

            r->snap_retry_tick[in->from] = r->ticks + hb;
            /* bytes are not owed while it imports: each such reply is progress */
            r->snap_importing[in->from] = 1;
            r->peer_lag_tick[in->from] = r->ticks;
            return EFS_OK;
        }
        r->snap_retry_tick[in->from] = 0;
        r->snap_off[in->from] = in->prev_index;
        r->snap_importing[in->from] = 0;
        rc = send_snap(r, in->from);
        if (rc == EFS_ERR_AGAIN)
            return EFS_OK;
        return rc;
    }
    /* A delayed ACK for an older image cannot release a newer import. */
    if (r->snap_pending[in->from] &&
        in->match_index < r->snap_peer_incl[in->from])
        return EFS_OK;
    r->snap_pending[in->from] = 0;
    r->snap_importing[in->from] = 0;
    if (in->match_index > r->match_index[in->from])
        r->match_index[in->from] = in->match_index;
    r->next_index[in->from] = r->match_index[in->from] + 1;
    r->snap_off[in->from] = 0;
    r->snap_retry_tick[in->from] = 0;
    try_commit(r);
    apply_committed(r);
    if (r->role != EFS_RAFT_LEADER)
        return EFS_OK;
    if (r->next_index[in->from] <= r->match_index[r->id])
        return send_ae(r, in->from, 0);
    return EFS_OK;
}


struct efs_raft *efs_raft_new(const struct efs_raft_cfg *cfg)
{
    struct efs_raft *r;
    uint32_t voters;
    int rc;

    efs_batch_obs_init();
    if (!cfg || !cfg->store || cfg->n < 1 || cfg->n > EFS_RAFT_MAX_PEERS)
        return NULL;
    if (cfg->id < 0 || cfg->id >= EFS_RAFT_MAX_PEERS)
        return NULL;
    if (!cfg->store->save_hard || !cfg->send)
        return NULL;
    voters = cfg->voters ? cfg->voters : ((1u << cfg->n) - 1);
    if (!efs_raft_voters_valid(voters))
        return NULL;
    r = calloc(1, sizeof(*r));
    if (!r)
        return NULL;
    r->id = cfg->id;
    r->group = cfg->group;
    r->boot_id = cfg->boot_id ? cfg->boot_id : 1;
    read_proof_forget(r);
    set_follower(r);
    r->leader = -1;
    r->voted_for = -1;
    r->log_old = voters; __atomic_store_n(&r->app_old, voters, __ATOMIC_RELEASE);
    r->election_ticks = cfg->election_ticks ? cfg->election_ticks : 10;
    r->heartbeat_ticks = cfg->heartbeat_ticks ? cfg->heartbeat_ticks : 1;
    r->rng = cfg->rng_seed;
    if (!r->rng)
        r->rng = 0x9e3779b97f4a7c15ULL ^
                 ((uint64_t)(r->id + 1) * 0x100000001b3ULL) ^
                 r->boot_id ^ ((uint64_t)r->group << 48);
    reset_election(r);
    r->store = cfg->store;
    r->store_ctx = cfg->store_ctx ? cfg->store_ctx : cfg->store;
    r->send = cfg->send;
    r->send_ready = cfg->send_ready;
    r->retract = cfg->retract;
    r->recv_persist = cfg->recv_persist;
    r->preserve_ack_window = cfg->preserve_ack_window;
    r->elect_log_all = cfg->elect_log_all;
    r->net = cfg->net;
    r->apply = cfg->apply;
    r->app = cfg->app;
    r->snap_open = cfg->snap_open;
    r->snap_read = cfg->snap_read;
    r->snap_close = cfg->snap_close;
    r->snap_chunk = cfg->snap_chunk;
    r->snap_barrier = cfg->snap_barrier;
    r->snap_chunk_bytes = cfg->snap_chunk_bytes;
    rc = r->store->load_hard(r->store_ctx, &r->current_term, &r->voted_for);
    if (rc != EFS_OK) {
        free(r);
        return NULL;
    }
    if (r->store->load_snap) {
        rc = r->store->load_snap(r->store_ctx, &r->snap_idx, &r->snap_term);
        if (rc != EFS_OK) {
            free(r);
            return NULL;
        }
    }
    if (r->store->load_cfg) {
        uint32_t o = 0, n = 0;
        rc = r->store->load_cfg(r->store_ctx, &o, &n);
        if (rc == EFS_OK) {
            if (!efs_raft_voters_valid(o) ||
                (n && !efs_raft_voters_valid(n))) {
                free(r);
                return NULL;
            }
            r->log_old = o; __atomic_store_n(&r->app_old, r->log_old, __ATOMIC_RELEASE);
            r->log_new = n; __atomic_store_n(&r->app_new, r->log_new, __ATOMIC_RELEASE);
        } else if (rc != EFS_ERR_NOT_FOUND) {
            free(r);
            return NULL;
        }
    }
    r->allow_campaign = 1;
    r->last_applied = r->snap_idx;
    r->commit_index = r->snap_idx;
    if (reload_cfg_from_log(r) != EFS_OK) {
        free(r);
        return NULL;
    }
    return r;
}

void efs_raft_free(struct efs_raft *r)
{
    if (!r)
        return;
    if (r->snap_handle && r->snap_close)
        r->snap_close(r->snap_handle);
    free(r);
}

/* Explicit wall-clock liveness, independent of delayed logical tick calls.
 * Use the already validated acknowledged prefix without resending the
 * outstanding data window or inventing replication/durability authority.
 * Replies and follower commit catch-up retain ordinary receive validation. */
int efs_raft_beat(struct efs_raft *r, int to, struct efs_raft_msg *m)
{
    uint64_t pt = 0, end;
    if (!r || !m || r->storage_failed || r->role != EFS_RAFT_LEADER || to < 0 || to >= EFS_RAFT_MAX_PEERS ||
        to == r->id || !(peer_mask(r) & (1u << to)))
        return 0;
    end = r->match_index[to];
    /* A compacted match has no term: a guess would be rejected and walk next_index back. */
    if (end && log_term(r, end, &pt) != EFS_OK)
        return 0;
    memset(m, 0, sizeof(*m));
    m->type = EFS_RAFT_MSG_AE_REQ;
    m->to = to;
    m->from = r->id;
    m->group = r->group;
    m->term = r->current_term;
    m->boot_id = r->boot_id;
    m->vote_granted = 1; /* a commit probe: its reply must not clear ae_inflight */
    m->prev_index = end;
    m->prev_term = pt;
    m->leader_commit = r->commit_index;
    return 1; /* last_log_index 0: no read context, so no reply proves a read */
}

int efs_raft_heartbeat(struct efs_raft *r)
{
    if (!r) return EFS_ERR_INVAL;
    if (r->recv_persisting) return EFS_ERR_BUSY;
    if (r->storage_failed) return EFS_ERR_IO;
    if (r->role != EFS_RAFT_LEADER) return EFS_ERR_NOT_PRIMARY;
    uint32_t peers = peer_mask(r);
    for (int i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
        if (i == r->id || !(peers & (1u << i))) continue;
        int rc = send_commit_probe(r, i);
        if (rc != EFS_OK) return rc;
    }
    /* Preserve logical heartbeat/retransmission aging; this additional
     * liveness probe cannot postpone the ordinary data/snapshot retry. */
    return EFS_OK;
}

int efs_raft_tick(struct efs_raft *r)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    if (!r)
        return EFS_ERR_INVAL;
    if (r->storage_failed)
        return EFS_ERR_IO;
    r->ticks++;
    if (r->role == EFS_RAFT_LEADER) {
        for (int i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
            /* while an image is being sent, progress is its acknowledged offset, not match; no offset reaches bit 63 */
            uint64_t at = r->snap_pending[i] ? r->snap_off[i] | 1ull << 63 : r->match_index[i];
            if (i == r->id || (!r->snap_pending[i] && r->match_index[i] >= r->match_index[r->id])) {
                r->peer_lag_tick[i] = 0;
            } else if (!r->peer_lag_tick[i] || at != r->peer_lag_match[i]) {
                r->peer_lag_tick[i] = r->ticks;
                r->peer_lag_match[i] = at;
            }
        }
        /* Pressure or a committed backlog only: a leader whose sole lag
         * is its own uncommitted tail keeps leading to commit it. */
        if (!solo(r) && low_capacity(r)) {
            if (++r->pressure_ticks >= 4u * (uint64_t)r->election_ticks) {
                r->capacity_stepdowns++;
                const char *why = r->apply_failed == APPLY_IO ? "apply-failed" :
                        r->apply_failed == APPLY_NOMEM ? "apply-failed: no memory" : "capacity";
                efs_telemetry_log(0, "raft: group=%u leader steps down: %s "
                        "for %llu ticks (pressure=%d applied=%llu commit=%llu)\n",
                        r->group, r->apply_failed ? why : "low capacity",
                        (unsigned long long)r->pressure_ticks,
                        r->pressure, (unsigned long long)r->last_applied,
                        (unsigned long long)r->commit_index);
                r->pressure_ticks = 0;
                leader_step_down_now(r, why);
                return EFS_OK;
            }
        } else {
            r->pressure_ticks = 0;
        }
        /* K399 check-quorum: a leader that hears no majority for 2*election_ticks
         * (the longest a follower waits) cannot commit and its heartbeats keep the
         * followers from electing; leave so they can. */
        if (!solo(r)) {
            unsigned heard = 1u << r->id;
            for (int i = 0; i < EFS_RAFT_MAX_PEERS; i++)
                if (i != r->id && r->ticks - r->peer_heard_tick[i] <= 2u * (uint64_t)r->election_ticks)
                    heard |= 1u << i;
            if (!quorum_ok(r, heard)) {
                efs_telemetry_log(0, "raft: group=%u leader steps down: no quorum heard "
                        "within %u ticks (heard=0x%x commit=%llu)\n", r->group,
                        2u * r->election_ticks, heard, (unsigned long long)r->commit_index);
                leader_step_down_now(r, "no-quorum");
                return EFS_OK;
            }
        }
        r->hb_elapsed++;
        if (r->hb_elapsed >= r->heartbeat_ticks)
            return broadcast_ae(r);
        return EFS_OK;
    }
    r->election_elapsed++;
    if (r->election_elapsed >= r->election_deadline)
        return start_prevote(r);
    return EFS_OK;
}

static int on_timeout_now(struct efs_raft *r, const struct efs_raft_msg *m)
{
    uint64_t tail = 0, term = 0;
    /* A stale/nonleader trigger cannot even bump the term. Tail and config
     * checks protect against delayed transfer across append/reconfiguration. */
    if (m->group != r->group || m->term != r->current_term ||
        r->role != EFS_RAFT_FOLLOWER || m->from != r->leader || r->listener_starved ||
        !is_voter(r, m->from) || !is_voter(r, r->id) ||
        r->log_new || r->app_new || r->log_old != r->app_old ||
        m->prev_index != r->log_old || m->prev_term || m->nentries)
        return EFS_OK;
    int rc = last_log(r, &tail, &term);
    if (rc != EFS_OK) return rc;
    if (tail != m->last_log_index || term != m->last_log_term ||
        m->leader_commit > tail)
        return EFS_OK;
    return start_election(r); /* Persists term/vote and still requires quorum. */
}

int efs_raft_recv(struct efs_raft *r, const struct efs_raft_msg *msg)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    uint64_t boot;

    if (!r || !msg)
        return EFS_ERR_INVAL;
    if (r->storage_failed)
        return EFS_ERR_IO;
    if (msg->to != r->id)
        return EFS_ERR_INVAL;
    if (msg->from < 0 || msg->from >= EFS_RAFT_MAX_PEERS)
        return EFS_ERR_INVAL;
    boot = msg->boot_id ? msg->boot_id : 1;
    if (r->peer_boot[msg->from] && boot < r->peer_boot[msg->from])
        return EFS_OK;
    if (boot > r->peer_boot[msg->from]) {
        r->peer_boot[msg->from] = boot;
        /* K475: a restarted member has had no time to show progress. Not on any late reply: one that stores nothing
         * may go longer than the bound between replies and must not start over each time. */
        r->peer_lag_tick[msg->from] = r->ticks;
    }
    switch (msg->type) {
    case EFS_RAFT_MSG_VOTE_REQ:
        return on_vote_req(r, msg);
    case EFS_RAFT_MSG_VOTE_REP:
        return on_vote_rep(r, msg);
    case EFS_RAFT_MSG_AE_REQ:
        return on_ae_req(r, msg);
    case EFS_RAFT_MSG_AE_REP:
        return on_ae_rep(r, msg);
    case EFS_RAFT_MSG_SNAP_REQ:
        return on_snap_req(r, msg);
    case EFS_RAFT_MSG_SNAP_REP:
        return on_snap_rep(r, msg);
    case EFS_RAFT_MSG_TIMEOUT_NOW:
        return on_timeout_now(r, msg);
    case EFS_RAFT_MSG_PREVOTE_REQ:
        return on_prevote_req(r, msg);
    case EFS_RAFT_MSG_PREVOTE_REP:
        return on_prevote_rep(r, msg);
    default:
        return EFS_ERR_INVAL;
    }
}

/* Keep conflict/truncation and hard-state changes outside deferred persistence.
 * This deliberately starts narrower than all AE traffic: log matching must
 * already hold and every entry must extend the current tail. */
static int recv_can_batch(struct efs_raft *r, const struct efs_raft_msg *m,
                          uint64_t *bytes, enum efs_batch_counter *reject)
{
    uint64_t index, term;
    /* An adjacent-group lookahead may still fall back to regular dispatch.
     * Count the result only in the path that consumes the frame. */
    if (reject) *reject = BO_ELIGIBLE;
    *bytes = 0;
    /* Preserve the original short-circuit order and admission callbacks. */
#define REJECT_IF(test, reason) do { if (test) { if (reject) { *reject = reason; BO_COUNT(reason); } return 0; } } while (0)
    REJECT_IF(!r->store->batch_begin || !r->store->batch_end, BO_NO_STORE);
    REJECT_IF(r->role != EFS_RAFT_FOLLOWER, BO_ROLE);
    REJECT_IF(m->type != EFS_RAFT_MSG_AE_REQ, BO_TYPE);
    REJECT_IF(m->group != r->group || m->to != r->id, BO_ROUTE);
    REJECT_IF(m->from != r->leader || m->term != r->current_term, BO_TERM);
    REJECT_IF(!m->nentries, BO_EMPTY);
    REJECT_IF(m->nentries > EFS_RAFT_AE_MAX, BO_ENTRY_LIMIT);
    REJECT_IF(last_log(r, &index, &term) != EFS_OK, BO_LOG_READ);
    if (m->prev_index != index || m->prev_term != term) {
        if (!reject) return 0;
        BO_COUNT(BO_TAIL);
        *reject = m->prev_index < index ? BO_TAIL_BEHIND :
                  m->prev_index > index ? BO_TAIL_AHEAD : BO_TAIL_TERM;
        BO_COUNT(*reject);
        return 0;
    }
    for (uint32_t i = 0; i < m->nentries; i++) {
        REJECT_IF(is_cfg_cmd(m->entries[i].cmd, m->entries[i].clen), BO_CONFIG);
        *bytes += m->entries[i].clen;
    }
    REJECT_IF(*bytes > EFS_RAFT_AE_BYTES, BO_BYTES);
#undef REJECT_IF
    if (reject) BO_COUNT(BO_ELIGIBLE);
    return 1;
}

/* Follower receive batching of no-op and overlapping AppendEntries is the
 * one behavior (D42; prefix/term/suffix/admission/byte/config validated
 * below): without it a follower synced every overlapping AE separately
 * (Oct 16 Intel files engine: 1.1 entries per sync, 12-16 ms pump drains,
 * ~25 ms lease edges; with it 3.7-3.9 ms).
 *
 * Only extend an existing hold with a request that cannot change its log or
 * hard state. Validate every duplicate term before suppressing the boundary;
 * a conflict, new suffix, fresh read or changed leader/term keeps the normal
 * path. Its ACK is queued behind the same durable barrier as the data. */
static int recv_batch_noop(struct efs_raft *r, const struct efs_raft_msg *m)
{
    uint64_t tail, term, pt;
    if (!r->recv_replies ||
        r->role != EFS_RAFT_FOLLOWER || m->type != EFS_RAFT_MSG_AE_REQ ||
        m->group != r->group || m->to != r->id || m->from != r->leader ||
        m->term != r->current_term || m->last_log_index ||
        m->nentries > EFS_RAFT_AE_MAX ||
        last_log(r, &tail, &term) != EFS_OK || m->prev_index > tail ||
        m->nentries > tail - m->prev_index ||
        log_term(r, m->prev_index, &pt) != EFS_OK || pt != m->prev_term)
        return 0;
    for (uint32_t i = 0; i < m->nentries; i++) {
        if (is_cfg_cmd(m->entries[i].cmd, m->entries[i].clen) ||
            log_term(r, m->prev_index + 1 + i, &pt) != EFS_OK ||
            pt != m->entries[i].term)
            return 0;
    }
    BO_COUNT(BO_BATCH_NOOP);
    return 1;
}

/* Read-only shape of a behind-tail request; recv_overlap_batch admits only
 * a proven new suffix. Index arithmetic and every overlapping term must be
 * proved; a new suffix is distinct from a conflicting prefix. */
static enum efs_batch_counter recv_overlap_shape(struct efs_raft *r,
                                                const struct efs_raft_msg *m)
{
    uint64_t tail, term, pt;
    if (m->nentries > EFS_RAFT_AE_MAX ||
        m->nentries > UINT64_MAX - m->prev_index ||
        last_log(r,&tail,&term) != EFS_OK || m->prev_index >= tail ||
        log_term(r,m->prev_index,&pt) != EFS_OK)
        return BO_OVERLAP_LOG;
    if (pt != m->prev_term) return BO_OVERLAP_CONFLICT;
    for (uint32_t i=0; i<m->nentries; i++) {
        if (is_cfg_cmd(m->entries[i].cmd,m->entries[i].clen))
            return BO_OVERLAP_CFG;
        if (i < tail-m->prev_index) {
            if (log_term(r,m->prev_index+1+i,&pt) != EFS_OK)
                return BO_OVERLAP_LOG;
            if (pt != m->entries[i].term) return BO_OVERLAP_CONFLICT;
        }
    }
    return m->nentries > tail-m->prev_index ? BO_OVERLAP_SUFFIX : BO_OVERLAP_DUP;
}

static void recv_overlap_observe(struct efs_raft *r,const struct efs_raft_msg *m,
                                 enum efs_batch_counter shape)
{
    BO_COUNT(shape);
    if (!r->recv_replies) BO_COUNT(BO_OVERLAP_IDLE);
    if (shape==BO_OVERLAP_SUFFIX) {
        if (r->recv_replies) BO_COUNT(BO_SUFFIX_ACTIVE);
        if (m->last_log_index) BO_COUNT(BO_SUFFIX_READ);
        if (r->recv_replies && !m->last_log_index &&
            m->from>=0 && m->from<EFS_RAFT_MAX_PEERS &&
            (m->boot_id ? m->boot_id : 1) >= r->peer_boot[m->from])
            BO_COUNT(BO_SUFFIX_READY);
    }
}

/* No truncation or hard-state update is allowed inside this hold. The caller
 * has already rejected only a behind-tail, stable-leader AE request. Prove its
 * entire old prefix, admit only its new suffix, and budget only newly appended
 * bytes. A fresh read flushes an existing hold before starting its own data
 * cohort. The normal receive path revalidates and queues the durable ACK. */
static int recv_overlap_batch(struct efs_raft *r,const struct efs_raft_msg *m,
                               enum efs_batch_counter shape,uint64_t *bytes,
                               uint32_t *novel)
{
    uint64_t tail,term;
    if (shape!=BO_OVERLAP_SUFFIX ||
        m->from<0 || m->from>=EFS_RAFT_MAX_PEERS ||
        (m->boot_id?m->boot_id:1)<r->peer_boot[m->from]) return 0;
    if (r->recv_replies && m->last_log_index) {
        BO_COUNT(BO_OVERLAP_READ_BOUNDARY);return 0;
    }
    if (last_log(r,&tail,&term)!=EFS_OK || m->prev_index>=tail ||
        tail-m->prev_index>=m->nentries) return 0;
    uint32_t skip=(uint32_t)(tail-m->prev_index);
    uint64_t added=0;
    for (uint32_t i=skip;i<m->nentries;i++) added+=m->entries[i].clen;
    if (added>EFS_RAFT_AE_BYTES) {BO_COUNT(BO_OVERLAP_BYTES);return 0;}
    *bytes=added;*novel=m->nentries-skip;
    return 1;
}

static void recv_batch_attach(struct efs_raft *r, struct recv_replies *q)
{
    q->term = r->current_term;
    q->boot = r->boot_id;
    q->commit_before = r->commit_index;
    if (BO_ON()) q->obs_started = efs_batch_obs_now_us();
    r->recv_replies = q;
}

static int recv_batch_owned(struct efs_raft *r, const struct recv_replies *q)
{
    return r->recv_replies == q && r->current_term == q->term &&
           r->boot_id == q->boot;
}

static void recv_batch_prepare(struct efs_raft *r, int prior)
{
    struct recv_replies *q = r->recv_replies;
    if (BO_ON()) {
        BO_HIST(BH_FOLLOW_MESSAGES, q->n);
        BO_HIST(BH_FOLLOW_ENTRIES, q->obs_entries);
        BO_HIST(BH_FOLLOW_ASSEMBLY_US, efs_batch_obs_now_us()-q->obs_started);
    }
    /* Prepare: all command/reply ownership stays on this receive stack. The
     * barrier hook may release external serialization, but no protocol entry point may
     * mutate this group or grant local read authority until completion below.
     * A prefix-zero leadership vote alone may use its stable prior context. */
    r->recv_vote_safe = prior == EFS_OK && !r->storage_failed && recv_batch_owned(r, q);
}

static int recv_batch_publish(struct efs_raft *r, struct recv_replies *q, int rc)
{
    r->recv_vote_safe = 0;
    int valid = !r->storage_failed && recv_batch_owned(r, q);
    if (BO_ON()) BO_HIST(BH_FOLLOW_TOTAL_US, efs_batch_obs_now_us()-q->obs_started);
    r->recv_replies = NULL;
    if (!valid || rc != EFS_OK) {
        /* Never allow a later heartbeat to apply an unproven tail. */
        fence_storage(r);
        return rc != EFS_OK ? rc : EFS_ERR_IO;
    }
    /* AppendEntries ACK proves log durability, not completion of local
     * state-machine apply. Holding every ACK behind the whole cohort's KV
     * apply adds unrelated metadata persistence to the leader's quorum path.
     * Preserve inbox order: apply still finishes before recv_batch returns. */
    rc = EFS_OK;
    for (uint32_t i = 0; i < q->n; i++) {
        if (r->storage_failed) return EFS_ERR_IO;
        struct efs_raft_msg reply;
        memset(&reply, 0, sizeof(reply));
        reply.type = EFS_RAFT_MSG_AE_REP;
        reply.to = q->reply[i].to;
        reply.success = q->reply[i].success;
        reply.vote_granted = q->reply[i].probe;
        reply.busy = q->reply[i].busy;
        reply.starved = q->reply[i].starved;
        reply.refuses_image = r->image_refused;
        reply.match_index = q->reply[i].match;
        reply.last_log_index = q->reply[i].read;
        reply.from = r->id;
        reply.group = r->group;
        reply.term = q->term;
        reply.boot_id = q->boot;
        int sent = r->send(r->net, &reply);
        if (rc == EFS_OK) rc = sent;
    }
    if (r->storage_failed) return EFS_ERR_IO;
    int applied = apply_committed(r);
    return applied != EFS_OK ? applied : rc;
}

static int recv_batch_finish(struct efs_raft *r, int prior)
{
    struct recv_replies *q = r->recv_replies;
    recv_batch_prepare(r, prior);
    int rc = receive_persist(r, r->store->batch_end, r->store_ctx, q->commit_before);
    return recv_batch_publish(r, q, rc != EFS_OK ? rc : prior);
}

/* Only ordinary new entries from an established leader. Do not join
 * elections, reads, a new incarnation, membership transitions, catch-up
 * from an earlier term or an append that could hit the apply bound. */
static int recv_pair_ready(struct efs_raft *r, const struct efs_raft_msg *m,
                           uint64_t *bytes)
{
    if (r->storage_failed || r->recv_persisting || r->recv_replies ||
        r->imp_incl || r->rx_off || m->from == r->id ||
        r->resync_requested || r->log_new || r->app_new || r->log_old != r->app_old ||
        m->type != EFS_RAFT_MSG_AE_REQ || !m->nentries || m->last_log_index ||
        m->vote_granted || !is_voter(r, m->from) || !is_voter(r, r->id) ||
        (m->boot_id ? m->boot_id : 1) != r->peer_boot[m->from] ||
        m->prev_index < r->snap_idx || m->prev_index > UINT64_MAX - m->nentries ||
        (r->max_unapplied && unapplied_at(r, m->prev_index + m->nentries) > r->max_unapplied) ||
        !recv_can_batch(r, m, bytes, NULL))
        return 0;
    for (uint32_t i = 0; i < m->nentries; ++i)
        if (m->entries[i].term != r->current_term) return 0;
    return 1;
}

int efs_raft_try_recv_pair(struct efs_raft *a, const struct efs_raft_msg *ma,
                           struct efs_raft *b, const struct efs_raft_msg *mb)
{
    uint64_t na, nb;
    if (!a || !b || !ma || !mb || a == b || a->group == b->group ||
        a->id != b->id || a->net != b->net || a->recv_persist != b->recv_persist ||
        !a->store->can_share_batch || a->store->can_share_batch != b->store->can_share_batch ||
        !a->store->can_share_batch(a->store_ctx, b->store_ctx) ||
        !recv_pair_ready(a, ma, &na) || !recv_pair_ready(b, mb, &nb) ||
        na + nb > EFS_RAFT_AE_BYTES)
        return 0;
    if (a->store->batch_begin(a->store_ctx) != EFS_OK) return 0;
    BO_COUNT(BO_ELIGIBLE);
    BO_COUNT(BO_ELIGIBLE);

    /* Both groups own a separate reply queue. One outer defer scope spans
     * their normal append paths, including any nested per-frame scopes. */
    struct recv_replies qa = {0}, qb = {0};
    recv_batch_attach(a, &qa);
    recv_batch_attach(b, &qb);
    int ar = efs_raft_recv(a, ma);
    int br = efs_raft_recv(b, mb);
    qa.obs_entries = ma->nentries;
    qb.obs_entries = mb->nentries;
    recv_batch_prepare(a, ar);
    recv_batch_prepare(b, br);
    /* The host can release its mutex inside receive_persist. Pin the
     * second group too, including its pre-batch visible commit frontier. */
    b->recv_stable_commit = qb.commit_before;
    b->recv_persisting = 1;
    int ended = receive_persist(a, a->store->batch_end, a->store_ctx, qa.commit_before);
    if (ended != EFS_OK || !recv_batch_owned(a, &qa) || !recv_batch_owned(b, &qb))
        ar = br = EFS_ERR_IO;
    /* A failed shared barrier fences both. A private allocation or send
     * error does not invalidate the other group's durable prefix. */
    (void)recv_batch_publish(a, &qa, ar);
    b->recv_persisting = 0;
    if (b->resync_deferred) {
        b->resync_deferred = 0;
        (void)efs_raft_request_resync(b);
    }
    (void)recv_batch_publish(b, &qb, br);
    return 1;
}

int efs_raft_recv_batch(struct efs_raft *r, const struct efs_raft_msg *msgs,
                        uint32_t n)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    struct recv_replies replies = {0};
    uint64_t total = 0;
    int rc;
    if (!r || !msgs || !n || n > EFS_RAFT_RECV_MAX || r->recv_replies)
        return EFS_ERR_INVAL;
    if (r->storage_failed) return EFS_ERR_IO;
    for (uint32_t i = 0; i < n; i++) {
        uint64_t bytes;
        uint32_t novel=msgs[i].nentries;
        enum efs_batch_counter reject;
        enum efs_batch_counter shape=BO_OVERLAP_LOG;
        int overlap=0;
        int noop = recv_batch_noop(r, &msgs[i]);
        int eligible;
        bytes = 0;
        reject = BO_ELIGIBLE;
        eligible = noop || recv_can_batch(r, &msgs[i], &bytes, &reject);
        if (!eligible && reject==BO_TAIL_BEHIND) {
            shape=recv_overlap_shape(r,&msgs[i]);
            if (BO_ON()) recv_overlap_observe(r,&msgs[i],shape);
            eligible=overlap=recv_overlap_batch(r,&msgs[i],shape,&bytes,&novel);
        }
        if (r->recv_replies && (!eligible || total + bytes > EFS_RAFT_AE_BYTES)) {
            BO_COUNT(!eligible ? BO_FOLLOW_INELIGIBLE : BO_FOLLOW_BYTES);
            if (!eligible && reject==BO_TAIL_BEHIND && BO_ON())
                BO_COUNT(BO_END_DUP + (shape-BO_OVERLAP_DUP));
            if (!eligible && BO_ON()) efs_batch_obs_reject(reject);
            rc = recv_batch_finish(r, EFS_OK);
            if (rc != EFS_OK) return rc;
            replies.n = 0;
            replies.obs_entries = 0;
            total = 0;
            eligible = recv_can_batch(r, &msgs[i], &bytes, &reject);
            overlap=0;
            if (!eligible && reject==BO_TAIL_BEHIND)
                eligible=overlap=recv_overlap_batch(r,&msgs[i],recv_overlap_shape(r,&msgs[i]),&bytes,&novel);
        }
        if (eligible && !r->recv_replies) {
            rc = r->store->batch_begin(r->store_ctx);
            if (rc != EFS_OK) return rc;
            recv_batch_attach(r, &replies);
        }
        if (overlap) BO_COUNT(BO_BATCH_OVERLAP);
        rc = efs_raft_recv(r, &msgs[i]);
        if (rc != EFS_OK) {
            if (r->recv_replies) BO_COUNT(BO_FOLLOW_ERROR);
            return r->recv_replies ? recv_batch_finish(r, rc) : rc;
        }
        if (r->recv_replies) {
            total += bytes;
            if (BO_ON() && !noop) replies.obs_entries += novel;
        }
    }
    if (r->recv_replies) BO_COUNT(BO_FOLLOW_END);
    return r->recv_replies ? recv_batch_finish(r, EFS_OK) : EFS_OK;
}

/* K22/W23: a leader holding max_unapplied entries past last_applied
 * admits nothing new; the client gets EFS_ERR_BUSY and backs off. */
static int leader_over_bound(struct efs_raft *r)
{
    uint64_t last_i = 0, last_t = 0;
    if (!r->max_unapplied || last_log(r, &last_i, &last_t) != EFS_OK)
        return 0;
    if (unapplied_at(r, last_i) < r->max_unapplied)
        return 0;
    r->admit_busy++;
    return 1;
}

void efs_raft_set_max_unapplied(struct efs_raft *r, uint64_t max)
{
    if (r) r->max_unapplied = max;
}

int efs_raft_apply_failed(const struct efs_raft *r)
{
    return r && __atomic_load_n(&r->apply_failed, __ATOMIC_ACQUIRE) == APPLY_IO;
}

void efs_raft_set_pressure(struct efs_raft *r, int over)
{
    if (r) r->pressure = over ? 1 : 0;
}

/* K106: a member that cannot accept a connection is a bad leader but a fine candidate once its leader is gone: it
 * refuses only the leader's hand-over (TimeoutNow), never its own election timer, so with every voter starved the
 * leader is back within one election timeout instead of never. */
void efs_raft_set_listener_starved(struct efs_raft *r, int on)
{
    if (!r) return;
    if (on && !r->listener_starved) r->starved_seq = r->reply_seq;
    r->listener_starved = on ? 1 : 0;
}

/* K106: 1 when every other voter has either answered since the flag went up (its reply says whether it is starved too) or
 * has not answered within the liveness bound of a transfer (it cannot take the leadership anyway). Until then a hand-over
 * would go on what the peers said before this member was starved. */
int efs_raft_starved_peers_known(const struct efs_raft *r)
{
    if (!r) return 0;
    for (int p = 0; p < EFS_RAFT_MAX_PEERS; p++) {
        if (p == r->id || !is_voter(r, p)) continue;
        int live = (r->peer_ack_bits & (1u << p)) && r->ticks - r->peer_ack_tick[p] <= 2u * (uint64_t)r->heartbeat_ticks;
        if (live && r->peer_reply_seq[p] <= r->starved_seq) return 0;
    }
    return 1;
}

uint64_t efs_raft_unapplied_cap(uint64_t mem_budget)
{
    uint64_t cap = mem_budget / 256u;
    return cap < 2u * EFS_RAFT_AE_MAX ? 2u * EFS_RAFT_AE_MAX : cap;
}

int efs_raft_propose(struct efs_raft *r, const uint8_t *cmd, uint32_t clen,
                     uint64_t *index_out)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    int rc;
    uint64_t ix = 0;

    if (!r)
        return EFS_ERR_INVAL;
    if (r->role != EFS_RAFT_LEADER)
        return EFS_ERR_NOT_PRIMARY;
    if (is_cfg_cmd(cmd, clen))
        return EFS_ERR_INVAL;
    if (leader_over_bound(r)) return EFS_ERR_BUSY;
    rc = append_local(r, r->current_term, cmd, clen, &ix);
    if (rc != EFS_OK)
        return rc;
    if (index_out)
        *index_out = ix;
    /* This synchronous append is covered even while the current quorum is
     * solo. Later learners must receive its committed tail before promotion. */
    send_idx_cover(r, ix);
    if (solo(r)) {
        uint64_t last_i = 0, last_t = 0;
        last_log(r, &last_i, &last_t);
        r->commit_index = last_i;
        rc = apply_committed(r);
        if (rc != EFS_OK)
            return rc;
        return maybe_append_cold(r);
    }
    return broadcast_ae(r);
}

/* Arm before the first quiet append so a heartbeat cannot carry an
 * entry whose fsync has not finished. The replayed log is durable. */
void efs_raft_arm_durable(struct efs_raft *r)
{
    uint64_t last_i = 0, last_t = 0;

    if (!r || r->recv_persisting || r->ae_capped)
        return;
    if (last_log(r, &last_i, &last_t) != EFS_OK)
        return;
    r->send_idx = last_i;
    r->durable_idx = last_i;
    r->ae_capped = 1;
}

int efs_raft_propose_local(struct efs_raft *r, const uint8_t *cmd,
                           uint32_t clen, uint64_t *index_out)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    if (!r)
        return EFS_ERR_INVAL;
    if (r->role != EFS_RAFT_LEADER)
        return EFS_ERR_NOT_PRIMARY;
    if (is_cfg_cmd(cmd, clen))
        return EFS_ERR_INVAL;
    if (solo(r))
        return EFS_ERR_INVAL;
    if (leader_over_bound(r)) return EFS_ERR_BUSY;
    efs_raft_arm_durable(r);
    return append_local(r, r->current_term, cmd, clen, index_out);
}

int efs_raft_submit(struct efs_raft *r, uint64_t idx)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    if (!r)
        return EFS_ERR_INVAL;
    if (r->role != EFS_RAFT_LEADER)
        return EFS_ERR_NOT_PRIMARY;
    efs_raft_arm_durable(r);
    send_ceiling_raise(r, idx);
    /* Do not transmit here. The caller still holds the state-machine
     * lock, so a send now would be this one entry; the pump flushes
     * every index covered by send_idx in one batch. */
    return EFS_OK;
}

#if EFS_FAULTS
/* K389 hold check: a hold at held_ix caps the ceiling at held_ix-1. Index 1 would cap at 0, which lifts the cap, so
 * it is refused (EFS_ERR_INVAL, nothing set); the caller submits instead. */
int efs_raft_fault_cap(struct efs_raft *r, uint64_t held_ix)
{
    if (!r)
        return EFS_ERR_INVAL;
    if (held_ix <= 1)
        return EFS_ERR_INVAL;
    return efs_raft_fault_ceiling(r, held_ix - 1);
}

int efs_raft_fault_ceiling(struct efs_raft *r, uint64_t idx)
{
    uint64_t pending;

    if (!r)
        return EFS_ERR_INVAL;
    if (idx) {
        r->fault_ceiling = idx;
        if (r->send_idx > idx)
            r->send_idx = idx;
        return EFS_OK;
    }
    pending = r->fault_pending;
    r->fault_ceiling = 0;
    r->fault_pending = 0;
    send_ceiling_raise(r, pending);
    return EFS_OK;
}

/* K389 release: lift the cap first, whatever the outcome (a left-over cap clamps every later send). Then submit
 * the held entry only if this node still leads in the term the entry was proposed in. */
int efs_raft_fault_release(struct efs_raft *r, uint64_t held_ix, uint64_t held_term)
{
    if (!r)
        return EFS_ERR_NOT_PRIMARY;
    efs_raft_fault_ceiling(r, 0);
    if (efs_raft_role(r) != EFS_RAFT_LEADER || efs_raft_term(r) != held_term)
        return EFS_ERR_NOT_PRIMARY;
    return efs_raft_submit(r, held_ix);
}
#endif

int efs_raft_flush(struct efs_raft *r)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    int i, rc = EFS_OK;
    uint32_t mask;

    if (!r)
        return EFS_ERR_INVAL;
    if (r->role != EFS_RAFT_LEADER)
        return EFS_ERR_NOT_PRIMARY;
    mask = peer_mask(r);
    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
        if (i == r->id || !(mask & (1u << i)))
            continue;
        rc = send_ae(r, i, 1);
        if (rc != EFS_OK)
            return rc;
    }
    return EFS_OK;
}

int efs_raft_note_durable(struct efs_raft *r, uint64_t idx)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    if (!r)
        return EFS_ERR_INVAL;
    if (r->role != EFS_RAFT_LEADER)
        return EFS_ERR_NOT_PRIMARY;
    efs_raft_arm_durable(r);
    if (idx > r->durable_idx)
        r->durable_idx = idx;
    return EFS_OK;
}

int efs_raft_durable(struct efs_raft *r, uint64_t idx)
{
    int rc=efs_raft_note_durable(r,idx);
    if (rc!=EFS_OK) return rc;
    uint64_t prev=r->commit_index;
    rc=try_commit(r);
    /* The leader's own fsync completing after a follower's ack is the
     * commit; on_ae_rep is not involved, so without this the followers
     * learned the new commit from the 50 ms heartbeat and every forwarded
     * command waited it out on its follower (apply-sleep us=50000, mkdir
     * p50 320-490 ms vs 7 ms with both leaders local, Nov 4). Same frames
     * as on_ae_rep's push: an empty probe or heartbeat per peer. */
    if (rc==EFS_OK && r->commit_index!=prev) rc=broadcast_ae(r);
    return rc;
}

int efs_raft_change(struct efs_raft *r, uint32_t new_voters)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    uint32_t add;
    uint8_t cmd[9];
    uint64_t last_i = 0, last_t = 0, ix = 0;
    int i, rc;

    if (!r)
        return EFS_ERR_INVAL;
    if (r->role != EFS_RAFT_LEADER)
        return EFS_ERR_NOT_PRIMARY;
    if (!efs_raft_voters_valid(new_voters))
        return EFS_ERR_INVAL;
    if (r->log_new)
        return EFS_ERR_BUSY;
    if (r->log_old == new_voters && r->app_old == new_voters)
        return EFS_OK;
    add = new_voters & ~r->log_old;
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
        if (!(add & (1u << i)))
            continue;
        r->learners |= 1u << i;
        if (r->next_index[i] == 0)
            r->next_index[i] = last_i + 1;
    }
    for (i = 0; i < EFS_RAFT_MAX_PEERS; i++) {
        if (!(add & (1u << i)))
            continue;
        if (r->match_index[i] < r->commit_index) {
            broadcast_ae(r);
            return EFS_ERR_BUSY;
        }
    }
    cmd[0] = EFS_RAFT_CMD_JOINT;
    efs_store_be32(cmd + 1, r->log_old);
    efs_store_be32(cmd + 5, new_voters);
    rc = append_local(r, r->current_term, cmd, 9, &ix);
    if (rc != EFS_OK)
        return rc;
    send_idx_cover(r, ix);
    if (solo(r)) {
        last_log(r, &last_i, &last_t);
        r->commit_index = last_i;
        apply_committed(r);
        return maybe_append_cold(r);
    }
    rc = broadcast_ae(r);
    if (rc != EFS_OK)
        return rc;
    return try_commit(r);
}

int efs_raft_restore_applied(struct efs_raft *r, uint64_t idx)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    uint64_t last_i = 0, last_t = 0;
    int rc;

    if (!r)
        return EFS_ERR_INVAL;
    if (idx == 0)
        return EFS_OK;
    rc = last_log(r, &last_i, &last_t);
    if (rc != EFS_OK)
        return rc;
    if (idx > last_i)
        idx = last_i;
    if (idx < r->snap_idx)
        idx = r->snap_idx;
    r->last_applied = idx;
    if (r->commit_index < idx)
        r->commit_index = idx;
    return EFS_OK;
}

int efs_raft_snapshot(struct efs_raft *r)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    uint64_t t = 0;
    int rc;

    if (!r || r->last_applied == 0)
        return EFS_OK;
    if (r->last_applied <= r->snap_idx)
        return EFS_OK;
    /* Open first: an answer of "nothing queued" must neither record a snap point nor pay the barrier. */
    void *h = NULL;
    uint64_t total = 0;
    int opened = 0;

    if (r->snap_open) {
        rc = r->snap_open(r->app, r->last_applied, &h, &total);
        if (rc == EFS_ERR_BUSY) {
            /* The export of this index is queued. The snap point below is this index;
             * send_snap reads the file when it is ready. */
        } else if (rc != EFS_OK) {
            return rc;
        } else {
            opened = 1;
        }
    }
    if (r->snap_barrier && (rc = r->snap_barrier(r->app)) != EFS_OK) {
        if (opened && r->snap_close)
            r->snap_close(h);
        return rc;
    }
    if (opened) {
        if (r->snap_handle && r->snap_close)
            r->snap_close(r->snap_handle);
        r->snap_handle = h;
        r->snap_total = total;
        r->snap_handle_incl = r->last_applied;
    }
    rc = log_term(r, r->last_applied, &t);
    if (rc != EFS_OK)
        return rc;
    rc = save_cfg(r);
    if (rc != EFS_OK) return rc;
    rc = r->store->save_snap(r->store_ctx, r->last_applied, t);
    if (rc != EFS_OK) {
        fence_storage(r);
        return rc;
    }
    r->snap_idx = r->last_applied;
    r->snap_term = t;
    r->snap_want = 0;
    return EFS_OK;
}

int efs_raft_role(const struct efs_raft *r)
{
    return r ? r->role : -1;
}

uint64_t efs_raft_term(const struct efs_raft *r)
{
    return r ? r->current_term : 0;
}

uint64_t efs_raft_commit(const struct efs_raft *r)
{
    if (r && r->recv_persisting && r->recv_stable_commit < r->commit_index)
        return r->recv_stable_commit;
    return r ? r->commit_index : 0;
}

uint64_t efs_raft_applied(const struct efs_raft *r)
{
    return r ? r->last_applied : 0;
}

uint64_t efs_raft_snap_index(const struct efs_raft *r)
{
    return r ? r->snap_idx : 0;
}

int efs_raft_peer_progress(const struct efs_raft *r, int peer,
                           struct efs_raft_peer_progress *out)
{
    if (!r || !out || peer < 0 || peer >= EFS_RAFT_MAX_PEERS)
        return EFS_ERR_INVAL;
    memset(out, 0, sizeof(*out));
    out->next_index = r->next_index[peer];
    out->match_index = r->match_index[peer];
    out->inflight = r->ae_inflight[peer];
    out->inflight_end = r->ae_inflight[peer] ? r->ae_inflight_end[peer] : 0;
    out->inflight_age = r->ae_inflight[peer] ?
        r->ticks - r->ae_inflight_tick[peer] : UINT64_MAX;
    out->lead_age = r->ticks - r->lead_tick;
    out->ack_age = r->peer_ack_tick[peer] ?
        r->ticks - r->peer_ack_tick[peer] : UINT64_MAX;
    out->batches_sent = r->peer_ae_sent[peer];
    out->send_again = r->peer_ae_again[peer];
    out->send_blocked = r->peer_ae_blocked[peer];
    out->send_errors = r->peer_ae_err[peer];
    out->rejects = r->peer_rejects[peer];
    out->reject_hint = r->peer_reject_hint[peer];
    out->busy = r->peer_busy[peer];
    out->busy_hold = r->peer_busy_until[peer] > r->ticks;
    out->match_age = r->peer_lag_tick[peer] ? r->ticks - r->peer_lag_tick[peer] : UINT64_MAX;
    /* K475: 2 while an image is being sent; 1 when only an image can bring it on (send_ae's own condition) */
    out->image = r->snap_pending[peer] ? (r->snap_importing[peer] ? 3 : 2) :
        r->role == EFS_RAFT_LEADER && peer != r->id && r->next_index[peer] < efs_raft_log_floor(r);
    return EFS_OK;
}

int efs_raft_request_resync(struct efs_raft *r)
{
    if (!r)
        return EFS_ERR_INVAL;
    if (r->recv_persisting) {
        /* K127: kept, not lost: receive_persist applies it when the persist
         * ends, so a host that ignores BUSY still ends up with the request. */
        r->resync_deferred = 1;
        return EFS_ERR_BUSY;
    }
    if (r->role == EFS_RAFT_LEADER)
        return EFS_ERR_NOT_PRIMARY;
    r->resync_requested = 1;
    /* This replica explicitly distrusts its local image until snapshot
     * install. Cancel an election already in flight as well as preventing
     * timer/TimeoutNow elections; a delayed grant must not make it leader. */
    read_proof_forget(r);
    if (r->role == EFS_RAFT_CANDIDATE) {
        set_follower(r);
        r->leader = -1;
    }
    r->prevote_term = 0;
    r->prevote_bits = 0;
    r->vote_bits = 0;
    reset_election(r);
    efs_telemetry_log(0, "raft: group=%u resync requested (commit=%llu applied=%llu)\n",
            r->group, (unsigned long long)r->commit_index,
            (unsigned long long)r->last_applied);
    return EFS_OK;
}

int efs_raft_resync_pending(const struct efs_raft *r)
{
    return r && r->resync_requested;
}

int efs_raft_snap_wanted(const struct efs_raft *r)
{
    return r && r->snap_want;
}

int efs_raft_log_progress(struct efs_raft *r, struct efs_raft_log_progress *out)
{
    if (!r || !out)
        return EFS_ERR_INVAL;
    memset(out, 0, sizeof(*out));
    out->snap_index = r->snap_idx;
    out->rejects_sent = r->ae_rejects_sent;
    out->proto_drops = r->ae_proto_drops;
    out->max_unapplied = r->max_unapplied;
    out->busy_sent = r->ae_busy_sent;
    out->admit_busy = r->admit_busy;
    out->campaigns_held = r->campaigns_held;
    out->capacity_stepdowns = r->capacity_stepdowns;
    out->low_capacity = (uint64_t)low_capacity(r);
    int rc = last_log(r, &out->last_index, &out->last_term);
    out->unapplied = unapplied_at(r, out->last_index);
    return rc;
}

uint64_t efs_raft_log_floor(const struct efs_raft *r)
{
    if (!r)
        return 1;
    if (r->store && r->store->log_floor)
        return r->store->log_floor(r->store_ctx);
    return r->snap_idx + 1;
}

int efs_raft_tracks_log_bytes(const struct efs_raft *r)
{
    return r && r->store && r->store->log_new_bytes != NULL;
}

uint64_t efs_raft_log_new_bytes(const struct efs_raft *r)
{
    if (!efs_raft_tracks_log_bytes(r))
        return 0;
    return r->store->log_new_bytes(r->store_ctx);
}

int efs_raft_leader(const struct efs_raft *r)
{
    return r ? r->leader : -1;
}

uint32_t efs_raft_voters(const struct efs_raft *r)
{
    /* Read lock-free on request threads (host_pick_peer, hosts_group):
     * every store of app_old/app_new on the Raft thread is atomic too. */
    return r ? __atomic_load_n(&r->app_old, __ATOMIC_ACQUIRE) : 0;
}

int efs_raft_joint(const struct efs_raft *r)
{
    return r && __atomic_load_n(&r->app_new, __ATOMIC_ACQUIRE) != 0;
}

int efs_raft_step_down(struct efs_raft *r)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    if (!r)
        return EFS_ERR_INVAL;
    if (r->role == EFS_RAFT_FOLLOWER)
        return EFS_OK;
    if (r->role == EFS_RAFT_LEADER)
        leader_exit_note(r, r->current_term, "voluntary");
    read_proof_forget(r);
    set_follower(r);
    r->leader = -1;
    r->vote_bits = 0;
    r->read_in_flight = 0;
    reset_election(r);
    return EFS_OK;
}

/* K545: this member's store failed. A single voter keeps the lead, as the tick's capacity exit leaves it. */
void efs_raft_store_failed(struct efs_raft *r)
{
    if (!r || r->role == EFS_RAFT_FOLLOWER || solo(r))
        return;
    if (r->role == EFS_RAFT_LEADER) /* unthrottled: leader_exit_note may drop its line */
        efs_telemetry_log(0, "raft: group=%u leader steps down: store failed\n", r->group);
    (void)efs_raft_step_down(r);
}

int efs_raft_transfer(struct efs_raft *r, int target)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    struct efs_raft_msg m = {0};
    uint64_t tail = 0, term = 0, committed_term = 0;
    int rc;
    if (!r) return EFS_ERR_INVAL;
    if (r->storage_failed) return EFS_ERR_IO;
    if (r->role != EFS_RAFT_LEADER) return EFS_ERR_NOT_PRIMARY;
    if (target == r->id || !is_voter(r, target)) return EFS_ERR_INVAL;
    if (r->log_new || r->app_new || r->log_old != r->app_old)
        return EFS_ERR_BUSY;
    rc = last_log(r, &tail, &term);
    if (rc != EFS_OK) return rc;
    rc = log_term(r, r->commit_index, &committed_term);
    if (rc != EFS_OK) return rc;
    /* An old matched tail is not proof of current peer availability. This
     * is a handoff liveness check, never a clock-based authority lease. */
    /* K106: it would refuse the hand-over, and nobody could dial it. >=: at the last tick the ack below still counts as live. */
    if (r->peer_starved_until[target] >= r->ticks)
        return EFS_ERR_BUSY;
    if (!(r->peer_ack_bits & (1u << target)) ||
        r->ticks - r->peer_ack_tick[target] > 2u*(uint64_t)r->heartbeat_ticks ||
        committed_term != r->current_term || r->match_index[target] < tail ||
        (r->ae_capped && r->durable_idx < tail))
        return EFS_ERR_BUSY;
    m.type = EFS_RAFT_MSG_TIMEOUT_NOW; m.to = target;
    m.last_log_index = tail; m.last_log_term = term;
    m.leader_commit = r->commit_index; m.prev_index = r->log_old;
    /* Fence admission first: send may deliver immediately or lose its reply.
     * Never resume leadership based on an ambiguous send failure. */
    rc = efs_raft_step_down(r);
    return rc != EFS_OK ? rc : send_msg(r, &m);
}

void efs_raft_allow_campaign(struct efs_raft *r, int on)
{
    /* Policy latch only: it cannot campaign while protocol entry points are
     * fenced by receive persistence. Disable/enable remains effective once
     * the owner completes; no term, log or read proof changes here. */
    if (r)
        r->allow_campaign = on ? 1 : 0;
}

/* Fresh read contact is not a request to persist an unrelated write tail.
 * Probe only a prefix this peer has acknowledged. Normal receive caps commit
 * to that matched prefix; an old/compacted hint safely falls back to zero.
 * Data replication and heartbeat timing remain on their ordinary paths. */
static int broadcast_read_probe(struct efs_raft *r)
{
    uint32_t mask=peer_mask(r);
    for (int to=0;to<EFS_RAFT_MAX_PEERS;to++) {
        if (to==r->id || !(mask&(1u<<to)))
            continue;
        struct efs_raft_msg m={0};
        m.type=EFS_RAFT_MSG_AE_REQ; m.to=to;
        m.vote_granted=1; /* Never clear an outstanding data batch. */
        /* Universal empty prefix grants only a fresh leadership vote. */
        /* This is a leadership vote, not replication or follower apply work.
         * The read floor remains r->read_index and the leader must apply it.
         * Ordinary data/commit heartbeats continue on their existing timer.
         * Keeping the wire prefix entirely zero also lets the host coalesce
         * superseded contexts and retire fully handled read-only probes. */
        m.leader_commit=0;
        int rc;
        rc=send_msg(r,&m); /* stamps this newly admitted read-round context */
        if (rc!=EFS_OK) return rc;
    }
    /* In particular do not reset hb_elapsed: read storms must not postpone
     * the ordinary data/commit heartbeat indefinitely. */
    return EFS_OK;
}

int efs_raft_read_begin(struct efs_raft *r)
{
    if (r && r->recv_persisting) return EFS_ERR_BUSY;
    if (!r)
        return EFS_ERR_INVAL;
    if (r->role != EFS_RAFT_LEADER)
        return EFS_ERR_NOT_PRIMARY;
    if (r->read_round == UINT64_MAX)
        return EFS_ERR_BUSY;
    if ((r->read_proven_round && (r->read_proven_term != r->current_term ||
         r->read_proven_cfg_old != r->log_old || r->read_proven_cfg_new != r->log_new)) ||
        (r->read_applied_round && (r->read_applied_term != r->current_term ||
         r->read_applied_cfg_old != r->log_old || r->read_applied_cfg_new != r->log_new)))
        read_proof_forget(r);
    /* Keep the first unfinished apply target, not a continuously moving latest
     * target. Once applied, retain it separately while later proofs catch up.
     * Both bounded records share every existing context invalidation. */
    if (r->read_proven_round && r->read_proven_index <= r->last_applied) {
        r->read_applied_index = r->read_proven_index;
        r->read_applied_round = r->read_proven_round;
        r->read_applied_term = r->read_proven_term;
        r->read_applied_cfg_old = r->read_proven_cfg_old;
        r->read_applied_cfg_new = r->read_proven_cfg_new;
        r->read_proven_round = r->read_proven_index = r->read_proven_term = 0;
        r->read_proven_cfg_old = r->read_proven_cfg_new = 0;
    }
    if (efs_raft_read_quorum(r)) {
        if (r->read_index <= r->last_applied) {
            r->read_applied_index = r->read_index;
            r->read_applied_round = r->read_round;
            r->read_applied_term = r->current_term;
            r->read_applied_cfg_old = r->read_cfg_old;
            r->read_applied_cfg_new = r->read_cfg_new;
        } else if (!r->read_proven_round) {
            r->read_proven_index = r->read_index;
            r->read_proven_round = r->read_round;
            r->read_proven_term = r->current_term;
            r->read_proven_cfg_old = r->read_cfg_old;
            r->read_proven_cfg_new = r->read_cfg_new;
        }
    }
    r->read_round++;
    r->read_cfg_old = r->log_old;
    r->read_cfg_new = r->log_new;
    r->read_index = r->commit_index;
    r->read_acks = 1u << r->id;
    r->read_in_flight = 1;
    if (solo(r))
        return apply_committed(r);
    return broadcast_read_probe(r);
}

/* Service matched durable-prefix stable-leader probes without waiting for
 * follower KV apply. Caller holds normal Raft serialization; incomplete log
 * batches, boot/config changes and unknown leaders stay on recv. An early ACK
 * grants heartbeat quorum only: requests owing commit/apply and replies owing
 * replication progress still pass through recv. The leader retains its own
 * applied-prefix barrier. Fully accounted empty traffic can be consumed. */
int efs_raft_read_control(struct efs_raft *r,const struct efs_raft_msg *in)
{
    uint64_t term=0;
    /* A stable ordinary append cohort cannot change its already durable
     * term/boot/configuration. A single ordinary append has the same stable
     * context. While its suffix fsync is off-lock, acknowledge
     * ONLY prefix-zero leadership contact from the same known leader. No log
     * access, timer mutation, replication ACK, apply or local read authority.
     * Send directly: send_msg would append this vote to the cohort's deferred
     * replication replies. Hard-state/truncate/configuration phases stay frozen. */
    if (r && in && r->recv_persisting && r->recv_vote_safe &&
        !r->storage_failed && r->role==EFS_RAFT_FOLLOWER &&
        !r->log_new && !r->app_new && r->log_old==r->app_old &&
        in->type==EFS_RAFT_MSG_AE_REQ && in->to==r->id && in->group==r->group &&
        in->from>=0 && in->from<EFS_RAFT_MAX_PEERS && in->from!=r->id &&
        in->from==r->leader && in->term==r->current_term &&
        r->peer_boot[in->from] &&
        (in->boot_id?in->boot_id:1)==r->peer_boot[in->from] &&
        is_voter(r,in->from) && is_voter(r,r->id) &&
        in->last_log_index && in->vote_granted==1 && !in->success &&
        !in->prev_index && !in->prev_term && !in->leader_commit &&
        !in->match_index && !in->last_log_term && !in->nentries) {
        struct efs_raft_msg reply={0};
        reply.type=EFS_RAFT_MSG_AE_REP;reply.from=r->id;reply.to=in->from;
        reply.group=r->group;reply.term=r->current_term;reply.boot_id=r->boot_id;
        reply.success=1;reply.vote_granted=1;reply.last_log_index=in->last_log_index;reply.starved=r->listener_starved;
        reply.refuses_image=r->image_refused; /* the one reply that does not pass send_msg */
        return r->send && r->send(r->net,&reply)==EFS_OK ? 1 : 0;
    }
    if (!r || !in || r->storage_failed || r->recv_persisting || r->recv_replies ||
        in->to!=r->id || in->group!=r->group ||
        in->from<0 || in->from>=EFS_RAFT_MAX_PEERS || in->from==r->id ||
        !r->peer_boot[in->from] ||
        (in->boot_id?in->boot_id:1)!=r->peer_boot[in->from] ||
        in->term!=r->current_term || in->nentries ||
        !is_voter(r,in->from) || !is_voter(r,r->id) ||
        r->log_new || r->app_new || r->log_old!=r->app_old)
        return 0;
    if (in->type==EFS_RAFT_MSG_AE_REQ) {
        if (r->role!=EFS_RAFT_FOLLOWER || r->leader!=in->from)
            return 0;
        /* Known current-term leader contact is liveness even when the
         * advertised commit still belongs to ordered receive. Normal
         * on_ae_req also resets before validating the prefix. Do not let a
         * queued heartbeat start a pre-vote just because its apply work
         * cannot bypass the pump. This grants no reply/read/replication
         * authority; all prefix and work checks below remain mandatory.
         * Frozen receive, pending configuration, boot and voter checks above
         * still refuse inspection without changing this timer. */
        reset_election(r);
        if (log_term(r,in->prev_index,&term)!=EFS_OK || term!=in->prev_term)
            return 0;
        /* Zero-context heartbeats can bypass only when no commit/apply
         * bookkeeping is owed. They never grant request-scoped authority. */
        if(!in->last_log_index && (in->leader_commit>r->last_applied ||
                                  r->commit_index>r->last_applied))return 0;
        struct efs_raft_msg reply={0};
        reply.type=EFS_RAFT_MSG_AE_REP;reply.to=in->from;
        reply.success=1;reply.vote_granted=in->vote_granted;reply.starved=r->listener_starved;
        reply.match_index=in->prev_index;reply.last_log_index=in->last_log_index;
        /* Send failure falls back to normal receive; duplicate read ACKs
         * cannot form an extra vote or grant another round's authority. */
        if(send_msg(r,&reply)!=EFS_OK)return 0;
        /* The same-term known leader's matched, previously persisted prefix
         * grants a heartbeat vote, not KV authority. If commit/apply work is
         * still owed, queue the request for normal recv after this early ACK.
         * Deferred log batches/failure are excluded above; the leader still
         * needs its own apply barrier before any read may complete. */
        return in->leader_commit<=r->last_applied &&
               r->commit_index<=r->last_applied ? 1 : 2;
    }
    if (in->type!=EFS_RAFT_MSG_AE_REP || r->role!=EFS_RAFT_LEADER || !in->success)
        return 0;
    uint64_t last=0,last_term=0;
    /* A probe preserves outstanding entry-batch bookkeeping; an ordinary
     * ACK can be consumed only when there is no entry batch to clear. At an exact
     * already-applied full prefix, normal recv would neither advance match,
     * send catch-up entries, commit nor apply. Account peer liveness here so
     * a late completed-round ACK need not obstruct the next fresh round.
     * Ordinary replies with new progress stay on recv. */
    /* A matched-prefix probe reply acknowledges no new entries, changes no
     * next/inflight state and carries no commit/apply work. Its current-term
     * contact is fully accounted even while an unrelated local tail exists.
     * Real progress replies retain the ordinary receive path. */
    int known_probe=in->vote_granted &&
        in->match_index<=r->match_index[in->from];
    int accounted=known_probe || ((in->vote_granted || !r->ae_inflight[in->from]) &&
        in->match_index==r->commit_index &&
        r->last_applied==r->commit_index &&
        r->match_index[r->id]==r->commit_index &&
        r->match_index[in->from]==in->match_index &&
        r->next_index[in->from]==in->match_index+1 &&
        last_log(r,&last,&last_term)==EFS_OK && last==r->commit_index);
    int current=r->read_in_flight==1 && in->last_log_index==r->read_round &&
        r->read_cfg_old==r->log_old && r->read_cfg_new==r->log_new;
    if (!accounted && !current)return 0;
    heard_stamp(r, in);
    if (accounted) {
        r->peer_ack_bits|=1u<<in->from;
        r->peer_ack_tick[in->from]=r->ticks;
        r->peer_reply_seq[in->from]=++r->reply_seq;
        r->peer_starved_until[in->from]=in->starved ? r->ticks+2u*(uint64_t)r->heartbeat_ticks : 0;
    }
    if (current) {
        r->read_acks|=1u<<in->from;
        if (r->last_applied>=r->read_index && quorum_ok(r,r->read_acks) &&
            read_own_term_committed(r))
            r->read_in_flight=2;
    }
    return accounted ? 1 : 2; /* Progress-bearing replies still need recv. */
}

int efs_raft_read_ready(const struct efs_raft *r)
{
    if (r && r->recv_persisting) return 0;
    if (!r)
        return 0;
    return r->read_in_flight == 2 && r->last_applied >= r->read_index;
}

int efs_raft_read_current(const struct efs_raft *r)
{
    if (r && r->recv_persisting) return 0;
    if (!r || r->role != EFS_RAFT_LEADER)
        return 0;
    return r->read_in_flight == 2 &&
           r->last_applied >= r->commit_index &&
           r->read_index >= r->commit_index;
}

int efs_raft_read_pending(const struct efs_raft *r)
{
    if (r && r->recv_persisting) return 0;
    return r && r->role == EFS_RAFT_LEADER && r->read_in_flight == 1;
}

uint64_t efs_raft_read_index(const struct efs_raft *r)
{
    if (r && r->recv_persisting) return 0;
    return r ? r->read_index : 0;
}

uint64_t efs_raft_read_context(const struct efs_raft *r)
{
    if (r && r->recv_persisting) return 0;
    if (!r || r->storage_failed || r->role!=EFS_RAFT_LEADER ||
        r->read_epoch==UINT64_MAX)
        return 0;
    return r->read_epoch;
}

int efs_raft_read_quorum(const struct efs_raft *r)
{
    if (r && r->recv_persisting) return 0;
    if (!r || r->storage_failed || r->role!=EFS_RAFT_LEADER ||
        !r->read_in_flight || r->read_cfg_old!=r->log_old ||
        r->read_cfg_new!=r->log_new || !quorum_ok(r,r->read_acks)) return 0;
    /* The same own-term commitment required by normal ReadIndex. */
    return read_own_term_committed((struct efs_raft *)r);
}

int efs_raft_read_proven(const struct efs_raft *r, uint64_t *round,
                          uint64_t *index)
{
    if (!round || !index) return 0;
    *round = *index = 0;
    if (r && r->recv_persisting) return 0;
    if (!r || r->storage_failed || r->role != EFS_RAFT_LEADER) return 0;
    int applied_valid = r->read_applied_round &&
        r->read_applied_term == r->current_term &&
        r->read_applied_cfg_old == r->log_old && r->read_applied_cfg_new == r->log_new;
    int pending_valid = r->read_proven_round &&
        r->read_proven_term == r->current_term &&
        r->read_proven_cfg_old == r->log_old && r->read_proven_cfg_new == r->log_new;
    int current = efs_raft_read_quorum(r);
    if (applied_valid && r->last_applied >= r->read_applied_index) {
        *round = r->read_applied_round; *index = r->read_applied_index;
    }
    if (pending_valid && r->last_applied >= r->read_proven_index &&
        r->read_proven_round > *round) {
        *round = r->read_proven_round; *index = r->read_proven_index;
    }
    if (current && r->last_applied >= r->read_index && r->read_round > *round) {
        *round = r->read_round; *index = r->read_index;
    }
    if (*round) return 1;
    if (pending_valid) {
        *round = r->read_proven_round; *index = r->read_proven_index;
    } else if (current) {
        *round = r->read_round; *index = r->read_index;
    }
    return *round != 0;
}

int efs_raft_read_done(const struct efs_raft *r)
{
    if (r && r->recv_persisting) return 0;
    return r && r->role == EFS_RAFT_LEADER && r->read_in_flight == 2;
}

int efs_raft_read_covers(const struct efs_raft *r, uint64_t want)
{
    if (r && r->recv_persisting) return 0;
    if (!r || r->role != EFS_RAFT_LEADER)
        return 0;
    return r->read_in_flight == 2 && r->read_index >= want &&
           r->last_applied >= r->read_index;
}

uint64_t efs_raft_read_round(const struct efs_raft *r)
{
    if (r && r->recv_persisting) return 0;
    return r ? r->read_round : 0;
}

