#!/usr/bin/env python3
"""K171: a sync REPORT's wait for held publication units follows their writers,
and its gate keeps later writes from holding them again. A run that holds records
behind a cut (K201) makes the gate refuse every write ending past the floor. Also the step a read of an old chunk runs in.

The real unit tracker, REPORT shaping and report_dirty_ino_complete of write.c
over the real progress.c with a stopped clock; the REPORT run and the flush are
stubs. K171_WRITE_SOURCE selects another write.c (mutants:
scripts/evidence/k171/held_unit_mutants.py). No daemon or mount.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
from sanitize_env import cflags, timeout, wrap
import linehooks
import unit_block

root = Path(__file__).resolve().parents[1]
w = Path(os.environ.get('K171_WRITE_SOURCE', root / 'src/client/write.c')).read_text()


def fn_any(name):
    m = re.search(r'^(?:static )?(?:int|void) ' + name + r'\([^;]+?\)\n\{', w, re.M)
    assert m, name
    return w[m.start():w.index('\n}', m.end()) + 2] + '\n'


def function(name):
    m = re.search(r'^(?:static )?int ' + name + r'\([^;]+?\)\n\{', w, re.M)
    assert m, name
    return w[m.start():w.index('\n}', m.end()) + 2] + '\n'


# Every read of an old chunk in write.c runs in the step.
calls = [m.start() for m in re.finditer(r'(?:efs_client_fetch_published_chunk(?:_obs)?|efs_client_overlay_span)\(', w)]
assert len(calls) == 5 and all('BASE_STEP(' in w[:c].rsplit(';', 1)[1] for c in calls), calls

code = r'''
#include "client_internal.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
''' + linehooks.C + r'''
static __thread uint64_t deadline;
static uint32_t t_report_unsized;
static void report_refused_end(efs_ino_t ino, int rc, int foreground) { (void)ino; (void)rc; (void)foreground; } /* D86: the discard, not under test here */
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
void efs_client_rpc_last_answer(uint32_t *n, uint32_t *s) { *n = 0; *s = 0; } /* K237 */
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
int efs_client_rpc_past_deadline(void) { return deadline && efs_wait_now_ms() >= deadline; }
uint64_t efs_client_rpc_resolve_budget_ms(void) { return 8000; }
void efs_client_put_settle_kick(void) {}
static uint64_t report_clock_ms(void) { return efs_wait_now_ms(); }
void efs_buf_pressure_progress(void) {}
#define CS 131072u
static uint32_t data_chunk_size(void) { return CS; }
/* Chunk state: every chunk has landed object ci+1; dirty[ci] unsettles it. */
struct put_id { efs_ino_t ino; uint32_t ci; uint64_t gen; };
struct dcache_ent { int dirty, stalled; uint64_t snap_seq, object_seq, object_gen, committed_object, committed_seq; };
static pthread_mutex_t g_putid_mu = PTHREAD_MUTEX_INITIALIZER, g_dmu = PTHREAD_MUTEX_INITIALIZER;
static struct put_id g_put[16];
static struct dcache_ent g_ent[16];
static struct put_id *putid_find(efs_ino_t ino, uint32_t ci)
{ (void)ino; g_put[ci % 16].gen = ci + 1; return &g_put[ci % 16]; }
static void dcache_ensure(void) {}
static uint32_t dcache_slot(efs_ino_t ino, uint32_t ci) { (void)ino; return ci; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &g_dmu; }
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t ino, uint32_t ci)
{ (void)s; (void)ino; return &g_ent[ci % 16]; }
void efs_client_mark_chunk_dirty(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; }
void efs_client_mark_ino_dirty(efs_ino_t ino) { (void)ino; }
static __attribute__((unused)) int report_drop_chunk(efs_ino_t i, uint32_t c, int d, uint32_t *n, uint64_t *b, uint32_t *k)
{ (void)i; (void)c; (void)d; (void)n; (void)b; (void)k; assert(0); return 0; } /* no byte is lost here */
static __attribute__((unused)) void report_drop_rest(efs_ino_t i, uint32_t *n, uint64_t *b, uint32_t *k)
{ (void)i; (void)n; (void)b; (void)k; assert(0); }
void efs_client_map_opened(efs_ino_t i) { (void)i; }
uint64_t efs_client_lost_byte(efs_ino_t i) { (void)i; return UINT64_MAX; }
static int unit_wait_idle(efs_ino_t ino);
/* The base fetch (dcache_fetch_merge_base) over a fetch that notes what it ran under. */
static __attribute__((unused)) int export_chunk_copy(efs_ino_t i, uint32_t c, struct efs_chunk_entry *o) { (void)i; (void)c; (void)o; assert(0); return -1; } /* K274: no chunk here is covered by its own range */
static __attribute__((unused)) int dcache_trace_on(void) { return 0; }
static uint64_t cbase_hint(efs_ino_t i, uint32_t c, uint64_t h) { (void)i; (void)c; (void)h; return 0; }
int efs_client_pull_chunks_range_absent(efs_ino_t i, uint32_t a, uint32_t b, uint8_t *absent)
{ (void)i; (void)a; (void)b; *absent = 0; return EFS_OK; }
static uint64_t fetch_deadline, fetch_steps;
static const struct efs_progress *fetch_rec;
int efs_client_fetch_published_chunk_obs(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n,
                                         struct efs_chunk_entry *o, int *h)
{
    (void)i; (void)c; (void)b; (void)n; (void)o; (void)h;
    fetch_deadline = deadline;
    fetch_steps = fetch_rec ? __atomic_load_n(&fetch_rec->step_end_ms, __ATOMIC_ACQUIRE) : 0;
    return EFS_OK;
}
''' + w[w.index('/* K171: read.c\'s own waits'):w.index('static int dcache_load_and_patch(')] + function('dcache_fetch_merge_base') + 'static uint64_t g_lost_scan_gen;\n' + fn_any('lost_scan_moved') + 'static __thread efs_ino_t t_lost_defer[16];\nstatic __thread unsigned t_lost_defer_n;\n' + fn_any('report_lost_defer') + 'void efs_dcache_lost_settle(efs_ino_t ino){(void)ino;} /* K403: the settle is not this harness subject */\n' + fn_any('report_lost_settle_deferred') + r'''
''' + unit_block.gate(w) + unit_block.block(w) + function('own_wait_expired') + r'''
static void (*flush_hook)(int);
static int runs, flushes;
/* The first cut_runs runs hold records behind a cut at cut_floor[run], as
 * K201's claim would, after the shape. gated_report: a per-file REPORT of a
 * caller in a wait scope. */
static int cut_runs, gated_report;
static uint64_t cut_floor[4];
int efs_dcache_flush_ino(efs_ino_t ino) { (void)ino; flushes++; if (flush_hook) flush_hook(flushes); return EFS_OK; }
int efs_dcache_flush_all(void) { return efs_dcache_flush_ino(0); }
static __attribute__((unused)) uint64_t efs_client_put_refused(void){return 0;}
static __attribute__((unused)) int efs_client_put_cluster_full(void){return 0;}
static __attribute__((unused)) int efs_client_put_full_since(uint64_t mark){(void)mark;return 0;}
int efs_client_session_fenced(void){return 0;}
static int report_dirty_ino_run(efs_ino_t ino, int sync, uint64_t end, int *resolved,
                                struct efs_wait *applied)
{
    (void)ino; (void)sync; (void)end;
    struct efs_chunk_rec r[2];
    uint64_t seq[2] = {0};
    struct unit_sent *sent = NULL;
    struct report_held *held = NULL;
    uint32_t n = 2, nsent = 0, nheld = 0;
    if (applied && !applied->since_ms)
        efs_wait_begin(applied);
    runs++;
    t_run_progress = 1; /* K237: the stand-in applied records, so its held rounds do not wait for a change */
    memset(r, 0, sizeof(r));
    for (uint32_t ci = 0; ci < 2; ci++) {
        r[ci].ino = 7; r[ci].chunk_index = ci; r[ci].chunk_generation = ci + 1;
    }
    assert(report_units_shape(r, seq, &n, &sent, &nsent, &held, &nheld) == EFS_OK);
    *resolved = 0;
    if (runs > 1) { /* the gate stays up while a unit is held or it is cut, and no longer */
        pthread_mutex_lock(&g_unit_mu);
        assert(nheld || (cut_runs && gated_report) ? g_unit_gates != NULL : !g_unit_gates);
        pthread_mutex_unlock(&g_unit_mu);
    }
    int cut = runs <= cut_runs;
    if (cut)
        unit_gate_cut(cut_floor[runs - 1]);
    if (!nheld && !cut_runs)
        report_units_published(sent, nsent);
    free(sent);
    free(held);
    return nheld || cut ? EFS_ERR_AGAIN : EFS_OK;
}
''' + 'static __thread struct efs_progress *t_bg_report;\n' + function('report_dirty_ino_complete') + r'''
#define B EFS_WAIT_B_MS
#define LOAD(x) __atomic_load_n(&(x), __ATOMIC_ACQUIRE)
#define STORE(x, v) __atomic_store_n(&(x), v, __ATOMIC_RELEASE)
/* A condition another thread must bring about; a bug fails, it does not hang. */
#define SOON(cond) do { time_t t0 = time(NULL); \
    while (!(cond)) { assert(time(NULL) - t0 < 10); sched_yield(); } } while (0)
enum { WRITER, CLOSER, GATE, GATED };
enum { NONE, EVENT, END };
struct actor {
    pthread_t th; int kind, scoped; efs_ino_t ino; uint64_t off, len;
    int started, done, rc, cmd; unsigned sleeps; struct efs_progress *rec;
    int begin_rc, next_rc; /* a GATED write's pass after its wait, and its thread's next write */
};
static void *act(void *arg)
{
    struct actor *a = arg;
    struct efs_wait_scope scope;
    struct efs_unit_writer writer = {0};
    struct unit_gate gate = {0};
    slept_own = &a->sleeps;
    if (a->scoped)
        efs_wait_scope_enter(&scope, 0);
    a->rec = efs_wait_record();
    if (a->kind == WRITER)
        a->rc = efs_client_unit_begin(a->ino, a->off, a->len, &writer);
    if (a->kind == GATE)
        unit_gate_raise(&gate, a->ino);
    STORE(a->started, 1);
    if (a->kind == CLOSER)
        a->rc = unit_wait_idle(a->ino);
    if (a->kind == GATED) {
        struct efs_wait wait = {0};
        a->rc = efs_client_unit_gate_wait(a->ino, a->off, a->len, &wait);
        if (a->rc == EFS_OK) {
            a->begin_rc = efs_client_unit_begin(a->ino, a->off, a->len, &writer);
            if (a->begin_rc == EFS_OK)
                efs_client_unit_end(a->ino, a->off, a->len, &writer);
        }
        efs_client_unit_gate_end(&wait);
        if (a->rc == EFS_OK) {
            a->next_rc = efs_client_unit_begin(a->ino, a->off, a->len, &writer);
            if (a->next_rc == EFS_OK)
                efs_client_unit_end(a->ino, a->off, a->len, &writer);
        }
    }
    while (a->kind == WRITER || a->kind == GATE) {
        int cmd = LOAD(a->cmd);
        if (cmd == EVENT) { efs_wait_event(); STORE(a->cmd, NONE); }
        if (cmd == END)
            break;
        sched_yield();
    }
    if (a->kind == WRITER && a->rc == EFS_OK)
        efs_client_unit_end(a->ino, a->off, a->len, &writer);
    if (a->kind == GATE)
        unit_gate_drop(&gate);
    if (a->scoped)
        efs_wait_scope_leave(&scope); /* aborts if a watch of it is left */
    STORE(a->done, 1);
    return NULL;
}
static void start(struct actor *a)
{
    assert(!pthread_create(&a->th, NULL, act, a));
    SOON(LOAD(a->started));
}
static void asleep(struct actor *a) { SOON(LOAD(a->sleeps) >= 1); }
static void finish(struct actor *a)
{
    STORE(a->cmd, END);
    SOON(LOAD(a->done));
    pthread_join(a->th, NULL);
}
static void event(struct actor *a) { STORE(a->cmd, EVENT); SOON(LOAD(a->cmd) == NONE); }
/* linehooks' advance_line, with a bound: move the stopped clock, have the
 * waiters look, and expect `stay` of them to sleep again. */
static void advance(uint64_t ms, unsigned stay)
{
    pthread_mutex_lock(&g_unit_mu);
    __atomic_add_fetch(&fake_now, ms, __ATOMIC_ACQ_REL);
    efs_cv_broadcast(&g_unit_cv);
    unsigned before = SLEPT();
    pthread_mutex_unlock(&g_unit_mu);
    SOON(SLEPT() >= before + stay);
}
/* Two-chunk writes (units) at chunk c; ONE is a single-chunk write. */
#define UNIT(name, c) struct actor name = {.kind = WRITER, .scoped = 1, .ino = 7, .off = (uint64_t)(c) * CS, .len = 2 * CS}

static void follows_writers(void)
{
    UNIT(a, 0);
    struct actor c = {.kind = CLOSER, .scoped = 1, .ino = 7};
    start(&a); start(&c); asleep(&c);
    uint64_t t0 = efs_wait_now_ms();
    advance(B - 1, 1);
    event(&a);
    advance(2, 1); /* past the wait's own B: the writer's event holds it */
    assert(!LOAD(c.done) && efs_wait_now_ms() == t0 + B + 1);
    advance(B, 0);
    SOON(LOAD(c.done));
    assert(c.rc == EFS_ERR_BUSY);
    finish(&c); finish(&a);
    assert(!g_unit_writers);
}

static void departure_moves(void)
{
    UNIT(a, 0); UNIT(b, 4);
    struct actor c = {.kind = CLOSER, .scoped = 1, .ino = 7};
    start(&a); start(&b); start(&c); asleep(&c);
    uint64_t t0 = efs_wait_now_ms();
    advance(B - 1, 1);
    uint64_t left_at = t0 + B - 1; /* SOON has its own t0 */
    assert(LOAD(c.rec->event_ms) != left_at);
    finish(&a);
    /* The departure is progress of the closer's operation, for its followers.
     * Wait for that stamp, not for a sleep: advance() returns on the global
     * count, which a sleeper raises before its own. The stamp is made under
     * g_unit_mu, held until the closer sleeps again, so the next advance() meets
     * it asleep. */
    SOON(LOAD(c.rec->event_ms) == left_at);
    advance(2, 1);
    assert(!LOAD(c.done));
    advance(B, 0);
    SOON(LOAD(c.done));
    assert(c.rc == EFS_ERR_BUSY);
    finish(&c); finish(&b);
}

static void fixed_set(void)
{
    UNIT(a, 0); UNIT(b, 4);
    struct actor c = {.kind = CLOSER, .ino = 7}; /* no scope, no deadline */
    a.scoped = b.scoped = 0;
    start(&a); start(&c); asleep(&c);
    start(&b);
    advance(10 * B, 1);
    assert(!LOAD(c.done));
    finish(&a);
    SOON(LOAD(c.done)); /* b came later: not waited for */
    assert(c.rc == EFS_OK && g_unit_writers);
    finish(&c); finish(&b);
}

static void gate_refuses_and_releases(void)
{
    UNIT(a, 0);
    start(&a);
    struct actor g = {.kind = GATE, .scoped = 1, .ino = 7};
    start(&g);
    struct efs_unit_writer u = {0};
    /* A unit write of the file anywhere; a single chunk only inside a unit. */
    assert(efs_client_unit_begin(7, 8 * CS, 2 * CS, &u) == EFS_ERR_BUSY);
    assert(efs_client_unit_begin(7, 10, 20, &u) == EFS_ERR_BUSY);
    assert(efs_client_unit_begin(7, CS + 10, 20, &u) == EFS_ERR_BUSY);
    assert(efs_client_unit_begin(7, 8 * CS, 20, &u) == EFS_OK);
    assert(g_unit_writers && !g_unit_writers->next); /* no refused node */
    assert(efs_client_unit_begin(8, 0, 2 * CS, &u) == EFS_OK);
    efs_client_unit_end(8, 0, 2 * CS, &u);
    /* A refused write follows the REPORT behind the gate, and gives up B after
     * its last progress. */
    struct actor w1 = {.kind = GATED, .scoped = 1, .ino = 7, .off = 8 * CS, .len = 2 * CS};
    start(&w1); asleep(&w1);
    advance(B - 1, 1);
    event(&g);
    advance(2, 1);
    assert(!LOAD(w1.done));
    advance(B, 0);
    SOON(LOAD(w1.done));
    assert(w1.rc == EFS_ERR_BUSY);
    pthread_join(w1.th, NULL);
    struct actor w2 = {.kind = GATED, .scoped = 1, .ino = 7, .off = 8 * CS, .len = 2 * CS};
    start(&w2); asleep(&w2);
    finish(&g);
    SOON(LOAD(w2.done));
    assert(w2.rc == EFS_OK && !g_unit_gates);
    pthread_join(w2.th, NULL);
    assert(efs_client_unit_begin(7, 8 * CS, 2 * CS, &u) == EFS_OK);
    efs_client_unit_end(7, 8 * CS, 2 * CS, &u);
    finish(&a);
}

/* A waiting write is held only by the gates raised by its first wait: a REPORT
 * begun later does not keep it out, and its thread's next write meets it. */
static void later_gates_do_not_hold(void)
{
    struct actor g1 = {.kind = GATE, .scoped = 1, .ino = 7};
    start(&g1);
    struct actor w = {.kind = GATED, .scoped = 1, .ino = 7, .off = 8 * CS, .len = 2 * CS};
    start(&w); asleep(&w);
    struct actor g2 = {.kind = GATE, .scoped = 1, .ino = 7};
    start(&g2);
    finish(&g1);
    SOON(LOAD(w.done));
    assert(w.rc == EFS_OK && w.begin_rc == EFS_OK && w.next_rc == EFS_ERR_BUSY && g_unit_gates);
    pthread_join(w.th, NULL);
    finish(&g2);
    assert(!g_unit_gates);
    /* Nor does the later REPORT's progress renew the wait on the earlier one. */
    struct actor g3 = {.kind = GATE, .scoped = 1, .ino = 7};
    start(&g3);
    struct actor x = {.kind = GATED, .scoped = 1, .ino = 7, .off = 8 * CS, .len = 2 * CS};
    start(&x); asleep(&x);
    struct actor g4 = {.kind = GATE, .scoped = 1, .ino = 7};
    start(&g4);
    advance(B - 1, 1);
    event(&g4);
    advance(2, 0);
    SOON(LOAD(x.done));
    assert(x.rc == EFS_ERR_BUSY);
    pthread_join(x.th, NULL);
    finish(&g3); finish(&g4);
}

/* A stream of overlapping writes: the next begins as soon as the REPORT's
 * thread has seen the last one end. */
enum { ENDING, REGISTERED, AT_GATE };
static int stream_state, stream_stop, stream_refused;
static void *stream(void *arg)
{
    (void)arg;
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    struct efs_wait wait = {0}; /* one write's, across its refused passes */
    while (!LOAD(stream_stop)) {
        struct efs_unit_writer u = {0};
        int rc = efs_client_unit_begin(7, CS - 10, 20, &u);
        if (rc == EFS_ERR_BUSY) {
            STORE(stream_refused, stream_refused + 1);
            STORE(stream_state, AT_GATE);
            assert(efs_client_unit_gate_wait(7, CS - 10, 20, &wait) == EFS_OK);
            continue;
        }
        assert(rc == EFS_OK);
        efs_client_unit_gate_end(&wait);
        memset(&wait, 0, sizeof(wait));
        STORE(stream_state, REGISTERED);
        for (;;) {
            pthread_mutex_lock(&g_unit_mu);
            unsigned waiting = g_unit_sleepers;
            pthread_mutex_unlock(&g_unit_mu);
            if (waiting || LOAD(stream_stop))
                break;
            sched_yield();
        }
        STORE(stream_state, ENDING);
        efs_client_unit_end(7, CS - 10, 20, &u);
    }
    efs_client_unit_gate_end(&wait);
    efs_wait_scope_leave(&scope);
    return NULL;
}
static int dirty_once;
static void flush_step(int n)
{
    SOON(LOAD(stream_state) != ENDING);
    if (!dirty_once)
        return;
    /* A single-chunk write that passed before the gate lands after the first
     * flush: the unit is held again, and the gate must still be up. */
    if (n == 1) {
        g_ent[0].dirty = 1;
    } else {
        pthread_mutex_lock(&g_unit_mu);
        assert(g_unit_gates && LOAD(stream_state) == AT_GATE);
        pthread_mutex_unlock(&g_unit_mu);
        g_ent[0].dirty = 0;
    }
}
static void close_finishes_under_a_stream(int dirty)
{
    pthread_t th;
    struct efs_wait_scope scope;
    runs = flushes = stream_stop = stream_refused = 0;
    stream_state = ENDING;
    dirty_once = dirty;
    flush_hook = flush_step;
    assert(!pthread_create(&th, NULL, stream, NULL));
    SOON(LOAD(stream_state) == REGISTERED);
    efs_wait_scope_enter(&scope, 0);
    int rc = report_dirty_ino_complete(7, 1, 1);
    assert(rc == EFS_OK && runs == 2 + dirty && LOAD(stream_refused) >= 1 && !g_unit_gates);
    efs_wait_scope_leave(&scope);
    STORE(stream_stop, 1);
    pthread_join(th, NULL);
    flush_hook = NULL;
    assert(!g_unit_writers);
}

/* Whether a write is accepted; one that is ends at once. */
static int begins(efs_ino_t ino, uint64_t off, uint64_t len)
{
    struct efs_unit_writer u = {0};
    int rc = efs_client_unit_begin(ino, off, len, &u);
    assert(rc == EFS_OK || rc == EFS_ERR_BUSY);
    if (rc == EFS_OK)
        efs_client_unit_end(ino, off, len, &u);
    return rc == EFS_OK;
}
static struct actor at_cut = {.kind = GATED, .scoped = 1, .ino = 7, .off = 6 * (uint64_t)CS, .len = 20};
/* Between the runs of a cut REPORT: floors inside chunk 5, then chunk 3, then a
 * higher one that must not replace it. */
static void cut_step(int n)
{
    uint64_t f = (n == 1 ? 5 : 3) * (uint64_t)CS + 1000;
    assert(!begins(7, f, 20) && !begins(7, f + 9 * CS, 20));
    assert(!begins(7, f - 20, 21)); /* ends one byte past the floor */
    assert(begins(7, f - 20, 20) && begins(8, f, 20));
    if (n > 1)
        return;
    /* A second REPORT's plain gate, now first in the list, hides nothing. */
    struct actor g = {.kind = GATE, .scoped = 1, .ino = 7};
    start(&g);
    assert(!begins(7, f, 20) && begins(7, f - 20, 20));
    finish(&g);
    start(&at_cut); asleep(&at_cut);
}
static void no_gate_step(int n)
{
    (void)n;
    assert(!g_unit_gates && begins(7, 6 * (uint64_t)CS, 20));
}
/* units: the shape takes its full path over a whole unit, else its early one. */
static void cut_gates_every_write_past_the_floor(int units)
{
    struct efs_wait_scope scope;
    struct efs_unit_writer u = {0};
    unit_gate_cut(0); /* outside a REPORT: nothing */
    pthread_mutex_lock(&g_unit_mu);
    assert(!g_unit_writers);
    unit_find(7, 1)->n = 0; /* none of the earlier cases' units */
    pthread_mutex_unlock(&g_unit_mu);
    if (units) {
        assert(efs_client_unit_begin(7, 0, 2 * CS, &u) == EFS_OK);
        efs_client_unit_end(7, 0, 2 * CS, &u);
    }
    cut_floor[0] = 5 * (uint64_t)CS + 1000;
    cut_floor[1] = 3 * (uint64_t)CS + 1000;
    cut_floor[2] = 9 * (uint64_t)CS + 1000;
    cut_runs = 3;
    runs = flushes = 0;
    gated_report = 1;
    flush_hook = cut_step;
    at_cut.started = at_cut.done = 0;
    at_cut.sleeps = 0;
    efs_wait_scope_enter(&scope, 0);
    assert(report_dirty_ino_complete(7, 1, 1) == EFS_OK && runs == 4 && !g_unit_gates);
    efs_wait_scope_leave(&scope);
    SOON(LOAD(at_cut.done)); /* the REPORT's end woke it */
    assert(at_cut.rc == EFS_OK);
    pthread_join(at_cut.th, NULL);
    assert(begins(7, 6 * (uint64_t)CS, 20));
    /* A caller without a wait scope, and a whole-mount REPORT, gate nothing. */
    gated_report = 0;
    flush_hook = no_gate_step;
    runs = 0;
    assert(report_dirty_ino_complete(7, 1, 1) == EFS_OK && runs == 4);
    efs_wait_scope_enter(&scope, 0);
    runs = 0;
    assert(report_dirty_ino_complete(0, 1, 1) == EFS_OK && runs == 4 && !g_unit_gates);
    efs_wait_scope_leave(&scope);
    cut_runs = 0;
    flush_hook = NULL;
    assert(!g_unit_writers && unit_find(7, 0)->n == (uint32_t)units);
}

/* What the read of an old chunk runs under, by the writer's scope and deadline. */
static void base_fetch(uint64_t now_deadline, int scoped, uint64_t absolute,
                       uint64_t want_deadline, uint64_t want_step)
{
    struct efs_wait_scope scope;
    struct efs_chunk_entry obs;
    uint8_t byte;
    int have;
    deadline = now_deadline;
    fetch_rec = NULL;
    if (scoped) { efs_wait_scope_enter(&scope, absolute); fetch_rec = efs_wait_record(); }
    assert(dcache_fetch_merge_base(1, 0, &byte, 1, &obs, &have) == EFS_OK);
    assert(fetch_deadline == want_deadline && fetch_steps == want_step && deadline == now_deadline);
    if (scoped) {
        assert(!__atomic_load_n(&fetch_rec->step_end_ms, __ATOMIC_ACQUIRE)); /* the step is over */
        assert(!__atomic_load_n(&fetch_rec->event_ms, __ATOMIC_ACQUIRE));    /* and was no progress */
        efs_wait_scope_leave(&scope);
    }
    deadline = 0;
}
static void base_fetch_steps(void)
{
    uint64_t end = fake_now + EFS_WAIT_B_MS;
    base_fetch(0, 1, 0, end, end);                          /* no deadline: one step of B */
    base_fetch(0, 1, fake_now + 500, fake_now + 500, end);  /* cut by the scope's end */
    base_fetch(fake_now + 700, 1, 0, fake_now + 700, 0);    /* the caller's deadline stands */
    base_fetch(0, 0, 0, 0, 0);                              /* no scope: as before */
}
int main(void)
{
    fake_now = 1000000;
    base_fetch_steps();
    follows_writers();
    departure_moves();
    fixed_set();
    gate_refuses_and_releases();
    later_gates_do_not_hold();
    close_finishes_under_a_stream(0);
    close_finishes_under_a_stream(1);
    cut_gates_every_write_past_the_floor(0);
    cut_gates_every_write_past_the_floor(1);
    puts("K171 held units: the wait follows the writers it found, each departure moves it; the gate refuses "
         "what could hold a unit again, lifts when the units are whole, and close finishes under a stream; a cut gate "
         "refuses every write past its floor until the REPORT ends PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-gate-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    cmd = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
        '-Wno-unused-function', '-pthread', '-DEFS_WAIT_HOOKS', '-I' + str(root / 'include'),
        '-I' + str(root / 'src/client'), str(p), str(root / 'src/client/progress.c'), '-o', str(p.with_suffix(''))]
    cmd += cflags() + shlex.split(os.environ.get('EXTRA_CFLAGS', ''))
    subprocess.run(cmd, check=True)
    subprocess.run(wrap() + [str(p.with_suffix(''))], check=True, timeout=timeout(20))
