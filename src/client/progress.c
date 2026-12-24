/* Waits that end on lack of progress; contract in progress.h. */
#include "progress.h"

#include "efs/network.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define QLOCK_REPORT_MS 1000u
#define CV_MADE EFS_CV_MADE
/* A watch left on a leaving record aborts in fault builds and wherever this is
 * not set to 0 (the unit tests); the Makefile sets 0 for its other builds. */
#ifndef EFS_WATCH_LEAK_ABORT
#define EFS_WATCH_LEAK_ABORT 1
#endif

static __thread struct efs_wait_scope *t_scope;
static __thread unsigned t_qlocks;

/* The open steps, watches, sleepers and cancel state of every record. A leaf:
 * taken with any mutex held, and nothing is taken under it. */
static pthread_mutex_t state_mu = PTHREAD_MUTEX_INITIALIZER;
/* The order in which steps began and closed without progress; under state_mu. */
static uint64_t step_order;

/* One sleep of efs_wait_cond, on the sleeper's stack. */
struct efs_sleeper {
    struct efs_sleeper *next;     /* on the condition */
    struct efs_sleeper *rec_next; /* on its own record, rec */
    struct efs_progress *rec;     /* NULL: no scope */
    const void *tag;              /* a line waiter's, for efs_line_wake */
    pthread_cond_t cv;
    int woken;
    int own;   /* answers rec's cancel */
    /* What of a record's changes concerns it, from its look. Until then, all. */
    int all;
    int relay; /* its source is not rec */
    int held;        /* it sleeps past its plain expiry, kept by a step */
    uint64_t expiry; /* the plain one; 0: it follows no record */
};

enum change { EVENT, STEP, CLOSE };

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

#ifdef EFS_WAIT_HOOKS
uint64_t efs_wait_signals; /* wakes sent, under state_mu */
#endif

/* state_mu held. */
static void sleeper_wake(struct efs_sleeper *s)
{
#ifdef EFS_WAIT_HOOKS
    efs_wait_signals++;
#endif
    s->woken = 1;
    pthread_cond_signal(&s->cv);
}

/* state_mu held. */
static void cv_wake(struct efs_cv *c)
{
    c->gen++;
    for (struct efs_sleeper *s = c->sleepers; s; s = s->next)
        sleeper_wake(s);
}

/* state_mu held. Does someone else read rec: a watch, or another job? */
static int followed(const struct efs_progress *rec)
{
    if (__atomic_load_n(&rec->joined, __ATOMIC_ACQUIRE))
        return 1;
    for (const struct efs_watch *w = rec->watches; w; w = w->next)
        if (!w->passing)
            return 1;
    return 0;
}

/* state_mu held. Must s act on this change of a record watched with its
 * condition? The rules are in progress.h. */
static int concerns(const struct efs_sleeper *s, const struct efs_progress *rec,
                    enum change what)
{
    if (s->all || (s->relay && followed(s->rec)))
        return 1;
    if (s->held) /* any change may end that, or move its plain expiry */
        return 1;
    return what == CLOSE && s->expiry && rec->closed.end_ms >= s->expiry;
}

/* state_mu held. The condition counts the change whether or not it signals: a
 * caller not yet listed reads its source again. */
static void rec_wake(struct efs_progress *rec, enum change what)
{
    for (struct efs_watch *w = rec->watches; w; w = w->next) {
        w->cv->gen++;
        for (struct efs_sleeper *s = w->cv->sleepers; s; s = s->next)
            if (concerns(s, rec, what))
                sleeper_wake(s);
    }
}

/* state_mu held. rec has a new reader: what its relays skipped is wanted. */
static void relays_wake(struct efs_progress *rec)
{
    for (struct efs_sleeper *s = rec->sleepers; s; s = s->rec_next)
        if (s->all || s->relay)
            sleeper_wake(s);
}

/* Whether this raised *p to at. */
static int ms_raise(uint64_t *p, uint64_t at)
{
    uint64_t old = load(p);
    do {
        if (old >= at)
            return 0;
    } while (!__atomic_compare_exchange_n(p, &old, at, 0, __ATOMIC_ACQ_REL,
                                          __ATOMIC_ACQUIRE));
    return 1;
}

/* The later of floor and the operation's last advance. */
static uint64_t advanced_at(const struct efs_progress *rec, uint64_t floor)
{
    uint64_t event = load(&rec->event_ms), moved = load(&rec->moved_ms);
    if (event > floor)
        floor = event;
    return moved > floor ? moved : floor;
}

/* An event: only a rise wakes. */
static void stamp(struct efs_progress *rec, uint64_t at)
{
    if (!ms_raise(&rec->event_ms, at))
        return;
    pthread_mutex_lock(&state_mu);
    rec_wake(rec, EVENT);
    pthread_mutex_unlock(&state_mu);
}

static __thread uint64_t t_request_end;
uint64_t efs_request_end_ms(void)
{
    return t_request_end;
}
void efs_request_end_enter(struct efs_request_end *r)
{
    r->prev = t_request_end;
    r->began = t_request_end ? 0 : efs_wait_now_ms();
    if (!t_request_end)
        t_request_end = efs_wait_now_ms() + EFS_WAIT_B_MS;
}
void efs_request_end_renew(void)
{
    if (t_request_end)
        t_request_end = efs_wait_now_ms() + EFS_WAIT_B_MS;
}
static uint64_t request_long;
uint64_t efs_request_long_count(void)
{
    return __atomic_load_n(&request_long, __ATOMIC_RELAXED);
}
void efs_request_end_leave(struct efs_request_end *r)
{
    if (!r->prev && efs_wait_now_ms() - r->began >= EFS_WAIT_B_MS)
        __atomic_fetch_add(&request_long, 1, __ATOMIC_RELAXED);
    t_request_end = r->prev;
}

#ifndef EFS_WAIT_HOOKS
uint64_t efs_wait_now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

static int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu,
                          uint64_t until_ms)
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

/* A condition on the clock of efs_wait_now_ms. */
static int clock_cond_init(pthread_cond_t *cv)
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

void efs_cv_init(struct efs_cv *c)
{
    c->sleepers = NULL;
    c->gen = 1; /* no wait has seen it */
    c->made = CV_MADE;
}

void efs_cv_broadcast(struct efs_cv *c)
{
    require(c->made == CV_MADE, "a broadcast of a condition efs_cv_init did not make");
    pthread_mutex_lock(&state_mu);
    cv_wake(c);
    pthread_mutex_unlock(&state_mu);
}

/* state_mu held. */
static void watch_link(struct efs_watch *w, struct efs_progress *rec,
                       struct efs_cv *c)
{
    w->rec = rec;
    w->cv = c;
    w->next = rec->watches;
    rec->watches = w;
}

void efs_watch_set(struct efs_watch *w, struct efs_progress *rec,
                   struct efs_cv *c)
{
    require(c->made == CV_MADE, "a watch with a condition efs_cv_init did not make");
    require(!w->rec, "a watch set twice");
    pthread_mutex_lock(&state_mu);
    watch_link(w, rec, c);
    cv_wake(c); /* a source the sleepers have not looked at */
    relays_wake(rec);
    pthread_mutex_unlock(&state_mu);
}

void efs_watch_drop(struct efs_watch *w)
{
    if (!w->rec)
        return;
    pthread_mutex_lock(&state_mu);
    if (w->rec) { /* else its record left meanwhile and unlinked it */
        struct efs_watch **at = &w->rec->watches;
        while (*at && *at != w)
            at = &(*at)->next;
        require(*at == w, "a watch dropped that its record does not have");
        *at = w->next;
        w->rec = NULL;
    }
    pthread_mutex_unlock(&state_mu);
}

/* state_mu held. What a record shows of its open steps: the one that ends last,
 * and the oldest begin among them all. */
static void step_publish(struct efs_progress *rec)
{
    uint64_t end = 0, bound = 0, seq = 0, since = 0;
    for (struct efs_step *s = rec->steps; s; s = s->next) {
        if (s->end_ms > end) {
            end = s->end_ms;
            bound = s->bound_ms;
            seq = s->seq;
        }
        if (!since || s->since < since)
            since = s->since;
    }
    int changed = end != load(&rec->step_end_ms) ||
                  since != load(&rec->step_since);
    store(&rec->step_end_ms, end);
    store(&rec->step_bound_ms, bound);
    store(&rec->step_seq, seq);
    store(&rec->step_since, since);
    if (changed)
        rec_wake(rec, STEP);
}

/* state_mu held. The last close without progress rose: it passes up a chain as
 * an event does. */
static void closed_raise(struct efs_progress *rec, const struct efs_closed *to)
{
    if (to->seq <= rec->closed.seq)
        return;
    rec->closed = *to;
    rec_wake(rec, CLOSE);
}

/* Open s on rec, or move it if it is open already. seq 0: a step beginning now;
 * else the source's step passed on, with its place in the order. */
static void step_set(struct efs_step *s, struct efs_progress *rec, uint64_t end,
                     uint64_t bound, uint64_t seq, uint64_t since)
{
    pthread_mutex_lock(&state_mu);
    if (!seq)
        seq = since = ++step_order;
    s->end_ms = end;
    s->bound_ms = bound;
    s->seq = seq;
    s->since = since;
    if (!s->rec) {
        s->rec = rec;
        s->next = rec->steps;
        rec->steps = s;
    }
    step_publish(s->rec);
    pthread_mutex_unlock(&state_mu);
}

/* closed: the step ended without progress. */
static void step_drop(struct efs_step *s, int closed)
{
    if (!s->rec)
        return;
    struct efs_closed gone = { 0, closed ? efs_wait_now_ms() : 0, s->end_ms,
                               s->bound_ms, s->seq };
    pthread_mutex_lock(&state_mu);
    struct efs_step **at = &s->rec->steps;
    while (*at && *at != s)
        at = &(*at)->next;
    require(*at == s, "a step ended that its record does not have");
    *at = s->next;
    step_publish(s->rec);
    if (closed) {
        gone.seq = ++step_order;
        closed_raise(s->rec, &gone);
    }
    pthread_mutex_unlock(&state_mu);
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

uint64_t efs_wait_scope_end_ms(void)
{
    return t_scope ? t_scope->absolute_ms : 0;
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
    pthread_mutex_lock(&state_mu);
    relays_wake(rec);
    pthread_mutex_unlock(&state_mu);
    scope_install(s, absolute_ms);
}

void efs_wait_scope_leave(struct efs_wait_scope *s)
{
    if (!s->rec)
        return;
    require(t_scope == s, "a scope left out of order or on another thread");
    require(t_qlocks <= s->qlocks, "a scope left holding a lock");
    unsigned leaked = 0;
    const struct efs_watch *first = NULL;
    const struct efs_cv *first_cv = NULL;
    if (s->joined) {
        __atomic_sub_fetch(&s->rec->joined, 1, __ATOMIC_ACQ_REL);
    } else if (s->rec == &s->own) {
        require(!__atomic_load_n(&s->own.joined, __ATOMIC_ACQUIRE),
                "a record left while a job has joined it");
        pthread_mutex_lock(&state_mu);
        require(!s->own.steps, "a record left with an open step or wait");
#if EFS_FAULTS || EFS_WATCH_LEAK_ABORT
        require(!s->own.watches, "a record left while it is watched");
#endif
        /* An abort here would fail every open file and lose buffered writes:
         * unlink, so that the owner's late drop does nothing and a reader of
         * watch.rec finds no record in the dead frame. */
        for (struct efs_watch *w; (w = s->own.watches) != NULL; leaked++) {
            if (!leaked) {
                first = w;
                first_cv = w->cv;
            }
            s->own.watches = w->next;
            w->rec = NULL;
        }
        pthread_mutex_unlock(&state_mu);
    }
    t_scope = s->prev;
    if (leaked)
        fprintf(stderr, "progress-contract broken: a record left while it is "
                "watched, unlinked and continuing (watches=%u first=%p cv=%p)\n",
                leaked, (const void *)first, (const void *)first_cv);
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
    return (t_scope && !t_scope->follow_only) || efs_net_deadline_ms() != 0;
}

void efs_progress_event(struct efs_progress *rec)
{
    stamp(rec, efs_wait_now_ms());
}

void efs_wait_event(void)
{
    if (t_scope)
        stamp(t_scope->rec, efs_wait_now_ms());
}

void efs_step_begin(struct efs_step *s, uint64_t bound_ms)
{
    s->rec = NULL;
    if (t_scope)
        step_set(s, t_scope->rec, efs_wait_now_ms() + bound_ms, bound_ms,
                 0, 0);
}

void efs_step_progress(struct efs_step *s)
{
    /* Stamp first: a waiter that sees the step gone must see the event. */
    if (s->rec)
        stamp(s->rec, efs_wait_now_ms());
    step_drop(s, 0);
}

void efs_step_end(struct efs_step *s)
{
    step_drop(s, 1);
}

/* state_mu held. */
static int watched_with(const struct efs_progress *rec, const struct efs_cv *c)
{
    for (const struct efs_watch *w = rec->watches; w; w = w->next)
        if (w->cv == c && !w->passing)
            return 1;
    return 0;
}

void efs_progress_set(struct efs_progress *set, const struct efs_cv *c)
{
    require(c->made == CV_MADE, "a set for a condition efs_cv_init did not make");
    memset(set, 0, sizeof(*set));
    set->set_cv = c;
}

void efs_progress_merge(struct efs_progress *set,
                        const struct efs_progress *from, const struct efs_cv *c)
{
    pthread_mutex_lock(&state_mu);
    require(c && set->set_cv == c,
            "a merge into a set not made for this condition");
    require(watched_with(from, c),
            "a merge of a record that does not wake the condition");
    uint64_t end = load(&from->step_end_ms);
    if (end > load(&set->step_end_ms)) {
        store(&set->step_end_ms, end);
        store(&set->step_bound_ms, load(&from->step_bound_ms));
        store(&set->step_seq, load(&from->step_seq));
    }
    uint64_t since = load(&from->step_since);
    if (since && (!load(&set->step_since) || since < load(&set->step_since)))
        store(&set->step_since, since);
    if (t_scope && from == t_scope->rec)
        set->of_self = 1;
    closed_raise(set, &from->closed);
    pthread_mutex_unlock(&state_mu);
    stamp(set, load(&from->event_ms));
}

void efs_progress_hand_over(struct efs_progress *slot,
                            const struct efs_progress *from)
{
    pthread_mutex_lock(&state_mu);
    require(!from->steps, "a record handed over inside a step");
    closed_raise(slot, &from->closed);
    pthread_mutex_unlock(&state_mu);
    stamp(slot, load(&from->event_ms));
}

/* K347: when data of an inode was last stored, on this file's own flushers' word or anyone's. shortcut:
 * direct-mapped; inodes that share a slot evict each other, and a waiter then keeps only its holder's progress, as
 * before. Widen it if two busy files are seen to collide. */
#define FILE_STORED_N 1024u
static pthread_mutex_t stored_mu = PTHREAD_MUTEX_INITIALIZER;
static struct { efs_ino_t ino; uint64_t ms; } file_stamps[FILE_STORED_N];

void efs_file_stored(efs_ino_t ino)
{
    uint32_t i = efs_ino_lock_slot(ino, FILE_STORED_N);
    pthread_mutex_lock(&stored_mu);
    file_stamps[i].ino = ino;
    file_stamps[i].ms = efs_wait_now_ms(); /* read under the mutex: never goes back */
    pthread_mutex_unlock(&stored_mu);
}

/* 0: none known. */
static uint64_t file_stored_ms(efs_ino_t ino)
{
    uint32_t i = efs_ino_lock_slot(ino, FILE_STORED_N);
    pthread_mutex_lock(&stored_mu);
    uint64_t ms = file_stamps[i].ino == ino ? file_stamps[i].ms : 0;
    pthread_mutex_unlock(&stored_mu);
    return ms;
}

void efs_wait_killable(int on)
{
    if (t_scope)
        t_scope->rec->killable = on;
}

void efs_wait_begin(struct efs_wait *w)
{
    memset(w, 0, sizeof(*w));
    w->since_ms = w->from_ms = efs_wait_now_ms();
    if (t_scope && !t_scope->follow_only) {
        uint64_t stalled = load(&t_scope->rec->stalled_ms);
        if (stalled && advanced_at(t_scope->rec, stalled) == stalled)
            w->from_ms = stalled;
    }
}

void efs_wait_operation_moved(uint64_t at_ms)
{
    if (t_scope)
        ms_raise(&t_scope->rec->moved_ms, at_ms);
}

void efs_wait_operation_stalled(const struct efs_wait *w)
{
    if (!t_scope || t_scope->follow_only)
        return;
    struct efs_progress *rec = t_scope->rec;
    ms_raise(&rec->stalled_ms, advanced_at(rec, w->from_ms));
}

void efs_wait_moved(struct efs_wait *w, uint64_t at_ms)
{
    if (at_ms > w->seen_ms) {
        w->seen_ms = at_ms;
        w->step_used_ms = 0;
        w->step_used_seq = 0;
        w->step_bound_ms = 0;
        w->step_more = 0;
    }
}

/* What a record shows a waiter, read together. */
struct view {
    uint64_t event, end, bound, seq, since;
    struct efs_closed closed;
};

static void count_step(struct efs_wait *w, const struct view *v)
{
    w->step_used_ms = v->end;
    w->step_used_seq = v->seq;
    w->step_bound_ms = v->bound;
}

static uint64_t look(struct efs_wait *w, const struct efs_progress *source)
{
    uint64_t deadline = efs_net_deadline_ms();
    w->plain_ms = 0;
    if (!t_scope)
        return deadline;
    if (efs_wait_cancelled())
        return 1; /* long past: a cancelled operation's waits are over */
    struct efs_progress *self = t_scope->rec;
    struct view v = { 0 };
    if (source) {
        pthread_mutex_lock(&state_mu);
        v.end = load(&source->step_end_ms);
        v.bound = load(&source->step_bound_ms);
        v.seq = load(&source->step_seq);
        v.since = load(&source->step_since);
        v.closed = source->closed;
        /* After the steps: a step seen gone has stamped its progress. */
        v.event = load(&source->event_ms);
        pthread_mutex_unlock(&state_mu);
    }
    efs_wait_moved(w, v.event);
    if (source && source != self) {
        stamp(self, v.event);
        pthread_mutex_lock(&state_mu);
        closed_raise(self, &v.closed);
        pthread_mutex_unlock(&state_mu);
        if (v.end && !source->of_self)
            step_set(&w->behind, self, v.end, v.bound, v.seq, v.since);
        else
            step_drop(&w->behind, 0);
    }
    uint64_t until = (w->seen_ms > w->from_ms ? w->seen_ms : w->from_ms) +
                     EFS_WAIT_B_MS;
    w->plain_ms = until;
    /* A step that closed without progress during this wait, after what it has
     * seen, and would have been counted by a look while it was open: count it
     * here, so that its retry is not. */
    const struct efs_closed *x = &v.closed;
    if (!w->step_used_ms && x->seq && x->end_ms >= until &&
        x->at >= w->since_ms && x->at > w->seen_ms) {
        w->step_used_ms = x->end_ms;
        w->step_used_seq = x->step_seq;
        w->step_bound_ms = x->bound_ms;
    }
    /* One step end counts per event. One more for a longer step that began
     * before the counted one's end and before a close without progress: it was
     * open beside another step, so it is not that step's retry. */
    if (v.end >= until && !w->step_used_ms) {
        count_step(w, &v);
    } else if (w->step_used_ms && !w->step_more && v.end > w->step_used_ms &&
               v.end - v.bound < w->step_used_ms && v.seq < v.closed.seq) {
        count_step(w, &v);
        w->step_more = 1;
    }
    /* While a step as old as the counted one is open, up to the counted end,
     * wait to see it end: its answer may be stamped after that end. B past it
     * is for a step that overran its own bound. With only younger steps open the
     * counted one has ended. */
    uint64_t counted = v.end < w->step_used_ms ? v.end : w->step_used_ms;
    if (counted >= until && v.since <= w->step_used_seq)
        until = counted + EFS_WAIT_B_MS;
    if (t_scope->absolute_ms && t_scope->absolute_ms < until)
        until = t_scope->absolute_ms;
    if (deadline && deadline < until)
        until = deadline;
    return until;
}

uint64_t efs_wait_until(struct efs_wait *w, const struct efs_progress *source)
{
    require(!source || (t_scope && source == t_scope->rec),
            "a look at another record without a condition it wakes");
    return look(w, source);
}

int efs_wait_over(struct efs_wait *w)
{
    uint64_t until = t_scope && !t_scope->follow_only ?
        efs_wait_until(w, t_scope->rec) : efs_net_deadline_ms();
    return until && efs_wait_now_ms() >= until;
}

void efs_wait_done(struct efs_wait *w)
{
    efs_wait_end(w, NULL);
}

#ifdef EFS_WAIT_HOOKS
uint64_t efs_wait_look(struct efs_wait *w, const struct efs_progress *source)
{
    return look(w, source);
}
#endif

/* The record whose cancel this thread's sleeps answer to. */
static struct efs_progress *own_record(void)
{
    return t_scope && !t_scope->borrowed ? t_scope->rec : NULL;
}

/* state_mu held. */
static void cv_unlist(struct efs_cv *c, struct efs_sleeper *me)
{
    struct efs_sleeper **at = &c->sleepers;
    while (*at != me)
        at = &(*at)->next;
    *at = me->next;
}

/* A waiter is linked into progress.c's lists and its caller's line from its own
 * stack, and sleeps holding state_mu: no cancellation point may unwind it.
 * Returns the state to restore. */
static int cancel_off(void)
{
    int was = PTHREAD_CANCEL_ENABLE;
    pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, &was);
    return was;
}

static int wait_cond(struct efs_wait *w, struct efs_cv *c, pthread_mutex_t *mu,
                     const struct efs_progress *source, uint64_t wake_ms,
                     const void *tag)
{
    require(c->made == CV_MADE, "a wait on a condition efs_cv_init did not make");
    struct efs_progress *own = own_record();
    struct efs_sleeper me = { .all = 1, .own = own != NULL,
                              .rec = t_scope ? t_scope->rec : NULL,
                              .tag = tag };
    if (clock_cond_init(&me.cv) != EFS_OK)
        return EFS_ERR_IO;
    /* Listed before the source is read: whatever moves later wakes this sleep.
     * A source the caller copied was read earlier: after a wake since this wait
     * last returned (or before its first call) do not sleep, so it is copied
     * again. */
    pthread_mutex_lock(&state_mu);
    me.woken = w->cv_gen != c->gen;
    me.next = c->sleepers;
    c->sleepers = &me;
    if (me.rec) {
        me.rec_next = me.rec->sleepers;
        me.rec->sleepers = &me;
    }
    /* The record of its own operation is the one source no object watches for
     * it. Any other must wake this condition, or an event could end the chain
     * behind it unseen. */
    struct efs_watch watch = { 0 };
    if (t_scope && source == t_scope->rec) {
        watch.passing = 1; /* it goes with this sleep */
        watch_link(&watch, t_scope->rec, c);
    } else
        require(!source || source->set_cv == c || watched_with(source, c),
                "a wait on a source that does not wake its condition");
    pthread_mutex_unlock(&state_mu);
    uint64_t until = look(w, source);
    int busy = until && efs_wait_now_ms() >= until;
    if (wake_ms && (!until || wake_ms < until))
        until = wake_ms;
    /* Kept by a step: sleep to the plain expiry first, and look again there, so
     * that what happens before it need not signal this sleep. */
    if (w->plain_ms && until > w->plain_ms && efs_wait_now_ms() < w->plain_ms)
        until = w->plain_ms;
    int rc = 0;
    pthread_mutex_lock(&state_mu);
    if (own && own->cancelled)
        busy = 1;
    if (!busy) {
        /* From here only what concerns this sleep signals it. */
        me.all = 0;
        me.relay = me.rec && source && source != me.rec;
        me.held = source && w->plain_ms && until > w->plain_ms;
        me.expiry = source ? w->plain_ms : 0;
        pthread_mutex_unlock(mu);
        while (!me.woken && !rc)
            rc = efs_wait_sleep(&me.cv, &state_mu, until);
    }
    cv_unlist(c, &me);
    if (me.rec) {
        struct efs_sleeper **at = &me.rec->sleepers;
        while (*at != &me)
            at = &(*at)->rec_next;
        *at = me.rec_next;
    }
    w->cv_gen = c->gen; /* the caller reads its sources after this */
    pthread_mutex_unlock(&state_mu);
    if (!busy)
        pthread_mutex_lock(mu);
    efs_watch_drop(&watch);
    pthread_cond_destroy(&me.cv);
    if (busy)
        return EFS_ERR_BUSY;
    return rc && rc != ETIMEDOUT ? EFS_ERR_IO : EFS_OK;
}

int efs_wait_cond(struct efs_wait *w, struct efs_cv *c, pthread_mutex_t *mu,
                  const struct efs_progress *source, uint64_t wake_ms)
{
    int was = cancel_off();
    int rc = wait_cond(w, c, mu, source, wake_ms, NULL);
    pthread_setcancelstate(was, NULL);
    return rc;
}

void efs_wait_end(struct efs_wait *w, const struct efs_progress *source)
{
    if (t_scope && source && source != t_scope->rec)
        stamp(t_scope->rec, load(&source->event_ms));
    step_drop(&w->behind, 0);
}

void efs_wait_cancel(struct efs_progress *rec)
{
    pthread_mutex_lock(&state_mu);
    __atomic_store_n(&rec->cancelled, 1, __ATOMIC_RELEASE);
    for (struct efs_sleeper *s = rec->sleepers; s; s = s->rec_next)
        if (s->own)
            sleeper_wake(s);
    pthread_mutex_unlock(&state_mu);
}

void efs_wait_interrupt(struct efs_progress *rec)
{
    if (rec)
        __atomic_store_n(&rec->interrupted, 1, __ATOMIC_RELEASE);
}

int efs_wait_interrupted(void)
{
    struct efs_progress *rec = own_record();
    return rec && __atomic_load_n(&rec->interrupted, __ATOMIC_ACQUIRE);
}

void efs_wait_cancel_ask(struct efs_progress *rec, int (*ask)(int), int arg)
{
    rec->ask_arg = arg;
    __atomic_store_n(&rec->ask, ask, __ATOMIC_RELEASE);
}

int efs_progress_cancelled(struct efs_progress *rec)
{
    if (!rec)
        return 0;
    if (__atomic_load_n(&rec->cancelled, __ATOMIC_ACQUIRE))
        return 1;
    int (*ask)(int) = __atomic_load_n(&rec->ask, __ATOMIC_ACQUIRE);
    if (!ask || !ask(rec->ask_arg))
        return 0;
    efs_wait_cancel(rec);
    return 1;
}

int efs_wait_cancelled(void)
{
    return efs_progress_cancelled(own_record());
}

/* On the waiter's stack, in the line under the pool's mutex. */
struct efs_line_waiter {
    struct efs_line_waiter *next;
    uint64_t served_ms; /* the last time a waiter ahead was served */
};

void efs_line_wake(struct efs_line *l)
{
    require(l->cv.made == CV_MADE, "a wake of a line that was not set up");
    if (!l->head)
        return;
    pthread_mutex_lock(&state_mu);
    l->cv.gen++;
    for (struct efs_sleeper *s = l->cv.sleepers; s; s = s->next)
        if (s->tag == l->head)
            sleeper_wake(s);
    pthread_mutex_unlock(&state_mu);
}

void efs_line_served(struct efs_line *l)
{
    uint64_t now = efs_wait_now_ms();
    for (struct efs_line_waiter *b = l->head; b; b = b->next)
        b->served_ms = now;
}

void efs_line_busy(struct efs_line *l, unsigned worker,
                   struct efs_progress *rec)
{
    require(l->cv.made == CV_MADE, "a worker of a line that was not set up");
    require(worker < l->nwork, "a worker the line has no place for");
    require(!l->work[worker].rec, "a worker given a second job");
    if (!rec)
        return;
    pthread_mutex_lock(&state_mu);
    /* No wake of the line: the caller wakes its head, and the rest look at their
     * own time. */
    watch_link(&l->work[worker], rec, &l->cv);
    relays_wake(rec);
    pthread_mutex_unlock(&state_mu);
}

void efs_line_idle(struct efs_line *l, unsigned worker)
{
    require(worker < l->nwork, "a worker the line has no place for");
    efs_watch_drop(&l->work[worker]);
}

/* mu held. What the jobs in the workers have reached. */
static void line_work(const struct efs_line *l, struct efs_progress *out)
{
    efs_progress_set(out, &l->cv);
    for (unsigned i = 0; i < l->nwork; i++)
        if (l->work[i].rec)
            efs_progress_merge(out, l->work[i].rec, &l->cv);
}

static int line_wait(struct efs_line *l, pthread_mutex_t *mu,
                     int (*ready)(const void *arg), const void *arg,
                     uint64_t end_ms)
{
    if (!l->head && ready(arg) > 0)
        return EFS_OK;
    struct efs_line_waiter me = { NULL, 0 };
    if (l->tail)
        l->tail->next = &me;
    else
        l->head = &me;
    l->tail = &me;
    struct efs_wait w;
    efs_wait_begin(&w);
    struct efs_progress work;
    int rc = EFS_OK;
    for (;;) {
        if (l->head == &me) {
            int is = ready(arg);
            if (is > 0)
                break;
            if (is < 0) /* nearer than ever: only the head is renewed */
                me.served_ms = efs_wait_now_ms();
        }
        if (end_ms && efs_wait_now_ms() >= end_ms) {
            rc = EFS_ERR_BUSY;
            break;
        }
        line_work(l, &work);
        efs_wait_moved(&w, me.served_ms);
        rc = wait_cond(&w, &l->cv, mu, &work, end_ms, &me);
        if (rc != EFS_OK)
            break;
    }
    line_work(l, &work);
    efs_wait_end(&w, &work);
    struct efs_line_waiter **at = &l->head, *prev = NULL;
    while (*at != &me) {
        prev = *at;
        at = &prev->next;
    }
    *at = me.next;
    if (l->tail == &me)
        l->tail = prev;
    if (!prev) /* a new head, which may have room at once */
        efs_line_wake(l);
    return rc;
}

int efs_line_wait(struct efs_line *l, pthread_mutex_t *mu,
                  int (*ready)(const void *arg), const void *arg,
                  uint64_t end_ms)
{
    int was = cancel_off();
    int rc = line_wait(l, mu, ready, arg, end_ms);
    pthread_setcancelstate(was, NULL);
    return rc;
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
    efs_cv_init(&l->cv);
    return EFS_OK;
}

/* l->mu held. */
static void qlock_take(struct efs_qlock *l, uint64_t ino, const char *op)
{
    l->held = 1;
    l->owner = pthread_self();
    l->holder = t_scope ? t_scope->rec : NULL;
    if (l->holder)
        efs_watch_set(&l->watch, l->holder, &l->cv);
    l->holder_ino = ino;
    l->holder_op = op;
    l->held_since_ms = efs_wait_now_ms();
    t_qlocks++;
}

/* l->mu held. What this waiter follows: the holder's record, and what the
 * releasers it queued behind had reached. A release itself is not an event. */
static void qlock_source(struct efs_qlock *l,
                         const struct efs_qlock_waiter *me,
                         efs_ino_t ino, struct efs_progress *out)
{
    efs_progress_set(out, &l->cv); /* with or without a holder to merge */
    if (l->held && l->holder)
        efs_progress_merge(out, l->holder, &l->cv);
    if (me->event_ms > out->event_ms)
        out->event_ms = me->event_ms;
    /* K347: the file is moving, whoever moves it. Same bound, counted from there. */
    if (l->per_file && t_scope && t_scope->rec->killable) {
        uint64_t file = file_stored_ms(ino);
        if (file > out->event_ms)
            out->event_ms = file;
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
    if (gave_up && l->per_file) { /* file_ms_ago=-1: nothing of this file was seen stored */
        uint64_t file = file_stored_ms(ino);
        fprintf(stderr, "append-wait-timeout %s file_ms_ago=%lld\n", fields,
                file ? (long long)(now - file) : -1LL);
    } else
        fprintf(stderr, "%s %s\n", gave_up ? "append-wait-timeout" : "append-wait", fields);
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

static int qlock_lock(struct efs_qlock *l, uint64_t ino, const char *op)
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
        qlock_source(l, &me, ino, &source);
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
    qlock_source(l, &me, ino, &source); /* before this record can be the holder's */
    efs_wait_end(&w, &source);
    efs_wait_operation_stalled(&w);
    qlock_unqueue(l, &me);
    if (rc == EFS_OK)
        qlock_take(l, ino, op);
    pthread_mutex_unlock(&l->mu);
    return rc;
}

int efs_qlock_lock(struct efs_qlock *l, uint64_t ino, const char *op)
{
    int was = cancel_off(); /* the report's write is a cancellation point */
    int rc = qlock_lock(l, ino, op);
    pthread_setcancelstate(was, NULL);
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
    if (l->per_file && now - l->held_since_ms >= QLOCK_REPORT_MS) {
        int was = cancel_off(); /* a cancel inside the write would leave the lock held */
        fprintf(stderr, "append-held ino=%llu holder_op=%s held_ms=%llu\n",
                (unsigned long long)l->holder_ino, l->holder_op ? l->holder_op : "none",
                (unsigned long long)(now - l->held_since_ms));
        pthread_setcancelstate(was, NULL);
    }
    for (struct efs_qlock_waiter *q = l->head; q; q = q->next) {
        q->moved_ms = now;
        if (event > q->event_ms)
            q->event_ms = event;
    }
    l->held = 0;
    l->holder = NULL;
    efs_watch_drop(&l->watch);
    t_qlocks--;
    if (l->head)
        efs_cv_broadcast(&l->cv);
    pthread_mutex_unlock(&l->mu);
}
