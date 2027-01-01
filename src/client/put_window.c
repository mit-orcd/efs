#include "put_window.h"
#include "client_internal.h"
#include <stdlib.h>
#include <string.h>

/* PUT windows. A flusher marks a dcache entry clean before its PUT and
 * records the chunk in the dirty set only after it (dcache_put_now's
 * put-record). Between the two the chunk is in no set a REPORT snapshot
 * reads: a utimens flush for the inode found nothing dirty, its REPORT
 * carried nothing, the SETATTR went out, and the in-flight PUT's chunk
 * was published by the close under the new mtime_gen — mtime = close
 * time (ecopy write→futimens→close, 2 of 5760 files, Sep 30 burst).
 * Every window is counted per inode; efs_dcache_flush_ino waits for the
 * inode's windows to close before it returns. Bounded wait: a PUT that
 * hangs is the RPC deadline's problem, not this one. A window names its chunk;
 * a reader waits only for windows of the chunks it reads. */
struct put_win {
    struct put_win *next;
    efs_ino_t ino;
    uint32_t ci;            /* the chunk its PUT carries */
    uint64_t order;         /* of its opening */
    uint64_t seq;           /* K249: the snapshot its PUT carries */
    int marked;             /* K249: its PUT returned OK, so a record it made is marked for the REPORT */
    int quota;              /* K481: this snapshot could not be placed */
    unsigned waiters;       /* keep its verdict across a concurrent close */
    int closed;
    int owned;              /* K171 rule B: opened by a flush of close()/fsync() */
    struct efs_watch watch; /* of the opener's record; unset without a scope */
};
static struct put_win *put_wins, **put_wins_end = &put_wins; /* oldest first */
static uint64_t put_win_order;
static uint32_t put_win_total; /* open windows, all inodes: read fast path */
static pthread_mutex_t put_win_mu = PTHREAD_MUTEX_INITIALIZER;
static struct efs_cv put_win_cv = EFS_CV_INIT;
unsigned put_win_mark_waiters; /* K249: threads asleep in put_win_wait_marked; changed under put_win_mu, atomic for a test's read */

static __thread int put_win_own;

int put_win_own_scope(int on)
{
    int was = put_win_own;
    put_win_own = on;
    return was;
}

/* A pthread cleanup: restored on cancellation too. */
void put_win_own_restore(void *was)
{
    put_win_own = (int)(intptr_t)was;
}

int put_win_owning(void)
{
    return put_win_own;
}

int put_win_is_owned(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    int owned = 0;
    pthread_mutex_lock(&put_win_mu);
    for (const struct put_win *w = put_wins; w && !owned; w = w->next)
        owned = w->owned && w->ino == ino && w->ci == ci && w->seq == seq;
    pthread_mutex_unlock(&put_win_mu);
    return owned;
}

/* K473: the newest window opened per bucket, kept after it closed. A shared bucket only says "yes" too often. */
static uint64_t put_win_last[256];

static unsigned put_win_bucket(efs_ino_t ino, uint32_t ci)
{
    return (unsigned)(ino * 31u + ci) % 256u;
}

int put_win_open(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    struct put_win *w = calloc(1, sizeof(*w));
    if (!w)
        return EFS_ERR_NOMEM;
    w->ino = ino;
    w->ci = ci;
    w->seq = seq;
    w->owned = put_win_own;
    pthread_mutex_lock(&put_win_mu);
    w->order = ++put_win_order;
    put_win_last[put_win_bucket(ino, ci)] = w->order;
    if (efs_wait_record())
        efs_watch_set(&w->watch, efs_wait_record(), &put_win_cv);
    *put_wins_end = w;
    put_wins_end = &w->next;
    __atomic_fetch_add(&put_win_total, 1, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&put_win_mu);
    return EFS_OK;
}

void put_win_close(efs_ino_t ino, uint32_t ci)
{
    const struct efs_progress *rec = efs_wait_record();

    pthread_mutex_lock(&put_win_mu);
    for (struct put_win **at = &put_wins; *at; at = &(*at)->next) {
        struct put_win *w = *at;
        if (w->ino != ino || w->ci != ci || w->watch.rec != rec)
            continue;
        *at = w->next;
        if (!w->next)
            put_wins_end = at;
        efs_watch_drop(&w->watch); /* before the closer can leave its scope */
        __atomic_fetch_sub(&put_win_total, 1, __ATOMIC_RELEASE);
        w->closed = 1;
        if (!w->waiters)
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

/* Caller holds put_win_mu. Is a window of ino open for a chunk in [ci0, ci_last]?
 * Of those opened no later than entry: *left counts them, set gets their
 * records. Others neither count nor renew the wait. */
static int put_win_look_locked(efs_ino_t ino, uint32_t ci0, uint32_t ci_last,
                               uint64_t entry, struct efs_progress *set,
                               unsigned *left)
{
    int open = 0;

    *left = 0;
    for (struct put_win *w = put_wins; w; w = w->next) {
        if (w->ino != ino || w->ci < ci0 || w->ci > ci_last)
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
static int put_win_wait_range(efs_ino_t ino, uint32_t ci0, uint32_t ci_last,
                              unsigned max_ms)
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
        if (!put_win_look_locked(ino, ci0, ci_last, entry, &holders, &left))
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

int put_win_wait(efs_ino_t ino, unsigned max_ms)
{
    return put_win_wait_range(ino, 0, UINT32_MAX, max_ms);
}

/* The windows of chunk ci of ino opened up to now have an order no greater than this. */
uint64_t put_win_mark(void)
{
    pthread_mutex_lock(&put_win_mu);
    const uint64_t mark = put_win_order;
    pthread_mutex_unlock(&put_win_mu);
    return mark;
}

/* K249, K473: the windows of chunk ci of ino opened up to mark; one opened later neither keeps it waiting nor renews
 * it. Bounds as put_win_wait_range. */
int put_win_wait_ci_mark(efs_ino_t ino, uint32_t ci, uint64_t entry, unsigned max_ms)
{
    const uint64_t end = efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms;
    struct efs_wait wait;
    struct efs_progress holders;
    unsigned left, before = 0;
    int rc = 0;

    pthread_mutex_lock(&put_win_mu);
    efs_wait_begin(&wait);
    for (;;) {
        efs_progress_set(&holders, &put_win_cv);
        (void)put_win_look_locked(ino, ci, ci, entry, &holders, &left);
        if (!left)
            break;
        rc = 1;
        if (left < before)
            efs_wait_moved(&wait, efs_wait_now_ms());
        before = left;
        if (end && efs_wait_now_ms() >= end) {
            rc = EFS_ERR_BUSY;
            break;
        }
        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, &holders, end);
        if (slept != EFS_OK) {
            rc = slept;
            break;
        }
    }
    efs_wait_end(&wait, &holders);
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}

int put_win_wait_ci_open(efs_ino_t ino, uint32_t ci, unsigned max_ms)
{
    return put_win_wait_ci_mark(ino, ci, put_win_mark(), max_ms);
}

int put_win_opened_since(efs_ino_t ino, uint32_t ci, uint64_t mark)
{
    pthread_mutex_lock(&put_win_mu);
    const int since = put_win_last[put_win_bucket(ino, ci)] > mark;
    pthread_mutex_unlock(&put_win_mu);
    return since;
}

int put_win_open_in(efs_ino_t ino, uint32_t ci0, uint32_t ci_last)
{
    int open = 0;

    if (!__atomic_load_n(&put_win_total, __ATOMIC_ACQUIRE))
        return 0;
    pthread_mutex_lock(&put_win_mu);
    for (const struct put_win *w = put_wins; w && !open; w = w->next)
        open = w->ino == ino && w->ci >= ci0 && w->ci <= ci_last;
    pthread_mutex_unlock(&put_win_mu);
    return open;
}

/* K249: the PUT of snapshot seq of (ino, ci) returned OK: its record, if it made one, is marked (dcache_put_now). */
void put_win_marked(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win *w = put_wins; w; w = w->next)
        if (w->ino == ino && w->ci == ci && w->seq == seq)
            w->marked = 1;
    if (__atomic_load_n(&put_win_mark_waiters, __ATOMIC_RELAXED)) /* every upload of the mount marks; only a mark waiter needs the wake */
        efs_cv_broadcast(&put_win_cv);
    pthread_mutex_unlock(&put_win_mu);
}

/* K481: during placement check for a flush owning or awaiting this PUT.
 * Publish and wake only once the snapshot's owner has finished. */
int put_win_quota(efs_ino_t ino, uint32_t ci, uint64_t seq, int final)
{
    int waiting = 0;
    if (!seq) return 0;
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win *w = put_wins; w; w = w->next) {
        if (w->ino != ino || w->ci != ci || w->seq != seq || w->marked || w->quota)
            continue;
        waiting |= w->waiters != 0 || (!final && w->owned);
        if (final)
            w->quota = 1;
    }
    if (final && waiting)
        efs_cv_broadcast(&put_win_cv);
    pthread_mutex_unlock(&put_win_mu);
    return waiting;
}

/* K249: the stored chunk's mark. Waits only for the window of the PUT that carries snapshot seq (the one whose record
 * wrote object_seq) until that PUT has returned: from its record to its mark it makes no RPC (put_window.h). A later
 * taker's window neither holds it nor renews it. No bound of its own: in a wait scope the scope's rule, else the
 * caller's RPC deadline; behind an uploader without a scope (no record) its B starts at its own begin, not at the
 * scope's stall (progress.h, "Waits in series"). 0 none open, 1 waited, else the wait's error. */
int put_win_wait_marked(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    struct efs_wait wait;
    struct efs_progress holders;
    int rc = 0;

    pthread_mutex_lock(&put_win_mu);
    efs_wait_begin(&wait);
    efs_progress_set(&holders, &put_win_cv);
    for (;;) {
        struct put_win *w = put_wins;
        while (w && !(w->ino == ino && w->ci == ci && w->seq == seq && !w->marked))
            w = w->next;
        if (!w)
            break;
        if (w->quota) {
            rc = EFS_ERR_QUOTA;
            break;
        }
        rc = 1;
        efs_progress_set(&holders, &put_win_cv);
        if (w->watch.rec)
            efs_progress_merge(&holders, w->watch.rec, &put_win_cv);
        else /* no record, so no event: a stall before this wait says nothing of it ("Waits in series") */
            wait.from_ms = wait.since_ms;
        w->waiters++;
        __atomic_add_fetch(&put_win_mark_waiters, 1, __ATOMIC_RELAXED);
        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, &holders, 0);
        __atomic_sub_fetch(&put_win_mark_waiters, 1, __ATOMIC_RELAXED);
        /* The owner may have closed and unlinked the window before we
         * regained the mutex. Keep its terminal result through that close. */
        int quota = w->quota && !w->marked;
        if (!--w->waiters && w->closed)
            free(w);
        if (quota && (slept == EFS_OK || slept == EFS_ERR_BUSY)) {
            rc = EFS_ERR_QUOTA;
            break;
        }
        if (slept != EFS_OK) {
            rc = slept;
            break;
        }
    }
    efs_wait_end(&wait, &holders);
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}

/* The further round's wait for a chunk another flusher holds: the same wait. The caller sends the chunk round again
 * after it, so the round looks again at whether the chunk is stored (K249 (a)). */
int put_win_wait_ci(efs_ino_t ino, uint32_t ci, unsigned max_ms)
{
    return put_win_wait_ci_open(ino, ci, max_ms);
}

/* K249: the flushes of fsync()/close() running now, each a record on its caller's stack (put_window.h). Under
 * put_win_mu. */
static struct put_win_flush *put_win_flushes;
int put_win_test_nomem;
enum { PWF_USED = 1, PWF_SET = 2, PWF_PENDING = 4 };

static void *put_win_flush_alloc(size_t n)
{
    if (put_win_test_nomem) {
        put_win_test_nomem = 0;
        return NULL;
    }
    return calloc(1, n);
}

static uint32_t put_win_flush_hash(uint32_t ci, uint32_t cap)
{
    return (uint32_t)(((uint64_t)ci * 0x9E3779B97F4A7C15ull) >> 32) & (cap - 1);
}

/* The slot of ci in the record's table, or -1 when it holds no entry for ci. */
static int64_t put_win_flush_find(const struct put_win_flush *r, uint32_t ci)
{
    if (!r->cap)
        return -1;
    for (uint32_t i = put_win_flush_hash(ci, r->cap);; i = (i + 1) & (r->cap - 1)) {
        if (!(r->flag[i] & PWF_USED))
            return -1;
        if (r->key[i] == ci)
            return i;
    }
}

/* The slot of ci, made if absent; -1 and r->nomem when the table cannot grow. Load at most one half. */
static int64_t put_win_flush_slot(struct put_win_flush *r, uint32_t ci)
{
    int64_t at = put_win_flush_find(r, ci);
    if (at >= 0)
        return at;
    if ((uint64_t)(r->used + 1) * 2 > r->cap) {
        uint32_t ncap = r->cap ? r->cap * 2 : 16;
        uint32_t *key = ncap > r->cap ? put_win_flush_alloc((size_t)ncap * sizeof(*key)) : NULL;
        uint8_t *flag = key ? put_win_flush_alloc(ncap) : NULL;
        if (!flag) {
            free(key);
            r->nomem = 1;
            return -1;
        }
        for (uint32_t i = 0; i < r->cap; i++) {
            if (!(r->flag[i] & PWF_USED))
                continue;
            uint32_t j = put_win_flush_hash(r->key[i], ncap);
            while (flag[j] & PWF_USED)
                j = (j + 1) & (ncap - 1);
            key[j] = r->key[i];
            flag[j] = r->flag[i];
        }
        free(r->key);
        free(r->flag);
        r->key = key;
        r->flag = flag;
        r->cap = ncap;
    }
    uint32_t i = put_win_flush_hash(ci, r->cap);
    while (r->flag[i] & PWF_USED)
        i = (i + 1) & (r->cap - 1);
    r->key[i] = ci;
    r->flag[i] = PWF_USED;
    r->used++;
    return i;
}

static void put_win_flush_add_locked(struct put_win_flush *r, uint32_t ci)
{
    int64_t at = put_win_flush_slot(r, ci);
    if (at >= 0)
        r->flag[at] |= PWF_SET;
}

/* ci, in the set and not already waiting, waits to be sent again. */
static void put_win_flush_queue_locked(struct put_win_flush *r, uint32_t ci)
{
    int64_t at = put_win_flush_find(r, ci);
    if (at < 0 || (r->flag[at] & (PWF_SET | PWF_PENDING)) != PWF_SET)
        return;
    if (r->nfailed == r->capfailed) {
        uint32_t ncap = r->capfailed ? r->capfailed * 2 : 8;
        uint32_t *g = ncap > r->capfailed && !put_win_test_nomem ?
            realloc(r->failed, (size_t)ncap * sizeof(*g)) : NULL;
        put_win_test_nomem = 0;
        if (!g) {
            r->nomem = 1;
            return;
        }
        r->failed = g;
        r->capfailed = ncap;
    }
    r->failed[r->nfailed++] = ci;
    r->flag[at] |= PWF_PENDING;
}

void put_win_flush_begin(struct put_win_flush *r, efs_ino_t ino)
{
    memset(r, 0, sizeof(*r));
    r->ino = ino;
    r->capturing = 1;
    pthread_mutex_lock(&put_win_mu);
    r->next = put_win_flushes;
    put_win_flushes = r;
    pthread_mutex_unlock(&put_win_mu);
}

void put_win_flush_add(struct put_win_flush *r, uint32_t ci)
{
    pthread_mutex_lock(&put_win_mu);
    put_win_flush_add_locked(r, ci);
    pthread_mutex_unlock(&put_win_mu);
}

void put_win_flush_add_windows(struct put_win_flush *r)
{
    pthread_mutex_lock(&put_win_mu);
    for (const struct put_win *w = put_wins; w; w = w->next)
        if (w->ino == r->ino)
            put_win_flush_add_locked(r, w->ci);
    pthread_mutex_unlock(&put_win_mu);
}

int put_win_flush_captured(struct put_win_flush *r)
{
    pthread_mutex_lock(&put_win_mu);
    r->capturing = 0;
    int rc = r->nomem ? EFS_ERR_NOMEM : EFS_OK;
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}

void put_win_flush_end(struct put_win_flush *r)
{
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win_flush **at = &put_win_flushes; *at; at = &(*at)->next)
        if (*at == r) {
            *at = r->next;
            break;
        }
    pthread_mutex_unlock(&put_win_mu);
    free(r->key);
    free(r->flag);
    free(r->failed);
}

int put_win_flush_keys(struct put_win_flush *r, uint32_t **out)
{
    int n = 0;
    pthread_mutex_lock(&put_win_mu);
    uint32_t *cis = r->used ? put_win_flush_alloc((size_t)r->used * sizeof(*cis)) : NULL;
    for (uint32_t i = 0; cis && i < r->cap; i++)
        if (r->flag[i] & PWF_SET)
            cis[n++] = r->key[i];
    int rc = r->used && !cis ? EFS_ERR_NOMEM : n;
    pthread_mutex_unlock(&put_win_mu);
    *out = cis;
    return rc;
}

int put_win_flush_next(struct put_win_flush *r, uint32_t *ci)
{
    pthread_mutex_lock(&put_win_mu);
    int rc = r->nomem ? EFS_ERR_NOMEM : r->nfailed ? 1 : 0;
    if (rc == 1) {
        *ci = r->failed[--r->nfailed];
        r->flag[put_win_flush_find(r, *ci)] &= (uint8_t)~PWF_PENDING;
    }
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}

void put_win_flush_again(struct put_win_flush *r, uint32_t ci)
{
    pthread_mutex_lock(&put_win_mu);
    put_win_flush_queue_locked(r, ci);
    pthread_mutex_unlock(&put_win_mu);
}

void put_win_flush_done(struct put_win_flush *r, uint32_t ci)
{
    pthread_mutex_lock(&put_win_mu);
    int64_t at = put_win_flush_find(r, ci);
    if (at >= 0)
        r->flag[at] &= (uint8_t)~PWF_SET;
    pthread_mutex_unlock(&put_win_mu);
}

void put_win_failed(efs_ino_t ino, uint32_t ci)
{
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win_flush *r = put_win_flushes; r; r = r->next) {
        if (r->ino != ino)
            continue;
        if (r->capturing)
            put_win_flush_add_locked(r, ci);
        put_win_flush_queue_locked(r, ci);
    }
    pthread_mutex_unlock(&put_win_mu);
}
