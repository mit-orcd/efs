/* efs-fuse: write-back pool and bounce buffers. */
#include "efs/condclock.h"
#include "fuse_internal.h"
#include "writeback.h"
#include "support.h"
#include "getattr.h"
#include "open.h"
#include "../progress.h"

#include <assert.h>

/* Pool state: private to this file (contract in writeback.h). */
#define EFS_WB_DEPTH        256

#define EFS_WB_WORKERS_MAX  16

#define EFS_WB_RESERVED     4

struct efs_wb_job {
    efs_ino_t ino;
    uint64_t offset;
    size_t size;
    char *buf;
    /* If set, this is the allocation that contains buf (stolen FUSE
     * receive buffer). Free this instead of buf when the job completes. */
    char *free_base;
    struct buf_credit *credit; /* K474: the submitter's reservation, held while it waits */
    /* Non-zero: buf/free_base came from the bounce pool (see bounce_release). */
    size_t buf_cap;
    uint64_t queued_ms;
    uint64_t deadline;
    /* Caller waits for PUT quorum. Worker writes rc and signals done_cv
     * while holding g_wb.mu. */
    int *done;
    int *done_rc;
    pthread_cond_t *done_cv;
    struct efs_progress *rec; /* the submitter's, NULL without a scope */
    uint64_t absolute_ms;     /* the end of the submitter's scope; 0 none */
    uint64_t seq;             /* order of entry into the pool */
};

/* g_wb.mu covers every field, ready and shutdown included; not_empty, idle and
 * left are its condition variables, room its line. workers[] and nworkers are
 * written only by wb_start_locked with shutdown clear, so wb_join_locked
 * may read them with the mutex dropped. */
struct efs_wb_state {
    pthread_mutex_t mu;
    pthread_cond_t not_empty;
    struct efs_line room; /* enqueuers waiting for a slot, in order */
    pthread_cond_t idle;
    struct efs_wb_job q[EFS_WB_DEPTH];
    int head, tail, count, inflight;
    uint64_t queued_bytes, inflight_bytes, admission_waits, admission_timeouts;
    int err;
    efs_ino_t err_ino; /* inode that set err; 0 = none / global */
    int ready;
    int shutdown;
    pthread_t workers[EFS_WB_WORKERS_MAX];
    efs_ino_t busy_ino[EFS_WB_WORKERS_MAX];
    uint64_t busy_off[EFS_WB_WORKERS_MAX];
    size_t busy_len[EFS_WB_WORKERS_MAX];
    int nworkers;
    struct efs_watch work[EFS_WB_WORKERS_MAX]; /* of the jobs' records */
    /* A job left the pool, or one that is in it advanced: efs_wb_sync_ino.
     * The record of every job in the ring or with a worker is watched. */
    struct efs_cv left;
    struct efs_watch queued[EFS_WB_DEPTH], running[EFS_WB_WORKERS_MAX];
    uint64_t seq, busy_seq[EFS_WB_WORKERS_MAX];
};

/* Per-ino write serialization. WB workers run jobs concurrently, but two jobs
 * touching the same inode (overlapping partial chunks) must not RMW the same
 * chunk concurrently or they lose updates. Striped locks keep parallelism
 * across inodes while serializing within one. A queued worker follows the
 * progress of the holding job's record (efs_qlock, progress.h). */
#define EFS_WB_INO_STRIPES 64
static struct efs_qlock g_wb_ino_mu[EFS_WB_INO_STRIPES];
static pthread_once_t g_wb_ino_once = PTHREAD_ONCE_INIT;
static void wb_ino_init(void)
{
    for (int i = 0; i < EFS_WB_INO_STRIPES; i++)
        if (efs_qlock_init(&g_wb_ino_mu[i]) != EFS_OK)
            abort();
}
static struct efs_qlock *efs_wb_ino_lock(efs_ino_t ino)
{
    pthread_once(&g_wb_ino_once, wb_ino_init);
    return &g_wb_ino_mu[efs_ino_lock_slot(ino, EFS_WB_INO_STRIPES)];
}

static struct efs_wb_state g_wb = {
    .mu = PTHREAD_MUTEX_INITIALIZER,
    .not_empty = PTHREAD_COND_INITIALIZER,
    .room = EFS_LINE_INIT(g_wb.work, EFS_WB_WORKERS_MAX),
    .left = EFS_CV_INIT,
};

/* K408: initialize before the first signal as well as the first wait. */
__attribute__((constructor)) static void wb_idle_clock(void)
{
    if (efs_cond_init(&g_wb.idle))
        abort();
}

/* glibc mmaps allocations >= 128 KiB. Every 128k/1M write_buf was then
 * mmap + 256 page-faults + munmap, so a single psync stream's FUSE ACK
 * took about as long as the PUT and the WB queue never piled up. */
#define EFS_BOUNCE_POOL   256
#define EFS_BOUNCE_SMALL  (128u << 10)
#define EFS_BOUNCE_LARGE  (1u << 20)

static struct {
    pthread_mutex_t mu;
    char *p[EFS_BOUNCE_POOL];
    size_t cap[EFS_BOUNCE_POOL];
    int n;
} g_bounce = { .mu = PTHREAD_MUTEX_INITIALIZER };

static char *bounce_fresh(size_t cap)
{
    char *p = malloc(cap);
    if (!p)
        return NULL;
    /* Fault the pages once so the first write_buf memcpy is not the tax. */
    for (size_t o = 0; o < cap; o += 4096)
        p[o] = 0;
    if (cap)
        p[cap - 1] = 0;
    return p;
}

char *bounce_alloc(size_t size, size_t *cap_out)
{
    if (size < EFS_BOUNCE_SMALL) {
        char *p = malloc(size);
        if (cap_out)
            *cap_out = 0;
        return p;
    }
    size_t want = (size <= EFS_BOUNCE_LARGE) ? EFS_BOUNCE_LARGE : size;
    if (size <= EFS_BOUNCE_SMALL)
        want = EFS_BOUNCE_SMALL;
    pthread_mutex_lock(&g_bounce.mu);
    for (int i = g_bounce.n - 1; i >= 0; i--) {
        if (g_bounce.cap[i] >= size) {
            char *p = g_bounce.p[i];
            size_t cap = g_bounce.cap[i];
            g_bounce.n--;
            g_bounce.p[i] = g_bounce.p[g_bounce.n];
            g_bounce.cap[i] = g_bounce.cap[g_bounce.n];
            pthread_mutex_unlock(&g_bounce.mu);
            if (cap_out)
                *cap_out = cap;
            return p;
        }
    }
    pthread_mutex_unlock(&g_bounce.mu);
    char *p = bounce_fresh(want);
    if (cap_out)
        *cap_out = p ? want : 0;
    return p;
}

void bounce_release(char *p, size_t cap)
{
    if (!p)
        return;
    if (!cap) {
        free(p);
        return;
    }
    pthread_mutex_lock(&g_bounce.mu);
    if (g_bounce.n < EFS_BOUNCE_POOL) {
        g_bounce.p[g_bounce.n] = p;
        g_bounce.cap[g_bounce.n] = cap;
        g_bounce.n++;
        pthread_mutex_unlock(&g_bounce.mu);
        return;
    }
    pthread_mutex_unlock(&g_bounce.mu);
    free(p);
}

static void wb_job_release_buf(char *copy, char *free_base, size_t buf_cap)
{
    char *p = free_base ? free_base : copy;
    bounce_release(p, buf_cap);
}

void efs_fuse_log_err(const char *where, int efs_rc, efs_ino_t ino,
                             uint64_t offset, size_t size, const char *path)
{
    if (path && path[0]) {
        fprintf(stderr,
                "efs-fuse %s: %s (efs_rc=%d) path=%s ino=%llu off=%llu len=%zu\n",
                where, efs_strerror(efs_rc), efs_rc, path,
                (unsigned long long)ino, (unsigned long long)offset, size);
    } else {
        fprintf(stderr,
                "efs-fuse %s: %s (efs_rc=%d) ino=%llu off=%llu len=%zu\n",
                where, efs_strerror(efs_rc), efs_rc,
                (unsigned long long)ino, (unsigned long long)offset, size);
    }
    fflush(stderr);
}

static int wb_ranges_overlap(uint64_t a0, size_t al, uint64_t b0, size_t bl)
{
    if (!al || !bl)
        return 0;
    return a0 < b0 + (uint64_t)bl && b0 < a0 + (uint64_t)al;
}

/* Expand a partial write to whole chunks so two 4k RMWs of the same
 * 128 KiB chunk cannot GET/PUT in parallel (lost update → later EIO). */
static void wb_claim_span(uint64_t off, size_t len, uint32_t cs,
                          uint64_t *out_off, size_t *out_len)
{
    if (!cs || !len ||
        (len >= cs && (off % cs) == 0 && (len % cs) == 0)) {
        *out_off = off;
        *out_len = len;
        return;
    }
    uint64_t a = (off / cs) * cs;
    uint64_t b = (off + (uint64_t)len + cs - 1) / cs * cs;
    *out_off = a;
    *out_len = (size_t)(b - a);
}

/* Caller holds g_wb.mu. True if another worker already claimed an
 * overlapping range of this inode (aligned PUT vs RMW GET race). */
static int wb_overlap_inflight(int self, efs_ino_t ino, uint64_t off, size_t len,
                               struct efs_progress *set)
{
    int ahead = 0; /* their records go into set */
    for (int i = 0; i < g_wb.nworkers; i++) {
        if (i == self || g_wb.busy_ino[i] != ino || !g_wb.busy_len[i])
            continue;
        if (!wb_ranges_overlap(off, len, g_wb.busy_off[i], g_wb.busy_len[i]))
            continue;
        ahead = 1;
        if (g_wb.running[i].rec)
            efs_progress_merge(set, g_wb.running[i].rec, &g_wb.left);
    }
    return ahead;
}

/* Deadline-aware waits preserve accepted-job ownership until completion. */
static int wb_wait_idle_budget(void)
{
    uint64_t deadline = efs_client_rpc_deadline_ms();
    if (!deadline) {
        return pthread_cond_wait(&g_wb.idle, &g_wb.mu) == 0
               ? EFS_OK : EFS_ERR_IO;
    }
    uint64_t now = stats_now_ms();
    if (now >= deadline)
        return EFS_ERR_BUSY;
    uint64_t wait = deadline - now;
    if (wait > 50) wait = 50;
    struct timespec until;
#ifdef __APPLE__
    clock_gettime(CLOCK_REALTIME, &until); /* matches efs_cond_init on macOS */
#else
    clock_gettime(CLOCK_MONOTONIC, &until);
#endif
    until.tv_nsec += (long)wait * 1000000;
    until.tv_sec += until.tv_nsec / 1000000000;
    until.tv_nsec %= 1000000000;
    int rc = pthread_cond_timedwait(&g_wb.idle, &g_wb.mu, &until);
    if (rc && rc != ETIMEDOUT)
        return EFS_ERR_IO;
    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_OK;
}



static void *efs_wb_thread(void *arg)
{
    int wid = (int)(intptr_t)arg;
    for (;;) {
        pthread_mutex_lock(&g_wb.mu);
        while (g_wb.count == 0 && !g_wb.shutdown)
            pthread_cond_wait(&g_wb.not_empty, &g_wb.mu);
        if (g_wb.shutdown && g_wb.count == 0) {
            pthread_mutex_unlock(&g_wb.mu);
            return NULL;
        }
        struct efs_wb_job job = g_wb.q[g_wb.head];
        uint64_t previous = efs_client_rpc_deadline_ms();
        efs_client_rpc_set_deadline_ms(job.deadline);
        int rc = EFS_OK;
        if (job.rec)
            efs_watch_set(&g_wb.running[wid], job.rec, &g_wb.left);
        efs_watch_drop(&g_wb.queued[g_wb.head]);
        g_wb.busy_seq[wid] = job.seq;
        g_wb.head = (g_wb.head + 1) % EFS_WB_DEPTH;
        g_wb.count--;
        g_wb.queued_bytes -= job.size;
        g_wb.inflight_bytes += job.size;
        g_wb.inflight++;
        efs_line_busy(&g_wb.room, (unsigned)wid, job.rec);
        efs_line_wake(&g_wb.room);
        /* Own the inode from the pop on. A job that was waiting below
         * for an overlapping in-flight job was in neither the queue nor
         * busy_ino[], so the pool's pending check said "nothing
         * pending" between the first job's finish and this worker
         * re-taking the mutex: utimens flushed + SETATTR, then this
         * job's PUT re-dirtied the chunk and close published it under
         * the new mtime_gen — the ecopy write(32k) + pwrite(tail) →
         * futimens → close files whose mtime was the close time
         * (Sep 30, ecopy.strace 03:17:43, 29 of ~10k files).
         * busy_len stays 0 until the claim, so wb_overlap_inflight()
         * skips this slot and two waiters cannot deadlock on each
         * other. */
        g_wb.busy_ino[wid] = job.ino;
        g_wb.busy_off[wid] = 0;
        g_wb.busy_len[wid] = 0;
        /* Claim the range only after overlapping in-flight jobs finish.
         * writeback_cache can deliver an unaligned window while a full
         * overwrite of the same chunks is still PUTting; RMW GET then
         * misses and used to return EIO. Partial 4k jobs claim the
         * whole chunk so they do not RMW the same 128 KiB in parallel. */
        uint32_t claim_cs = fuse_chunk_size();
        uint64_t claim_off = job.offset;
        size_t claim_len = job.size;
        wb_claim_span(job.offset, job.size, claim_cs, &claim_off, &claim_len);
        /* The job's I/O, and its wait for the jobs ahead, are the submitter's progress. */
        assert(!efs_wait_current());
        struct efs_wait_scope joined;
        efs_wait_scope_join(&joined, job.rec, job.absolute_ms);
        /* K171: a job without a deadline follows the records of the jobs ahead and ends
         * BUSY B after their last progress; their end wakes it. */
        struct efs_wait ahead;
        struct efs_progress jobs;
        efs_wait_begin(&ahead);
        for (;;) {
            efs_progress_set(&jobs, &g_wb.left);
            if (!wb_overlap_inflight(wid, job.ino, claim_off, claim_len, &jobs))
                break;
            rc = efs_wait_cond(&ahead, &g_wb.left, &g_wb.mu, &jobs, 0);
            if (rc != EFS_OK)
                break;
        }
        efs_wait_end(&ahead, &jobs);
        /* A job of a call that has been killed is not started. */
        if (efs_client_rpc_past_deadline() || efs_progress_cancelled(job.rec))
            rc = EFS_ERR_BUSY;
        if (rc == EFS_OK) {
            g_wb.busy_off[wid] = claim_off;
            g_wb.busy_len[wid] = claim_len;
        }
        pthread_mutex_unlock(&g_wb.mu);

        /* Partial-chunk RMW is not atomic. Full-chunk overwrites of
         * distinct ranges are independent — the per-ino lock used to
         * force 128k×8 and 1M×1 through one PUT at a time. */
        uint32_t cs = fuse_chunk_size();
        int aligned = cs && job.size >= cs &&
                      (job.offset % cs) == 0 && (job.size % cs) == 0;
        struct efs_qlock *ilock = NULL;
        if (rc == EFS_OK && !aligned) {
            ilock = efs_wb_ino_lock(job.ino);
            rc = efs_client_rpc_past_deadline() ? EFS_ERR_BUSY :
                 efs_qlock_lock(ilock, job.ino, "writeback");
            if (rc != EFS_OK)
                ilock = NULL;
        }
        if (rc == EFS_OK) {
            struct buf_credit *had = efs_buf_credit_borrow(job.credit);
            rc = efs_client_write_no_replicate(job.ino, job.offset, job.size,
                                              job.buf);
            efs_buf_credit_borrow(had);
        }
        if (ilock)
            efs_qlock_unlock(ilock);
        wb_job_release_buf(job.buf, job.free_base, job.buf_cap);
        efs_client_rpc_set_deadline_ms(previous);
        efs_wait_scope_leave(&joined);

        pthread_mutex_lock(&g_wb.mu);
        efs_line_idle(&g_wb.room, (unsigned)wid);
        efs_watch_drop(&g_wb.running[wid]); /* before its submitter can leave */
        /* K171: BUSY of a cancelled call is that call's answer alone, never an
         * error for another call's fsync() to take. Read while job.rec lives. */
        int cut = rc == EFS_ERR_BUSY && efs_progress_cancelled(job.rec);
        if (job.done) {
            *job.done_rc = rc;
            *job.done = 1;
            pthread_cond_signal(job.done_cv);
        }
        if (cut) {
            fprintf(stderr, "efs-fuse writeback: cancelled ino=%llu off=%llu "
                    "len=%zu: its call was killed, no sticky error\n",
                    (unsigned long long)job.ino,
                    (unsigned long long)job.offset, job.size);
            fflush(stderr);
        } else if (rc != EFS_OK) {
            if (g_wb.err == EFS_OK) {
                g_wb.err = rc;
                g_wb.err_ino = job.ino;
                /* Log outside? hold lock briefly — fprintf is fine for errors. */
                efs_fuse_log_err("writeback", rc, job.ino, job.offset, job.size,
                                 NULL);
            } else {
                /* Follow-on failures after the first sticky error. */
                fprintf(stderr,
                        "efs-fuse writeback: also failed %s (efs_rc=%d) "
                        "ino=%llu off=%llu len=%zu (sticky_err=%s)\n",
                        efs_strerror(rc), rc,
                        (unsigned long long)job.ino,
                        (unsigned long long)job.offset, job.size,
                        efs_strerror(g_wb.err));
                fflush(stderr);
            }
        }
        g_wb.inflight--;
        g_wb.inflight_bytes -= job.size;
        g_wb.busy_ino[wid] = 0;
        g_wb.busy_off[wid] = 0;
        g_wb.busy_len[wid] = 0;
        pthread_cond_broadcast(&g_wb.idle);
        efs_cv_broadcast(&g_wb.left);
        pthread_mutex_unlock(&g_wb.mu);
    }
}

static int wb_worker_count(void)
{
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    if (n < 1)
        n = 4;
    n -= EFS_WB_RESERVED;
    if (n < 4)
        n = 4;
    if (n > EFS_WB_WORKERS_MAX)
        n = EFS_WB_WORKERS_MAX;
    return (int)n;
}

/* Caller holds g_wb.mu. Workers need the mutex to finish their jobs and
 * leave, so it is dropped for the join; shutdown stays set until the join
 * is over, so enqueues get EFS_ERR_IO and another stop waits on idle
 * instead of starting into or joining workers[] mid-join. Returns with
 * the mutex released and the pool unstarted. */
static void wb_join_locked(void)
{
    g_wb.shutdown = 1;
    efs_line_wake(&g_wb.room); /* each that leaves wakes the next */
    pthread_cond_broadcast(&g_wb.not_empty);
    pthread_mutex_unlock(&g_wb.mu);
    for (int i = 0; i < g_wb.nworkers; i++)
        pthread_join(g_wb.workers[i], NULL);
    pthread_mutex_lock(&g_wb.mu);
    g_wb.ready = 0;
    g_wb.shutdown = 0;
    pthread_cond_broadcast(&g_wb.idle);
    pthread_mutex_unlock(&g_wb.mu);
}

/* Caller holds g_wb.mu, pool unstarted and not stopping. 0: started, the
 * mutex still held. -1: a worker did not start; the ones that did are
 * joined (wb_join_locked) and the mutex is released. */
static int wb_start_locked(void)
{
    g_wb.nworkers = wb_worker_count();
    for (int i = 0; i < g_wb.nworkers; i++) {
        if (pthread_create(&g_wb.workers[i], NULL, efs_wb_thread,
                           (void *)(intptr_t)i) != 0) {
            g_wb.nworkers = i;
            wb_join_locked();
            return -1;
        }
    }
    g_wb.ready = 1;
    return 0;
}

static int wb_has_room(const void *unused)
{
    (void)unused;
    return g_wb.count < EFS_WB_DEPTH || g_wb.shutdown;
}

/* Enqueue a WB job taking ownership of an already-allocated buffer.
 * free_base, if non-NULL, is the pointer to free when the job finishes
 * (stolen FUSE receive buffer); otherwise `copy` is released.
 * buf_cap != 0 means the buffer came from bounce_alloc and goes back
 * to the pool; 0 means a plain malloc.
 * Blocks until the PUT has 2-of-3 fragment quorum (or fails). */
int efs_wb_enqueue_owned(efs_ino_t ino, uint64_t offset, size_t size,
                                char *copy, char *free_base, size_t buf_cap)
{
    pthread_mutex_lock(&g_wb.mu);
    if (!g_wb.ready && !g_wb.shutdown && wb_start_locked() != 0) {
        wb_job_release_buf(copy, free_base, buf_cap);
        return EFS_ERR_NOMEM;
    }
    int done = 0;
    int job_rc = EFS_ERR_IO;
    pthread_cond_t done_cv;
    pthread_cond_init(&done_cv, NULL);
    /* Do not refuse new files because an earlier inode's PUT failed.
     * That sticky g_wb.err used to make every later write/close EIO
     * (including empty touch) after one quorum blip. */
    /* In a wait scope the queue place is waited for while it moves; without
     * one, 8 s in all. The caller's deadline clips both. */
    uint64_t wait_end = efs_wait_current() ? 0 : stats_now_ms() + 8000;
    uint64_t outer = efs_client_rpc_deadline_ms();
    if (wait_end && outer && outer < wait_end)
        wait_end = outer;
    if ((g_wb.room.head || g_wb.count == EFS_WB_DEPTH) && !g_wb.shutdown) {
        ++g_wb.admission_waits;
        fprintf(stderr, "write-queue pressure jobs=%d queued_bytes=%llu "
                "inflight_bytes=%llu oldest_ms=%llu waits=%llu timeouts=%llu\n",
                g_wb.count, (unsigned long long)g_wb.queued_bytes,
                (unsigned long long)g_wb.inflight_bytes,
                (unsigned long long)(g_wb.count ?
                    stats_now_ms() - g_wb.q[g_wb.head].queued_ms : 0),
                (unsigned long long)g_wb.admission_waits,
                (unsigned long long)g_wb.admission_timeouts);
    }
    int rc = efs_line_wait(&g_wb.room, &g_wb.mu, wb_has_room, NULL, wait_end);
    /* efs_line_wait answers OK without looking when there is room. */
    if (rc == EFS_OK && ((wait_end && stats_now_ms() >= wait_end) ||
                         (outer && stats_now_ms() >= outer) || efs_wait_cancelled()))
        rc = EFS_ERR_BUSY;
    /* !ready: a stop ran to its end while this caller was in line. */
    if (g_wb.shutdown || !g_wb.ready)
        rc = EFS_ERR_IO;
    else if (rc == EFS_ERR_BUSY)
        ++g_wb.admission_timeouts;
    if (rc != EFS_OK) {
        pthread_mutex_unlock(&g_wb.mu);
        pthread_cond_destroy(&done_cv);
        wb_job_release_buf(copy, free_base, buf_cap);
        return rc; /* not enqueued; no worker owns caller state */
    }
    /* The job's total: the submitter's deadline. With none, none in a wait
     * scope (K171: the job's waits end on progress), else 30 s. */
    g_wb.q[g_wb.tail].deadline = outer ? outer :
        efs_wait_current() ? 0 : stats_now_ms() + 30000;
    g_wb.q[g_wb.tail].ino = ino;
    g_wb.q[g_wb.tail].offset = offset;
    g_wb.q[g_wb.tail].size = size;
    g_wb.q[g_wb.tail].buf = copy;
    g_wb.q[g_wb.tail].free_base = free_base;
    g_wb.q[g_wb.tail].credit = efs_buf_credit_self();
    g_wb.q[g_wb.tail].buf_cap = buf_cap;
    g_wb.q[g_wb.tail].queued_ms = stats_now_ms();
    g_wb.queued_bytes += size;
    g_wb.q[g_wb.tail].done = &done;
    g_wb.q[g_wb.tail].done_rc = &job_rc;
    g_wb.q[g_wb.tail].done_cv = &done_cv;
    g_wb.q[g_wb.tail].rec = efs_wait_record();
    g_wb.q[g_wb.tail].absolute_ms =
        efs_wait_current() ? efs_wait_current()->absolute_ms : 0;
    g_wb.q[g_wb.tail].seq = ++g_wb.seq;
    if (g_wb.q[g_wb.tail].rec)
        efs_watch_set(&g_wb.queued[g_wb.tail], g_wb.q[g_wb.tail].rec,
                      &g_wb.left);
    g_wb.tail = (g_wb.tail + 1) % EFS_WB_DEPTH;
    g_wb.count++;
    efs_line_served(&g_wb.room);
    pthread_cond_signal(&g_wb.not_empty);
    while (!done)
        pthread_cond_wait(&done_cv, &g_wb.mu);
    pthread_mutex_unlock(&g_wb.mu);
    pthread_cond_destroy(&done_cv);
    return job_rc;
}

/* Every wait under g_wb.mu releases it, so the drains take it without a
 * budget. */
int efs_wb_sync(void)
{
    int rc;
    if (pthread_mutex_lock(&g_wb.mu))
        return EFS_ERR_IO;
    if (!g_wb.ready) {
        pthread_mutex_unlock(&g_wb.mu);
        return EFS_OK;
    }
    while (g_wb.count > 0 || g_wb.inflight > 0) {
        rc = wb_wait_idle_budget();
        if (rc != EFS_OK) {
            pthread_mutex_unlock(&g_wb.mu);
            return rc;
        }
    }
    int err = g_wb.err;
    g_wb.err = EFS_OK;
    g_wb.err_ino = 0;
    pthread_mutex_unlock(&g_wb.mu);
    return err;
}

/* Caller holds g_wb.mu. The jobs of ino in the ring or with a worker that
 * entered the pool no later than last; their records go into set, if any. */
static unsigned wb_ino_jobs_locked(efs_ino_t ino, uint64_t last,
                                   struct efs_progress *set)
{
    unsigned n = 0;
    for (int i = 0; i < g_wb.count; i++) {
        int idx = (g_wb.head + i) % EFS_WB_DEPTH;
        if (g_wb.q[idx].ino != ino || g_wb.q[idx].seq > last)
            continue;
        n++;
        if (set && g_wb.q[idx].rec)
            efs_progress_merge(set, g_wb.q[idx].rec, &g_wb.left);
    }
    for (int i = 0; i < g_wb.nworkers; i++) {
        if (g_wb.busy_ino[i] != ino || g_wb.busy_seq[i] > last)
            continue;
        n++;
        if (set && g_wb.running[i].rec)
            efs_progress_merge(set, g_wb.running[i].rec, &g_wb.left);
    }
    return n;
}

int efs_wb_pending(efs_ino_t ino)
{
    int pending = 0;

    pthread_mutex_lock(&g_wb.mu);
    if (g_wb.ready)
        pending = ino ? wb_ino_jobs_locked(ino, UINT64_MAX, NULL) != 0
                      : g_wb.count + g_wb.inflight;
    pthread_mutex_unlock(&g_wb.mu);
    return pending;
}

void efs_wb_stop(void)
{
    pthread_mutex_lock(&g_wb.mu);
    while (g_wb.shutdown) /* another stop or a failed start is joining */
        pthread_cond_wait(&g_wb.idle, &g_wb.mu);
    if (g_wb.ready)
        wb_join_locked();
    else
        pthread_mutex_unlock(&g_wb.mu);
}

/* Drain only this inode's writeback jobs so close/ecopy does not wait
 * for every other file in the pool. */
int efs_wb_sync_ino(efs_ino_t ino)
{
    if (pthread_mutex_lock(&g_wb.mu))
        return EFS_ERR_IO;
    if (!g_wb.ready) {
        pthread_mutex_unlock(&g_wb.mu);
        return EFS_OK;
    }
    /* In a wait scope: the jobs of ino in the pool now, for as long as one of
     * them leaves or advances. Without one: until ino has none, to the
     * thread's deadline. */
    const uint64_t last = efs_wait_current() ? g_wb.seq : UINT64_MAX;
    struct efs_wait wait;
    struct efs_progress jobs;
    unsigned before = 0;
    int rc = EFS_OK;
    efs_wait_begin(&wait);
    for (;;) {
        efs_progress_set(&jobs, &g_wb.left);
        unsigned left = wb_ino_jobs_locked(ino, last, &jobs);
        if (!left)
            break;
        if (left < before) /* one of them left */
            efs_wait_moved(&wait, efs_wait_now_ms());
        before = left;
        rc = efs_wait_cond(&wait, &g_wb.left, &g_wb.mu, &jobs, 0);
        if (rc != EFS_OK)
            break;
    }
    efs_wait_end(&wait, &jobs);
    if (rc != EFS_OK) {
        pthread_mutex_unlock(&g_wb.mu);
        return rc;
    }
    int err = EFS_OK;
    if (g_wb.err != EFS_OK && g_wb.err_ino == ino) {
        err = g_wb.err;
        g_wb.err = EFS_OK;
        g_wb.err_ino = 0;
    }
    pthread_mutex_unlock(&g_wb.mu);
    return err;
}
