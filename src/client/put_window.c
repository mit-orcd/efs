#include "put_window.h"
#include "client_internal.h"
#include <stdlib.h>

/* PUT windows. A flusher marks a dcache entry clean before its PUT and
 * records the chunk in the dirty set only after it (dcache_put_now's
 * put-record). Between the two the chunk is in no set a REPORT snapshot
 * reads: a utimens flush for the inode found nothing dirty, its REPORT
 * carried nothing, the SETATTR went out, and the in-flight PUT's chunk
 * was published by the close under the new mtime_gen — mtime = close
 * time (ecopy write→futimens→close, 2 of 5760 files, Sep 30 burst).
 * Every window is counted per inode; efs_dcache_flush_ino waits for the
 * inode's windows to close before it returns. Bounded wait: a PUT that
 * hangs is the RPC deadline's problem, not this one. */
struct put_win {
    struct put_win *next;
    efs_ino_t ino;
    uint64_t order;         /* of its opening */
    struct efs_watch watch; /* of the opener's record; unset without a scope */
};
static struct put_win *put_wins, **put_wins_end = &put_wins; /* oldest first */
static uint64_t put_win_order;
static uint32_t put_win_total; /* open windows, all inodes: read fast path */
static pthread_mutex_t put_win_mu = PTHREAD_MUTEX_INITIALIZER;
static struct efs_cv put_win_cv = EFS_CV_INIT;

int put_win_open(efs_ino_t ino)
{
    struct put_win *w = calloc(1, sizeof(*w));
    if (!w)
        return EFS_ERR_NOMEM;
    w->ino = ino;
    pthread_mutex_lock(&put_win_mu);
    w->order = ++put_win_order;
    if (efs_wait_record())
        efs_watch_set(&w->watch, efs_wait_record(), &put_win_cv);
    *put_wins_end = w;
    put_wins_end = &w->next;
    __atomic_fetch_add(&put_win_total, 1, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&put_win_mu);
    return EFS_OK;
}

void put_win_close(efs_ino_t ino)
{
    const struct efs_progress *rec = efs_wait_record();

    pthread_mutex_lock(&put_win_mu);
    for (struct put_win **at = &put_wins; *at; at = &(*at)->next) {
        struct put_win *w = *at;
        if (w->ino != ino || w->watch.rec != rec)
            continue;
        *at = w->next;
        if (!w->next)
            put_wins_end = at;
        efs_watch_drop(&w->watch); /* before the closer can leave its scope */
        __atomic_fetch_sub(&put_win_total, 1, __ATOMIC_RELEASE);
        free(w);
        break;
    }
    efs_cv_broadcast(&put_win_cv);
    pthread_mutex_unlock(&put_win_mu);
    efs_buf_pressure_progress();
}

int put_win_busy(efs_ino_t ino)
{
    pthread_mutex_lock(&put_win_mu);
    const struct put_win *w = put_wins;
    while (w && w->ino != ino)
        w = w->next;
    pthread_mutex_unlock(&put_win_mu);
    return w != NULL;
}

/* Caller holds put_win_mu. Is a window of ino open? Of those opened no later
 * than entry: *left counts them, set gets their records. */
static int put_win_look_locked(efs_ino_t ino, uint64_t entry,
                               struct efs_progress *set, unsigned *left)
{
    int open = 0;

    *left = 0;
    for (struct put_win *w = put_wins; w; w = w->next) {
        if (w->ino != ino)
            continue;
        open = 1;
        if (w->order > entry)
            continue;
        (*left)++;
        if (w->watch.rec)
            efs_progress_merge(set, w->watch.rec, &put_win_cv);
    }
    return open;
}

/* 0 = no window was open, 1 = waited and they closed, EFS_ERR_BUSY =
 * still open at the bound. In a wait scope the bound is the lack of progress
 * (K171) and max_ms is not used. */
int put_win_wait(efs_ino_t ino, unsigned max_ms)
{
    const uint64_t end = efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms;
    struct efs_wait wait;
    struct efs_progress holders;
    unsigned left, before = 0;
    int rc = 0;

    pthread_mutex_lock(&put_win_mu);
    /* Only the windows open now can renew this wait, so it ends; one opened
     * afterwards keeps it waiting: it may carry the bytes of a failed PUT. */
    const uint64_t entry = put_win_order;
    efs_wait_begin(&wait);
    for (;;) {
        efs_progress_set(&holders, &put_win_cv);
        if (!put_win_look_locked(ino, entry, &holders, &left))
            break;
        rc = 1;
        if (left < before) /* one of them closed */
            efs_wait_moved(&wait, efs_wait_now_ms());
        before = left;
        if (end && efs_wait_now_ms() >= end) {
            rc = EFS_ERR_BUSY;
            break;
        }
        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, &holders,
                                  end);
        if (slept != EFS_OK) {
            rc = slept;
            break;
        }
    }
    efs_wait_end(&wait, &holders);
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}

/* Read side of the window. A full-image PUT steals the dcache body
 * (snap-steal-full) and the local chunk map names the object only after
 * the PUT lands, so until then the chunk is in no place a reader looks:
 * dcache_copy misses, the map has no row, and the read is a "hole" of
 * zeros (posix writev_readv_chunk_straddle, Oct 1 07:30Z: W30 PUTs the
 * completed chunk 0 during the writev; the readv raced it). A reader
 * waits for the inode's windows first, at most 8 s and no later than the
 * thread's deadline: D64's wait on progress is for write and close, not
 * read. Lock-free when none is open. */
int efs_dcache_put_win_wait(efs_ino_t ino)
{
    if (!__atomic_load_n(&put_win_total, __ATOMIC_ACQUIRE))
        return 0;
    return put_win_wait(ino, 8000u);
}
