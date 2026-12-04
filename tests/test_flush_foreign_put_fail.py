#!/usr/bin/env python3
"""clientflush piece 4: the flush of fsync()/close() must not return 0 while a chunk written before
the call is carried by no REPORT (after another flusher's PUT of it failed), and must not fail
beside a writer that never stops when every chunk written before the call has landed (K171).

The flush of fsync()/close() is efs_dcache_flush_ino (write.c): pass 1 lists the inode's dirty
chunks once and PUTs them, put_win_wait waits for PUT windows, and a second pass runs only when
the wait returned 1. Then the caller sends the REPORT, which carries only chunks whose PUT landed.
A background flusher (the reclaim thread, chunk_put_worker, writeback) steals the file's chunks
without its append lock; a failed PUT re-dirties the chunk (dcache_flush_keep) and then closes
its window (dcache_flush_complete).

Compiled for real: efs_dcache_flush_ino, dcache_flush_ino_pass, struct flush_pipe,
flush_pipe_init/_drain/_add, dcache_flush_complete, dcache_flush_keep (write.c), and
put_window.c and progress.c. Stubbed: a cache of 4 chunks of one inode, all written (dirty)
before the call; the steal (takes a dirty chunk: clean, opens its window, as
dcache_steal_dirty_budgeted); the PUT pool (a PUT that succeeds lands the chunk: it enters the
set the REPORT carries, as dcache_put_now -> efs_client_mark_chunk_dirty); dcache_retire_gone (0);
the deadline (none). A second thread is the background flusher: it steals chunk X before the call
and completes its PUT through the real dcache_flush_complete when told.

Cases, each asserted where an application sees it: the flush's return code (the call's) and
whether the REPORT snapshot would carry every chunk written before the call:
  a  the background PUT of X fails after pass 1, before the window wait looks (Order A)
  b  it fails during pass 1, while pass 1 PUTs the other chunks (Order A, whole pass)
  c  it fails during the window wait (wait returns 1), and the background flusher steals X
     again before pass 2 lists the dirty chunks (Order B)
  d  control: the background PUT of X succeeds during pass 1
  e  a writer that never stops (K171's close beside a rewriter): the background thread keeps
     rewriting chunk Y, which was written before the call, and PUTs each new image, opening the
     next PUT window before it closes the last, so one is always open; every PUT lands. The call
     has a 300 ms deadline.
  f  X is the only chunk not landed (the flush has nothing of its own to PUT); its background PUT
     lands just before the first window wait looks
  g  as f, but that background PUT fails
  h  X's landing is recorded (write.c 6982-6987) but not yet marked for the REPORT (7016) (D2)
  i  a publication clears X's dirty flag with no PUT at the flush's first take (7668-7679) (D4)
  j  writeback's failure exit: the window closes (9398) before the re-dirty (9430-9470), the shard mutex
     held from the close to the re-dirty; the wait looks in between and returns 0
  k  X's PUT is overtaken (6916-6921: OK, nothing recorded) by a newer image of X, which lands 20 ms later (D1)
  m  shape 3: a writer that streams with 1 ms gaps; deadline 3 s
  n  rounds with no progress: X is the only chunk not landed. Each time the flush goes to take X, the
     background flusher takes it first, and fails it just before the flush's wait looks (no window open
     then), for 1.5 s. Deadline 300 ms, no wait scope. The call must end within 1 s
  o  as n, in a wait scope (close and fsync run in one) with no deadline: B is 200 ms in this build
     (-DEFS_WAIT_B_MS=200). The call must end within 0.7 s
e's writer's PUTs are each overtaken by the next image, so none is recorded and its BUSY is honest in the model.
Required: d, f, h, i, k, m: rc 0 and the REPORT carries all 4 chunks (no false error); the others: rc != 0
or all 4 carried (no false 0); n also returns in time. On devel a, b, c, g, j are false 0s.
Not wired (red on devel, NOT_WIRED).
Usage: test_flush_foreign_put_fail.py [case ...]   (default: every case)
Sanitizers: EFS_TEST_TSAN=1 / EFS_TEST_SANITIZE=1. Sources: WRITER_TEST_SOURCE, PUT_WINDOW_SOURCE (a
design sketch, scripts/evidence/clientflush/flush_rule_sketch.py, passes both). The model also
answers what a rule keyed to the bytes present at entry reads of a chunk, when such a source asks:
dcache_entry_needs (the chunks dirty or in a PUT at entry, with the snapshot sequence that carries
their bytes) and dcache_landed_seq (the newest snapshot whose PUT landed: object_seq in write.c).
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sanitize_env  # noqa: E402

root = Path(__file__).resolve().parents[1]
write = Path(os.environ.get('WRITER_TEST_SOURCE', root / 'src/client/write.c')).read_text()
put_window = os.environ.get('PUT_WINDOW_SOURCE', str(root / 'src/client/put_window.c'))
CASES = sys.argv[1:] or ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'm', 'n', 'o']
assert all(c in 'abcdefghijkmno' and len(c) == 1 for c in CASES), __doc__


def function(name, static=True):
    pat = (r'^static [^\n;]*\b' if static else r'^int ') + name + r'\([^;]+?\)\n\{'
    m = re.search(pat, write, re.M)
    if not m:
        raise RuntimeError(name)
    return write[m.start():write.index('\n}', m.end()) + 2]


def block(start):
    a = write.index(start)
    return write[a:write.index('\n};', a) + 3]


source = r'''
#include "client_internal.h"
#include "put_window.h"
#include "efs/put_ticket.h"
#include <assert.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define DTRACE(...) ((void)0)
#undef EFS_METRIC_SCOPE
#define EFS_METRIC_SCOPE(id) ((void)0)
#define NCH 4
#define X 2          /* the chunk the background flusher owns */
#define Y 1          /* case e: the chunk the writer keeps rewriting */
#define INO 7
#define LEN 64
void efs_buf_pressure_progress(void) {}
static uint64_t g_puts_done;
static uint64_t ld(uint64_t *p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
static uint64_t g_deadline;          /* atomic: the call's deadline (case e), 0: none */
static uint64_t now_ms(void);
uint64_t efs_client_rpc_deadline_ms(void) { return ld(&g_deadline); }
int efs_client_rpc_past_deadline(void) { return ld(&g_deadline) && now_ms() >= ld(&g_deadline); }
uint64_t efs_net_deadline_ms(void) { return ld(&g_deadline); } /* progress.c */
static void st(uint64_t *p, uint64_t v) { __atomic_store_n(p, v, __ATOMIC_RELEASE); }
static void spin_until(uint64_t *p, uint64_t v) { while (ld(p) != v) sched_yield(); }
static uint64_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}
''' + block('struct chunk_put_job {') + r'''
/* The cache: one entry per chunk of INO, under mu (the slot's dcache_mu). snap_seq, object_seq as struct
 * dcache_ent (write.c ~6284-6298); ver counts the write()s into the body, so an image is known by the ver it copied
 * (an oracle, not a write.c field); committed_ver: bytes published by another path (a publication, write.c 7671-7679). */
struct dcache_ent { efs_ino_t ino; uint32_t ci; uint8_t *data; int dirty; uint64_t snap_seq, object_seq, obj_ver, ver, committed_ver; };
static struct dcache_ent g_ent[NCH];
static uint64_t landed[NCH];         /* atomic: marked in the dirty set the REPORT snapshots (efs_client_mark_chunk_dirty) */
static uint64_t inflight[NCH];       /* atomic: snapshots of the chunk in a PUT (struct dcache_ent.snapshots) */
static uint64_t entry_ver[NCH];      /* the case sets it before the call: the bytes written before it */
#define NSEQ (1u << 22) /* n, o: a flush with no bound would spin here */
static uint64_t g_seq;               /* one counter for the whole cache (dcache_seq_next, write.c 6352-6370) */
static uint64_t ver_of_seq[NSEQ];    /* under mu: the ver each snapshot copied */
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t take_seq(struct dcache_ent *e) /* caller holds mu */
{
    uint64_t q = __atomic_add_fetch(&g_seq, 1, __ATOMIC_RELAXED);
    assert(q < NSEQ);
    ver_of_seq[q] = e->ver;
    return e->snap_seq = q;
}
static void (*on_record)(void);       /* a background landing only: between its record and its mark */
/* A PUT that stored its object, as dcache_put_now_budgeted (write.c): overtaken by a newer snapshot -> EFS_OK with no
 * record and no mark (6916-6921, dcache_snapshot_superseded 6582-6590); else the record (6982-6987: only a snapshot
 * not older than object_seq), and only then the mark (7016). Returns 1 when it marked. */
static int record_landing(uint32_t ci, uint64_t seq, int background)
{
    struct dcache_ent *e = &g_ent[ci];
    pthread_mutex_lock(&mu);
    if (seq && e->snap_seq > seq) {
        pthread_mutex_unlock(&mu);
        return 0;
    }
    if (!seq || seq >= e->object_seq) {
        e->object_seq = seq;
        e->obj_ver = ver_of_seq[seq];
    }
    pthread_mutex_unlock(&mu);
    if (background && on_record) on_record();
    st(&landed[ci], 1);
    return 1;
}
/* What the REPORT would publish for ci after the call: its marked object if it holds the bytes written before the
 * call, or a publication of them. */
static int carried(uint32_t ci)
{
    pthread_mutex_lock(&mu);
    int c = (ld(&landed[ci]) && g_ent[ci].obj_ver >= entry_ver[ci]) || g_ent[ci].committed_ver >= entry_ver[ci];
    pthread_mutex_unlock(&mu);
    return c;
}
static uint32_t dcache_slot(efs_ino_t ino, uint32_t ci) { (void)ino; return ci; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &mu; }
static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t ino, uint32_t ci)
{
    (void)s;
    return ino == INO && ci < NCH ? &g_ent[ci] : NULL;
}
static void dcache_set_dirty(struct dcache_ent *e, uint32_t s) { (void)s; e->dirty = 1; }
static void dcache_note_dirty_bytes(int64_t n) { (void)n; }
static void dcache_install_image(struct dcache_ent *e, uint8_t *b, uint32_t n, uint64_t q) { (void)q; memcpy(e->data, b, n); }
static void dcache_snapshot_done(efs_ino_t ino, uint32_t ci) { (void)ino; __atomic_sub_fetch(&inflight[ci], 1, __ATOMIC_ACQ_REL); }
/* For a rule keyed to the bytes present at entry (sketch only): need = snap_seq, +1 when dirty. */
__attribute__((unused)) static int dcache_entry_needs(efs_ino_t ino, uint32_t **cis, uint64_t **need)
{
    uint32_t n = 0;
    *cis = malloc(NCH * sizeof(**cis)); *need = malloc(NCH * sizeof(**need));
    assert(*cis && *need);
    pthread_mutex_lock(&mu);
    for (uint32_t ci = 0; ci < NCH; ci++)
        if (g_ent[ci].ino == ino && (g_ent[ci].dirty || ld(&inflight[ci]))) {
            (*cis)[n] = ci; (*need)[n++] = g_ent[ci].snap_seq + (g_ent[ci].dirty ? 1 : 0);
        }
    pthread_mutex_unlock(&mu);
    return (int)n;
}
__attribute__((unused)) static uint64_t dcache_landed_seq(efs_ino_t ino, uint32_t ci)
{
    (void)ino;
    pthread_mutex_lock(&mu);
    uint64_t q = g_ent[ci].object_seq;
    pthread_mutex_unlock(&mu);
    return q;
}
static int dcache_snapshot_committed_after(efs_ino_t ino, uint32_t ci, uint64_t seq) { (void)ino; (void)ci; (void)seq; return 0; }
static int dcache_retire_gone(efs_ino_t ino, uint32_t ci, int rc) { (void)ino; (void)ci; (void)rc; return 0; }
static void report_idle_ask(efs_ino_t ino) { (void)ino; }
static void dcache_ensure(void) {}
void efs_buf_free(void *p, uint32_t n) { (void)n; free(p); }
/* hooks the cases use (the flush's thread only); they name no step of devel's flush in particular */
static void (*on_put)(void);          /* before the flush's PUT batch runs */
static void (*on_wait)(int n);        /* before the flush's n-th PUT-window wait looks */
static void (*on_steal)(void);        /* before the flush's first steal after a wait returned */
static void (*on_first_take)(void);   /* before the flush's first steal of all */
static void (*on_steal_x)(void);      /* before each steal of X by the flush (n, o) */
static int lists, last_wait, waits, waits_done, steal_fired;
static uint64_t waits_done_pub; /* atomic copy of waits_done for the background thread */
static pthread_t flush_thread;
static int dcache_dirty_cis_of(efs_ino_t ino, uint32_t **out)
{
    ++lists;
    uint32_t *cis = malloc(NCH * sizeof(*cis)), n = 0;
    assert(cis);
    pthread_mutex_lock(&mu);
    for (uint32_t ci = 0; ci < NCH; ci++)
        if (g_ent[ci].ino == ino && g_ent[ci].dirty)
            cis[n++] = ci;
    pthread_mutex_unlock(&mu);
    if (!n) { free(cis); cis = NULL; } /* as write.c: no list when nothing is dirty (the pass frees none then) */
    *out = cis;
    return (int)n;
}
/* As dcache_steal_dirty_budgeted: a dirty entry is copied, its window opened, then it is clean. */
static int dcache_steal_dirty(efs_ino_t ino, uint32_t ci, uint8_t **copy, uint32_t *len, uint64_t *bg,
                              uint64_t *seq, uint32_t *end, uint32_t *doff, uint32_t *dlen,
                              struct efs_chunk_entry *obs, int *have_obs)
{
    (void)obs;
    if (on_steal && waits_done && !steal_fired && pthread_equal(pthread_self(), flush_thread)) {
        steal_fired = 1;
        on_steal();
    }
    if (on_steal_x && ci == X && pthread_equal(pthread_self(), flush_thread))
        on_steal_x();
    if (on_first_take && pthread_equal(pthread_self(), flush_thread)) {
        void (*f)(void) = on_first_take;
        on_first_take = NULL;
        f();
    }
    *copy = NULL; *bg = 0; *end = LEN; *doff = 0; *dlen = 0; *have_obs = 0;
    pthread_mutex_lock(&mu);
    struct dcache_ent *e = dcache_find(0, ino, ci);
    if (!e || !e->dirty) { pthread_mutex_unlock(&mu); return 0; }
    *copy = malloc(LEN);
    assert(*copy);
    assert(put_win_open(ino, ci) == EFS_OK);
    __atomic_add_fetch(&inflight[ci], 1, __ATOMIC_ACQ_REL);
    memcpy(*copy, e->data, LEN);
    *len = LEN;
    *seq = take_seq(e);
    e->dirty = 0;
    pthread_mutex_unlock(&mu);
    return 1;
}
/* The flush's own PUTs land. */
static int put_pool_run(struct chunk_put_job *jobs, uint32_t batch)
{
    if (on_put) on_put();
    for (uint32_t i = 0; i < batch; i++) {
        jobs[i].rc = EFS_OK;
        (void)record_landing(jobs[i].ci, jobs[i].flush_seq, 0);
    }
    return EFS_OK;
}
#ifdef SKETCH_WAIT_CLOSE
uint64_t put_win_close_count(void);
#endif
#ifdef STEP1_FAILCOUNT
void put_win_failed(efs_ino_t ino);
int put_win_flush_begin(efs_ino_t ino);
int put_win_flush_failed_since(efs_ino_t ino);
void put_win_flush_end(efs_ino_t ino);
#endif
#define put_win_wait(i, m) hook_wait(i, m)
static int hook_wait(efs_ino_t ino, unsigned max_ms);
#define put_win_wait_close(i, g, m) hook_wait_close(i, g, m) /* a sketch's wait, when its source has one */
__attribute__((unused)) static int hook_wait_close(efs_ino_t ino, uint64_t seen, unsigned max_ms);
''' + function('dcache_flush_keep') + block('struct flush_pipe {') + '\n' + \
    function('dcache_flush_complete') + function('flush_pipe_init') + function('flush_pipe_drain') + \
    function('flush_pipe_add') + function('dcache_flush_ino_pass') + \
    (function('dcache_flush_needed_pass') if 'dcache_flush_needed_pass(' in write else '') + \
    (function('dcache_flush_ino_seq') if 'dcache_flush_ino_seq(' in write else '') + \
    function('efs_dcache_flush_ino', static=False) + r'''
#undef put_win_wait
#undef put_win_wait_close
static int hook_wait(efs_ino_t ino, unsigned max_ms)
{
    if (on_wait) on_wait(++waits);
    last_wait = put_win_wait(ino, max_ms);
    waits_done++;
    st(&waits_done_pub, (uint64_t)waits_done);
    return last_wait;
}
#ifdef SKETCH_WAIT_CLOSE
int put_win_wait_close(efs_ino_t ino, uint64_t seen, unsigned max_ms);
#endif
__attribute__((unused)) static int hook_wait_close(efs_ino_t ino, uint64_t seen, unsigned max_ms)
{
    if (on_wait) on_wait(++waits);
#ifdef SKETCH_WAIT_CLOSE
    last_wait = put_win_wait_close(ino, seen, max_ms);
    st(&waits_done_pub, (uint64_t)waits_done + 1);
#else
    (void)ino; (void)seen; (void)max_ms;
    abort();
#endif
    waits_done++;
    return last_wait;
}

/* The background flusher (the reclaim thread). Commands, atomic: */
enum { B_IDLE, B_STEAL, B_FAIL, B_LAND, B_FAIL_LATE, B_CHURN, B_QUIT, B_LAND_HOLD, B_PUBLISH, B_FAIL_CLOSE_FIRST, B_STREAM, B_OVERTAKE, B_LAND_LATE };
static uint64_t churning, stop_churn; /* atomic (case e) */
/* Case e: rewrite Y and PUT each image; the next window opens before the last closes. */
static void churn(void)
{
    struct chunk_put_job prev, next;
    uint8_t *pcopy = NULL, *ncopy = NULL;
    uint32_t plen = 0, nlen = 0;
    uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
    int have = 0;
    while (!ld(&stop_churn)) {
        pthread_mutex_lock(&mu);
        g_ent[Y].data[0]++;                       /* a write() after the call began */
        g_ent[Y].ver++;
        g_ent[Y].dirty = 1;
        pthread_mutex_unlock(&mu);
        if (dcache_steal_dirty(INO, Y, &ncopy, &nlen, &bg, &sq, &end, &doff, &dlen, &obs, &ho) != 1)
            continue;                             /* the flush took it */
        memset(&next, 0, sizeof(next));
        next.ino = INO; next.ci = Y; next.flush_seq = sq;
        if (have) {                               /* the last image lands after the next window opened */
            prev.rc = EFS_OK;
            (void)record_landing(Y, prev.flush_seq, 1); /* overtaken by the next snapshot: no record (D1) */
            (void)dcache_flush_complete(&prev, &pcopy, plen);
        }
        prev = next; pcopy = ncopy; plen = nlen; have = 1;
        st(&churning, 1);
        for (uint64_t t = now_ms(); now_ms() - t < 2;) sched_yield();
    }
    if (have) {
        prev.rc = EFS_OK;
        (void)record_landing(Y, prev.flush_seq, 1);
        (void)dcache_flush_complete(&prev, &pcopy, plen);
    }
}
static uint64_t cmd, done;            /* main sets cmd; the thread sets done = cmd when finished */
static uint64_t waiting;              /* main is about to block in the window wait */
static uint64_t recorded, flush_returned; /* atomic (cases h, j) */
/* Case h: hold between the record and the mark until the flush returned, at most 50 ms (devel's flush waits). */
static void hold_after_record(void)
{
    st(&recorded, 1);
    for (uint64_t t = now_ms(); !ld(&flush_returned) && now_ms() - t < 50;) sched_yield();
}
/* The step-1 sketch counts a failed PUT that leaves its chunk to retry; devel counts nothing. */
static void failure_note(void)
{
#ifdef STEP1_FAILCOUNT
    put_win_failed(INO);
#endif
}
/* Case m: a writer that streams with gaps, as shape 3: write, take, PUT, land, close, then 1 ms with no window. */
static void stream(void)
{
    while (!ld(&stop_churn)) {
        uint8_t *c = NULL; uint32_t n = 0;
        uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
        pthread_mutex_lock(&mu);
        g_ent[Y].data[0]++;
        g_ent[Y].ver++;
        g_ent[Y].dirty = 1;
        pthread_mutex_unlock(&mu);
        if (dcache_steal_dirty(INO, Y, &c, &n, &bg, &sq, &end, &doff, &dlen, &obs, &ho) == 1) {
            struct chunk_put_job j;
            memset(&j, 0, sizeof(j));
            j.ino = INO; j.ci = Y; j.flush_seq = sq; j.rc = EFS_OK;
            (void)record_landing(Y, sq, 1);
            (void)dcache_flush_complete(&j, &c, n);
        }
        st(&churning, 1);
        for (uint64_t t = now_ms(); now_ms() - t < 1;) sched_yield();
    }
}
static void *background(void *arg)
{
    (void)arg;
    struct chunk_put_job job;
    uint8_t *copy = NULL;
    uint32_t len = 0;
    uint64_t seen = 0;
    for (;;) {
        uint64_t c;
        while ((c = ld(&cmd)) == seen) sched_yield();
        seen = c;
        uint64_t op = c & 0xff;
        if (op == B_QUIT) { st(&done, c); break; }
        if (op == B_CHURN) {
            churn();
        } else if (op == B_STREAM) {
            stream();
        } else if (op == B_LAND_HOLD) {           /* case h */
            job.rc = EFS_OK;
            on_record = hold_after_record;
            (void)record_landing(X, job.flush_seq, 1);
            on_record = NULL;
            (void)dcache_flush_complete(&job, &copy, len);
        } else if (op == B_LAND_LATE) {           /* case k: W2 lands 20 ms later */
            for (uint64_t t = now_ms(); now_ms() - t < 20;) sched_yield();
            job.rc = EFS_OK;
            (void)record_landing(X, job.flush_seq, 1);
            (void)dcache_flush_complete(&job, &copy, len);
        } else if (op == B_OVERTAKE) {            /* case k: a write after the call, X taken again (W2), W1 lands overtaken */
            uint8_t *c2 = NULL; uint32_t n2 = 0;
            uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
            pthread_mutex_lock(&mu);
            g_ent[X].data[0]++; g_ent[X].ver++; g_ent[X].dirty = 1;
            pthread_mutex_unlock(&mu);
            assert(dcache_steal_dirty(INO, X, &c2, &n2, &bg, &sq, &end, &doff, &dlen, &obs, &ho) == 1);
            job.rc = EFS_OK;
            assert(record_landing(X, job.flush_seq, 1) == 0); /* 6916: OK, no record, no mark */
            (void)dcache_flush_complete(&job, &copy, len);
            memset(&job, 0, sizeof(job));
            job.ino = INO; job.ci = X; job.flush_seq = sq;  /* W2, landed by a later B_LAND */
            copy = c2; len = n2;
        } else if (op == B_PUBLISH) {             /* case i: a publication commits X; dirty cleared, no PUT (7671-7679) */
            pthread_mutex_lock(&mu);
            g_ent[X].committed_ver = g_ent[X].ver;
            g_ent[X].dirty = 0;
            pthread_mutex_unlock(&mu);
        } else if (op == B_FAIL_CLOSE_FIRST) {    /* case j: dcache_flush_slot_inner_budgeted, write.c 9388-9470 */
            pthread_mutex_lock(&mu);              /* io + mu held from 9388 to past the re-dirty */
            __atomic_sub_fetch(&inflight[X], 1, __ATOMIC_ACQ_REL);
            failure_note();                       /* step 1: counted before the close, with mu held to the re-dirty */
            put_win_close(INO, X);                /* 9398: the window closes first */
            for (uint64_t t = now_ms(); !ld(&waits_done_pub) && now_ms() - t < 50;) sched_yield();
            g_ent[X].dirty = 1;                   /* 9466-9470: then the failed PUT re-dirties */
            pthread_mutex_unlock(&mu);
            free(copy);
            copy = NULL;
        } else if (op == B_STEAL) {
            uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
            assert(dcache_steal_dirty(INO, X, &copy, &len, &bg, &sq, &end, &doff, &dlen, &obs, &ho) == 1);
            memset(&job, 0, sizeof(job));
            job.ino = INO; job.ci = X; job.flush_seq = sq;
        } else if (op == B_FAIL || op == B_LAND || op == B_FAIL_LATE) {
            if (op == B_FAIL_LATE) { /* let the main thread block in the wait first */
                spin_until(&waiting, 1);
                for (uint64_t t = now_ms(); now_ms() - t < 30;) sched_yield();
            }
            job.rc = op == B_LAND ? EFS_OK : EFS_ERR_BUSY; /* a PUT that is not final: retry later */
            if (op == B_LAND) (void)record_landing(X, job.flush_seq, 1);
            (void)dcache_flush_complete(&job, &copy, len);
        }
        st(&done, c);
    }
    return NULL;
}
static uint64_t seqno;
static void bg_do(uint64_t op) { uint64_t c = (++seqno << 8) | op; st(&cmd, c); spin_until(&done, c); }
static void bg_start(uint64_t op) { st(&cmd, (++seqno << 8) | op); }
static void bg_join(void) { spin_until(&done, ld(&cmd)); }

static void fail_now(void) { bg_do(B_FAIL); }
static void land_now(void) { bg_do(B_LAND); }
static int fired;
static void put_once_fail(void) { if (!fired++) fail_now(); }
static void put_once_land(void) { if (!fired++) land_now(); }
static void fail_at_first_wait(int n) { if (n == 1) fail_now(); }
static void land_at_first_wait(int n) { if (n == 1) land_now(); }
/* c: the PUT of X fails while the flush waits for it; X is stolen again before the flush takes it;
 * that PUT lands only when the flush waits again (never, on devel: it does not wait again). */
static void wait_then_fail(int n) { if (n == 1) st(&waiting, 1); if (n == 2 && steal_fired) bg_start(B_LAND); } /* only a re-stolen X has a PUT to land */
static void resteal(void) { bg_do(B_STEAL); }
static void publish_now(void) { bg_do(B_PUBLISH); }
/* k: at the first wait W1 is overtaken (no record) and W2 opens; W2 lands while the flush waits (a thread, so a
 * flush that does not wait returns with W2 open). */
static void overtake_then_land(int n) { if (n == 1) { bg_do(B_OVERTAKE); bg_start(B_LAND_LATE); } }
/* n, o: the background flusher takes X just before the flush does, and fails it just before the flush's wait looks. */
static uint64_t snatch_until;
static int snatched;
static void snatch_x(void) { if (now_ms() < snatch_until) { bg_do(B_STEAL); snatched = 1; } }
static void fail_snatched(int n) { (void)n; if (snatched) { snatched = 0; bg_do(B_FAIL); } }
static void fail_close_first_at_first_wait(int n) { if (n == 1) { bg_start(B_FAIL_CLOSE_FIRST); for (uint64_t t = now_ms(); put_win_busy(INO) && now_ms() - t < 1000;) sched_yield(); } }

static void reset(void)
{
    for (uint32_t ci = 0; ci < NCH; ci++) {
        if (!g_ent[ci].data) g_ent[ci].data = calloc(1, LEN);
        pthread_mutex_lock(&mu);
        g_ent[ci].ino = INO; g_ent[ci].ci = ci; g_ent[ci].dirty = 1; /* written before the call */
        g_ent[ci].ver = 1; g_ent[ci].obj_ver = 0; g_ent[ci].committed_ver = 0;
        g_ent[ci].object_seq = 0; g_ent[ci].snap_seq = 0;
        pthread_mutex_unlock(&mu);
        st(&landed[ci], 0); st(&inflight[ci], 0);
    }
    st(&g_seq, 0);
    on_put = NULL; on_wait = NULL; on_steal = NULL; on_first_take = NULL; on_steal_x = NULL; lists = 0; fired = 0; last_wait = -99;
    st(&recorded, 0); st(&flush_returned, 0); st(&waits_done_pub, 0);
    waits = waits_done = steal_fired = 0;
    st(&waiting, 0); st(&churning, 0); st(&stop_churn, 0); st(&g_deadline, 0);
}
/* Returns 1 when the call is honest: an error, or 0 with every chunk carried by the REPORT. */
static int run_case(char k)
{
    for (int attempt = 0; attempt < 20; attempt++) {
        reset();
        if (k == 'f' || k == 'g' || k == 'h' || k == 'j' || k == 'k' || k == 'n' || k == 'o') /* X the only chunk not landed */
            for (uint32_t ci = 0; ci < NCH; ci++)
                if (ci != X) {
                    pthread_mutex_lock(&mu); g_ent[ci].dirty = 0; g_ent[ci].obj_ver = 1; pthread_mutex_unlock(&mu);
                    st(&landed[ci], 1);
                }
        for (uint32_t ci = 0; ci < NCH; ci++) entry_ver[ci] = 1;
        if (k == 'e' || k == 'm') {
            bg_start(k == 'e' ? B_CHURN : B_STREAM);
            spin_until(&churning, 1);
            st(&g_deadline, now_ms() + (k == 'e' ? 300 : 3000));
        } else if (k != 'i' && k != 'n' && k != 'o')
            bg_do(B_STEAL);                               /* X: clean, in the background flusher's window */
        if (k == 'h') { bg_start(B_LAND_HOLD); spin_until(&recorded, 1); } /* X recorded, not yet marked */
        if (k == 'i') on_first_take = publish_now;
        if (k == 'j') on_wait = fail_close_first_at_first_wait;
        if (k == 'k') on_wait = overtake_then_land;
        if (k == 'n' || k == 'o') { snatch_until = now_ms() + 1500; snatched = 0; on_steal_x = snatch_x; on_wait = fail_snatched; }
        if (k == 'n') st(&g_deadline, now_ms() + 300);
        struct efs_wait_scope scope;
        if (k == 'o') efs_wait_scope_enter(&scope, 0);
        uint64_t t_call = now_ms();
        if (k == 'a') on_wait = fail_at_first_wait;
        if (k == 'b') on_put = put_once_fail;
        if (k == 'c') { on_wait = wait_then_fail; on_steal = resteal; bg_start(B_FAIL_LATE); }
        if (k == 'd') on_put = put_once_land;
        if (k == 'f') on_wait = land_at_first_wait;
        if (k == 'g') on_wait = fail_at_first_wait;
        int rc = efs_dcache_flush_ino(INO);
        uint64_t call_ms = now_ms() - t_call;
        if (k == 'o') efs_wait_scope_leave(&scope);
        int carried_n = 0;
        for (uint32_t ci = 0; ci < NCH; ci++) carried_n += carried(ci); /* at the call's return */
        st(&flush_returned, 1);
        if (k == 'c') { st(&waiting, 1); bg_join(); } /* a flush that never waited still lets the thread finish */
        if (k == 'e' || k == 'm') { st(&stop_churn, 1); bg_join(); st(&g_deadline, 0); }
        if (k == 'h' || k == 'j' || k == 'k') bg_join();
        on_steal_x = NULL;
        if (snatched) { snatched = 0; bg_do(B_FAIL); } /* clean up: X back to dirty, its window closed */
        if (k == 'n') st(&g_deadline, 0);
        int carried = carried_n;
        int x_dirty, x_window = put_win_busy(INO);
        pthread_mutex_lock(&mu); x_dirty = g_ent[X].dirty; pthread_mutex_unlock(&mu);
        if (k == 'c' && !steal_fired)
            continue;                                     /* the failure came before the wait looked: try again */
        if (x_window) bg_do(B_LAND);                     /* clean up (c): the re-stolen PUT */
        if (!put_win_busy(INO) && put_win_wait(INO, 0) != 0) abort();
        /* e: no false 0 only. Its writer's PUTs are each overtaken by the next snapshot (write.c 6916), so none is
         * recorded while it runs and an error is honest; whether a mounted writer's PUTs are is not modelled. */
        int honest = k == 'd' || k == 'f' || k == 'h' || k == 'i' || k == 'k' || k == 'm' ? rc == EFS_OK && carried == NCH
                                                                                         : rc != EFS_OK || carried == NCH;
        if ((k == 'n' && call_ms > 1000) || (k == 'o' && call_ms > 700)) {
            printf("case %c rc=%d call_ms=%llu FAIL: the call ran past its bound\n", k, rc, (unsigned long long)call_ms);
            return 0;
        }
        printf("case %c rc=%d report_carries=%d/%d x_carried=%d x_dirty_after=%d x_in_window_after=%d wait=%d passes=%d attempt=%d %s\n",
               k, rc, carried, NCH, carried == NCH, x_dirty, x_window, last_wait, lists, attempt,
               honest ? "PASS" : rc == EFS_OK ? "FAIL: the call returns 0 and the REPORT does not carry chunk X, written before it"
                                              : "FAIL: the call fails although every chunk written before it landed");
        return honest;
    }
    printf("case %c: the window wait never saw the background PUT open (20 attempts)\n", k);
    return 0;
}
int main(int argc, char **argv)
{
    pthread_t t;
    flush_thread = pthread_self();
    assert(!pthread_create(&t, NULL, background, NULL));
    int bad = 0;
    for (int i = 1; i < argc; i++)
        bad += !run_case(argv[i][0]);
    bg_do(B_QUIT);
    assert(!pthread_join(t, NULL));
    return bad ? 1 : 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-flush-foreign-') as d:
    p = Path(d) / 't.c'
    p.write_text(source)
    exe = p.with_suffix('')
    pwt = Path(put_window).read_text()
    sketch = (['-DSKETCH_WAIT_CLOSE'] if 'put_win_wait_close(' in pwt else []) + \
        (['-DSTEP1_FAILCOUNT'] if 'void put_win_failed(' in pwt else [])
    subprocess.run(['cc'] + sanitize_env.cflags() + sketch + ['-DEFS_WAIT_B_MS=200', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-g',
                    '-Wno-unused-function', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    put_window, str(root / 'src/client/progress.c'), str(p), '-o', str(exe)],
                   check=True)
    r = subprocess.run(sanitize_env.wrap() + [str(exe)] + CASES, capture_output=True, text=True,
                       timeout=sanitize_env.timeout(60))
sys.stdout.write(r.stdout)
tsan = r.stderr.count('WARNING: ThreadSanitizer')
print('program rc=%d tsan_warnings=%d' % (r.returncode, tsan))
assert not tsan and r.returncode in (0, 1), r.stderr[-4000:]
lines = {m.group(1): m.group(2) for m in re.finditer(r'^case (\w) .* (PASS|FAIL)', r.stdout, re.M)}
assert set(lines) == set(CASES), r.stdout
failed = sorted(k for k, v in lines.items() if v != 'PASS')
assert not failed, 'false 0 (a, b, c, e, g, j, n, o), false error (d, f, h, i, k, m) or past the bound (n, o) from the flush of fsync()/close(): cases %s' % failed
print('flush beside other flushers: no false 0 after a failed background PUT, no false error beside a writer that never stops PASS')
