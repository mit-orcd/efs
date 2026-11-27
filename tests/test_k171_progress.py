#!/usr/bin/env python3
"""K171 change 1, commit 1: waits that end on lack of progress (src/client/progress.c).

Two builds of the real source: a stepped clock (EFS_WAIT_HOOKS, B = 30 s, every
sleep ends at its own limit and scripted events run at their time; other
operations are real threads that act on command), and real threads with the real
clock and a 200 ms B. The "die" cases are the contract breaks that abort.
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
#include <time.h>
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
static struct efs_qlock lock;
static void until_queued(int n)
{
    for (;;) {
        int have = 0;
        pthread_mutex_lock(&lock.mu);
        for (void *p = lock.head; p; p = *(void **)p) /* next comes first */
            have++;
        pthread_mutex_unlock(&lock.mu);
        if (have == n)
            return;
        usleep(200);
    }
}
'''

STEPPED = COMMON + r'''
#define B EFS_WAIT_B_MS
#define T0 1000000ull
static uint64_t now = T0;
static pthread_t main_thread;
/* Scripted events, in time order. They run on the sleeping thread with mu
 * released, as another thread would while it waits. */
static struct ev { uint64_t at; void (*fn)(void *); void *arg; } script[64];
static int nev, next_ev, sleeps;
/* One sleep handled by the case itself, mu in its hands. */
static int (*special)(pthread_cond_t *, pthread_mutex_t *);
static void at_time(uint64_t at, void (*fn)(void *), void *arg)
{
    assert(nev < 64 && (!nev || script[nev - 1].at <= at));
    script[nev++] = (struct ev){ at, fn, arg };
}
uint64_t efs_wait_now_ms(void) { return now; }
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until)
{
    /* Another operation queued on the lock really sleeps. */
    if (!pthread_equal(pthread_self(), main_thread))
        return pthread_cond_wait(cv, mu);
    assert(++sleeps < 1000);
    if (special) {
        int (*fn)(pthread_cond_t *, pthread_mutex_t *) = special;
        special = NULL;
        return fn(cv, mu);
    }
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

/* Another operation: a thread that runs one command at a time. */
struct actor {
    pthread_t thread;
    pthread_mutex_t m;
    pthread_cond_t c;
    void (*fn)(struct actor *);
    int made, pending, i;
    uint64_t arg;
    void *ptr;
    struct efs_wait_scope scope, job;
    struct efs_step step[3];
    struct efs_wait w;
};
static struct actor A, Bx, C;
static void *actor_main(void *p)
{
    struct actor *a = p;
    for (;;) {
        pthread_mutex_lock(&a->m);
        while (!a->pending)
            pthread_cond_wait(&a->c, &a->m);
        pthread_mutex_unlock(&a->m);
        a->fn(a);
        pthread_mutex_lock(&a->m);
        a->pending = 0;
        pthread_cond_broadcast(&a->c);
        pthread_mutex_unlock(&a->m);
    }
    return NULL;
}
static void start(struct actor *a, void (*fn)(struct actor *))
{
    if (!a->made) {
        a->made = 1;
        assert(!pthread_mutex_init(&a->m, NULL));
        assert(!pthread_cond_init(&a->c, NULL));
        assert(!pthread_create(&a->thread, NULL, actor_main, a));
    }
    pthread_mutex_lock(&a->m);
    assert(!a->pending);
    a->fn = fn;
    a->pending = 1;
    pthread_cond_broadcast(&a->c);
    pthread_mutex_unlock(&a->m);
}
static void finish(struct actor *a)
{
    pthread_mutex_lock(&a->m);
    while (a->pending)
        pthread_cond_wait(&a->c, &a->m);
    pthread_mutex_unlock(&a->m);
}
static void act(struct actor *a, void (*fn)(struct actor *))
{
    start(a, fn);
    finish(a);
}
static void c_enter(struct actor *a) { assert(!efs_wait_current()); ENTER(a->scope); }
static void c_leave(struct actor *a) { LEAVE(a->scope); }
static void c_join(struct actor *a) { efs_wait_scope_join(&a->job, a->ptr, a->arg); }
static void c_unjoin(struct actor *a) { LEAVE(a->job); }
static void c_absolute(struct actor *a) { a->arg = efs_wait_current()->absolute_ms; }
static void c_event(struct actor *a) { (void)a; efs_wait_event(); }
static void c_lock(struct actor *a) { (void)a; assert(efs_qlock_lock(&lock, 7, "closer") == EFS_OK); }
static void c_unlock(struct actor *a) { (void)a; efs_qlock_unlock(&lock); }
static void c_begin(struct actor *a) { efs_step_begin(&a->step[a->i], a->arg); }
static void c_end(struct actor *a) { efs_step_end(&a->step[a->i]); }
static void c_progress(struct actor *a) { efs_step_progress(&a->step[a->i]); }
static void c_cancel(struct actor *a) { efs_wait_cancel(a->ptr); }
static void c_cancelled(struct actor *a) { a->arg = (uint64_t)efs_wait_cancelled(); }
static void c_wbegin(struct actor *a) { efs_wait_begin(&a->w); }
static void c_look(struct actor *a) { a->arg = efs_wait_until(&a->w, a->ptr); }
static void c_wend(struct actor *a) { efs_wait_end(&a->w, a->ptr); }

#define REC(a) (&(a).scope.own)
static void step(struct actor *a, int i, uint64_t bound)
{
    a->i = i;
    a->arg = bound;
    act(a, c_begin);
}
static void step_close(struct actor *a, int i, void (*how)(struct actor *))
{
    a->i = i;
    act(a, how);
}
static void ev_event(void *a) { act(a, c_event); }
static void ev_unlock(void *a) { act(a, c_unlock); }
static void ev_unlock_mine(void *l) { efs_qlock_unlock(l); }
static void ev_nothing(void *p) { (void)p; }
/* a's operation, holding the lock. */
static void holder(struct actor *a) { act(a, c_enter); act(a, c_lock); }
static void idle(struct actor *a) { act(a, c_enter); }
static void done(struct actor *a) { act(a, c_leave); }
static void release(struct actor *a) { act(a, c_unlock); done(a); }

static void reset(void)
{
    assert(!efs_wait_current() && !lock.held && !lock.head && !special);
    now += 10 * B;
    nev = next_ev = sleeps = 0;
    net_deadline = 0;
}

static pthread_mutex_t gmu = PTHREAD_MUTEX_INITIALIZER;
static struct efs_cv gcv;
/* Wait for a condition that never comes; returns when it gave up. */
static uint64_t give_up(const struct efs_progress *src)
{
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&gmu);
    int rc;
    while ((rc = efs_wait_cond(&w, &gcv, &gmu, src, 0)) == EFS_OK)
        ;
    pthread_mutex_unlock(&gmu);
    assert(rc == EFS_ERR_BUSY);
    efs_wait_end(&w, src);
    return now;
}

static void case_free_lock(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    assert(efs_qlock_lock(&lock, 1, "a") == EFS_OK);
    assert(efs_qlock_trylock(&lock, 1, "b") == EFS_ERR_BUSY);
    efs_qlock_unlock(&lock);
    assert(efs_qlock_trylock(&lock, 1, "b") == EFS_OK);
    efs_qlock_unlock(&lock);
    LEAVE(me);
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
    struct efs_step s;
    efs_step_begin(&s, 5);
    efs_step_progress(&s);
    efs_wait_end(&w, NULL);
    assert(!efs_client_rpc_bounded() && !efs_wait_record() && !efs_wait_cancelled());
    net_deadline = now + 3 * B;
    assert(efs_client_rpc_bounded());
    assert(efs_wait_until(&w, NULL) == now + 3 * B);
    uint64_t t = now;
    assert(give_up(NULL) == t + 3 * B);

    reset();
    assert(efs_qlock_lock(&lock, 1, "holder") == EFS_OK);
    at_time(now + 100 * B, ev_unlock_mine, &lock);
    t = now;
    assert(efs_qlock_lock(&lock, 1, "waiter") == EFS_OK); /* untimed */
    assert(now == t + 100 * B);
    efs_qlock_unlock(&lock);

    reset();
    assert(efs_qlock_lock(&lock, 1, "holder") == EFS_OK);
    net_deadline = now + 5000;
    t = now;
    assert(efs_qlock_lock(&lock, 1, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 5000 && !lock.head);
    efs_qlock_unlock(&lock);
}

static void case_silent_holder(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    ENTER(me);
    assert(efs_client_rpc_bounded() && efs_wait_record() == &me.own);
    uint64_t t = now;
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    assert(!lock.head && lock.held);
    assert(me.own.event_ms == 0);
    LEAVE(me);
    release(&A);
}

static void case_holder_progress(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    /* 3 B of work, one event every half B, then the release. */
    for (uint64_t at = B / 2; at < 3 * B; at += B / 2)
        at_time(t + at, ev_event, &A);
    at_time(t + 3 * B, ev_unlock, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_OK);
    assert(now == t + 3 * B);
    /* The record took over the holder's event time, not the time it woke. */
    assert(me.own.event_ms == t + 5 * (B / 2));
    efs_qlock_unlock(&lock);
    LEAVE(me);
    done(&A);
}

static void case_events_stop(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + 20000, ev_event, &A);
    at_time(t + 45000, ev_event, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 45000 + B);
    LEAVE(me);
    release(&A);
}

static void case_unrelated_events(void)
{
    reset();
    holder(&A);
    idle(&C);
    struct efs_wait_scope me;
    uint64_t t = now;
    for (int i = 1; i < 8; i++)
        at_time(t + i * (B / 4), ev_event, &C);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    LEAVE(me);
    done(&C);
    release(&A);
}

static void case_own_record(void)
{
    reset();
    /* A loop of its own renews on its own events only. */
    struct efs_wait_scope me;
    idle(&A);
    ENTER(me);
    uint64_t t = now;
    struct efs_wait w;
    efs_wait_begin(&w);
    assert(efs_wait_until(&w, &me.own) == t + B);
    now = t + B / 2;
    efs_wait_event();
    assert(efs_wait_until(&w, &me.own) == t + B / 2 + B);
    efs_wait_end(&w, &me.own);
    /* Without a source only time passes, whatever the record says. */
    t = now;
    efs_wait_begin(&w);
    now = t + B / 2;
    efs_wait_event();
    assert(efs_wait_until(&w, NULL) == t + B);
    efs_wait_end(&w, NULL);
    LEAVE(me);
    done(&A);
}

static void case_absolute(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me, inner;
    uint64_t t = now;
    for (int i = 1; i < 10; i++)
        at_time(t + i * (B / 2), ev_event, &A);
    efs_wait_scope_enter(&me, t + 2 * B);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 2 * B);
    /* Nested: one record, the narrower end wins both ways round. */
    efs_wait_scope_enter(&inner, now + 100 * B);
    assert(inner.rec == &me.own && inner.absolute_ms == t + 2 * B);
    efs_wait_event();
    assert(me.own.event_ms == now);
    LEAVE(inner);
    efs_wait_scope_enter(&inner, t + B);
    assert(inner.absolute_ms == t + B);
    LEAVE(inner);
    efs_wait_scope_enter(&inner, 0);
    assert(inner.absolute_ms == t + 2 * B);
    LEAVE(inner);
    assert(efs_wait_current() == &me);
    LEAVE(me);
    release(&A);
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
    idle(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    act(&A, c_event);               /* an event at t ... */
    now += B - 100;                 /* ... read much later */
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    assert(efs_wait_until(&w, REC(A)) == now + B);
    assert(me.own.event_ms == t);   /* the event's time, not now */
    efs_wait_end(&w, REC(A));
    LEAVE(me);
    done(&A);
}

static void case_older_event(void)
{
    reset();
    idle(&A);
    struct efs_wait_scope me;
    act(&A, c_event);
    now += 100;
    ENTER(me);
    efs_wait_event();
    uint64_t mine = now;
    struct efs_wait w;
    efs_wait_begin(&w);
    efs_wait_until(&w, REC(A));
    assert(me.own.event_ms == mine); /* an older event never lowers it */
    efs_wait_end(&w, REC(A));
    assert(me.own.event_ms == mine);
    LEAVE(me);
    done(&A);
}

/* Two operations that each wait for the other. */
static struct efs_wait_scope *cycle_me;
static void ev_other_looks(void *p)
{
    (void)p;
    Bx.ptr = &cycle_me->own;
    act(&Bx, c_look);
    assert(Bx.arg <= Bx.w.since_ms + B);
}
static void case_cycle(void)
{
    reset();
    idle(&Bx);
    struct efs_wait_scope me;
    ENTER(me);
    cycle_me = &me;
    uint64_t t = now;
    efs_wait_event();               /* one real event before they block */
    act(&Bx, c_wbegin);
    for (int i = 1; i < 40; i++)    /* each looks at the other, repeatedly */
        at_time(t + i * (B / 10), ev_other_looks, NULL);
    assert(give_up(REC(Bx)) == t + B);
    assert(me.own.event_ms == t && REC(Bx)->event_ms == t);
    Bx.ptr = &me.own;
    act(&Bx, c_wend);
    LEAVE(me);
    done(&Bx);
}

static void case_step_extends(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    step(&A, 0, 4 * B);             /* silent, but ends by itself at 4 B */
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 4 * B);
    LEAVE(me);
    step_close(&A, 0, c_end);
    release(&A);

    reset();
    holder(&A);
    t = now;
    step(&A, 0, B / 2);             /* shorter than B: changes nothing */
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    LEAVE(me);
    step_close(&A, 0, c_end);
    release(&A);

    reset();
    holder(&A);
    t = now;
    step(&A, 0, 4 * B);             /* the caller's end still clips a step */
    efs_wait_scope_enter(&me, t + 2 * B);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 2 * B);
    LEAVE(me);
    step_close(&A, 0, c_end);
    release(&A);
}

static void ev_end0(void *a) { step_close(a, 0, c_end); }
static void ev_end1(void *a) { step_close(a, 1, c_end); }

static void case_step_ended_silently(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    step(&A, 0, 4 * B);
    at_time(t + 2 * B, ev_end0, &A); /* left it with no result */
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    /* Looked at outside the step with nothing new: nothing keeps the wait. */
    assert(now == t + 2 * B);
    LEAVE(me);
    release(&A);
}

static void case_step_once(void)
{
    reset();
    idle(&A);
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    uint64_t t = now;
    step(&A, 0, 2 * B);
    assert(efs_wait_until(&w, REC(A)) == t + 2 * B);
    step_close(&A, 0, c_end);
    now = t + B;
    step(&A, 0, 4 * B);             /* a second step, no event between */
    assert(efs_wait_until(&w, REC(A)) == t + 2 * B);
    step_close(&A, 0, c_end);
    assert(efs_wait_until(&w, REC(A)) == t + B);
    act(&A, c_event);               /* an event: the next step counts */
    step(&A, 0, 4 * B);
    assert(efs_wait_until(&w, REC(A)) == t + B + 4 * B);
    assert(w.step_bound_ms == 4 * B);
    step_close(&A, 0, c_end);
    now += 100;
    efs_wait_moved(&w, now);        /* so does movement */
    step(&A, 0, 6 * B);
    assert(efs_wait_until(&w, REC(A)) == now + 6 * B);
    step_close(&A, 0, c_end);
    efs_wait_end(&w, REC(A));
    LEAVE(me);
    done(&A);
}

/* The review's case: a shorter step inside a long one. */
static void ev_inner(void *a) { step(a, 1, 2 * B); }
static void case_step_nested(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    step(&A, 0, 4 * B);
    at_time(t + B / 2, ev_inner, &A);
    at_time(t + 5 * (B / 2), ev_end1, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 4 * B);
    assert(REC(A)->step_end_ms == t + 4 * B);
    LEAVE(me);
    step_close(&A, 0, c_end);
    assert(!REC(A)->step_end_ms && !REC(A)->step_bound_ms && !REC(A)->steps);
    release(&A);
}

/* A longer step inside the counted one neither extends the wait nor, while the
 * outer one is open, cuts it. */
static void case_step_inner_longer(void)
{
    reset();
    idle(&A);
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    uint64_t t = now;
    step(&A, 0, 2 * B);
    assert(efs_wait_until(&w, REC(A)) == t + 2 * B);
    now = t + B / 2;
    step(&A, 1, 5 * B);
    assert(REC(A)->step_bound_ms == 5 * B);
    assert(efs_wait_until(&w, REC(A)) == t + 2 * B);
    step_close(&A, 1, c_end);
    assert(REC(A)->step_bound_ms == 2 * B);
    now = t + 3 * (B / 2);
    assert(efs_wait_until(&w, REC(A)) == t + 2 * B);
    efs_wait_end(&w, REC(A));
    /* First seen inside the longer one, then back in the shorter. */
    efs_wait_begin(&w);
    t = now;
    step(&A, 1, 5 * B);
    assert(efs_wait_until(&w, REC(A)) == t + 5 * B);
    step_close(&A, 1, c_end);       /* the outer step ends at t + B/2 */
    now = t + B / 4;
    assert(efs_wait_until(&w, REC(A)) == t + B);
    efs_wait_end(&w, REC(A));
    step_close(&A, 0, c_end);
    LEAVE(me);
    done(&A);
}

static void case_refusal(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    uint64_t t = now;
    struct efs_step s;
    for (int i = 1; i < 6; i++) {   /* refused again and again */
        efs_step_begin(&s, 100);
        now = t + i * 1000;
        efs_step_end(&s);
        assert(efs_wait_until(&w, &me.own) == t + B);
    }
    assert(!me.own.event_ms);
    efs_step_begin(&s, 100);
    now += 1000;
    efs_step_progress(&s);          /* an answer that advances */
    assert(me.own.event_ms == now && !me.own.steps);
    assert(efs_wait_until(&w, &me.own) == now + B);
    efs_wait_end(&w, &me.own);
    LEAVE(me);
}

/* C (here) waits for B, which waits for A inside a long step. */
static void case_chain(void)
{
    reset();
    idle(&A);
    idle(&Bx);
    uint64_t t = now;
    step(&A, 0, 3 * B);
    act(&Bx, c_wbegin);
    Bx.ptr = REC(A);
    act(&Bx, c_look);
    assert(Bx.arg == t + 3 * B && REC(Bx)->step_end_ms == t + 3 * B);
    struct efs_wait_scope me;
    ENTER(me);
    assert(give_up(REC(Bx)) == t + 3 * B);
    assert(!me.own.step_end_ms && !me.own.steps); /* wait_end dropped it */
    LEAVE(me);
    act(&Bx, c_wend);
    assert(!REC(Bx)->step_end_ms && !REC(Bx)->steps);
    step_close(&A, 0, c_end);
    done(&Bx);
    done(&A);
}

/* The review's case: the source answers and releases, and the waiter that
 * stops waiting must still pass that event on. */
static void ev_answer_and_release(void *a)
{
    step_close(a, 0, c_progress);
    act(a, c_unlock);
}
static void case_handoff(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    step(&A, 0, 2 * B);
    at_time(t + B / 2, ev_answer_and_release, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_OK);
    assert(me.own.event_ms == t + B / 2 && !me.own.steps);
    efs_qlock_unlock(&lock);
    done(&A);
    /* The same through efs_wait_end alone. */
    idle(&A);
    struct efs_wait w;
    efs_wait_begin(&w);
    efs_wait_until(&w, REC(A));
    now += 10;
    act(&A, c_event);
    efs_wait_end(&w, REC(A));
    assert(me.own.event_ms == now);
    LEAVE(me);
    done(&A);
}

/* A known gap, pinned: H queues on G's lock after W began to wait for H, G
 * stamps events and keeps the lock. H takes them over only when it next looks,
 * at its own expiry, which is later than W's. */
static void ev_queue(void *a) { start(a, c_lock); until_queued(1); }
static void case_chain_queued(void)
{
    reset();
    holder(&A);                     /* G */
    idle(&Bx);                      /* H */
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + 10, ev_queue, &Bx);
    at_time(t + B / 2, ev_event, &A);
    ENTER(me);
    assert(give_up(REC(Bx)) == t + B);
    assert(REC(A)->event_ms == t + B / 2 && !REC(Bx)->event_ms);
    LEAVE(me);
    act(&A, c_unlock);              /* the release hands it to H */
    finish(&Bx);
    assert(REC(Bx)->event_ms == t + B / 2);
    release(&Bx);
    done(&A);
}

/* A fixed set of holders, merged into one source at every look. */
static void merged(struct efs_progress *m)
{
    memset(m, 0, sizeof(*m));
    efs_progress_merge(m, REC(Bx));
    efs_progress_merge(m, REC(A));
}
static void case_merge(void)
{
    reset();
    idle(&A);
    idle(&Bx);
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    uint64_t t = now;
    step(&A, 0, 2 * B);
    step(&Bx, 0, 3 * B);
    struct efs_progress m;
    merged(&m);
    assert(m.step_end_ms == t + 3 * B && m.step_bound_ms == 3 * B);
    assert(efs_wait_until(&w, &m) == t + 3 * B);
    step_close(&A, 0, c_end);
    step_close(&Bx, 0, c_end);
    now = t + B / 2;
    act(&Bx, c_event);
    merged(&m);
    assert(efs_wait_until(&w, &m) == t + B / 2 + B);
    assert(me.own.event_ms == t + B / 2);
    efs_wait_end(&w, &m);
    LEAVE(me);
    done(&Bx);
    done(&A);
}

static void case_moved(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_wait w;
    efs_wait_begin(&w);
    uint64_t t = now;
    now = t + 7000;
    efs_wait_moved(&w, t + 5000);   /* the movement's time, not the look's */
    assert(efs_wait_until(&w, NULL) == t + 5000 + B);
    efs_wait_moved(&w, t + 1000);
    assert(efs_wait_until(&w, NULL) == t + 5000 + B);
    assert(!me.own.event_ms);       /* never a record */
    efs_wait_end(&w, NULL);
    LEAVE(me);
}

/* Jobs of one operation on other threads. */
static void case_joined_job(void)
{
    reset();
    idle(&A);                       /* the operation */
    Bx.ptr = C.ptr = REC(A);
    Bx.arg = now + B;
    C.arg = 0;
    act(&Bx, c_join);
    act(&C, c_join);
    act(&Bx, c_absolute);
    assert(Bx.arg == now + B);
    uint64_t t = now;
    step(&Bx, 0, 2 * B);
    step(&C, 0, 4 * B);
    assert(REC(A)->step_end_ms == t + 4 * B);
    step_close(&Bx, 0, c_end);      /* ended in the order they began */
    assert(REC(A)->step_end_ms == t + 4 * B);
    step(&Bx, 0, B);
    step_close(&C, 0, c_end);
    assert(REC(A)->step_end_ms == t + B);
    now = t + 10;
    step_close(&Bx, 0, c_progress);
    assert(!REC(A)->step_end_ms && REC(A)->event_ms == t + 10);
    now = t + 20;
    act(&C, c_event);
    assert(REC(A)->event_ms == t + 20);
    act(&C, c_unjoin);
    act(&Bx, c_unjoin);
    done(&A);

    /* No scope at submission: nothing is installed. Inline: nested. */
    struct efs_wait_scope job, me;
    efs_wait_scope_join(&job, NULL, 0);
    assert(!efs_wait_current());
    LEAVE(job);
    ENTER(me);
    efs_wait_scope_join(&job, efs_wait_record(), 0);
    assert(efs_wait_current() == &job && efs_wait_record() == &me.own);
    efs_wait_event();
    assert(me.own.event_ms == now);
    LEAVE(job);
    LEAVE(me);
}

/* A release before the wait queued is not handed to it, and a release is no
 * event, so operations trading a lock cannot renew each other. */
static void case_old_release(void)
{
    reset();
    holder(&A);
    act(&A, c_event);
    release(&A);
    now += 10;
    holder(&Bx);                    /* achieves nothing */
    struct efs_wait_scope me;
    ENTER(me);
    uint64_t t = now;
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    assert(!me.own.event_ms);
    t = now;
    assert(give_up(&me.own) == t + B);
    LEAVE(me);
    release(&Bx);
}

/* The queue moving renews the wait behind it, and only that wait; the last
 * releaser's real event is still handed on. */
static void ev_pass(void *p)
{
    (void)p;
    act(&A, c_event);               /* not looked at by the waiter */
    now++;
    act(&A, c_unlock);
    finish(&Bx);                    /* the queued one takes it */
}
static void case_queue_moves(void)
{
    reset();
    holder(&A);
    idle(&Bx);
    start(&Bx, c_lock);
    until_queued(1);
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + B - 1, ev_pass, NULL);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B + B);              /* the release at t+B renewed it */
    assert(me.own.event_ms == t + B - 1); /* the record has A's event only */
    LEAVE(me);
    release(&Bx);
    done(&A);
}

static void ev_overtake(void *p)
{
    (void)p;
    act(&A, c_unlock);
    /* the queued waiter must not lose its place to a newcomer */
    assert(efs_qlock_trylock(&lock, 7, "x") == EFS_ERR_BUSY);
    net_deadline = now;
    assert(efs_qlock_lock(&lock, 7, "x") == EFS_ERR_BUSY);
    net_deadline = 0;
}
static void case_no_overtake(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    ENTER(me);
    at_time(now + 100, ev_overtake, NULL);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_OK);
    efs_qlock_unlock(&lock);
    LEAVE(me);
    done(&A);
}

static void ev_cancel(void *rec)
{
    C.ptr = rec;
    act(&C, c_cancel);
}
static void case_cancel(void)
{
    reset();
    struct efs_wait_scope me, job;
    ENTER(me);
    assert(!efs_wait_cancelled());
    uint64_t t = now;
    at_time(t + 100, ev_cancel, &me.own);
    assert(give_up(NULL) == t + 100);
    assert(efs_wait_cancelled());
    int slept = sleeps;
    assert(give_up(NULL) == t + 100 && sleeps == slept); /* at once */
    Bx.ptr = &me.own;               /* jobs of the operation go on */
    Bx.arg = 0;
    act(&Bx, c_join);
    act(&Bx, c_cancelled);
    assert(!Bx.arg);
    act(&Bx, c_unjoin);
    efs_wait_scope_join(&job, &me.own, 0); /* run inline: still the owner */
    assert(efs_wait_cancelled());
    assert(give_up(NULL) == t + 100 && sleeps == slept);
    LEAVE(job);
    LEAVE(me);
}

/* A cancel that comes after the waiter read the flag and before it sleeps. */
static struct efs_wait_scope *racing;
static int sleep_after_cancel(pthread_cond_t *cv, pthread_mutex_t *mu)
{
    C.ptr = &racing->own;
    start(&C, c_cancel);
    while (!__atomic_load_n(&racing->own.cancelled, __ATOMIC_ACQUIRE))
        usleep(100);
    usleep(20000);                  /* a wake sent too early is lost here */
    return pthread_cond_wait(cv, mu);
}
static void case_cancel_before_sleep(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    racing = &me;
    special = sleep_after_cancel;
    uint64_t t = now;
    assert(give_up(NULL) == t);
    finish(&C);
    assert(efs_wait_cancelled() && !me.own.waking);
    LEAVE(me);
}

/* The sleep ends by itself while the canceller still wants the mutex. */
static int wake_while_cancelling(pthread_cond_t *cv, pthread_mutex_t *mu)
{
    (void)cv;
    (void)mu;
    C.ptr = &racing->own;
    start(&C, c_cancel);
    while (!__atomic_load_n(&racing->own.cancelled, __ATOMIC_ACQUIRE))
        usleep(100);
    usleep(20000);                  /* it is now blocked on mu */
    return ETIMEDOUT;
}
static void case_cancel_while_waking(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    racing = &me;
    special = wake_while_cancelling;
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&gmu);
    assert(efs_wait_cond(&w, &gcv, &gmu, NULL, 0) == EFS_OK);
    assert(!me.own.waking);         /* the canceller is done with gmu and gcv */
    assert(efs_wait_cond(&w, &gcv, &gmu, NULL, 0) == EFS_ERR_BUSY);
    pthread_mutex_unlock(&gmu);
    efs_wait_end(&w, NULL);
    finish(&C);
    LEAVE(me);
}

static void case_cancel_lock(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    ENTER(me);
    at_time(now + 100, ev_cancel, &me.own);
    fprintf(stderr, "BEGIN cancel\n");
    assert(efs_qlock_lock(&lock, 9, "waiter") == EFS_ERR_BUSY);
    fprintf(stderr, "END cancel\n");
    assert(efs_wait_cancelled() && !lock.head);
    LEAVE(me);
    release(&A);
}

static void case_reported_once(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + 500, ev_event, &A);
    at_time(t + 5000, ev_event, &A);
    at_time(t + 9000, ev_unlock, &A);
    ENTER(me);
    fprintf(stderr, "BEGIN once\n");
    assert(efs_qlock_lock(&lock, 9, "waiter") == EFS_OK);
    fprintf(stderr, "END once\n");
    efs_qlock_unlock(&lock);
    LEAVE(me);
    done(&A);
}

static void case_short_wait_silent(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    at_time(now + 900, ev_unlock, &A);
    at_time(now + 900, ev_nothing, NULL);
    ENTER(me);
    fprintf(stderr, "BEGIN short\n");
    assert(efs_qlock_lock(&lock, 9, "waiter") == EFS_OK);
    fprintf(stderr, "END short\n");
    efs_qlock_unlock(&lock);
    LEAVE(me);
    done(&A);
}

static void case_timeout_log(void)
{
    reset();
    holder(&A);
    step(&A, 0, 2 * B);
    struct efs_wait_scope me;
    ENTER(me);
    fprintf(stderr, "BEGIN timeout\n");
    assert(efs_qlock_lock(&lock, 9, "waiter") == EFS_ERR_BUSY);
    fprintf(stderr, "END timeout\n");
    LEAVE(me);
    step_close(&A, 0, c_end);
    release(&A);
}

/* Each breaks the contract once; progress.c must abort. */
static void die(const char *name)
{
    struct efs_wait_scope me, inner;
    struct efs_step s;
    struct efs_wait w;
#define IS(n) !strcmp(name, n)
    if (IS("foreign_unlock")) {
        holder(&A);
        efs_qlock_unlock(&lock);
        return;
    }
    ENTER(me);
    if (IS("leave_holding")) {
        assert(efs_qlock_lock(&lock, 1, "me") == EFS_OK);
        LEAVE(me);
    } else if (IS("leave_order")) {
        ENTER(inner);
        LEAVE(me);
    } else if (IS("leave_joined")) {
        Bx.ptr = &me.own;
        Bx.arg = 0;
        act(&Bx, c_join);
        LEAVE(me);
    } else if (IS("leave_open_step")) {
        efs_step_begin(&s, 5);
        LEAVE(me);
    } else if (IS("leave_open_wait")) {
        idle(&A);
        step(&A, 0, B);
        efs_wait_begin(&w);
        efs_wait_until(&w, REC(A));
        LEAVE(me);
    } else if (IS("foreign_join")) {
        static struct efs_progress other;
        efs_wait_scope_join(&inner, &other, 0);
    } else if (IS("foreign_cv")) {
        static struct efs_cv foreign = { .cv = PTHREAD_COND_INITIALIZER };
        efs_wait_begin(&w);
        pthread_mutex_lock(&gmu);
        efs_wait_cond(&w, &foreign, &gmu, NULL, 0);
    } else
        assert(!"no such case");
}

int main(int argc, char **argv)
{
    main_thread = pthread_self();
    assert(efs_qlock_init(&lock) == EFS_OK);
    assert(efs_cv_init(&gcv) == EFS_OK);
    if (argc > 2 && !strcmp(argv[1], "die")) {
        die(argv[2]);
        return 0;
    }
    static const struct { const char *name; void (*fn)(void); } cases[] = {
#define K(n) { #n, case_##n }
        K(free_lock), K(no_scope), K(silent_holder), K(holder_progress),
        K(events_stop), K(unrelated_events), K(own_record), K(absolute),
        K(thread_deadline_clips_scope), K(inherited_time), K(older_event),
        K(cycle), K(step_extends), K(step_ended_silently), K(step_once),
        K(step_nested), K(step_inner_longer), K(refusal), K(chain), K(chain_queued),
        K(handoff), K(merge), K(moved), K(joined_job), K(old_release),
        K(queue_moves), K(no_overtake), K(cancel), K(cancel_before_sleep),
        K(cancel_while_waking), K(cancel_lock), K(reported_once),
        K(short_wait_silent), K(timeout_log),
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
    printf("RAN %d\n", ran);
    return 0;
}
'''

THREADS = COMMON + r'''
#define B EFS_WAIT_B_MS
#define N 8
static int order[N], norder, inside;

static uint64_t cpu_ms(void)
{
    struct timespec t;
    assert(!clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t));
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}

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

/* A wait of `length` ms must sleep through it: a condition on another clock
 * returns at once and the loop spins, burning the whole time on the CPU. */
static void sleeps_not_spins(uint64_t length)
{
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static struct efs_cv cv;
    if (!cv.made)
        assert(efs_cv_init(&cv) == EFS_OK);
    uint64_t start = efs_wait_now_ms(), cpu = cpu_ms();
    net_deadline = start + length;
    struct efs_wait w;
    efs_wait_begin(&w);
    int wakes = 0;
    pthread_mutex_lock(&mu);
    while (efs_wait_cond(&w, &cv, &mu, NULL, 0) == EFS_OK)
        wakes++;
    pthread_mutex_unlock(&mu);
    efs_wait_end(&w, NULL);
    net_deadline = 0;
    assert(efs_wait_now_ms() - start >= length);
    assert(wakes <= 10);
    assert(cpu_ms() - cpu < length / 2);
}

static struct efs_progress *cancel_rec;
static int cancel_sent;
static void *cancelled_waiter(void *arg)
{
    struct efs_wait_scope s;
    ENTER(s);
    __atomic_store_n(&cancel_rec, &s.own, __ATOMIC_RELEASE);
    uint64_t start = efs_wait_now_ms();
    assert(efs_qlock_lock(&lock, 3, "c") == EFS_ERR_BUSY);
    assert(efs_wait_cancelled());
    *(uint64_t *)arg = efs_wait_now_ms() - start;
    while (!__atomic_load_n(&cancel_sent, __ATOMIC_ACQUIRE))
        usleep(50);                 /* the record outlives the canceller */
    LEAVE(s);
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
            struct efs_step st;
            efs_step_begin(&st, 50);
            if (i % 13 == 0) usleep(100);
            if (i % 2) efs_step_progress(&st); else efs_step_end(&st);
            assert(__atomic_sub_fetch(&inside, 1, __ATOMIC_SEQ_CST) == 0);
            efs_qlock_unlock(&lock);
        } else
            assert(rc == EFS_ERR_BUSY);
        net_deadline = 0;
        LEAVE(s);
    }
    return NULL;
}

/* One operation's jobs stepping together while another reads its record. */
static struct efs_progress *shared_rec;
static int jobs_done;
static void *job(void *arg)
{
    (void)arg;
    struct efs_wait_scope s;
    efs_wait_scope_join(&s, shared_rec, 0);
    for (int i = 0; i < 500; i++) {
        struct efs_step a, b;
        efs_step_begin(&a, 10 + i % 5);
        efs_step_begin(&b, 10 + i % 3);
        efs_wait_event();
        efs_step_end(&a);
        efs_step_progress(&b);
    }
    LEAVE(s);
    return NULL;
}
static void *observer(void *arg)
{
    (void)arg;
    struct efs_wait_scope s;
    ENTER(s);
    while (!__atomic_load_n(&jobs_done, __ATOMIC_ACQUIRE)) {
        struct efs_wait w;
        efs_wait_begin(&w);
        efs_wait_until(&w, shared_rec);
        efs_wait_end(&w, shared_rec);
    }
    LEAVE(s);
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
    pthread_cond_broadcast(&lock.cv.cv);
    pthread_mutex_unlock(&lock.mu);
    assert(!pthread_join(q, NULL));
    assert(qrc == EFS_ERR_BUSY);
    until_queued(N);
    efs_qlock_unlock(&lock);
    for (int i = 0; i < N; i++)
        assert(!pthread_join(t[i], NULL));
    for (int i = 0; i < N; i++)
        assert(order[i] == i);
    assert(!lock.head && !lock.tail && !lock.held);

    sleeps_not_spins(100);          /* first run also warms any translator */
    sleeps_not_spins(400);

    /* Real clock: a silent holder is given up on after B, not before. */
    struct efs_wait_scope s;
    assert(efs_qlock_lock(&lock, 1, "main") == EFS_OK);
    ENTER(s);
    uint64_t start = efs_wait_now_ms(), cpu = cpu_ms();
    assert(efs_qlock_lock(&lock, 1, "w") == EFS_ERR_BUSY);
    uint64_t took = efs_wait_now_ms() - start;
    assert(took >= B && took < 50 * B);
    assert(cpu_ms() - cpu < B / 2);
    LEAVE(s);
    efs_qlock_unlock(&lock);

    /* Cancel from another thread, landing anywhere around the sleep. The
     * holder is inside a long step, so only the cancel can end the wait
     * early. */
    struct efs_wait_scope h;
    ENTER(h);
    assert(efs_qlock_lock(&lock, 3, "main") == EFS_OK);
    struct efs_step longer;
    efs_step_begin(&longer, 600000);
    for (int i = 0; i < 200; i++) {
        uint64_t waited = 0;
        __atomic_store_n(&cancel_rec, NULL, __ATOMIC_RELEASE);
        __atomic_store_n(&cancel_sent, 0, __ATOMIC_RELEASE);
        assert(!pthread_create(&q, NULL, cancelled_waiter, &waited));
        struct efs_progress *rec;
        while (!(rec = __atomic_load_n(&cancel_rec, __ATOMIC_ACQUIRE)))
            usleep(20);
        usleep((useconds_t)(i % 8) * 30);
        efs_wait_cancel(rec);
        efs_wait_cancel(rec);
        __atomic_store_n(&cancel_sent, 1, __ATOMIC_RELEASE);
        assert(!pthread_join(q, NULL));
        assert(waited < 60000);
    }
    efs_step_end(&longer);
    efs_qlock_unlock(&lock);
    LEAVE(h);

    for (int i = 0; i < N; i++)
        assert(!pthread_create(&t[i], NULL, stress, NULL));
    for (int i = 0; i < N; i++)
        assert(!pthread_join(t[i], NULL));
    assert(!lock.head && !lock.tail && !lock.held);

    struct efs_wait_scope op;
    ENTER(op);
    shared_rec = &op.own;
    pthread_t reader;
    assert(!pthread_create(&reader, NULL, observer, NULL));
    for (int i = 0; i < 4; i++)
        assert(!pthread_create(&t[i], NULL, job, NULL));
    for (int i = 0; i < 4; i++)
        assert(!pthread_join(t[i], NULL));
    __atomic_store_n(&jobs_done, 1, __ATOMIC_RELEASE);
    assert(!pthread_join(reader, NULL));
    assert(!op.own.steps && !op.own.step_end_ms && op.own.event_ms);
    LEAVE(op);
    puts("threads: FIFO, quitter, sleep clock, cancel, exclusion, jobs");
    return 0;
}
'''

DIE = {
    'leave_holding': 'a scope left holding a lock',
    'leave_order': 'a scope left out of order or on another thread',
    'leave_joined': 'a record left while a job has joined it',
    'leave_open_step': 'a record left with an open step or wait',
    'leave_open_wait': 'a record left with an open step or wait',
    'foreign_join': "a job joined on a thread that is in another operation's scope",
    'foreign_cv': 'a wait on a condition efs_cv_init did not make',
    'foreign_unlock': 'a lock released by a thread that does not hold it',
}


def build(directory, name, code, extra):
    c = directory / f'{name}.c'
    c.write_text(code)
    exe = directory / name
    subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wextra', '-Werror',
                    *cflags(), *extra, f'-I{root}/include', f'-I{root}/src/client',
                    str(c), str(source), '-o', str(exe)], check=True)
    return exe


def run(exe, args=(), prefix=None):
    try:
        return subprocess.run((wrap() if prefix is None else prefix) + [str(exe), *args],
                              capture_output=True, text=True, timeout=timeout(10))
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ''
        sys.stdout.write(out.decode() if isinstance(out, bytes) else out)
        sys.exit(f'{exe.name} harness hung (TimeoutExpired)')


def passed(r, name):
    if r.returncode:
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr[-4000:])
        sys.exit(f'{name} harness failed')


def between(text, name):
    return text.split(f'BEGIN {name}\n')[1].split(f'END {name}\n')[0].splitlines()


with tempfile.TemporaryDirectory(prefix='efs-k171-progress-') as d:
    d = Path(d)
    exe = build(d, 'stepped', STEPPED, ['-DEFS_WAIT_HOOKS'])
    r = run(exe, sys.argv[1:])
    passed(r, 'stepped')
    if not sys.argv[1:]:
        assert 'RAN 34\n' in r.stdout, r.stdout
        once = between(r.stderr, 'once')
        assert once == ['append-wait ino=9 waited_ms=1000 holder_ino=7 holder_op=closer '
                        'held_ms=1000 progress_ms_ago=500 step_bound_ms=0'], once
        assert between(r.stderr, 'short') == []
        assert [x for x in between(r.stderr, 'cancel') if 'timeout' in x] == []
        gave_up = between(r.stderr, 'timeout')
        assert gave_up[-1] == ('append-wait-timeout ino=9 waited_ms=60000 holder_ino=7 '
                               'holder_op=closer held_ms=60000 progress_ms_ago=60000 '
                               'step_bound_ms=60000'), gave_up
        # Aborts on purpose: not under memcheck, which would report the exit.
        for name, message in DIE.items():
            r = run(exe, ['die', name], prefix=[])
            assert r.returncode != 0 and f'progress-contract broken: {message}\n' in r.stderr, \
                (name, r.returncode, r.stderr[-2000:])
    exe = build(d, 'threads', THREADS, ['-DEFS_WAIT_B_MS=200'])
    passed(run(exe), 'threaded')
print('K171 progress waits: stepped-clock cases, contract aborts, log lines and threads PASS')
