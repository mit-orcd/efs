/* efs-fuse: append reservation and pressure flush. */
#include "fuse_internal.h"
#include "append.h"
#include "open.h"
#include "writeback.h"
#include "../put_full.h"
#include "../put_window.h"
#include "efs/busy_pace.h"

/* Serialize O_APPEND reserve+patch with close/fsync flush. Four threads
 * each write+close: without this, two flushes GET the same unpublished
 * base and the last PUT zeros the other's lines (concurrent_appends
 * 200 reserved bytes, 191 lines, NULs in the middle). */
/* Same-file append writes and close/fsync share one lock, one per inode:
 * an efs_qlock (FIFO, a waiter follows the holder's progress; progress.h,
 * K171) in an entry found through 64 buckets. Before, the 64 locks themselves
 * were the stripes, so fsync() of a file waited for an unrelated file's flush
 * and REPORT whenever their inodes shared a stripe (nuc, Dec 4: 177 against
 * 101 ms; docs/status/2026-12/clientflush-append-lock-20261204.md).
 * A bucket mutex is a leaf: held for the lookup and the share count only,
 * never across a wait. Every take raises its entry's share and keeps it until
 * append_unlock, or drops it on the exit that did not take the lock; the last
 * share frees the entry. A holder and every queued waiter hold a share, so a
 * freed entry has neither, and no thread is inside its qlock calls. */
#define APPEND_MU_N 64
struct append_ent {
    efs_ino_t ino;
    unsigned shares; /* the bucket's mu */
    struct efs_qlock q;
    struct append_ent *next;
};
static struct append_bucket {
    pthread_mutex_t mu;
    struct append_ent *head;
} g_append_mu[APPEND_MU_N];
static uint64_t g_append_ents; /* atomic: live entries */
static pthread_once_t g_append_mu_once = PTHREAD_ONCE_INIT;

static void append_mu_init(void)
{
    int i;

    for (i = 0; i < APPEND_MU_N; i++)
        if (pthread_mutex_init(&g_append_mu[i].mu, NULL))
            abort();
}

static struct append_bucket *append_bucket(efs_ino_t ino)
{
    pthread_once(&g_append_mu_once, append_mu_init);
    return &g_append_mu[efs_ino_lock_slot(ino, APPEND_MU_N)];
}

/* The inode's entry with one more share, made on first use; NULL without memory. */
static struct append_ent *append_ent_take(efs_ino_t ino)
{
    struct append_bucket *b = append_bucket(ino);
    pthread_mutex_lock(&b->mu);
    struct append_ent *e = b->head;
    while (e && e->ino != ino)
        e = e->next;
    if (!e && (e = calloc(1, sizeof(*e)))) {
        if (efs_qlock_init(&e->q) != EFS_OK) {
            free(e);
            e = NULL;
        } else {
            e->ino = ino;
            e->q.per_file = 1;
            e->next = b->head;
            b->head = e;
            __atomic_add_fetch(&g_append_ents, 1, __ATOMIC_RELAXED);
        }
    }
    if (e)
        e->shares++;
    pthread_mutex_unlock(&b->mu);
    return e;
}

/* One share less; the last one frees the entry. */
static void append_ent_drop(struct append_ent *e)
{
    struct append_bucket *b = append_bucket(e->ino);
    pthread_mutex_lock(&b->mu);
    if (--e->shares) {
        e = NULL;
    } else {
        struct append_ent **at = &b->head;
        while (*at != e)
            at = &(*at)->next;
        *at = e->next;
        __atomic_sub_fetch(&g_append_ents, 1, __ATOMIC_RELAXED);
    }
    pthread_mutex_unlock(&b->mu);
    if (e) {
        pthread_mutex_destroy(&e->q.mu);
        free(e);
    }
}

uint64_t append_lock_entries(void)
{
    return __atomic_load_n(&g_append_ents, __ATOMIC_RELAXED);
}

/* try: efs_qlock_trylock. watch: the pressure flush's admission watch is set
 * on the lock before the try and stays when it is refused, so the holder's or
 * the queue's release wakes the waiter (bufpool.c); their shares keep the
 * address alive until that release. */
static int append_take(efs_ino_t ino, const char *op, int try, int watch)
{
    struct append_ent *e = append_ent_take(ino);
    if (!e)
        return EFS_ERR_NOMEM;
    if (watch)
        efs_buf_pressure_watch(&e->q, 1);
    int rc = try ? efs_qlock_trylock(&e->q, ino, op) : efs_qlock_lock(&e->q, ino, op);
    if (rc == EFS_OK && watch)
        efs_buf_pressure_watch(&e->q, 0);
    if (rc != EFS_OK)
        append_ent_drop(e);
    return rc;
}

int append_lock(efs_ino_t ino, const char *op)
{
    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : append_take(ino, op, 0, 0);
}

int append_lock_flush(efs_ino_t ino)
{
    return append_take(ino, "flush", 0, 0);
}

int append_lock_try(efs_ino_t ino, const char *op, int watch)
{
    return append_take(ino, op, 1, watch);
}

/* The entry of an inode this thread holds: its share keeps it. */
static struct append_ent *append_ent_held(efs_ino_t ino)
{
    struct append_bucket *b = append_bucket(ino);
    pthread_mutex_lock(&b->mu);
    struct append_ent *e = b->head;
    while (e && e->ino != ino)
        e = e->next;
    pthread_mutex_unlock(&b->mu);
    if (!e)
        abort(); /* released without a take */
    return e;
}

struct efs_qlock *append_mu(efs_ino_t ino)
{
    return &append_ent_held(ino)->q;
}

void append_unlock(efs_ino_t ino)
{
    struct append_ent *e = append_ent_held(ino);
    efs_buf_pressure_unlock(&e->q);
    append_ent_drop(e);
}

/* Close: flush and the REPORT that publishes it are one critical
 * section with O_APPEND writes. FUSE_FLUSH and FUSE_FSYNC do not carry
 * the open flags (fi->flags is zero here), so this cannot key off
 * O_APPEND. A write between the PUT and the REPORT merged into the
 * span still in flight; the next image left that offset zero
 * (concurrent_appends: size 1600, 16 NUL bytes). */
/* 1 if this inode can still have bytes this client has not published:
 * a queued/in-flight wb job, a mark in the dirty set, or a dcache slot
 * that pins it (dirty, or clean-before-PUT inside a PUT window — the pin
 * is held until the slot is dropped). These are the three places
 * unpublished data lives (project-state "nothing to flush"). */
static int efs_ino_has_unpublished(efs_ino_t ino)
{
    return efs_wb_pending(ino) ||
           efs_client_ino_has_unpublished_data(ino);
}

static int efs_append_flush_report_run(struct fuse_file_info *fi, efs_ino_t ino,
                                       uint64_t inherited, uint64_t started)
{
    static int env_rpc_prof = -1; /* W143: read once, per-op path; any thread may be first */
    if (__atomic_load_n(&env_rpc_prof, __ATOMIC_ACQUIRE) < 0)
        __atomic_store_n(&env_rpc_prof, getenv("EFS_RPC_PROF") != NULL, __ATOMIC_RELEASE);
    int rc;
    int profile = __atomic_load_n(&env_rpc_prof, __ATOMIC_RELAXED);
    uint64_t t0=profile?stats_now_ms():0,t1=0,t2=0,t3=0;

    (void)fi;
    if (!ino || virt_kind(ino))
        return EFS_OK;
    /* Every close(2) — read-only opens and dup'd fds included — reached
     * dcache_flush_ino_pass, which probes size/128 KiB dcache slots (two
     * mutex pairs and a chain walk each, all 65536 slots past 8 GiB)
     * under the append stripe. dcache_steal_dirty was 36.9 % of the
     * client's cycles during an ecopy --verify (Sep 30 2026,
     * results/measure/20260930-205300-ecopy-perf-review). A clean inode
     * has nothing to publish; the REPORT for it would carry no record. */
    if (!efs_ino_has_unpublished(ino))
        return EFS_OK;
    if (efs_client_rpc_past_deadline()) {
        fprintf(stderr, "flush-prepare-fail ino=%llu stage=deadline rc=%d\n",
                (unsigned long long)ino, EFS_ERR_BUSY);
        return EFS_ERR_BUSY;
    }
    rc = efs_wb_sync_ino(ino);
    if (rc != EFS_OK) {
        fprintf(stderr, "flush-prepare-fail ino=%llu stage=writeback rc=%d\n",
                (unsigned long long)ino, rc);
        return rc;
    }
    t1=stats_now_ms();
    uint64_t lock_entry = stats_now_ms();
    uint64_t effective = efs_client_rpc_deadline_ms();
    int expired = efs_client_rpc_past_deadline();
    rc = expired ? EFS_ERR_BUSY : append_lock_flush(ino);
    if (rc != EFS_OK) {
        uint64_t lock_return = stats_now_ms();
        fprintf(stderr, "flush-prepare-fail ino=%llu stage=append-lock rc=%d "
                "start_ms=%llu wb_return_ms=%llu lock_entry_ms=%llu "
                "lock_return_ms=%llu inherited_deadline_ms=%llu "
                "effective_deadline_ms=%llu stripe=%u deadline_before_attempt=%d\n",
                (unsigned long long)ino, rc, (unsigned long long)started,
                (unsigned long long)t1, (unsigned long long)lock_entry,
                (unsigned long long)lock_return, (unsigned long long)inherited,
                (unsigned long long)effective,
                efs_ino_lock_slot(ino, APPEND_MU_N),
                expired);
        return rc;
    }
#if EFS_FAULTS
    /* K625 test hook: while the named file exists a flush waits here, holding the file's append stripe */
    const char *hold = getenv("EFS_FAULT_FLUSH_STRIPE_HOLD_FILE");
    if (hold && !access(hold, F_OK)) {
        fprintf(stderr, "test-flush-stripe-hold ino=%llu\n", (unsigned long long)ino);
        while (!access(hold, F_OK))
            usleep(10000);
    }
#endif
    if(profile)t2=stats_now_ms();
    rc = efs_dcache_flush_ino(ino);
    if(profile)t3=stats_now_ms();
    if (rc == EFS_OK)
        rc = efs_client_report_dirty_ino(ino, 1);
    append_unlock(ino);
    if(profile) {
        uint64_t end=stats_now_ms();
        if(end-t0>=100)
            fprintf(stderr,"CLOSE-PROF ino=%llu mono_ms=%llu total_ms=%llu wb_ms=%llu append_lock_ms=%llu put_ms=%llu report_ms=%llu rc=%d\n",
                (unsigned long long)ino,(unsigned long long)end,
                (unsigned long long)(end-t0),(unsigned long long)(t1-t0),
                (unsigned long long)(t2-t1),(unsigned long long)(t3-t2),
                (unsigned long long)(end-t3),rc);
    }
    return rc;
}

static int append_flush_room_run(const char *caller, efs_ino_t ino,
                                 uint64_t inherited,
                                 struct efs_buf_pressure_waiter *w)
{
    int outer = efs_buf_pressure_alloc_scope(1);
    uint64_t started = 0;
    unsigned passes = 0;
    int rc;
    for (;;) {
        /* Armed before the pass, as write admission: a release during it is kept. */
        efs_buf_pressure_reset();
        if (w->registered) {
            /* A fenced session fails mutations with EIO; a fence wakes this wait. */
            if (efs_client_session_fenced()) { rc = EFS_ERR_FENCED; break; }
            efs_rdcache_trim();
            efs_dcache_trim_metadata();
            efs_buf_pressure_scratch_arm();
        }
        uint64_t done = efs_dcache_puts_done();
        rc = efs_append_flush_report_run(NULL, ino, inherited, stats_now_ms());
        passes++;
        if (!w->registered) {
            if (rc != EFS_ERR_DRAIN_BUDGET)
                goto out; /* never waited */
            started = stats_now_ms();
            efs_buf_pressure_begin(w);
            /* A request no budget can hold: never the head, so it queues nobody, and
             * a release wakes it only when a drain copy fits (progress still does).
             * Without it every free by any thread re-ran the pass. */
            efs_buf_pressure_need(UINT64_MAX, 0);
            continue;
        }
        if (rc == EFS_ERR_BUSY && efs_client_rpc_past_deadline())
            rc = EFS_ERR_AGAIN;
        if (rc != EFS_ERR_DRAIN_BUDGET)
            break;
        efs_buf_pressure_scratch(efs_dcache_puts_done() != done);
        int wait_rc = efs_buf_pressure_wait(efs_client_rpc_deadline_ms());
        if (wait_rc != EFS_OK) {
            rc = wait_rc == EFS_ERR_BUSY ? EFS_ERR_AGAIN : wait_rc;
            break;
        }
    }
    if (efs_dcache_trace_on())
        fprintf(stderr, "flush-room-wait caller=%s ino=%llu passes=%u waited_ms=%llu rc=%d\n",
                caller, (unsigned long long)ino, passes,
                (unsigned long long)(stats_now_ms() - started), rc);
out:
    efs_buf_pressure_alloc_scope(outer);
    return rc;
}

/* The flush a write(), fsync(), close(), fallocate(), utimens() or truncate runs
 * before it goes on; caller names it in the trace. K171: it has no total of its own: a
 * caller's deadline (truncate's) covers queued writes, append serialization and every
 * pass, and without one each wait ends for lack of progress. Worker RPCs inherit the
 * scope; accepted jobs retain their completion ownership.
 * K170: a buffer the cache budget refuses the flush is room that other drains
 * still hold, not this call's verdict: wait for it, with no append stripe held
 * and no drain copy of its own, and publish again. The caller keeps its
 * reservations, so the wait ends at the caller's deadline, or for lack of releases, as
 * EFS_ERR_AGAIN, or as EFS_ERR_QUOTA where the store refuses as full (K176).
 * A real allocation failure stays EFS_ERR_NOMEM. */
int efs_append_flush_report(const char *caller, efs_ino_t ino)
{
    /* K171 rule B (D80): these three store the bytes written before them as their own copies. truncate, utimens,
     * fallocate and O_APPEND need every upload of the file marked before their next step, so they keep the old wait. */
    int own = !strcmp(caller, "close") || !strcmp(caller, "fsync") || !strcmp(caller, "o_sync");
    uint64_t previous = efs_client_rpc_deadline_ms();
    struct efs_wait_scope scope; /* K171, as in efs_fuse_write */
    efs_wait_scope_enter(&scope, previous);
    struct efs_buf_pressure_waiter waiter = { 0 };
    uint64_t refused = efs_client_put_refused(); /* K176: this call begins */
    int rc;
    pthread_cleanup_push(put_win_own_restore, (void *)(intptr_t)put_win_own_scope(own));
    pthread_cleanup_push(efs_buf_pressure_end, &waiter);
    rc = append_flush_room_run(caller, ino, previous, &waiter);
    pthread_cleanup_pop(1);
    pthread_cleanup_pop(1);
    efs_wait_scope_leave(&scope);
    /* K176: no room came because nothing can be stored (fuse_write_admit's rule). */
    if (rc == EFS_ERR_AGAIN && !efs_client_session_fenced() &&
        (efs_client_put_cluster_full() || efs_client_put_full_since(refused)))
        rc = EFS_ERR_QUOTA;
    return rc;
}

/* Background publication is not fsync: flush a fixed dirty cohort, then
 * publish completed PUTs. Do not wait for subsequently accepted WB jobs or all
 * of the inode's future PUT windows, and never consume a foreground WB error.
 * The regular fsync/close path still drains every prior write and window. */
static int pressure_flush_locked(efs_ino_t ino)
{
    int rc = efs_dcache_flush_pressure_ino(ino);
    /* K170: a cohort cut short by the scratch budget still PUT its leading chunks (their
     * copies are already freed); REPORT commits them and releases their body pins, which
     * lets the writer's trim free the bodies, the memory this writer can reclaim. */
    if (rc == EFS_OK || rc == EFS_ERR_NOMEM || rc == EFS_ERR_DRAIN_BUDGET) {
        int rr = efs_client_report_pressure_ino(ino);
        /* The cohort keeps its own origin when its REPORT is merely BUSY or cut by the budget. */
        if (rr != EFS_OK && (rc == EFS_OK || (rr != EFS_ERR_BUSY && rr != EFS_ERR_DRAIN_BUDGET))) rc = rr;
    }
    return rc;
}

int fuse_pressure_flush(efs_ino_t ino)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    struct efs_wait_scope scope; /* K171, as in efs_fuse_write */
    efs_wait_scope_enter(&scope, previous);
    /* Reclaim may choose another inode. Never spend the write's entire
     * budget waiting behind a close/append (or another pressure drainer).
     * A skipped stripe owns no new bytes and is not a successful flush. */
    int rc = EFS_ERR_BUSY;
    if (!efs_client_rpc_past_deadline()) {
        int lr = append_lock_try(ino, "pressure", 1);
        if (lr == EFS_OK) {
            rc = efs_client_rpc_past_deadline() ? EFS_ERR_BUSY :
                 pressure_flush_locked(ino);
            append_unlock(ino);
        } else {
            rc = lr == EFS_ERR_BUSY ? FUSE_PRESSURE_CONTENDED : lr; /* held, or others queued */
        }
    }
    efs_wait_scope_leave(&scope);
    return rc;
}

/* One coalesced pressure wakeup, no payload/entry ownership in the queue.
 * The existing snapshot/PUT/REPORT path owns each cohort. Successful admission
 * keeps its reservation; only real budget refusal takes the foreground path.
 * Shutdown cancels a running drain's waits and joins this worker before writeback or client state is destroyed. */
static struct {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    pthread_t thread;
    int started, pending, stop;
    struct efs_progress *drain; /* the running drain's record, which a stop cancels */
} g_pressure = { .mu = PTHREAD_MUTEX_INITIALIZER,
                 .cv = PTHREAD_COND_INITIALIZER };

static void *fuse_pressure_main(void *unused)
{
    efs_ino_t after = 0;
    (void)unused;
    pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, NULL);
    pthread_mutex_lock(&g_pressure.mu);
    for (;;) {
        while (!g_pressure.pending && !g_pressure.stop)
            pthread_cond_wait(&g_pressure.cv, &g_pressure.mu);
        if (g_pressure.stop)
            break;
        g_pressure.pending = 0;
        pthread_mutex_unlock(&g_pressure.mu);
        for (int n = 0; n < 16 && efs_buf_should_drain(); ++n) {
            pthread_mutex_lock(&g_pressure.mu);
            int stop = g_pressure.stop;
            pthread_mutex_unlock(&g_pressure.mu);
            if (stop)
                break;
            efs_ino_t ino = efs_dcache_pressure_ino(after);
            if (!ino && after) {
                after = 0;
                ino = efs_dcache_pressure_ino(0);
            }
            if (!ino)
                break;
            after = ino;
            efs_buf_drain_enter();
            /* K171: a drain has no total, so a stop cancels it; it retains what it had not finished. */
            struct efs_wait_scope scope;
            efs_wait_scope_enter(&scope, 0);
            pthread_mutex_lock(&g_pressure.mu);
            g_pressure.drain = efs_wait_record();
            if (g_pressure.stop)
                efs_wait_cancel(g_pressure.drain);
            pthread_mutex_unlock(&g_pressure.mu);
            int rc = fuse_pressure_flush(ino);
            pthread_mutex_lock(&g_pressure.mu);
            g_pressure.drain = NULL;
            pthread_mutex_unlock(&g_pressure.mu);
            efs_wait_scope_leave(&scope);
            efs_buf_drain_leave();
            if (rc == FUSE_PRESSURE_CONTENDED)
                continue;
            if (rc != EFS_OK) {
                /* No success acknowledgement or retirement on failure. The
                 * existing drain retains data and uncertain REPORT ownership;
                 * fsync/close/next pressure must resolve it in the usual way. */
                fprintf(stderr, "background-pressure ino=%llu rc=%d retained\n",
                        (unsigned long long)ino, rc);
                break;
            }
            efs_rdcache_trim();
            efs_dcache_trim_metadata();
        }
        pthread_mutex_lock(&g_pressure.mu);
    }
    pthread_mutex_unlock(&g_pressure.mu);
    return NULL;
}

int fuse_pressure_kick(void)
{
    pthread_mutex_lock(&g_pressure.mu);
    int ready = !g_pressure.stop;
    if (ready && !g_pressure.started) {
        ready = pthread_create(&g_pressure.thread, NULL, fuse_pressure_main, NULL) == 0;
        g_pressure.started = ready;
    }
    if (ready) {
        g_pressure.pending = 1;
        pthread_cond_signal(&g_pressure.cv);
    }
    pthread_mutex_unlock(&g_pressure.mu);
    return ready;
}

void fuse_pressure_stop(void)
{
    pthread_mutex_lock(&g_pressure.mu);
    g_pressure.stop = 1;
    pthread_cond_broadcast(&g_pressure.cv);
    if (g_pressure.drain)
        efs_wait_cancel(g_pressure.drain);
    int started = g_pressure.started;
    pthread_mutex_unlock(&g_pressure.mu);
    if (started)
        pthread_join(g_pressure.thread, NULL);
    pthread_mutex_lock(&g_pressure.mu);
    g_pressure.started = 0;
    pthread_mutex_unlock(&g_pressure.mu);
}

/* utimens(mtime) on an inode with buffered writes: publish them first
 * (the same flush+REPORT close would run) so the SETATTR that follows
 * is the later event on the server. Clean inode: nothing. */
int efs_utimens_flush_dirty(efs_ino_t ino)
{
    if (!ino || virt_kind(ino))
        return EFS_OK;
    /* The dirty SET is not "has unpublished data": a threshold REPORT
     * (only_ino=0) snapshots the ino mark that dcache_note_size set and
     * ships an irec-only record while the bytes are still a dirty dcache
     * entry; the set is then clean, the data is not. The dcache pin is
     * held exactly while such entries exist (the evictor keys on the
     * same predicate). Without it this returned early, the SETATTR went
     * out, and the close published the chunk under the new mtime_gen
     * (1–2 of 5760 files per ecopy-shaped burst, Sep 30 trace: the
     * flush line printed with no report, the steal came after the
     * setattr). */
    if (!efs_ino_has_unpublished(ino))
        return EFS_OK;
    return efs_append_flush_report("utimens", ino);
}

/* O_APPEND writes: the kernel sets the offset from its i_size but does not
 * serialize concurrent appends to a FUSE file (no i_rwsem around the
 * read-i_size + write + update-i_size sequence), so two racing appends can
 * read the same i_size and overwrite each other. Serialize them here and
 * re-read the true end from the local table (updated synchronously by each
 * write via dcache_note_size / the writeback worker). */

off_t append_end_offset(efs_ino_t ino)
{
    struct efs_inode cur;
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    uint64_t size = 0;
    if (efs_export_get_inode(&g_client.export, ino, &cur) == 0)
        size = cur.size;
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
    return (off_t)size;
}

/* Drop the stripe while backing off and reacquire it within the same
 * inherited call budget. On timeout it stays unowned by this caller. */
static int append_retry_wait(efs_ino_t ino,unsigned delay_us,int *held)
{
    append_unlock(ino);*held=0;
    uint64_t deadline=efs_client_rpc_deadline_ms(),now=stats_now_ms();
    if(deadline && now>=deadline)return EFS_ERR_BUSY;
    if(deadline && deadline-now<(delay_us+999u)/1000u)
        delay_us=(unsigned)(deadline-now)*1000u;
    usleep(delay_us);
    int rc=append_lock(ino,"append");
    if(rc==EFS_OK)*held=1;
    return rc;
}

/* The loop's reservation identity, for a wait that may free it. */
struct append_sent { const struct efs_opid_req *q; uint64_t len; int *slot, *sent; struct append_owed **file; };
static void append_release_sent(efs_ino_t ino, const struct append_sent *id);

/* All local writers honor a publication handoff. In-flight writers finish
 * before the publisher takes the append stripe; later reservations wait
 * without owning it, allowing queued PUT/REPORT work to drain. A running
 * publication is waited for on its progress (K171), one wait over all those met
 * here: only a hand-off starts B anew, so publications that keep failing do not
 * hold a write past it. The window after one has a known end and is slept out. */
static int append_publication_wait(efs_ino_t ino,int *held,const struct append_sent *id)
{
    struct efs_wait w;
    uint64_t handed=UINT64_MAX; /* the hand-off w began under */
    for (;;) {
        uint64_t now=stats_now_ms();int publishing=0;
        uint64_t until=efs_open_append_handoff(ino,&publishing);
        if(!publishing && until<=now)return EFS_OK;
        int rc;
        if(publishing){
            if(until!=handed){efs_wait_begin(&w);handed=until;}
            append_unlock(ino);*held=0;
            append_release_sent(ino,id);
            rc=efs_open_append_published_wait(ino,&w);
            if(rc==EFS_OK && (rc=append_lock(ino,"append"))==EFS_OK)*held=1;
        }else rc=append_retry_wait(ino,(unsigned)((until-now)*1000u),held);
        if(rc!=EFS_OK)return rc;
    }
}

/* A reservation takes its identity under the stripe, just before its send, and
 * no unsent identity is slept on (K171): once EFS_OPID_REPLY_CACHE later ones
 * were issued, the oldest unresolved one closes admission to every operation of
 * the mount (opid_take_locked). So the take never waits. With none free, the
 * stage and the stripe are given back first, the sleep is for an identity to
 * end, and the caller starts its round again: that older operation may need
 * the stripe to finish. The sleepers leave in the order they first slept
 * (turn). Returns the slot; -1 with the stripe retaken, ask again; -2 without
 * it, give up. */
static int append_identity_take(efs_ino_t ino, struct efs_opid_req *q,
                                struct efs_append_stage *stage, uint64_t *until,
                                struct efs_append_turn *turn, int *held)
{
    int slot = efs_client_append_try_begin(q);
    if (slot >= 0) {
        if (turn->order) { turn->order = 0; efs_client_opid_notify(); } /* the next sleeper looks */
        return slot;
    }
    if (stage) efs_client_append_stage_leave(stage);
    append_unlock(ino);
    *held = 0;
    if (slot == -2) return -2; /* the sequence space is used up */
    uint64_t now = stats_now_ms(), end = efs_client_rpc_deadline_ms();
    int renewable = 0;
    if (!end) { /* opid_begin's one second, over all rounds; in a wait scope B, from the latest turn */
        renewable = efs_wait_current() != NULL;
        if (!*until) *until = now + (renewable ? EFS_WAIT_B_MS : 1000);
        end = *until;
    }
    if (now >= end) return -2;
    if (efs_client_append_turn_wait(turn, (unsigned)(end - now)) && renewable)
        *until = 0;
    if (append_lock(ino, "append") != EFS_OK) return -2;
    *held = 1;
    return -1;
}

/* K15/W64 client rule: a reserve whose outcome stayed unknown is either
 * replayed with the same identity (the BUSY loop above) or, once this write
 * gives up, explicitly abandoned under the same live session before the
 * identity is released. The server retires the receipt, so the offset can
 * never be learned later, and a reservation that did apply resolves so that
 * the file's frontier advances.
 * K191: the abandon is retried until it is answered. The write sends it itself
 * for at most EFS_APPEND_ABANDON_MS and not past the end of its wait scope,
 * where an RPC sends nothing; then the owed table below holds the identity and
 * its worker sends it, EFS_APPEND_ABANDON_MS per send. */
#define EFS_APPEND_ABANDON_MS 10000u
/* K155: the holder query for the cause line is a diagnostic; its own bound, never the write's. */
#define EFS_APPEND_HOLDER_MS 1000u
/* K191: the files with an unresolved reservation of this mount: a write holds
 * its file from the first send until the reservation is answered, proven absent,
 * or given up, and a given-up one stays as an owed abandon until that is
 * answered. Meanwhile the mount sends no other reservation of the file, so none
 * lands behind an unresolved one; while an abandon is owed it also sends no
 * lease CLOSE. Each entry has its own unended identity, so the identity
 * window's size is enough. An owed one is never ACKed meanwhile: after
 * EFS_OPID_REPLY_CACHE - 1 later identities the mount admits no new operation
 * until the answer. A mount that stops first leaves them to its session revoke. */
#define EFS_APPEND_OWED_SAY_MS 30000u
struct append_owed {
    efs_ino_t ino;
    uint64_t len, since_ms, said_ms;
    struct efs_opid_req q;
    int slot, used, busy; /* busy: a thread is sending it */
    int held; /* its writer's reservation, not (yet) an abandon; busy stays set */
    int fresh; /* owed, and no send of it has gone unanswered yet */
};
static struct {
    pthread_mutex_t mu;
    struct efs_cv cv;    /* an abandon was answered */
    pthread_cond_t work; /* the worker: one is left to send, or stop */
    struct efs_cv retry; /* the worker's pause: a kick or stop ends it */
    uint64_t kicks;      /* atomic */
    pthread_t thread;
    int started, stop;
    struct append_owed e[EFS_OPID_REPLY_CACHE];
} g_owed = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = EFS_CV_INIT,
             .work = PTHREAD_COND_INITIALIZER, .retry = EFS_CV_INIT };

/* A new owed abandon, a waiter for its file, or a new group leader: a paused
 * worker sends at once. Any thread, any lock held: g_owed.mu is not taken. */
static void append_owed_kick(void)
{
    __atomic_add_fetch(&g_owed.kicks, 1, __ATOMIC_RELEASE);
    efs_cv_broadcast(&g_owed.retry);
}

/* A leader noted by the worker's own send is no kick: that send already went on
 * to it, and a note that flips on each send would leave no pause. */
static __thread int t_owed_worker;
static void append_owed_leader_moved(void)
{
    if (!t_owed_worker)
        append_owed_kick();
}

/* An entry of ino (0: of any file); held_too: a writer's hold counts. */
static int append_owed_locked(efs_ino_t ino, int held_too)
{
    for (unsigned i = 0; i < EFS_OPID_REPLY_CACHE; i++)
        if (g_owed.e[i].used && (!ino || g_owed.e[i].ino == ino) && (held_too || !g_owed.e[i].held))
            return 1;
    return 0;
}

int append_abandon_owed(efs_ino_t ino)
{
    pthread_mutex_lock(&g_owed.mu);
    int owed = append_owed_locked(ino, 0);
    pthread_mutex_unlock(&g_owed.mu);
    return owed;
}

/* Another write holds the file, or an abandon of it is owed. */
static int append_file_taken(efs_ino_t ino)
{
    pthread_mutex_lock(&g_owed.mu);
    int taken = append_owed_locked(ino, 1);
    pthread_mutex_unlock(&g_owed.mu);
    return taken;
}

static void append_owed_start_locked(void);

/* Wait until the file is free: a writer ends its hold, the worker gets owed
 * abandons answered. EFS_ERR_BUSY at the caller's deadline, or B after the wait
 * began in a wait scope. */
static int append_abandon_owed_wait(efs_ino_t ino)
{
    struct efs_wait w;
    int rc = EFS_OK;
    efs_wait_begin(&w);
    pthread_mutex_lock(&g_owed.mu);
    if (append_owed_locked(ino, 0)) {
        append_owed_start_locked();
        append_owed_kick();
    }
    while (rc == EFS_OK && append_owed_locked(ino, 1))
        rc = efs_wait_cond(&w, &g_owed.cv, &g_owed.mu, NULL, 0);
    pthread_mutex_unlock(&g_owed.mu);
    efs_wait_end(&w, NULL);
    return rc;
}

/* The caller is about to send the reservation of identity slot: the file is its
 * writer's from here, over its re-sends. The caller holds the stripe and found
 * the file free; only a stripe holder takes a hold, so it still is. The hold
 * ends with append_owed_settle(, 1), which ends the identity, or becomes an owed
 * abandon (append_owe). */
static struct append_owed *append_hold(efs_ino_t ino, uint64_t len,
                                       const struct efs_opid_req *q, int slot)
{
    struct append_owed *o = NULL;
    pthread_mutex_lock(&g_owed.mu);
    for (unsigned i = 0; i < EFS_OPID_REPLY_CACHE && !o; i++)
        if (!g_owed.e[i].used) o = &g_owed.e[i];
    /* no entry: more live identities than the window holds */
    if (!o || append_owed_locked(ino, 1)) abort();
    *o = (struct append_owed){ .ino = ino, .len = len, .q = *q, .slot = slot,
                               .used = 1, .busy = 1, .held = 1 };
    pthread_mutex_unlock(&g_owed.mu);
    return o;
}

/* The writer gives its reservation up: the hold is an owed abandon from here,
 * marked as being sent by the caller. */
static void append_owe(struct append_owed *o)
{
    pthread_mutex_lock(&g_owed.mu);
    o->held = 0;
    o->fresh = 1;
    o->since_ms = o->said_ms = stats_now_ms();
    pthread_mutex_unlock(&g_owed.mu);
}

/* The verdicts that end an abandon. Everything else is sent again: BUSY,
 * NOT_PRIMARY, UNREGISTERED (admitted and resent below), a cut connection, a
 * timeout. NOT_FOUND: the file's row is gone at the leader's read barrier, so
 * nothing can be published into it. */
static int append_abandon_answered(int rc)
{
    return rc == EFS_OK || rc == EFS_ERR_FENCED || rc == EFS_ERR_INVAL ||
           rc == EFS_ERR_PROTO || rc == EFS_ERR_NOT_FOUND ||
           efs_client_session_fenced();
}

static void *append_owed_main(void *unused);

/* g_owed.mu held. A failed start leaves the file owed with no sender; the next
 * unanswered send, a write that waits for the file and each
 * efs_open_retry_pass try again. */
static void append_owed_start_locked(void)
{
    __atomic_store_n(&efs_client_leader_moved, append_owed_leader_moved, __ATOMIC_RELEASE);
    if (!g_owed.started && !g_owed.stop)
        g_owed.started = pthread_create(&g_owed.thread, NULL, append_owed_main, NULL) == 0;
}

void append_abandon_pass(void)
{
    pthread_mutex_lock(&g_owed.mu);
    if (append_owed_locked(0, 0))
        append_owed_start_locked();
    pthread_mutex_unlock(&g_owed.mu);
}

/* The caller's send is over. Answered: the identity ends and the waiters look.
 * Else the worker sends it again. */
static void append_owed_settle(struct append_owed *o, int answered)
{
    pthread_mutex_lock(&g_owed.mu);
    o->busy = 0;
    if (answered) {
        /* Ended before the file stops being owed, so a waiter finds the
         * identity gone; under mu, so append_owe never sees a full table with
         * the identity already free for a newer one. */
        efs_client_append_end(o->slot);
        o->used = 0;
    } else {
        append_owed_start_locked();
        pthread_cond_signal(&g_owed.work);
        if (o->fresh) { o->fresh = 0; append_owed_kick(); }
    }
    pthread_mutex_unlock(&g_owed.mu);
    if (!answered) return;
    efs_cv_broadcast(&g_owed.cv);
}

/* One send of each owed abandon that no thread is sending. Returns how many
 * were left unanswered before their send's bound: the ones to pace. */
static int append_owed_send(void)
{
    int early = 0;
    for (unsigned i = 0; i < EFS_OPID_REPLY_CACHE; i++) {
        struct append_owed *o = &g_owed.e[i];
        pthread_mutex_lock(&g_owed.mu);
        int take = o->used && !o->busy && !g_owed.stop;
        if (take) o->busy = 1; /* its fields are this thread's until settled */
        pthread_mutex_unlock(&g_owed.mu);
        if (!take) continue;
        int retired = 0;
        uint64_t until = stats_now_ms() + EFS_APPEND_ABANDON_MS;
        efs_client_rpc_set_deadline_ms(until);
        int rc = efs_client_session_fenced() ? EFS_ERR_FENCED :
            efs_client_rpc_append_abandon(g_client.export_id, o->ino, o->len, &o->q,
                                          &retired);
        efs_client_rpc_set_deadline_ms(0);
        int answered = append_abandon_answered(rc);
        uint64_t now = stats_now_ms();
        if (answered || now - o->said_ms >= EFS_APPEND_OWED_SAY_MS) {
            o->said_ms = now;
            fprintf(stderr, "%s ino=%llu seq=%llu len=%llu rc=%d retired=%d owed_ms=%llu\n",
                    answered ? "append-abandon-answered" : "append-abandon-owed",
                    (unsigned long long)o->ino, (unsigned long long)o->q.id.seq,
                    (unsigned long long)o->len, rc, retired,
                    (unsigned long long)(now - o->since_ms));
            fflush(stderr);
        }
        append_owed_settle(o, answered);
        early += !answered && now < until;
    }
    return early;
}

static int append_owed_idle_locked(void)
{
    for (unsigned i = 0; i < EFS_OPID_REPLY_CACHE; i++)
        if (g_owed.e[i].used && !g_owed.e[i].busy)
            return 1;
    return 0;
}

/* Until the ladder's time, a kick since `seen`, or stop. */
static void append_owed_pause(unsigned attempt, uint64_t seen)
{
    uint64_t until = efs_wait_now_ms() + EFS_BUSY_PACE_MS(attempt);
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&g_owed.mu);
    while (!g_owed.stop && efs_wait_now_ms() < until &&
           __atomic_load_n(&g_owed.kicks, __ATOMIC_ACQUIRE) == seen &&
           efs_wait_cond(&w, &g_owed.retry, &g_owed.mu, NULL, until) == EFS_OK)
        ;
    pthread_mutex_unlock(&g_owed.mu);
    efs_wait_end(&w, NULL);
}

/* An answer without a verdict (a server's BUSY) may be followed by no event at
 * all, so after one the worker paces its next round, on the client's BUSY
 * ladder; a kick or destroy ends the pause. A send that ran to its bound has
 * already waited: the next round follows at once. */
static void *append_owed_main(void *unused)
{
    (void)unused;
    pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, NULL);
    t_owed_worker = 1;
    unsigned attempt = 0;
    for (;;) {
        pthread_mutex_lock(&g_owed.mu);
        while (!g_owed.stop && !append_owed_idle_locked())
            pthread_cond_wait(&g_owed.work, &g_owed.mu);
        int stop = g_owed.stop;
        pthread_mutex_unlock(&g_owed.mu);
        if (stop) return NULL;
        /* before the round: a kick during it ends the pause that follows */
        uint64_t seen = __atomic_load_n(&g_owed.kicks, __ATOMIC_ACQUIRE);
        if (!append_owed_send()) attempt = 0;
        else append_owed_pause(attempt++, seen);
    }
}

/* Destroy: the worker ends. What is still owed is never ACKed; the session
 * revoke that follows ends the reservations. */
void append_abandon_stop(void)
{
    pthread_mutex_lock(&g_owed.mu);
    g_owed.stop = 1;
    int started = g_owed.started;
    g_owed.started = 0;
    pthread_cond_broadcast(&g_owed.work);
    pthread_mutex_unlock(&g_owed.mu);
    efs_cv_broadcast(&g_owed.retry);
    if (started)
        pthread_join(g_owed.thread, NULL);
}

static int append_holder_query(efs_ino_t ino, struct efs_msg_append_holders_reply *out)
{
    uint64_t saved = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(stats_now_ms() + EFS_APPEND_HOLDER_MS);
    int rc = efs_client_rpc_append_holders(g_client.export_id, ino, out);
    efs_client_rpc_set_deadline_ms(saved);
    return rc;
}
static int append_abandon_identity(efs_ino_t ino, uint64_t len,
                                   const struct efs_opid_req *q, int bounded)
{
    uint64_t saved = efs_client_rpc_deadline_ms();
    uint64_t until = stats_now_ms() + EFS_APPEND_ABANDON_MS;
    /* K137 fence for a released identity stays inside the caller's budget. */
    if (bounded && saved && saved < until) until = saved;
    efs_client_rpc_set_deadline_ms(until);
    unsigned delay_us = 2000;
    int rc = EFS_ERR_BUSY, retired = 0;
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    /* Past the end of the call's wait scope an RPC here sends nothing: stop, and
     * an abandon still owed is the worker's, which has no scope. */
    while (stats_now_ms() < until && !efs_wait_over(&w)) {
        rc = bounded ? efs_client_rpc_append_fence(g_client.export_id, ino, len, q,
                                                   &retired)
                     : efs_client_rpc_append_abandon(g_client.export_id, ino, len, q,
                                                     &retired);
        if (append_abandon_answered(rc))
            break;
        usleep(delay_us);
        if (delay_us < 100000u) delay_us *= 2;
    }
    efs_client_rpc_set_deadline_ms(saved);
    /* Quiet for a clean fence; a failure or an applied copy is worth a line. */
    if (rc != EFS_OK || retired == 1) {
        fprintf(stderr, "append-abandon ino=%llu seq=%llu len=%llu rc=%d retired=%d\n",
                (unsigned long long)ino, (unsigned long long)q->id.seq,
                (unsigned long long)len, rc, retired);
        fflush(stderr);
    }
    if (!bounded) return append_abandon_answered(rc);
    /* The fence (bounded) answers 2 when a copy had applied and was kept. */
    return rc != EFS_OK ? 0 : retired == 2 ? 2 : 1;
}

/* K171: before a wait of unknown length a sent identity is freed, if the fence
 * proves that no copy of it applied: held, it closes admission to the whole
 * mount once EFS_OPID_REPLY_CACHE - 1 later ones were issued. An applied copy
 * (kept, to be replayed) or an undelivered fence keeps it. The caller holds no
 * stripe.
 * shortcut: the stripe retake and the queue for the publication slot still
 * hold it; a fence there would cost a Raft entry on every BUSY replay. */
/* K236 (D53): a shared-mode O_APPEND write() commits inside the call. Its reservation's hold and identity are kept
 * from the grant to the call's end, so that a call that returns -1 can give the reservation back: the member takes
 * back an applied tail reservation (the size does not grow, K191) and nothing of the call is stored later. Until
 * then the file is this writer's, as during the reserve. */
static __thread int t_shared_keep;
static __thread struct append_owed *t_shared_kept;
static __thread uint64_t t_shared_off;

void append_shared_begin(void)
{
    t_shared_keep = 1;
    t_shared_kept = NULL;
}

/* stored: the call's bytes were committed. Returns 1 when a granted reservation was given up instead: the caller
 * discards the bytes it staged at [*off, *off + *len). An abandon that is not answered here is the worker's. */
int append_shared_end(int stored, uint64_t *off, uint64_t *len)
{
    struct append_owed *o = t_shared_kept;
    t_shared_keep = 0;
    t_shared_kept = NULL;
    if (!o)
        return 0;
    if (stored) {
        append_owed_settle(o, 1);
        return 0;
    }
    efs_ino_t ino = o->ino;
    struct efs_opid_req q = o->q;
    *off = t_shared_off;
    *len = o->len;
    append_owe(o);
    append_owed_settle(o, append_abandon_identity(ino, *len, &q, 0));
    return 1;
}

static void append_release_sent(efs_ino_t ino, const struct append_sent *id)
{
    if (*id->slot < 0 || append_abandon_identity(ino, id->len, id->q, 1) != 1)
        return;
    append_owed_settle(*id->file, 1); /* no copy applied: identity and file are free */
    *id->file = NULL;
    *id->slot = -1;
    *id->sent = 0;
}

/* Cross-client append: reserve the region at the metadata owner so two
 * clients never write at the same end offset. A second client's uuid is
 * BUSY while the first still has OPEN reservations (in-place fragments
 * cannot merge two GET+PUTs). Their close REPORT resolves nopen. On
 * success, drop cached copies of the tail so a later flush merges the
 * published peer. Does not fall back to an unreserved local end. */
/* Caller holds the append stripe. Success retains it; every failure
 * releases it, including expiry while another writer owns the stripe. */
int append_reserve_offset(efs_ino_t ino, uint64_t len, off_t *off_out,
                          struct efs_append_stage *stage)
{
    uint64_t ns = 0, start = 0, epoch = 0, id_until = 0;
    struct efs_opid_req q = {0};
    struct efs_append_turn turn = {0}; /* order set: it has slept for an identity and not taken one */
    int slot = -1; /* held only from a send on: sent, then kept for replay */
    struct append_owed *file = NULL; /* K191: the hold on the file, while slot is kept */
    int rc = EFS_ERR_BUSY, held = 1, sent = 0, foreign = 0, must_probe = 0;
    const struct append_sent id = { &q, len, &slot, &sent, &file };

    /* Foreign uuid is BUSY until their close REPORT. 2 ms × 15000 was
     * 500 reserve RPCs/s that stalled the live appender (B's 45 s SSH
     * timeout while A was still writing). Back off between refusals.
     * K171: in a wait scope (every write()) no count of rounds: the loop ends B
     * after the write() last moved (its flush or a publication it waited for, an
     * identity turn, an owed abandon settled; a refusal is none), or at the
     * caller's end, and nothing of it is sent or waited for past that end.
     * Without a scope: 400 attempts, about 26 s, then EIO.
     * shortcut: an identity or owed-abandon wait counts as moving even when it ends
     * without a turn; their own ends bound them, so at worst about 2 B. */
    struct efs_wait moving __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&moving);
    const uint64_t own_end = efs_client_rpc_deadline_ms();
    {
        int delay_us = 2000;
        for (int attempt = 0; attempt < 400 || efs_wait_current(); attempt++) {
            uint64_t end = efs_wait_until(&moving, efs_wait_record()); /* 0: none */
            if(efs_client_rpc_past_deadline()||efs_wait_cancelled()||(end&&stats_now_ms()>=end)){rc=EFS_ERR_BUSY;break;}
            rc=append_publication_wait(ino,&held,&id);
            if(rc!=EFS_OK)break;
            if (must_probe) {
                /* K137: the previous identity was fenced and freed. Probe
                 * under a fresh one: a probe proposes nothing, so waiting
                 * costs no Raft entry, and the identity is held for this one
                 * request only. */
                slot = append_identity_take(ino, &q, NULL, &id_until, &turn, &held);
                if (slot == -1) { efs_wait_moved(&moving, stats_now_ms()); attempt--; continue; } /* K171: slept for an identity, no round */
                if (slot < 0) { rc = EFS_ERR_BUSY; break; }
                efs_client_rpc_set_deadline_ms(end);
                int pr = efs_client_rpc_append_probe(g_client.export_id, ino, len, &q);
                efs_client_rpc_set_deadline_ms(own_end);
                efs_client_append_end(slot); slot = -1;
                if (pr == EFS_ERR_FOREIGN_OPEN) {
                    foreign = 1;
                    int wr = append_retry_wait(ino, (unsigned)delay_us, &held);
                    if (wr != EFS_OK) { rc = wr; break; }
                    if (delay_us < 50000) delay_us *= 2;
                    continue;
                }
                /* Anything else goes to the real reserve: the probe skips the
                 * durable cleanup a reserve performs (a BUSY from it must
                 * not be waited out, only a reserve can finish it), and any
                 * error is the reserve's to report. */
                must_probe = 0;
                foreign = 0;
            }
            if (stage) {
                /* K272: a queued write-back job has not grown the size yet; the flush below runs it. */
                rc = efs_wb_pending(ino) ? EFS_ERR_AGAIN : efs_client_append_stage_enter(stage);
                if (rc == EFS_ERR_AGAIN) {
                    /* No live unit or acceptor belongs to this request yet.
                     * Wait for the writes now in the file's units, then publish
                     * before retrying admission. */
                    append_unlock(ino); held = 0;
                    append_release_sent(ino, &id);
                    rc = efs_client_unit_wait_writers(ino);
                    /* K170: the flush may wait for cache room until the deadline. */
                    if (rc == EFS_OK) rc = efs_append_flush_report("reserve", ino);
                    if (rc != EFS_OK) break;
                    rc = append_lock(ino, "append");
                    if (rc != EFS_OK) break;
                    held = 1;
                    continue;
                }
                /* K171: BUSY ends the write: the wait for the file's
                 * publication slot already ran to its end. */
                if (rc != EFS_OK) break;
            }
            /* K191: no reservation goes out that this call cannot wait for:
             * cut short it is abandoned; the member takes back an applied tail
             * reservation (row deleted, size not grown), and a hole is left only when a
             * higher reservation is open or something is published past it. A re-send too: a BUSY does not say whether an earlier
             * copy applied, and the abandon claims one that did not. */
            end = efs_wait_until(&moving, efs_wait_record()); /* the waits above may have moved it */
            uint64_t at = stats_now_ms(), left = end > at ? end - at : 0;
            if (end && left < EFS_RPC_ANSWER_MS) {
                fprintf(stderr, "append-late ino=%llu len=%llu left_ms=%llu sent=%d: no reservation sent, too little time left to wait for its answer\n",
                        (unsigned long long)ino, (unsigned long long)len, (unsigned long long)left, sent);
                fflush(stderr);
                if (stage) efs_client_append_stage_leave(stage);
                rc = EFS_ERR_BUSY;
                break;
            }
            /* K191: one unresolved reservation of a file at a time in this
             * mount. A write that finds the file taken has nothing sent: it
             * takes no identity and waits. */
            if (!file && append_file_taken(ino)) {
                if (stage) efs_client_append_stage_leave(stage);
                append_unlock(ino); held = 0;
                rc = append_abandon_owed_wait(ino);
                if (rc == EFS_OK) { efs_wait_moved(&moving, stats_now_ms()); rc = append_lock(ino, "append"); }
                if (rc != EFS_OK) break;
                held = 1;
                attempt--;
                continue;
            }
            if (slot < 0) { /* else: the sent identity, replayed */
                slot = append_identity_take(ino, &q, stage, &id_until, &turn, &held);
                if (slot == -1) { efs_wait_moved(&moving, stats_now_ms()); attempt--; continue; } /* K171: slept for an identity, no round */
                if (slot < 0) { rc = EFS_ERR_BUSY; break; }
            }
            if (!file) file = append_hold(ino, len, &q, slot);
            foreign = 0; /* K129: only the last refusal counts: an ordinary BUSY after a FOREIGN_OPEN means the owner published */
            sent = 1;
            efs_client_rpc_set_deadline_ms(end); /* an RPC ends where the loop does */
            rc = efs_client_rpc_append_reserve(g_client.export_id, ino, len, &q,
                                               &ns, &start, &epoch);
            efs_client_rpc_set_deadline_ms(own_end);
            if (rc == EFS_OK && ns >= len)
                break;
            if (stage) efs_client_append_stage_leave(stage);
            if (rc == EFS_ERR_FOREIGN_OPEN) {
                foreign = 1;
                /* K137: another mount's OPEN reservation. Nothing was
                 * allocated under q. Fence it once (the abandon retires a
                 * late copy), free the slot and wait by probing. If the
                 * fence is not delivered the identity is kept and this is
                 * an ordinary BUSY (a later STALE, the fence having applied
                 * with its reply lost, ends the write with EIO). A fence that
                 * finds a copy already applied keeps it (2): the identity is
                 * replayed like a BUSY and learns that offset, no hole. */
                if (held) { append_unlock(ino); held = 0; }
                efs_client_rpc_set_deadline_ms(efs_wait_until(&moving, efs_wait_record()));
                int fenced = append_abandon_identity(ino, len, &q, 1);
                efs_client_rpc_set_deadline_ms(own_end);
                if (append_lock(ino, "append") != EFS_OK) { rc = EFS_ERR_BUSY; break; }
                held = 1;
                if (fenced == 1) {
                    append_owed_settle(file, 1); file = NULL;
                    slot = -1; sent = 0;
                    must_probe = 1;
                    int wr = append_retry_wait(ino, (unsigned)delay_us, &held);
                    if (wr != EFS_OK) { rc = wr; break; }
                    if (delay_us < 50000) delay_us *= 2;
                    continue;
                }
                rc = EFS_ERR_BUSY;
            }
            if (rc != EFS_ERR_BUSY) {
                fprintf(stderr,
                        "append_rsv ino=%llu len=%llu rc=%d ns=%llu start=%llu\n",
                        (unsigned long long)ino, (unsigned long long)len, rc,
                        (unsigned long long)ns, (unsigned long long)start);
                fflush(stderr);
                break;
            }
            int wait_rc=append_retry_wait(ino,(unsigned)delay_us,&held);
            if(wait_rc!=EFS_OK){rc=wait_rc;break;}
            if (delay_us < 50000)
                delay_us *= 2;
        }
    }
    uint64_t off = 0;
    int too_big = 0; /* granted, and past the largest offset a chunk index holds */
    if (rc == EFS_OK && ns >= len) {
        off = (start <= UINT64_MAX - len && start + len == ns) ? start : (ns - len);
        uint32_t reserve_cs = g_client.export.chunk_size ? g_client.export.chunk_size : EFS_CHUNK_SIZE;
        too_big = efs_write_extent_valid(off, len, reserve_cs) != EFS_OK;
        if (too_big && stage) efs_client_append_stage_leave(stage);
    }
    if ((rc != EFS_OK || ns < len || too_big) && sent && rc != EFS_ERR_FENCED &&
        !efs_client_session_fenced()) {
        /* K191: owed from here; under the stripe when the loop still holds it.
         * Never wait for the abandon while owning it. */
        struct append_owed *o = file;
        append_owe(o);
        file = NULL; slot = -1;
        if (held) { append_unlock(ino); held = 0; }
        /* K171: past the loop's end nothing is sent here; the worker owes it. */
        struct efs_wait_scope cut;
        efs_wait_scope_enter(&cut, efs_wait_until(&moving, efs_wait_record()));
        int answered = append_abandon_identity(ino, len, &q, 0);
        efs_wait_scope_leave(&cut);
        append_owed_settle(o, answered);
    }
    if (file && t_shared_keep && rc == EFS_OK && ns >= len && !too_big) { /* K236: the shared write ends the hold */
        t_shared_kept = file;
        t_shared_off = off;
        file = NULL; slot = -1;
    }
    /* K171: before the holder query. Granted, or a fenced session: nothing to abandon. */
    if (file) { append_owed_settle(file, 1); file = NULL; slot = -1; }
    if (slot >= 0) { efs_client_append_end(slot); slot = -1; }
    if (foreign && (rc != EFS_OK || ns < len) && !efs_client_session_fenced()) {
        /* K129: the owner of the OPEN rows is another session; only its fence releases them. */
        /* K155: not under the stripe lock, and asked now (the holder at query time, which
         * can differ from the one that refused) inside its own short bound, since the
         * write deadline has passed. */
        if (held) { append_unlock(ino); held = 0; }
        struct efs_msg_append_holders_reply holder;
        char hex[33] = "unknown";
        unsigned epoch = 0, shard = 0, others = 0, more = 0;
        const char *tail = "the last refusal was another session's OPEN rows, the holder query failed; fence it only if it is dead";
        if (append_holder_query(ino, &holder) == EFS_OK) {
            const struct efs_append_holder *h0 = NULL;
            for (uint32_t i = 0; i < holder.n; i++) {
                if (!memcmp(holder.h[i].uuid, q.id.client_uuid, EFS_OPID_UUID_LEN)) continue; /* the caller itself */
                if (!h0) h0 = &holder.h[i];
                others++;
            }
            more = holder.more;
            if (h0) {
                for (int i = 0; i < 16; i++) snprintf(hex + 2 * i, 3, "%02x", h0->uuid[i]);
                epoch = h0->epoch; shard = holder.shard;
                tail = "another session holds OPEN appends; fence it if it is dead";
            } else {
                snprintf(hex, sizeof(hex), "none");
                tail = "no other session holds OPEN rows now (it published or was fenced); the write may be retried";
            }
        }
        fprintf(stderr, "append-foreign-open ino=%llu len=%llu rc=%d holder=%s epoch=%u shard=%u holders=%u more=%u: "
                "%s (docs/how-it-works/failure-routes.md)\n",
                (unsigned long long)ino, (unsigned long long)len, rc, hex, epoch, shard, others, more, tail);
        fflush(stderr);
    }
    if (turn.order) efs_client_opid_notify(); /* gave up: the next sleeper looks */
    if (slot == -2) {
        fprintf(stderr, "append-no-identity ino=%llu len=%llu: gave up before a send (no identity free by the deadline, the sequence used up, or the stripe not retaken after the wait); nothing sent\n",
                (unsigned long long)ino, (unsigned long long)len);
        fflush(stderr);
    }
    /* Never fall back to an unreserved local end: under 9-way that
     * overlapped another process's reservation and dropped ~40 lines.
     * Do not clamp to local_end either — that overwrites a peer's
     * reserved range with this client's bytes. */
    if (rc != EFS_OK || ns < len) {
        if(held)append_unlock(ino);
        if (!sent && rc == EFS_ERR_QUOTA)
            return -ENOSPC; /* K176: the store refused the flush and no reservation exists */
        if (!sent && !foreign &&
            (rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN || rc == EFS_OK))
            return -EAGAIN; /* Local admission refused; no reservation exists. */
        return -EIO;
    }
    /* The size below is ahead of the PUT. Pin until the caller has the
     * bytes in dcache or the ino is marked dirty. An early dirty mark
     * would release the server's append barrier before the PUT. */
    if (efs_dcache_trace_on())
        fprintf(stderr, "append-reserve ino=%llu seq=%llu start=%llu end=%llu len=%llu\n",
                (unsigned long long)ino, (unsigned long long)q.id.seq,
                (unsigned long long)start, (unsigned long long)ns,
                (unsigned long long)len);
    /* K143: the file is ours from here (the reservation was held, even if the extent is refused below). */
    efs_open_append_burst_begin(ino, stats_now_ms());
    if (too_big) {
        if (held) append_unlock(ino);
        return -EFBIG;
    }
    efs_client_append_reserved((efs_ino_t)ino, epoch); /* K188: a REPORT may have to claim this append's end */
    efs_client_stage_pin(ino);
    if (len > 0) {
        uint32_t cs = g_client.export.chunk_size ? g_client.export.chunk_size
                                                 : EFS_CHUNK_SIZE;
        for (uint64_t ci = off / cs; ci <= (off + len - 1) / cs; ci++)
            efs_rdcache_invalidate(ino, (uint32_t)ci);
    }
    /* Reflect the reservation locally so same-client readers and the next
     * append see the advanced end before our data flushes. The ino is NOT
     * marked dirty here: the append barrier must release only after the data
     * is PUT, and an early report (periodic reporter) carrying the reflected
     * size would release it prematurely. dcache_put_now marks the ino dirty
     * once the flush lands. */
    if (!stage) {
        efs_client_lock_dir(ino);
        pthread_mutex_lock(&g_client.idx_mu);
        struct efs_inode cur;
        /* The server's reserved EOF can move backwards after peer truncate.
         * Keeping the older cached high-water would re-extend it in REPORT. */
        if (efs_export_get_inode(&g_client.export, ino, &cur) == 0)
            efs_export_set_size(&g_client.export, ino, ns);
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino);
    }
    if (off_out)
        *off_out = (off_t)off;
    return 0;
}

/* Bound unpublished append ownership even for an fd kept open indefinitely:
 * every 32nd write, or the first after a second of unpublished ownership,
 * publishes before it is accepted (efs_open_append_burst_note, open.h).
 * Never publish a reflected reservation before its bytes: this runs before
 * accepting the NEXT write, through the same queued-write/stripe/PUT/REPORT
 * barrier as fsync. */
int append_publish_burst(efs_ino_t ino)
{
    struct efs_watch pub = {0};
    if (!efs_open_append_burst_note(ino, stats_now_ms(), &pub))
        return EFS_OK;
    int rc = efs_append_flush_report("burst", ino);
    efs_open_append_burst_published(ino, rc, stats_now_ms(), &pub);
    return rc;
}

/* K129: publish what an idle O_APPEND owner left unpublished, from the lease
 * retry worker (open.c), so a client that stopped writing cannot hold
 * another client's reservations OPEN. A row is idle when its last accepted
 * write is one bound (1 s) old (efs_open_append_idle_take); the stripe is
 * taken with trylock BEFORE the row is marked publishing, so a write that
 * holds it is neither slowed nor sent into its publication poll. The flush
 * is the background pressure flush: it publishes the PUTs that landed, takes
 * no efs_wb_sync_ino, and never consumes a foreground write-back error; what
 * it could not publish keeps the row armed. Each row is taken once per pass;
 * the pass runs for at most one second (about 10 ms per row: ~95 rows/s). */
void append_publish_idle(void)
{
    static uint64_t pass;
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t now = stats_now_ms();
    efs_ino_t ino;

    pass++;
    efs_client_rpc_set_deadline_ms(now + 1000);
    while (!efs_client_rpc_past_deadline() &&
           efs_open_append_idle_take(now, pass, &ino)) {
        /* The lock's waiters follow its holder's scope (K171). */
        struct efs_wait_scope scope;
        efs_wait_scope_enter(&scope, now + 1000);
        if (append_lock_try(ino, "idle", 0) != EFS_OK) {
            efs_wait_scope_leave(&scope);
            continue;
        }
        struct efs_watch pub = {0};
        if (!efs_open_append_idle_begin(ino, now, &pub)) {
            append_unlock(ino);
            efs_wait_scope_leave(&scope);
            continue;
        }
        int rc = EFS_OK;
        if (efs_ino_has_unpublished(ino))
            rc = pressure_flush_locked(ino);
        /* Only queued write-back jobs count as left: a pressure flush keeps PUT-window
         * slots pinned until fsync/close, so efs_ino_has_unpublished stays true after a
         * successful publication and would re-arm the row every bound for ever. */
        int left = rc == EFS_OK && efs_wb_pending(ino);
        append_unlock(ino);
        if (rc != EFS_OK)
            fprintf(stderr, "append-idle-publish ino=%llu rc=%d retained\n",
                    (unsigned long long)ino, rc);
        else /* one line per idle publication: tests assert it never fires on a written file */
            fprintf(stderr, "append-idle-publish ino=%llu published left=%d\n",
                    (unsigned long long)ino, left);
        efs_open_append_idle_done(ino, rc, left, stats_now_ms(), &pub);
        efs_wait_scope_leave(&scope);
    }
    efs_client_rpc_set_deadline_ms(previous);
}
