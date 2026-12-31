#include "client_internal.h"
#include "progress.h"
#include "put_phase.h"
#include "efs/put_ticket.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* K13 mount ticket ledger. Every data PUT object is named by a ticket that
 * is admitted before its first fragment is sent. The ledger holds every
 * ticket this mount may have admitted, in sequence order, until the lane
 * shard retires it: an ambiguous admission or PUT still has to be settled.
 * A ticket is done once no REPORT will carry it again (its mapping was
 * confirmed, its object was superseded, or its PUT failed); settle then
 * retires it (PUBLISHED) or abandons it (REJECTED, body kept for the
 * leader's collector, which seals the stream floor, K133) in per-stream sequence order. */
#ifndef LEDGER_MAX /* a test compiles a small one */
#define LEDGER_MAX 65536u
#endif
/* Slots for a full ledger with a quarter of them retired. */
#define LEDGER_SLOTS (LEDGER_MAX + LEDGER_MAX / 4u + 1u)
#define OBJECT_BITS 17u /* buckets of the index by object: about two a live ticket */
/* With no wait scope and no thread deadline: how long an admission waits for a
 * settle to make room before it is refused. */
#define ADMIT_WAIT_MS 1000u
#ifndef SETTLE_PERIOD_MS /* a test compiles a long one: only kicks settle */
#define SETTLE_PERIOD_MS 250u
#endif
struct ledger_entry {
    struct efs_put_ticket ticket;
    uint64_t same_next; /* the next ticket (its seq) in this object bucket; 0: none */
    uint8_t putting; /* PUT or its table update in progress: never swept */
    uint8_t done;
    uint8_t sent; /* an ADMIT may have reached a server */
    uint8_t gone; /* retired: the slot stays until the array is compacted */
};
/* On the stack of an admission refused while its lane-shard stream may be full. */
struct stream_wait {
    struct stream_wait *next;
    uint64_t seq;        /* of its own ticket: only older ones renew the wait */
    uint64_t retired_ms; /* a settle retired one; 0: none since the last look */
};
static struct {
    pthread_mutex_t mu, settle_mu;
    struct ledger_entry *e;
    uint32_t n, cap;    /* live tickets; slots allocated */
    uint32_t head, end; /* e[head, end): sequence order, retired slots between */
    struct efs_line room;        /* admissions waiting for a ledger slot */
    struct stream_wait *refused; /* admissions waiting for their stream */
    struct efs_cv retired;       /* a settle retired a ticket one waits for */
} g_ledger = {.mu = PTHREAD_MUTEX_INITIALIZER, .settle_mu = PTHREAD_MUTEX_INITIALIZER,
              .room = EFS_LINE_INIT(NULL, 0), .retired = EFS_CV_INIT};
/* Caller holds g_ledger.mu. */
static uint64_t g_by_object[1u << OBJECT_BITS];
/* K531: live tickets by lane-shard stream, under g_ledger.mu: one more at the insert in ledger_add, one less in
 * ledger_remove, the only way out. The peak is printed at unmount. */
static uint32_t g_stream_live[EFS_KV_SHARD_MASK + 1u], g_stream_peak, g_stream_peak_shard;

static int ledger_has_room(const void *arg)
{
    (void)arg;
    return g_ledger.n < LEDGER_MAX;
}

/* Caller holds g_ledger.mu. A settle may now have more to do than at the last
 * kick, and an admission is waiting for one. */
static int settle_wanted(void)
{
    return g_ledger.room.head || g_ledger.refused;
}

/* The end of an admission's wait that nothing else bounds: a wait scope or the
 * thread's deadline ends it otherwise. */
static uint64_t admit_wait_end(void)
{
    return efs_wait_current() || efs_client_rpc_deadline_ms()
               ? 0 : efs_wait_now_ms() + ADMIT_WAIT_MS;
}

static uint32_t ticket_shard(const struct efs_put_ticket *t)
{
    return efs_kv_lane_shard(t->ino, t->ci % EFS_META_LANES);
}

/* EFS_PUT_TICKET_DBG=1: log refused admissions and settle batches. */
static int ticket_debug(void)
{
    static int on_s = -1; /* any thread may be first: atomic, local copy (TSan) */
    int on = __atomic_load_n(&on_s, __ATOMIC_ACQUIRE);
    if (on < 0) {
        on = getenv("EFS_PUT_TICKET_DBG") != NULL;
        __atomic_store_n(&on_s, on, __ATOMIC_RELEASE);
    }
    return on;
}

/* ino -> FileID generation. Tickets bind one FileID; inode numbers are never
 * reused, so a resolved generation stays valid for the inode's life. */
#define GEN_SLOTS 4096u
static struct { efs_ino_t ino; uint64_t gen; } g_gen[GEN_SLOTS];
static pthread_mutex_t g_gen_mu = PTHREAD_MUTEX_INITIALIZER;

/* Only a server-confirmed FileID may seed this cache, never cached attrs.
 * This is identity reuse, not a PUT permit: admission still checks the
 * session and exact ticket before any fragment is sent. */
void efs_client_put_fileid_note(efs_ino_t ino, uint64_t gen)
{
    if (!ino || !gen) return;
    uint32_t slot = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 52) % GEN_SLOTS;
    pthread_mutex_lock(&g_gen_mu);
    g_gen[slot].ino = ino;
    g_gen[slot].gen = gen;
    pthread_mutex_unlock(&g_gen_mu);
}

static int file_generation(efs_ino_t ino, uint64_t *gen)
{
    uint32_t slot = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 52) % GEN_SLOTS;
    pthread_mutex_lock(&g_gen_mu);
    if (g_gen[slot].ino == ino && g_gen[slot].gen) {
        *gen = g_gen[slot].gen;
        pthread_mutex_unlock(&g_gen_mu);
        return EFS_OK;
    }
    pthread_mutex_unlock(&g_gen_mu);
    uint32_t count = 1;
    uint64_t resolved = 0;
    int rc = efs_client_rpc_getchunks_fileid(g_client.export_id, ino, 0, 0, NULL, &count,
                                             &resolved);
    if (rc != EFS_OK) return rc;
    if (!resolved) return EFS_ERR_PROTO;
    efs_client_put_fileid_note(ino, resolved);
    *gen = resolved;
    return EFS_OK;
}

/* Caller holds g_ledger.mu. The first slot of e[head, end) whose sequence is
 * not below seq (a retired slot keeps its sequence); end if none. */
static uint32_t ledger_slot_of(uint64_t seq)
{
    uint32_t lo = g_ledger.head, hi = g_ledger.end;
    while (lo < hi) {
        uint32_t mid = lo + (hi - lo) / 2;
        if (g_ledger.e[mid].ticket.id.seq < seq) lo = mid + 1;
        else hi = mid;
    }
    return lo;
}

/* Caller holds g_ledger.mu. */
static struct ledger_entry *ledger_find(uint64_t seq)
{
    uint32_t at = ledger_slot_of(seq);
    return at < g_ledger.end && g_ledger.e[at].ticket.id.seq == seq && !g_ledger.e[at].gone
               ? &g_ledger.e[at] : NULL;
}

/* Caller holds g_ledger.mu. The oldest ticket younger than seq. A walk that
 * lets the lock go goes on from a sequence, never from a slot. */
static struct ledger_entry *ledger_after(uint64_t seq)
{
    uint32_t at = ledger_slot_of(seq + 1);
    while (at < g_ledger.end && g_ledger.e[at].gone) at++;
    return at < g_ledger.end ? &g_ledger.e[at] : NULL;
}

static uint64_t *object_bucket(uint64_t object)
{
    return &g_by_object[(object * 0x9E3779B97F4A7C15ull) >> (64u - OBJECT_BITS)];
}

/* Caller holds g_ledger.mu. The ticket a link of the index by object names.
 * None means the index is broken, or a chain ends before the ticket looked
 * for: a fault build stops here; a product build says so once and the caller
 * refuses, so every ticket stays owned. */
static struct ledger_entry *ledger_linked(uint64_t seq)
{
    struct ledger_entry *e = ledger_find(seq);
    if (!e) {
        static int said;
        if (!__atomic_exchange_n(&said, 1, __ATOMIC_ACQ_REL))
            fprintf(stderr, "put-ticket ledger broken: the index by object leads to "
                    "no live ticket (seq=%llu)\n", (unsigned long long)seq);
#if EFS_FAULTS
        abort();
#endif
    }
    return e;
}

/* Caller holds g_ledger.mu. Retiring moves no other ticket: the slot is marked,
 * and head and end pass the marked slots next to them. 0: refused, the index
 * does not lead to e, which stays. */
static int ledger_remove(struct ledger_entry *e)
{
    uint64_t *at = object_bucket(e->ticket.object);
    while (*at != e->ticket.id.seq) {
        struct ledger_entry *link = ledger_linked(*at);
        if (!link) return 0;
        at = &link->same_next;
    }
    *at = e->same_next;
    e->gone = 1;
    g_ledger.n--;
    g_stream_live[ticket_shard(&e->ticket)]--;
    while (g_ledger.head < g_ledger.end && g_ledger.e[g_ledger.head].gone) g_ledger.head++;
    while (g_ledger.end > g_ledger.head && g_ledger.e[g_ledger.end - 1].gone) g_ledger.end--;
    if (g_ledger.head == g_ledger.end) g_ledger.head = g_ledger.end = 0;
    return 1;
}

/* Caller holds g_ledger.mu, with fewer than LEDGER_MAX tickets. Makes e[end]
 * usable: the array is compacted once more than a quarter of it is retired, or
 * at its largest, so a ticket is moved a bounded number of times per one added;
 * else it grows. */
static int ledger_make_slot(void)
{
    if (g_ledger.end < g_ledger.cap) return EFS_OK;
    if (g_ledger.cap - g_ledger.n > g_ledger.cap / 4 || g_ledger.cap == LEDGER_SLOTS) {
        uint32_t out = 0;
        for (uint32_t i = g_ledger.head; i < g_ledger.end; i++)
            if (!g_ledger.e[i].gone) g_ledger.e[out++] = g_ledger.e[i];
        g_ledger.head = 0;
        g_ledger.end = out;
        return EFS_OK;
    }
    uint32_t cap = g_ledger.cap ? g_ledger.cap * 2 : 256;
    if (cap > LEDGER_SLOTS) cap = LEDGER_SLOTS;
    struct ledger_entry *grown = realloc(g_ledger.e, (size_t)cap * sizeof(*grown));
    if (!grown) return EFS_ERR_NOMEM;
    g_ledger.e = grown;
    g_ledger.cap = cap;
    return EFS_OK;
}

/* K122: the snapshot order of the bytes the next admission on this thread puts (0 = none: direct writes).
 * Set by the caller that holds the dcache snapshot, consumed (and cleared) on entry of efs_client_put_admit,
 * so an admission that returns before a ticket exists leaves nothing for the next job on the thread. */
__thread uint64_t efs_put_snap_order;
/* Valid until the replay worker finishes the synchronous replacement PUT.
 * Every new placement of that object carries its original delegation. */
__thread const struct efs_chunk_rec *efs_replay_source;

/* Build the immutable ticket and append it in sequence order. The sequence
 * is allocated under the ledger lock, so the ledger stays sorted. */
/* K531: the last places of a stream are a flush's (one per PUT pool thread). From the mark on, an upload that can stay
 * dirty is refused and a stored full image is recorded although a newer take passed it. */
#define PUT_FLUSH_PLACES ((uint32_t)EFS_WRITE_PIPELINE)
#define PUT_STREAM_MARK (EFS_PUT_TICKET_MAX - PUT_FLUSH_PLACES)
__thread int efs_put_background;
void (*efs_client_put_retired)(void); /* K531: the sweeper, parked at a stream's mark */

/* 1 while the chunk's ticket stream has n tickets or more in this ledger. Under g_ledger.mu. */
static int stream_at(uint32_t shard, uint32_t n)
{
    return g_stream_live[shard] >= n;
}

#ifdef EFS_PUT_STREAM_CHECK /* a unit's build only: the streams whose count is not what a walk of the ledger finds */
uint32_t efs_put_stream_count_diff(void)
{
    static uint32_t walked[EFS_KV_SHARD_MASK + 1u];
    uint32_t diff = 0;
    pthread_mutex_lock(&g_ledger.mu);
    memset(walked, 0, sizeof(walked));
    for (uint32_t i = g_ledger.head; i < g_ledger.end; i++)
        if (!g_ledger.e[i].gone) walked[ticket_shard(&g_ledger.e[i].ticket)]++;
    for (uint32_t s = 0; s <= EFS_KV_SHARD_MASK; s++)
        diff += walked[s] != g_stream_live[s];
    pthread_mutex_unlock(&g_ledger.mu);
    return diff;
}
#endif

static uint64_t g_pass_walks, g_pass_walked, g_pass_ns; /* stream_pass's walks, entries read and time, under g_ledger.mu */

/* The one place left below the mark: it goes to a full image of the chunk at the stream's head, whose record frees the
 * stream with no flush. Another chunk's, or a span's, would free nothing. Under g_ledger.mu. */
static int stream_pass(uint32_t shard, efs_ino_t ino, uint32_t ci, uint32_t delta_len)
{
    if (delta_len || stream_at(shard, PUT_STREAM_MARK))
        return 0;
    /* shortcut: walks to the stream's head, up to the whole ledger (65,536), for each background full image that
     * arrives at one place under the mark: 1.54 s in 165 s of writing at a stream of 128, none at 4,096 (stream not
     * reached). Keep a head per stream if the walk time printed at unmount passes 1 % of a run. */
    struct timespec from, to;
    int head = 0;
    clock_gettime(CLOCK_MONOTONIC, &from);
    g_pass_walks++;
    for (uint32_t i = g_ledger.head; i < g_ledger.end; i++) {
        g_pass_walked++;
        if (!g_ledger.e[i].gone && ticket_shard(&g_ledger.e[i].ticket) == shard) {
            head = g_ledger.e[i].ticket.ino == ino && g_ledger.e[i].ticket.ci == ci;
            break;
        }
    }
    clock_gettime(CLOCK_MONOTONIC, &to);
    g_pass_ns += (uint64_t)((to.tv_sec - from.tv_sec) * 1000000000ll + (to.tv_nsec - from.tv_nsec));
    return head;
}

int efs_client_put_stream_crowded(efs_ino_t ino, uint32_t ci)
{
    pthread_mutex_lock(&g_ledger.mu);
    int at = stream_at(efs_kv_lane_shard(ino, ci % EFS_META_LANES), PUT_STREAM_MARK - 1);
    pthread_mutex_unlock(&g_ledger.mu);
    return at;
}

static int ledger_add(efs_ino_t ino, uint32_t ci, uint64_t gen,
                      const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                      const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                      uint32_t frag_len, uint32_t delta_off, uint32_t delta_len,
                      uint64_t order, struct efs_put_ticket *out)
{
    if (g_client.node_count < EFS_NUM_FRAGMENTS || g_client.node_count > EFS_MAX_NODES)
        return EFS_ERR_INVAL;
    struct efs_meta_pub p;
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = ci;
    p.inode_gen = gen;
    int (*grant)(efs_ino_t, uint64_t, uint64_t *) =
        __atomic_load_n(&g_client.delegation_grant, __ATOMIC_ACQUIRE);
    int confirmed = grant ? grant(ino, gen, &p.delegation_grant) : EFS_OK;
    if (confirmed != EFS_OK)
        return confirmed;
    const struct efs_chunk_rec *source = efs_replay_source;
    if (source && source->ino == ino && source->chunk_index == ci &&
        (source->file_generation != gen || source->delegation_grant != p.delegation_grant))
        return EFS_ERR_DELEGATION;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.fresh_object = 1;
    p.ticketed = 1;
    p.put_fragment_len = frag_len;
    p.put_member_mask = g_client.node_count >= 32 ? 0xffffffffu :
                        (1u << g_client.node_count) - 1u;
    p.delta_off = delta_off;
    p.delta_len = delta_len;
    memcpy(p.ch.nodes, nodes, sizeof(p.ch.nodes));
    memcpy(p.ch.checksums, checksums, sizeof(p.ch.checksums));
    pthread_mutex_lock(&g_ledger.mu);
    if (g_ledger.n >= LEDGER_MAX || g_ledger.room.head) {
        /* First come, first served: a freed slot goes to the head. */
        efs_client_put_settle_kick();
        int waited = efs_line_wait(&g_ledger.room, &g_ledger.mu, ledger_has_room,
                                   NULL, admit_wait_end());
        if (waited == EFS_OK && efs_client_rpc_past_deadline()) waited = EFS_ERR_BUSY;
        if (waited != EFS_OK) {
            pthread_mutex_unlock(&g_ledger.mu);
            return waited;
        }
    }
    /* Under the insert's own lock, so uploads under way cannot pass the mark together. At once, not waiting: a
     * waiting background upload would hold a pool thread a flush needs. */
    const uint32_t shard = efs_kv_lane_shard(ino, ci % EFS_META_LANES);
    if (efs_put_background && stream_at(shard, PUT_STREAM_MARK - 1) && !stream_pass(shard, ino, ci, delta_len)) {
        pthread_mutex_unlock(&g_ledger.mu);
        return EFS_ERR_BUSY;
    }
    int rc = ledger_make_slot();
    if (rc == EFS_OK) rc = efs_client_put_id(&p.put_id);
    if (rc == EFS_OK) {
        p.publication_id = p.put_id;
        p.candidate_gen = efs_meta_candidate_gen(p.put_id.client_uuid, p.put_id.session_epoch,
                                                 p.put_id.seq, ci, 0);
        rc = efs_put_ticket_from_pub(&p, out);
        out->order = order;
    }
    if (rc == EFS_OK) {
        uint8_t wire[EFS_PUT_TICKET_WIRE_LEN];
        rc = efs_put_ticket_encode(out, wire);
    }
    if (rc != EFS_OK) {
        pthread_mutex_unlock(&g_ledger.mu);
        return rc;
    }
    struct ledger_entry *e = &g_ledger.e[g_ledger.end++];
    g_ledger.n++;
    memset(e, 0, sizeof(*e));
    e->ticket = *out;
    if (++g_stream_live[shard] > g_stream_peak) {
        g_stream_peak = g_stream_live[shard];
        g_stream_peak_shard = shard;
    }
    e->putting = 1;
    uint64_t *bucket = object_bucket(out->object);
    e->same_next = *bucket;
    *bucket = out->id.seq;
    efs_line_served(&g_ledger.room); /* only a slot taken renews those behind */
    pthread_mutex_unlock(&g_ledger.mu);
    return EFS_OK;
}

/* One lock acquisition per outgoing RPC. Batch positions can have holes
 * after cancellation, so use the exact tickets selected for the wire. */
static void ledger_mark_sent(const struct efs_put_ticket *tickets, uint32_t n)
{
    pthread_mutex_lock(&g_ledger.mu);
    for (uint32_t i = 0; i < n; i++) {
        struct ledger_entry *e = ledger_find(tickets[i].id.seq);
        if (e) e->sent = 1;
    }
    pthread_mutex_unlock(&g_ledger.mu);
}

/* The server refuses an admission while its lane-shard stream holds
 * EFS_PUT_TICKET_MAX tickets of this session, each of which is in this ledger
 * as sent. With fewer than that, a refusal has another cause. Called on a
 * refusal only. */
int efs_client_put_stream_full(const struct efs_put_ticket *t)
{
    uint32_t shard = ticket_shard(t), others = 0;
    pthread_mutex_lock(&g_ledger.mu);
    for (uint32_t i = g_ledger.head; i < g_ledger.end; i++)
        others += !g_ledger.e[i].gone && g_ledger.e[i].sent &&
                  g_ledger.e[i].ticket.id.seq != t->id.seq &&
                  ticket_shard(&g_ledger.e[i].ticket) == shard;
    pthread_mutex_unlock(&g_ledger.mu);
    return others >= EFS_PUT_TICKET_MAX;
}

static void stream_enlist(struct stream_wait *me)
{
    pthread_mutex_lock(&g_ledger.mu);
    me->next = g_ledger.refused;
    g_ledger.refused = me;
    pthread_mutex_unlock(&g_ledger.mu);
}

static void stream_unlist(struct stream_wait *me)
{
    pthread_mutex_lock(&g_ledger.mu);
    struct stream_wait **at = &g_ledger.refused;
    while (*at != me) at = &(*at)->next;
    *at = me->next;
    pthread_mutex_unlock(&g_ledger.mu);
}

/* K531: an admission that waited for room in its stream and got none; names the stream and the ticket at its head. */
static void stream_full_report(const struct efs_put_ticket *t, int rc)
{
    uint32_t shard = ticket_shard(t), live = 0;
    struct efs_put_ticket head = {0};
    pthread_mutex_lock(&g_ledger.mu);
    for (uint32_t i = g_ledger.head; i < g_ledger.end; i++)
        if (!g_ledger.e[i].gone && ticket_shard(&g_ledger.e[i].ticket) == shard && !live++)
            head = g_ledger.e[i].ticket;
    pthread_mutex_unlock(&g_ledger.mu);
    fprintf(stderr, "put-stream-full shard=%u live=%u head_ino=%llu head_ci=%u head_object=%llu ino=%llu ci=%u rc=%d\n",
            shard, live, (unsigned long long)head.ino, head.ci, (unsigned long long)head.object,
            (unsigned long long)t->ino, t->ci, rc);
}

/* EFS_OK: a ticket older than me's was retired, ask again. K347: on any lane shard, not only me's stream: the
 * REPORT that will publish the ones ahead here is progressing while it publishes others. The tickets that
 * were there first are a fixed set, so the renewals end. The server picks who
 * gets a freed place; a newcomer can take it. */
static int stream_wait(struct stream_wait *me, struct efs_wait *w, uint64_t end_ms)
{
    int rc = EFS_OK;
    pthread_mutex_lock(&g_ledger.mu);
    while (rc == EFS_OK && !me->retired_ms) {
        if (end_ms && efs_wait_now_ms() >= end_ms) rc = EFS_ERR_BUSY;
        else rc = efs_wait_cond(w, &g_ledger.retired, &g_ledger.mu, NULL, end_ms);
    }
    if (me->retired_ms) {
        efs_wait_moved(w, me->retired_ms);
        me->retired_ms = 0;
        rc = EFS_OK;
    }
    pthread_mutex_unlock(&g_ledger.mu);
    return rc;
}

/* ---- K32 · admission group commit ------------------------------------------
 *
 * One ADMIT entry per object was eight Raft entries per 1 MiB write. Tickets
 * queue per Raft group. The first sender waits up to EFS_PUT_ADMIT_LINGER_US
 * for the running members of its cohort (the other chunks of its write).
 * Once it takes a batch, a second sender can drain a queued batch without
 * waiting for the first RPC. Both take from the same FIFO. Replies can come
 * back in either order, each publishing only its own slots. In a wait scope
 * a queued thread follows both senders (K171). Once taken it follows only
 * its own sender, which must release the slot even if the wait expires.
 * An unadmitted ticket, a failed batch RPC and a lone ticket take the single ADMIT
 * path below, with its exact verdicts and retries; admission is idempotent,
 * so a batch that committed unseen costs nothing. */
#define ADMIT_GROUPS 4u /* Raft group ids (efs_raft_shard_group) */
#define ADMIT_OVERLAP_MIN (EFS_PUT_TICKET_BATCH_MAX / 4u)
#define ADMIT_DISPATCHERS 4u /* two groups with two concurrent batch calls each */
#if EFS_PUT_PHASE_DIAGNOSTICS
/* The same order as the admission experiment's ADMIT_SPLIT probe. Each
 * participant is charged its shared RPC. SEND_NS counts that RPC only once. */
enum admit_count { TICKETS, QUEUE_NS, DISPATCH_NS, BATCH_NS, RETURN_NS, SINGLE_NS,
                   BATCHES, BATCH_TICKETS, SINGLES, RPC_ERRORS, FALLBACKS,
                   SEND_NS, REJECTED, ADMIT_COUNT };
static uint64_t admit_counts[ADMIT_GROUPS][ADMIT_COUNT];

static uint64_t admit_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return 1000000000ull * ts.tv_sec + ts.tv_nsec;
}

static void admit_count(uint32_t g, enum admit_count key, uint64_t n)
{
    __atomic_fetch_add(&admit_counts[g][key], n, __ATOMIC_RELAXED);
}
#endif

struct admit_slot {
    struct admit_slot *next;
    struct efs_put_ticket *ticket;
    struct efs_put_async *async; /* NULL for a waiting caller's stack slot */
    uint64_t queue_from; /* scoped parked caller's K171 budget */
    int stalled;
#if EFS_PUT_PHASE_DIAGNOSTICS
    uint64_t queued_ns, answered_ns;
#endif
    int taken, done, admitted; /* taken is the owning lane + 1, or zero while queued */
};
static struct {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    struct admit_slot *head[ADMIT_GROUPS], **tail[ADMIT_GROUPS];
    /* The waiting-job cap already bounds this pool. Nonblocking checkout,
     * never allocate a slot or hold a submitter's stack across a park. */
    struct admit_slot slots[2 * EFS_WRITE_PIPELINE], *available;
    pthread_t dispatch[ADMIT_DISPATCHERS];
    pthread_cond_t work;
    unsigned threads, cursor;
    int stopping;
    uint32_t queued[ADMIT_GROUPS];
    unsigned sending[ADMIT_GROUPS]; /* bit per occupied sender */
    int collecting[ADMIT_GROUPS];   /* first sender still gathering its cohort */
    struct efs_cv answered;                /* what a scoped queued thread sleeps on */
    struct efs_watch sender[ADMIT_GROUPS][2];
    uint64_t batches[ADMIT_GROUPS];        /* answered so far: all ahead of the queue */
} g_admit = {.mu = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER,
             .answered = EFS_CV_INIT, .work = PTHREAD_COND_INITIALIZER};
static __thread struct efs_put_admit_cohort *tl_cohort;
static __thread int tl_cohort_queued;

void efs_client_put_cohort_enter(struct efs_put_admit_cohort *c)
{
    pthread_mutex_lock(&g_admit.mu);
    tl_cohort = c;
    tl_cohort_queued = 0;
    if (c) c->running++;
    pthread_mutex_unlock(&g_admit.mu);
}

/* Caller holds g_admit.mu. */
static void cohort_arrived(void)
{
    if (tl_cohort && !tl_cohort_queued && tl_cohort->running) {
        tl_cohort->running--;
        pthread_cond_broadcast(&g_admit.cv);
    }
    tl_cohort_queued = 1;
}

void efs_client_put_cohort_leave(void)
{
    pthread_mutex_lock(&g_admit.mu);
    cohort_arrived();
    tl_cohort = NULL;
    pthread_mutex_unlock(&g_admit.mu);
}

static void admit_deadline(struct timespec *ts, long us)
{
    clock_gettime(CLOCK_REALTIME, ts);
    ts->tv_nsec += us * 1000L;
    ts->tv_sec += ts->tv_nsec / 1000000000L;
    ts->tv_nsec %= 1000000000L;
}

/* Caller holds g_admit.mu; me is in the queue. */
static void admit_unqueue(uint32_t g, struct admit_slot *me)
{
    struct admit_slot **at = &g_admit.head[g];
    while (*at != me) at = &(*at)->next;
    *at = me->next;
    if (g_admit.tail[g] == &me->next) g_admit.tail[g] = at;
    g_admit.queued[g]--;
    if (g_admit.head[g] && g_admit.head[g]->async) pthread_cond_signal(&g_admit.work);
}

/* Caller holds g_admit.mu. A sender waiting for its cohort must keep the
 * entire queue until it has picked its batch. Under light load let tickets
 * accumulate behind the RPC as before. */
static int admit_lane(uint32_t g)
{
    if (!g_admit.sending[g]) return 0;
    if (g_admit.collecting[g] || g_admit.queued[g] < ADMIT_OVERLAP_MIN) return -1;
    if (!(g_admit.sending[g] & 1u)) return 0;
    if (!(g_admit.sending[g] & 2u)) return 1;
    return -1;
}

/* All submitters use the same FIFO, lane limits, watches and reply rules. */
static void admit_enqueue(uint32_t g, struct admit_slot *me)
{
    if (!g_admit.tail[g]) g_admit.tail[g] = &g_admit.head[g];
    *g_admit.tail[g] = me;
    g_admit.tail[g] = &me->next;
    g_admit.queued[g]++;
    cohort_arrived();
    if (g_admit.head[g]->async && admit_lane(g) >= 0)
        pthread_cond_signal(&g_admit.work);
}

static int async_expired(const struct efs_put_async *a)
{
    if (efs_progress_cancelled(a->rec)) return 1;
    if (!a->deadline && !a->absolute_ms) return 0;
    uint64_t now = efs_wait_now_ms();
    return (a->deadline && now >= a->deadline) ||
           (a->absolute_ms && now >= a->absolute_ms);
}

/* A parked caller has no thread sleeping in efs_wait_cond. Check its
 * no-progress budget at dispatch and before counting an earlier answer as
 * movement. As for the waiting caller, either active sender can make progress
 * for the queue. Their watches keep these records live under g_admit.mu.
 * A parked ticket already taken by a sender must await the verdict. */
static void admit_queue_progress(uint32_t g, int answered)
{
    if (!g_admit.head[g]) return;
    uint64_t now = efs_wait_now_ms();
    for (struct admit_slot *s = g_admit.head[g]; s; s = s->next) {
        if (!s->async || !s->async->rec || s->stalled) continue;
        if (now >= s->queue_from + EFS_WAIT_B_MS) {
            uint64_t step = 0;
            for (unsigned i = 0; i < 2; i++) {
                const struct efs_progress *r = g_admit.sender[g][i].rec;
                if (!r) continue;
                uint64_t end = __atomic_load_n(&r->step_end_ms, __ATOMIC_ACQUIRE);
                uint64_t event = __atomic_load_n(&r->event_ms, __ATOMIC_ACQUIRE);
                if (end > step) step = end;
                if (event > s->queue_from) s->queue_from = event;
            }
            uint64_t until = s->queue_from + EFS_WAIT_B_MS;
            if (now >= until && (step < until || now >= step + EFS_WAIT_B_MS)) {
                s->stalled = 1;
                continue;
            }
        }
        if (answered) s->queue_from = now;
    }
}

/* Enter and return holding g_admit.mu. A dispatcher borrows the first
 * parked job's scope. A synchronous sender retains its own scope. */
static void admit_send(uint32_t g, int lane, struct efs_put_admit_cohort *mine,
                       struct efs_wait_scope *joined)
{
    int first = !g_admit.sending[g];
    g_admit.sending[g] |= 1u << lane;
    /* The queued follow the sender's record: a sender without a scope takes
     * one for its batch, ending where its thread deadline does. */
    struct efs_wait_scope own;
    const int unscoped = !efs_wait_current();
    if (unscoped) {
        efs_wait_scope_enter(&own, efs_client_rpc_deadline_ms());
        own.follow_only = 1; /* the batch keeps its own caps */
    }
    efs_watch_set(&g_admit.sender[g][lane], efs_wait_record(), &g_admit.answered);
    if (first && mine && mine->running) {
        struct timespec until;
        admit_deadline(&until, EFS_PUT_ADMIT_LINGER_US);
        g_admit.collecting[g] = 1;
        while (mine->running && g_admit.queued[g] < EFS_PUT_TICKET_BATCH_MAX &&
               pthread_cond_timedwait(&g_admit.cv, &g_admit.mu, &until) == 0)
            ;
        g_admit.collecting[g] = 0;
    }
#if EFS_PUT_PHASE_DIAGNOSTICS
    uint64_t picked = admit_now(), sent = picked, answered = picked;
#endif
    struct admit_slot *take[EFS_PUT_TICKET_BATCH_MAX];
    struct efs_put_ticket batch[EFS_PUT_TICKET_BATCH_MAX];
    uint32_t n = 0, mask = 0;
    admit_queue_progress(g, 0);
    /* A dispatcher borrowed its FIFO head's scope before the linger. If
     * that ticket expired, retire only it. The next live ticket then lends
     * its own deadline, rather than inheriting a stale one for the whole RPC. */
    struct admit_slot *head = g_admit.head[g];
    int expired_head = joined && (head->stalled || async_expired(head->async));
    while (g_admit.head[g] && n < EFS_PUT_TICKET_BATCH_MAX) {
        take[n] = g_admit.head[g];
        g_admit.head[g] = take[n]->next;
        batch[n] = *take[n]->ticket;
        take[n]->taken = lane + 1;
        n++;
        if (expired_head) break;
    }
    if (!g_admit.head[g]) g_admit.tail[g] = &g_admit.head[g];
    g_admit.queued[g] -= n;
    if (first && g_admit.queued[g] >= ADMIT_OVERLAP_MIN) {
        efs_cv_broadcast(&g_admit.answered);
        pthread_cond_broadcast(&g_admit.cv);
    }
    if (g_admit.head[g]) pthread_cond_signal(&g_admit.work);
    pthread_mutex_unlock(&g_admit.mu);
    int rc = EFS_ERR_INVAL;
    /* Expired and cancelled jobs never enter the RPC. Keep a position
     * per entry because excluding one changes the returned mask indices. */
    uint32_t used = 0;
    int position[EFS_PUT_TICKET_BATCH_MAX];
    for (uint32_t i = 0; i < n; i++) {
        struct efs_put_async *a = take[i]->async;
        if (a && (take[i]->stalled || async_expired(a))) {
            position[i] = -1;
        } else {
            position[i] = (int)used;
            if (used != i) batch[used] = batch[i];
            used++;
        }
    }
    if (used >= 2) {
        ledger_mark_sent(batch, used);
#if EFS_PUT_PHASE_DIAGNOSTICS
        sent = admit_now();
#endif
        rc = efs_client_rpc_put_ticket_batch(batch, used, 0, &mask);
#if EFS_PUT_PHASE_DIAGNOSTICS
        answered = admit_now();
        admit_count(g, BATCHES, 1);
        admit_count(g, BATCH_TICKETS, used);
        admit_count(g, SEND_NS, answered - sent);
        if (rc != EFS_OK) admit_count(g, RPC_ERRORS, 1);
#endif
        if (ticket_debug())
            fprintf(stderr, "put-ticket admit batch group=%u n=%u mask=%#x rc=%d\n",
                    g, used, mask, rc);
    }
    struct efs_put_async *ready[EFS_PUT_TICKET_BATCH_MAX];
    int results[EFS_PUT_TICKET_BATCH_MAX];
    uint32_t nr = 0;
    pthread_mutex_lock(&g_admit.mu);
    for (uint32_t i = 0; i < n; i++) {
        struct admit_slot *slot = take[i];
        int result = position[i] < 0 ? EFS_ERR_BUSY :
                     rc == EFS_OK && (mask >> position[i] & 1u);
#if EFS_PUT_PHASE_DIAGNOSTICS
        admit_count(g, TICKETS, 1);
        admit_count(g, QUEUE_NS, picked - slot->queued_ns);
        admit_count(g, DISPATCH_NS, sent - picked);
        admit_count(g, BATCH_NS, answered - sent);
        if (!result) admit_count(g, FALLBACKS, 1);
        if (slot->async) slot->async->answered_ns = answered;
        else slot->answered_ns = answered;
#endif
        if (slot->async) {
            ready[nr] = slot->async;
            results[nr++] = result;
            slot->next = g_admit.available;
            g_admit.available = slot;
        } else {
            slot->admitted = result;
            slot->done = 1;
        }
    }
    admit_queue_progress(g, 1);
    g_admit.sending[g] &= ~(1u << lane);
    g_admit.batches[g]++;
    efs_watch_drop(&g_admit.sender[g][lane]); /* before the sender can leave */
    if (unscoped) efs_wait_scope_leave(&own);
    efs_cv_broadcast(&g_admit.answered);
    pthread_cond_broadcast(&g_admit.cv);
    pthread_cond_signal(&g_admit.work);
    /* Leave the borrowed scope before the callback can retire its owner. */
    if (joined) efs_wait_scope_leave(joined);
    if (nr) {
        /* No slot survives unlocking: it can be reused immediately. */
        pthread_mutex_unlock(&g_admit.mu);
        for (uint32_t i = 0; i < nr; i++)
            ready[i]->done(ready[i], results[i]);
        pthread_mutex_lock(&g_admit.mu);
    }
}

static void *admit_dispatch(void *unused)
{
    (void)unused;
    pthread_mutex_lock(&g_admit.mu);
    for (;;) {
        unsigned i;
        for (i = 0; i < ADMIT_GROUPS; i++) {
            uint32_t g = (g_admit.cursor + i) % ADMIT_GROUPS;
            struct admit_slot *head = g_admit.head[g];
            int lane = admit_lane(g);
            if (!head || !head->async || lane < 0) continue;
            g_admit.cursor = (g + 1) % ADMIT_GROUPS;
            struct efs_put_async *a = head->async;
            struct efs_wait_scope joined;
            efs_wait_scope_join(&joined, a->rec, a->absolute_ms);
            efs_client_rpc_set_deadline_ms(a->deadline);
            admit_send(g, lane, a->cohort, &joined);
            efs_client_rpc_set_deadline_ms(0);
            break;
        }
        if (i < ADMIT_GROUPS) continue;
        if (g_admit.stopping) break;
        pthread_cond_wait(&g_admit.work, &g_admit.mu);
    }
    pthread_mutex_unlock(&g_admit.mu);
    return NULL;
}

static pthread_once_t dispatch_once = PTHREAD_ONCE_INIT;
static void dispatch_start(void)
{
    pthread_mutex_lock(&g_admit.mu);
    for (size_t i = 0; i < sizeof(g_admit.slots) / sizeof(g_admit.slots[0]); i++) {
        g_admit.slots[i].next = g_admit.available;
        g_admit.available = &g_admit.slots[i];
    }
    while (!g_admit.stopping && g_admit.threads < ADMIT_DISPATCHERS &&
           !pthread_create(&g_admit.dispatch[g_admit.threads], NULL, admit_dispatch, NULL))
        g_admit.threads++;
    pthread_mutex_unlock(&g_admit.mu);
}

/* Teardown follows draining the PUT pool. Later callers, if any, use
 * synchronous admission. */
void efs_client_put_async_stop(void)
{
    pthread_mutex_lock(&g_admit.mu);
    if (g_admit.stopping) {
        pthread_mutex_unlock(&g_admit.mu);
        return;
    }
    g_admit.stopping = 1;
    unsigned threads = g_admit.threads;
    g_admit.threads = 0;
    pthread_cond_broadcast(&g_admit.work);
    pthread_mutex_unlock(&g_admit.mu);
    for (unsigned i = 0; i < threads; i++) pthread_join(g_admit.dispatch[i], NULL);
#if EFS_PUT_PHASE_DIAGNOSTICS
    for (uint32_t g = 0; g < ADMIT_GROUPS; g++) {
        if (!__atomic_load_n(&admit_counts[g][TICKETS], __ATOMIC_RELAXED)) continue;
        fprintf(stderr, "ADMIT_SPLIT %u", g);
        for (unsigned i = 0; i < ADMIT_COUNT; i++)
            fprintf(stderr, " %llu", (unsigned long long)__atomic_load_n(&admit_counts[g][i], __ATOMIC_RELAXED));
        fprintf(stderr, "\n");
    }
#endif
}

/* 1 when a batch admitted *t; 0: use the single form; an error: the wait for
 * a sender ended before one took *t, which was not sent. */
static int admit_batched(struct efs_put_ticket *t)
{
    uint32_t g = efs_raft_shard_group(ticket_shard(t));
    struct admit_slot me = {.ticket = t};
#if EFS_PUT_PHASE_DIAGNOSTICS
    me.queued_ns = admit_now();
#endif
    struct efs_put_admit_cohort *mine = tl_cohort;

    if (g >= ADMIT_GROUPS) return 0;
    pthread_mutex_lock(&g_admit.mu);
    admit_enqueue(g, &me);
    int follow = efs_wait_current() != NULL, ended = EFS_OK;
    uint64_t batches = g_admit.batches[g];
    struct efs_progress sender;
    struct efs_wait wait;
    efs_progress_set(&sender, &g_admit.answered);
    efs_wait_begin(&wait);
    while (!me.done) {
        int lane = me.taken ? -1 : admit_lane(g);
        if (lane < 0) {
            if (!follow) {
                pthread_cond_wait(&g_admit.cv, &g_admit.mu);
                continue;
            }
            if (!me.taken && batches != g_admit.batches[g]) {
                batches = g_admit.batches[g];
                efs_wait_moved(&wait, efs_wait_now_ms());
            }
            efs_progress_set(&sender, &g_admit.answered);
            for (int i = 0; i < 2; i++)
                if ((!me.taken || me.taken == i + 1) && g_admit.sender[g][i].rec)
                    efs_progress_merge(&sender, g_admit.sender[g][i].rec, &g_admit.answered);
            int rc = efs_wait_cond(&wait, &g_admit.answered, &g_admit.mu, &sender, 0);
            if (rc == EFS_OK || me.done || (!me.taken && batches != g_admit.batches[g]))
                continue;
            if (!me.taken) {
                admit_unqueue(g, &me);
                ended = rc;
                break;
            }
            follow = 0; /* the sender reads the slot until its batch is answered */
            continue;
        }
        admit_send(g, lane, mine, NULL);
    }
    efs_wait_end(&wait, &sender);
    pthread_mutex_unlock(&g_admit.mu);
#if EFS_PUT_PHASE_DIAGNOSTICS
    if (me.done) admit_count(g, RETURN_NS, admit_now() - me.answered_ns);
    else admit_count(g, REJECTED, 1);
#endif
    return ended != EFS_OK ? ended : me.admitted;
}

/* K397 (D64): the operation's budget ran out and nothing moved for it since, so its next exchange sends nothing. */
static int operation_stalled_out(void)
{
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    return efs_wait_over(&w);
}

static int admit_prepare(efs_ino_t ino, uint32_t ci,
                         const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                         const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                         uint32_t frag_len, uint32_t delta_off, uint32_t delta_len,
                         struct efs_put_ticket *out)
{
    const uint64_t order = efs_put_snap_order;
    efs_put_snap_order = 0;
    if (!ino || !nodes || !checksums || !out) return EFS_ERR_INVAL;
    uint64_t gen = 0;
    int rc = file_generation(ino, &gen);
    if (rc != EFS_OK) return rc;
    rc = ledger_add(ino, ci, gen, nodes, checksums, frag_len, delta_off, delta_len, order, out);
    if (rc != EFS_OK) return rc;
    /* The lane shard must know this session first (K5). A registration
     * failure means the ticket was never offered and can leave immediately. */
    rc = efs_client_session_admit(ticket_shard(out), &out->id);
    if (rc != EFS_OK) efs_client_put_release(out->id.seq, 0);
    return rc;
}

/* A lone or unconfirmed ticket uses the original single admission path. */
static int admit_single(struct efs_put_ticket *out, int rc)
{
    efs_ino_t ino = out->ino;
    uint32_t ci = out->ci;
    if (rc == EFS_OK) ledger_mark_sent(out, 1);
    uint32_t state = 0;
    struct stream_wait full = {NULL, out->id.seq, 0};
    struct efs_wait wait;
    uint64_t wait_end = 0;
    int enlisted = 0;
    /* tries counts the retries no event of this mount leads to. */
    for (unsigned tries = 0; rc == EFS_OK;) {
#if EFS_PUT_PHASE_DIAGNOSTICS
        uint64_t before = admit_now();
#endif
        rc = efs_client_rpc_put_ticket(out, 0, &state);
#if EFS_PUT_PHASE_DIAGNOSTICS
        uint32_t g = efs_raft_shard_group(ticket_shard(out));
        if (g < ADMIT_GROUPS) {
            admit_count(g, SINGLE_NS, admit_now() - before);
            admit_count(g, SINGLES, 1);
        }
#endif
        /* UNREGISTERED: this lane shard has not admitted the session (K5). */
        if ((rc == EFS_ERR_UNREGISTERED || rc == EFS_ERR_NOT_FOUND) && tries < 8) {
            rc = efs_client_session_admit(ticket_shard(out), &out->id);
            if (rc == EFS_OK) { tries++; continue; }
        }
        if (rc != EFS_ERR_BUSY || efs_client_rpc_past_deadline() || efs_wait_cancelled()) break;
        if (!efs_client_put_stream_full(out)) {
            /* A session or proposal answer: nothing here ends it, so pause. */
            if (tries++ >= 50 || operation_stalled_out()) break;
            efs_client_put_settle_kick();
            usleep(20000);
        } else if (!enlisted) {
            efs_wait_begin(&wait);
            wait_end = admit_wait_end();
            stream_enlist(&full);
            enlisted = 1;
            efs_client_put_settle_kick();
            /* One more try now sees a retirement from before the listing. */
        } else {
            int waited = stream_wait(&full, &wait, wait_end);
            if (waited != EFS_OK) { rc = waited; break; }
        }
        rc = EFS_OK;
    }
    if (enlisted) {
        efs_wait_end(&wait, NULL);
        stream_unlist(&full);
        if (rc != EFS_OK) stream_full_report(out, rc);
    }
    if (rc == EFS_OK && state != EFS_PUT_TICKET_ADMITTED) rc = EFS_ERR_STALE;
    if (rc != EFS_OK) efs_client_put_release(out->id.seq, 0);
    if (rc != EFS_OK && ticket_debug())
        fprintf(stderr, "put-ticket admit ino=%llu ci=%u seq=%llu shard=%u rc=%d state=%u\n",
                (unsigned long long)ino, ci, (unsigned long long)out->id.seq,
                ticket_shard(out), rc, state);
    return rc;
}

static int admit_sync(struct efs_put_ticket *out)
{
    int batched = admit_batched(out);
    return batched > 0 ? EFS_OK : admit_single(out, batched);
}

int efs_client_put_admit(efs_ino_t ino, uint32_t ci,
                         const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                         const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                         uint32_t frag_len, uint32_t delta_off, uint32_t delta_len,
                         struct efs_put_ticket *out)
{
    int rc = admit_prepare(ino, ci, nodes, checksums, frag_len, delta_off, delta_len, out);
    return rc == EFS_OK ? admit_sync(out) : rc;
}

int efs_client_put_async_start(struct efs_put_async *a, efs_ino_t ino, uint32_t ci,
                               const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                               const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                               uint32_t frag_len, uint32_t delta_off, uint32_t delta_len, int *rc)
{
    *rc = admit_prepare(ino, ci, nodes, checksums, frag_len, delta_off, delta_len, &a->ticket);
    if (*rc != EFS_OK) return 0;
    /* At K531's mark only the ordinary pool's foreground flush places
     * remain. Stop parking before those places, or the last ledger slots,
     * can be consumed by jobs whose worker is admitting another ticket. */
    uint32_t shard = ticket_shard(&a->ticket);
    pthread_mutex_lock(&g_ledger.mu);
    int crowded = g_ledger.n + EFS_WRITE_PIPELINE >= LEDGER_MAX ||
                  stream_at(shard, PUT_STREAM_MARK - 1);
    pthread_mutex_unlock(&g_ledger.mu);
    if (crowded) {
        *rc = admit_sync(&a->ticket);
        return 0;
    }
    uint32_t g = efs_raft_shard_group(shard);
    a->rec = efs_wait_record();
    a->cohort = tl_cohort;
    a->deadline = efs_client_rpc_deadline_ms();
    a->absolute_ms = efs_wait_scope_end_ms();
    pthread_once(&dispatch_once, dispatch_start);
    struct efs_wait wait;
    efs_wait_begin(&wait);
#if EFS_PUT_PHASE_DIAGNOSTICS
    uint64_t queued = admit_now();
#endif
    pthread_mutex_lock(&g_admit.mu);
    struct admit_slot *slot = g_admit.available;
    if (!slot || !g_admit.threads || g >= ADMIT_GROUPS) {
        pthread_mutex_unlock(&g_admit.mu);
        *rc = admit_sync(&a->ticket);
        return 0;
    }
    g_admit.available = slot->next;
    *slot = (struct admit_slot){.ticket = &a->ticket, .async = a,
                                .queue_from = wait.from_ms};
#if EFS_PUT_PHASE_DIAGNOSTICS
    slot->queued_ns = queued;
#endif
    admit_enqueue(g, slot);
    pthread_mutex_unlock(&g_admit.mu);
    return 1;
}

int efs_client_put_async_finish(struct efs_put_async *a, int batch)
{
#if EFS_PUT_PHASE_DIAGNOSTICS
    uint32_t g = efs_raft_shard_group(ticket_shard(&a->ticket));
    admit_count(g, RETURN_NS, admit_now() - a->answered_ns);
#endif
    if (batch < 0 || async_expired(a)) {
        efs_client_put_release(a->ticket.id.seq, 0);
        return batch < 0 ? batch : EFS_ERR_BUSY;
    }
    if (batch) return EFS_OK;
    return admit_single(&a->ticket, EFS_OK);
}

void efs_client_put_release(uint64_t seq, int landed)
{
    pthread_mutex_lock(&g_ledger.mu);
    struct ledger_entry *e = ledger_find(seq);
    if (e && !landed && !e->sent) {
        /* Never offered to any server: nothing to settle. One a broken index
         * keeps stays `putting`, which no settle sweeps. No efs_client_put_retired here (K531): this ends a failed
         * admission, no progress, and failing sweeps would wake each other (K176); the sent tickets call it. */
        if (ledger_remove(e)) efs_line_wake(&g_ledger.room);
    } else if (e) {
        e->putting = 0;
        if (!landed) e->done = 1;
    }
    int kick = e && settle_wanted();
    pthread_mutex_unlock(&g_ledger.mu);
    if (kick) efs_client_put_settle_kick();
}

void efs_client_put_done(efs_ino_t ino, uint32_t ci, uint64_t object)
{
    if (!object) return;
    int kick = 0;
    pthread_mutex_lock(&g_ledger.mu);
    for (uint64_t seq = *object_bucket(object); seq; ) {
        struct ledger_entry *e = ledger_linked(seq);
        if (!e) break;
        if (e->ticket.object == object && e->ticket.ino == ino && e->ticket.ci == ci &&
            !e->putting) {
            kick |= !e->done && settle_wanted();
            e->done = 1;
        }
        seq = e->same_next;
    }
    pthread_mutex_unlock(&g_ledger.mu);
    if (kick) efs_client_put_settle_kick();
}

/* The state the host holds for the ticket of an image this client still owns (not putting, not done): 1 with *state
 * set; 0 when it is not owned or the host does not know it; else the error. Never holds a lock across the RPC. */
static int own_ticket_state(efs_ino_t ino,uint32_t ci,uint64_t object,uint64_t seq,uint32_t *state)
{
    struct efs_put_ticket ticket;
    pthread_mutex_lock(&g_ledger.mu);
    struct ledger_entry *e=ledger_find(seq);
    int owned=e && !e->putting && !e->done && e->ticket.ino==ino &&
              e->ticket.ci==ci && e->ticket.object==object;
    if (owned) ticket=e->ticket;
    pthread_mutex_unlock(&g_ledger.mu);
    if (!owned) return 0;
    int rc=efs_client_rpc_put_ticket(&ticket,1,state);
    if (rc!=EFS_OK) return rc==EFS_ERR_NOT_FOUND?0:rc;
    return 1;
}

/* Only an exact, durable rejection authorizes cleanup of the removed
 * file's retained object. The retirement floor cannot identify its verdict. */
int efs_client_put_rejected(const struct efs_unknown_report *r)
{
    struct efs_put_ticket ticket;
    pthread_mutex_lock(&g_ledger.mu);
    struct ledger_entry *e = ledger_find(r->put_sequence);
    int exact = e && !e->putting && e->ticket.ino == r->ino &&
        e->ticket.inode_gen == r->generation && e->ticket.ci == r->ci &&
        e->ticket.object == r->object && e->ticket.delegation_grant == r->grant &&
        e->ticket.id.session_epoch == r->session.session_epoch &&
        !memcmp(e->ticket.id.client_uuid, r->session.client_uuid, EFS_OPID_UUID_LEN);
    if (exact)
        ticket = e->ticket;
    pthread_mutex_unlock(&g_ledger.mu);
    uint32_t state = 0;
    return exact && efs_client_rpc_put_ticket(&ticket, 1, &state) == EFS_OK &&
           state == EFS_PUT_TICKET_REJECTED;
}

/* A repeated definite publication refusal need not manufacture another
 * physical body. Require the exact still-owned ticket to remain ADMITTED
 * at fresh server authority; unknown status retains ownership as an error.
 * Never hold table/ledger locks across the status RPC. */
int efs_client_put_retry_admitted(efs_ino_t ino,uint32_t ci,uint64_t object,uint64_t seq)
{
    uint32_t state=0;
    int rc=own_ticket_state(ino,ci,object,seq,&state);
    if (rc<=0) return rc;
    if (state!=EFS_PUT_TICKET_ADMITTED) return 0;
    pthread_mutex_lock(&g_ledger.mu);
    struct ledger_entry *e=ledger_find(seq);
    int owned=e && !e->putting && !e->done && e->ticket.ino==ino &&
          e->ticket.ci==ci && e->ticket.object==object;
    pthread_mutex_unlock(&g_ledger.mu);
    return owned;
}

/* K225: 1 when the host holds the image as stored: its ticket reads PUBLISHED, whatever the chunk row shows now
 * (another mount may have replaced it). 0: not stored, not owned, or unknown to the host. Else the error. */
int efs_client_put_published(efs_ino_t ino,uint32_t ci,uint64_t object,uint64_t seq)
{
    uint32_t state=0;
    int rc=own_ticket_state(ino,ci,object,seq,&state);
    return rc>0 ? state==EFS_PUT_TICKET_PUBLISHED : rc;
}

uint32_t efs_client_put_outstanding(void)
{
    pthread_mutex_lock(&g_ledger.mu);
    uint32_t n = g_ledger.n;
    pthread_mutex_unlock(&g_ledger.mu);
    return n;
}

/* One pass. Per lane-shard stream, the done tickets that precede its first
 * live ticket are settled in sequence order, up to one SETTLE batch each.
 * Runs under settle_mu only. */
#define PASS_STREAMS 1024u
struct settle_batch {
    uint32_t shard, n;
    int closed; /* a live ticket of this stream was seen */
    uint64_t seq[EFS_PUT_TICKET_SETTLE_MAX];
};
static struct settle_batch g_pass[PASS_STREAMS];

/* Ledger entries of these sequences, until the first one that is gone. */
static uint32_t settle_tickets(const uint64_t *seq, uint32_t n, struct efs_put_ticket *t)
{
    uint32_t got = 0;
    pthread_mutex_lock(&g_ledger.mu);
    for (uint32_t j = 0; j < n; j++) {
        struct ledger_entry *e = ledger_find(seq[j]);
        if (!e) break;
        t[got++] = e->ticket;
    }
    pthread_mutex_unlock(&g_ledger.mu);
    /* K225: re-read right before the send: a chunk may have started waiting for a verdict since the pass chose it. */
    for (uint32_t j = 0; j < got; j++)
        if (efs_client_put_held(t[j].ino, t[j].ci, t[j].object)) return j;
    return got;
}

/* 1: it retired a ticket. */
static int settle_forget(const struct efs_put_ticket *t, uint32_t n, uint32_t mask, int leading)
{
    int freed = 0, renewed = 0;
    pthread_mutex_lock(&g_ledger.mu);
    for (uint32_t j = 0; j < n; j++) {
        if (leading ? j >= mask : !(mask >> j & 1u)) continue;
        struct ledger_entry *gone = ledger_find(t[j].id.seq);
        if (!gone || !ledger_remove(gone)) continue;
        efs_client_stripe_closed(&t[j]);
        freed = 1;
        for (struct stream_wait *s = g_ledger.refused; s; s = s->next)
            if (t[j].id.seq < s->seq) {
                s->retired_ms = efs_wait_now_ms();
                renewed = 1;
            }
    }
    if (freed) efs_line_wake(&g_ledger.room);
    if (renewed) efs_cv_broadcast(&g_ledger.retired);
    pthread_mutex_unlock(&g_ledger.mu);
    void (*retired)(void) = __atomic_load_n(&efs_client_put_retired, __ATOMIC_ACQUIRE);
    if (freed && retired)
        retired();
    return freed;
}

/* Rare fsync path for an abandoned replay object. A local done flag is
 * only permission to settle, never a publication verdict. Do not settle an
 * actively referenced/putting ticket. RPCs retain the caller's deadline. */
int efs_client_put_terminal(efs_ino_t ino, uint64_t generation, uint32_t ci,
                            uint64_t object)
{
    struct efs_put_ticket ticket;
    int found = 0;
    pthread_mutex_lock(&g_ledger.mu);
    for (uint64_t seq = *object_bucket(object), next; seq; seq = next) {
        const struct ledger_entry *e = ledger_linked(seq);
        if (!e) {
            pthread_mutex_unlock(&g_ledger.mu);
            return EFS_ERR_PROTO; /* no verdict: never "absent" */
        }
        next = e->same_next;
        if (e->ticket.ino != ino || e->ticket.inode_gen != generation ||
            e->ticket.ci != ci || e->ticket.object != object) continue;
        if (!e->done || e->putting) {
            pthread_mutex_unlock(&g_ledger.mu);
            return EFS_ERR_BUSY;
        }
        ticket = e->ticket; found = 1; break;
    }
    pthread_mutex_unlock(&g_ledger.mu);
    if (!found) return EFS_ERR_NOT_FOUND; /* never infer a verdict from absence */
    /* K225: a chunk still waits to read this ticket's verdict: a settle would retire it (a state no read shows). */
    if (efs_client_put_held(ticket.ino, ticket.ci, ticket.object)) return EFS_ERR_BUSY;
    uint32_t retired = 0, state = 0;
    int rc = efs_client_rpc_put_ticket_settle(&ticket, 1, &retired);
    if (rc == EFS_OK && retired == 1) {
        efs_client_stripe_closed(&ticket);
        return EFS_OK;
    }
    /* A preceding stream member can prevent retirement even though SETTLE
     * durably rejected this ticket. Read that exact terminal state; BUSY,
     * transport loss, ADMITTED and missing state alone prove nothing. */
    if (rc != EFS_OK && rc != EFS_ERR_BUSY) return rc;
    rc = efs_client_rpc_put_ticket(&ticket, 1, &state);
    if (rc != EFS_OK) return rc;
    if (state != EFS_PUT_TICKET_PUBLISHED && state != EFS_PUT_TICKET_REJECTED)
        return EFS_ERR_BUSY;
    efs_client_stripe_closed(&ticket);
    return EFS_OK;
}

/* (Raft group, lane shard) order of the pass's streams (g_pass indices). */
static int settle_stream_cmp(const void *x, const void *y)
{
    const struct settle_batch *a = &g_pass[*(const uint32_t *)x], *b = &g_pass[*(const uint32_t *)y];
    uint32_t ga = efs_raft_shard_group(a->shard), gb = efs_raft_shard_group(b->shard);
    if (ga != gb) return ga < gb ? -1 : 1;
    return a->shard < b->shard ? -1 : a->shard > b->shard;
}

/* K225: the final verdict of an object a REPORT carried without an accepted answer, once-given-up ones included.
 * 1: published. 0: not published, and an admitted ticket is rejected on the host, so it never will be. Else the
 * error: no verdict. The reject retires nothing, so the verdict reads back as REJECTED or PUBLISHED: whichever was
 * applied first on the host. */
int efs_client_put_verdict(efs_ino_t ino, uint32_t ci, uint64_t object, uint64_t seq)
{
    struct efs_put_ticket t;
    pthread_mutex_lock(&g_ledger.mu);
    const struct ledger_entry *e = ledger_find(seq);
    int owned = e && !e->putting && e->ticket.ino == ino && e->ticket.ci == ci && e->ticket.object == object;
    if (owned) t = e->ticket;
    pthread_mutex_unlock(&g_ledger.mu);
    if (!owned) return EFS_ERR_IO; /* never infer a verdict from absence */
    uint32_t state = 0;
    int rc = efs_client_rpc_put_ticket(&t, 1, &state);
    /* The host refuses to reject a ticket while a staged multi-chunk publication of the chunk may still publish
     * it (BUSY inside the apply, so it reads ADMITTED again): that is another record in flight, not a verdict. Ask
     * again, one consensus round per ask, until it resolves or the call's own deadline ends the wait; with no deadline
     * at all nothing would end it, so one refusal is the end (the REPORT's records stay dirty and go again). */
    while (rc == EFS_OK && state == EFS_PUT_TICKET_ADMITTED) {
        efs_client_put_done(ino, ci, object);
        rc = efs_client_rpc_put_ticket_reject(&t);
        if (rc == EFS_OK) rc = efs_client_rpc_put_ticket(&t, 1, &state);
        if (rc == EFS_OK && state == EFS_PUT_TICKET_ADMITTED &&
            (!efs_client_rpc_deadline_ms() || efs_client_rpc_past_deadline() || efs_wait_cancelled()))
            rc = EFS_ERR_BUSY;
    }
    if (rc != EFS_OK) return rc;
    /* Only PUBLISHED and REJECTED are verdicts. RETIRED (a settle passed it; no read shows what it was) or a ticket
     * the host does not know proves nothing: the round fails, the whole body is never stored on a guess. */
    if (state != EFS_PUT_TICKET_PUBLISHED && state != EFS_PUT_TICKET_REJECTED) return EFS_ERR_IO;
    return state == EFS_PUT_TICKET_PUBLISHED;
}

/* K625: every ticket this mount holds for ino from chunk ci on is made terminal on the host, so that no copy of a
 * REPORT that names it can store anything later: an ADMITTED one is rejected and read back; PUBLISHED, REJECTED,
 * RETIRED and unknown ones are terminal already. Else the error, BUSY for one still admitted or still being PUT.
 * shortcut: two or three RPCs per ticket, one ticket at a time, under the caller's edge stripe; batch the status
 * reads if a large remainder shows in the close() timing. */
int efs_client_put_reject_from(efs_ino_t ino, uint32_t ci, uint32_t *rejected)
{
    for (uint64_t last = 0;;) {
        struct efs_put_ticket t;
        pthread_mutex_lock(&g_ledger.mu);
        const struct ledger_entry *e = ledger_after(last);
        int ours = 0, putting = 0;
        if (e) {
            t = e->ticket;
            putting = e->putting;
            ours = t.ino == ino && t.ci >= ci;
        }
        pthread_mutex_unlock(&g_ledger.mu);
        if (!e)
            return EFS_OK;
        last = t.id.seq;
        if (!ours)
            continue;
        if (putting)
            return EFS_ERR_BUSY;
        uint32_t state = 0;
        int rc = efs_client_rpc_put_ticket(&t, 1, &state);
        if (rc == EFS_OK && state == EFS_PUT_TICKET_ADMITTED) {
            (*rejected)++;
            efs_client_put_done(ino, t.ci, t.object);
            rc = efs_client_rpc_put_ticket_reject(&t);
            if (rc == EFS_OK)
                rc = efs_client_rpc_put_ticket(&t, 1, &state);
            if (rc == EFS_OK && state == EFS_PUT_TICKET_ADMITTED)
                rc = EFS_ERR_BUSY; /* a staged multi-chunk publication may still publish it */
        }
        /* STALE: at or below the stream's retirement floor. */
        if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND && rc != EFS_ERR_STALE)
            return rc;
    }
}

/* One stream, one SETTLE (*state = leading retired count). */
static int settle_stream(const struct settle_batch *sb, int *progress)
{
    struct efs_put_ticket t[EFS_PUT_TICKET_SETTLE_MAX];
    uint32_t retired = 0, n = settle_tickets(sb->seq, sb->n, t);
    if (!n) return EFS_OK;
    int rc = efs_client_rpc_put_ticket_settle(t, n, &retired);
    if (ticket_debug())
        fprintf(stderr, "put-ticket settle shard=%u n=%u first=%llu retired=%u rc=%d\n",
                sb->shard, n, (unsigned long long)t[0].id.seq, retired, rc);
    if (rc == EFS_OK && retired && settle_forget(t, n, retired, 1))
        *progress = 1;
    return rc;
}

/* Several streams of one group, one SETTLE_BATCH (mask of retired). */
static int settle_streams(const uint32_t *k, uint32_t nk, int *progress)
{
    struct efs_put_ticket t[EFS_PUT_TICKET_BATCH_MAX];
    uint32_t n = 0, mask = 0;
    for (uint32_t i = 0; i < nk; i++)
        n += settle_tickets(g_pass[k[i]].seq, g_pass[k[i]].n, t + n);
    if (n < 2) {
        if (!n) return EFS_OK;
        struct settle_batch one = {ticket_shard(&t[0]), 1, 0, {t[0].id.seq}};
        return settle_stream(&one, progress);
    }
    int rc = efs_client_rpc_put_ticket_batch(t, n, 1, &mask);
    if (ticket_debug())
        fprintf(stderr, "put-ticket settle batch streams=%u n=%u mask=%#x rc=%d\n",
                nk, n, mask, rc);
    if (rc == EFS_OK && mask && settle_forget(t, n, mask, 0))
        *progress = 1;
    return rc;
}

static int settle_pass(int *progress)
{
    uint32_t nb = 0;
    *progress = 0;
    for (uint64_t last = 0; ; ) {
        struct efs_put_ticket t;
        int done, putting;
        pthread_mutex_lock(&g_ledger.mu);
        const struct ledger_entry *next = ledger_after(last);
        if (!next) {
            pthread_mutex_unlock(&g_ledger.mu);
            break;
        }
        t = next->ticket;
        done = next->done;
        putting = next->putting;
        pthread_mutex_unlock(&g_ledger.mu);
        last = t.id.seq;
        uint32_t shard = ticket_shard(&t), k;
        for (k = 0; k < nb && g_pass[k].shard != shard; k++) ;
        if (k == nb) {
            if (nb == PASS_STREAMS) continue; /* next pass */
            g_pass[nb].shard = shard; g_pass[nb].n = 0; g_pass[nb].closed = 0; nb++;
        }
        if (g_pass[k].closed || g_pass[k].n == EFS_PUT_TICKET_SETTLE_MAX) continue;
        /* K225: a chunk still waits to read this ticket's verdict. */
        if (done && !putting && efs_client_put_held(t.ino, t.ci, t.object)) { g_pass[k].closed = 1; continue; }
        /* A ticket no table names any more will never be reported again.
         * Checked without the ledger lock: the tables take their own locks
         * and call efs_client_put_done under them. A landed object is in
         * its table before its PUT releases the ticket. */
        if (!done && !putting && !efs_client_put_referenced(t.ino, t.ci, t.object)) {
            pthread_mutex_lock(&g_ledger.mu);
            struct ledger_entry *e = ledger_find(t.id.seq);
            if (e && !e->putting) e->done = done = 1;
            pthread_mutex_unlock(&g_ledger.mu);
        }
        if (!done) { g_pass[k].closed = 1; continue; }
        g_pass[k].seq[g_pass[k].n++] = t.id.seq;
    }
    /* K32: the streams of one Raft group share SETTLE_BATCH entries (one
     * entry per stream was most of a write's settle cost: a file's chunks
     * spread over 64 lane-shard streams). Whole streams only, sorted by
     * lane shard; a stream alone keeps the single SETTLE. */
    uint32_t order[PASS_STREAMS], no = 0;
    for (uint32_t k = 0; k < nb; k++)
        if (g_pass[k].n) order[no++] = k;
    qsort(order, no, sizeof(order[0]), settle_stream_cmp);
    int result = EFS_OK;
    for (uint32_t a = 0, b; a < no; a = b) {
        uint32_t g = efs_raft_shard_group(g_pass[order[a]].shard), total = g_pass[order[a]].n;
        for (b = a + 1; b < no && efs_raft_shard_group(g_pass[order[b]].shard) == g &&
                        total + g_pass[order[b]].n <= EFS_PUT_TICKET_BATCH_MAX; b++)
            total += g_pass[order[b]].n;
        int rc = b - a == 1 ? settle_stream(&g_pass[order[a]], progress)
                            : settle_streams(order + a, b - a, progress);
        if (rc != EFS_OK && rc != EFS_ERR_BUSY && result == EFS_OK) result = rc;
        if (rc == EFS_ERR_FENCED || rc == EFS_ERR_NET) break;
    }
    return result;
}

int efs_client_put_settle(void)
{
    if (pthread_mutex_trylock(&g_ledger.settle_mu)) return EFS_ERR_BUSY;
    int progress = 1, rc = EFS_OK;
    uint64_t saved = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(0);
    for (unsigned round = 0; progress && round < 64 && rc == EFS_OK; round++) {
        if (efs_client_stop_owner())
            efs_client_stop_phase("settling", round + 1, 64);
        rc = settle_pass(&progress);
    }
    efs_client_rpc_set_deadline_ms(saved);
    pthread_mutex_unlock(&g_ledger.settle_mu);
    return rc;
}

/* Background settle: off the FUSE, REPORT and fsync threads. */
static struct {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    pthread_t tid;
    int started, stop, kicked;
} g_settle = {PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER, 0, 0, 0, 0};

static void *settle_main(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&g_settle.mu);
    while (!g_settle.stop) {
        if (!g_settle.kicked) {
            struct timespec ts;
            clock_gettime(CLOCK_REALTIME, &ts);
            ts.tv_sec += SETTLE_PERIOD_MS / 1000u;
            ts.tv_nsec += (long)(SETTLE_PERIOD_MS % 1000u) * 1000000L;
            if (ts.tv_nsec >= 1000000000L) { ts.tv_sec++; ts.tv_nsec -= 1000000000L; }
            pthread_cond_timedwait(&g_settle.cv, &g_settle.mu, &ts);
        }
        if (g_settle.stop) break;
        g_settle.kicked = 0;
        pthread_mutex_unlock(&g_settle.mu);
        if (efs_client_put_outstanding()) (void)efs_client_put_settle();
        pthread_mutex_lock(&g_settle.mu);
    }
    pthread_mutex_unlock(&g_settle.mu);
    return NULL;
}

void efs_client_put_settle_kick(void)
{
    pthread_mutex_lock(&g_settle.mu);
    if (!g_settle.started && !g_settle.stop &&
        !pthread_create(&g_settle.tid, NULL, settle_main, NULL))
        g_settle.started = 1;
    g_settle.kicked = 1;
    pthread_cond_signal(&g_settle.cv);
    pthread_mutex_unlock(&g_settle.mu);
}

void efs_client_put_settle_stop(void)
{
    efs_client_put_async_stop();
    pthread_mutex_lock(&g_settle.mu);
    int started = g_settle.started;
    g_settle.stop = 1;
    pthread_cond_signal(&g_settle.cv);
    pthread_mutex_unlock(&g_settle.mu);
    if (started) pthread_join(g_settle.tid, NULL);
    pthread_mutex_lock(&g_settle.mu);
    g_settle.started = 0;
    pthread_mutex_unlock(&g_settle.mu);
    /* Last pass at unmount. Unretired tickets stay for the collector. */
    int rc = efs_client_put_settle();
    fprintf(stderr, "efs: put tickets outstanding at unmount: %u (settle rc=%d)\n",
            efs_client_put_outstanding(), rc);
    pthread_mutex_lock(&g_ledger.mu);
    uint32_t peak = g_stream_peak, shard = g_stream_peak_shard;
    uint64_t walks = g_pass_walks, walked = g_pass_walked, ns = g_pass_ns;
    pthread_mutex_unlock(&g_ledger.mu);
    fprintf(stderr, "efs: put stream peak: %u tickets (shard %u), %llu head walks of %llu entries in %llu ms\n", peak,
            shard, (unsigned long long)walks, (unsigned long long)walked, (unsigned long long)(ns / 1000000u));
}
