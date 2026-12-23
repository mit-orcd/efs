/* K261: a member forwards its ticket STATUS questions in batches. Included by raft_host.c;
 * tests/test_status_batch.c compiles it against stubs.
 *
 * Member side: one queue per lane group. A fragment thread joins the queue; while fewer than
 * STATUS_BATCH_OUT batches are out, it takes everything queued (at most 32) and sends it. A
 * question joins only a batch not yet sent, so the leader's proof starts after its fragment
 * arrived. No linger and no timer: a batch is what queued while the others were out.
 *
 * Leader side: one fresh proof after the whole batch arrived, then per ticket the checks of the
 * single form. Two bits per ticket in the reply's salt, the count echoed in its index; a bit
 * pair nobody wrote reads as "retry", never "admitted". */

#include "efs/condclock.h"

#define STATUS_BATCH_OUT 2
#define STATUS_RETRY 0u
#define STATUS_ADMITTED 1u
#define STATUS_REFUSED 2u
#define STATUS_FENCED 3u
#define STATUS_OWNER_ENTRY (16u + 4u + 4u) /* uuid, epoch, lane shard */
_Static_assert(EFS_PUT_TICKET_BATCH_MAX <= 32u, "two verdict bits per ticket in a 64-bit salt");

struct status_wait {
    struct status_wait *next;
    struct status_wait **slot; /* its place in a sender's list; NULL while still queued */
    const uint8_t *ticket;     /* the sender copies it under the lock */
    pthread_cond_t cv;
    int done;
    struct efs_msg_raft_mkfs_reply rep;
};

static struct status_queue {
    pthread_mutex_t mu;
    struct status_wait *head;
    unsigned out; /* batches sent and not yet answered */
} status_queues[2] = {{.mu = PTHREAD_MUTEX_INITIALIZER}, {.mu = PTHREAD_MUTEX_INITIALIZER}};

/* q->mu held on entry and on return; dropped around the exchange. */
static void status_send(struct efs_raft_host *h, uint8_t group, struct status_queue *q, int prefer_rid)
{
    uint8_t cmd[2 + EFS_PUT_TICKET_BATCH_MAX * EFS_PUT_TICKET_WIRE_LEN];
    struct status_wait *batch[EFS_PUT_TICKET_BATCH_MAX];
    uint32_t n = 0;
    while (q->head && n < EFS_PUT_TICKET_BATCH_MAX) {
        struct status_wait *w = q->head;
        q->head = w->next;
        memcpy(cmd + 2 + n * EFS_PUT_TICKET_WIRE_LEN, w->ticket, EFS_PUT_TICKET_WIRE_LEN);
        batch[n] = w;
        w->slot = &batch[n];
        n++;
    }
    cmd[0] = EFS_MD_REQ_PUT_TICKET_STATUS_BATCH;
    cmd[1] = (uint8_t)n;
    q->out++;
    pthread_mutex_unlock(&q->mu);
    /* The exchange gets the read budget of its own, not what is left of this thread's question. */
    struct efs_msg_raft_mkfs_reply rep = {.leader_hint = -1};
    uint64_t scope = efs_net_deadline_ms();
    efs_net_set_deadline_ms(0);
    int rc = host_remote_cmd(h, group, cmd, 2 + n * EFS_PUT_TICKET_WIRE_LEN, &rep, prefer_rid);
    efs_net_set_deadline_ms(scope);
    if (rc == EFS_OK && rep.index != n)
        rc = EFS_ERR_BUSY; /* not an answer to this batch: nobody in it is admitted */
    pthread_mutex_lock(&q->mu);
    q->out--;
    for (uint32_t i = 0; i < n; i++) {
        struct status_wait *w = batch[i];
        if (!w)
            continue; /* it left at its deadline */
        unsigned v = (unsigned)(rep.salt >> (2 * i)) & 3u;
        w->rep.leader_hint = rep.leader_hint;
        w->rep.rc = rc != EFS_OK          ? rc
                    : v == STATUS_ADMITTED ? EFS_OK
                    : v == STATUS_REFUSED  ? EFS_ERR_STALE
                    : v == STATUS_FENCED   ? EFS_ERR_FENCED
                                           : EFS_ERR_BUSY;
        w->rep.salt = w->rep.rc == EFS_OK ? EFS_PUT_TICKET_ADMITTED : 0;
        w->done = 1;
        pthread_cond_signal(&w->cv);
    }
    if (q->head)
        pthread_cond_signal(&q->head->cv); /* the oldest question still queued sends next */
}

/* One forwarded STATUS question; same contract as host_remote_cmd. It keeps the read budget
 * counted from its own arrival, queued or in flight. */
static int host_status_forward(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd,
                               uint32_t clen, struct efs_msg_raft_mkfs_reply *rep, int prefer_rid)
{
    memset(rep, 0, sizeof(*rep));
    rep->leader_hint = -1;
    if (clen != 1 + EFS_PUT_TICKET_WIRE_LEN)
        return rep->rc = EFS_ERR_INVAL;
    struct status_queue *q = &status_queues[group == EFS_RAFT_GROUP_SHARD2];
    struct status_wait me = {.ticket = cmd + 1, .rep = {.leader_hint = -1}};
    efs_cond_init(&me.cv);
    struct timespec end;
    efs_cond_deadline_us(&end, 1000ull * efs_net_remaining_ms(HOST_READ_TRIES * HOST_TICK_US / 1000));
    pthread_mutex_lock(&q->mu);
    struct status_wait **at = &q->head;
    while (*at)
        at = &(*at)->next;
    *at = &me;
    while (!me.done) {
        if (!me.slot && q->out < STATUS_BATCH_OUT) {
            status_send(h, group, q, prefer_rid);
            continue;
        }
        if (pthread_cond_timedwait(&me.cv, &q->mu, &end) != ETIMEDOUT || me.done)
            continue;
        if (me.slot) {
            *me.slot = NULL;
        } else {
            for (at = &q->head; *at != &me; at = &(*at)->next)
                ;
            *at = me.next;
        }
        if (q->head && q->out < STATUS_BATCH_OUT)
            pthread_cond_signal(&q->head->cv); /* this one may have been woken to send */
        me.rep.rc = EFS_ERR_BUSY;
        break;
    }
    pthread_mutex_unlock(&q->mu);
    pthread_cond_destroy(&me.cv);
    *rep = me.rep;
    return rep->rc;
}

/* Ticket i of a STATUS_BATCH command. Decoded one at a time: 32 of them overrun a frame. */
static int status_ticket(const uint8_t *cmd, uint32_t i, struct efs_put_ticket *t)
{
    return efs_put_ticket_decode(cmd + 2 + i * EFS_PUT_TICKET_WIRE_LEN, EFS_PUT_TICKET_WIRE_LEN, t);
}

/* The session owner's verdicts for every ticket in `want`, in one request to the leader of a
 * group this member does not lead. Anything but an answer leaves them BUSY. */
static void host_status_ask_owner(struct efs_raft_host *h, uint8_t owner, const uint8_t *batch,
                                  uint32_t want, int *admit)
{
    uint32_t n = batch[1];
    struct efs_put_ticket t;
    uint8_t cmd[2 + EFS_PUT_TICKET_BATCH_MAX * STATUS_OWNER_ENTRY];
    uint32_t m = 0, entry[EFS_PUT_TICKET_BATCH_MAX];
    for (uint32_t i = 0; i < n; i++) {
        if (!(want & (1u << i)))
            continue;
        uint8_t e[STATUS_OWNER_ENTRY];
        (void)status_ticket(batch, i, &t); /* the caller decoded every one */
        memcpy(e, t.id.client_uuid, 16);
        wr32be(e + 16, t.id.session_epoch);
        wr32be(e + 20, efs_kv_lane_shard(t.ino, t.ci % EFS_META_LANES));
        uint32_t j = 0;
        while (j < m && memcmp(cmd + 2 + j * STATUS_OWNER_ENTRY, e, sizeof(e)))
            j++;
        if (j == m)
            memcpy(cmd + 2 + m++ * STATUS_OWNER_ENTRY, e, sizeof(e));
        entry[i] = j;
    }
    cmd[0] = EFS_MD_REQ_SESSION_ADMIT_LIST;
    cmd[1] = (uint8_t)m;
    struct efs_msg_raft_mkfs_reply rep = {.leader_hint = -1};
    int rc = host_ask_leader(h, owner, cmd, 2 + m * STATUS_OWNER_ENTRY, &rep);
    for (uint32_t i = 0; i < n; i++) {
        if (!(want & (1u << i)))
            continue;
        unsigned v = rc == EFS_OK && rep.index == m ? (unsigned)(rep.salt >> (2 * entry[i])) & 3u : STATUS_RETRY;
        admit[i] = v == STATUS_ADMITTED ? EFS_OK : v == STATUS_REFUSED ? EFS_ERR_STALE : EFS_ERR_BUSY;
    }
}

static unsigned status_verdict(int rc, uint32_t state)
{
    if (rc == EFS_OK)
        return state == EFS_PUT_TICKET_ADMITTED ? STATUS_ADMITTED : STATUS_REFUSED;
    return rc == EFS_ERR_STALE || rc == EFS_ERR_PROTO || rc == EFS_ERR_NOT_FOUND ||
                   rc == EFS_ERR_UNREGISTERED
               ? STATUS_REFUSED
               : STATUS_RETRY;
}

/* [tag][n:1] then n tickets of this group's lanes, 1 <= n <= 32, any sessions. */
static void host_status_batch_serve(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd,
                                    uint32_t clen, struct efs_msg_raft_mkfs_reply *out)
{
    struct efs_put_ticket t;
    uint32_t n = clen >= 2 ? cmd[1] : 0;
    uint32_t far = 0; /* tickets whose session another group owns */
    if (!n || n > EFS_PUT_TICKET_BATCH_MAX || clen != 2 + n * EFS_PUT_TICKET_WIRE_LEN) {
        out->rc = EFS_ERR_INVAL;
        return;
    }
    for (uint32_t i = 0; i < n; i++) {
        if (status_ticket(cmd, i, &t) != EFS_OK ||
            group != efs_raft_shard_group(efs_kv_lane_shard(t.ino, t.ci % EFS_META_LANES))) {
            out->rc = EFS_ERR_INVAL;
            return;
        }
        if (efs_raft_shard_group(efs_kv_session_shard(t.id.client_uuid)) != group)
            far |= 1u << i;
    }
    struct host_view view;
    host_view_get(&h->gv, group, &view);
    if (!host_hosts(h, group) || !view.has || view.role != EFS_RAFT_LEADER) {
        out->rc = EFS_ERR_NOT_PRIMARY;
        out->leader_hint =
            view.has && !host_group_retired(h, group) && view.leader != h->raft_id ? view.leader : -1;
        return;
    }
    uint8_t other = group == EFS_RAFT_GROUP_SHARD ? EFS_RAFT_GROUP_SHARD2 : EFS_RAFT_GROUP_SHARD;
#if EFS_FAULTS
    if (getenv("EFS_FAULT_SESS_ASK_HOLD_FILE")) /* sync: test-only fault or debug hook */
        fprintf(stderr, "host-fault: status batch tickets=%u far=%u\n", n, (unsigned)__builtin_popcount(far));
#endif
    int admit[EFS_PUT_TICKET_BATCH_MAX], hint = -1;
    for (uint32_t i = 0; i < n; i++)
        admit[i] = EFS_ERR_BUSY;
    /* Every proof below begins here, after the whole batch arrived. */
    uint8_t covered = 0;
    if (far && host_leads_view(h, other)) {
        if (host_read_index_pair(h, other, group, &hint) == EFS_OK)
            covered = (uint8_t)((1u << group) | (1u << other));
    } else if (far) {
        host_status_ask_owner(h, other, cmd, far, admit);
    }
    if (!covered) {
        int rc = host_read_index(h, group, &hint);
        if (rc != EFS_OK) {
            out->rc = rc;
            out->leader_hint = hint;
            return;
        }
        covered = (uint8_t)(1u << group);
    }
    uint64_t salt = 0;
    for (uint32_t i = 0; i < n; i++) {
        (void)status_ticket(cmd, i, &t);
        uint32_t shard = efs_kv_lane_shard(t.ino, t.ci % EFS_META_LANES), state = 0;
        if (!(far & (1u << i)) || (covered & (1u << other))) {
            uint8_t admission[HOST_SESS_REG_LEN] = {EFS_MD_CMD_SESSION, EFS_MD_SESS_ESTABLISH};
            memcpy(admission + 2, t.id.client_uuid, 16);
            wr32be(admission + 18, t.id.session_epoch);
            wr32be(admission + 22, shard);
            admit[i] = host_session_establish_admit_covered(h, admission, sizeof(admission), group, &hint, covered);
        }
        int rc = admit[i];
        if (rc == EFS_OK)
            rc = efs_session_accept(h->kv, shard, t.id.client_uuid, t.id.session_epoch);
        if (rc == EFS_OK)
            rc = efs_put_ticket_get(h->kv, &t, &state);
        /* FENCED comes only from efs_session_accept above, and the asking member seals its floor
         * on it. A session owner never says it, here or in the single form: STALE or PROTO. */
        salt |= (uint64_t)(rc == EFS_ERR_FENCED ? STATUS_FENCED : status_verdict(rc, state)) << (2 * i);
    }
    out->rc = EFS_OK;
    out->index = n;
    out->salt = salt;
}

/* [tag][m:1] then m times [uuid:16][epoch:4][lane shard:4], every session owned by this group. */
static void host_status_owner_serve(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd,
                                    uint32_t clen, struct efs_msg_raft_mkfs_reply *out)
{
    uint32_t m = clen >= 2 ? cmd[1] : 0;
    if (!m || m > EFS_PUT_TICKET_BATCH_MAX || clen != 2 + m * STATUS_OWNER_ENTRY) {
        out->rc = EFS_ERR_INVAL;
        return;
    }
    for (uint32_t i = 0; i < m; i++) {
        const uint8_t *e = cmd + 2 + i * STATUS_OWNER_ENTRY;
        if (rd32be(e + 20) >= EFS_SESSION_BITS || efs_raft_shard_group(efs_kv_session_shard(e)) != group) {
            out->rc = EFS_ERR_INVAL;
            return;
        }
    }
    if (!host_leads_view(h, group)) {
        out->rc = EFS_ERR_NOT_PRIMARY;
        out->leader_hint = host_hint_leader(h, group);
        return;
    }
#if EFS_FAULTS
    host_fault_hold_file("EFS_FAULT_SESS_ASK_HOLD_FILE"); /* silent, still leading */
#endif
    int hint = -1, rc = host_read_index(h, group, &hint); /* after the whole list arrived */
    if (rc != EFS_OK) {
        out->rc = rc;
        out->leader_hint = hint;
        return;
    }
    uint64_t salt = 0;
    for (uint32_t i = 0; i < m; i++) {
        const uint8_t *e = cmd + 2 + i * STATUS_OWNER_ENTRY;
        uint8_t admission[HOST_SESS_REG_LEN] = {EFS_MD_CMD_SESSION, EFS_MD_SESS_ESTABLISH};
        memcpy(admission + 2, e, 20);
        memcpy(admission + 22, e + 20, 4);
        rc = host_session_establish_admit_covered(h, admission, sizeof(admission),
                                                  efs_raft_shard_group(rd32be(e + 20)), &hint,
                                                  (uint8_t)(1u << group));
        salt |= (uint64_t)status_verdict(rc, EFS_PUT_TICKET_ADMITTED) << (2 * i);
    }
    out->rc = EFS_OK;
    out->index = m;
    out->salt = salt;
}
