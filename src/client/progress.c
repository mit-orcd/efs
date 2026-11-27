/* Waits that end on lack of progress; contract in progress.h. */
#include "progress.h"

#include "efs/network.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define QLOCK_REPORT_MS 1000u
#define CV_MADE 0x45465343u

static __thread struct efs_wait_scope *t_scope;
static __thread unsigned t_qlocks;

/* The open steps of every record. Steps bracket RPCs, so one lock will do. */
static pthread_mutex_t step_mu = PTHREAD_MUTEX_INITIALIZER;
/* Cancel state of every record. Order: a waiter's mutex, then cancel_mu; a
 * canceller does not hold cancel_mu while it takes the waiter's. */
static pthread_mutex_t cancel_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cancel_done = PTHREAD_COND_INITIALIZER;

static void require(int ok, const char *broken)
{
    if (ok)
        return;
    fprintf(stderr, "progress-contract broken: %s\n", broken);
    abort();
}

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

int efs_cv_init(struct efs_cv *c)
{
    pthread_condattr_t attr;
    c->made = 0;
    if (pthread_condattr_init(&attr))
        return EFS_ERR_IO;
    int rc = 0;
#ifndef __APPLE__
    rc = pthread_condattr_setclock(&attr, CLOCK_MONOTONIC);
#endif
    if (!rc)
        rc = pthread_cond_init(&c->cv, &attr);
    pthread_condattr_destroy(&attr);
    if (rc)
        return EFS_ERR_IO;
    c->made = CV_MADE;
    return EFS_OK;
}

/* step_mu held. The end is stored after the bound and read before it. */
static void step_publish(struct efs_progress *rec)
{
    uint64_t end = 0, bound = 0;
    for (struct efs_step *s = rec->steps; s; s = s->next)
        if (s->end_ms > end) {
            end = s->end_ms;
            bound = s->bound_ms;
        }
    store(&rec->step_bound_ms, bound);
    store(&rec->step_end_ms, end);
}

/* Open s on rec, or move its end if it is open already. */
static void step_set(struct efs_step *s, struct efs_progress *rec,
                     uint64_t end, uint64_t bound)
{
    pthread_mutex_lock(&step_mu);
    s->end_ms = end;
    s->bound_ms = bound;
    if (!s->rec) {
        s->rec = rec;
        s->next = rec->steps;
        rec->steps = s;
    }
    step_publish(s->rec);
    pthread_mutex_unlock(&step_mu);
}

static void step_drop(struct efs_step *s)
{
    if (!s->rec)
        return;
    pthread_mutex_lock(&step_mu);
    struct efs_step **at = &s->rec->steps;
    while (*at && *at != s)
        at = &(*at)->next;
    require(*at == s, "a step ended that its record does not have");
    *at = s->next;
    step_publish(s->rec);
    pthread_mutex_unlock(&step_mu);
    s->rec = NULL;
}

static void scope_install(struct efs_wait_scope *s, uint64_t absolute_ms)
{
    if (s->prev && s->prev->absolute_ms &&
        (!absolute_ms || s->prev->absolute_ms < absolute_ms))
        absolute_ms = s->prev->absolute_ms;
    s->absolute_ms = absolute_ms;
    s->qlocks = t_qlocks;
    t_scope = s;
}

void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t absolute_ms)
{
    memset(s, 0, sizeof(*s));
    s->prev = t_scope;
    s->rec = s->prev ? s->prev->rec : &s->own;
    s->borrowed = s->prev ? s->prev->borrowed : 0;
    scope_install(s, absolute_ms);
}

void efs_wait_scope_join(struct efs_wait_scope *s, struct efs_progress *rec,
                         uint64_t absolute_ms)
{
    memset(s, 0, sizeof(*s));
    require(!t_scope || t_scope->rec == rec,
            "a job joined on a thread that is in another operation's scope");
    if (!rec)
        return;
    s->prev = t_scope;
    s->rec = rec;
    s->joined = 1;
    s->borrowed = s->prev ? s->prev->borrowed : 1;
    __atomic_add_fetch(&rec->joined, 1, __ATOMIC_ACQ_REL);
    scope_install(s, absolute_ms);
}

void efs_wait_scope_leave(struct efs_wait_scope *s)
{
    if (!s->rec)
        return;
    require(t_scope == s, "a scope left out of order or on another thread");
    require(t_qlocks <= s->qlocks, "a scope left holding a lock");
    if (s->joined) {
        __atomic_sub_fetch(&s->rec->joined, 1, __ATOMIC_ACQ_REL);
    } else if (s->rec == &s->own) {
        require(!__atomic_load_n(&s->own.joined, __ATOMIC_ACQUIRE),
                "a record left while a job has joined it");
        pthread_mutex_lock(&step_mu);
        require(!s->own.steps, "a record left with an open step or wait");
        pthread_mutex_unlock(&step_mu);
        pthread_mutex_lock(&cancel_mu);
        require(!s->own.waking, "a record left while it is being cancelled");
        pthread_mutex_unlock(&cancel_mu);
    }
    t_scope = s->prev;
}

struct efs_wait_scope *efs_wait_current(void)
{
    return t_scope;
}

struct efs_progress *efs_wait_record(void)
{
    return t_scope ? t_scope->rec : NULL;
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

void efs_step_begin(struct efs_step *s, uint64_t bound_ms)
{
    s->rec = NULL;
    if (t_scope)
        step_set(s, t_scope->rec, efs_wait_now_ms() + bound_ms, bound_ms);
}

void efs_step_progress(struct efs_step *s)
{
    /* Stamp first: a waiter that sees the step gone must see the event. */
    if (s->rec)
        raise_to(&s->rec->event_ms, efs_wait_now_ms());
    step_drop(s);
}

void efs_step_end(struct efs_step *s)
{
    step_drop(s);
}

void efs_progress_merge(struct efs_progress *into,
                        const struct efs_progress *from)
{
    uint64_t end = load(&from->step_end_ms);
    uint64_t bound = load(&from->step_bound_ms);
    if (end > load(&into->step_end_ms)) {
        store(&into->step_bound_ms, bound);
        store(&into->step_end_ms, end);
    }
    raise_to(&into->event_ms, load(&from->event_ms));
}

void efs_wait_begin(struct efs_wait *w)
{
    memset(w, 0, sizeof(*w));
    w->since_ms = efs_wait_now_ms();
}

void efs_wait_moved(struct efs_wait *w, uint64_t at_ms)
{
    if (at_ms > w->seen_ms) {
        w->seen_ms = at_ms;
        w->step_used_ms = 0;
        w->step_bound_ms = 0;
    }
}

uint64_t efs_wait_until(struct efs_wait *w, const struct efs_progress *source)
{
    uint64_t deadline = efs_net_deadline_ms();
    if (!t_scope)
        return deadline;
    struct efs_progress *self = t_scope->rec;
    uint64_t event = 0, end = 0, bound = 0;
    if (source) {
        /* The step before the event: efs_step_progress writes them the other
         * way round. */
        end = load(&source->step_end_ms);
        bound = load(&source->step_bound_ms);
        event = load(&source->event_ms);
    }
    efs_wait_moved(w, event);
    if (source && source != self) {
        raise_to(&self->event_ms, event);
        if (end)
            step_set(&w->behind, self, end, bound);
        else
            step_drop(&w->behind);
    }
    uint64_t until = (w->seen_ms > w->since_ms ? w->seen_ms : w->since_ms) +
                     EFS_WAIT_B_MS;
    if (end > until && !w->step_used_ms) {
        w->step_used_ms = end;
        w->step_bound_ms = bound;
    }
    /* While the source is in a step, up to the one end counted. */
    uint64_t counted = end < w->step_used_ms ? end : w->step_used_ms;
    if (counted > until)
        until = counted;
    if (t_scope->absolute_ms && t_scope->absolute_ms < until)
        until = t_scope->absolute_ms;
    if (deadline && deadline < until)
        until = deadline;
    return until;
}

/* The record whose cancel this thread's sleeps answer to. */
static struct efs_progress *own_record(void)
{
    return t_scope && !t_scope->borrowed ? t_scope->rec : NULL;
}

int efs_wait_cond(struct efs_wait *w, struct efs_cv *c, pthread_mutex_t *mu,
                  const struct efs_progress *source, uint64_t wake_ms)
{
    require(c->made == CV_MADE, "a wait on a condition efs_cv_init did not make");
    uint64_t until = efs_wait_until(w, source);
    if (until && efs_wait_now_ms() >= until)
        return EFS_ERR_BUSY;
    if (wake_ms && (!until || wake_ms < until))
        until = wake_ms;
    struct efs_progress *own = own_record();
    if (own) {
        pthread_mutex_lock(&cancel_mu);
        int cancelled = own->cancelled;
        if (!cancelled) {
            own->wake_cv = &c->cv;
            own->wake_mu = mu;
        }
        pthread_mutex_unlock(&cancel_mu);
        if (cancelled)
            return EFS_ERR_BUSY;
    }
    int rc = efs_wait_sleep(&c->cv, mu, until);
    if (own) {
        pthread_mutex_lock(&cancel_mu);
        own->wake_cv = NULL;
        int waking = own->waking;
        if (waking) {
            /* The canceller needs mu before it is done with mu and c. */
            pthread_mutex_unlock(mu);
            while (own->waking)
                pthread_cond_wait(&cancel_done, &cancel_mu);
        }
        pthread_mutex_unlock(&cancel_mu);
        if (waking)
            pthread_mutex_lock(mu);
    }
    return rc && rc != ETIMEDOUT ? EFS_ERR_IO : EFS_OK;
}

void efs_wait_end(struct efs_wait *w, const struct efs_progress *source)
{
    if (t_scope && source && source != t_scope->rec)
        raise_to(&t_scope->rec->event_ms, load(&source->event_ms));
    step_drop(&w->behind);
}

void efs_wait_cancel(struct efs_progress *rec)
{
    pthread_mutex_lock(&cancel_mu);
    __atomic_store_n(&rec->cancelled, 1, __ATOMIC_RELEASE);
    pthread_cond_t *cv = rec->wake_cv;
    pthread_mutex_t *mu = rec->wake_mu;
    if (rec->waking)
        cv = NULL; /* another canceller is waking it */
    if (cv)
        rec->waking = 1;
    pthread_mutex_unlock(&cancel_mu);
    if (!cv)
        return;
    /* Under mu, so the waiter is asleep: it held mu from before it let a
     * canceller see this sleep. */
    pthread_mutex_lock(mu);
    pthread_cond_broadcast(cv);
    pthread_mutex_unlock(mu);
    pthread_mutex_lock(&cancel_mu);
    rec->waking = 0;
    pthread_cond_broadcast(&cancel_done);
    pthread_mutex_unlock(&cancel_mu);
}

int efs_wait_cancelled(void)
{
    struct efs_progress *own = own_record();
    return own && __atomic_load_n(&own->cancelled, __ATOMIC_ACQUIRE);
}

/* On the waiter's stack, in the queue under l->mu. */
struct efs_qlock_waiter {
    struct efs_qlock_waiter *next;
    uint64_t moved_ms; /* the last release while queued */
    uint64_t event_ms; /* those releasers' last real event */
};

int efs_qlock_init(struct efs_qlock *l)
{
    memset(l, 0, sizeof(*l));
    if (pthread_mutex_init(&l->mu, NULL))
        return EFS_ERR_IO;
    if (efs_cv_init(&l->cv) != EFS_OK) {
        pthread_mutex_destroy(&l->mu);
        return EFS_ERR_IO;
    }
    return EFS_OK;
}

/* l->mu held. */
static void qlock_take(struct efs_qlock *l, uint64_t ino, const char *op)
{
    l->held = 1;
    l->owner = pthread_self();
    l->holder = t_scope ? t_scope->rec : NULL;
    l->holder_ino = ino;
    l->holder_op = op;
    l->held_since_ms = efs_wait_now_ms();
    t_qlocks++;
}

/* l->mu held. What this waiter follows: the holder's record, and what the
 * releasers it queued behind had reached. A release itself is not an event. */
static void qlock_source(const struct efs_qlock *l,
                         const struct efs_qlock_waiter *me,
                         struct efs_progress *out)
{
    memset(out, 0, sizeof(*out));
    if (l->held && l->holder)
        efs_progress_merge(out, l->holder);
    if (me->event_ms > out->event_ms)
        out->event_ms = me->event_ms;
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
    struct efs_qlock_waiter me = { NULL, 0, 0 };
    if (l->tail)
        l->tail->next = &me;
    else
        l->head = &me;
    l->tail = &me;
    struct efs_wait w;
    efs_wait_begin(&w);
    struct efs_progress source;
    int rc = EFS_OK, reported = 0;
    while (l->held || l->head != &me) {
        qlock_source(l, &me, &source);
        efs_wait_moved(&w, me.moved_ms);
        uint64_t report_at = w.since_ms + QLOCK_REPORT_MS;
        if (!reported && efs_wait_now_ms() >= report_at) {
            reported = 1;
            qlock_report(l, 0, ino, &w, &source);
        }
        rc = efs_wait_cond(&w, &l->cv, &l->mu, &source,
                           reported ? 0 : report_at);
        if (rc != EFS_OK) {
            if (!efs_wait_cancelled())
                qlock_report(l, 1, ino, &w, &source);
            break;
        }
    }
    qlock_source(l, &me, &source); /* before this record can be the holder's */
    efs_wait_end(&w, &source);
    qlock_unqueue(l, &me);
    if (rc == EFS_OK)
        qlock_take(l, ino, op);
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
    require(l->held && pthread_equal(l->owner, pthread_self()),
            "a lock released by a thread that does not hold it");
    uint64_t event = l->holder ? load(&l->holder->event_ms) : 0;
    uint64_t now = efs_wait_now_ms();
    for (struct efs_qlock_waiter *q = l->head; q; q = q->next) {
        q->moved_ms = now;
        if (event > q->event_ms)
            q->event_ms = event;
    }
    l->held = 0;
    l->holder = NULL;
    t_qlocks--;
    if (l->head)
        pthread_cond_broadcast(&l->cv.cv);
    pthread_mutex_unlock(&l->mu);
}
