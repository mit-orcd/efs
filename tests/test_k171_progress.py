#!/usr/bin/env python3
"""K171 change 1: waits that end on lack of progress (src/client/progress.c).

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
static _Atomic uint64_t now = T0; /* actors read it while the main thread moves it */
static pthread_t main_thread;
static __thread uint64_t *my_slept; /* an actor's count of real sleeps */
/* Run once, on the main thread, the next time progress.c reads the clock. */
static void (*on_now)(void);
/* Scripted events, in time order. They run on the sleeping thread with mu
 * released, as another thread would while it waits. */
static struct ev { uint64_t at; void (*fn)(void *); void *arg; } script[64];
static int nev, next_ev, sleeps;
static void at_time(uint64_t at, void (*fn)(void *), void *arg)
{
    assert(nev < 64 && (!nev || script[nev - 1].at <= at));
    script[nev++] = (struct ev){ at, fn, arg };
}
static __thread int cancel_here;
uint64_t efs_wait_now_ms(void)
{
    if (cancel_here)                /* a cancel point inside the victim's wait */
        pthread_testcancel();
    if (on_now && pthread_equal(pthread_self(), main_thread)) {
        void (*fn)(void) = on_now;
        on_now = NULL;
        fn();
    }
    return now;
}
#define LOAD(x) __atomic_load_n(&(x), __ATOMIC_ACQUIRE)
/* For what another thread does once woken: 5 s, then the case fails. */
#define UNTIL(cond) do { \
        for (int i_ = 0; !(cond); i_++) { assert(i_ < 25000); usleep(200); } \
    } while (0)
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until)
{
    /* Another operation really sleeps: only a wake ends it. The count is
     * raised with mu held, so whoever sees it wakes a thread that is asleep. */
    if (!pthread_equal(pthread_self(), main_thread)) {
        __atomic_add_fetch(my_slept, 1, __ATOMIC_ACQ_REL);
        return pthread_cond_wait(cv, mu);
    }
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
    struct efs_step step[4];
    struct efs_wait w;
    /* A wait of its own that really sleeps (c_wait). */
    pthread_mutex_t wm;
    struct efs_cv cv;
    struct efs_watch watch;
    const struct efs_progress *member; /* the fixed set, when merged */
    uint64_t slept;
};
static struct actor A, Bx, C;
static void *actor_main(void *p)
{
    struct actor *a = p;
    my_slept = &a->slept;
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
        assert(!pthread_mutex_init(&a->wm, NULL));
        efs_cv_init(&a->cv);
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
static void c_over(struct actor *a)
{
    struct efs_wait w;
    efs_wait_begin(&w);
    a->arg = (uint64_t)efs_wait_over(&w) | (uint64_t)efs_progress_cancelled(a->ptr) << 1;
    efs_wait_done(&w);
}
static void c_wbegin(struct actor *a) { efs_wait_begin(&a->w); }
static void c_look(struct actor *a) { a->arg = efs_wait_look(&a->w, a->ptr); }
static void c_wend(struct actor *a) { efs_wait_end(&a->w, a->ptr); }
/* Wait on ptr, or on the set made of member, until it gives up. */
static void c_wait(struct actor *a)
{
    struct efs_wait w;
    struct efs_progress set;
    const struct efs_progress *source = a->ptr;
    efs_wait_begin(&w);
    pthread_mutex_lock(&a->wm);
    int rc;
    do {
        if (a->member) {
            efs_progress_set(&set, &a->cv);
            efs_progress_merge(&set, a->member, &a->cv);
            source = &set;
        }
    } while ((rc = efs_wait_cond(&w, &a->cv, &a->wm, source, 0)) == EFS_OK);
    pthread_mutex_unlock(&a->wm);
    efs_wait_end(&w, source);
    a->arg = (uint64_t)(rc == EFS_ERR_BUSY);
}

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
/* Start a's wait and return once it sleeps. */
static void sleep_on(struct actor *a, void (*fn)(struct actor *))
{
    uint64_t before = LOAD(a->slept);
    start(a, fn);
    UNTIL(LOAD(a->slept) > before);
}
static void stop_waiting(struct actor *a)
{
    efs_wait_cancel(&a->scope.own);
    finish(a);
    assert(a->arg);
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
    assert(!efs_wait_current() && !lock.held && !lock.head && !on_now);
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

/* A bounded pool: `room` free slots and its line. */
static struct efs_watch job_watch[1];
static struct efs_line line = EFS_LINE_INIT(job_watch, 1);
static pthread_mutex_t lmu = PTHREAD_MUTEX_INITIALIZER;
static int room, nserved, room_left; /* free when a caller gave up */
static struct actor *served[8];
static int closer; /* the next look finds the head nearer than ever */
static int has_room(const void *p)
{
    (void)p;
    if (room > 0)
        return 1;
    int is = closer ? -1 : 0;
    closer = 0;
    return is;
}
static int take(struct actor *a, uint64_t end)
{
    pthread_mutex_lock(&lmu);
    int rc = efs_line_wait(&line, &lmu, has_room, NULL, end);
    cancel_here = 0;                /* the wait is over */
    if (rc == EFS_OK) {
        room--;
        served[nserved++] = a;
        efs_line_served(&line);
    } else {
        room_left = room;
    }
    pthread_mutex_unlock(&lmu);
    return rc;
}
static void c_take(struct actor *a) { a->arg = (uint64_t)take(a, 0); }
static void make_room(int n, int wake)
{
    pthread_mutex_lock(&lmu);
    room += n;
    if (wake)
        efs_line_wake(&line);
    pthread_mutex_unlock(&lmu);
}
static void ev_serve(void *a) { make_room(1, 1); finish(a); }
static void ev_quit(void *a) { stop_waiting(a); }
static void line_reset(void) { room = nserved = 0; }
static void line_done(void) { assert(!line.head && !line.tail); }

static void case_line_fifo(void)
{
    reset();
    line_reset();
    room = 1;
    assert(take(NULL, 0) == EFS_OK && !room && !sleeps);
    idle(&A);
    idle(&Bx);
    sleep_on(&A, c_take);
    make_room(1, 0);                /* free, and A not yet told */
    net_deadline = now;
    assert(take(NULL, 0) == EFS_ERR_BUSY && room_left == 1); /* A may run now */
    assert(line.head && line.head == line.tail); /* A alone */
    net_deadline = 0;
    make_room(0, 1);
    finish(&A);
    assert(A.arg == EFS_OK && !room);
    sleep_on(&A, c_take);
    sleep_on(&Bx, c_take);
    make_room(2, 0);                /* only A is woken; leaving, it tells Bx */
    efs_wait_cancel(REC(A));
    finish(&A);
    assert(A.arg == EFS_OK);        /* room before the cancel */
    finish(&Bx);
    assert(served[2] == &A && served[3] == &Bx && !room);
    line_done();
    done(&Bx);
    done(&A);
}

static void case_line_served_renews(void)
{
    reset();
    line_reset();
    idle(&A);
    sleep_on(&A, c_take);
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + 3 * (B / 4), ev_serve, &A);
    ENTER(me);
    assert(take(NULL, 0) == EFS_ERR_BUSY);
    assert(now == t + 3 * (B / 4) + B);
    LEAVE(me);
    line_done();
    done(&A);
}

static void case_line_quitter(void)
{
    reset();
    line_reset();
    idle(&A);
    sleep_on(&A, c_take);
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + B / 4, ev_quit, &A);
    ENTER(me);
    assert(take(NULL, 0) == EFS_ERR_BUSY);
    assert(now == t + B);
    LEAVE(me);
    line_done();
    done(&A);
}

/* head: the sleeping actor to let look; NULL when the caller is the head. */
static void ev_nearer(void *head)
{
    struct actor *a = head;
    uint64_t before = a ? LOAD(a->slept) : 0;
    pthread_mutex_lock(&lmu);
    closer = 1;
    efs_line_wake(&line);
    pthread_mutex_unlock(&lmu);
    if (a)
        UNTIL(LOAD(a->slept) > before);
}
/* Nearer than ever renews the head, and nobody behind it. */
static void case_line_nearer(void)
{
    reset();
    line_reset();
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + 3 * (B / 4), ev_nearer, NULL);
    ENTER(me);
    assert(take(NULL, 0) == EFS_ERR_BUSY);
    assert(now == t + 3 * (B / 4) + B);
    LEAVE(me);
    idle(&A);
    sleep_on(&A, c_take);
    t = now;
    at_time(t + 3 * (B / 4), ev_nearer, &A);
    ENTER(me);
    assert(take(NULL, 0) == EFS_ERR_BUSY);
    assert(now == t + B && !closer);
    LEAVE(me);
    make_room(1, 1);
    finish(&A);
    assert(A.arg == EFS_OK);
    line_done();
    done(&A);
}

/* A worker of the pool takes, then finishes, a job of a's record. */
static void c_job(struct actor *a)
{
    pthread_mutex_lock(&lmu);
    efs_line_busy(&line, 0, REC(*a));
    pthread_mutex_unlock(&lmu);
}
static void c_job_done(struct actor *a)
{
    (void)a;
    pthread_mutex_lock(&lmu);
    efs_line_idle(&line, 0);
    pthread_mutex_unlock(&lmu);
}
static void ev_room(void *p) { (void)p; make_room(1, 1); }
static void ev_short_refusal(void *a)
{
    step(a, 0, B / 4);
    step_close(a, 0, c_end);
}
static void ev_job_progress(void *a) { step_close(a, 0, c_progress); }
/* The head waits while the job that will make its room advances, and only
 * then: a refusal, or silence, ends it. */
static void case_line_follows_work(void)
{
    reset();
    line_reset();
    idle(&A);
    act(&A, c_job);
    struct efs_wait_scope me;
    ENTER(me);
    uint64_t t = now;
    at_time(t + 9 * (B / 10), ev_event, &A);
    at_time(t + 18 * (B / 10), ev_event, &A);
    at_time(t + 27 * (B / 10), ev_room, NULL);
    assert(take(NULL, 0) == EFS_OK && now == t + 27 * (B / 10));
    t = now;                        /* then silence */
    at_time(t + B / 2, ev_event, &A);
    assert(take(NULL, 0) == EFS_ERR_BUSY && now == t + B / 2 + B);
    t = now;                        /* refusals renew nothing */
    for (int k = 1; k <= 4; k++)
        at_time(t + k * (B / 5), ev_short_refusal, &A);
    assert(take(NULL, 0) == EFS_ERR_BUSY && now == t + B);
    t = now;                        /* a step of the job keeps it */
    step(&A, 0, 2 * B);
    at_time(t + 3 * (B / 2), ev_job_progress, &A);
    assert(take(NULL, 0) == EFS_ERR_BUSY && now == t + 5 * (B / 2));
    act(&A, c_job_done);            /* no longer in a worker */
    t = now;
    at_time(t + 9 * (B / 10), ev_event, &A);
    assert(take(NULL, 0) == EFS_ERR_BUSY && now == t + B);
    LEAVE(me);
    line_done();
    done(&A);
}

/* The caller's own earlier job is in the worker, and a step of it is refused:
 * the caller gives up when the refusal ends, and holds nothing of it. */
static struct efs_step own_step;
static void ev_own_open(void *p) { (void)p; efs_step_begin(&own_step, B / 2); }
static void ev_own_refused(void *p) { (void)p; efs_step_end(&own_step); }
static void case_line_own_job(void)
{
    reset();
    line_reset();
    struct efs_wait_scope me;
    ENTER(me);
    pthread_mutex_lock(&lmu);
    efs_line_busy(&line, 0, efs_wait_record());
    pthread_mutex_unlock(&lmu);
    uint64_t t = now;
    at_time(t + 9 * (B / 10), ev_own_open, NULL);
    at_time(t + 12 * (B / 10), ev_own_refused, NULL);
    assert(take(NULL, 0) == EFS_ERR_BUSY && now == t + 12 * (B / 10));
    pthread_mutex_lock(&lmu);
    efs_line_idle(&line, 0);
    pthread_mutex_unlock(&lmu);
    LEAVE(me);
    line_done();
}

/* So does everyone behind it. */
static void ev_serve_head(void *a)
{
    make_room(1, 1);
    finish(a);
}
static void case_line_follower_follows_work(void)
{
    reset();
    line_reset();
    idle(&A);
    idle(&Bx);
    act(&A, c_job);
    sleep_on(&Bx, c_take);
    struct efs_wait_scope me;
    ENTER(me);
    uint64_t t = now;
    at_time(t + 9 * (B / 10), ev_event, &A);
    at_time(t + 18 * (B / 10), ev_event, &A);
    at_time(t + 27 * (B / 10), ev_serve_head, &Bx);
    at_time(t + 3 * B, ev_room, NULL);
    assert(take(NULL, 0) == EFS_OK && now == t + 3 * B);
    assert(Bx.arg == EFS_OK);
    LEAVE(me);
    act(&A, c_job_done);
    line_done();
    done(&Bx);
    done(&A);
}

/* A caller that ends without its room, though the line answered OK, is not
 * progress for those behind. */
static void c_refuse(struct actor *a)
{
    pthread_mutex_lock(&lmu);
    a->arg = (uint64_t)efs_line_wait(&line, &lmu, has_room, NULL, 0);
    room = 0;                       /* and takes none: refused */
    pthread_mutex_unlock(&lmu);
}
static void case_line_refused_renews_nobody(void)
{
    reset();
    line_reset();
    idle(&A);
    sleep_on(&A, c_refuse);
    struct efs_wait_scope me;
    ENTER(me);
    uint64_t t = now;
    at_time(t + 3 * (B / 4), ev_serve_head, &A);
    assert(take(NULL, 0) == EFS_ERR_BUSY && now == t + B);
    assert(A.arg == EFS_OK);
    LEAVE(me);
    line_done();
    done(&A);
}

static void case_line_ends(void)
{
    reset();
    line_reset();
    struct efs_wait_scope me;
    ENTER(me);
    uint64_t t = now;
    assert(take(NULL, t + B / 2) == EFS_ERR_BUSY && now == t + B / 2);
    t = now;
    net_deadline = t + B / 3;
    assert(take(NULL, 0) == EFS_ERR_BUSY && now == t + B / 3);
    net_deadline = 0;
    LEAVE(me);
    t = now;                        /* no scope: the caller's end only */
    assert(take(NULL, t + 3 * B) == EFS_ERR_BUSY && now == t + 3 * B);
    line_done();
}

/* A cancel during a wait takes effect after it: the wait ends as it would
 * have, and nothing of the waiter stays behind. */
static int gate_open, past_wait;
static uint64_t victim_slept;
static void *victim(void *arg)
{
    int kind = (int)(intptr_t)arg;
    my_slept = &victim_slept;
    struct efs_wait_scope me;
    ENTER(me);
    if (kind == 0) {
        struct efs_wait w;
        efs_wait_begin(&w);
        pthread_mutex_lock(&gmu);
        while (!gate_open)
            assert(efs_wait_cond(&w, &gcv, &gmu, NULL, 0) == EFS_OK);
        pthread_mutex_unlock(&gmu);
        efs_wait_end(&w, NULL);
    } else if (kind == 1) {
        cancel_here = 1;
        assert(take(NULL, UINT64_MAX) == EFS_OK); /* an end: it reads the clock */
    } else {
        cancel_here = 1;
        assert(efs_qlock_lock(&lock, 7, "victim") == EFS_OK);
        cancel_here = 0;
        efs_qlock_unlock(&lock);
    }
    LEAVE(me);
    __atomic_store_n(&past_wait, 1, __ATOMIC_RELEASE);
    pthread_testcancel();
    return NULL;
}
static void case_thread_cancel(void)
{
    for (int kind = 0; kind < 3; kind++) {
        reset();
        line_reset();
        gate_open = past_wait = 0;
        victim_slept = 0;
        if (kind == 2)
            holder(&A);
        pthread_t th;
        assert(!pthread_create(&th, NULL, victim, (void *)(intptr_t)kind));
        UNTIL(LOAD(victim_slept) > 0);
        assert(!pthread_cancel(th));
        if (kind == 2) {
            now += 2000;            /* past the lock's one-second report */
            uint64_t slept = LOAD(victim_slept);
            efs_cv_broadcast(&lock.cv);
            UNTIL(LOAD(victim_slept) > slept);
        }
        if (kind == 0) {
            pthread_mutex_lock(&gmu);
            gate_open = 1;
            efs_cv_broadcast(&gcv);
            pthread_mutex_unlock(&gmu);
        } else if (kind == 1) {
            make_room(1, 1);
        } else {
            act(&A, c_unlock);
        }
        void *how = NULL;
        assert(!pthread_join(th, &how));
        assert(how == PTHREAD_CANCELED && LOAD(past_wait));
        assert(!lock.held && !lock.head);
        line_done();
        if (kind == 2)
            done(&A);
    }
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

/* An RPC retry loop: over by the thread deadline alone without a scope or in a
 * follow_only one; in a scope B after the operation's last event, or at the
 * scope's end. */
static void case_retry_loop_end(void)
{
    reset();
    struct efs_wait_scope me;
    struct efs_wait w;
    uint64_t t = now;
    efs_wait_begin(&w);
    now = t + 10 * B;
    assert(!efs_client_rpc_bounded() && !efs_wait_over(&w));
    net_deadline = now + 5;
    assert(efs_client_rpc_bounded() && !efs_wait_over(&w));
    now += 5;
    assert(efs_wait_over(&w));
    efs_wait_done(&w);
    net_deadline = 0;
    ENTER(me);
    t = now;
    efs_wait_begin(&w);
    assert(efs_client_rpc_bounded() && !efs_wait_over(&w));
    now = t + B - 1;
    assert(!efs_wait_over(&w));
    efs_wait_event(); /* progress renews */
    now = t + 2 * B - 2;
    assert(!efs_wait_over(&w));
    now++;
    assert(efs_wait_over(&w));
    efs_wait_done(&w);
    LEAVE(me);
    t = now;
    ENTER(me); /* and so does an earlier thread deadline */
    t = now;
    net_deadline = t + B / 4;
    efs_wait_begin(&w);
    now = t + B / 4 - 1;
    assert(!efs_wait_over(&w));
    now++;
    assert(efs_wait_over(&w));
    efs_wait_done(&w);
    LEAVE(me);
    net_deadline = 0;
    t = now;
    efs_wait_scope_enter(&me, t + B / 2); /* the scope's end clips */
    efs_wait_begin(&w);
    now = t + B / 2 - 1;
    assert(!efs_wait_over(&w));
    now++;
    assert(efs_wait_over(&w));
    efs_wait_done(&w);
    LEAVE(me);
    ENTER(me);
    me.follow_only = 1;
    efs_wait_begin(&w);
    now += 10 * B;
    assert(!efs_client_rpc_bounded() && !efs_wait_over(&w));
    efs_wait_done(&w);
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
    assert(efs_wait_look(&w, REC(A)) == now + B);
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
    efs_wait_look(&w, REC(A));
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
    struct efs_watch of_b = { 0 };
    efs_watch_set(&of_b, REC(Bx), &gcv);
    assert(give_up(REC(Bx)) == t + B);
    efs_watch_drop(&of_b);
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
    step(&A, 0, 4 * B);             /* silent, bounded at 4 B, never ends */
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 5 * B);       /* B past its end, once */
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
    assert(efs_wait_look(&w, REC(A)) == t + 3 * B);
    step_close(&A, 0, c_end);
    assert(efs_wait_look(&w, REC(A)) == t + B);
    now = t + B / 2;
    step(&A, 0, 4 * B);             /* a retry: no event between */
    assert(efs_wait_look(&w, REC(A)) == t + B);
    step_close(&A, 0, c_end);
    act(&A, c_event);               /* an event: the next step counts */
    step(&A, 0, 4 * B);
    assert(efs_wait_look(&w, REC(A)) == now + 5 * B);
    assert(w.step_bound_ms == 4 * B);
    step_close(&A, 0, c_end);
    now += 100;
    efs_wait_moved(&w, now);        /* so does movement */
    step(&A, 0, 6 * B);
    assert(efs_wait_look(&w, REC(A)) == now + 7 * B);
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
    assert(now == t + 5 * B);
    assert(REC(A)->step_end_ms == t + 4 * B);
    LEAVE(me);
    step_close(&A, 0, c_end);
    assert(!REC(A)->step_end_ms && !REC(A)->step_bound_ms && !REC(A)->steps);
    release(&A);
}

/* A longer step of another job counts once more after a close shows it is no
 * retry; when it ends first the wait goes back to the step still open. */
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
    assert(efs_wait_look(&w, REC(A)) == t + 3 * B);
    now = t + B / 2;
    step(&A, 1, 5 * B);
    assert(REC(A)->step_bound_ms == 5 * B);
    assert(efs_wait_look(&w, REC(A)) == t + 3 * B); /* nothing closed yet */
    step(&A, 2, B / 4);
    step_close(&A, 2, c_end);
    assert(efs_wait_look(&w, REC(A)) == t + 13 * (B / 2));
    step_close(&A, 1, c_end);
    assert(REC(A)->step_bound_ms == 2 * B);
    now = t + 3 * (B / 2);
    assert(efs_wait_look(&w, REC(A)) == t + 3 * B);
    efs_wait_end(&w, REC(A));
    /* First seen inside the longer one, then back in the shorter, which ends
     * before this wait would anyway. */
    efs_wait_begin(&w);
    t = now;
    step(&A, 1, 5 * B);
    assert(efs_wait_look(&w, REC(A)) == t + 6 * B);
    step_close(&A, 1, c_end);       /* the outer step ends at t + B/2 */
    now = t + B / 4;
    assert(efs_wait_look(&w, REC(A)) == t + B);
    efs_wait_end(&w, REC(A));
    step_close(&A, 0, c_end);
    LEAVE(me);
    done(&A);
}

/* The review's case: the counted step is refused and the next opens at once,
 * before the waiter has looked. */
static uint64_t retry_bound;
static void ev_first(void *a) { step(a, 0, B); }
static void ev_refused_retry(void *a)
{
    step_close(a, 0, c_end);
    step(a, 1, retry_bound);
}
static void case_refused_retries(void)
{
    static const uint64_t bounds[] = { B, B / 2, 3 * B };
    for (int i = 0; i < 3; i++) {
        reset();
        holder(&A);
        struct efs_wait_scope me;
        uint64_t t = now;
        retry_bound = bounds[i];
        at_time(t + 9 * (B / 10), ev_first, &A);    /* counted: ends 1.9 B */
        at_time(t + B, ev_refused_retry, &A);       /* the same millisecond */
        ENTER(me);
        assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
        assert(now == t + B);
        LEAVE(me);
        step_close(&A, 1, c_end);
        release(&A);
    }
}

/* Another job's refusal, then a longer step: the counted step is still open and
 * is waited out; its own end then shows the longer one ran beside it. */
static void ev_other_refused(void *a)
{
    step(a, 1, B);
    step_close(a, 1, c_end);
}
static void ev_long(void *a) { step(a, 1, 4 * B); }
static void ev_longer(void *a) { step(a, 2, 4 * B); }
static void case_held_beside_a_refusal(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    step(&A, 0, 2 * B);
    at_time(t + 2 * (B / 5), ev_other_refused, &A);
    at_time(t + B / 2, ev_longer, &A);          /* ends 4.5 B */
    at_time(t + 9 * (B / 5), ev_end0, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 11 * (B / 2));
    LEAVE(me);
    step_close(&A, 2, c_end);
    release(&A);
}

static void ev_progress0(void *a) { step_close(a, 0, c_progress); }
/* The holder's answer to a step of `bound`, stamped just after its end. */
static void answered_late(uint64_t bound)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    step(&A, 0, bound);
    at_time(t + bound + 5, ev_progress0, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + bound + 5 + B);
    LEAVE(me);
    release(&A);
}
static void case_answer_after_end(void)
{
    answered_late(2 * B);
    answered_late(B);               /* ending exactly at the waiter's expiry */
    /* Overran and then ended with nothing: seen closed, given up at once. */
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    step(&A, 0, 2 * B);
    at_time(t + 5 * (B / 2), ev_end0, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 5 * (B / 2));
    LEAVE(me);
    release(&A);
}

/* Two jobs of one operation: the first ends with nothing while the second,
 * begun before the first's end, is inside its bound. */
static void ev_third(void *a) { step(a, 2, 8 * B); }
static void ev_end2(void *a) { step_close(a, 2, c_end); }
static void ev_close_other(void *a)
{
    step(a, 3, B / 8);
    step_close(a, 3, c_end);
}
static void case_overlapping_jobs(void)
{
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    step(&A, 0, 2 * B);
    at_time(t + B / 2, ev_long, &A);
    at_time(t + 3 * (B / 2), ev_end0, &A);
    at_time(t + 4 * B, ev_end1, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 4 * B);
    LEAVE(me);
    release(&A);

    reset();                        /* a third gets nothing */
    holder(&A);
    t = now;
    step(&A, 0, 2 * B);
    at_time(t + B / 2, ev_long, &A);
    at_time(t + 3 * (B / 5), ev_close_other, &A);
    at_time(t + 5 * (B / 2), ev_third, &A);
    at_time(t + 13 * (B / 5), ev_close_other, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 11 * (B / 2));
    LEAVE(me);
    for (int i = 0; i < 3; i++)
        step_close(&A, i, c_end);
    release(&A);

    reset();                        /* begun after the counted end: none */
    holder(&A);
    t = now;
    step(&A, 0, 2 * B);
    at_time(t + 5 * (B / 2), ev_longer, &A);
    at_time(t + 13 * (B / 5), ev_close_other, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 3 * B);
    LEAVE(me);
    step_close(&A, 0, c_end);
    step_close(&A, 2, c_end);
    release(&A);

    reset();                        /* movement renews it */
    holder(&A);
    t = now;
    step(&A, 0, 2 * B);
    at_time(t + B / 2, ev_long, &A);
    at_time(t + 3 * (B / 2), ev_end0, &A);      /* the first further end */
    at_time(t + 2 * B, ev_event, &A);
    at_time(t + 3 * B, ev_longer, &A);          /* ends 7 B */
    at_time(t + 31 * (B / 10), ev_close_other, &A);
    at_time(t + 4 * B, ev_end1, &A);
    at_time(t + 6 * B, ev_end2, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + 6 * B);
    LEAVE(me);
    release(&A);
}

/* A holder with no scope has no record; its waiters still end at B. */
static void case_scopeless_holder(void)
{
    reset();
    act(&A, c_lock);
    struct efs_wait_scope me;
    ENTER(me);
    uint64_t t = now;
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_ERR_BUSY);
    assert(now == t + B);
    LEAVE(me);
    act(&A, c_unlock);
}

/* Closes and older steps pass up a chain: here waits for B, which waits for A's
 * two overlapping jobs. */
static void case_chain_close(void)
{
    reset();
    idle(&A);
    idle(&Bx);
    struct efs_wait_scope me;
    ENTER(me);
    for (int closes = 0; closes < 2; closes++) {
        uint64_t t = now;
        struct efs_wait w;
        efs_wait_begin(&w);
        act(&Bx, c_wbegin);
        Bx.ptr = REC(A);
        step(&A, 0, 2 * B);
        act(&Bx, c_look);
        assert(efs_wait_look(&w, REC(Bx)) == t + 3 * B);
        now = t + B / 2;
        step(&A, 1, 4 * B);
        if (closes)
            step_close(&A, 0, c_end);
        act(&Bx, c_look);
        assert(Bx.arg == t + (closes ? 11 * (B / 2) : 3 * B));
        assert(efs_wait_look(&w, REC(Bx)) == Bx.arg);
        efs_wait_end(&w, REC(Bx));
        act(&Bx, c_wend);
        step_close(&A, 0, c_end);
        step_close(&A, 1, c_end);
        now += 10 * B;
        act(&Bx, c_event);          /* nothing carries to the next round */
        act(&A, c_event);
    }
    LEAVE(me);
    done(&Bx);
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
    assert(Bx.arg == t + 4 * B && REC(Bx)->step_end_ms == t + 3 * B);
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_watch of_b = { 0 };
    efs_watch_set(&of_b, REC(Bx), &gcv);
    assert(give_up(REC(Bx)) == t + 4 * B);
    efs_watch_drop(&of_b);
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
    efs_wait_look(&w, REC(A));
    now += 10;
    act(&A, c_event);
    efs_wait_end(&w, REC(A));
    assert(me.own.event_ms == now);
    LEAVE(me);
    done(&A);
}

/* G holds the lock, H queues on it after W began to wait for H, and G stamps an
 * event: H and W would both expire at t + B. Whichever looks first, the event
 * reaches W. */
static void ev_queue(void *a) { sleep_on(a, c_lock); }
/* H has looked and sleeps again: the clock may move without catching it
 * awake at its own expiry. */
static void relayed(uint64_t event, uint64_t slept)
{
    UNTIL(LOAD(REC(Bx)->event_ms) == event && LOAD(Bx.slept) > slept);
}
static void ev_stamp_relayed(void *p)
{
    (void)p;
    uint64_t slept = LOAD(Bx.slept);
    act(&A, c_event);
    relayed(now, slept);
}
static uint64_t stamped_at;
static void ev_stamp_held(void *p)
{
    (void)p;
    pthread_mutex_lock(&lock.mu);   /* H wakes and cannot look yet */
    stamped_at = now;
    act(&A, c_event);               /* a stamp needs no mutex of a waiter */
    assert(!LOAD(REC(Bx)->event_ms));
    efs_cv_broadcast(&gcv);         /* W looks first and sees nothing new */
}
static void ev_let_relay(void *p)
{
    (void)p;
    assert(!LOAD(REC(Bx)->event_ms));
    uint64_t slept = LOAD(Bx.slept);
    pthread_mutex_unlock(&lock.mu);
    relayed(stamped_at, slept);
}
static void chain_orders(int waiter_first)
{
    reset();
    holder(&A);                     /* G */
    idle(&Bx);                      /* H */
    struct efs_wait_scope me;       /* W */
    uint64_t t = now;
    struct efs_watch of_h = { 0 };
    efs_watch_set(&of_h, REC(Bx), &gcv);
    at_time(t + 10, ev_queue, &Bx);
    if (waiter_first) {
        at_time(t + B / 2, ev_stamp_held, NULL);
        at_time(t + B - 1, ev_let_relay, NULL);
    } else
        at_time(t + B / 2, ev_stamp_relayed, NULL);
    ENTER(me);
    assert(give_up(REC(Bx)) == t + B / 2 + B);
    assert(me.own.event_ms == t + B / 2);
    LEAVE(me);
    efs_watch_drop(&of_h);
    act(&A, c_unlock);
    finish(&Bx);
    release(&Bx);
    done(&A);
}
static void case_chain_holder_first(void) { chain_orders(0); }
static void case_chain_waiter_first(void) { chain_orders(1); }

/* The last close a record watched with gcv shows, read under progress.c's lock. */
static uint64_t closed_of(const struct efs_progress *rec)
{
    struct efs_progress set;
    efs_progress_set(&set, &gcv);
    efs_progress_merge(&set, rec, &gcv);
    return set.closed.seq;
}

/* The same chain with real sleeps all the way: each link is woken, for an event
 * and for a step opening and closing. merged: H waits on a fixed set holding G
 * instead of on G's lock. */
static void chain_woken(int merged)
{
    reset();
    if (merged) {
        idle(&A);
    } else
        holder(&A);
    idle(&Bx);
    idle(&C);
    if (merged) {
        Bx.member = REC(A);
        efs_watch_set(&Bx.watch, REC(A), &Bx.cv);
        sleep_on(&Bx, c_wait);
    } else
        sleep_on(&Bx, c_lock);
    C.ptr = REC(Bx);
    efs_watch_set(&C.watch, REC(Bx), &C.cv);
    struct efs_watch of_c = { 0 };  /* C relays only while it is read */
    efs_watch_set(&of_c, REC(C), &gcv);
    sleep_on(&C, c_wait);
    uint64_t t = now;
    now = t + B / 2;
    act(&A, c_event);
    UNTIL(LOAD(REC(C)->event_ms) == t + B / 2);
    now = t + B / 2 + 1;
    step(&A, 0, 4 * B);
    UNTIL(LOAD(REC(C)->step_end_ms) == t + B / 2 + 1 + 4 * B);
    step(&A, 1, B);                 /* shorter and younger than the open one */
    uint64_t closed = closed_of(REC(C));
    step_close(&A, 1, c_end);
    UNTIL(closed_of(REC(C)) > closed);
    step_close(&A, 0, c_end);
    UNTIL(!LOAD(REC(C)->step_end_ms));
    stop_waiting(&C);
    efs_watch_drop(&C.watch);
    efs_watch_drop(&of_c);
    if (merged) {
        stop_waiting(&Bx);
        efs_watch_drop(&Bx.watch);
        Bx.member = NULL;
        done(&Bx);
        done(&A);
    } else {
        act(&A, c_unlock);
        finish(&Bx);
        release(&Bx);
        done(&A);
    }
    done(&C);
}
static void case_chain_woken(void) { chain_woken(0); }
static void case_chain_merged(void) { chain_woken(1); }

/* A step X begins just before the expiry and a longer one, Y, just after it,
 * both before the waiter looks. The record shows Y alone. Y is refused; X was
 * open all along and its result is progress. */
static uint64_t mask_t;
static void ev_mask(void *a)
{
    now = mask_t + B - 1;
    step(a, 0, 2 * B);
    now = mask_t + B + 1;
    step(a, 1, 4 * B);
}
static void ev_end_young(void *a) { step_close(a, 1, c_end); }
static void ev_progress_old(void *a) { step_close(a, 0, c_progress); }
static void case_step_masked(void)
{
    reset();
    idle(&A);
    struct efs_wait_scope me;
    struct efs_watch watch = { 0 };
    mask_t = now;
    at_time(mask_t + B - 1, ev_mask, &A);
    at_time(mask_t + B + 2, ev_end_young, &A);
    at_time(mask_t + 2 * B, ev_progress_old, &A);
    ENTER(me);
    efs_watch_set(&watch, REC(A), &gcv);
    assert(give_up(REC(A)) == mask_t + 3 * B);
    efs_watch_drop(&watch);
    LEAVE(me);
    done(&A);
}

/* A waiter past its own expiry, kept by a step, is woken by the step's end. */
static void case_close_wakes(void)
{
    reset();
    idle(&A);
    idle(&C);
    uint64_t t = now;
    step(&A, 0, 2 * B);
    C.ptr = REC(A);
    efs_watch_set(&C.watch, REC(A), &C.cv);
    sleep_on(&C, c_wait);
    now = t + 2 * B + 1;
    step_close(&A, 0, c_end);
    finish(&C);
    assert(C.arg);
    efs_watch_drop(&C.watch);
    done(&C);
    done(&A);
}

/* A step that ends later, or leaves the oldest begin younger, wakes the
 * record's watchers though no event rose. */
static void case_step_wakes(void)
{
    reset();
    idle(&A);
    struct efs_watch watch = { 0 };
    efs_watch_set(&watch, REC(A), &gcv);
    step(&A, 0, B);
    uint64_t gen = gcv.gen;
    step(&A, 1, 2 * B);             /* ends later; the oldest is the same */
    assert(gcv.gen != gen);
    act(&A, c_event);
    gen = gcv.gen;
    step_close(&A, 0, c_progress);  /* the same millisecond: no rise */
    assert(gcv.gen != gen);
    step_close(&A, 1, c_end);
    efs_watch_drop(&watch);
    done(&A);
}

/* The same on its own record, which nothing watches for it: a job's step. The
 * waiter owns the record, or is another job that joined it. */
static void own_wakes(struct actor *waiter, struct actor *op)
{
    reset();
    idle(op);
    Bx.ptr = REC(*op);
    Bx.arg = 0;
    act(&Bx, c_join);
    if (waiter != op) {
        waiter->ptr = REC(*op);
        waiter->arg = 0;
        act(waiter, c_join);
    }
    uint64_t t = now;
    step(&Bx, 0, 2 * B);
    waiter->ptr = REC(*op);
    sleep_on(waiter, c_wait);
    now = t + 2 * B + 1;
    step_close(&Bx, 0, c_end);
    finish(waiter);
    assert(waiter->arg && !op->scope.own.watches);
    if (waiter != op)
        act(waiter, c_unjoin);
    act(&Bx, c_unjoin);
    done(op);
}
static void case_own_wakes(void) { own_wakes(&C, &C); }
static void case_joined_own_wakes(void) { own_wakes(&C, &A); }

/* A step the waiter never saw open, closed without progress: counted at the
 * close if it reached the expiry, so the retry begun after it is not. */
static void ev_refused(void *a)
{
    step(a, 0, ((struct actor *)a)->arg);
    step_close(a, 0, c_end);
}
static uint64_t refused_at;
static void ev_refused_long(void *a) { A.arg = 2 * B; ev_refused(a); }
static void ev_refused_short(void *a) { A.arg = B / 4; ev_refused(a); }
static void ev_retry(void *a) { step(a, 1, 2 * B); refused_at = now; }
static void case_counted_at_close(void)
{
    for (int reaches = 1; reaches >= 0; reaches--) {
        reset();
        idle(&A);
        struct efs_wait_scope me;
        struct efs_watch watch = { 0 };
        uint64_t t = now;
        at_time(t + B / 4, reaches ? ev_refused_long : ev_refused_short, &A);
        at_time(t + B / 2, ev_retry, &A);
        ENTER(me);
        efs_watch_set(&watch, REC(A), &gcv);
        /* Short of the expiry it was never to be counted: the next step is. */
        assert(give_up(REC(A)) == (reaches ? t + B : refused_at + 3 * B));
        efs_watch_drop(&watch);
        LEAVE(me);
        step_close(&A, 1, c_end);
        done(&A);
    }
}

/* Only the sleepers that must act on a change are signalled. C waits on A's
 * record; each call below has sent its signals when it returns. */
extern uint64_t efs_wait_signals;
static uint64_t sent(void) { return LOAD(efs_wait_signals); }
/* The call signals C, which looks and sleeps again. */
#define SIGNALS(call) do { \
        uint64_t s_ = sent(), l_ = LOAD(C.slept); \
        call; \
        assert(sent() > s_); \
        UNTIL(LOAD(C.slept) > l_); \
    } while (0)
#define SILENT(call) do { \
        uint64_t s_ = sent(); \
        call; \
        assert(sent() == s_); \
    } while (0)
static void case_filtered_wakes(void)
{
    reset();
    idle(&A);
    idle(&C);
    C.ptr = REC(A);
    efs_watch_set(&C.watch, REC(A), &C.cv);
    sleep_on(&C, c_wait);
    uint64_t t = now;
    /* Short of its plain expiry only one change concerns C: a close without
     * progress of a step that reaches it. */
    now = t + 10;
    SILENT(act(&A, c_event));
    SILENT(step(&A, 0, B / 2));
    SILENT(step_close(&A, 0, c_end)); /* ends before C's expiry */
    SILENT(step(&A, 0, 3 * B));
    SILENT(step_close(&A, 0, c_progress));
    SILENT(step(&A, 0, 3 * B));
    SIGNALS(step_close(&A, 0, c_end));
    SILENT(step(&A, 0, 3 * B));      /* the retry */
    step_close(&A, 0, c_progress);
    stop_waiting(&C);
    efs_watch_drop(&C.watch);
    done(&C);
    /* Past its plain expiry, kept by a step: every change concerns it. */
    idle(&C);
    efs_watch_set(&C.watch, REC(A), &C.cv);
    t = now;
    step(&A, 0, 3 * B);
    sleep_on(&C, c_wait);
    now = t + 2 * B;
    SIGNALS(efs_cv_broadcast(&C.cv)); /* it looks there, and holds */
    SIGNALS(step(&A, 1, 4 * B));
    SIGNALS(step_close(&A, 1, c_progress));
    now = t + 2 * B + 1;
    SILENT(act(&A, c_event));        /* it has a later plain expiry now */
    SILENT(step(&A, 1, 4 * B));
    step_close(&A, 1, c_progress);
    step_close(&A, 0, c_progress);
    stop_waiting(&C);
    efs_watch_drop(&C.watch);
    done(&C);
    /* A relay is signalled while its record is read, and when that begins. */
    idle(&C);
    efs_watch_set(&C.watch, REC(A), &C.cv);
    sleep_on(&C, c_wait);
    t = now;
    now = t + 10;
    SILENT(act(&A, c_event));
    struct efs_watch of_c = { 0 };
    SIGNALS(efs_watch_set(&of_c, REC(C), &gcv));
    assert(REC(C)->event_ms == t + 10);
    now = t + 20;
    SIGNALS(act(&A, c_event));
    assert(REC(C)->event_ms == t + 20);
    efs_watch_drop(&of_c);
    now = t + 30;
    SILENT(act(&A, c_event));
    Bx.ptr = REC(C);
    Bx.arg = 0;
    SIGNALS(act(&Bx, c_join));
    assert(REC(C)->event_ms == t + 30);
    now = t + 40;
    SIGNALS(act(&A, c_event));
    assert(REC(C)->event_ms == t + 40);
    act(&Bx, c_unjoin);
    stop_waiting(&C);
    efs_watch_drop(&C.watch);
    done(&C);
    done(&A);
}

/* Room made signals the head alone; a head that leaves signals the next alone. */
static void case_line_wakes_head(void)
{
    reset();
    line_reset();
    idle(&A);
    idle(&Bx);
    idle(&C);
    sleep_on(&A, c_take);
    sleep_on(&Bx, c_take);
    sleep_on(&C, c_take);
    uint64_t s = sent(), slept = LOAD(A.slept);
    make_room(0, 1);
    assert(sent() == s + 1);
    UNTIL(LOAD(A.slept) > slept);
    s = sent();
    slept = LOAD(Bx.slept);
    efs_wait_cancel(REC(A));        /* one for the cancel, one for the next */
    finish(&A);
    UNTIL(LOAD(Bx.slept) > slept);
    assert(sent() == s + 2);
    efs_wait_cancel(REC(C));
    finish(&C);
    efs_wait_cancel(REC(Bx));
    finish(&Bx);
    pthread_mutex_lock(&lmu);
    efs_line_wake(&line);           /* nobody in line */
    pthread_mutex_unlock(&lmu);
    line_done();
    done(&C);
    /* A job taken of a record whose relay sleeps: the relay is signalled. */
    done(&Bx);
    done(&A);
    idle(&A);
    idle(&C);
    C.ptr = REC(A);
    efs_watch_set(&C.watch, REC(A), &C.cv);
    sleep_on(&C, c_wait);
    pthread_mutex_lock(&lmu);
    SIGNALS(efs_line_busy(&line, 0, REC(C)));
    efs_line_idle(&line, 0);
    pthread_mutex_unlock(&lmu);
    stop_waiting(&C);
    efs_watch_drop(&C.watch);
    done(&C);
    done(&A);
}

/* A source named while the waiter sleeps is looked at. */
static void case_watch_wakes(void)
{
    reset();
    idle(&A);
    idle(&C);
    C.ptr = NULL;
    sleep_on(&C, c_wait);
    uint64_t before = LOAD(C.slept);
    efs_watch_set(&C.watch, REC(A), &C.cv);
    UNTIL(LOAD(C.slept) > before);
    stop_waiting(&C);
    efs_watch_drop(&C.watch);
    efs_watch_drop(&C.watch);       /* not set: nothing */
    done(&C);
    done(&A);
}

/* A record handed over to a slot wakes the slot's watchers. */
static void case_slot_wakes(void)
{
    static struct efs_progress slot;
    reset();
    idle(&A);
    idle(&C);
    C.ptr = &slot;
    efs_watch_set(&C.watch, &slot, &C.cv);
    struct efs_watch of_c = { 0 };
    efs_watch_set(&of_c, REC(C), &gcv);
    sleep_on(&C, c_wait);
    now = now + 100;
    act(&A, c_event);
    efs_progress_hand_over(&slot, REC(A));
    UNTIL(LOAD(REC(C)->event_ms) == now);
    stop_waiting(&C);
    efs_watch_drop(&C.watch);
    efs_watch_drop(&of_c);
    done(&C);
    done(&A);
}

/* An event that lands after the look and before the sleep, or after the caller
 * copied its source: the call returns without sleeping. */
static void stamp_a(void) { act(&A, c_event); }
static void case_missed_wake(void)
{
    reset();
    idle(&A);
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_watch of_a = { 0 };
    efs_watch_set(&of_a, REC(A), &gcv);
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&gmu);
    assert(efs_wait_cond(&w, &gcv, &gmu, REC(A), 0) == EFS_OK && !sleeps);
    on_now = stamp_a;               /* read at the expiry check: after the look */
    assert(efs_wait_cond(&w, &gcv, &gmu, REC(A), 0) == EFS_OK && !sleeps);
    assert(efs_wait_cond(&w, &gcv, &gmu, REC(A), now + 1) == EFS_OK && sleeps == 1);
    struct efs_progress set;
    efs_progress_set(&set, &gcv);
    efs_progress_merge(&set, REC(A), &gcv);
    now += 10;
    act(&A, c_event);               /* after the copy */
    assert(efs_wait_cond(&w, &gcv, &gmu, &set, 0) == EFS_OK && sleeps == 1);
    assert(efs_wait_cond(&w, &gcv, &gmu, &set, now + 1) == EFS_OK && sleeps == 2);
    efs_cv_broadcast(&gcv);         /* with no mutex, between two calls */
    assert(efs_wait_cond(&w, &gcv, &gmu, REC(A), now + 1) == EFS_OK && sleeps == 2);
    pthread_mutex_unlock(&gmu);
    efs_wait_end(&w, REC(A));
    efs_watch_drop(&of_a);
    LEAVE(me);
    done(&A);
}

/* A fixed set of holders, merged into one source at every look. */
static void merged(struct efs_progress *m)
{
    efs_progress_set(m, &gcv);
    efs_progress_merge(m, REC(Bx), &gcv);
    efs_progress_merge(m, REC(A), &gcv);
}
static void case_merge(void)
{
    reset();
    idle(&A);
    idle(&Bx);
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_watch of_a = { 0 }, of_b = { 0 };
    efs_watch_set(&of_a, REC(A), &gcv);
    efs_watch_set(&of_b, REC(Bx), &gcv);
    struct efs_wait w;
    efs_wait_begin(&w);
    uint64_t t = now;
    step(&A, 0, 2 * B);
    step(&Bx, 0, 3 * B);
    struct efs_progress m;
    merged(&m);
    assert(m.step_end_ms == t + 3 * B && m.step_bound_ms == 3 * B);
    assert(efs_wait_look(&w, &m) == t + 4 * B);
    step_close(&A, 0, c_end);
    step_close(&Bx, 0, c_end);
    now = t + B / 2;
    act(&Bx, c_event);
    merged(&m);
    assert(efs_wait_look(&w, &m) == t + B / 2 + B);
    assert(me.own.event_ms == t + B / 2);
    efs_wait_end(&w, &m);
    /* A set keeps its members' oldest open step and their last close. */
    efs_wait_begin(&w);
    t = now;
    step(&A, 0, 2 * B);
    merged(&m);
    assert(efs_wait_look(&w, &m) == t + 3 * B);
    now = t + B / 2;
    step(&Bx, 0, 4 * B);
    merged(&m);
    assert(efs_wait_look(&w, &m) == t + 3 * B); /* A's is still open */
    step_close(&A, 0, c_end);
    merged(&m);
    assert(efs_wait_look(&w, &m) == t + 11 * (B / 2));
    step_close(&Bx, 0, c_end);
    efs_wait_end(&w, &m);
    efs_watch_drop(&of_a);
    efs_watch_drop(&of_b);
    LEAVE(me);
    done(&Bx);
    done(&A);
}

#include "delegation_wait.h"
static void case_recall_progress(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    struct efs_wait w;
    struct recall_wait seen = {0};
    efs_wait_begin(&w);
    uint64_t t = now;
    recall_wait_observe(&w, &seen, 41, 7, 2, EFS_DELEG_RECALL, 0);
    now += B - 1;
    recall_wait_observe(&w, &seen, 41, 7, 2, EFS_DELEG_RECALL, 0);
    recall_wait_observe(&w, &seen, 41, 7, 3, EFS_DELEG_RECALL, 1);
    recall_wait_observe(&w, &seen, 41, 7, 2, EFS_DELEG_OFFER, 1);
    /* A parked lookup rewalks the name. Its replacement can carry the
     * same grant counter, even if the inode number was also reused. */
    recall_wait_observe(&w, &seen, 42, 7, 2, EFS_DELEG_PAUSING, 1);
    recall_wait_observe(&w, &seen, 41, 8, 2, EFS_DELEG_PAUSING, 1);
    assert(efs_wait_until(&w, NULL) == t + B);
    recall_wait_observe(&w, &seen, 41, 7, 2, EFS_DELEG_RECALL, 1);
    assert(efs_wait_until(&w, NULL) == now + B);
    uint64_t end = now + B;
    now += B;
    recall_wait_observe(&w, &seen, 41, 7, 2, EFS_DELEG_RECALL, 1);
    assert(efs_wait_until(&w, NULL) == end);
    efs_wait_end(&w, NULL);
    LEAVE(me);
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
    assert(REC(A)->step_end_ms == t + 4 * B); /* the shorter, later one */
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
    assert(give_up(&me.own) == t); /* its B went in the queue: stalled_series */
    LEAVE(me);
    release(&Bx);
}

/* K171: what an operation spent in a queue with nothing advancing comes out of
 * the B of the waits it begins next, until it advances. */
static void ev_pass_silent(void *p) { release(p); }
static void case_stalled_series(void)
{
    for (int advance = 0; advance < 3; advance++) {
        reset();
        holder(&Bx);
        struct efs_wait_scope me;
        uint64_t t = now;
        at_time(t + B / 2, ev_pass_silent, &Bx);
        ENTER(me);
        assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_OK && now == t + B / 2);
        now += 3;
        if (advance == 0) {
            assert(give_up(&me.own) == t + B);   /* what is left of one B */
        } else {
            if (advance == 1)
                efs_wait_event();
            else
                efs_wait_operation_moved(now);
            uint64_t at = ++now;
            assert(give_up(&me.own) == at + B);  /* a whole one again */
        }
        efs_qlock_unlock(&lock);
        LEAVE(me);
    }
    /* The holder's event while queued is where the stall starts. */
    reset();
    holder(&A);
    struct efs_wait_scope me;
    uint64_t t = now;
    at_time(t + B / 4, ev_event, &A);
    at_time(t + B / 2, ev_pass_silent, &A);
    ENTER(me);
    assert(efs_qlock_lock(&lock, 7, "waiter") == EFS_OK && now == t + B / 2);
    assert(give_up(&me.own) == t + B / 4 + B);
    efs_qlock_unlock(&lock);
    LEAVE(me);
    /* Time outside a queue does not count. */
    reset();
    ENTER(me);
    now += 3 * B;
    t = now;
    assert(give_up(&me.own) == t + B);
    LEAVE(me);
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
    assert(!efs_wait_cancelled() && !efs_progress_cancelled(&me.own) && !efs_progress_cancelled(NULL));
    struct efs_wait loop; /* a retry loop that looks and does not sleep */
    efs_wait_begin(&loop);
    assert(!efs_wait_over(&loop));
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
    act(&Bx, c_over);               /* its looks go on; it can ask the record */
    assert(Bx.arg == 2);
    act(&Bx, c_unjoin);
    assert(efs_wait_over(&loop) && efs_wait_until(&loop, NULL) <= now);
    efs_wait_done(&loop);
    efs_wait_scope_join(&job, &me.own, 0); /* run inline: still the owner */
    assert(efs_wait_cancelled());
    assert(give_up(NULL) == t + 100 && sleeps == slept);
    LEAVE(job);
    LEAVE(me);
    ENTER(me); /* the thread's next operation, in the same storage, is not cancelled */
    assert(!efs_wait_cancelled() && !efs_progress_cancelled(&me.own));
    LEAVE(me);
}

/* The interrupt that could not cancel leaves a question on the record. Every
 * look asks it, on whichever thread; the first yes cancels. */
static int ask_says, asked, asked_arg;
static int ask_probe(int arg)
{
    __atomic_add_fetch(&asked, 1, __ATOMIC_ACQ_REL);
    asked_arg = arg;
    return LOAD(ask_says);
}
static void ev_yes(void *p) { (void)p; ask_says = 1; } /* wakes nobody */
static void ev_wake(void *p) { (void)p; efs_cv_broadcast(&gcv); }
static void c_asks(struct actor *a) { a->arg = (uint64_t)efs_progress_cancelled(a->ptr); }
static void case_cancel_ask(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    ask_says = asked = 0;
    assert(!efs_wait_cancelled() && !asked);
    efs_wait_cancel_ask(&me.own, ask_probe, 77);
    assert(!asked); /* registering asks nothing */
    assert(!efs_wait_cancelled() && asked == 1 && asked_arg == 77);
    struct efs_wait loop;
    efs_wait_begin(&loop);
    assert(!efs_wait_over(&loop) && asked == 2);
    /* A sleep on its own record: an event does not wake it, so it learns at
     * the expiry it went to sleep with, B after what it had seen. */
    uint64_t t = now;
    Bx.ptr = &me.own;
    Bx.arg = 0;
    act(&Bx, c_join);
    at_time(t + 100, ev_yes, NULL);
    at_time(t + B / 2, ev_event, &Bx);
    assert(give_up(&me.own) == t + B);
    act(&Bx, c_unjoin);
    int count = asked;
    assert(efs_wait_cancelled() && efs_wait_over(&loop) && asked == count); /* no more asking */
    efs_wait_done(&loop);
    LEAVE(me);
    ENTER(me); /* the next operation, in the same storage, has no question */
    assert(!efs_wait_cancelled() && asked == count);
    /* A broadcast of its condition makes a sleeper look, and learn there. */
    ask_says = 0;
    efs_wait_cancel_ask(&me.own, ask_probe, 78);
    t = now;
    at_time(t + 100, ev_yes, NULL);
    at_time(t + 200, ev_wake, NULL);
    assert(give_up(NULL) == t + 200 && asked_arg == 78);
    LEAVE(me);
    /* A job's look is enough, and it wakes the owner's sleep at once. */
    ask_says = 0;
    idle(&C);
    C.ptr = NULL;
    efs_wait_cancel_ask(&C.scope.own, ask_probe, 79);
    sleep_on(&C, c_wait);
    ask_says = 1;
    Bx.ptr = &C.scope.own;
    act(&Bx, c_asks);
    assert(Bx.arg == 1);
    finish(&C);
    assert(C.arg);
    done(&C);
}

/* A cancel between the look and the sleep. */
static struct efs_wait_scope *racing;
static void cancel_racing(void) { efs_wait_cancel(&racing->own); }
static void case_cancel_before_sleep(void)
{
    reset();
    struct efs_wait_scope me;
    ENTER(me);
    racing = &me;
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&gmu);
    assert(efs_wait_cond(&w, &gcv, &gmu, NULL, 0) == EFS_OK);
    on_now = cancel_racing;
    assert(efs_wait_cond(&w, &gcv, &gmu, NULL, 0) == EFS_ERR_BUSY && !sleeps);
    pthread_mutex_unlock(&gmu);
    efs_wait_end(&w, NULL);
    LEAVE(me);
}

static void case_cancel_sleeping(void)
{
    reset();
    idle(&C);
    C.ptr = NULL;
    sleep_on(&C, c_wait);
    stop_waiting(&C);
    done(&C);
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
    static struct efs_cv foreign; /* never initialised */
    static struct efs_watch seen;
    static struct efs_progress other, set;
    static struct efs_cv other_cv;
    efs_cv_init(&other_cv);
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
        efs_wait_look(&w, REC(A));
        LEAVE(me);
    } else if (IS("foreign_join")) {
        efs_wait_scope_join(&inner, &other, 0);
    } else if (IS("foreign_cv")) {
        efs_wait_begin(&w);
        pthread_mutex_lock(&gmu);
        efs_wait_cond(&w, &foreign, &gmu, NULL, 0);
    } else if (IS("foreign_broadcast")) {
        efs_cv_broadcast(&foreign);
    } else if (IS("foreign_watch")) {
        efs_watch_set(&seen, &me.own, &foreign);
    } else if (IS("watch_twice")) {
        efs_watch_set(&seen, &me.own, &gcv);
        efs_watch_set(&seen, &me.own, &gcv);
    } else if (IS("drop_copy")) {
        efs_watch_set(&seen, &me.own, &gcv);
        struct efs_watch copy = seen;
        efs_watch_drop(&copy);
    } else if (IS("wait_unwatched") || IS("wait_other_cv") ||
               IS("wait_other_set")) {
        if (IS("wait_other_cv"))
            efs_watch_set(&seen, &other, &other_cv);
        if (IS("wait_other_set"))
            efs_progress_set(&set, &other_cv);
        efs_wait_begin(&w);
        pthread_mutex_lock(&gmu);
        efs_wait_cond(&w, &gcv, &gmu, IS("wait_other_set") ? &set : &other, 0);
    } else if (IS("wait_passing") || IS("merge_passing")) {
        /* C sleeps on its own record: that watch is its alone. */
        idle(&C);
        C.ptr = REC(C);
        sleep_on(&C, c_wait);
        if (IS("wait_passing")) {
            efs_wait_begin(&w);
            pthread_mutex_lock(&gmu);
            efs_wait_cond(&w, &C.cv, &gmu, REC(C), 0);
        }
        efs_progress_set(&set, &C.cv);
        efs_progress_merge(&set, REC(C), &C.cv);
    } else if (IS("merge_unwatched")) {
        efs_progress_set(&set, &gcv);
        efs_progress_merge(&set, &other, &gcv);
    } else if (IS("merge_no_set")) {
        efs_watch_set(&seen, &other, &gcv);
        efs_progress_merge(&set, &other, &gcv);
    } else if (IS("merge_other_set")) {
        efs_watch_set(&seen, &other, &other_cv);
        efs_progress_set(&set, &gcv);
        efs_progress_merge(&set, &other, &other_cv);
    } else if (IS("set_foreign")) {
        efs_progress_set(&set, &foreign);
    } else if (IS("look_foreign")) {
        efs_wait_begin(&w);
        efs_wait_until(&w, &other);
    } else if (IS("hand_over_in_step")) {
        efs_step_begin(&s, 5);
        efs_progress_hand_over(&set, &me.own);
    } else if (IS("worker_twice")) {
        efs_line_busy(&line, 0, &me.own);
        efs_line_busy(&line, 0, &me.own);
    } else if (IS("worker_unknown")) {
        efs_line_busy(&line, 1, &me.own);
    } else if (IS("leave_watched")) {
        static struct efs_watch second;
        efs_watch_set(&seen, &me.own, &gcv);
        efs_watch_set(&second, &me.own, &other_cv);
        LEAVE(me);
        /* Reached only where the leak does not abort. */
        assert(!seen.rec && !second.rec && !efs_wait_current());
        efs_watch_drop(&seen); /* the owner's late drop */
        ENTER(inner); /* both can be set again, on a new record */
        efs_watch_set(&seen, &inner.own, &gcv);
        efs_watch_set(&second, &inner.own, &other_cv);
        efs_watch_drop(&second);
        efs_watch_drop(&seen);
        LEAVE(inner);
        fputs("SURVIVED\n", stderr);
    } else
        assert(!"no such case");
}

int main(int argc, char **argv)
{
    main_thread = pthread_self();
    assert(efs_qlock_init(&lock) == EFS_OK);
    efs_cv_init(&gcv);
    if (argc > 2 && !strcmp(argv[1], "die")) {
        die(argv[2]);
        return 0;
    }
    static const struct { const char *name; void (*fn)(void); } cases[] = {
#define K(n) { #n, case_##n }
        K(recall_progress), K(free_lock), K(no_scope), K(silent_holder), K(holder_progress),
        K(events_stop), K(unrelated_events), K(own_record), K(absolute),
        K(thread_deadline_clips_scope), K(retry_loop_end), K(inherited_time), K(older_event),
        K(cycle), K(step_extends), K(step_ended_silently), K(step_once),
        K(step_nested), K(step_inner_longer), K(step_masked),
        K(answer_after_end),
        K(overlapping_jobs), K(refused_retries), K(held_beside_a_refusal),
        K(scopeless_holder), K(chain_close), K(joined_own_wakes),
        K(refusal), K(chain), K(chain_holder_first),
        K(chain_waiter_first), K(chain_woken), K(chain_merged), K(close_wakes), K(step_wakes), K(line_ends), K(line_fifo), K(line_served_renews), K(line_quitter), K(line_nearer),
        K(line_follows_work), K(line_follower_follows_work), K(line_own_job),
        K(line_refused_renews_nobody),
        K(own_wakes), K(counted_at_close), K(filtered_wakes), K(line_wakes_head), K(watch_wakes), K(slot_wakes), K(missed_wake),
        K(handoff), K(merge), K(moved), K(joined_job), K(old_release),
        K(queue_moves), K(stalled_series), K(no_overtake), K(cancel), K(cancel_ask), K(cancel_before_sleep),
        K(cancel_sleeping), K(cancel_lock), K(reported_once),
        K(short_wait_silent), K(timeout_log), K(thread_cancel),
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
        efs_cv_init(&cv);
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
    static struct efs_cv seen;
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    efs_cv_init(&seen);
    struct efs_wait_scope s;
    ENTER(s);
    struct efs_watch watch = { 0 };
    efs_watch_set(&watch, shared_rec, &seen);
    pthread_mutex_lock(&mu);
    while (!__atomic_load_n(&jobs_done, __ATOMIC_ACQUIRE)) {
        struct efs_wait w;
        efs_wait_begin(&w);
        int rc = efs_wait_cond(&w, &seen, &mu, shared_rec,
                               efs_wait_now_ms() + 1);
        assert(rc == EFS_OK || rc == EFS_ERR_BUSY);
        efs_wait_end(&w, shared_rec);
    }
    pthread_mutex_unlock(&mu);
    efs_watch_drop(&watch);
    LEAVE(s);
    return NULL;
}

/* Two operations wait for each other, each with a job that stamps its record
 * while holding one of the two waiters' mutexes. A wake that needed such a
 * mutex would deadlock: here a hang is the failure. */
static struct efs_cv xcv[2];
static pthread_mutex_t xmu[2] = { PTHREAD_MUTEX_INITIALIZER,
                                  PTHREAD_MUTEX_INITIALIZER };
static struct efs_progress *xrec[2];
static int xready, xdone, xstamped[2];
static void *x_job(void *arg)
{
    int i = (int)(intptr_t)arg;
    struct efs_wait_scope s;
    efs_wait_scope_join(&s, xrec[i], 0);
    for (int n = 0; n < 3000; n++) {
        struct efs_step st;
        pthread_mutex_lock(&xmu[(n ^ i) & 1]);
        efs_step_begin(&st, 5 + n % 7);
        efs_wait_event();
        if (n % 2) efs_step_progress(&st); else efs_step_end(&st);
        pthread_mutex_unlock(&xmu[(n ^ i) & 1]);
        if (!(n % 100)) usleep(1000);
    }
    LEAVE(s);
    __atomic_store_n(&xstamped[i], 1, __ATOMIC_RELEASE);
    return NULL;
}
static void *x_op(void *arg)
{
    int i = (int)(intptr_t)arg;
    struct efs_wait_scope s;
    ENTER(s);
    xrec[i] = &s.own;
    struct efs_watch watch = { 0 };
    efs_watch_set(&watch, &s.own, &xcv[!i]);
    __atomic_add_fetch(&xready, 1, __ATOMIC_ACQ_REL);
    while (__atomic_load_n(&xready, __ATOMIC_ACQUIRE) < 2)
        usleep(50);
    pthread_t j;
    assert(!pthread_create(&j, NULL, x_job, arg));
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&xmu[i]);
    while (!__atomic_load_n(&xstamped[i], __ATOMIC_ACQUIRE)) {
        int rc = efs_wait_cond(&w, &xcv[i], &xmu[i], xrec[!i],
                               efs_wait_now_ms() + 1);
        assert(rc == EFS_OK || rc == EFS_ERR_BUSY);
    }
    pthread_mutex_unlock(&xmu[i]);
    efs_wait_end(&w, xrec[!i]);
    assert(!pthread_join(j, NULL));
    __atomic_add_fetch(&xdone, 1, __ATOMIC_ACQ_REL);
    while (__atomic_load_n(&xdone, __ATOMIC_ACQUIRE) < 2)
        usleep(50);             /* the other still reads this record */
    efs_watch_drop(&watch);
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
    efs_cv_broadcast(&lock.cv);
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
    for (int i = 0; i < 2; i++)
        efs_cv_init(&xcv[i]);
    for (int i = 0; i < 2; i++)
        assert(!pthread_create(&t[i], NULL, x_op, (void *)(intptr_t)i));
    for (int i = 0; i < 2; i++)
        assert(!pthread_join(t[i], NULL));
    puts("threads: FIFO, quitter, sleep clock, cancel, exclusion, jobs, cycle");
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
    'foreign_broadcast': 'a broadcast of a condition efs_cv_init did not make',
    'foreign_watch': 'a watch with a condition efs_cv_init did not make',
    'watch_twice': 'a watch set twice',
    'drop_copy': 'a watch dropped that its record does not have',
    'leave_watched': 'a record left while it is watched',
    'worker_twice': 'a worker given a second job',
    'worker_unknown': 'a worker the line has no place for',
    'wait_unwatched': 'a wait on a source that does not wake its condition',
    'wait_other_cv': 'a wait on a source that does not wake its condition',
    'wait_other_set': 'a wait on a source that does not wake its condition',
    'wait_passing': 'a wait on a source that does not wake its condition',
    'merge_passing': 'a merge of a record that does not wake the condition',
    'merge_unwatched': 'a merge of a record that does not wake the condition',
    'merge_no_set': 'a merge into a set not made for this condition',
    'merge_other_set': 'a merge into a set not made for this condition',
    'set_foreign': 'a set for a condition efs_cv_init did not make',
    'look_foreign': 'a look at another record without a condition it wakes',
    'hand_over_in_step': 'a record handed over inside a step',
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


# The real admission loop and real wait implementation. Only the RPC boundary
# and clock are substituted. Every retry must retain the same FileID and caller.
delegation = (root / 'src/client/efs_fuse/delegation.c').read_text()
client = (root / 'src/client/client_internal.h').read_text()

def structure(text, name):
    start = text.index('struct ' + name + ' {')
    return text[start:text.index('\n};', start) + 3]

write_source = (root / 'src/client/write.c').read_text()
sequence_body = write_source[write_source.index('static uint64_t report_sequence;'):
                             write_source.index('/* K224: set while this thread holds idx_mu')]
ACCESS = r'''
#include "delegation_wait.h"
#include "efs/protocol.h"
#include "efs/metadata.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
''' + sequence_body + r'''
static void *other_report(void *unused)
{
    (void)unused;
    struct efs_report_pubid id;
    report_pubid_mint(&id);
    assert(id.seq == 30);
    return NULL;
}
''' + structure(client, 'efs_unknown_report') + '\n' + structure(delegation, 'efs_file_delegation') + '\n' + structure(client, 'efs_delegation_view') + r'''
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static int open_started, attr_started, stopping; /* no parked open() or stat() in these cases */
static pthread_cond_t open_ready = PTHREAD_COND_INITIALIZER, attr_ready = PTHREAD_COND_INITIALIZER;
#define DELEG_BUCKETS 257u
__attribute__((unused)) static uint64_t attr_wakes[DELEG_BUCKETS];
__attribute__((unused)) static uint64_t surrenders[DELEG_BUCKETS];
static uint64_t now, revision, view_cost;
static unsigned views, applies, scenario;
static struct efs_delegation_view closing_view;
static int after_access;
static unsigned flushes, commands;
static struct efs_opid caller = {.client_uuid={1}, .session_epoch=7, .seq=19};
static uint64_t rpc_until, inherited;
uint64_t efs_net_deadline_ms(void) { return rpc_until; }
uint64_t efs_wait_now_ms(void) { return now; }
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *lock, uint64_t until)
{
    (void)cv; (void)lock;
    assert(until > now && until - now <= EFS_WAIT_B_MS);
    now = until;
    return ETIMEDOUT;
}
static int identity(struct efs_opid *id) { *id = caller; return EFS_OK; }
static int efs_dcache_trace_on(void) { return 0; }
static uint64_t efs_client_rpc_deadline_ms(void) { return rpc_until; }
static void efs_client_rpc_set_deadline_ms(uint64_t until) { rpc_until=until; }
static void check_deadline(void)
{
    assert(rpc_until && (!inherited || rpc_until <= inherited));
    assert(rpc_until <= 100000 + EFS_WAIT_B_MS + (scenario == 9 ? 20000 : 0));
}
static int wb_lock_budget(pthread_mutex_t *lock)
{
    check_deadline();
    if (now >= rpc_until)
        return EFS_ERR_BUSY;
    return pthread_mutex_lock(lock);
}
''' + ''.join(delegation[delegation.index(a):delegation.index('\n}', delegation.index(a)) + 2] + '\n'
              for a in ('static void rearm(', 'static void set_mode(')).replace(
    '    efs_cv_broadcast(&f->changed);\n', '') + r''' /* no wake: the stepped clock moves only in a real sleep */
static struct efs_file_delegation *reopened_in_drain; /* open() while the close drains */
static int refuse_surrender;
static int resent_surrender; /* K488: applied, then asked again of another member: STALE */
static void check_id(efs_ino_t ino, uint64_t gen, const struct efs_opid *id)
{
    assert(ino == 4097 && gen == 3 && !memcmp(id, &caller, sizeof(caller)));
}
#define efs_client_delegation_view_retry efs_client_delegation_view
static int efs_client_delegation_view(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                      struct efs_delegation_view *v)
{
    check_id(ino, gen, id);
    check_deadline();
    ++views;
    if (scenario >= 10) {
        if (scenario == 11) now += view_cost;
        *v = closing_view;
        return EFS_OK;
    }
    if (after_access) {
        after_access = 0;
        if (scenario == 1)
            return EFS_ERR_NOT_PRIMARY;
    }
    if (scenario == 9) {
        *v = (struct efs_delegation_view){.phase=EFS_DELEG_RECALL, .grant=81,
                                         .published=now>=120000, .revision=++revision};
        return EFS_OK;
    }
    if (scenario >= 5) {
        unsigned phase = scenario == 5 ? (commands ? EFS_DELEG_EXCLUSIVE : EFS_DELEG_OFFER) :
                         scenario == 6 && commands ? EFS_DELEG_SHARED : EFS_DELEG_RECALL;
        *v = (struct efs_delegation_view){.phase=phase, .owner=phase!=EFS_DELEG_SHARED,
                                          .grant=phase==EFS_DELEG_SHARED ? 0 : 81, .revision=++revision};
        return EFS_OK;
    }
    *v = (struct efs_delegation_view){.phase=scenario >= 3 ? EFS_DELEG_PAUSED : EFS_DELEG_SHARED,
                                      .grant=scenario == 4 ? 77 : 0, .revision=++revision};
    return EFS_OK;
}
static int efs_client_delegation_apply(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                       unsigned op, uint64_t expected, uint64_t detail)
{
    check_id(ino, gen, id);
    check_deadline();
    if (scenario == 12) {
        assert(op == EFS_DELEG_SURRENDER && !detail);
        if (resent_surrender) {
            commands++;
            closing_view = (struct efs_delegation_view){.phase=EFS_DELEG_SHARED, .revision=closing_view.revision+1};
            return EFS_ERR_STALE;
        }
        if (!commands++ && refuse_surrender) { /* a peer's recall got there first */
            closing_view.phase = EFS_DELEG_RECALL;
            closing_view.revision++;
            return EFS_ERR_STALE;
        }
        closing_view = (struct efs_delegation_view){.phase=EFS_DELEG_SHARED, .revision=closing_view.revision+1};
        return EFS_OK;
    }
    if (scenario == 10) {
        assert(closing_view.phase == EFS_DELEG_RECALL && op == EFS_DELEG_FLUSH_FAILED);
        ++commands;
        return EFS_OK;
    }
    if (scenario >= 5) {
        assert(expected == revision && flushes == 1);
        if (scenario >= 7) {
            assert(op == EFS_DELEG_FLUSH_FAILED && detail == (uint64_t)-(scenario == 7 ? EFS_ERR_NET : EFS_ERR_BUSY));
            return EFS_OK;
        }
        assert(op == (scenario == 5 ? EFS_DELEG_GRANT_ACK : EFS_DELEG_SURRENDER) && !detail);
        ++commands;
        return EFS_ERR_NET;
    }
    assert(op == EFS_DELEG_ACCESS && expected == revision && !detail);
    ++applies;
    if (scenario == 0 || (scenario == 2 && applies == 1))
        return EFS_ERR_NET;
    after_access = 1;
    return EFS_OK;
}
static int efs_append_flush_report(const char *why, efs_ino_t ino)
{
    assert(!strcmp(why, "delegation") && ino == 4097);
    ++flushes;
    if (reopened_in_drain)
        reopened_in_drain->handles++;
    return scenario == 10 ? EFS_ERR_FENCED : scenario == 7 ? EFS_ERR_NET : scenario == 8 ? EFS_ERR_BUSY : EFS_OK;
}
static void efs_client_map_opened(efs_ino_t ino) { assert(ino == 4097); }
static void (*efs_client_recall_progress)(efs_ino_t);
static __thread const struct efs_unknown_report *efs_reclaimed_report;
static int efs_client_stat_refresh(efs_ino_t ino, struct efs_inode *row)
{ (void)ino; (void)row; assert(0); return EFS_ERR_IO; }
static int efs_client_delegation_report_quota(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                              uint64_t rev, const struct efs_inode *row)
{ (void)ino; (void)gen; (void)id; (void)rev; (void)row; assert(0); return EFS_ERR_IO; }
''' + delegation[delegation.index('struct recall_progress {'):
                 delegation.index('/* mu held. Each waiting OPEN')] + delegation[
                 delegation.index('/* Bound a blocking lock or RPC'):
                 delegation.index('static void *drain_callbacks(')] + r'''
static struct efs_file_handle { struct efs_file_delegation *delegation; uint64_t shared_cookie, shared_revision, shared_inode_revision, shared_epoch; } handle;
struct fuse_file_info { int unused; };
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi) { assert(fi); return &handle; }
static uint64_t sequence;
static __thread struct efs_unknown_report efs_last_unknown_report;
/* This clock fixture uses a stack FileID. Each real admission must return
 * its own reference without consuming the fixture's description reference. */
static void file_put(struct efs_file_delegation *f)
{
    assert(f->references > 1);
    --f->references;
}
''' + delegation[delegation.index('uint64_t efs_delegation_flush_begin('):
                 delegation.index('int efs_delegation_detach(')] + r'''
''' + structure((root / 'src/client/efs_fuse/delegation.h').read_text(), 'efs_delegation_use') + r'''
static int efs_client_session_usable(uint64_t age) { (void)age; return EFS_OK; } /* D92: cased in delegation_lifetime.py */
void efs_delegation_leave(struct efs_delegation_use *use);
''' + delegation[delegation.index('static void wait_again('):
                 delegation.index('static void stop_callbacks(')] + r'''
static void *overlapping_admission(void *arg)
{
    struct efs_delegation_use use = {0};
    assert(efs_delegation_enter(arg, &use) == EFS_OK && use.file == handle.delegation);
    efs_delegation_leave(&use);
    return NULL;
}
static struct { efs_export_id_t export_id; } g_client = {1};
static int snapshot_ok, ticket_admitted;
static unsigned returned_rows, ticket_queries;
static uint64_t inode_revision, image_epoch;
static int publish_during_ticket;
static int efs_client_rpc_getattr_permissions(efs_export_id_t export_id, efs_ino_t ino,
                                             struct efs_inode *row)
{
    assert(export_id == 1 && ino == 4097);
    check_deadline();
    *row = (struct efs_inode){.ino=ino, .generation=3, .revision=inode_revision, .content_epoch=image_epoch};
    return EFS_OK;
}


static int efs_client_rpc_past_deadline(void)
{
    return rpc_until && now >= rpc_until;
}
static int efs_client_shared_snapshot_matches(const struct efs_unknown_report *r)
{
    assert(r->ino == 4097 && r->generation == 3 && r->object == 91 && r->put_sequence == 23);
    return snapshot_ok;
}
static int efs_client_rpc_getchunks_fileid(efs_export_id_t export_id, efs_ino_t ino,
                                            uint64_t generation, uint32_t start,
                                            struct efs_chunk_rec *row, uint32_t *count,
                                            uint64_t *resolved)
{
    (void)row;
    assert(export_id == 1 && ino == 4097 && generation == 3 && !start && *count == 1);
    check_deadline();
    assert(!efs_client_rpc_past_deadline());
    *resolved = generation;
    *count = returned_rows;
    return EFS_OK;
}
static int efs_client_put_retry_admitted(efs_ino_t ino, uint32_t ci, uint64_t object, uint64_t seq)
{
    assert(ino == 4097 && !ci && object == 91 && seq == 23);
    check_deadline();
    ++ticket_queries;
    if (publish_during_ticket) inode_revision += 2;
    return ticket_admitted;
}
''' + delegation[delegation.index('static int shared_authority('):] + r'''
static void shared_error_controls(struct efs_file_delegation *f)
{
    struct fuse_file_info fi = {0};
    scenario = 11;
    handle.delegation = f;
    for (int variant = 0; variant < 15; ++variant) {
        now = 100000;
        inherited = variant == 1 || variant == 8 ? now + 12 : 0;
        rpc_until = inherited;
        struct efs_wait_scope writer;
        efs_wait_scope_enter(&writer, inherited);
        closing_view = (struct efs_delegation_view){.phase=EFS_DELEG_SHARED, .revision=7};
        f->handles = f->admitted = 1;
        f->grant = 0;
        f->exclusive = f->retain = f->blocked = 0;
        ticket_queries = returned_rows = 0;
        snapshot_ok = ticket_admitted = 1;
        view_cost = publish_during_ticket = 0;
        inode_revision = 81; image_epoch=3;
        uint64_t cookie = efs_delegation_shared_write_begin(&fi);
        assert(cookie && rpc_until == inherited);
        report_sequence = 27;
        efs_last_unknown_report = (struct efs_unknown_report){
            .ino=4097, .generation=3, .object=91, .cache_seq=65, .put_sequence=23,
            .session=caller, .publication={.mint_ns=83, .seq=27}
        };
        efs_delegation_flush_unknown(&fi, cookie);
        f->admitted = 0;
        efs_wait_scope_leave(&writer);
        struct efs_wait_scope outer;
        efs_wait_scope_enter(&outer, inherited);
        switch (variant) {
        case 2: ++closing_view.revision; break;
        case 3: returned_rows = 1; break; /* peer published to the former hole */
        case 4: snapshot_ok = 0; break;
        case 5: ticket_admitted = 0; break;
        case 6: ++report_sequence; break;
        case 7: f->handles++; break;
        case 8: view_cost = 12; break; /* exact inherited ceiling during view */
        case 9: f->admitted++; break;
        case 10: rpc_until = inherited = now; break;
        case 11: inode_revision += 2; break; /* peer writes then cuts back to empty */
        case 12: publish_during_ticket = 1; break;
        case 13: ++image_epoch; break;
        case 14: efs_wait_cancel(efs_wait_record()); break;
        }
        struct efs_wait_scope probe = {0};
        int consumed = efs_delegation_shared_write_failed(&fi, &probe);
        assert(consumed == (variant < 2));
        assert(rpc_until == inherited);
        assert(ticket_queries == (variant < 2 || variant == 5 || (variant >= 11 && variant <= 13)));
        assert(f->failed_flush.object == 91 && f->failed_flush.put_sequence == 23);
        if (variant == 8) {
            struct efs_wait fallback;
            efs_wait_begin(&fallback);
            assert(efs_wait_until(&fallback, NULL) == inherited);
            efs_wait_end(&fallback, NULL);
        }
        efs_wait_scope_leave(&probe);
        struct efs_wait_scope second = {0};
        assert(!efs_delegation_shared_write_failed(&fi, &second));
        efs_wait_scope_leave(&second);
        efs_wait_scope_leave(&outer);
    }
    rpc_until = inherited = view_cost = 0;
    f->admitted = 0;
}
static void close_controls(struct efs_file_delegation *f)
{
    scenario = 10;
    struct fuse_file_info fi = {0};
    handle.delegation = f;
    for (int variant=0; variant<15; variant++) {
        closing_view = (struct efs_delegation_view){.phase=EFS_DELEG_EXCLUSIVE, .owner=1, .revision=4, .grant=3};
        now=100000;
        f->exclusive_revision=4;
        f->grant=3;
        f->exclusive=f->retain=f->handles=1;
        f->admitted=f->blocked=0;
        report_sequence=29;
        uint64_t cookie=efs_delegation_flush_begin(&fi);
        assert(cookie);
        efs_last_unknown_report=(struct efs_unknown_report){.ino=4097,.generation=3,.grant=3,
            .session=caller,.publication={.mint_ns=101,.seq=29}};
        switch (variant) {
        case 1: efs_last_unknown_report.ino++; break;
        case 2: efs_last_unknown_report.generation++; break;
        case 3: efs_last_unknown_report.grant++; break;
        case 4: efs_last_unknown_report.session.session_epoch++; break;
        case 5: efs_last_unknown_report.session.client_uuid[0]++; break;
        case 6: closing_view.grant++; break;
        case 7: closing_view.revision++; break;
        case 8: {
            pthread_t publisher;
            assert(!pthread_create(&publisher, NULL, other_report, NULL));
            assert(!pthread_join(publisher, NULL));
            break;
        }
        case 9: (void)efs_delegation_flush_begin(&fi); break; /* newer explicit sync */
        case 10: closing_view.owner_fenced=1; break;
        case 11: efs_last_unknown_report.ino=0; break; /* definite/unsent */
        case 12: closing_view.phase=EFS_DELEG_RECALL; break; /* actual callback is terminal here */
        case 13: f->handles++; break;
        }
        efs_delegation_flush_unknown(&fi,cookie);
        if (variant == 14) {
            pthread_t reader;
            assert(!pthread_create(&reader, NULL, overlapping_admission, &fi));
            assert(!pthread_join(reader, NULL));
            assert(!f->admitted && !f->flush_cookie);
        }
        f->handles--;
        flushes=commands=views=0;
        int rc=reconcile(f,0,CLOSE_DESCRIPTION);
        if (!variant) {
            assert(rc==EFS_ERR_IO && !flushes && !commands && !f->flush_cookie && f->retain && f->exclusive);
            /* The later real recall uses the normal drain. Its terminal error
             * leaves the same grant retained and cannot grant the peer access. */
            closing_view.phase=EFS_DELEG_RECALL;
            assert(reconcile(f,0,0)==EFS_ERR_FENCED && flushes==1 && commands==1 && f->blocked);
        } else if (variant == 13) { /* opened again before this close was handled: nothing drained or given back */
            assert(rc==EFS_OK && !flushes && !commands && f->exclusive && f->retain && !f->blocked);
        } else {
            assert(rc==EFS_ERR_FENCED && flushes==1 && commands==(variant==12) && !f->flush_cookie);
        }
    }
}
static void held_exclusive(struct efs_file_delegation *f, unsigned handles)
{
    scenario = 12;
    now = 100000;
    flushes = commands = views = 0;
    closing_view = (struct efs_delegation_view){.phase=EFS_DELEG_EXCLUSIVE, .owner=1, .revision=4, .grant=3};
    f->exclusive_revision = 4;
    f->grant = 3;
    f->exclusive = f->retain = 1;
    f->handles = handles;
    f->admitted = f->blocked = f->flush_cookie = 0;
    f->uses = f->lost = f->own_loss = 0;
}
static void reopen_controls(struct efs_file_delegation *f)
{
    /* open() during the close's drain: no SURRENDER, admission open again */
    held_exclusive(f, 0);
    reopened_in_drain = f;
    assert(reconcile(f, 0, CLOSE_DESCRIPTION) == EFS_OK);
    reopened_in_drain = NULL;
    assert(flushes == 1 && !commands && f->exclusive && !f->blocked && f->handles == 1);

    /* SURRENDER already sent: not a loss, the next data operation asks */
    held_exclusive(f, 0);
    assert(reconcile(f, 0, CLOSE_DESCRIPTION) == EFS_OK);
    assert(commands == 1 && !f->exclusive && !f->lost && f->own_loss == 2);

    /* the close declines an offer it never acknowledged: not a loss either */
    held_exclusive(f, 0);
    closing_view.phase = EFS_DELEG_OFFER;
    f->exclusive = f->retain = 0;
    f->grant = 0;
    assert(reconcile(f, 0, CLOSE_DESCRIPTION) == EFS_OK);
    assert(commands == 1 && !f->lost && f->own_loss == 2);

    /* the close's SURRENDER is refused because a peer asked first: that is a loss */
    held_exclusive(f, 0);
    refuse_surrender = 1;
    assert(reconcile(f, 0, CLOSE_DESCRIPTION) == EFS_OK);
    refuse_surrender = 0;
    assert(commands == 2 && !f->exclusive && f->lost == 1 && !f->own_loss);

    /* K488: the close's SURRENDER was applied and answered STALE when asked again: its own doing, not a loss */
    held_exclusive(f, 0);
    resent_surrender = 1;
    assert(reconcile(f, 0, CLOSE_DESCRIPTION) == EFS_OK);
    resent_surrender = 0;
    assert(commands == 1 && !f->exclusive && !f->lost && f->own_loss == 2);

    /* a new grant before this mount read the end of the one its own change ended: a peer's recall is a loss */
    held_exclusive(f, 1);
    f->own_loss = 1;
    f->own_grant = 3;
    closing_view.grant = 5;
    closing_view.revision = 6;
    assert(reconcile(f, 0, 0) == EFS_OK && f->exclusive && f->grant == 5);
    closing_view = (struct efs_delegation_view){.phase=EFS_DELEG_SHARED, .revision=8};
    assert(reconcile(f, 0, 0) == EFS_OK && !f->exclusive && f->lost == 1 && !f->own_loss);

    /* unmount gives the rights back although a RELEASE never came */
    held_exclusive(f, 1);
    assert(reconcile(f, 0, CLOSE_ALL) == EFS_OK && commands == 1 && !f->exclusive);
    f->handles = f->lost = f->uses = f->own_loss = 0;
}
int main(void)
{
    struct efs_file_delegation f = {.ino=4097, .gen=3, .references=1, .transition=PTHREAD_MUTEX_INITIALIZER};
    efs_cv_init(&f.changed);
    shared_error_controls(&f);
    close_controls(&f);
    reopen_controls(&f);
    f.blocked=f.handles=f.exclusive=f.retain=0;
    for (scenario = 0; scenario < 5; ++scenario) {
        now = 100000;
        views = applies = after_access = 0;
        if (scenario < 3 && scenario != 1) { /* a plain open of a shared file sends no command */
            assert(reconcile(&f, 1, 0) == EFS_OK && !applies && now == 100000 && !f.exclusive);
            views = 0;
        }
        int rc = reconcile(&f, OPEN_CACHE, 0);
        if (scenario < 2) {
            assert(rc == EFS_ERR_NO_QUORUM && now == 100000 + EFS_WAIT_B_MS);
            assert(applies > 1 && views >= applies && !f.exclusive);
        } else if (scenario == 2) {
            assert(rc == EFS_OK && applies == 2 && !f.exclusive);
        } else if (scenario == 3) {
            assert(rc == EFS_OK && applies == 1 && views == 2 && !f.exclusive);
        } else {
            assert(rc == EFS_ERR_NO_QUORUM && now == 100000 + EFS_WAIT_B_MS && !applies);
        }
    }
    f.handles = 1;
    for (scenario = 5; scenario <= 8; ++scenario) {
        now = 100000;
        views = commands = flushes = 0;
        int rc = reconcile(&f, scenario == 5, 0);
        assert(flushes == 1);
        if (scenario == 5)
            assert(rc == EFS_OK && commands == 1 && views == 2 && f.exclusive && !f.blocked && f.grant == 81);
        else if (scenario == 6)
            assert(rc == EFS_OK && commands == 1 && views == 2 && !f.exclusive && !f.blocked);
        else
            assert(rc == (scenario == 7 ? EFS_ERR_NET : EFS_ERR_BUSY) && !commands && views == 1 && f.blocked);
    }
    scenario=9;
    now=100000;
    views=commands=flushes=0;
    assert(reconcile(&f,1,0)==EFS_ERR_NO_QUORUM && now==120000+EFS_WAIT_B_MS);
    assert(!flushes && !commands && !rpc_until);

    /* The caller's earlier ceiling applies even when the recall advances. */
    now = 100000;
    inherited = 125000;
    efs_client_rpc_set_deadline_ms(inherited);
    assert(reconcile(&f, 1, 0) == EFS_ERR_NO_QUORUM);
    assert(now == inherited && rpc_until == inherited);

    /* An expired deadline cannot enter the lock's untimed branch. */
    views = 0;
    assert(reconcile(&f, 1, 0) == EFS_ERR_NO_QUORUM && !views && rpc_until == inherited);
    now = 100000;
    struct efs_wait_scope outer;
    efs_wait_scope_enter(&outer, inherited);
    efs_wait_cancel(efs_wait_record());
    assert(reconcile(&f, 1, 0) == EFS_ERR_NO_QUORUM && !views && rpc_until == inherited);
    efs_wait_scope_leave(&outer);

    /* A successful command and a terminal flush error both restore the caller. */
    scenario = 3;
    applies = after_access = 0;
    assert(reconcile(&f, OPEN_CACHE, 0) == EFS_OK && applies == 1 && rpc_until == inherited);
    scenario = 8;
    commands = flushes = 0;
    assert(reconcile(&f, 0, 0) == EFS_ERR_BUSY && flushes == 1 && !commands);
    assert(rpc_until == inherited);
    pthread_mutex_destroy(&f.transition);
    return 0;
}
'''


# Run the actual barrier cleanup against a concurrent compare loss. A new
# request at the same FileID never becomes this request's cancellation target.
BARRIER_END = r'''
#include "delegation_wait.h"
#include "efs/metadata.h"
#include <assert.h>
#include <string.h>
''' + structure(client, 'efs_delegation_view') + '\n' + structure(delegation, 'barrier_cleanup') + r'''
static const struct efs_opid id = {.client_uuid={11}, .session_epoch=8, .seq=13};
static uint64_t now, deadline, revision;
static int reads, sends, mode;
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
static void efs_client_rpc_set_deadline_ms(uint64_t t) { deadline=t; }
uint64_t efs_net_deadline_ms(void) { return deadline; }
uint64_t efs_wait_now_ms(void) { return now; }
int efs_wait_sleep(pthread_cond_t *c, pthread_mutex_t *m, uint64_t u)
{ (void)c; (void)m; (void)u; assert(0); return 0; }
static void check(efs_ino_t ino,uint64_t gen,const struct efs_opid *caller)
{
    assert(ino==4097 && gen==3 && !memcmp(caller,&id,sizeof(id)));
}
#define efs_client_delegation_view_retry efs_client_delegation_view
static int efs_client_delegation_view(efs_ino_t ino,uint64_t gen,const struct efs_opid *caller,
                                      struct efs_delegation_view *v)
{
    check(ino,gen,caller);
    reads++;
    *v=(struct efs_delegation_view){.revision=revision,.barrier=!(mode==1 && reads>1)};
    return EFS_OK;
}
static int efs_client_delegation_apply(efs_ino_t ino,uint64_t gen,const struct efs_opid *caller,
                                       unsigned op,uint64_t expected,uint64_t detail)
{
    check(ino,gen,caller);
    assert(op==EFS_DELEG_BARRIER_CANCEL && !detail && expected==revision);
    sends++;
    assert(mode==3 || (deadline && now<deadline));
    ++revision;
    if (mode==4)
        return EFS_ERR_FENCED;
    if (mode==2)
        now+=1000;
    return mode==0 && sends==2 ? EFS_OK : EFS_ERR_STALE;
}
''' + delegation[delegation.index('static int cancel_barrier('):
                 delegation.index('static void cleanup_add(')] + r'''
int main(void)
{
    for (mode=0;mode<=4;++mode) {
        struct barrier_cleanup c={.ino=4097,.generation=3,.id=id,.sent_revision=17,.issued=1};
        now=100000;
        deadline=mode==2 ? now+2000 : 0;
        const uint64_t prior=deadline;
        revision=18;
        sends=reads=0;
        int rc=cancel_barrier(&c,mode==3 ? 0 : now+EFS_WAIT_B_MS);
        if (mode==0)
            assert(rc==EFS_OK && sends==2 && reads==2);
        if (mode==1)
            assert(rc==EFS_OK && sends==1 && reads==2);
        if (mode==2)
            assert(rc==EFS_ERR_NO_QUORUM && now==prior && sends==2);
        if (mode==3)
            assert(rc==EFS_ERR_STALE && sends==1 && reads==1);
        if (mode==4)
            assert(rc==EFS_ERR_FENCED && sends==1 && reads==1);
        assert(deadline==prior);
    }
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k171-progress-') as d:
    d = Path(d)
    if not sys.argv[1:]:
        from delegation_lifetime import lifetime_source
        passed(run(build(d, 'delegation-lifetime', lifetime_source(root), [])), 'delegation lifetime')
        from delegation_refused_read import refused_read_source
        passed(run(build(d, 'refused-read', refused_read_source(root), [])), 'reads beside a refused flush')
        from delegation_attr_wake import CASES, attr_wake_source
        exe = build(d, 'attr-wake', attr_wake_source(root), [])
        for case in CASES:
            passed(run(exe, [case]), 'release wakes a parked lookup: ' + case)
        r = run(build(d, 'refused-read-uncounted', refused_read_source(root, mutant=True), []))
        assert r.returncode and 'flush runs beside a cached read' in r.stderr, (r.returncode, r.stderr[-2000:])
        passed(run(build(d, 'barrier-end', BARRIER_END, ['-DEFS_WAIT_HOOKS'])), 'metadata barrier release')
        passed(run(build(d, 'shared-access', ACCESS, ['-DEFS_WAIT_HOOKS'])), 'shared ACCESS budget')
    exe = build(d, 'stepped', STEPPED, ['-DEFS_WAIT_HOOKS'])
    r = run(exe, sys.argv[1:])
    passed(r, 'stepped')
    if not sys.argv[1:]:
        assert 'RAN 68\n' in r.stdout, r.stdout
        once = between(r.stderr, 'once')
        assert once == ['append-wait ino=9 waited_ms=1000 holder_ino=7 holder_op=closer '
                        'held_ms=1000 progress_ms_ago=500 step_bound_ms=0'], once
        assert between(r.stderr, 'short') == []
        assert [x for x in between(r.stderr, 'cancel') if 'timeout' in x] == []
        gave_up = between(r.stderr, 'timeout')
        assert gave_up[-1] == ('append-wait-timeout ino=9 waited_ms=90000 holder_ino=7 '
                               'holder_op=closer held_ms=90000 progress_ms_ago=90000 '
                               'step_bound_ms=60000'), gave_up
        # Aborts on purpose: not under memcheck, which would report the exit.
        for name, message in DIE.items():
            r = run(exe, ['die', name], prefix=[])
            assert r.returncode != 0 and f'progress-contract broken: {message}\n' in r.stderr, \
                (name, r.returncode, r.stderr[-2000:])
    # A product build logs a leaked watch and goes on; the other breaks, and a
    # fault build for the leak too, still abort.
    left = 'progress-contract broken: a record left while it is watched'
    exe = build(d, 'product', STEPPED, ['-DEFS_WAIT_HOOKS', '-DEFS_WATCH_LEAK_ABORT=0'])
    r = run(exe, ['die', 'leave_watched'])
    assert r.returncode == 0 and 'SURVIVED\n' in r.stderr and \
        r.stderr.count(left + ', unlinked and continuing (watches=2 ') == 1, \
        (r.returncode, r.stderr[-2000:])
    for name in ('leave_joined', 'leave_open_step', 'leave_holding'):
        r = run(exe, ['die', name], prefix=[])
        assert r.returncode != 0 and f'progress-contract broken: {DIE[name]}\n' in r.stderr, \
            (name, r.returncode, r.stderr[-2000:])
    exe = build(d, 'faults', STEPPED, ['-DEFS_WAIT_HOOKS', '-DEFS_WATCH_LEAK_ABORT=0',
                                       '-DEFS_FAULTS=1'])
    r = run(exe, ['die', 'leave_watched'], prefix=[])
    assert r.returncode != 0 and left + '\n' in r.stderr, (r.returncode, r.stderr[-2000:])
    exe = build(d, 'threads', THREADS, ['-DEFS_WAIT_B_MS=200'])
    passed(run(exe), 'threaded')
print('K171 progress waits: stepped-clock cases, contract aborts, log lines and threads PASS')
