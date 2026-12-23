#include "rw_span.h"
#include "efs/network.h"

#include <pthread.h>

/* Lost rounds after which a read() holds new writes of its chunks: the third round cannot be lost. */
#define RW_FREE_ROUNDS 2

static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;
static struct efs_cv g_cv = EFS_CV_INIT;
/* shortcut: two lists walked under one mutex; there are at most as many entries as FUSE workers. Hash by inode if a
 * profile shows the walk. */
static struct efs_rw_span *g_writers, *g_readers;
static uint64_t g_order;
static unsigned g_waiting; /* sleepers: with none, a write() takes only g_mu */

static int overlap(const struct efs_rw_span *a, const struct efs_rw_span *b)
{
    return a->ino == b->ino && a->lo <= b->hi && b->lo <= a->hi;
}

/* followed: others may wait for s, so its owner's progress is theirs (a write, or a read that holds writes). */
static void span_add(struct efs_rw_span **list, struct efs_rw_span *s, int followed)
{
    s->order = ++g_order;
    s->watch = (struct efs_watch){0};
    s->rec = followed ? efs_wait_record() : NULL; /* NULL outside a wait scope: nothing of the owner to follow */
    s->next = *list;
    *list = s;
}

static void span_drop(struct efs_rw_span **list, struct efs_rw_span *s)
{
    while (*list != s)
        list = &(*list)->next;
    *list = s->next;
    efs_watch_drop(&s->watch);
    if (g_waiting)
        efs_cv_broadcast(&g_cv);
}

/* g_mu held. Waits for the spans of list that overlap s: the holding ones, or the ones older than s. The wait
 * lasts as long as one of them makes progress (D64). */
static int span_wait(struct efs_rw_span *const *list, const struct efs_rw_span *s, int holders)
{
    struct efs_wait w;
    int rc = EFS_OK, busy;

    efs_wait_begin(&w);
    for (;;) {
        struct efs_progress theirs;
        efs_progress_set(&theirs, &g_cv);
        busy = 0;
        for (struct efs_rw_span *x = *list; x; x = x->next) {
            if (!overlap(x, s) || !(holders ? x->hold : x->order < s->order))
                continue;
            busy = 1;
            if (x->rec && !x->watch.rec) /* set by the first waiter; the owner drops it under g_mu */
                efs_watch_set(&x->watch, x->rec, &g_cv);
            if (x->watch.rec)
                efs_progress_merge(&theirs, x->watch.rec, &g_cv);
        }
        if (!busy || rc != EFS_OK)
            break;
        g_waiting++;
        rc = efs_wait_cond(&w, &g_cv, &g_mu, &theirs, 0);
        g_waiting--;
    }
    efs_wait_end(&w, NULL);
    return busy ? rc : EFS_OK;
}

int efs_rw_write_begin(struct efs_rw_span *w, efs_ino_t ino, uint32_t lo, uint32_t hi)
{
    *w = (struct efs_rw_span){.ino = ino, .lo = lo, .hi = hi};
    pthread_mutex_lock(&g_mu);
    int rc = span_wait(&g_readers, w, 1);
    if (rc == EFS_OK) {
        span_add(&g_writers, w, 1);
        for (struct efs_rw_span *r = g_readers; r; r = r->next)
            if (overlap(r, w))
                r->moved = 1;
    }
    pthread_mutex_unlock(&g_mu);
    return rc;
}

void efs_rw_write_end(struct efs_rw_span *w)
{
    pthread_mutex_lock(&g_mu);
    span_drop(&g_writers, w);
    pthread_mutex_unlock(&g_mu);
}

int efs_rw_writing(efs_ino_t ino)
{
    int writing = 0;
    pthread_mutex_lock(&g_mu);
    for (const struct efs_rw_span *w = g_writers; w && !writing; w = w->next)
        writing = w->ino == ino;
    pthread_mutex_unlock(&g_mu);
    return writing;
}

/* Registers first, so a write that begins from here on marks r; then waits for the writes already running. */
static int rw_read_begin(struct efs_rw_span *r, int hold)
{
    pthread_mutex_lock(&g_mu);
    r->moved = 0;
    r->hold = hold;
    span_add(&g_readers, r, hold);
    int rc = span_wait(&g_writers, r, 0);
    if (rc != EFS_OK)
        span_drop(&g_readers, r);
    pthread_mutex_unlock(&g_mu);
    return rc;
}

static int rw_read_end(struct efs_rw_span *r)
{
    pthread_mutex_lock(&g_mu);
    int moved = r->moved;
    span_drop(&g_readers, r);
    pthread_mutex_unlock(&g_mu);
    return moved;
}

int efs_rw_read(efs_ino_t ino, uint32_t chunk_size, uint64_t offset, size_t size, char *buf, size_t *got,
                efs_rw_read_fn read)
{
    if (!chunk_size || !size || offset / chunk_size == (offset + size - 1) / chunk_size)
        return read(ino, offset, size, buf, got);
    struct efs_rw_span r = {.ino = ino, .lo = (uint32_t)(offset / chunk_size),
                            .hi = (uint32_t)((offset + size - 1) / chunk_size)};
    int rc;
    for (int round = 0;; round++) {
        /* A scope only where one is needed: to wait without a timer (D64), and, for a read that holds writes, so
         * that they can follow its progress. follow_only: the read's RPCs keep their bounds. */
        int hold = round >= RW_FREE_ROUNDS;
        struct efs_wait_scope scope;
        efs_wait_scope_enter(&scope, efs_net_deadline_ms());
        scope.follow_only = 1;
        rc = rw_read_begin(&r, hold);
        if (rc != EFS_OK) {
            efs_wait_scope_leave(&scope);
            *got = 0;
            return EFS_ERR_NO_QUORUM;
        }
        if (!hold)
            efs_wait_scope_leave(&scope);
        rc = read(ino, offset, size, buf, got);
        int moved = rw_read_end(&r);
        if (hold)
            efs_wait_scope_leave(&scope);
        if (!moved || rc != EFS_OK)
            break;
    }
    return rc;
}
