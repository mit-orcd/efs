#!/usr/bin/env python3
"""The PUT window wait: without a wait scope it ends at the earlier of its own
bound and the caller's deadline; in one (K171) it ends B after the later of its
start and the progress of the windows open at entry. A reader has no scope: its
wait ends at 8 s or the thread's deadline, whatever the openers do.

K249's mark wait (put_win_wait_marked) in a scope stalled past B, no deadline: behind a window without a
record (an uploader with no scope) it starts its B at its own begin and ends B later without its mark, also when
a foreign window's close wakes it before B (its B is not re-anchored at each look); behind a
window with a record whose last event is old it ends at its first look ("Waits in series" kept); the next wait
of the same scope still starts at the scope's stall.

The real put_window.c over the real progress.c, the clock stopped for the scoped
cases. Every case ends with no window open and the mutex free.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap
import linehooks
root = Path(__file__).resolve().parents[1]
source = Path(os.environ.get('PUT_WINDOW_SOURCE', root / 'src/client/put_window.c')).resolve()
code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "progress.h"
''' + linehooks.C + r'''
#include "''' + str(source) + r'''"
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
void efs_buf_pressure_progress(void) {}
#define B EFS_WAIT_B_MS
#define LOAD(x) __atomic_load_n(&(x),__ATOMIC_ACQUIRE)
#define STORE(x,v) __atomic_store_n(&(x),v,__ATOMIC_RELEASE)

/* A flusher: opens, progresses and closes when told to, in one wait scope. */
enum { OPEN = 1, EVENT, CLOSE, QUIT };
struct holder { pthread_t th; efs_ino_t ino; int scoped, cmd; unsigned seq, ack; uint64_t wseq; };
static void *hold(void *arg) {
    struct holder *h = arg;
    struct efs_wait_scope scope;
    if (h->scoped) efs_wait_scope_enter(&scope, 0);
    for (unsigned n = 1;; n++) {
        UNTIL(LOAD(h->seq) >= n);
        int cmd = h->cmd;
        if (cmd == OPEN) assert(put_win_open(h->ino, 0, h->wseq) == EFS_OK);
        if (cmd == EVENT) efs_wait_event();
        if (cmd == CLOSE) put_win_close(h->ino, 0);
        if (cmd == QUIT && h->scoped) efs_wait_scope_leave(&scope);
        STORE(h->ack, n);
        if (cmd == QUIT) return NULL;
    }
}
static void tell(struct holder *h, int cmd) {
    h->cmd = cmd;
    STORE(h->seq, h->seq + 1);
    UNTIL(LOAD(h->ack) == h->seq);
}
static void start(struct holder *h) { assert(!pthread_create(&h->th, NULL, hold, h)); tell(h, OPEN); }
static void quit(struct holder *h) { tell(h, QUIT); assert(!pthread_join(h->th, NULL)); }

struct waiter {
    pthread_t th; efs_ino_t ino; int scoped, reader; unsigned max_ms; uint64_t deadline;
    int rc, done;
};
static void *wait_for(void *arg) {
    struct waiter *w = arg;
    struct efs_wait_scope scope;
    deadline = w->deadline;
    if (w->scoped) efs_wait_scope_enter(&scope, 0);
    w->rc = w->reader ? efs_dcache_put_win_wait(w->ino, 0, 0, 0) : put_win_wait(w->ino, w->max_ms);
    if (w->scoped) efs_wait_scope_leave(&scope);
    STORE(w->done, 1);
    return NULL;
}
static void block(struct waiter *w) {
    unsigned n = SLEPT();
    assert(!pthread_create(&w->th, NULL, wait_for, w));
    UNTIL(SLEPT() > n);
    assert(!LOAD(w->done));
}
static void end(struct waiter *w, int rc) {
    UNTIL(LOAD(w->done));
    assert(!pthread_join(w->th, NULL));
    assert(w->rc == rc);
    assert(!pthread_mutex_trylock(&put_win_mu));
    pthread_mutex_unlock(&put_win_mu);
}
static void advance(uint64_t ms, unsigned stay) { advance_line(&put_win_mu, &put_win_cv, ms, stay); }
/* A close renews at the time the waiter sees it: have it look before the clock moves. */
static void closes(struct holder *h) { tell(h, CLOSE); advance(0, 1); }
#define WAITING(w) assert(!LOAD((w).done))

static void without_a_scope(void) {
    struct holder h = { .ino = 1 };
    start(&h);
    struct waiter w = { .ino = 1, .max_ms = 100 };      /* its own bound */
    block(&w); advance(99, 1); WAITING(w); advance(1, 0); end(&w, EFS_ERR_BUSY);
    w = (struct waiter){ .ino = 1, .max_ms = 8000, .deadline = fake_now + 30 };
    block(&w); advance(30, 0); end(&w, EFS_ERR_BUSY);   /* the caller's deadline */
    w = (struct waiter){ .ino = 1, .max_ms = 8000, .deadline = fake_now };
    assert(!pthread_create(&w.th, NULL, wait_for, &w)); end(&w, EFS_ERR_BUSY);
    w = (struct waiter){ .ino = 1, .max_ms = 5 * B };   /* progress is not looked at */
    block(&w); advance(2 * B, 1); WAITING(w);
    tell(&h, CLOSE); end(&w, 1);
    w = (struct waiter){ .ino = 1, .max_ms = 100 };
    assert(!pthread_create(&w.th, NULL, wait_for, &w)); end(&w, 0);
    quit(&h);
}
static void a_holders_progress_renews(void) {
    struct holder h = { .ino = 2, .scoped = 1 };
    start(&h);
    struct waiter w = { .ino = 2, .scoped = 1, .max_ms = 10 }; /* max_ms unused */
    block(&w);
    for (int i = 0; i < 4; i++) { advance(9 * B / 10, 1); WAITING(w); tell(&h, EVENT); }
    advance(B - 1, 1); WAITING(w);
    advance(1, 0); end(&w, EFS_ERR_BUSY);
    tell(&h, CLOSE); quit(&h);
}
static void another_inodes_progress_does_not(void) {
    struct holder h = { .ino = 3, .scoped = 1 }, other = { .ino = 4, .scoped = 1 };
    start(&h); start(&other);
    struct waiter w = { .ino = 3, .scoped = 1 };
    block(&w);
    advance(9 * B / 10, 1); tell(&other, EVENT); WAITING(w);
    tell(&other, CLOSE); tell(&other, OPEN);
    advance(B / 10, 0); end(&w, EFS_ERR_BUSY);
    tell(&h, CLOSE); tell(&other, CLOSE); quit(&h); quit(&other);
}
static void a_close_renews_and_a_later_window_does_not(void) {
    struct holder a = { .ino = 5, .scoped = 1 }, b = { .ino = 5, .scoped = 1 };
    struct holder late = { .ino = 5, .scoped = 1 };
    start(&a); start(&b);
    struct waiter w = { .ino = 5, .scoped = 1 };
    block(&w);
    assert(!pthread_create(&late.th, NULL, hold, &late)); tell(&late, OPEN);
    advance(9 * B / 10, 1); closes(&a);        /* one of the two: renewed */
    advance(9 * B / 10, 1); WAITING(w);
    tell(&late, EVENT); tell(&late, CLOSE); tell(&late, OPEN); /* none of it counts */
    advance(B / 10, 0); end(&w, EFS_ERR_BUSY);
    /* All the entry's windows closed, the later one still open: it waits on. */
    w = (struct waiter){ .ino = 5, .scoped = 1 };
    tell(&late, CLOSE);
    block(&w); tell(&late, OPEN);
    advance(0, 1); closes(&b); WAITING(w);
    advance(9 * B / 10, 1); tell(&late, EVENT); WAITING(w);
    advance(B / 10, 0); end(&w, EFS_ERR_BUSY);
    w = (struct waiter){ .ino = 5, .scoped = 1 };
    block(&w); tell(&late, CLOSE); end(&w, 1);
    quit(&a); quit(&b); quit(&late);
}
static void a_window_without_a_scope_renews_by_closing(void) {
    struct holder a = { .ino = 6 }, b = { .ino = 6 };
    start(&a); start(&b);
    struct waiter w = { .ino = 6, .scoped = 1 };
    block(&w);
    advance(9 * B / 10, 1); closes(&a);
    advance(9 * B / 10, 1); WAITING(w);
    tell(&b, CLOSE); end(&w, 1);
    quit(&a); quit(&b);
}
static void only_its_opener_closes_a_window(void) {
    struct holder h = { .ino = 7, .scoped = 1 }, stray = { .ino = 8, .scoped = 1 };
    start(&h); start(&stray);
    put_win_close(7, 0);                       /* no scope: not the opener */
    stray.ino = 7; tell(&stray, CLOSE);     /* another operation: nor this */
    struct waiter w = { .ino = 7, .scoped = 1 };
    block(&w); tell(&h, CLOSE); end(&w, 1);
    stray.ino = 8; tell(&stray, CLOSE);
    quit(&h); quit(&stray);
}
static void the_threads_deadline_ends_a_scoped_wait(void) {
    struct holder h = { .ino = 9, .scoped = 1 };
    start(&h);
    struct waiter w = { .ino = 9, .scoped = 1, .deadline = fake_now + B / 2 };
    block(&w); advance(B / 2, 0); end(&w, EFS_ERR_BUSY);
    tell(&h, CLOSE); quit(&h);
}
static void a_reader_waits_8s_whatever_the_openers_do(void) {
    struct holder h = { .ino = 10, .scoped = 1 };
    struct waiter w = { .ino = 10, .reader = 1 };
    assert(!pthread_create(&w.th, NULL, wait_for, &w)); end(&w, 0); /* none open */
    start(&h);
    w = (struct waiter){ .ino = 11, .reader = 1 };      /* another inode's */
    assert(!pthread_create(&w.th, NULL, wait_for, &w)); end(&w, 0);
    w = (struct waiter){ .ino = 10, .reader = 1 };
    block(&w);
    for (unsigned t = 0; t + B / 2 < 8000; t += B / 2) {
        advance(B / 2, 1); WAITING(w); tell(&h, EVENT);
    }
    advance(B / 2 - 1, 1); WAITING(w);
    advance(1, 0); end(&w, EFS_ERR_BUSY);
    w = (struct waiter){ .ino = 10, .reader = 1 };      /* silence does not cut it to B */
    block(&w); advance(2 * B, 1); WAITING(w);
    advance(8000 - 2 * B, 0); end(&w, EFS_ERR_BUSY);
    w = (struct waiter){ .ino = 10, .reader = 1, .deadline = fake_now + 30 };
    block(&w); advance(30, 0); end(&w, EFS_ERR_BUSY);
    tell(&h, CLOSE); quit(&h);
}

/* K249: a waiter whose scope stalled 2 B before its mark wait (as test_flush_foreign_put_fail.py case s). */
struct marker { pthread_t th; efs_ino_t ino, next_ino; int rc, next_rc, done; unsigned passes; };
static void *mark_wait_stalled(void *arg) {
    struct marker *m = arg;
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    struct efs_wait w0;
    efs_wait_begin(&w0);
    __atomic_add_fetch(&fake_now, 2 * B, __ATOMIC_ACQ_REL); /* nothing advanced since its begin */
    efs_wait_operation_stalled(&w0);
    efs_wait_end(&w0, NULL);
    m->rc = put_win_wait_marked(m->ino, 0, 7);
    if (m->next_ino) m->next_rc = put_win_wait(m->next_ino, 8000); /* the scope's next wait */
    efs_wait_scope_leave(&scope);
    STORE(m->done, 1);
    return NULL;
}
/* The last millisecond of m's B: it must end now (a clean failure, not a hang, if it sleeps again). */
static void ends_now(struct marker *m) {
    unsigned n = SLEPT();
    advance(1, 0);
    UNTIL(LOAD(m->done) || SLEPT() > n);
    assert(LOAD(m->done));
    assert(!pthread_join(m->th, NULL) && m->rc == EFS_ERR_BUSY);
}
/* Start m; returns once it sleeps or has ended. */
static void run_marker(struct marker *m) {
    unsigned n = SLEPT();
    assert(!pthread_create(&m->th, NULL, mark_wait_stalled, m));
    UNTIL(LOAD(m->done) || SLEPT() > n);
}
static void a_mark_wait_behind_no_record_gets_its_own_b(void) {
    assert(put_win_open(12, 0, 7) == EFS_OK);          /* opened without a scope (the reclaim thread): no record */
    struct marker m = { .ino = 12 };
    run_marker(&m);
    assert(!LOAD(m.done));                             /* not BUSY at its first look */
    advance(B - 1, 1); assert(!LOAD(m.done));
    ends_now(&m);                                      /* the mark never came: BUSY B after its own begin, no hang */
    put_win_close(12, 0);
}
static void a_foreign_close_does_not_move_its_b(void) {
    struct holder f = { .ino = 16 };
    start(&f);                                         /* another chunk's window, no record */
    assert(put_win_open(17, 0, 7) == EFS_OK);          /* (17, 0, seq 7): no record */
    struct marker m = { .ino = 17 };
    run_marker(&m);
    assert(!LOAD(m.done));
    advance(B / 2, 1);
    closes(&f);                                        /* wakes the mark wait before B: it looks and sleeps again */
    assert(!LOAD(m.done));
    advance(B / 2 - 1, 1); assert(!LOAD(m.done));
    ends_now(&m);                                      /* still B after its own begin, not after the wake */
    put_win_close(17, 0);
    quit(&f);
}
static void a_mark_wait_behind_an_old_record_ends_at_its_first_look(void) {
    struct holder h = { .ino = 13, .scoped = 1, .wseq = 7 };
    start(&h);                                         /* (13, 0, seq 7), its record */
    tell(&h, EVENT);                                   /* its last event; the waiter's 2 B of stall follow */
    struct marker m = { .ino = 13 };
    run_marker(&m);
    assert(LOAD(m.done));                              /* no sleep: the series rule holds for a window with a record */
    assert(!pthread_join(m.th, NULL) && m.rc == EFS_ERR_BUSY);
    tell(&h, CLOSE); quit(&h);
}
static void the_next_wait_still_starts_at_the_stall(void) {
    struct holder g = { .ino = 15 };
    start(&g);                                         /* (15, 0): open, no record, not closed during the wait */
    assert(put_win_open(14, 0, 7) == EFS_OK);          /* (14, 0, seq 7): no record */
    struct marker m = { .ino = 14, .next_ino = 15 };
    run_marker(&m);
    assert(!LOAD(m.done));
    unsigned n = SLEPT();
    put_win_marked(14, 0, 7);                          /* the mark comes */
    UNTIL(LOAD(m.done) || SLEPT() > n);
    assert(LOAD(m.done));                              /* the window wait ended at its first look: it began at the stall */
    assert(!pthread_join(m.th, NULL) && m.rc == 1 && m.next_rc == EFS_ERR_BUSY);
    put_win_close(14, 0);
    tell(&g, CLOSE); quit(&g);
}

int main(void) {
    fake_now = 1000;
    a_mark_wait_behind_no_record_gets_its_own_b();
    a_foreign_close_does_not_move_its_b();
    a_mark_wait_behind_an_old_record_ends_at_its_first_look();
    the_next_wait_still_starts_at_the_stall();
    without_a_scope();
    a_holders_progress_renews();
    another_inodes_progress_does_not();
    a_close_renews_and_a_later_window_does_not();
    a_window_without_a_scope_renews_by_closing();
    only_its_opener_closes_a_window();
    the_threads_deadline_ends_a_scoped_wait();
    a_reader_waits_8s_whatever_the_openers_do();
    assert(!put_wins && !put_win_total);
    puts("PUT window: own bound and caller deadline without a scope; in one, B after the entry "
         "windows' progress or close; a reader 8 s; closes by the opener only; a mark wait in a stalled scope: "
         "own B behind no record (a foreign close does not move it), first look behind an old record, the next wait at the stall PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-put-window-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = str(p.with_suffix(''))
    cmd = shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall',
        '-Wextra', '-Werror', '-Wno-unused-function', '-pthread', '-I' + str(root / 'include'),
        '-I' + str(root / 'src/client'), '-DEFS_WAIT_B_MS=1000u', '-DEFS_WAIT_HOOKS',
        str(root / 'src/client/progress.c')]
    subprocess.run(cmd + [str(p), '-o', exe], check=True)
    subprocess.run(wrap() + [exe], check=True, timeout=5)
