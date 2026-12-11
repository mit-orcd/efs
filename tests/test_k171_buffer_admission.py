#!/usr/bin/env python3
"""K171: writers short of buffer room are admitted in order of registration, the
head's wait is renewed by a new low of what it is short of, every queued wait by
a body's first acknowledged upload and by a committed body's return, and demand reads and drains allocate whoever is queued.
K333: while the head's request fits, others reserve what fits beside it in both budgets, never the head's own room.

The real pool of bufpool.c over the real progress.c with a stopped clock. The
admission loop of efs_fuse/write.c is not here (test_pressure_wait_budget.py).
"""
from pathlib import Path
import os,shlex,subprocess,tempfile
from sanitize_env import cflags, wrap
import linehooks
root=Path(__file__).resolve().parents[1]
pool=Path(os.environ.get('EFS_BUFPOOL_SOURCE',root/'src/client/bufpool.c')).resolve()
w=Path(os.environ.get('EFS_K171_WRITE_SOURCE',root/'src/client/write.c')).read_text()
a=w.index('static int dcache_body_first_put(');first_put=w[a:w.index('\n}',a)+2]
code=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "progress.h"
'''+linehooks.C+r'''
#include "'''+str(pool)+r'''"
uint64_t efs_dcache_puts_done(void){return 0;}
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
uint64_t efs_net_deadline_ms(void){return 0;} /* progress.c */
#define B EFS_WAIT_B_MS
#define MB (1u << 20)
#define LOAD(x) __atomic_load_n(&(x),__ATOMIC_ACQUIRE)
#define STORE(x,v) __atomic_store_n(&(x),v,__ATOMIC_RELEASE)
/* The shape of the admission loop: reset, try, wait. A storm is a notification
 * before every wait. It holds what it reserved until told to go. */
struct writer {
    pthread_t th; uint64_t bytes, end, next; int scoped, storm; int rc, done, go, stormed;
};
static void *admit(void *arg) {
    struct writer *c = arg;
    struct efs_wait_scope scope;
    struct efs_buf_pressure_waiter w;
    if (c->scoped) efs_wait_scope_enter(&scope, 0);
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(c->bytes, 0);
    for (;;) {
        efs_buf_pressure_reset();
        c->rc = efs_buf_reserve_request(c->bytes, 0);
        if (c->rc != EFS_ERR_BUSY) break;
        if (c->storm) { efs_buf_pressure_progress(); STORE(c->stormed, 1); sched_yield(); }
        c->rc = efs_buf_pressure_wait(LOAD(c->end)); /* the main thread ends an unscoped wait by it */
        if (c->rc != EFS_OK) break;
    }
    efs_buf_pressure_end(&w);
    if (c->scoped) { /* when a wait the call begins now would give up */
        struct efs_wait next;
        efs_wait_begin(&next);
        c->next = efs_wait_until(&next, NULL);
    }
    STORE(c->done, 1);
    UNTIL(LOAD(c->go));
    efs_buf_unreserve();
    if (c->scoped) efs_wait_scope_leave(&scope);
    return NULL;
}
static void run(struct writer *c) { assert(!pthread_create(&c->th, NULL, admit, c)); }
static void block(struct writer *c) { unsigned n = SLEPT(); run(c); UNTIL(SLEPT() > n); assert(!LOAD(c->done)); }
static void end(struct writer *c) { UNTIL(LOAD(c->done)); STORE(c->go, 1); assert(!pthread_join(c->th, NULL)); }
#define DONE(c) LOAD((c).done)
static void advance(uint64_t ms, unsigned stay) { advance_line(&g_bp_mu, &g_pressure_cv, ms, stay); }

/* The pool is 32 MiB; `held` MiB of it is taken, one body per MiB. */
static void *body[32];
static int held;
static void hold_mb(int n) { while (held < n) { body[held] = efs_buf_alloc(MB); assert(body[held]); held++; } }
static void drop(void) { assert(held); efs_buf_free(body[--held], MB); }
static void quiet(void) {
    while (held) drop();
    assert(!g_live && !g_reserved && !g_pressure_waiters);
}
static int reserve(uint64_t bytes) {
    int rc = efs_buf_reserve_request(bytes, 0);
    if (!rc) efs_buf_unreserve();
    return rc;
}

static void nobody_takes_the_heads_room(void) {
    hold_mb(10);
    struct writer a = { .bytes = 28 * MB };
    struct writer b = { .bytes = 1 * MB };
    block(&a);
    assert(reserve(MB) == EFS_ERR_BUSY);     /* it would fit */
    block(&b);                               /* queued behind: it waits too */
    assert(!efs_buf_alloc_prefetch(EFS_CHUNK_SIZE));
    void *read = efs_buf_alloc_read(EFS_CHUNK_SIZE), *write = efs_buf_alloc(EFS_CHUNK_SIZE);
    efs_buf_drain_enter();
    void *copy = efs_buf_alloc(EFS_CHUNK_SIZE);
    efs_buf_drain_leave();
    assert(read && write && copy);           /* never refused for a queued writer */
    efs_buf_free(read, EFS_CHUNK_SIZE); efs_buf_free(write, EFS_CHUNK_SIZE);
    efs_buf_free(copy, EFS_CHUNK_SIZE);
    while (held > 4) drop();                 /* room for the head */
    UNTIL(DONE(a)); assert(a.rc == EFS_OK && !DONE(b));
    end(&a); end(&b); assert(b.rc == EFS_OK);
    void *p = efs_buf_alloc_prefetch(EFS_CHUNK_SIZE); assert(p);
    efs_buf_free(p, EFS_CHUNK_SIZE);
    quiet();
}
static void a_request_that_never_fits_blocks_nobody(void) {
    struct writer a = { .bytes = 40 * MB };
    block(&a);
    assert(reserve(MB) == EFS_OK);
    STORE(a.end, 0); /* it ends at its own bound */
    struct writer b = { .bytes = MB };
    run(&b); end(&b); assert(b.rc == EFS_OK && !DONE(a));
    __atomic_add_fetch(&fake_now, 100, __ATOMIC_ACQ_REL);
    efs_buf_pressure_progress();
    assert(!DONE(a));
    STORE(a.end, 1); efs_buf_pressure_progress(); end(&a); assert(a.rc == EFS_ERR_BUSY);
    quiet();
}
static void a_head_that_leaves_wakes_the_next_and_renews_nobody(void) {
    hold_mb(10);
    struct writer a = { .bytes = 28 * MB };
    struct writer b = { .bytes = 4 * MB, .scoped = 1 };
    a.end = fake_now + 4 * B / 5;
    block(&a); block(&b);
    advance(4 * B / 5, 0);                   /* a ends; b, now head, fits */
    end(&a); assert(a.rc == EFS_ERR_BUSY);
    end(&b); assert(b.rc == EFS_OK);
    a = (struct writer){ .bytes = 28 * MB, .end = fake_now + 4 * B / 5 };
    b = (struct writer){ .bytes = 28 * MB, .scoped = 1 };
    block(&a); block(&b);
    advance(4 * B / 5, 1); end(&a);
    advance(B / 5, 0); end(&b); assert(b.rc == EFS_ERR_BUSY); /* B after its start */
    quiet();
}
/* The head's room is there at its first look as head (the one ahead left), so
 * no new low renews: only its reservation does. */
static void a_reservation_renews_those_behind(void) {
    hold_mb(30);
    struct writer x = { .bytes = 28 * MB, .end = fake_now + 4 * B / 5 };
    struct writer a = { .bytes = 2 * MB, .scoped = 1 };
    struct writer b = { .bytes = 31 * MB, .scoped = 1 };
    block(&x); block(&a); block(&b);
    advance(4 * B / 5, 1);                   /* x ends, a reserves */
    UNTIL(DONE(a)); assert(a.rc == EFS_OK);
    advance(4 * B / 5, 1); assert(!DONE(b)); /* past B from its start */
    advance(B / 5, 0); end(&b); assert(b.rc == EFS_ERR_BUSY);
    end(&x); assert(x.rc == EFS_ERR_BUSY);
    end(&a); quiet();
}
static void only_a_new_low_renews_the_head(void) {
    hold_mb(30);
    struct writer a = { .bytes = 20 * MB, .scoped = 1 };
    block(&a);
    for (int i = 0; i < 6; i++) {            /* short 17 .. 12, past several B */
        advance(9 * B / 10, 1); assert(!DONE(a));
        drop(); advance(0, 1);
    }
    advance(9 * B / 10, 1); assert(!DONE(a));
    hold_mb(held + 1); drop(); advance(0, 1); /* up and down to the same low */
    advance(B / 10, 0); end(&a); assert(a.rc == EFS_ERR_BUSY);
    quiet();
}
/* F3: what brings the head nearer is progress for those queued behind it. */
static void the_heads_progress_renews_those_behind(void) {
    hold_mb(30);
    struct writer a = { .bytes = 20 * MB, .scoped = 1 };
    struct writer b = { .bytes = 20 * MB, .scoped = 1 };
    block(&a); block(&b);
    for (int i = 0; i < 4; i++) {            /* a short 18 .. 15 */
        advance(9 * B / 10, 2); assert(!DONE(a) && !DONE(b));
        drop(); advance(0, 2);
    }
    advance(9 * B / 10, 2); assert(!DONE(a) && !DONE(b));
    advance(B / 10, 0); end(&a); end(&b);    /* B after the last new low */
    assert(a.rc == EFS_ERR_BUSY && b.rc == EFS_ERR_BUSY);
    quiet();
}
/* The head's mark can be taken before its own drain's copies: use then comes down as records commit without reaching
 * it. Each body a commit returns is progress, for those behind too. Use that goes up and down without one - drain copies
 * of PUTs whose REPORT fails - is not: the waits end B after the last return. */
static void a_returned_body_renews_the_queue(void) {
    hold_mb(14);
    struct writer a = { .bytes = 20 * MB, .scoped = 1 };
    struct writer b = { .bytes = 20 * MB, .scoped = 1 };
    block(&a); block(&b);                    /* the mark: short 2 */
    hold_mb(30);                             /* short 18 */
    for (int i = 0; i < 4; i++) {            /* 17 .. 14 */
        advance(9 * B / 10, 2); assert(!DONE(a) && !DONE(b));
        drop(); efs_buf_pressure_renew(); advance(0, 2);
    }
    advance(9 * B / 10, 2); assert(!DONE(a) && !DONE(b));
    drop(); drop(); hold_mb(30); drop(); advance(0, 2);
    advance(B / 10, 0); end(&a); end(&b);    /* B after the last return */
    assert(a.rc == EFS_ERR_BUSY && b.rc == EFS_ERR_BUSY);
    /* Their B went in the queue since that return: the drain either runs next gets none of its own. */
    assert(a.next == fake_now && b.next == fake_now);
    /* One that never fits holds nobody out: the returns of the others' bytes do not keep it. */
    struct writer never = { .bytes = 40 * MB, .scoped = 1 };
    block(&never);
    advance(9 * B / 10, 1); efs_buf_pressure_renew(); advance(0, 1);
    advance(B / 10, 0); end(&never); assert(never.rc == EFS_ERR_BUSY);
    quiet();
}
/* The PUT path of write.c: an entry's mark, and the pool told of its body's first upload (the call itself:
 * test_fold_observation.py). */
struct dcache_ent { uint8_t room_noted; };
'''+first_put+r'''
static void put_acked(struct dcache_ent *e) { if (dcache_body_first_put(e)) efs_buf_pressure_renew(); }
/* A writer queued behind another's drain: uploads arrive 0.9 B apart and no record commits. Each body's first one is
 * progress for both. */
static void first_uploads_keep_the_queue(void) {
    static struct dcache_ent e[4];
    hold_mb(30);
    struct writer a = { .bytes = 20 * MB, .scoped = 1 };
    struct writer b = { .bytes = 20 * MB, .scoped = 1 };
    block(&a); block(&b);
    for (int i = 0; i < 4; i++) {
        advance(9 * B / 10, 2); assert(!DONE(a) && !DONE(b));
        put_acked(&e[i]); advance(0, 2);
    }
    /* Every REPORT fails: the bodies are dirty again and uploaded again. No wait is renewed by it. */
    for (int i = 0; i < 4; i++) { advance(B / 5, 2); put_acked(&e[i]); advance(0, 2); }
    advance(B / 5 - 1, 2); assert(!DONE(a) && !DONE(b));
    advance(1, 0); end(&a); end(&b);         /* B after the last first upload */
    assert(a.rc == EFS_ERR_BUSY && b.rc == EFS_ERR_BUSY);
    quiet();
}
/* Nothing is acknowledged: the head and the one behind it end B after they began to wait. */
static void nothing_acknowledged_ends_at_b(void) {
    hold_mb(30);
    struct writer a = { .bytes = 20 * MB, .scoped = 1 };
    struct writer b = { .bytes = 20 * MB, .scoped = 1 };
    block(&a); block(&b);
    advance(B - 1, 2); assert(!DONE(a) && !DONE(b));
    advance(1, 0); end(&a); end(&b);
    assert(a.rc == EFS_ERR_BUSY && b.rc == EFS_ERR_BUSY);
    quiet();
}
/* A drain the writer runs itself is asked about first: its waits get what is left of the writer's B, not another. */
static void a_drain_shares_the_waiters_b(void) {
    hold_mb(30);
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    struct efs_buf_pressure_waiter w = {0};
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(20 * MB, 0);
    uint64_t t = fake_now;
    __atomic_add_fetch(&fake_now, B / 2, __ATOMIC_ACQ_REL);
    assert(!efs_buf_pressure_overdue());
    struct efs_wait drain;
    efs_wait_begin(&drain);
    assert(efs_wait_until(&drain, NULL) == t + B);
    efs_buf_pressure_end(&w);
    efs_wait_scope_leave(&scope);
    quiet();
}
static void notifications_do_not_carry_past_the_bound(void) {
    hold_mb(30);
    struct writer a = { .bytes = 20 * MB, .scoped = 1, .storm = 1 };
    run(&a);
    UNTIL(LOAD(a.stormed));                  /* its wait has begun */
    __atomic_add_fetch(&fake_now, B, __ATOMIC_ACQ_REL);
    end(&a); assert(a.rc == EFS_ERR_BUSY);
    quiet();
}

/* The condition before the expiry: the head told at its expiry that its room is
 * there goes on; with room it may not take (queued behind) it is refused. */
static void at_the_expiry_the_heads_room_comes_first(void) {
    hold_mb(30);
    struct efs_wait_scope scope;
    struct efs_buf_pressure_waiter w;
    efs_wait_scope_enter(&scope, 0);
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(MB, 0);
    efs_buf_pressure_reset();
    __atomic_add_fetch(&fake_now, B, __ATOMIC_ACQ_REL);
    efs_buf_pressure_progress();
    assert(efs_buf_pressure_wait(0) == EFS_OK);
    assert(reserve(MB) == EFS_OK);
    efs_buf_pressure_end(&w);
    struct writer a = { .bytes = 20 * MB };  /* the head: unscoped, no end */
    block(&a);
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(MB, 0);
    efs_buf_pressure_reset();
    __atomic_add_fetch(&fake_now, B, __ATOMIC_ACQ_REL);
    efs_buf_pressure_progress();
    assert(efs_buf_pressure_wait(0) == EFS_ERR_BUSY);
    efs_buf_pressure_end(&w);
    efs_wait_scope_leave(&scope);
    while (held > 8) drop();
    end(&a); assert(a.rc == EFS_OK);
    quiet();
}

/* A write()'s drains ask the same of its wait without sleeping. */
static void overdue_is_asked_without_sleeping(void) {
    hold_mb(30);
    struct efs_wait_scope scope;
    struct efs_buf_pressure_waiter w;
    assert(!efs_buf_pressure_overdue()); /* nothing registered */
    for (int scoped = 0; scoped < 2; scoped++) {
        if (scoped) efs_wait_scope_enter(&scope, 0);
        efs_buf_pressure_begin(&w);
        efs_buf_pressure_need(20 * MB, 0);
        assert(!efs_buf_pressure_overdue());
        __atomic_add_fetch(&fake_now, B - 1, __ATOMIC_ACQ_REL);
        assert(!efs_buf_pressure_overdue());
        __atomic_add_fetch(&fake_now, 1, __ATOMIC_ACQ_REL);
        assert(efs_buf_pressure_overdue() == scoped); /* without a scope never */
        efs_buf_pressure_end(&w);
        efs_buf_pressure_begin(&w);
        efs_buf_pressure_need(MB, 0); /* the head whose room is there is not refused */
        __atomic_add_fetch(&fake_now, B, __ATOMIC_ACQ_REL);
        assert(!efs_buf_pressure_overdue());
        efs_buf_pressure_end(&w);
    }
    efs_wait_scope_leave(&scope);
    quiet();
}

/* K333. In these the head is this thread, which is elsewhere (draining) and does not reserve yet. */
static void beside_a_head_that_fits_nobody_sleeps(void) {
    struct efs_buf_pressure_waiter w;
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(4 * MB, 0);
    static struct writer c[16];
    unsigned before = SLEPT();
    for (int i = 0; i < 16; i++) {
        c[i] = (struct writer){ .bytes = MB };
        run(&c[i]);
        UNTIL(DONE(c[i]) || SLEPT() > before);
        assert(SLEPT() == before && c[i].rc == EFS_OK); /* sleeps with room free: 0 */
    }
    struct writer d = { .bytes = 13 * MB };  /* fits alone (16 + 13), not beside the head's 4 */
    block(&d);
    assert(efs_buf_reserve_request(4 * MB, 0) == EFS_OK);
    efs_buf_unreserve();
    efs_buf_pressure_end(&w);                /* d is the head now and fits */
    end(&d); assert(d.rc == EFS_OK);
    for (int i = 0; i < 16; i++) end(&c[i]);
    quiet();
}
/* Another thread, not queued: what it is told. */
static uint64_t ask_bytes, ask_meta;
static void *ask(void *rc) {
    *(int *)rc = efs_buf_reserve_request(ask_bytes, ask_meta);
    if (!*(int *)rc) efs_buf_unreserve();
    return NULL;
}
static int other(uint64_t bytes, uint64_t metadata) {
    pthread_t t; int rc;
    ask_bytes = bytes; ask_meta = metadata;
    assert(!pthread_create(&t, NULL, ask, &rc) && !pthread_join(t, NULL));
    return rc;
}
/* Small writes that keep what they take, 1 MiB each, until one is refused. */
static void *small_ones(void *passed) {
    while (!efs_buf_reserve_request(MB, 0)) {
        body[held] = efs_buf_alloc(MB); assert(body[held]); held++;
        efs_buf_unreserve();
        ++*(int *)passed;
    }
    return NULL;
}
static void small_ones_never_take_the_heads_room(void) {
    struct efs_buf_pressure_waiter w;
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(24 * MB, 0);
    struct writer b = { .bytes = 31 * MB };
    block(&b);
    pthread_t t; int passed = 0;
    assert(!pthread_create(&t, NULL, small_ones, &passed) && !pthread_join(t, NULL));
    assert(passed == 8);                     /* exactly what is left beside 24 of 32 */
    pthread_mutex_lock(&g_bp_mu);
    assert(!w.next->moved_ms);               /* passing the head renews nobody */
    pthread_mutex_unlock(&g_bp_mu);
    assert(efs_buf_reserve_request(24 * MB, 0) == EFS_OK);
    efs_buf_unreserve();
    efs_buf_pressure_end(&w);
    while (held) drop();
    end(&b); assert(b.rc == EFS_OK);
    /* A head that is short: nobody passes, and each free brings it nearer. 24 MiB short of 30 held: 22 frees. */
    hold_mb(30);
    struct writer a = { .bytes = 24 * MB };
    block(&a);
    for (int i = 0; i < 22; i++) {
        assert(!DONE(a) && other(MB, 0) == EFS_ERR_BUSY);
        drop();
    }
    UNTIL(DONE(a)); assert(a.rc == EFS_OK);
    end(&a); quiet();
}
static void freed_room_wakes_every_waiter_that_fits(void) {
    hold_mb(32);
    struct efs_buf_pressure_waiter w;
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(4 * MB, 0);
    struct writer b = { .bytes = 2 * MB };
    struct writer c = { .bytes = 2 * MB };
    block(&b); block(&c);
    for (int i = 0; i < 8; i++) drop();      /* room for the head and both */
    UNTIL(DONE(b) && DONE(c)); assert(b.rc == EFS_OK && c.rc == EFS_OK);
    end(&b); end(&c);
    efs_buf_pressure_end(&w);
    quiet();
}
/* A short head gives up: the next one and everyone who fits beside it wake in that step. */
static void a_head_that_leaves_wakes_every_waiter_that_fits(void) {
    hold_mb(20);
    struct writer x = { .bytes = 28 * MB, .scoped = 1 };
    block(&x);
    struct efs_buf_pressure_waiter w;
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(4 * MB, 0);
    struct writer b = { .bytes = 2 * MB };
    struct writer c = { .bytes = 2 * MB };
    block(&b); block(&c);                    /* they fit alone, not beside x's 28 */
    advance(B, 0);                           /* x ends; no byte is freed */
    UNTIL(DONE(b) && DONE(c)); assert(b.rc == EFS_OK && c.rc == EFS_OK);
    end(&x); assert(x.rc == EFS_ERR_BUSY);
    end(&b); end(&c);
    efs_buf_pressure_end(&w);
    quiet();
}
static void the_heads_metadata_is_kept_too(void) {
    struct efs_buf_pressure_waiter w;
    efs_buf_pressure_begin(&w);
    efs_buf_pressure_need(MB, 6 * MB);
    assert(other(MB, 3 * MB) == EFS_ERR_BUSY); /* the bytes fit beside, the metadata does not */
    assert(other(MB, MB) == EFS_OK);
    void *m = efs_buf_metadata_alloc(4 * MB); assert(m); /* now the head is short, of metadata only */
    assert(other(MB, 0) == EFS_ERR_BUSY);
    efs_buf_metadata_free(m, 4 * MB);
    efs_buf_pressure_end(&w);
    m = efs_buf_metadata_alloc(8 * MB); assert(m); /* no queue, the budget full, the data pool empty */
    assert(other(MB, 1) == EFS_ERR_BUSY && other(MB, 0) == EFS_OK);
    efs_buf_metadata_free(m, 8 * MB);
    quiet();
}

int main(void) {
    assert(!setenv("EFS_DCACHE_HARD_BYTES", "33554432", 1));
    fake_now = 1000;
    nobody_takes_the_heads_room();
    a_request_that_never_fits_blocks_nobody();
    a_head_that_leaves_wakes_the_next_and_renews_nobody();
    a_reservation_renews_those_behind();
    only_a_new_low_renews_the_head();
    the_heads_progress_renews_those_behind();
    a_returned_body_renews_the_queue();
    first_uploads_keep_the_queue();
    nothing_acknowledged_ends_at_b();
    a_drain_shares_the_waiters_b();
    notifications_do_not_carry_past_the_bound();
    at_the_expiry_the_heads_room_comes_first();
    overdue_is_asked_without_sleeping();
    beside_a_head_that_fits_nobody_sleeps();
    small_ones_never_take_the_heads_room();
    freed_room_wakes_every_waiter_that_fits();
    a_head_that_leaves_wakes_every_waiter_that_fits();
    the_heads_metadata_is_kept_too();
    puts("K171 buffer admission: in order of registration, reads and drains unrefused, B after a reservation ahead, the head's new low, a body's first upload or its return; K333: beside a head that fits, never its room PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-buffer-') as d:
    p=Path(d)/'test.c';p.write_text(code);exe=str(p.with_suffix(''))
    cc=shlex.split(os.environ.get('CC','cc'))
    # gcc's TSan does not model bufpool.c's fences (they are K153's) and says so.
    gcc=[] if 'clang' in subprocess.run(cc+['--version'],capture_output=True,text=True).stdout else ['-Wno-tsan']
    cmd=cc+gcc+cflags()+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror',
        '-Wno-unused-function','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),
        '-DEFS_WAIT_B_MS=1000u','-DEFS_WAIT_HOOKS',str(root/'src/client/progress.c')]
    subprocess.run(cmd+[str(p),'-o',exe],check=True)
    subprocess.run(wrap()+[exe],check=True,timeout=10)
