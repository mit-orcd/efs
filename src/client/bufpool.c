/* Shared client body/scratch budget. Ownership transfers between the dirty
 * cache, read cache and PUT pipeline keep the allocation charged until free.
 * Failed publication therefore retains its charge, as required by D27. */
#include "efs/settings.h"
#include <efs/common.h>
#include <efs/rdma.h>
#include <pthread.h>
#include <stdlib.h>
#include <stdint.h>
#include <errno.h>
#include <unistd.h>
#include <assert.h>
#include "client_internal.h"
#include "buf_memory_limit.h"

#define BUF_SLAB_N 256
#define BUF_SLAB_MAX 64
#define BUFPOOL_MAX_FREE (BUF_SLAB_N * BUF_SLAB_MAX)
#define SLAB_BYTES ((uint64_t)BUF_SLAB_N * EFS_CHUNK_SIZE)
static void *g_bp[BUFPOOL_MAX_FREE];
static void *g_slabs[BUF_SLAB_MAX];
static int g_bp_n, g_bp_slabs;
static uint64_t g_live, g_reserved, g_heap, g_backing, g_metadata, g_meta_reserved;
static uint64_t g_hard, g_drain, g_read;
static __thread int t_pressure_alloc;
static __thread struct efs_buf_pressure_waiter *t_pressure_owner; /* efs_buf_pressure_behalf */
static pthread_mutex_t g_bp_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_once_t g_bp_once = PTHREAD_ONCE_INIT;
struct buf_credit { uint64_t body, metadata; };
static __thread struct buf_credit *t_credit_owner;
/* Borrowed credit is only spent under g_bp_mu; its owner's thread-specific value, which frees it, does not move. */
struct buf_credit *efs_buf_credit_self(void) { return t_credit_owner; }
struct buf_credit *efs_buf_credit_borrow(struct buf_credit *credit)
{
    struct buf_credit *had = t_credit_owner;
    t_credit_owner = credit;
    return had;
}
static pthread_key_t g_credit_key;
static int g_credit_key_error;
static __thread unsigned t_drain;

/* No inverse edge from this mutex to a cache, append or PUT-window lock. */
static struct efs_cv g_pressure_cv = EFS_CV_INIT;
static struct efs_buf_pressure_waiter *g_pressure_waiters; /* oldest first */
static __thread struct efs_buf_pressure_waiter *t_pressure_waiter;
/* Registered waiters, readable without g_bp_mu so a release with nobody waiting
 * (every append unlock, read-cache fill and pin release) takes no lock. A waiter
 * increments BEFORE it arms (reset + reserve recheck, stripe trylock); a signaler
 * changes its state BEFORE it loads the count; a full fence sits between the two
 * on each side (store-buffer pattern). So either the signaler sees the waiter and
 * takes the mutex, or the waiter's recheck sees the signaler's change. */
static int g_pressure_nwaiters;
static int pressure_waiters(void)
{
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    return __atomic_load_n(&g_pressure_nwaiters, __ATOMIC_SEQ_CST);
}
/* Room for this waiter's request, as efs_buf_reserve_request decides it. */
static int room_for_locked(uint64_t bytes, uint64_t metadata)
{
    return bytes <= g_hard && g_live + g_reserved <= g_hard - bytes &&
           metadata <= (8ull << 20) &&
           g_metadata + g_meta_reserved <= (8ull << 20) - metadata;
}

/* A drain copy leaves the parity fragments of the PUTs in flight their room: the PUT pool takes
 * one per job (at most EFS_WRITE_PIPELINE workers, each charged a whole chunk: buf_charge) from the
 * same headroom, and a cohort of copies that took all of it would starve its own PUTs
 * (dcache_put_now_budgeted) and publish nothing. */
#define BUF_PARITY_RESERVE ((uint64_t)EFS_WRITE_PIPELINE * EFS_CHUNK_SIZE)
/* A parity fragment is told from a copy by length alone (len > EFS_CHUNK_SIZE / 2). */
_Static_assert(EFS_CHUNK_SIZE == 128 * 1024, "BUF_PARITY_RESERVE assumes 128 KiB chunks: re-derive it");

/* The reserve never takes more than the headroom can give: a small memory budget scales g_drain
 * down (efs_buf_fit_memory), and a reserve of all of it would refuse every copy. The headroom
 * must hold a copy and its parity (two chunks) for the drain to publish anything. */
static uint64_t parity_reserve_locked(void)
{
    uint64_t room = g_drain > EFS_CHUNK_SIZE ? g_drain - EFS_CHUNK_SIZE : 0;
    return room < BUF_PARITY_RESERVE ? room : BUF_PARITY_RESERVE;
}

/* Room for one more drain copy, as buf_alloc decides it for a draining thread. */
static int scratch_room_locked(void)
{
    return g_live + g_reserved + EFS_CHUNK_SIZE + parity_reserve_locked() <= g_hard + g_drain;
}

/* The waiter the next capacity is kept for: the first queued whose request the
 * budget can hold at all. */
static struct efs_buf_pressure_waiter *pressure_head_locked(void)
{
    struct efs_buf_pressure_waiter *w = g_pressure_waiters;
    while (w && !(w->need_set && w->bytes <= g_hard && w->metadata <= (8ull << 20)))
        w = w->next;
    return w;
}
/* May `self` (NULL: not queued) reserve now? The head: when its request fits. Anyone else: when its request fits
 * BESIDE the head's, in both budgets, so passing the head never makes the head short (K333). A head that is short
 * therefore keeps everyone out. */
static int admissible_locked(const struct efs_buf_pressure_waiter *head,
                             const struct efs_buf_pressure_waiter *self,
                             uint64_t bytes, uint64_t metadata)
{
    if (!room_for_locked(bytes, metadata))
        return 0;
    return !head || head == self || /* both terms are within their budget: no overflow */
           room_for_locked(bytes + head->bytes, metadata + head->metadata);
}

/* A head less short of its request than ever renews its wait and the waits of
 * those queued behind it, whose turn that is progress toward. The first look as
 * head sets the mark; only a new low after it counts, and only those ahead of a
 * waiter renew it, so the renewals end. */
static struct efs_buf_pressure_waiter *pressure_head_near_locked(void)
{
    struct efs_buf_pressure_waiter *w = pressure_head_locked();
    if (!w)
        return NULL;
    uint64_t used = g_live + g_reserved, room = g_hard - w->bytes;
    uint64_t meta = g_metadata + g_meta_reserved, meta_room = (8ull << 20) - w->metadata;
    uint64_t shortfall = (used > room ? used - room : 0) +
                         (meta > meta_room ? meta - meta_room : 0);
    if (shortfall < w->best) {
        if (w->best != UINT64_MAX) {
            uint64_t now = efs_wait_now_ms();
            for (struct efs_buf_pressure_waiter *q = w; q; q = q->next)
                q->moved_ms = now;
        }
        w->best = shortfall;
    }
    return w;
}
static void pressure_changed_locked(int progress)
{
    int wake = 0;
    struct efs_buf_pressure_waiter *head = pressure_head_near_locked();
    for (struct efs_buf_pressure_waiter *w = g_pressure_waiters; w; w = w->next) {
        /* Capacity events wake only waiters that may now reserve (the head, and
         * any whose request fits beside it); progress (reclaimable memory) wakes
         * every waiter. */
        if (progress || (w != t_pressure_waiter &&
                         (!w->need_set ||
                          admissible_locked(head, w, w->bytes, w->metadata) ||
                          (w->scratch && scratch_room_locked())))) {
            w->changed = 1;
            /* Workers preparing a pressure cohort or a replay can wake
             * their owner without counting those events as foreign.
             * A replay PUT still does not raise g_puts_done (K170). */
            if (w != t_pressure_waiter && w != t_pressure_owner)
                w->foreign = 1; /* another thread's event: the waiter's own pass did not make it */
            wake = 1;
        }
    }
    if (wake)
        efs_cv_broadcast(&g_pressure_cv);
}
void efs_buf_pressure_begin(struct efs_buf_pressure_waiter *w)
{
    memset(w, 0, sizeof(*w));
    w->best = UINT64_MAX;
    efs_wait_begin(&w->wait);
    w->rec = efs_wait_record();
    __atomic_fetch_add(&g_pressure_nwaiters, 1, __ATOMIC_SEQ_CST);
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    w->registered = 1;
    pthread_mutex_lock(&g_bp_mu);
    struct efs_buf_pressure_waiter **last = &g_pressure_waiters;
    while (*last) last = &(*last)->next;
    *last = w;
    t_pressure_waiter = w;
    pthread_mutex_unlock(&g_bp_mu);
}
void efs_buf_pressure_end(void *arg)
{
    struct efs_buf_pressure_waiter *w = arg;
    if (!w->registered) return;
    pthread_mutex_lock(&g_bp_mu);
    int was_head = pressure_head_locked() == w;
    struct efs_buf_pressure_waiter **at = &g_pressure_waiters;
    while (*at && *at != w) at = &(*at)->next;
    if (*at) *at = w->next;
    t_pressure_waiter = NULL;
    struct efs_buf_pressure_waiter *head = pressure_head_near_locked();
    if (was_head && head) { /* its turn: the room may be there already */
        head->changed = 1;
        /* and with a new head others may fit beside it: wake them in the same step */
        for (struct efs_buf_pressure_waiter *q = head->next; q; q = q->next)
            if (q->need_set && admissible_locked(head, q, q->bytes, q->metadata))
                q->changed = 1;
        efs_cv_broadcast(&g_pressure_cv);
    }
    pthread_mutex_unlock(&g_bp_mu);
    efs_wait_end(&w->wait, NULL);
    w->registered = 0;
    __atomic_fetch_sub(&g_pressure_nwaiters, 1, __ATOMIC_SEQ_CST);
}
void efs_buf_pressure_reset(void)
{
    pthread_mutex_lock(&g_bp_mu);
    if (t_pressure_waiter) {
        t_pressure_waiter->changed = 0;
        t_pressure_waiter->scratch = 0;
        t_pressure_waiter->foreign = 0;
        memset(t_pressure_waiter->stripes, 0, sizeof(t_pressure_waiter->stripes));
    }
    pthread_mutex_unlock(&g_bp_mu);
}
void efs_buf_pressure_need(uint64_t bytes, uint64_t metadata)
{
    pthread_mutex_lock(&g_bp_mu);
    if (t_pressure_waiter) {
        t_pressure_waiter->bytes = bytes;
        t_pressure_waiter->metadata = metadata;
        t_pressure_waiter->need_set = 1;
        pressure_head_near_locked();
    }
    pthread_mutex_unlock(&g_bp_mu);
}
/* A replay or pressure worker names its submitter's waiter so a free
 * belongs to that pass. The submitter waits for every worker to finish
 * before ending its wait. Dereference only under g_bp_mu. */
struct efs_buf_pressure_waiter *efs_buf_pressure_self(void) { return t_pressure_waiter; }
struct efs_buf_pressure_waiter *efs_buf_pressure_behalf(struct efs_buf_pressure_waiter *w)
{
    struct efs_buf_pressure_waiter *previous = t_pressure_owner;
    t_pressure_owner = w;
    return previous;
}
/* Before a drain pass: another thread freeing drain scratch while the pass runs wakes this waiter. */
void efs_buf_pressure_scratch_arm(void)
{
    pthread_mutex_lock(&g_bp_mu);
    if (t_pressure_waiter)
        t_pressure_waiter->scratch = 1;
    pthread_mutex_unlock(&g_bp_mu);
}
/* A drain pass ended because the pool refused its scratch (live is at the cap
 * including drain headroom): other drains hold it and give it back as they
 * finish. A pass that published a chunk retries at once (it made room and progress);
 * one that published nothing waits for another thread's event, not for its own: its
 * closed PUT windows and freed copies are no reason to run the same pass again. */
void efs_buf_pressure_scratch(int published)
{
    pthread_mutex_lock(&g_bp_mu);
    struct efs_buf_pressure_waiter *w = t_pressure_waiter;
    if (w) {
        /* One retry of a pass that published nothing when room exists (a lone writer's transient
         * failure has no other thread to wake it); a second one in a row waits for an event. */
        int retry = !published && !w->foreign && !w->idle && scratch_room_locked();
        w->idle = published || w->foreign ? 0 : w->idle | retry;
        w->changed = published || w->foreign || retry;
    }
    pthread_mutex_unlock(&g_bp_mu);
}
int efs_buf_pressure_alloc_active(void) { return t_pressure_alloc; }
int efs_buf_pressure_alloc_scope(int active)
{
    int previous = t_pressure_alloc;
    t_pressure_alloc = active;
    return previous;
}
void efs_buf_pressure_watch(struct efs_qlock *stripe, int watch)
{
    pthread_mutex_lock(&g_bp_mu);
    if (t_pressure_waiter) {
        struct efs_qlock **slots = t_pressure_waiter->stripes;
        int empty = -1, found = -1;
        for (int i = 0; i < 16; i++) {
            if (slots[i] == stripe) found = i;
            if (!slots[i]) empty = i;
        }
        if (!watch && found >= 0) slots[found] = NULL;
        if (watch && found < 0) {
            if (empty >= 0) slots[empty] = stripe;
            else t_pressure_waiter->changed = 1; /* bounded-pass invariant */
        }
    }
    pthread_mutex_unlock(&g_bp_mu);
}
void efs_buf_pressure_unlock(struct efs_qlock *stripe)
{
    efs_qlock_unlock(stripe);
    if (!pressure_waiters()) return;
    pthread_mutex_lock(&g_bp_mu);
    int wake = 0;
    for (struct efs_buf_pressure_waiter *w = g_pressure_waiters; w; w = w->next)
        for (int i = 0; i < 16; i++)
            if (w->stripes[i] == stripe) {
                w->stripes[i] = NULL;
                w->changed = wake = w->foreign = 1; /* the holder is another thread */
            }
    if (wake) efs_cv_broadcast(&g_pressure_cv);
    pthread_mutex_unlock(&g_bp_mu);
}
void efs_buf_pressure_progress(void)
{
    if (!pressure_waiters()) return;
    pthread_mutex_lock(&g_bp_mu);
    pressure_changed_locked(1);
    pthread_mutex_unlock(&g_bp_mu);
}
/* The waiter of this thread's pass: its own, or the one a helper works for. */
static struct efs_buf_pressure_waiter *pass_waiter(void)
{
    return t_pressure_waiter ? t_pressure_waiter : t_pressure_owner;
}
/* K171/D64: a cached body's bytes reached the members (its first acknowledged
 * PUT), or its record committed and its room came back. A short head keeps
 * every other reservation out, and one that passes a head that fits takes only
 * room beside the head's (K333), so what can be cached without the store giving
 * room back is bounded by the pool: each is progress toward the head's turn and
 * toward those queued behind it. A body renews once for its PUT
 * (dcache_ent.room_noted) and its room returns once per commit, so PUTs and
 * REPORTs that go on failing run out of renewals. The head's new low alone misses
 * both: its mark can be older than the drain copies that raised the use. A
 * request that never fits is no head and holds nobody out, so one ahead of the
 * head is not renewed. */
void efs_buf_pressure_renew(void)
{
    if (!pressure_waiters()) return;
    pthread_mutex_lock(&g_bp_mu);
    uint64_t now = efs_wait_now_ms();
    const void *rec = efs_wait_record(); /* K396: this call published: PUT pool threads join its record */
    for (struct efs_buf_pressure_waiter *r = g_pressure_waiters; rec && r; r = r->next)
        if (r->rec == rec) r->spent = 0;
    for (struct efs_buf_pressure_waiter *r = pressure_head_locked(); r; r = r->next)
        r->moved_ms = now;
    pressure_changed_locked(1);
    pthread_mutex_unlock(&g_bp_mu);
}
int efs_buf_pressure_wait(uint64_t end_ms)
{
    struct efs_buf_pressure_waiter *w = t_pressure_waiter;
    int rc = EFS_OK;
    if (!w)
        return EFS_ERR_IO;
    pthread_mutex_lock(&g_bp_mu);
    for (;;) {
        efs_wait_moved(&w->wait, w->moved_ms);
        efs_wait_operation_moved(w->moved_ms); /* room came nearer */
        /* In a scope the wait ends without movement, notified or not. The
         * condition comes first: the head whose room is there is not refused. */
        if (efs_wait_current()) {
            uint64_t until = efs_wait_until(&w->wait, NULL);
            if (until && efs_wait_now_ms() >= until) {
                if (pressure_head_locked() != w || !room_for_locked(w->bytes, w->metadata))
                    rc = EFS_ERR_BUSY;
                break;
            }
        }
        if (w->changed)
            break;
        if (end_ms && efs_wait_now_ms() >= end_ms) {
            rc = EFS_ERR_BUSY;
            break;
        }
        rc = efs_wait_cond(&w->wait, &g_pressure_cv, &g_bp_mu, NULL, end_ms);
        if (rc != EFS_OK)
            break;
    }
    /* Queued with the room no nearer: the drains this writer runs next share the wait's B. */
    efs_wait_operation_stalled(&w->wait);
    if (rc == EFS_OK) w->owed = 1;
    pthread_mutex_unlock(&g_bp_mu);
    return rc;
}

/* This thread's wait is over by the rule above, asked without sleeping. */
int efs_buf_pressure_overdue(void)
{
    struct efs_buf_pressure_waiter *w = t_pressure_waiter;
    if (!w || !efs_wait_current())
        return 0;
    pthread_mutex_lock(&g_bp_mu);
    efs_wait_moved(&w->wait, w->moved_ms);
    efs_wait_operation_moved(w->moved_ms);
    efs_wait_operation_stalled(&w->wait); /* asked before a drain: it shares this B */
    uint64_t until = efs_wait_until(&w->wait, NULL);
    int over = until && efs_wait_now_ms() >= until &&
               (pressure_head_locked() != w || !room_for_locked(w->bytes, w->metadata));
    pthread_mutex_unlock(&g_bp_mu);
    return over;
}

static uint64_t budget_env(const char *name, uint64_t fallback,
                           uint64_t min, uint64_t max)
{
    const char *s = getenv(name);
    char *end;
    unsigned long long v = 0;
    if (s && *s && *s != '-') {
        errno = 0;
        v = strtoull(s, &end, 10);
        if (errno || *end != '\0' || v < min || v > max)
            v = fallback;
    } else
        v = fallback;
    efs_setting_u64(name, v);
    return v;
}
static void credit_destroy(void *unused)
{
    struct buf_credit *credit = unused;
    pthread_mutex_lock(&g_bp_mu);
    g_reserved -= credit->body;
    g_meta_reserved -= credit->metadata;
    if (credit->body || credit->metadata) pressure_changed_locked(0);
    pthread_mutex_unlock(&g_bp_mu);
    free(credit);
}
static void buf_init(void)
{
    g_credit_key_error = pthread_key_create(&g_credit_key, credit_destroy);
    g_hard = budget_env("EFS_DCACHE_HARD_BYTES", 256ull << 20,
                         SLAB_BYTES, 4ull << 30);
    g_drain = budget_env("EFS_DCACHE_DRAIN_BYTES", 64ull << 20,
                          SLAB_BYTES, 1ull << 30);
    /* Read headroom above the write and drain bounds: unpublished write
     * bodies cannot be evicted, and with enough writers they filled the
     * whole budget, so demand reads (and packed-read scratch) found no
     * buffer and failed ENOMEM/EBUSY (orcd-mini big test, 2026-10-20).
     * Read buffers are transient; writes never spend this headroom. */
    g_read = budget_env("EFS_DCACHE_READ_BYTES", 64ull << 20,
                         SLAB_BYTES, 1ull << 30);
#ifdef __linux__
    uint64_t memory=efs_buf_cgroup_limit("/proc/self/cgroup","/proc/self/mountinfo");
    efs_buf_fit_memory(memory,EFS_CHUNK_SIZE,&g_hard,&g_drain,&g_read);
    if (!g_hard || !g_drain || !g_read)
        fprintf(stderr,"buf-budget: cgroup memory limit unavailable, unsupported or too small; body allocations refused\n");
    efs_setting_u64("EFS_DCACHE_HARD_BYTES",g_hard);
    efs_setting_u64("EFS_DCACHE_DRAIN_BYTES",g_drain);
    efs_setting_u64("EFS_DCACHE_READ_BYTES",g_read);
#endif
    const char *trace = getenv("EFS_BUF_BUDGET_TRACE");
    if (trace && trace[0] && strcmp(trace,"0"))
        fprintf(stderr,"buf-budget hard=%llu drain=%llu slab=%llu\n",
                (unsigned long long)g_hard,(unsigned long long)g_drain,
                (unsigned long long)SLAB_BYTES);
}
static uint64_t buf_charge(uint32_t len)
{
    return len <= EFS_CHUNK_SIZE ? EFS_CHUNK_SIZE : len;
}
static int buf_in_slab(const void *p)
{
    uintptr_t a = (uintptr_t)p;
    for (int i = 0; i < g_bp_slabs; i++) {
        uintptr_t b = (uintptr_t)g_slabs[i];
        if (b && a >= b && a < b + SLAB_BYTES)
            return 1;
    }
    return 0;
}

#if EFS_FAULTS
static void fault_drain_update(void);
#endif

/* Request credit is reserved before append locking/server range reservation.
 * The caller must release it on every return. No waiting under cache locks. */
int efs_buf_reserve_request(uint64_t bytes, uint64_t metadata)
{
    int ok;
    pthread_once(&g_bp_once, buf_init);
#if EFS_FAULTS
    fault_drain_update();
#endif
    if (g_credit_key_error)
        return EFS_ERR_NOMEM;
    if (!t_credit_owner) {
        struct buf_credit *owner = calloc(1, sizeof(*owner));
        if (!owner)
            return EFS_ERR_NOMEM;
        if (pthread_setspecific(g_credit_key, owner)) {
            free(owner);
            return EFS_ERR_NOMEM;
        }
        t_credit_owner = owner;
    }
    pthread_mutex_lock(&g_bp_mu);
    struct efs_buf_pressure_waiter *head = pressure_head_locked();
    ok = !t_credit_owner->body && !t_credit_owner->metadata &&
         admissible_locked(head, t_pressure_waiter, bytes, metadata);
    if (ok) {
        /* The head's turn: those queued behind move up. A reservation that passed the head is no progress. */
        if (head && head == t_pressure_waiter) {
            uint64_t now = efs_wait_now_ms();
            for (struct efs_buf_pressure_waiter *w = head->next; w; w = w->next)
                w->moved_ms = now;
        }
        t_credit_owner->body = bytes;
        g_reserved += bytes;
        t_credit_owner->metadata = metadata;
        g_meta_reserved += metadata;
        if (t_pressure_waiter) /* K396, D64: a queued call's grant is its own progress; a stall it carried ends here */
            efs_wait_operation_moved(efs_wait_now_ms());
        /* K333: whoever passed the head left the head's room whole. */
        assert(!head || head == t_pressure_waiter || room_for_locked(head->bytes, head->metadata));
    }
    pthread_mutex_unlock(&g_bp_mu);
    return ok ? 0 : EFS_ERR_BUSY;
}
int efs_buf_reserve(uint64_t bytes)
{
    return efs_buf_reserve_request(bytes, 0);
}
void efs_buf_unreserve(void)
{
    pthread_mutex_lock(&g_bp_mu);
    if (t_credit_owner) {
        int held = t_credit_owner->body || t_credit_owner->metadata;
        g_reserved -= t_credit_owner->body;
        t_credit_owner->body = 0;
        g_meta_reserved -= t_credit_owner->metadata;
        t_credit_owner->metadata = 0;
        if (held) pressure_changed_locked(0);
    }
    pthread_mutex_unlock(&g_bp_mu);
}
/* Keep a pressure publication small enough to finish inside a write's
 * existing deadline. Waiting for the hard bound queues hundreds of MiB
 * before the first caller has to drain them. Read bodies are trimmed first. */
int efs_buf_should_drain(void)
{
    pthread_once(&g_bp_once, buf_init);
    pthread_mutex_lock(&g_bp_mu);
    int drain = g_live >= g_hard / 8;
    pthread_mutex_unlock(&g_bp_mu);
    return drain;
}

/* A pressure worker can have both its snapshot and a merge base live.
 * Leave capacity for the parity reserve and one more serial copy. This is
 * a scheduling hint. Each allocation still enforces the budget under lock. */
int efs_buf_drain_batch_fits(uint32_t n)
{
    if (n < 2 || n > EFS_WRITE_PIPELINE)
        return 0;
    pthread_once(&g_bp_once, buf_init);
    pthread_mutex_lock(&g_bp_mu);
    uint64_t need = (2ull * n + 1) * EFS_CHUNK_SIZE + parity_reserve_locked();
    int fits = need <= g_hard + g_drain &&
               g_live + g_reserved <= g_hard + g_drain - need;
    pthread_mutex_unlock(&g_bp_mu);
    return fits;
}

void efs_buf_drain_enter(void) { t_drain++; }
void efs_buf_drain_leave(void) { if (t_drain) t_drain--; }
void efs_buf_budget_stats(uint64_t *live, uint64_t *reserved,
                           uint64_t *backing, uint64_t *limit)
{
    pthread_once(&g_bp_once, buf_init);
    pthread_mutex_lock(&g_bp_mu);
    if (live) *live = g_live;
    if (reserved) *reserved = g_reserved;
    if (backing) *backing = g_backing + g_heap;
    if (limit) *limit = g_hard + g_drain + g_read; /* every allocation's ceiling */
    pthread_mutex_unlock(&g_bp_mu);
}

#if EFS_FAULTS
/* An owned recovery worker retains REAL charged scratch, rather than faking
 * malloc failure. Only fault builds and an explicit owned file enable it. */
static void *buf_alloc(uint32_t len, int speculative, int *rc);
static pthread_mutex_t fault_drain_mu = PTHREAD_MUTEX_INITIALIZER;
static void *fault_drain_bodies[(5ull << 30) / EFS_CHUNK_SIZE];
static unsigned fault_drain_count;
static __thread int fault_drain_reentrant;
static void fault_drain_update(void)
{
    const char *path = getenv("EFS_FAULT_DRAIN_FILE");
    if (!path || !*path || fault_drain_reentrant) return;
    pthread_mutex_lock(&fault_drain_mu);
    fault_drain_reentrant = 1;
    if (access(path, F_OK) != 0) {
        if (fault_drain_count) {
            unsigned released = fault_drain_count;
            while (fault_drain_count)
                efs_buf_free(fault_drain_bodies[--fault_drain_count], EFS_CHUNK_SIZE);
            fprintf(stderr,"buf-fault drain released=%u\n",released);
        }
    } else if (t_drain && !fault_drain_count &&
               g_hard + g_drain <= sizeof(fault_drain_bodies)/sizeof(void *) * EFS_CHUNK_SIZE) {
        while (fault_drain_count < sizeof(fault_drain_bodies)/sizeof(void *)) {
            void *body = buf_alloc(EFS_CHUNK_SIZE, 0, NULL);
            if (!body) break;
            memset(body,0xa5,EFS_CHUNK_SIZE); /* resident, not merely virtual */
            fault_drain_bodies[fault_drain_count++] = body;
        }
        uint64_t live,reserved,backing,limit;
        efs_buf_budget_stats(&live,&reserved,&backing,&limit);
        fprintf(stderr,"buf-fault drain held=%u live=%llu reserved=%llu backing=%llu limit=%llu\n",
                fault_drain_count,(unsigned long long)live,(unsigned long long)reserved,
                (unsigned long long)backing,(unsigned long long)limit);
    }
    fault_drain_reentrant = 0;
    pthread_mutex_unlock(&fault_drain_mu);
}
#endif

/* speculative: 1 = cache admission (half the normal budget), 2 = demand
 * read (normal budget plus drain and read headroom), 0 = write/other. */
static void *buf_alloc(uint32_t len, int speculative, int *rc)
{
    void *p = NULL;
    uint64_t charge = buf_charge(len), credit;
    int malloc_failed = 0;
    pthread_once(&g_bp_once, buf_init);
#if EFS_FAULTS
    fault_drain_update();
#endif
    pthread_mutex_lock(&g_bp_mu);
    int read = speculative == 2;
    if (read) speculative = 0;
    credit = speculative || read || t_drain || !t_credit_owner ? 0 :
             (t_credit_owner->body < charge ? t_credit_owner->body : charge);
    uint64_t extra = read ? g_drain + g_read : 0;
    /* Drain scratch can temporarily put live bytes above the normal cap.
     * Fully reserved allocations already own capacity: honor that promise
     * under the combined bound, which drain allocations also respect.
     * Unreserved/partly reserved writes still cannot spend drain headroom. */
    uint64_t limit = speculative ? g_hard / 2 :
        read ? g_hard + extra :
        (t_drain || credit == charge ? g_hard + g_drain : g_hard);
    if (t_drain && !speculative && !read && len > EFS_CHUNK_SIZE / 2) {
        uint64_t reserve = parity_reserve_locked();
        limit = limit > reserve ? limit - reserve : 0;
    }
    if (charge - credit > limit ||
        g_live + g_reserved > limit - (charge - credit) ||
        (speculative && pressure_head_locked())) /* prefetch: kept for the head */
        goto out;
    if (len <= EFS_CHUNK_SIZE && g_bp_n) {
        p = g_bp[--g_bp_n];
    } else if (len <= EFS_CHUNK_SIZE && g_bp_slabs < BUF_SLAB_MAX &&
               SLAB_BYTES <= g_hard + g_drain + (read ? g_read : 0) &&
               g_backing + g_heap <= g_hard + g_drain + (read ? g_read : 0) - SLAB_BYTES) {
        /* Serialize creation: the registered slab and its free-list become
         * visible together. Slabs remain registered for process lifetime. */
        p = malloc((size_t)SLAB_BYTES);
        if (!p) {
            malloc_failed = 1;
            goto out;
        }
        g_slabs[g_bp_slabs++] = p;
        g_backing += SLAB_BYTES;
        (void)efs_rdma_zc_region_add(p, (size_t)SLAB_BYTES);
        for (int i = 1; i < BUF_SLAB_N; i++)
            g_bp[g_bp_n++] = (uint8_t *)p + (size_t)i * EFS_CHUNK_SIZE;
    } else if (charge <= g_hard + g_drain + (read ? g_read : 0) &&
               g_backing + g_heap <= g_hard + g_drain + (read ? g_read : 0) - charge) {
        p = malloc((size_t)charge);
        if (p)
            g_heap += charge;
        else
            malloc_failed = 1;
    }
    if (p) {
        g_live += charge;
        if (t_credit_owner) t_credit_owner->body -= credit;
        g_reserved -= credit;
        /* K396, D64: the first buffer of a flush pass after a granted wait is the call's progress, at most once
         * between two publishes of this call, so refused uploads do not renew it for ever. Only the flush's
         * waiter (request UINT64_MAX): a write() waiting for admission is renewed by its queue's progress. */
        struct efs_buf_pressure_waiter *w = pass_waiter();
        if (t_pressure_alloc && w && w->bytes == UINT64_MAX && w->owed && !w->spent) {
            w->owed = 0;
            w->spent = 1;
            efs_wait_operation_moved(efs_wait_now_ms());
        }
    }
out:
    if (rc)
        *rc = p ? EFS_OK :
              (!malloc_failed && t_pressure_alloc ? EFS_ERR_DRAIN_BUDGET : EFS_ERR_NOMEM);
    pthread_mutex_unlock(&g_bp_mu);
    return p;
}

/* Speculative/cache admission is atomic with allocation. It never spends
 * request credit or drain capacity, and leaves half the normal budget for
 * demand reads and writes, including when queued jobs retain their bodies. */
void *efs_buf_alloc_prefetch(uint32_t len) { return buf_alloc(len, 1, NULL); }
/* Demand reads: normal budget plus the drain and read headroom. */
void *efs_buf_alloc_read(uint32_t len) { return buf_alloc(len, 2, NULL); }
void *efs_buf_alloc(uint32_t len) { return buf_alloc(len, 0, NULL); }
void *efs_buf_alloc_result(uint32_t len, int *rc) { return buf_alloc(len, 0, rc); }

/* K474: a dirty entry's own-byte record, far smaller than a chunk: charged at its size and zeroed. The caller's
 * reservation covers it (a write() reserves four chunks a chunk); without one it needs room inside the normal budget.
 * It never takes from the drain headroom, so records cannot keep a flush from its copy. */
void *efs_buf_record_alloc(uint32_t len)
{
    void *p = NULL;
    pthread_once(&g_bp_once, buf_init);
    pthread_mutex_lock(&g_bp_mu);
    uint64_t credit = !t_drain && t_credit_owner && t_credit_owner->body >= len ? len : 0;
    if ((credit || (len <= g_hard && g_live + g_reserved <= g_hard - len)) && (p = calloc(1, len))) {
        g_live += len;
        if (credit)
            t_credit_owner->body -= credit;
        g_reserved -= credit;
    }
    pthread_mutex_unlock(&g_bp_mu);
    return p;
}
void efs_buf_record_free(void *p, uint32_t len)
{
    if (!p)
        return;
    free(p);
    pthread_mutex_lock(&g_bp_mu);
    g_live -= len;
    pressure_changed_locked(0);
    pthread_mutex_unlock(&g_bp_mu);
}

void efs_buf_free(void *p, uint32_t len)
{
    if (!p)
        return;
    uint64_t charge = buf_charge(len);
    pthread_mutex_lock(&g_bp_mu);
    g_live -= charge;
    pressure_changed_locked(0);
    if (len <= EFS_CHUNK_SIZE && buf_in_slab(p)) {
        g_bp[g_bp_n++] = p;
    } else {
        g_heap -= charge;
        free(p);
    }
    pthread_mutex_unlock(&g_bp_mu);
}

/* Bound collision metadata independently of body lifetime. Embedded bucket
 * heads are fixed storage. Heap nodes remain charged when reused. */
void *efs_buf_metadata_alloc(size_t size)
{
    void *p = NULL;
    pthread_mutex_lock(&g_bp_mu);
    uint64_t credit = !t_credit_owner ? 0 :
        (t_credit_owner->metadata < size ? t_credit_owner->metadata : size);
    if (size - credit <= (8ull << 20) &&
        g_metadata + g_meta_reserved <= (8ull << 20) - (size - credit)) {
        p = calloc(1, size);
        if (p) {
            g_metadata += size;
            if (t_credit_owner) t_credit_owner->metadata -= credit;
            g_meta_reserved -= credit;
        }
    }
    pthread_mutex_unlock(&g_bp_mu);
    return p;
}
void efs_buf_metadata_free(void *p, size_t size)
{
    if (!p) return;
    pthread_mutex_lock(&g_bp_mu);
    g_metadata -= size;
    pressure_changed_locked(0);
    free(p);
    pthread_mutex_unlock(&g_bp_mu);
}

void efs_buf_metadata_stats(uint64_t *live, uint64_t *reserved, uint64_t *limit)
{
    pthread_mutex_lock(&g_bp_mu);
    *live = g_metadata;
    *reserved = g_meta_reserved;
    *limit = 8ull << 20;
    pthread_mutex_unlock(&g_bp_mu);
}
