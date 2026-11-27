/* Waits that end on lack of progress; contract in progress.h. */
#include "progress.h"

#include "efs/network.h"

#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#define QLOCK_REPORT_MS 1000u

static __thread struct efs_wait_scope *t_scope;

static uint64_t load(const uint64_t *p)
{
    return __atomic_load_n(p, __ATOMIC_ACQUIRE);
}

static void store(uint64_t *p, uint64_t v)
{
    __atomic_store_n(p, v, __ATOMIC_RELEASE);
}

static void raise_to(uint64_t *p, uint64_t v)
{
    uint64_t old = load(p);
    while (old < v &&
           !__atomic_compare_exchange_n(p, &old, v, 0, __ATOMIC_ACQ_REL,
                                        __ATOMIC_ACQUIRE))
        ;
}

#ifndef EFS_WAIT_HOOKS
uint64_t efs_wait_now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until_ms)
{
    if (!until_ms)
        return pthread_cond_wait(cv, mu);
#ifdef __APPLE__ /* unit tests only: no condition clock there */
    uint64_t now = efs_wait_now_ms();
    until_ms = until_ms > now ? until_ms - now : 0;
#endif
    struct timespec at = { (time_t)(until_ms / 1000u),
                           (long)(until_ms % 1000u) * 1000000L };
#ifdef __APPLE__
    return pthread_cond_timedwait_relative_np(cv, mu, &at);
#else
    return pthread_cond_timedwait(cv, mu, &at);
#endif
}
#endif

int efs_wait_cond_init(pthread_cond_t *cv)
{
    pthread_condattr_t attr;
    if (pthread_condattr_init(&attr))
        return EFS_ERR_IO;
    int rc = 0;
#ifndef __APPLE__
    rc = pthread_condattr_setclock(&attr, CLOCK_MONOTONIC);
#endif
    if (!rc)
        rc = pthread_cond_init(cv, &attr);
    pthread_condattr_destroy(&attr);
    return rc ? EFS_ERR_IO : EFS_OK;
}

void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t absolute_ms)
{
    memset(s, 0, sizeof(*s));
    s->prev = t_scope;
    s->rec = s->prev ? s->prev->rec : &s->own;
    if (s->prev && s->prev->absolute_ms &&
        (!absolute_ms || s->prev->absolute_ms < absolute_ms))
        absolute_ms = s->prev->absolute_ms;
    s->absolute_ms = absolute_ms;
    t_scope = s;
}

void efs_wait_scope_leave(struct efs_wait_scope *s)
{
    t_scope = s->prev;
}

struct efs_wait_scope *efs_wait_current(void)
{
    return t_scope;
}

int efs_client_rpc_bounded(void)
{
    return t_scope || efs_net_deadline_ms() != 0;
}

void efs_wait_event(void)
{
    if (t_scope)
        raise_to(&t_scope->rec->event_ms, efs_wait_now_ms());
}

struct efs_step efs_step_begin(uint64_t bound_ms)
{
    struct efs_step previous = { 0, 0 };
    if (!t_scope)
        return previous;
    previous.end_ms = load(&t_scope->rec->step_end_ms);
    previous.bound_ms = load(&t_scope->rec->step_bound_ms);
    store(&t_scope->rec->step_bound_ms, bound_ms);
    store(&t_scope->rec->step_end_ms, efs_wait_now_ms() + bound_ms);
    return previous;
}

void efs_step_end(struct efs_step previous)
{
    if (!t_scope)
        return;
    store(&t_scope->rec->step_end_ms, previous.end_ms);
    store(&t_scope->rec->step_bound_ms, previous.bound_ms);
}

void efs_wait_begin(struct efs_wait *w)
{
    memset(w, 0, sizeof(*w));
    w->since_ms = efs_wait_now_ms();
}

void efs_wait_end(void)
{
    if (!t_scope)
        return;
    store(&t_scope->rec->behind_end_ms, 0);
    store(&t_scope->rec->behind_bound_ms, 0);
}

uint64_t efs_wait_until(struct efs_wait *w, const struct efs_progress *source)
{
    uint64_t deadline = efs_net_deadline_ms();
    if (!t_scope)
        return deadline;
    struct efs_progress *self = t_scope->rec;
    uint64_t event = 0, end = 0, bound = 0;
    if (source) {
        event = load(&source->event_ms);
        end = load(&source->step_end_ms);
        bound = load(&source->step_bound_ms);
        /* The source may itself wait for something inside a step. */
        if (source != self && load(&source->behind_end_ms) > end) {
            end = load(&source->behind_end_ms);
            bound = load(&source->behind_bound_ms);
        }
    }
    if (event > w->seen_ms) {
        w->seen_ms = event;
        w->step_used_ms = 0;
        w->step_bound_ms = 0;
    }
    if (source && source != self) {
        raise_to(&self->event_ms, event);
        store(&self->behind_bound_ms, bound);
        store(&self->behind_end_ms, end);
    }
    uint64_t until = (w->seen_ms > w->since_ms ? w->seen_ms : w->since_ms) +
                     EFS_WAIT_B_MS;
    if (end > until && (!w->step_used_ms || w->step_used_ms == end)) {
        w->step_used_ms = end;
        w->step_bound_ms = bound;
        until = end;
    }
    if (t_scope->absolute_ms && t_scope->absolute_ms < until)
        until = t_scope->absolute_ms;
    if (deadline && deadline < until)
        until = deadline;
    return until;
}

static int wait_until_sleep(uint64_t until, pthread_cond_t *cv,
                            pthread_mutex_t *mu, uint64_t wake_ms)
{
    if (until && efs_wait_now_ms() >= until)
        return EFS_ERR_BUSY;
    if (wake_ms && (!until || wake_ms < until))
        until = wake_ms;
    int rc = efs_wait_sleep(cv, mu, until);
    return rc && rc != ETIMEDOUT ? EFS_ERR_IO : EFS_OK;
}

int efs_wait_cond(struct efs_wait *w, pthread_cond_t *cv, pthread_mutex_t *mu,
                  const struct efs_progress *source, uint64_t wake_ms)
{
    return wait_until_sleep(efs_wait_until(w, source), cv, mu, wake_ms);
}

struct efs_qlock_waiter {
    struct efs_qlock_waiter *next;
};

int efs_qlock_init(struct efs_qlock *l)
{
    memset(l, 0, sizeof(*l));
    if (pthread_mutex_init(&l->mu, NULL))
        return EFS_ERR_IO;
    if (efs_wait_cond_init(&l->cv) != EFS_OK) {
        pthread_mutex_destroy(&l->mu);
        return EFS_ERR_IO;
    }
    return EFS_OK;
}

/* l->mu held. */
static void qlock_take(struct efs_qlock *l, uint64_t ino, const char *op)
{
    l->held = 1;
    l->holder = t_scope ? t_scope->rec : NULL;
    l->holder_ino = ino;
    l->holder_op = op;
    l->held_since_ms = efs_wait_now_ms();
}

/* l->mu held. The real events this waiter takes over: the holder's record, and
 * what the last releaser had reached. A release itself is not one. */
static void qlock_source(const struct efs_qlock *l, struct efs_progress *out)
{
    memset(out, 0, sizeof(*out));
    if (l->held && l->holder) {
        out->event_ms = load(&l->holder->event_ms);
        out->step_end_ms = load(&l->holder->step_end_ms);
        out->step_bound_ms = load(&l->holder->step_bound_ms);
        out->behind_end_ms = load(&l->holder->behind_end_ms);
        out->behind_bound_ms = load(&l->holder->behind_bound_ms);
    }
    if (l->released_event_ms > out->event_ms)
        out->event_ms = l->released_event_ms;
}

/* l->mu held. The queue moved: that renews this wait only. It never enters the
 * waiter's record, or two operations trading a lock would renew each other. */
static void qlock_moved(const struct efs_qlock *l, struct efs_wait *w)
{
    if (l->released_ms > w->seen_ms) {
        w->seen_ms = l->released_ms;
        w->step_used_ms = 0;
        w->step_bound_ms = 0;
    }
}

/* l->mu held. */
static void qlock_report(const struct efs_qlock *l, int gave_up, uint64_t ino,
                         const struct efs_wait *w,
                         const struct efs_progress *source)
{
    uint64_t now = efs_wait_now_ms();
    uint64_t last = source->event_ms ? source->event_ms :
                    l->held ? l->held_since_ms : now;
    char fields[256];
    snprintf(fields, sizeof(fields), "ino=%llu waited_ms=%llu holder_ino=%llu "
             "holder_op=%s held_ms=%llu progress_ms_ago=%llu step_bound_ms=%llu",
             (unsigned long long)ino,
             (unsigned long long)(now - w->since_ms),
             (unsigned long long)(l->held ? l->holder_ino : 0),
             l->held && l->holder_op ? l->holder_op : "none",
             (unsigned long long)(l->held ? now - l->held_since_ms : 0),
             (unsigned long long)(now - last),
             (unsigned long long)w->step_bound_ms);
    if (gave_up)
        fprintf(stderr, "append-wait-timeout %s\n", fields);
    else
        fprintf(stderr, "append-wait %s\n", fields);
}

/* l->mu held. */
static void qlock_unqueue(struct efs_qlock *l, struct efs_qlock_waiter *me)
{
    struct efs_qlock_waiter **at = &l->head, *prev = NULL;
    while (*at != me) {
        prev = *at;
        at = &prev->next;
    }
    *at = me->next;
    if (l->tail == me)
        l->tail = prev;
}

int efs_qlock_lock(struct efs_qlock *l, uint64_t ino, const char *op)
{
    pthread_mutex_lock(&l->mu);
    if (!l->held && !l->head) {
        qlock_take(l, ino, op);
        pthread_mutex_unlock(&l->mu);
        return EFS_OK;
    }
    struct efs_qlock_waiter me = { NULL };
    if (l->tail)
        l->tail->next = &me;
    else
        l->head = &me;
    l->tail = &me;
    struct efs_wait w;
    efs_wait_begin(&w);
    int rc = EFS_OK, reported = 0;
    while (l->held || l->head != &me) {
        struct efs_progress source;
        qlock_source(l, &source);
        qlock_moved(l, &w);
        uint64_t report_at = w.since_ms + QLOCK_REPORT_MS;
        if (!reported && efs_wait_now_ms() >= report_at) {
            reported = 1;
            qlock_report(l, 0, ino, &w, &source);
        }
        rc = efs_wait_cond(&w, &l->cv, &l->mu, &source,
                           reported ? 0 : report_at);
        if (rc != EFS_OK) {
            qlock_report(l, 1, ino, &w, &source);
            break;
        }
    }
    qlock_unqueue(l, &me);
    if (rc == EFS_OK)
        qlock_take(l, ino, op);
    efs_wait_end();
    pthread_mutex_unlock(&l->mu);
    return rc;
}

int efs_qlock_trylock(struct efs_qlock *l, uint64_t ino, const char *op)
{
    pthread_mutex_lock(&l->mu);
    int rc = l->held || l->head ? EFS_ERR_BUSY : EFS_OK;
    if (rc == EFS_OK)
        qlock_take(l, ino, op);
    pthread_mutex_unlock(&l->mu);
    return rc;
}

void efs_qlock_unlock(struct efs_qlock *l)
{
    pthread_mutex_lock(&l->mu);
    if (l->holder && load(&l->holder->event_ms) > l->released_event_ms)
        l->released_event_ms = load(&l->holder->event_ms);
    l->held = 0;
    l->holder = NULL;
    l->released_ms = efs_wait_now_ms();
    if (l->head)
        pthread_cond_broadcast(&l->cv);
    pthread_mutex_unlock(&l->mu);
}
