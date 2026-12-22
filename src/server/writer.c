#include "efs/metrics.h"
#include "server_internal.h"
#include "efs/checksum.h"
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define EFS_WRITER_QUEUE_CAP 1024

enum writer_op {
    WRITER_OP_FRAGMENT_WITH_SUM = 3,
};

struct writer_job {
    enum writer_op op;
    struct efsd_server *s;
    struct efs_export *ex;
    efs_ino_t ino;
    uint32_t chunk_index;
    uint32_t fragment_index;
    uint32_t path_index; /* local --storage root chosen for this job */
    uint64_t chunk_generation; /* object name `{ci}.{fi}.{gen}`, nonzero */
    uint64_t retire_mark; /* K61: the handler's efs_tls_retire_mark */
    const uint8_t *data;
    uint32_t data_len;
    const uint8_t *checksum;
    int measure, fallback;
    uint64_t submitted_us, queued_us, started_us, finished_us, lock_us;
    int result;
    int path_hint; /* efs_tls_path_hint of the handler; the write runs here */
};

/* Writer-thread hint: fragment body is known-zero (checksum already verified). */
__thread int efs_tls_write_known_zero;
/* Selected --storage root for the in-flight write (see store path helpers). */
__thread int efs_tls_write_root = -1;
__thread int efs_tls_path_hint = -1;
__thread int efs_tls_first_write_proof;
/* K457: the roots the last fragment lookup on this thread could not probe; placement leaves them out. */
__thread uint32_t efs_tls_unreadable_roots;
__thread const struct efs_put_first_ctx *efs_tls_put_first_ctx;
__thread int efs_tls_path_used = -1;

/* One shared queue + thread set for every --storage path. Path choice is a
 * property of the job (stripe / overwrite-in-place), not of the thread. */
struct writer_pool {
    int nwriters;
    int npaths;
    int running;
    pthread_t *threads;
    pthread_mutex_t lock;
    pthread_cond_t not_empty;
    pthread_cond_t not_full;
    struct writer_job *queue[EFS_WRITER_QUEUE_CAP];
    int head;
    int tail;
    int count;
    /* Fairness: bytes accepted + jobs not yet finished, per path. */
    uint64_t assigned_bytes[EFS_MAX_STORAGE_PATHS];
    int inflight[EFS_MAX_STORAGE_PATHS];
};

static struct writer_pool g_pool;
static __thread int tls_in_writer;

/* One job slot per writer. The handler hands a job to an idle slot and
 * waits on that slot; there is no shared queue mutex on the PUT path
 * (Oct 1: ~27 futex per fragment was this hand-off). */
/* Separate writer and owning-caller conditions avoid waking the wrong class.
 * Fallback admission preserves FIFO within a file and alternates an older
 * queued stream with other queued files. New fast-path submissions
 * cannot bypass queued ownership. Fairness is per slot, not a global order
 * across all writers; one busy stream must not delay every tiny PUT. */
enum { WSLOT_EMPTY = 0, WSLOT_QUEUED = 1, WSLOT_DONE = 2 };
struct slot_waiter {
    pthread_cond_t ready;
    struct slot_waiter *next;
    efs_ino_t ino;
    efs_export_id_t export_id;
};
struct writer_slot {
    pthread_mutex_t mu;
    pthread_cond_t cv_work;
    pthread_cond_t cv_done;
    pthread_cond_t cv_empty;
    struct writer_job *job;
    int state;
    struct slot_waiter *wait_head, *wait_tail;
};
static struct writer_slot g_slots[EFS_MAX_WRITERS];
static int g_slot_rr;
static int g_slots_live;
static int g_stats_enabled;
static struct efs_writer_stats g_stats;

void server_writer_stats_reset(int enabled)
{
    memset(&g_stats, 0, sizeof(g_stats));
    g_stats_enabled = enabled;
}

void server_writer_stats_snapshot(struct efs_writer_stats *out)
{
    /* Call after the measured producers have joined. */
    *out = g_stats;
}

static void stats_max(uint64_t *dst, uint64_t value)
{
    uint64_t old = __atomic_load_n(dst, __ATOMIC_RELAXED);
    while (old < value && !__atomic_compare_exchange_n(dst, &old, value, 0,
               __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
}

static void stats_time(uint64_t *sum, uint64_t *max, uint64_t value)
{
    __atomic_fetch_add(sum, value, __ATOMIC_RELAXED);
    stats_max(max, value);
}


int server_default_writer_threads(void)
{
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    if (n < 1)
        n = EFS_DEFAULT_WRITERS;
    /* These workers wait on durable file/directory I/O. Reserving all four
     * CPUs on a small VM left one writer and serialized every concurrent
     * PUT behind streamed writes. Retain the helper reservation on larger
     * hosts, but allow up to four overlapping barriers on smaller ones. */
    long io_floor = n < 4 ? n : 4;
    n -= EFS_WRITERS_RESERVED;
    if (n < io_floor)
        n = io_floor;
    if (n > EFS_MAX_WRITERS)
        n = EFS_MAX_WRITERS;
    return (int)n;
}

/* Pick a local disk: reuse an existing fragment's root on overwrite; else
 * minimize in-flight jobs (latency) with bytes-assigned as tie-break so
 * all paths stay roughly even. Near-ties (new empty disks) are broken by
 * a per-file hash so one inode does not pile onto one path. */
/* existing is the root already holding this fragment, or -1.
 * The caller probes before taking g_pool.lock: the probe used to
 * run under that lock and every PUT waited on six directory walks. */
static uint32_t pick_write_path(struct writer_job *job, int existing, uint32_t unreadable)
{
    uint32_t n = (uint32_t)g_pool.npaths;
    if (n <= 1)
        return 0;

    if (existing >= 0 && (uint32_t)existing < n)
        return (uint32_t)existing;

    uint64_t score[EFS_MAX_STORAGE_PATHS];
    uint64_t best_score = UINT64_MAX;
    for (uint32_t i = 0; i < n; i++) {
        /* One in-flight job ≈ 4 MiB of fairness debt so a backed-up disk
         * sheds new work even if historical bytes are slightly behind. */
        score[i] = (uint64_t)__atomic_load_n(&g_pool.inflight[i],
                                            __ATOMIC_RELAXED) *
                       (4ull << 20) +
                   __atomic_load_n(&g_pool.assigned_bytes[i], __ATOMIC_RELAXED);
        if (!(unreadable >> i & 1) && score[i] < best_score)
            best_score = score[i];
    }
    /* 64 MiB band: empty add-storage roots all qualify; full 01-04 do not. */
    uint64_t slack = 64ull << 20;
    uint32_t cand[EFS_MAX_STORAGE_PATHS];
    uint32_t nc = 0;
    for (uint32_t i = 0; i < n; i++) {
        if (!(unreadable >> i & 1) && score[i] <= best_score + slack)
            cand[nc++] = i;
    }
    if (nc <= 1)
        return cand[0];
    return cand[path_spread_hash(job->s, job->ino, job->chunk_index,
                                 job->fragment_index) % nc];
}

static int run_job(struct writer_job *job)
{
    EFS_METRIC_SCOPE(EM_WRITER_RUN);
    int rc = EFS_OK;
    if (job->measure) job->started_us = efs_iostats_now_us();
    int saved_zero = efs_tls_write_known_zero;
    int saved_root = efs_tls_write_root;
    uint64_t saved_gen = efs_tls_chunk_gen;
    uint64_t saved_mark = efs_tls_retire_mark;
    if (efs_tls_write_root < 0) {
        int held = server_find_fragment_root(job->s, job->ex, job->ino,
                                             job->chunk_index,
                                             job->fragment_index);
        uint32_t n = (uint32_t)g_pool.npaths;
        if (held < 0 && n > 1 && efs_tls_unreadable_roots == (1u << n) - 1)
            return EFS_ERR_IO; /* K457: no root could be looked at */
        efs_tls_write_root = (int)pick_write_path(job, held, held < 0 ? efs_tls_unreadable_roots : 0);
    }
    if (job->op == WRITER_OP_FRAGMENT_WITH_SUM && job->checksum &&
        job->data_len > 0) {
        uint8_t zero_ck[EFS_SUM_SIZE];
        efs_hash_zero_fragment_len(job->data_len, zero_ck);
        efs_tls_write_known_zero =
            (memcmp(job->checksum, zero_ck, EFS_SUM_SIZE) == 0);
    } else {
        efs_tls_write_known_zero = 0;
    }
    efs_tls_chunk_gen = job->chunk_generation;
    efs_tls_retire_mark = job->retire_mark;

    {
        uint64_t io_t0 = efs_iostats_measure_us();
        switch (job->op) {
        case WRITER_OP_FRAGMENT_WITH_SUM:
            if (job->checksum)
                rc = server_write_fragment_with_sum_sync(job->s, job->ex, job->ino,
                                                         job->chunk_index,
                                                         job->fragment_index,
                                                         job->data, job->data_len,
                                                         job->checksum);
            else
                rc = server_write_fragment_sync(job->s, job->ex, job->ino,
                                                job->chunk_index, job->fragment_index,
                                                job->data, job->data_len);
            break;
        default:
            rc = EFS_ERR_INVAL;
            break;
        }
        efs_iostats_add(EFS_IOSTAT_DISK_WRITE, job->data_len,
                        efs_iostats_measure_us() - io_t0, rc != EFS_OK);
    }
    if (job->measure) job->finished_us = efs_iostats_now_us();
    efs_tls_path_used = efs_tls_write_root;
    efs_tls_write_known_zero = saved_zero;
    efs_tls_write_root = saved_root;
    efs_tls_chunk_gen = saved_gen;
    efs_tls_retire_mark = saved_mark;
    return rc;
}
/* Read on the writer threads under their slot mutex, written under the
 * pool lock at start and stop: atomic so the two never race (TSan). */
#define POOL_RUNNING() __atomic_load_n(&g_pool.running, __ATOMIC_ACQUIRE)


static void *writer_thread(void *arg)
{
    int idx = (int)(intptr_t)arg;
    struct writer_slot *sl = &g_slots[idx];

    tls_in_writer = 1;
    for (;;) {
        struct writer_job *job;
        int rc;
        int saved_hint;

        pthread_mutex_lock(&sl->mu);
        while (POOL_RUNNING() && sl->state != WSLOT_QUEUED)
            pthread_cond_wait(&sl->cv_work, &sl->mu);
        if (!POOL_RUNNING() && sl->state != WSLOT_QUEUED) {
            pthread_mutex_unlock(&sl->mu);
            break;
        }
        job = sl->job;
        pthread_mutex_unlock(&sl->mu);

        efs_tls_write_root = (int)job->path_index;
        saved_hint = efs_tls_path_hint;
        efs_tls_path_hint = job->path_hint;
        rc = run_job(job);
        efs_tls_write_root = -1;
        efs_tls_path_hint = saved_hint;

        if (job->path_index < (uint32_t)g_pool.npaths)
            __atomic_fetch_sub(&g_pool.inflight[job->path_index], 1,
                               __ATOMIC_RELAXED);

        pthread_mutex_lock(&sl->mu);
        job->result = rc;
        sl->state = WSLOT_DONE;
        pthread_cond_signal(&sl->cv_done);
        pthread_mutex_unlock(&sl->mu);
    }
    return NULL;
}

/* After serving a file, rotate its remaining waiters behind other files.
 * Stable partition preserves FIFO within each FileID. Existing other files
 * get a turn before the stream's next chunk; new arrivals append afterward
 * and cannot starve already queued ownership. No extra admission allocation. */
static void slot_waiter_rotate(struct writer_slot *sl,efs_ino_t ino,
                                efs_export_id_t export_id)
{
    struct slot_waiter *other=NULL,*other_tail=NULL,*same=NULL,*same_tail=NULL;
    for(struct slot_waiter *w=sl->wait_head,*next;w;w=next) {
        next=w->next;w->next=NULL;
        if(w->ino==ino && w->export_id==export_id) {
            if(same_tail)same_tail->next=w;else same=w;
            same_tail=w;
        } else {
            if(other_tail)other_tail->next=w;else other=w;
            other_tail=w;
        }
    }
    if(other_tail)other_tail->next=same;
    sl->wait_head=other ? other : same;
    sl->wait_tail=same_tail ? same_tail : other_tail;
}

/* Caller holds sl->mu and found the slot EMPTY: queue the job, wake the
 * writer, wait for DONE, free the slot for the fallback waiters. */
static int slot_run_locked(struct writer_slot *sl, struct writer_job *job)
{
    int rc;

    if (job->measure) job->queued_us = efs_iostats_now_us();
    sl->job = job;
    sl->state = WSLOT_QUEUED;
    pthread_cond_signal(&sl->cv_work);
    while (sl->state != WSLOT_DONE)
        pthread_cond_wait(&sl->cv_done, &sl->mu);
    rc = job->result;
    slot_waiter_rotate(sl,job->ino,job->ex ? job->ex->id : 0);
    sl->state = WSLOT_EMPTY;
    sl->job = NULL;
    if(sl->wait_head)pthread_cond_signal(&sl->wait_head->ready);
    return rc;
}

/* Hand job to an idle writer slot and wait for it. 5 s to find a slot;
 * once queued, wait until that writer finishes (the RPC deadline bounds
 * the write itself). Returns EFS_ERR_BUSY if every slot stays occupied. */
static int slot_handoff(struct writer_job *job, int nw, int *queued)
{
    struct timespec deadline;
    unsigned start = (unsigned)__sync_fetch_and_add(&g_slot_rr, 1);
    int k;

    *queued = 0;
    /* Monotonic: a wall-clock step must not stretch or cut the 5 s wait. */
    clock_gettime(CLOCK_MONOTONIC, &deadline);
    deadline.tv_sec += 5;
    for (k = 0; k < nw; k++) {
        struct writer_slot *sl = &g_slots[(start + k) % nw];
        int rc;
        if (pthread_mutex_trylock(&sl->mu) != 0)
            continue;
        if (sl->state != WSLOT_EMPTY || sl->wait_head || !POOL_RUNNING()) {
            pthread_mutex_unlock(&sl->mu);
            continue;
        }
        *queued = 1;
        rc = slot_run_locked(sl, job);
        pthread_mutex_unlock(&sl->mu);
        return rc;
    }
    {
        struct writer_slot *sl = &g_slots[start % nw];
        int rc;
        uint64_t lock_start = job->measure ? efs_iostats_now_us() : 0;
        pthread_mutex_lock(&sl->mu);
        if (job->measure) {
            job->fallback = 1;
            job->lock_us += efs_iostats_now_us() - lock_start;
        }
        /* Reserve EMPTY for the eligible queued file. Fast-path callers
         * must not steal it before the signalled thread reacquires the mutex. */
        struct slot_waiter waiter = {.ino=job->ino,
            .export_id=job->ex ? job->ex->id : 0};
        pthread_condattr_t ca;
        pthread_condattr_init(&ca);
        pthread_condattr_setclock(&ca, CLOCK_MONOTONIC);
        int irc = pthread_cond_init(&waiter.ready, &ca);
        pthread_condattr_destroy(&ca);
        if (irc != 0) {
            pthread_mutex_unlock(&sl->mu);
            return EFS_ERR_IO;
        }
        if (sl->wait_tail) sl->wait_tail->next = &waiter;
        else sl->wait_head = &waiter;
        sl->wait_tail = &waiter;
        int timed_out = 0;
        while (POOL_RUNNING() &&
               (sl->state != WSLOT_EMPTY || sl->wait_head != &waiter)) {
            if (pthread_cond_timedwait(&waiter.ready, &sl->mu, &deadline) ==
                ETIMEDOUT) {
                timed_out = 1;
                break;
            }
        }
        struct slot_waiter **link = &sl->wait_head, *prev = NULL;
        while (*link != &waiter) { prev = *link; link = &(*link)->next; }
        *link = waiter.next;
        if (sl->wait_tail == &waiter) sl->wait_tail = prev;
        pthread_cond_destroy(&waiter.ready);
        if (!POOL_RUNNING() || timed_out) {
            if (sl->state == WSLOT_EMPTY && sl->wait_head)
                pthread_cond_signal(&sl->wait_head->ready);
            pthread_mutex_unlock(&sl->mu);
            return timed_out ? EFS_ERR_BUSY : EFS_ERR_IO;
        }
        *queued = 1;
        rc = slot_run_locked(sl, job);
        pthread_mutex_unlock(&sl->mu);
        return rc;
    }
}

static int submit_and_wait_inner(struct writer_job *job)
{
    int existing = -1;
    uint32_t pi;
    int nw;
    int rc;

    job->path_hint = efs_tls_path_hint;
    job->result = EFS_ERR_IO;
    if (g_pool.nwriters <= 0 || tls_in_writer || g_pool.npaths <= 0)
        return run_job(job);

    uint32_t unreadable = 0;
    if (g_pool.npaths > 1) {
        existing = server_find_fragment_root(job->s, job->ex, job->ino,
                                             job->chunk_index,
                                             job->fragment_index);
        if (existing < 0)
            unreadable = efs_tls_unreadable_roots;
        if (unreadable == (1u << g_pool.npaths) - 1)
            return EFS_ERR_IO; /* K457: no root could be looked at */
    }
    pi = pick_write_path(job, existing, unreadable);
    if (pi >= (uint32_t)g_pool.npaths)
        pi = 0;
    job->path_index = pi;
    __atomic_fetch_add(&g_pool.inflight[pi], 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_pool.assigned_bytes[pi],
                       job->data_len ? (uint64_t)job->data_len : 64ull,
                       __ATOMIC_RELAXED);

    nw = g_pool.nwriters;
    if (!POOL_RUNNING() || nw <= 0) {
        __atomic_fetch_sub(&g_pool.inflight[pi], 1, __ATOMIC_RELAXED);
        efs_tls_write_root = (int)pi;
        rc = run_job(job);
        efs_tls_write_root = -1;
        return rc;
    }
    {
        int queued = 0;
        rc = slot_handoff(job, nw, &queued);
        /* The writer decrements inflight only after it runs the job. */
        if (!queued)
            __atomic_fetch_sub(&g_pool.inflight[pi], 1, __ATOMIC_RELAXED);
    }
    efs_tls_path_used = (int)job->path_index;
    return rc;
}

static int submit_and_wait(struct writer_job *job)
{
    EFS_METRIC_SCOPE(EM_WRITER_WAIT);
    job->measure = g_stats_enabled;
    if (!job->measure) return submit_and_wait_inner(job);
    job->submitted_us = efs_iostats_now_us();
    uint64_t active = __atomic_add_fetch(&g_stats.active, 1, __ATOMIC_RELAXED);
    stats_max(&g_stats.peak_active, active);
    int rc = submit_and_wait_inner(job);
    uint64_t done = efs_iostats_now_us();
    __atomic_fetch_sub(&g_stats.active, 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_stats.jobs, 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_stats.queued, !!job->queued_us, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_stats.fallback, job->fallback, __ATOMIC_RELAXED);
    uint64_t admitted = job->queued_us ? job->queued_us :
                        (job->started_us ? job->started_us : done);
    stats_time(&g_stats.admission_us, &g_stats.admission_max_us,
               admitted - job->submitted_us);
    if (job->started_us && job->queued_us)
        stats_time(&g_stats.queue_us, &g_stats.queue_max_us,
                   job->started_us - job->queued_us);
    if (job->finished_us) {
        stats_time(&g_stats.service_us, &g_stats.service_max_us,
                   job->finished_us - job->started_us);
        stats_time(&g_stats.resume_us, &g_stats.resume_max_us,
                   done - job->finished_us);
    }
    stats_time(&g_stats.lock_us, &g_stats.lock_max_us, job->lock_us);
    return rc;
}

int server_writer_pool_start(struct efsd_server *s)
{
    memset(&g_pool, 0, sizeof(g_pool));
    int nw = s->nwriters;
    if (nw < 0)
        nw = server_default_writer_threads();
    s->nwriters = nw;
    g_pool.nwriters = nw;

    uint32_t npaths = s->storage_path_count ? s->storage_path_count : 1;
    if (npaths > EFS_MAX_STORAGE_PATHS)
        npaths = EFS_MAX_STORAGE_PATHS;
    g_pool.npaths = (int)npaths;

    pthread_mutex_init(&g_pool.lock, NULL);
    pthread_cond_init(&g_pool.not_empty, NULL);
    pthread_cond_init(&g_pool.not_full, NULL);
    if (nw <= 0)
        return 0;
    g_pool.threads = calloc((size_t)nw, sizeof(pthread_t));
    if (!g_pool.threads) {
        server_writer_pool_stop(s);
        return -1;
    }
    __atomic_store_n(&g_pool.running, 1, __ATOMIC_RELEASE);
    for (int i = 0; i < nw; i++) {
        pthread_mutex_init(&g_slots[i].mu, NULL);
        pthread_cond_init(&g_slots[i].cv_work, NULL);
        pthread_cond_init(&g_slots[i].cv_done, NULL);
        pthread_cond_init(&g_slots[i].cv_empty, NULL);
        g_slots[i].job = NULL;
        g_slots[i].wait_head = g_slots[i].wait_tail = NULL;
        g_slots[i].state = WSLOT_EMPTY;
    }
    g_slots_live = nw;
    for (int i = 0; i < nw; i++) {
        if (efsd_pthread_create(&g_pool.threads[i], writer_thread,
                                (void *)(intptr_t)i) != 0) {
            __atomic_store_n(&g_pool.running, 0, __ATOMIC_RELEASE);
            g_pool.nwriters = i;
            server_writer_pool_stop(s);
            return -1;
        }
    }
    return 0;
}

void server_writer_pool_stop(struct efsd_server *s)
{
    (void)s;
    if (g_pool.npaths <= 0 && !g_pool.threads)
        return;

    if (g_pool.threads) {
        pthread_mutex_lock(&g_pool.lock);
        __atomic_store_n(&g_pool.running, 0, __ATOMIC_RELEASE);
        pthread_cond_broadcast(&g_pool.not_empty);
        pthread_cond_broadcast(&g_pool.not_full);
        pthread_mutex_unlock(&g_pool.lock);
        for (int i = 0; i < g_slots_live; i++) {
            pthread_mutex_lock(&g_slots[i].mu);
            pthread_cond_broadcast(&g_slots[i].cv_work);
            pthread_cond_broadcast(&g_slots[i].cv_done);
            pthread_cond_broadcast(&g_slots[i].cv_empty);
            for (struct slot_waiter *w = g_slots[i].wait_head; w; w = w->next)
                pthread_cond_signal(&w->ready);
            pthread_mutex_unlock(&g_slots[i].mu);
        }
        for (int i = 0; i < g_pool.nwriters; i++)
            pthread_join(g_pool.threads[i], NULL);
        for (int i = 0; i < g_slots_live; i++) {
            pthread_mutex_destroy(&g_slots[i].mu);
            pthread_cond_destroy(&g_slots[i].cv_work);
            pthread_cond_destroy(&g_slots[i].cv_done);
            pthread_cond_destroy(&g_slots[i].cv_empty);
            g_slots[i].state = WSLOT_EMPTY;
            g_slots[i].job = NULL;
        }
        g_slots_live = 0;
        free(g_pool.threads);
        g_pool.threads = NULL;
    }
    if (g_pool.npaths > 0 || g_pool.nwriters > 0) {
        pthread_mutex_destroy(&g_pool.lock);
        pthread_cond_destroy(&g_pool.not_empty);
        pthread_cond_destroy(&g_pool.not_full);
    }
    g_pool.npaths = 0;
    g_pool.nwriters = 0;
}

int server_write_fragment_with_sum(struct efsd_server *s, struct efs_export *ex,
                                   efs_ino_t ino, uint32_t chunk_index,
                                   uint32_t fragment_index,
                                   const uint8_t *data, uint32_t data_len,
                                   const uint8_t checksum[EFS_SUM_SIZE])
{
    struct writer_job job;
    memset(&job, 0, sizeof(job));
    job.op = WRITER_OP_FRAGMENT_WITH_SUM;
    job.s = s;
    job.ex = ex;
    job.ino = ino;
    job.chunk_index = chunk_index;
    job.fragment_index = fragment_index;
    job.chunk_generation = efs_tls_chunk_gen;
    job.retire_mark = efs_tls_retire_mark;
    job.data = data;
    job.data_len = data_len;
    job.checksum = checksum;
    return submit_and_wait(&job);
}
