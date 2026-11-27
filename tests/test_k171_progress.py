#!/usr/bin/env python3
"""K171 change 1, commit 1: waits that end on lack of progress (src/client/progress.c).

Two builds of the real source: a stepped clock (EFS_WAIT_HOOKS, B = 30 s, every
sleep ends at its own limit and scripted events run at their time), and real
threads with the real clock and a 200 ms B.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).parent))
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
source = Path(os.environ.get('EFS_PROGRESS_SOURCE', root / 'src/client/progress.c'))

COMMON = r'''
#include "progress.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static __thread uint64_t net_deadline;
static __thread uint64_t *shared_deadline; /* one another thread can move */
uint64_t efs_net_deadline_ms(void)
{
    return shared_deadline ? __atomic_load_n(shared_deadline, __ATOMIC_ACQUIRE)
                           : net_deadline;
}
#define ENTER(s) efs_wait_scope_enter(&(s), 0)
#define LEAVE(s) efs_wait_scope_leave(&(s))
'''

STEPPED = COMMON + r'''
#define B EFS_WAIT_B_MS
#define T0 1000000ull
static uint64_t now = T0;
/* Scripted events, in time order. They run on the sleeping thread with mu
 * released, as another thread would while it waits. */
static struct ev { uint64_t at; void (*fn)(void *); void *arg; } script[64];
static int nev, next_ev, sleeps;
static void at_time(uint64_t at, void (*fn)(void *), void *arg)
{
    assert(nev < 64 && (!nev || script[nev - 1].at <= at));
    script[nev++] = (struct ev){ at, fn, arg };
}
uint64_t efs_wait_now_ms(void) { return now; }
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until)
{
    (void)cv;
    assert(++sleeps < 1000);
    if (next_ev < nev && (!until || script[next_ev].at < until)) {
        struct ev e = script[next_ev++];
        if (e.at > now) now = e.at;
        pthread_mutex_unlock(mu);
        e.fn(e.arg);
        pthread_mutex_lock(mu);
        return 0;
    }
    assert(until && "a sleep with no limit and nothing left to wake it");
    now = until;
    return ETIMEDOUT;
}
static struct efs_qlock lock;
static void reset(void)
{
    assert(!efs_wait_current() && !lock.held && !lock.head);
    lock.released_ms = lock.released_event_ms = 0;
    now += 10 * B;
    nev = next_ev = sleeps = 0;
    net_deadline = 0;
}

/* Act as the operation that owns *op: nest a scope and point it at that record. */
static struct efs_step as_op(struct efs_wait_scope *op, int what, uint64_t arg,
                             struct efs_step prev)
{
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    s.rec = op->rec;
    struct efs_step out = { 0, 0 };
    if (what == 0) efs_wait_event();
    if (what == 1) out = efs_step_begin(arg);
    if (what == 2) efs_step_end(prev);
    efs_wait_scope_leave(&s);
    return out;
}
static const struct efs_step NOSTEP = { 0, 0 };
static void ev_event(void *op) { as_op(op, 0, 0, NOSTEP); }
static void ev_step_end(void *op) { as_op(op, 2, 0, NOSTEP); }
static void step_of(struct efs_wait_scope *op, uint64_t bound)
{
    as_op(op, 1, bound, NOSTEP);
}
static void ev_unlock(void *l) { efs_qlock_unlock(l); }

/* Wait for a condition that never comes; returns when it gave up. */
static uint64_t give_up(const struct efs_progress *src)
{
    pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    pthread_cond_t cv;
    assert(efs_wait_cond_init(&cv) == EFS_OK);
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&mu);
    int rc;
    while ((rc = efs_wait_cond(&w, &cv, &mu, src, 0)) == EFS_OK)
        ;
    pthread_mutex_unlock(&mu);
    assert(rc == EFS_ERR_BUSY);
    efs_wait_end();
    pthread_cond_destroy(&cv);
    return now;
}

/* Take the lock as another operation (scope s), leaving this thread's scope. */
static void held_by(struct efs_wait_scope *s)
{
    efs_wait_scope_enter(s, 0);
    assert(efs_qlock_lock(&lock, 7, "closer") == EFS_OK);
    efs_wait_scope_leave(s);
}

static void case_free_lock(void)
{
    reset();
    struct efs_wait_scope s;
    ENTER(s);
    assert(efs_qlock_lock(&lock, 1, "a") == EFS_OK);
    assert(efs_qlock_trylock(&lock, 1, "b") == EFS_ERR_BUSY);
    efs_qlock_unlock(&lock);
    assert(efs_qlock_trylock(&lock, 1, "b") == EFS_OK);
    efs_qlock_unlock(&lock);
    LEAVE(s);
    assert(!sleeps);
}

static void case_no_scope(void)
{
    reset();
    /* No scope: the thread deadline, and never without one. */
    struct efs_wait w;
    efs_wait_begin(&w);
    assert(efs_wait_until(&w, NULL) == 0);
    efs_wait_event();                    /* no-ops */
    efs_step_end(efs_step_begin(5));
    efs_wait_end();
    assert(!efs_client_rpc_bounded());
    net_deadline = now + 3 * B;
    assert(efs_client_rpc_bounded());
    assert(efs_wait_until(&w, NULL) == now + 3 * B);
    uint64_t t = now;
    assert(give_up(NULL) == t + 3 * B);

    reset();
    assert(efs_qlock_lock(&lock, 1, "holder") == EFS_OK);
    at_time(now + 100 * B, ev_unlock, &lock);
    uint64_t t1 = now;
    assert(efs_qlock_lock(&lock, 1, "waiter") == EFS_OK); /* untimed */
    assert(now == t1 + 100 * B);
    efs_qlock_unlock(&lock);

    reset();
    assert(efs_qlock_lock(&lock, 1, "holder") == EFS_OK);
    net_deadline = now + 5000;
    uint64_t t2 = now;
    assert(efs_qlock_lock(&lock, 1, "waiter") == EFS_ERR_BUSY);
    assert(now == t2 + 5000 && !lock.head);
    efs_qlock_unlock(&lock);
}

static void case_silent_holder(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);
    ENTER(me);
    assert(efs_client_rpc_bounded());
    uint64_t t = now;
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    assert(!lock.head && lock.held);
    assert(me.own.event_ms == 0);
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

static void case_holder_progress(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);
    uint64_t t = now;
    /* 3 B of work, one event every half B, then the release. */
    for (uint64_t at = B / 2; at < 3 * B; at += B / 2)
        at_time(t + at, ev_event, &holder);
    at_time(t + 3 * B, ev_unlock, &lock);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_OK);
    assert(now == t + 3 * B);
    /* The record took over the holder's event time, not the time it woke. */
    assert(me.own.event_ms == t + 5 * (B / 2));
    efs_qlock_unlock(&lock);
    LEAVE(me);
}

static void case_events_stop(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);
    uint64_t t = now;
    at_time(t + 20000, ev_event, &holder);
    at_time(t + 45000, ev_event, &holder);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 45000 + B);
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

static void case_unrelated_events(void)
{
    reset();
    struct efs_wait_scope holder, other, me;
    held_by(&holder);
    efs_wait_scope_enter(&other, 0);
    efs_wait_scope_leave(&other);
    uint64_t t = now;
    for (int i = 1; i < 8; i++)
        at_time(t + i * (B / 4), ev_event, &other);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

static void case_own_record(void)
{
    reset();
    /* A loop of its own renews on its own events only. */
    struct efs_wait_scope me;
    ENTER(me);
    uint64_t t = now;
    at_time(t + B / 2, ev_event, &me);
    at_time(t + B, ev_event, &me);
    assert(give_up(me.rec) == t + 2 * B);
    /* Without a source only time passes, whatever the record says. */
    t = now;
    at_time(t + B / 2, ev_event, &me);
    assert(give_up(NULL) == t + B);
    LEAVE(me);
}

static void case_absolute(void)
{
    reset();
    struct efs_wait_scope holder, me, inner;
    held_by(&holder);
    uint64_t t = now;
    for (int i = 1; i < 10; i++)
        at_time(t + i * (B / 2), ev_event, &holder);
    efs_wait_scope_enter(&me, t + 2 * B);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 2 * B);
    /* Nested: one record, the narrower end wins both ways round. */
    efs_wait_scope_enter(&inner, now + 100 * B);
    assert(inner.rec == &me.own && inner.absolute_ms == t + 2 * B);
    efs_wait_event();
    assert(me.own.event_ms == now);
    efs_wait_scope_leave(&inner);
    efs_wait_scope_enter(&inner, t + B);
    assert(inner.absolute_ms == t + B);
    efs_wait_scope_leave(&inner);
    efs_wait_scope_enter(&inner, 0);
    assert(inner.absolute_ms == t + 2 * B);
    efs_wait_scope_leave(&inner);
    assert(efs_wait_current() == &me);
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

static void case_thread_deadline_clips_scope(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    net_deadline = now + B / 3;
    uint64_t t = now;
    assert(give_up(NULL) == t + B / 3);
    LEAVE(me);
}

static void case_inherited_time(void)
{
    reset();
    struct efs_wait_scope holder, me;
    ENTER(holder);
    uint64_t t = now;
    efs_wait_event();               /* an event at t ... */
    LEAVE(holder);
    now += B - 100;                 /* ... read much later */
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    assert(efs_wait_until(&w, holder.rec) == now + B);
    assert(me.own.event_ms == t);   /* the event's time, not now */
    LEAVE(me);
}

static struct efs_wait_scope cyc_a, cyc_b;
static struct efs_wait cyc_bw;
static void ev_b_turn(void *p)
{
    (void)p;
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    s.rec = &cyc_b.own;
    uint64_t until = efs_wait_until(&cyc_bw, &cyc_a.own);
    efs_wait_scope_leave(&s);
    assert(until <= cyc_bw.since_ms + B);
}
static void case_cycle(void)
{
    reset();
    ENTER(cyc_b);
    LEAVE(cyc_b);
    ENTER(cyc_a);
    uint64_t t = now;
    efs_wait_event();               /* one real event before they block */
    efs_wait_begin(&cyc_bw);
    for (int i = 1; i < 40; i++)    /* each looks at the other, repeatedly */
        at_time(t + i * (B / 10), ev_b_turn, NULL);
    pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    pthread_cond_t cv;
    assert(efs_wait_cond_init(&cv) == EFS_OK);
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&mu);
    while (efs_wait_cond(&w, &cv, &mu, &cyc_b.own, 0) == EFS_OK)
        assert(now <= t + B);
    pthread_mutex_unlock(&mu);
    assert(now == t + B);
    assert(cyc_a.own.event_ms == t && cyc_b.own.event_ms == t);
    LEAVE(cyc_a);
}

static void case_step_extends(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);
    uint64_t t = now;
    step_of(&holder, 4 * B);        /* silent, but ends by itself at 4 B */
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 4 * B);       /* and the log states that bound */
    LEAVE(me);
    efs_qlock_unlock(&lock);

    reset();
    held_by(&holder);
    t = now;
    step_of(&holder, B / 2);        /* shorter than B: changes nothing */
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    LEAVE(me);
    efs_qlock_unlock(&lock);

    reset();
    held_by(&holder);
    t = now;
    step_of(&holder, 4 * B);        /* the caller's end still clips a step */
    efs_wait_scope_enter(&me, t + 2 * B);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 2 * B);
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

static void case_step_ended_silently(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);
    uint64_t t = now;
    step_of(&holder, 4 * B);
    at_time(t + 2 * B, ev_step_end, &holder); /* left it with no result */
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    /* Looked at outside the step with nothing new: nothing keeps the wait. */
    assert(now == t + 2 * B);
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

static void case_step_once(void)
{
    reset();
    struct efs_wait_scope holder, me;
    ENTER(holder);
    LEAVE(holder);
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    uint64_t t = now;
    step_of(&holder, 2 * B);
    assert(efs_wait_until(&w, &holder.own) == t + 2 * B);
    now = t + B;
    step_of(&holder, 4 * B);        /* a second step, no event between */
    assert(efs_wait_until(&w, &holder.own) == t + B);
    ev_event(&holder);              /* an event: the next step counts */
    assert(efs_wait_until(&w, &holder.own) == t + B + 4 * B);
    assert(w.step_bound_ms == 4 * B);
    efs_wait_end();
    LEAVE(me);
}

static void case_step_nesting(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_step outer = efs_step_begin(2 * B);
    uint64_t end = me.own.step_end_ms;
    struct efs_step inner = efs_step_begin(B);
    assert(me.own.step_bound_ms == B && me.own.step_end_ms == now + B);
    efs_step_end(inner);
    assert(me.own.step_bound_ms == 2 * B && me.own.step_end_ms == end);
    efs_step_end(outer);
    assert(!me.own.step_bound_ms && !me.own.step_end_ms);
    LEAVE(me);
}

/* C waits for B, which waits for A inside a long step. */
static struct efs_wait_scope ch_a, ch_b;
static struct efs_wait ch_bw;
static void ev_b_waits_a(void *p)
{
    (void)p;
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    s.rec = &ch_b.own;
    assert(efs_wait_until(&ch_bw, &ch_a.own) == ch_a.own.step_end_ms);
    efs_wait_scope_leave(&s);
}
static void case_chain(void)
{
    reset();
    ENTER(ch_a);
    LEAVE(ch_a);
    ENTER(ch_b);
    LEAVE(ch_b);
    uint64_t t = now;
    step_of(&ch_a, 3 * B);
    efs_wait_begin(&ch_bw);
    ev_b_waits_a(NULL);
    struct efs_wait_scope c;
    ENTER(c);
    assert(give_up(&ch_b.own) == t + 3 * B);
    assert(!c.own.behind_end_ms && !c.own.behind_bound_ms); /* wait_end */
    LEAVE(c);
}

static void case_behind_cleared(void)
{
    reset();
    struct efs_wait_scope holder, me;
    ENTER(holder);
    efs_step_begin(3 * B);
    LEAVE(holder);
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    efs_wait_until(&w, holder.rec);
    assert(me.own.behind_bound_ms == 3 * B);
    efs_wait_end();
    assert(!me.own.behind_end_ms && !me.own.behind_bound_ms);
    LEAVE(me);
}

/* A release is no event: a waiter that sees one behind a silent holder keeps
 * its record, so operations trading a lock cannot renew each other. */
static void case_release_is_not_an_event(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);               /* achieves nothing, lets go */
    efs_qlock_unlock(&lock);
    held_by(&holder);
    ENTER(me);
    uint64_t t = now;
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    assert(!me.own.event_ms);
    t = now;
    assert(give_up(&me.own) == t + B);
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

/* The queue moving renews the wait behind it, and only that wait; the last
 * releaser's real event is still taken over. */
static struct efs_wait_scope q1, q2;
static void ev_pass(void *p)
{
    struct efs_wait_scope *next = p;
    ev_event(&q1);                  /* an event the waiter has not looked at */
    now++;
    efs_qlock_unlock(&lock);
    /* the queued waiter must not lose its place to a newcomer */
    assert(efs_qlock_trylock(&lock, 7, "x") == EFS_ERR_BUSY);
    net_deadline = now;
    assert(efs_qlock_lock(&lock, 7, "x") == EFS_ERR_BUSY);
    net_deadline = 0;
    /* model the next queued holder ahead of us taking it */
    pthread_mutex_lock(&lock.mu);
    lock.held = 1;
    lock.holder = &next->own;
    pthread_mutex_unlock(&lock.mu);
}
static void case_queue_moves(void)
{
    reset();
    held_by(&q1);
    ENTER(q2);
    LEAVE(q2);
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + B - 1, ev_pass, &q2);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B + B);          /* the release at t+B renewed the wait */
    assert(me.own.event_ms == t + B - 1); /* the record has q1's event only */
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

static void case_reported_once(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);
    uint64_t t = now;
    at_time(t + 500, ev_event, &holder);
    at_time(t + 5000, ev_event, &holder);
    at_time(t + 9000, ev_unlock, &lock);
    ENTER(me);
    fprintf(stderr, "BEGIN once\n");
    assert(efs_qlock_lock(&lock, 9, "waiter") == EFS_OK);
    fprintf(stderr, "END once\n");
    efs_qlock_unlock(&lock);
    LEAVE(me);
}

static void case_short_wait_silent(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);
    at_time(now + 900, ev_unlock, &lock);
    ENTER(me);
    fprintf(stderr, "BEGIN short\n");
    assert(efs_qlock_lock(&lock, 9, "waiter") == EFS_OK);
    fprintf(stderr, "END short\n");
    efs_qlock_unlock(&lock);
    LEAVE(me);
}

static void case_timeout_log(void)
{
    reset();
    struct efs_wait_scope holder, me;
    held_by(&holder);
    step_of(&holder, 2 * B);
    ENTER(me);
    fprintf(stderr, "BEGIN timeout\n");
    assert(efs_qlock_lock(&lock, 9, "waiter") == EFS_ERR_BUSY);
    fprintf(stderr, "END timeout\n");
    LEAVE(me);
    efs_qlock_unlock(&lock);
}

int main(int argc, char **argv)
{
    assert(efs_qlock_init(&lock) == EFS_OK);
    static const struct { const char *name; void (*fn)(void); } cases[] = {
#define C(n) { #n, case_##n }
        C(free_lock), C(no_scope), C(silent_holder), C(holder_progress),
        C(events_stop), C(unrelated_events), C(own_record), C(absolute),
        C(thread_deadline_clips_scope), C(inherited_time), C(cycle),
        C(step_extends), C(step_ended_silently), C(step_once), C(step_nesting),
        C(chain), C(behind_cleared), C(release_is_not_an_event),
        C(queue_moves), C(reported_once), C(short_wait_silent), C(timeout_log),
    };
    int ran = 0;
    for (size_t i = 0; i < sizeof(cases) / sizeof(*cases); i++)
        if (argc < 2 || !strcmp(argv[1], cases[i].name)) {
            printf("CASE %s\n", cases[i].name);
            fflush(stdout);
            cases[i].fn();
            ran++;
        }
    assert(ran);
    return 0;
}
'''

THREADS = COMMON + r'''
#define B EFS_WAIT_B_MS
#define N 8
static struct efs_qlock lock;
static int order[N], norder, inside;

static int queued(void)
{
    int n = 0;
    pthread_mutex_lock(&lock.mu);
    for (void *p = lock.head; p; p = *(void **)p) /* next is the first member */
        n++;
    pthread_mutex_unlock(&lock.mu);
    return n;
}
static void until_queued(int n) { while (queued() != n) usleep(200); }

static void *fifo_worker(void *arg)
{
    assert(efs_qlock_lock(&lock, 1, "w") == EFS_OK);
    order[norder++] = (int)(intptr_t)arg;
    efs_qlock_unlock(&lock);
    return NULL;
}
static uint64_t quit_at;
static void *quitter(void *arg)
{
    shared_deadline = &quit_at;
    *(int *)arg = efs_qlock_lock(&lock, 1, "q");
    return NULL;
}
static void *stress(void *arg)
{
    (void)arg;
    for (int i = 0; i < 300; i++) {
        struct efs_wait_scope s;
        ENTER(s);
        if (i % 7 == 0) net_deadline = efs_wait_now_ms() + (i % 3);
        int rc = i % 11 ? efs_qlock_lock(&lock, 2, "s")
                        : efs_qlock_trylock(&lock, 2, "s");
        if (rc == EFS_OK) {
            assert(__atomic_add_fetch(&inside, 1, __ATOMIC_SEQ_CST) == 1);
            efs_wait_event();
            if (i % 13 == 0) usleep(100);
            assert(__atomic_sub_fetch(&inside, 1, __ATOMIC_SEQ_CST) == 0);
            efs_qlock_unlock(&lock);
        } else
            assert(rc == EFS_ERR_BUSY);
        net_deadline = 0;
        LEAVE(s);
    }
    return NULL;
}

int main(void)
{
    assert(efs_qlock_init(&lock) == EFS_OK);
    pthread_t t[N], q;
    /* FIFO, with a waiter that gives up in the middle of the queue. */
    assert(efs_qlock_lock(&lock, 1, "main") == EFS_OK);
    int qrc = EFS_OK;
    quit_at = efs_wait_now_ms() + 3600000;
    for (int i = 0; i < N; i++) {
        assert(!pthread_create(&t[i], NULL, fifo_worker, (void *)(intptr_t)i));
        until_queued(i + 1 + (i > 3));
        if (i == 3) {
            assert(!pthread_create(&q, NULL, quitter, &qrc));
            until_queued(5);
        }
    }
    pthread_mutex_lock(&lock.mu);  /* all nine queued: end the quitter's wait */
    __atomic_store_n(&quit_at, efs_wait_now_ms(), __ATOMIC_RELEASE);
    pthread_cond_broadcast(&lock.cv);
    pthread_mutex_unlock(&lock.mu);
    assert(!pthread_join(q, NULL));
    assert(qrc == EFS_ERR_BUSY && queued() == N);
    efs_qlock_unlock(&lock);
    for (int i = 0; i < N; i++)
        assert(!pthread_join(t[i], NULL));
    for (int i = 0; i < N; i++)
        assert(order[i] == i);
    assert(!lock.head && !lock.tail && !lock.held);

    /* The sleep sleeps: a condition variable on another clock than the
     * expiry's returns at once, and the loop spins to its end. */
    pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    pthread_cond_t cv;
    assert(efs_wait_cond_init(&cv) == EFS_OK);
    net_deadline = efs_wait_now_ms() + 100;
    struct efs_wait w;
    efs_wait_begin(&w);
    int wakes = 0;
    pthread_mutex_lock(&mu);
    while (efs_wait_cond(&w, &cv, &mu, NULL, 0) == EFS_OK)
        wakes++;
    pthread_mutex_unlock(&mu);
    assert(wakes >= 1 && wakes <= 10);
    net_deadline = 0;

    /* Real clock: a silent holder is given up on after B, not before. */
    struct efs_wait_scope s;
    assert(efs_qlock_lock(&lock, 1, "main") == EFS_OK);
    ENTER(s);
    uint64_t start = efs_wait_now_ms();
    assert(efs_qlock_lock(&lock, 1, "w") == EFS_ERR_BUSY);
    uint64_t took = efs_wait_now_ms() - start;
    assert(took >= B && took < 50 * B);
    LEAVE(s);
    efs_qlock_unlock(&lock);

    for (int i = 0; i < N; i++)
        assert(!pthread_create(&t[i], NULL, stress, NULL));
    for (int i = 0; i < N; i++)
        assert(!pthread_join(t[i], NULL));
    assert(!lock.head && !lock.tail && !lock.held);
    puts("threads: FIFO, quitter, sleep clock, real clock, exclusion");
    return 0;
}
'''


def build(directory, name, code, extra):
    c = directory / f'{name}.c'
    c.write_text(code)
    exe = directory / name
    subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wextra', '-Werror',
                    *cflags(), *extra, f'-I{root}/include', f'-I{root}/src/client',
                    str(c), str(source), '-o', str(exe)], check=True)
    return exe


def between(text, name):
    return text.split(f'BEGIN {name}\n')[1].split(f'END {name}\n')[0].splitlines()


with tempfile.TemporaryDirectory(prefix='efs-k171-progress-') as d:
    d = Path(d)
    exe = build(d, 'stepped', STEPPED, ['-DEFS_WAIT_HOOKS'])
    r = subprocess.run(wrap() + [str(exe)] + sys.argv[1:], capture_output=True,
                       text=True, timeout=timeout(20))
    if r.returncode:
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        sys.exit('stepped harness failed')
    if not sys.argv[1:]:
        once = between(r.stderr, 'once')
        assert once == ['append-wait ino=9 waited_ms=1000 holder_ino=7 holder_op=closer '
                        'held_ms=1000 progress_ms_ago=500 step_bound_ms=0'], once
        assert between(r.stderr, 'short') == []
        gave_up = between(r.stderr, 'timeout')
        assert gave_up[-1] == ('append-wait-timeout ino=9 waited_ms=60000 holder_ino=7 '
                               'holder_op=closer held_ms=60000 progress_ms_ago=60000 '
                               'step_bound_ms=60000'), gave_up
    exe = build(d, 'threads', THREADS, ['-DEFS_WAIT_B_MS=200'])
    r = subprocess.run(wrap() + [str(exe)], capture_output=True, text=True,
                       timeout=timeout(20))
    if r.returncode:
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr[-4000:])
        sys.exit('threaded harness failed')
print('K171 progress waits: stepped-clock cases, log lines and threaded FIFO PASS')
