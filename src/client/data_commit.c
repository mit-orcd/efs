#include "client_internal.h"
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "progress.h"
#include "degraded_reason.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* K35 (D42): fsync proves durability per stripe, never per cluster.
 *
 * Every acknowledged fragment of every PUT object is recorded here with the
 * node's acknowledgement sequence and the PUT verifier (boot epoch) of the
 * incarnation that acknowledged it, and the root and barrier position it
 * was acknowledged at (K110). fsync COMMITs only the nodes holding the
 * file's unproven fragments; a fragment is durable when a COMMIT sent after
 * its acknowledgement succeeds with the same verifier. A verifier that
 * changed before the COMMIT is a lost fragment (the payload may have been
 * released already: never resent, never forgotten) unless the node's COMMIT
 * history proves that incarnation's last completed barrier covered the
 * fragment's position on its root. A lost fragment stays lost.
 *
 * A stripe is proven when two or three fragments are durable and a third
 * that is not is covered by a durable degraded mark: the one its
 * publication carried (W154, never acknowledged) or one this fsync
 * proposes (EFS_MD_CMD_DEGRADED_MARK) before it returns. Fewer than two
 * durable fragments, or a mark that cannot be written, is EIO with the
 * stripe named in the log; the record stays, so a later fsync proves it
 * again or fails again. A proven stripe leaves the table. */
#define FRAG_PENDING 1 /* acknowledged, not yet proven */
#define FRAG_DURABLE 2 /* COMMIT from the acknowledging incarnation */
#define FRAG_LOST 3    /* that node's COMMIT came from another incarnation */
#define FRAG_MISSING 4 /* never acknowledged: published degraded (W154) */
#define FRAG_MARKED 5  /* marked degraded after publication (K35) */

struct stripe {
    efs_ino_t ino;
    uint64_t inode_gen, object;
    uint32_t ci;
    uint32_t next; /* inode bucket chain or free list: index + 1, 0 ends */
    uint32_t prev; /* previous inode-bucket entry, 0 at head */
    uint32_t hash_next; /* exact (ino, ci, object) lookup chain */
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint64_t seq[EFS_NUM_FRAGMENTS], epoch[EFS_NUM_FRAGMENTS], ack[EFS_NUM_FRAGMENTS];
    uint8_t state[EFS_NUM_FRAGMENTS];
    uint8_t counted_on_write; /* a two-fragment PUT already included in the mount total */
    uint8_t suspect; /* K490: a bit per fragment whose member has had a miss since; once published only a proof counts */
    struct efs_put_ticket ticket; /* K344: the identity, length and BLAKE3 a restarted member proves a fragment by */
    uint8_t published; /* this object had a successful REPORT/receipt */
    uint8_t closed; /* durable ticket settlement forbids any later publication */
};

#define STRIPE_BUCKETS (1u << 16)
#ifndef STRIPE_CAP
#define STRIPE_CAP (1u << 18) /* records; a full table is swept first */
#endif
#define COMMIT_NODES 64
_Static_assert(EFS_MAX_NODES < COMMIT_NODES, "node ids index the COMMIT tables");

static pthread_mutex_t commit_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t node_acked[COMMIT_NODES];
static uint64_t finds_epoch[COMMIT_NODES]; /* K490: the last (verifier, miss count) each node answered; commit_mu */
static uint32_t finds_seen[COMMIT_NODES];
static struct stripe *g_st;
static uint32_t g_st_cap, g_st_used, g_st_live, g_st_free;
static uint32_t g_bucket[STRIPE_BUCKETS];
static uint32_t g_identity[STRIPE_BUCKETS];
#ifndef EFS_COMMIT_LOOKUP_PROBE
#define EFS_COMMIT_LOOKUP_PROBE() ((void)0)
#endif
/* One sweep at a time; PUTs that meet a full table wait for it. */
static pthread_mutex_t sweep_mu = PTHREAD_MUTEX_INITIALIZER;

uint64_t efs_client_commit_note(efs_node_id_t node)
{
    if (node >= COMMIT_NODES)
        return 0;
    pthread_mutex_lock(&commit_mu);
    uint64_t seq = ++node_acked[node];
    pthread_mutex_unlock(&commit_mu);
    return seq;
}

static uint32_t bucket_of(efs_ino_t ino)
{
    uint64_t h = (uint64_t)ino * 0x9E3779B97F4A7C15ull;
    return (uint32_t)(h >> 48) & (STRIPE_BUCKETS - 1);
}

/* An inode bucket is useful for fsync's one-file snapshot, but a large
 * file puts every chunk in that bucket. Exact lookups must also hash the
 * chunk and PUT object: searching the inode chain at each PUT and again
 * while folding COMMIT replies made both paths quadratic in file size. */
static uint32_t identity_bucket(efs_ino_t ino, uint32_t ci, uint64_t object)
{
    uint64_t h = (uint64_t)ino * 0x9E3779B97F4A7C15ull ^
                 (uint64_t)ci * 0xBF58476D1CE4E5B9ull ^ object;
    h ^= h >> 30;
    h *= 0xBF58476D1CE4E5B9ull;
    h ^= h >> 27;
    h *= 0x94D049BB133111EBull;
    h ^= h >> 31;
    return (uint32_t)h & (STRIPE_BUCKETS - 1);
}

/* Caller holds commit_mu. */
static struct stripe *stripe_find(efs_ino_t ino, uint32_t ci, uint64_t object)
{
    for (uint32_t at = g_identity[identity_bucket(ino, ci, object)]; at;
         at = g_st[at - 1].hash_next) {
        EFS_COMMIT_LOOKUP_PROBE();
        struct stripe *p = &g_st[at - 1];
        if (p->ino == ino && p->ci == ci && p->object == object)
            return p;
    }
    return NULL;
}

/* Caller holds commit_mu. */
static void stripe_remove(efs_ino_t ino, uint32_t ci, uint64_t object)
{
    uint32_t *link = &g_identity[identity_bucket(ino, ci, object)];
    while (*link) {
        EFS_COMMIT_LOOKUP_PROBE();
        uint32_t at = *link;
        struct stripe *p = &g_st[at - 1];
        if (p->ino == ino && p->ci == ci && p->object == object) {
            *link = p->hash_next;
            if (p->prev)
                g_st[p->prev - 1].next = p->next;
            else
                g_bucket[bucket_of(ino)] = p->next;
            if (p->next)
                g_st[p->next - 1].prev = p->prev;
            memset(p, 0, sizeof(*p));
            p->next = g_st_free;
            g_st_free = at;
            g_st_live--;
            return;
        }
        link = &p->hash_next;
    }
}

/* Caller holds commit_mu. EFS_ERR_NOMEM when full. */
static int stripe_insert(const struct stripe *s)
{
    uint32_t at;
    if (g_st_free) {
        at = g_st_free;
        g_st_free = g_st[at - 1].next;
    } else {
        if (g_st_used == g_st_cap) {
            uint32_t cap = g_st_cap ? g_st_cap * 2 : 1024;
            if (cap > STRIPE_CAP)
                cap = STRIPE_CAP;
            if (cap == g_st_cap)
                return EFS_ERR_NOMEM;
            struct stripe *nv = realloc(g_st, (size_t)cap * sizeof(*nv));
            if (!nv)
                return EFS_ERR_NOMEM;
            g_st = nv;
            g_st_cap = cap;
        }
        at = ++g_st_used;
    }
    struct stripe *p = &g_st[at - 1];
    *p = *s;
    uint32_t b = bucket_of(s->ino);
    p->prev = 0;
    p->next = g_bucket[b];
    if (p->next)
        g_st[p->next - 1].prev = at;
    g_bucket[b] = at;
    b = identity_bucket(s->ino, s->ci, s->object);
    p->hash_next = g_identity[b];
    g_identity[b] = at;
    g_st_live++;
    return EFS_OK;
}

static int stripe_note_locked(const struct efs_put_ticket *t,
                              const uint64_t seq[EFS_NUM_FRAGMENTS],
                              const uint64_t epoch[EFS_NUM_FRAGMENTS],
                              const uint64_t ack[EFS_NUM_FRAGMENTS])
{
    struct stripe *p = stripe_find(t->ino, t->ci, t->object);
    if (p) {
        /* The same object again (a resent ticket): a new acknowledgement
         * of a fragment not yet proven replaces the older one. */
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (!seq[i]) {
                p->counted_on_write = 1;
            } else if (p->state[i] == FRAG_PENDING || p->state[i] == FRAG_MISSING ||
                       p->state[i] == FRAG_LOST) {
                p->state[i] = FRAG_PENDING;
                p->suspect &= (uint8_t)~(1u << i);
                p->seq[i] = seq[i];
                p->epoch[i] = epoch[i];
                p->ack[i] = ack[i];
            }
        }
        return EFS_OK;
    }
    struct stripe s;
    memset(&s, 0, sizeof(s));
    s.ticket = *t;
    s.ino = t->ino;
    s.inode_gen = t->inode_gen;
    s.object = t->object;
    s.ci = t->ci;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        s.nodes[i] = t->nodes[i];
        s.seq[i] = seq[i];
        s.epoch[i] = epoch[i];
        s.ack[i] = ack[i];
        s.state[i] = seq[i] ? FRAG_PENDING : FRAG_MISSING;
        if (!seq[i]) s.counted_on_write = 1;
    }
    return stripe_insert(&s);
}

static int stripe_prove(efs_ino_t ino, int all);

int efs_client_stripe_note(const struct efs_put_ticket *t,
                           const uint64_t seq[EFS_NUM_FRAGMENTS],
                           const uint64_t epoch[EFS_NUM_FRAGMENTS],
                           const uint64_t ack[EFS_NUM_FRAGMENTS])
{
    int acked = 0;
    if (!t || !t->ino || !t->object || !t->inode_gen)
        return EFS_ERR_INVAL;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        if (!t->nodes[i] || t->nodes[i] >= COMMIT_NODES || (seq[i] && !epoch[i]))
            return EFS_ERR_INVAL;
        acked += seq[i] != 0;
    }
    if (acked < 2)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&commit_mu);
    int rc = stripe_note_locked(t, seq, epoch, ack);
    pthread_mutex_unlock(&commit_mu);
    if (rc != EFS_ERR_NOMEM)
        return rc;
    /* Full: prove every recorded stripe (COMMIT, marks) and retry once. A
     * table that stays full refuses the PUT rather than forget a record. */
    pthread_mutex_lock(&sweep_mu);
    pthread_mutex_lock(&commit_mu);
    rc = stripe_note_locked(t, seq, epoch, ack);
    pthread_mutex_unlock(&commit_mu);
    if (rc == EFS_ERR_NOMEM) {
        (void)stripe_prove(0, 1);
        pthread_mutex_lock(&commit_mu);
        rc = stripe_note_locked(t, seq, epoch, ack);
        pthread_mutex_unlock(&commit_mu);
    }
    pthread_mutex_unlock(&sweep_mu);
    if (rc == EFS_ERR_NOMEM) {
        fprintf(stderr, "data-commit: %u unproven stripes recorded (cap %u); refusing "
                "PUT ino=%llu chunk=%u until fsync proves them\n", g_st_live,
                (unsigned)STRIPE_CAP, (unsigned long long)t->ino, t->ci);
        rc = EFS_ERR_BUSY;
    }
    return rc;
}

/* REPORT success proves publication, not storage durability. A snapshot taken
 * before this notification must still treat NOT_FOUND as "possibly not yet". */
void efs_client_stripes_published(const struct efs_chunk_rec *recs, uint32_t count)
{
    if (!recs) return;
    pthread_mutex_lock(&commit_mu);
    for (uint32_t i = 0; i < count; i++) {
        struct stripe *s = stripe_find(recs[i].ino, recs[i].chunk_index,
                                      recs[i].chunk_generation);
        if (s && s->inode_gen == recs[i].file_generation)
            s->published = 1;
    }
    pthread_mutex_unlock(&commit_mu);
}

/* A durable ticket floor closes publication but says nothing about whether
 * the object ever published. Only a subsequent NOT_FOUND can retire it. */
void efs_client_stripe_closed(const struct efs_put_ticket *ticket)
{
    if (!ticket) return;
    pthread_mutex_lock(&commit_mu);
    struct stripe *s = stripe_find(ticket->ino, ticket->ci, ticket->object);
    if (s && s->inode_gen == ticket->inode_gen) s->closed = 1;
    pthread_mutex_unlock(&commit_mu);
}

/* K490. Caller holds commit_mu. The node's miss count differs from what was last seen under this verifier (0 for a
 * verifier not seen): it may have lost anything it has acknowledged, so none of that is taken on its word. */
static void node_finds_note(efs_node_id_t node, uint64_t epoch, uint32_t finds)
{
    uint32_t was = finds_epoch[node] == epoch ? finds_seen[node] : 0;
    finds_epoch[node] = epoch;
    finds_seen[node] = finds;
    if (finds == was)
        return;
    for (uint32_t k = 0; k < g_st_used; k++) {
        struct stripe *p = &g_st[k];
        for (int i = 0; p->ino && i < EFS_NUM_FRAGMENTS; i++) {
            if (p->nodes[i] != node || p->state[i] == FRAG_MISSING || p->state[i] == FRAG_MARKED)
                continue;
            p->suspect |= (uint8_t)(1u << i);
            if (p->state[i] == FRAG_DURABLE && p->published)
                p->state[i] = FRAG_PENDING;
        }
    }
}

struct commit_group {
    pthread_mutex_t mu;
    struct efs_cv cv;
    unsigned completed;
    uint64_t answered_ms; /* the last COMMIT answered OK; 0 none */
};
struct commit_job {
    efs_node_id_t node;
    uint64_t target, epoch, deadline;
    int rc, done; /* published under group->mu */
    struct commit_group *group;
    struct efs_data_commit_history *hist; /* the node's barrier history (K110) */
    uint32_t nhist;
    uint32_t finds; /* K490: the reply's count of reads that found no fragment */
};

/* Did the node's earlier incarnation `epoch` complete a barrier covering a
 * fragment acknowledged at `ack` (root in the top byte, then the position)? */
static int history_covers(const struct commit_job *j, uint64_t epoch, uint64_t ack)
{
    uint64_t pos = ack & EFS_PUT_POS_MASK;
    if (!pos)
        return 0;
    for (uint32_t k = 0; k < j->nhist; k++)
        if (j->hist[k].verifier == epoch && j->hist[k].root == (ack >> 56) &&
            pos <= j->hist[k].position)
            return 1;
    return 0;
}

/* One COMMIT. rc OK with the reply's verifier in epoch, or the failure. */
static void *commit_one(void *arg)
{
    struct commit_job *j = arg;
    uint64_t saved = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(j->deadline);
    j->rc = EFS_ERR_NET;
    /* COMMIT is idempotent. A planned restart leaves an old pooled socket;
     * retry transport failure once with a new connection, inside the same
     * deadline and acknowledged snapshot. Never retry a verifier/error reply. */
    for(unsigned attempt=0;attempt<2;attempt++) {
        struct efs_conn *conn = efs_client_conn_get(j->node);
        if (conn) {
            uint8_t type = 0; void *reply = NULL; uint32_t bytes = 0;
            int sent = efs_conn_send_msg(conn, EFS_MSG_DATA_COMMIT, NULL, 0);
            /* K106 (a): COMMIT is idempotent, so a member that halted with it in flight is cut by the node-waiter
             * verdict like any replay-safe wait (a real exchange after EFS_NODE_PROBE_MS; silence marks the member
             * down and shuts this conn): the recv fails at once, the stripe is not proven on this member and the
             * caller's quorum rule takes the degraded path, instead of waiting the transport timeout. */
            if (!sent)
                efs_client_conn_await_commit(j->node, conn);
            if (sent || efs_conn_recv_msg(conn, &type, &reply, &bytes)) {
                efs_client_conn_drop(j->node, conn);
            } else {
                efs_client_node_note_reply(j->node); /* K106: proof the member answers */
                efs_client_conn_release(j->node, conn);
                if (type == EFS_MSG_DATA_COMMIT_REPLY && efs_data_commit_reply_ok(reply, bytes)) {
                    const struct efs_msg_data_commit_reply *r = reply;
                    free(j->hist);
                    j->hist = NULL;
                    j->nhist = 0;
                    if (r->rc == EFS_OK && r->history &&
                        (j->hist = malloc(r->history * sizeof(*j->hist)))) {
                        memcpy(j->hist, r + 1, r->history * sizeof(*j->hist));
                        j->nhist = r->history;
                    }
                    /* A refusal (failed barrier, uncertain recovery) proves
                     * nothing on this node. */
                    j->rc = r->rc == EFS_OK && r->boot_epoch ? EFS_OK : EFS_ERR_IO;
                    j->epoch = r->boot_epoch;
                    j->finds = r->reserved;
                } else {
                    j->rc = EFS_ERR_PROTO;
                }
            }
            free(reply);
        }
        if(j->rc!=EFS_ERR_NET)break;
        /* A peer that restarted inside the client's down cooldown is
         * listening again before any checkout re-probes it; probe it here
         * rather than leave its fragments unproven. */
        if (!conn && !efs_client_node_reprobe(j->node))
            break;
    }
    efs_client_rpc_set_deadline_ms(saved);
    pthread_mutex_lock(&j->group->mu);
    j->done = 1;
    j->group->completed++;
    if (j->rc == EFS_OK) /* a refusal or a failure is no progress */
        j->group->answered_ms = efs_wait_now_ms();
    efs_cv_broadcast(&j->group->cv);
    pthread_mutex_unlock(&j->group->mu);
    return NULL;
}

/* K171: wait for the COMMITs, then let the metadata proof start: when all
 * have ended, or at the proof reserve before the end (`deadline`, or an
 * enclosing scope's earlier one). Never earlier: the proof marks a fragment
 * whose COMMIT still runs as degraded, and a slow member answers. At the
 * reserve it must: two durable fragments take their mark while there is time.
 * An operation with no end (a scope without one, no thread deadline) keeps no
 * reserve: it waits for every COMMIT, each ended by its own `deadline`.
 * Answers are progress of an operation around this one. */
static void commit_group_wait(struct commit_group *g, unsigned n, uint64_t deadline)
{
    const struct efs_wait_scope *outer = efs_wait_current();
    if (outer && outer->absolute_ms && outer->absolute_ms < deadline)
        deadline = outer->absolute_ms;
    const int no_end = outer && !outer->absolute_ms && !efs_net_deadline_ms();
    uint64_t now = efs_wait_now_ms(), answered = 0;
    uint64_t reserve = deadline > now ? (deadline - now) / 4 : 0;
    if (reserve > 5000) reserve = 5000;
    uint64_t proof_at = deadline - reserve;
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&g->mu);
    for (;;) {
        if (g->answered_ms != answered) {
            answered = g->answered_ms;
            efs_wait_event(); /* progress of an operation around this one */
        }
        now = efs_wait_now_ms();
        if (g->completed >= n || (!no_end && now >= proof_at))
            break;
        /* Inside a scope a wait also ends for lack of progress: not this one. */
        efs_wait_moved(&w, now);
        if (efs_wait_cond(&w, &g->cv, &g->mu, NULL, no_end ? 0 : proof_at) != EFS_OK)
            break;
    }
    pthread_mutex_unlock(&g->mu);
    efs_wait_end(&w, NULL);
}

static char frag_letter(uint8_t st)
{
    return st == FRAG_DURABLE ? 'D' : st == FRAG_PENDING ? 'P' : st == FRAG_LOST ? 'L' :
           st == FRAG_MISSING ? 'M' : st == FRAG_MARKED ? 'K' : '?';
}

/* K344: ask the restarted member to prove up to EFS_DATA_PROVE_MAX fragments (exact identity from the
 * client's record; the member verifies them and runs one barrier). EFS_OK with a verdict each, or the
 * failure: nothing is then proven. Idempotent, so a transport failure is retried once like COMMIT. */
static int prove_rpc(efs_node_id_t node, const struct stripe *const *st, const int *slot_of, uint32_t n,
                     uint64_t deadline, uint32_t verdict[])
{
    uint8_t req[sizeof(struct efs_msg_data_prove) + EFS_DATA_PROVE_MAX * sizeof(struct efs_data_prove_item)];
    struct efs_msg_data_prove *q = (void *)req;
    struct efs_data_prove_item *it = (void *)(q + 1);
    memset(req, 0, sizeof(req));
    q->count = n;
    for (uint32_t k = 0; k < n; k++) {
        int rc = efs_put_ticket_encode(&st[k]->ticket, it[k].ticket);
        if (rc != EFS_OK)
            return rc;
        it[k].slot = (uint32_t)slot_of[k];
    }
    uint64_t saved = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(deadline);
    int rc = EFS_ERR_NET;
    for (unsigned attempt = 0; attempt < 2 && rc == EFS_ERR_NET; attempt++) {
        struct efs_conn *conn = efs_client_conn_get(node);
        if (conn) {
            uint8_t type = 0; void *reply = NULL; uint32_t bytes = 0;
            if (efs_conn_send_msg(conn, EFS_MSG_DATA_PROVE, req,
                                  (uint32_t)(sizeof(*q) + n * sizeof(*it))) ||
                efs_conn_recv_msg(conn, &type, &reply, &bytes)) {
                efs_client_conn_drop(node, conn);
            } else {
                efs_client_node_note_reply(node);
                efs_client_conn_release(node, conn);
                if (type == EFS_MSG_DATA_PROVE_REPLY && efs_data_prove_reply_ok(reply, bytes, n)) {
                    memcpy(verdict, (const struct efs_msg_data_prove_reply *)reply + 1, n * sizeof(uint32_t));
                    rc = EFS_OK;
                } else {
                    rc = EFS_ERR_PROTO; /* no verdicts (an older member, a refusal): not proven */
                }
            }
            free(reply);
        } else if (!efs_client_node_reprobe(node)) {
            break;
        }
    }
    efs_client_rpc_set_deadline_ms(saved);
    return rc;
}

static void stripe_log(const char *what, const struct stripe *s, int durable,
                       const char *why, int rc)
{
    fprintf(stderr, "%s ino=%llu chunk=%u gen=%llx nodes=%u,%u,%u fragments=%c%c%c: "
            "%d of 3 durable; %s (rc=%d)\n", what, (unsigned long long)s->ino, s->ci,
            (unsigned long long)s->object, (unsigned)s->nodes[0], (unsigned)s->nodes[1],
            (unsigned)s->nodes[2], frag_letter(s->state[0]), frag_letter(s->state[1]),
            frag_letter(s->state[2]), durable, why, rc);
}

/* Closure/publication is a fence against a later publication of this
 * object, not proof of absence. The caller must read metadata afterwards. */
static int stripe_close_for_absence(struct stripe *s)
{
    if (s->published || s->closed) return EFS_OK;
    int rc = efs_client_put_terminal(s->ino, s->inode_gen, s->ci, s->object);
    pthread_mutex_lock(&commit_mu);
    struct stripe *live = stripe_find(s->ino, s->ci, s->object);
    int closed = live && live->inode_gen == s->inode_gen && live->closed;
    pthread_mutex_unlock(&commit_mu);
    if (rc == EFS_OK || closed) {
        s->closed = 1;
        return EFS_OK;
    }
    return rc;
}

/* 0 when the clock cannot be read. */
static uint64_t sweep_now_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return 0;
    return (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static int sweep_expired(uint64_t deadline)
{
    uint64_t now = sweep_now_ms();
    return !now || now >= deadline;
}

/* K125/K111: one durable fragment, one open slot `open` and one never
 * acknowledged slot. The leader clears the never-acknowledged slot's degraded
 * mark only after it rebuilt that fragment durably, and the mark RPC answers
 * STALE while that mark stands, so a mark for `open` that succeeds proves the
 * rebuilt slot is the second durable fragment. Every other answer fails
 * closed (the caller falls back to the absence check). */
static int slot_rebuilt(const struct stripe *s, int open, uint64_t deadline)
{
    if (sweep_expired(deadline))
        return 0;
    int rc = efs_client_rpc_degraded_mark(s->ino, s->inode_gen, s->object, s->ci,
                                          (uint32_t)open, s->nodes[open]);
    return rc == EFS_OK && !sweep_expired(deadline);
}

/* Prove the recorded stripes of `ino` (all of them when `all`). */
static int stripe_prove(efs_ino_t ino, int all)
{
    struct commit_job jobs[COMMIT_NODES];
    pthread_t th[COMMIT_NODES];
    int started[COMMIT_NODES] = {0}, slot[COMMIT_NODES], n = 0;
    uint64_t target[COMMIT_NODES] = {0};
    struct stripe *snap = NULL;
    uint32_t ns = 0, cap = 0;
    uint64_t deadline = sweep_now_ms();
    if (!deadline)
        return EFS_ERR_IO;
    deadline += 60000; /* the COMMITs; without a scope that has no end, the proof too */
    uint64_t parent = efs_client_rpc_deadline_ms();
    if (parent && parent < deadline)
        deadline = parent;
    /* K171: an operation with no end bounds its proof by progress instead. */
    const struct efs_wait_scope *scope = efs_wait_current();
    const int no_end = !parent && scope && !scope->absolute_ms;

    pthread_mutex_lock(&commit_mu);
    for (uint32_t b = all ? 0 : bucket_of(ino); b < STRIPE_BUCKETS; b++) {
        for (uint32_t at = g_bucket[b]; at; at = g_st[at - 1].next) {
            const struct stripe *p = &g_st[at - 1];
            if (!all && p->ino != ino)
                continue;
            if (ns == cap) {
                uint32_t nc = cap ? cap * 2 : 64;
                struct stripe *nv = realloc(snap, (size_t)nc * sizeof(*nv));
                if (!nv) {
                    pthread_mutex_unlock(&commit_mu);
                    free(snap);
                    return EFS_ERR_NOMEM;
                }
                snap = nv;
                cap = nc;
            }
            snap[ns++] = *p;
        }
        if (!all)
            break;
    }
    for (efs_node_id_t node = 0; node < COMMIT_NODES; node++)
        target[node] = node_acked[node];
    pthread_mutex_unlock(&commit_mu);
    if (!ns)
        return EFS_OK; /* nothing this client wrote is unproven */

    uint8_t *attempted = calloc(ns, 1);
    if (!attempted) {
        free(snap);
        return EFS_ERR_NOMEM;
    }
    struct commit_group group = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = EFS_CV_INIT };

    uint64_t need = 0;
    for (uint32_t k = 0; k < ns; k++)
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            if (snap[k].state[i] == FRAG_PENDING ||
                (snap[k].state[i] == FRAG_LOST && snap[k].published && (snap[k].suspect >> i & 1)))
                need |= 1ull << snap[k].nodes[i]; /* K490: a lost copy may have been rebuilt: asked again */
    for (efs_node_id_t node = 0; node < COMMIT_NODES; node++) {
        slot[node] = -1;
        if (!(need & (1ull << node)))
            continue;
        jobs[n] = (struct commit_job){ .node = node, .target = target[node],
                                       .deadline = deadline, .rc = EFS_ERR_NET, .group = &group };
        slot[node] = n;
        started[n] = pthread_create(&th[n], NULL, commit_one, &jobs[n]) == 0;
        if (!started[n])
            commit_one(&jobs[n]);
        n++;
    }
    /* Do not shorten any storage RPC or reset/extend the enclosing budget. */
    commit_group_wait(&group, (unsigned)n, deadline);
    if (efs_wait_cancelled()) {
        /* K171: a COMMIT may still run. Nothing is folded, marked or closed:
         * every stripe stays recorded for the next proof. */
        for (int i = 0; i < n; i++) {
            if (started[i])
                pthread_join(th[i], NULL);
            free(jobs[i].hist);
        }
        pthread_mutex_destroy(&group.mu);
        free(attempted);
        free(snap);
        return EFS_ERR_BUSY;
    }
    /* One clock for the whole proof: B after its start or its last proof. */
    if (no_end)
        deadline = sweep_now_ms() + EFS_WAIT_B_MS;

    int rc = EFS_OK, expired_logged = 0;
    unsigned logged = 0, prove_logged = 0, marked = 0, remaining = ns, by_history = 0, by_verify = 0, lost_frags = 0;
    struct prove_todo { uint32_t k; int i; } *todo = malloc((size_t)ns * EFS_NUM_FRAGMENTS * sizeof(*todo));
    const char *what = all ? "data-commit sweep" : "fsync";
    efs_client_rpc_set_deadline_ms(deadline);
    for (int pass = 0; pass < 2; pass++) {
        if (pass) {
            /* Stack jobs and checked-out connections never outlive fsync.
             * A late reply can still prove a third fragment, but cannot
             * invalidate an earlier durable degraded proof. */
            for (int i = 0; i < n; i++)
                if (started[i]) pthread_join(th[i], NULL);
            if (!remaining) break;
        }
        int finished[COMMIT_NODES];
        pthread_mutex_lock(&group.mu);
        int complete = group.completed == (unsigned)n;
        for (int i = 0; i < n; i++) finished[i] = jobs[i].done;
        pthread_mutex_unlock(&group.mu);

        /* Fold the COMMIT verdicts into the live records (a concurrent fsync
         * may have proven or retired some meanwhile). */
        uint32_t ntodo = 0;
        pthread_mutex_lock(&commit_mu);
        for (int i = 0; i < n; i++)
            if (finished[i] && jobs[i].rc == EFS_OK)
                node_finds_note(jobs[i].node, jobs[i].epoch, jobs[i].finds);
        for (uint32_t k = 0; k < ns; k++) {
            if (!snap[k].ino) continue;
            struct stripe *p = stripe_find(snap[k].ino, snap[k].ci, snap[k].object);
            if (!p) {
                remaining--;
                snap[k].ino = 0; /* proven and retired by another fsync */
                continue;
            }
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
                int s = slot[p->nodes[i]];
                int held = p->published && (p->suspect >> i & 1);
                if ((p->state[i] != FRAG_PENDING && !(p->state[i] == FRAG_LOST && held && !pass)) || s < 0 ||
                    !finished[s] || jobs[s].rc != EFS_OK || p->seq[i] > jobs[s].target)
                    continue;
                if (held) { /* K490: neither the verifier nor the history vouches for it */
                    if (todo)
                        todo[ntodo++] = (struct prove_todo){ k, i };
                } else if (p->epoch[i] == jobs[s].epoch) {
                    p->state[i] = FRAG_DURABLE;
                } else if (history_covers(&jobs[s], p->epoch[i], p->ack[i])) {
                    p->state[i] = FRAG_DURABLE;
                    by_history++;
                } else if (todo && p->published) {
                    /* K344: the ring (7 incarnations) has no entry for it. The member proves it from the
                     * client's record below; until then it stays PENDING. */
                    todo[ntodo++] = (struct prove_todo){ k, i };
                } else {
                    p->state[i] = FRAG_LOST;
                    lost_frags++;
                }
            }
            snap[k] = *p;
        }
        pthread_mutex_unlock(&commit_mu);

        /* K344: DATA_PROVE per node, in batches, until the deadline. Verdicts: proven (durable at the
         * member's current incarnation), absent or mismatching (lost, as before), error (stays pending). */
        for (efs_node_id_t node = 0; node < COMMIT_NODES && ntodo; node++) {
            const struct stripe *st[EFS_DATA_PROVE_MAX];
            int sl[EFS_DATA_PROVE_MAX];
            uint32_t ref[EFS_DATA_PROVE_MAX], nb = 0;
            for (uint32_t t = 0; t <= ntodo; t++) {
                if (t < ntodo && snap[todo[t].k].nodes[todo[t].i] == node) {
                    st[nb] = &snap[todo[t].k];
                    sl[nb] = todo[t].i;
                    ref[nb++] = t;
                }
                if (nb && (t == ntodo || nb == EFS_DATA_PROVE_MAX)) {
                    uint32_t verdict[EFS_DATA_PROVE_MAX];
                    int prc = sweep_expired(deadline) ? EFS_ERR_BUSY : prove_rpc(node, st, sl, nb, deadline, verdict);
                    if (prc != EFS_OK || prove_logged < 8) {
                        unsigned c[4] = {0};
                        for (uint32_t j = 0; prc == EFS_OK && j < nb; j++)
                            c[verdict[j] & 3]++;
                        if (prove_logged++ < 8)
                            fprintf(stderr, "%s: DATA_PROVE node %u: %u fragments, rc %d: %u proven, %u absent, %u error\n",
                                    what, (unsigned)node, nb, prc, c[EFS_PROVE_PROVEN], c[EFS_PROVE_ABSENT], c[EFS_PROVE_ERROR]);
                    }
                    pthread_mutex_lock(&commit_mu);
                    for (uint32_t j = 0; j < nb; j++) {
                        struct stripe *p = stripe_find(st[j]->ino, st[j]->ci, st[j]->object);
                        int s2 = slot[node];
                        if (!p || prc != EFS_OK || s2 < 0 ||
                            (p->state[sl[j]] != FRAG_PENDING && p->state[sl[j]] != FRAG_LOST))
                            continue;
                        /* The verdict is about the acknowledgement the request was built from: a retried PUT
                         * acknowledged since (its ack came after the member's barrier) is judged by the next sweep. */
                        if (p->epoch[sl[j]] != st[j]->epoch[sl[j]] || p->ack[sl[j]] != st[j]->ack[sl[j]])
                            continue;
                        if (verdict[j] == EFS_PROVE_PROVEN) {
                            p->state[sl[j]] = FRAG_DURABLE;
                            p->suspect &= (uint8_t)~(1u << sl[j]);
                            p->epoch[sl[j]] = jobs[s2].epoch; /* durable at the member's incarnation */
                            by_verify++;
                        } else if (verdict[j] == EFS_PROVE_ABSENT) {
                            p->state[sl[j]] = FRAG_LOST;
                            lost_frags++;
                        }
                    }
                    pthread_mutex_unlock(&commit_mu);
                    nb = 0;
                }
            }
        }
        if (ntodo) {
            pthread_mutex_lock(&commit_mu);
            for (uint32_t t = 0; t < ntodo; t++) {
                struct stripe *p = stripe_find(snap[todo[t].k].ino, snap[todo[t].k].ci, snap[todo[t].k].object);
                if (p)
                    snap[todo[t].k] = *p;
            }
            pthread_mutex_unlock(&commit_mu);
        }

        for (uint32_t k = 0; k < ns; k++) {
            struct stripe *s = &snap[k];
            int durable = 0, open = -1, opens = 0, missing = 0, retire = 0;
            if (!s->ino)
                continue;
            if (sweep_expired(deadline)) {
                if (!expired_logged++)
                    stripe_log(what, s, 0, "sweep deadline exhausted; obligations retained", EFS_ERR_BUSY);
                break;
            }
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
                if (s->state[i] == FRAG_DURABLE)
                    durable++;
                else if (s->state[i] == FRAG_PENDING || s->state[i] == FRAG_LOST) {
                    open = i;
                    opens++;
                } else if (s->state[i] == FRAG_MISSING) {
                    missing++;
                }
            }
            if (durable >= 2 && !opens) {
                retire = 1;
            } else if (attempted[k] || (durable < 2 && !complete)) {
                /* Do not retry a failed proof RPC on a completion notification,
                 * or reject a stripe while a needed COMMIT can still succeed. */
                continue;
            } else if (durable == 2 && opens == 1) {
                attempted[k] = 1;
                /* No tolerance left: the mark must be durable before success. */
                int mrc = efs_client_rpc_degraded_mark(s->ino, s->inode_gen, s->object, s->ci,
                                                       (uint32_t)open, s->nodes[open]);
                if (mrc == EFS_ERR_NOT_FOUND && !s->published && !s->closed) {
                    /* A replay may have abandoned this PUT without publishing it.
                     * Local supersession alone is not proof: close its ticket on
                     * the lane group first, within this sweep's existing bound.
                     * SETTLE/PUBLISHED/REJECTED are durable fences against a late
                     * REPORT. Then repeat the mark: absence BEFORE that fence is
                     * not evidence of absence AFTER it. */
                    if (stripe_close_for_absence(s) == EFS_OK && !sweep_expired(deadline))
                        mrc = efs_client_rpc_degraded_mark(s->ino, s->inode_gen, s->object,
                                                           s->ci, (uint32_t)open, s->nodes[open]);
                }
                if (sweep_expired(deadline)) mrc = EFS_ERR_BUSY;
                if (mrc == EFS_OK) {
                    s->state[open] = FRAG_MARKED;
                    if (marked++ < 8)
                        stripe_log(what, s, durable, "marked degraded for rebuild on return", mrc);
                    retire = 1;
                } else if (mrc == EFS_ERR_NOT_FOUND && (s->published || s->closed)) {
                    /* Publication or a durable terminal ticket preceded this
                     * mark RPC: absence now proves retirement, never "not yet". */
                    retire = 1;
                } else {
                    if (logged++ < 8)
                        stripe_log(what, s, durable, "degraded mark not written", mrc);
                }
            } else if (durable == 1 && opens == 1 && missing == 1 && !attempted[k] &&
                       slot_rebuilt(s, open, deadline)) {
                attempted[k] = 1;
                s->state[open] = FRAG_MARKED;
                if (marked++ < 8)
                    stripe_log(what, s, durable, "never-acknowledged slot rebuilt; open one "
                               "marked for rebuild", EFS_OK);
                retire = 1;
            } else {
                attempted[k] = 1;
                /* A closed/superseded object needs no fragment proof once a
                 * fresh authoritative read proves it absent. With fewer than
                 * two durable fragments never write a one-fragment repair mark:
                 * a still-live or uncertain object must keep failing fsync. */
                int live = 1;
                int absent = stripe_close_for_absence(s);
                if (absent == EFS_OK && !sweep_expired(deadline))
                    absent = efs_client_rpc_object_live(s->ino, s->inode_gen, s->ci,
                                                         s->object, &live);
                if (absent == EFS_OK && !live && !sweep_expired(deadline)) {
                    retire = 1;
                } else {
                    if (logged++ < 8)
                        stripe_log(what, s, durable, s->state[0] == FRAG_LOST || s->state[1] == FRAG_LOST ||
                                   s->state[2] == FRAG_LOST
                                       ? "need 2 (a member no longer holds a fragment it acknowledged)"
                                       : "need 2", EFS_ERR_IO);
                }
            }
            if (retire) {
                pthread_mutex_lock(&commit_mu);
                /* Only the sweep retiring the live identity counts the mark.
                 * A concurrent fsync may have marked the same snapshot, or
                 * a resent PUT may already have counted a missing slot. */
                if (open >= 0 && s->state[open] == FRAG_MARKED) {
                    const struct stripe *p = stripe_find(s->ino, s->ci, s->object);
                    if (p && !p->counted_on_write)
                        efs_degraded_count(0); /* no placement reason at fsync */
                }
                stripe_remove(s->ino, s->ci, s->object);
                pthread_mutex_unlock(&commit_mu);
                s->ino = 0;
                remaining--;
                if (no_end && attempted[k]) {
                    /* A proof call settled a stripe; nothing else renews. */
                    deadline = sweep_now_ms() + EFS_WAIT_B_MS;
                    efs_client_rpc_set_deadline_ms(deadline);
                    efs_wait_event();
                }
            }
        }
    }
    free(todo);
    if (by_verify)
        fprintf(stderr, "%s: restarted members: %u fragments proven by verification\n", what, by_verify);
    if (by_history || lost_frags)
        fprintf(stderr, "%s: restarted members: %u fragments proven by their barrier history, "
                "%u lost\n", what, by_history, lost_frags);
    for (int i = 0; i < n; i++)
        free(jobs[i].hist);
    pthread_mutex_destroy(&group.mu);
    if (marked > 8)
        fprintf(stderr, "%s: %u more stripes marked degraded\n", what, marked - 8);
    if (remaining) {
        if (logged > 8)
            fprintf(stderr, "%s: %u more stripes without proof\n", what, logged - 8);
        rc = EFS_ERR_IO;
    }
    efs_client_rpc_set_deadline_ms(parent);
    free(attempted);
    free(snap);
    return rc;
}

int efs_client_data_commit(efs_ino_t ino)
{
    if (!ino)
        return EFS_ERR_INVAL;
    return stripe_prove(ino, 0);
}
