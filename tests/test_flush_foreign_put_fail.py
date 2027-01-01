#!/usr/bin/env python3
"""clientflush piece 4: the flush of fsync()/close() must not return 0 while a chunk written before
the call is carried by no REPORT (after another flusher's PUT of it failed), and must not fail
beside a writer that never stops when every chunk written before the call has landed (K171).

The flush of fsync()/close() is efs_dcache_flush_ino (write.c): pass 1 lists the inode's dirty
chunks once and PUTs them, put_win_wait waits for PUT windows, and a second pass runs only when
the wait returned 1. Then the caller sends the REPORT, which carries only chunks whose PUT landed.
A background flusher (the reclaim thread, chunk_put_worker, the slot flush) steals the file's chunks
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
  j  the slot flush's failure exit (dcache_flush_slot_inner_budgeted): the window closes (9398) before the re-dirty (9430-9470), the shard mutex
     held from the close to the re-dirty; the wait looks in between and returns 0
  k  X's PUT is overtaken (6916-6921: OK, nothing recorded) by a newer image of X, which lands 20 ms later (D1)
  m  shape 3: a writer that streams with 1 ms gaps; deadline 3 s
  n  rounds with no progress: X is the only chunk not landed. Each time the flush goes to take X, the
     background flusher takes it first, and fails it just before the flush's wait looks (no window open
     then), for 1.5 s. Deadline 300 ms, no wait scope. The call must end within 1 s
  o  as n, in a wait scope (close and fsync run in one) with no deadline: B is 200 ms in this build
     (-DEFS_WAIT_B_MS=200). The call must end within 0.7 s
  p  shape 3 (m) plus a chunk Z first written after the call (clean and landed at entry) whose PUTs by another
     flusher fail fast in the writer's gaps from the flush's first take; deadline 3 s
  q  as p, in a wait scope (B 200 ms); p and q series: 4/4 carried with 0 or BUSY, the results devel gives (BUSY is K171)
  r  the step-1 record's first allocation fails: the call must return EFS_ERR_NOMEM, round 1 not run (n/a on devel)
  s  in a scope, the operation stalled 250 ms (> B) before the call, nothing advanced since; X fails at the first wait
  t  a second flush starts inside the first's round (X in a foreign window), then X fails; each sampled at its return
  u  a free-running taker of X whose PUT fails 20 us after each take (write.c 8927, 9326 fail with no PUT at all);
     deadline 300 ms; within 1 s
  v  X taken by another flusher while the step-1 flush captures; it fails at the first wait
  w  chunk 0, stored by the first round, written again and failed, then taken first at each flush take (as n)
  x  X fails at the first wait (order a, devel's red); after round 1 it is taken again, recorded, not yet marked
  y  as w, on Z, first written after the call began
  z  X fails while the first wait blocks (wait returns 1); pass 2 stores X and the deadline passes during that upload:
     devel's true 0, which a bound tested before the stored test would turn into BUSY
  A  (review difference a) X fails at the first wait; after round 1 another flusher takes it again; when the flush
     waits for that window, the image lands recorded (X stored and marked) and X is rewritten and taken nonstop, the
     next window opening before the last closes; deadline 300 ms. Must be 0: X's bytes are stored and reported
  B  (review difference b) as z with no scope and no deadline, the further rounds' time spent (built 1 ms): pass 2
     stores X; X is written again and taken by another flusher whose PUT lands 20 ms later. Must be 0: a wait for the
     stored chunk's mark must not end BUSY on the further rounds' time
  C  X fails at the first wait and is taken again (W2) after it; in a further round, just before the flush takes X,
     W2 lands recorded and X is written again; the flush's own PUT of X fails. Must be 0: X's bytes are stored (a
     further round's error is not returned for a chunk stored meanwhile)
  D  as C to the further round; X is not taken (in W2's window) and the flush waits; while it waits X is written
     again and taken (W3), W2 lands overtaken (no record), W3 lands 20 ms later. Must be 0 with X carried: the window
     wait returned when W2 closed, and X is looked at again (W3 in flight)
  E  X fails at the first wait; after it another flusher takes X and stores it; then X is written again and a taker
     fails it nonstop (as u, each window open 2 ms); deadline 300 ms. Must be 0 in time: a stored chunk leaves the set, and the later bytes' failures are not
     the call's
  F  round 1 stores every chunk; then each fails at another flusher and is taken by a later taker whose window stays
     open past the call (its PUT never returns); deadline 2 s. Must be 0 with 4/4 within 1 s, whatever the count: a
     stored chunk waits for the PUT that stored it only (put_win_wait_marked), not a later taker's window
  G  X stored by another flusher whose PUT returned (record and mark) while its window stays open past the call (a
     pipe still waiting for its batch); deadline 2 s. Must be 0 within 1 s: the wait ends at the mark, not the close
  H  round 1 stores every chunk; X fails at another flusher, a third flusher takes it and records its landing, and marks
     it only once the flush sleeps in the mark wait (put_win_mark_waiters); its window stays open past the call;
     deadline 2 s. Must be 0 within 1 s: the mark wakes a sleeping mark waiter (the broadcast is kept for mark waiters)
  I  (the reviewer's follow-up to 5b) as H, in a wait scope stalled 250 ms (> B) before the call, as s, and with no
     deadline. Must be 0 within 1 s: X is stored and only its mark is outstanding, with no RPC between record and mark.
     A stalled scope's rule must not turn that wait into BUSY (fsync() EIO for bytes that are stored). The storing
     flusher here has no scope (as the reclaim thread): its window carries no record. Red on devel 057029962:
     put_win_wait_marked returned BUSY at its first look; since the fix its B starts at its own begin.
  J  (companion of I) as I, the storing flusher in a wait scope with an event just before its record (its last
     fragment's acknowledgement, write.c 4772 before 7000). Must be 0 within 1 s, on devel and with the fix: the
     window's record carries a fresh event, so the scoped route needs no exception to "Waits in series"
e's writer's PUTs are each overtaken by the next image, so none is recorded and its BUSY is honest in the model.
Required: d, f, h, i, k, m, w, y, z, A, B, C, D, E, F, G, H, I, J: rc 0 and the REPORT carries all 4 chunks (no false error); p, q: all 4 carried
and rc 0 or BUSY; r: NOMEM; the others: rc != 0 or all 4 carried (no false 0); n, o, q, u (and A within 200 ms) also return in time. Under
a step-1 source the flush lists at most twice (a further round takes one chunk, not the listing over all shards).
Default set: every case but p, q and u, which are series cases (intermittent on devel; run them by name, repeatedly),
and I and J, which run under their own command (make test: test_flush_foreign_put_fail.py I J).
On devel a, b, c, g, j, n, o, s, x, A, C, D are false 0s every run; u in some; q BUSY with all carried in some, on devel and
step 1 alike; p BUSY in some runs on nuc (round 1's wait, devel's code). Case i's clear is lane code, unreachable on a mount.
Wired with the K249 fix (piece 5b): make test, both sanitizer lists.
Usage: test_flush_foreign_put_fail.py [case ...]   (default: every case)
Sanitizers: EFS_TEST_TSAN=1 / EFS_TEST_SANITIZE=1. Sources: WRITER_TEST_SOURCE, PUT_WINDOW_SOURCE (a
design sketch, scripts/evidence/clientflush/flush_rule_sketch.py, passes both). The model also
answers what a rule keyed to the bytes present at entry reads of a chunk, when such a source asks:
dcache_entry_needs (the chunks dirty or in a PUT at entry, with the snapshot sequence that carries
their bytes) and dcache_landed_seq (the newest snapshot whose PUT landed: object_seq in write.c).

K171 rule B (D80), `own` mode (make test: test_flush_foreign_put_fail.py own): the flush thread is the one of a close() or
fsync(). Every case above runs again, and the owned pass, dcache_own_look and put_window.c are compiled for real; the
landing stub keeps an owned copy unless a newer one is recorded (the real test and its table stamp:
test_fold_observation.py). The wait hook is the wait for another flusher's upload; where the pass met none, the case's
after-first-wait hook runs at the pass's end.
  e  must now return 0 with all 4 carried (devel: BUSY, the K171 defect: red there)
  L  a plain close() behind a stream of writes: all 4 chunks are in uploads taken before the call, which land. Must be 0
     with no upload by the flush itself
  M  X's upload taken before the call is overtaken by a newer one that never ends. Must be 0 within 1 s with one upload
     by the flush: no wait for the newer one (devel: BUSY)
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
SERIES = 'pqu'  # intermittent on devel: run by name in a series (scripts/evidence/clientflush), not in the default set
STALL = 'IJ'  # a stalled scope each (250 ms): their own make test command, test_flush_foreign_put_fail.py I J
ALL = 'abcdefghijkmnopqrstuvwxyzABCDEFGHIJ'
OWN_ONLY = 'LM'  # K171 rule B: only in own mode
OWN = sys.argv[1:2] == ['own']  # the flush of close()/fsync(): its thread takes its own copies (put_win_own_scope)
ALL += OWN_ONLY
CASES = sys.argv[1 + OWN:] or [c for c in ALL if c not in SERIES + STALL + ('' if OWN else OWN_ONLY)]
assert all(c in ALL and len(c) == 1 for c in CASES), __doc__
# The further rounds' time without a scope (8 s) is built as a variable the cases set (B spends it). A source that
# writes it as a literal (the sketch at 2d25a92ca) is read with the literal replaced by the macro the fix defines.
write = write.replace('efs_wait_now_ms() + 8000u;', 'efs_wait_now_ms() + EFS_FLUSH_ROUNDS_MS;')
# The step-1 record: in the sketch's write.c, or in put_window.h (the fix), which the harness includes.
STEP1_IN_WRITE = 'struct put_win_flush {' in write
PW_H = Path(put_window).parent / 'put_window.h'
STEP1 = STEP1_IN_WRITE or (PW_H.exists() and 'struct put_win_flush {' in PW_H.read_text())


def step1_decls():
    """The step-1 sketch's record and prototypes (a fix puts them in put_window.h)."""
    if not STEP1_IN_WRITE:
        return ''
    protos = re.findall(r'^(?:void|int) put_win_\w+\([^;{]*\);$', write, re.M)
    return block('struct put_win_flush {') + '\n' + '\n'.join(protos) + '\nextern int put_win_test_nomem;\n'


def own_pass():
    """K171 rule B's pass, its wait for another flusher's upload hooked; empty for a source without it."""
    if 'dcache_flush_owned_pass(' not in write:
        return ''
    body = function('dcache_flush_owned_pass')
    assert body.count('put_win_wait_marked(ino, ci, w)') == 1
    return ('static int hook_wait_own(efs_ino_t ino, uint32_t ci, uint64_t w);\n'
            'static int hook_pass_end(int rc);\n#define efs_writer_state_owned(w) ((void)(w), 0)\n' +
            function('cmp_u32') + function('dcache_newest_stored') + function('dcache_own_look') +
            body.replace('put_win_wait_marked(ino, ci, w)', 'hook_wait_own(ino, ci, w)'))


def own_hooked(text):
    return text.replace('dcache_flush_owned_pass(ino, &r, seq0)', 'hook_pass_end(dcache_flush_owned_pass(ino, &r, seq0))')


# The sketch's capture walks each shard's dirty list under that shard's mutex (write.c 9547-9573's walk); the model
# has one shard, mu.
CAPTURE = r'''
static int dcache_flush_capture(efs_ino_t ino, struct put_win_flush *r)
{
    put_win_flush_add_windows(r);
    if (on_capture) on_capture();
    pthread_mutex_lock(&mu);
    for (uint32_t ci = 0; ci < NCH; ci++)
        if (g_ent[ci].ino == ino && g_ent[ci].dirty && g_ent[ci].data)
            put_win_flush_add(r, ci);
    pthread_mutex_unlock(&mu);
    put_win_flush_add_windows(r);
    return put_win_flush_captured(r);
}
'''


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
static unsigned flush_rounds_ms = 8000; /* EFS_FLUSH_ROUNDS_MS: the further rounds' time without a scope (B: 1 ms) */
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
''' + block('struct put_batch {') + '\n' + block('struct chunk_put_job {') + r'''
/* The cache: one entry per chunk of INO, under mu (the slot's dcache_mu). snap_seq, object_seq as struct
 * dcache_ent (write.c ~6284-6298); ver counts the write()s into the body, so an image is known by the ver it copied
 * (an oracle, not a write.c field); committed_ver: bytes published by another path (a publication, write.c 7671-7679). */
struct dcache_ent { efs_ino_t ino; uint32_t ci; uint8_t *data; int dirty; uint64_t snap_seq, object_seq, obj_ver, ver, committed_ver;
                   uint64_t committed_object, committed_seq; /* 0: no REPORT is modelled (dcache_flush_keep's test) */
                   uint64_t table_seq, given_up_seq; int pin_held, taken_back, stalled; void *writer; uint32_t len; /* dcache_own_look's */ };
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
#ifdef PW_SEQ
static void put_marked(uint32_t ci, uint64_t seq) { put_win_marked(INO, ci, seq); }
#else
static void put_marked(uint32_t ci, uint64_t seq) { (void)ci; (void)seq; }
#endif
/* A PUT that stored its object, as dcache_put_now_budgeted (write.c): overtaken by a newer snapshot -> EFS_OK with no
 * record and no mark (6916-6921, dcache_snapshot_superseded 6582-6590); else the record (6982-6987: only a snapshot
 * not older than object_seq), and only then the mark (7016). Returns 1 when it marked. */
static int record_landing(uint32_t ci, uint64_t seq, int background)
{
    struct dcache_ent *e = &g_ent[ci];
    if (background) efs_wait_event(); /* the last fragment's acknowledgement (write.c 4772), before the record (7000); no-op without a scope */
    int owned = 0;
#ifdef PW_OWN
    owned = put_win_is_owned(INO, ci, seq);
#endif
    pthread_mutex_lock(&mu);
    if (seq && (owned ? e->object_seq > seq : e->snap_seq > seq)) {
        pthread_mutex_unlock(&mu);
        put_marked(ci, seq); /* dcache_put_now returned OK */
        return 0;
    }
    if (!seq || seq >= e->object_seq) {
        e->object_seq = e->table_seq = seq;
        e->obj_ver = ver_of_seq[seq];
    }
    pthread_mutex_unlock(&mu);
    if (background && on_record) on_record();
    st(&landed[ci], 1);
    put_marked(ci, seq); /* dcache_put_now returned OK, after its record and mark (put_win_marked) */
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
__attribute__((unused)) static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t ino, uint32_t ci) { return dcache_find(s, ino, ci); }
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
__attribute__((unused)) static uint64_t dcache_seq_now(void) { return ld(&g_seq); } /* write.c dcache_seq_now */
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
static void (*on_steal_x)(void);      /* before each steal of snatch_ci by the flush (n, o, w) */
static uint32_t snatch_ci = X;        /* the chunk the background flusher takes (X; W0 in w) */
static void (*on_capture)(void);      /* step 1: between the capture's first window list and its shard walk (v) */
static void (*on_waited)(int n);      /* after the flush's n-th PUT-window wait returned (w) */
static void (*on_landed)(void);       /* after the flush's PUT batch landed (B) */
static int own_fail;                  /* C: the flush's own PUTs fail (BUSY, no record) */
static int lists, last_wait, first_wait, waits, waits_done, steal_fired, x_takes;
static uint64_t bg_fails; /* atomic: failed background PUTs (u, p) */
static uint64_t waits_done_pub; /* atomic copy of waits_done for the background thread */
static pthread_t flush_thread;
static int own_mode;
static void own_enter(void)
{
#ifdef PW_OWN
    (void)put_win_own_scope(own_mode);
#endif
}
static uint64_t own_takes; /* uploads the flush thread took itself */
#define dcache_prepare_pressure(...) 0 /* foreground flush only */
static int dcache_dirty_cis_of(efs_ino_t ino, uint32_t **out)
{
    if (pthread_equal(pthread_self(), flush_thread)) ++lists;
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
    /* the thread test first: the hooks are the flush thread's, and the background flusher takes through here too */
    if (pthread_equal(pthread_self(), flush_thread) && on_steal && waits_done && !steal_fired) {
        steal_fired = 1;
        on_steal();
    }
    if (ci == X && pthread_equal(pthread_self(), flush_thread))
        x_takes++;
    if (pthread_equal(pthread_self(), flush_thread) && on_steal_x && ci == snatch_ci)
        on_steal_x();
    if (pthread_equal(pthread_self(), flush_thread) && on_first_take) {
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
    *seq = take_seq(e);
#ifdef PW_SEQ
    assert(put_win_open(ino, ci, *seq) == EFS_OK);
#else
    assert(put_win_open(ino, ci) == EFS_OK);
#endif
    __atomic_add_fetch(&inflight[ci], 1, __ATOMIC_ACQ_REL);
    memcpy(*copy, e->data, LEN);
    *len = LEN;
    e->dirty = 0;
    if (pthread_equal(pthread_self(), flush_thread))
        own_takes++;
    pthread_mutex_unlock(&mu);
    return 1;
}
/* The flush's own PUTs land. */
static int put_pool_run(struct chunk_put_job *jobs, uint32_t batch)
{
    if (pthread_equal(pthread_self(), flush_thread) && on_put) on_put();
    for (uint32_t i = 0; i < batch; i++) {
        jobs[i].rc = own_fail && pthread_equal(pthread_self(), flush_thread) ? EFS_ERR_BUSY : EFS_OK;
        if (jobs[i].rc == EFS_OK)
            (void)record_landing(jobs[i].ci, jobs[i].flush_seq, 0);
    }
    if (pthread_equal(pthread_self(), flush_thread) && on_landed) on_landed();
    return EFS_OK;
}
#ifdef SKETCH_WAIT_CLOSE
uint64_t put_win_close_count(void);
#endif
''' + step1_decls() + r'''
#define put_win_wait(i, m) hook_wait(i, m)
static int hook_wait(efs_ino_t ino, unsigned max_ms);
#define put_win_wait_ci(i, c, m) hook_wait_ci(i, c, m)
__attribute__((unused)) static int hook_wait_ci(efs_ino_t ino, uint32_t ci, unsigned max_ms);
#define put_win_wait_close(i, g, m) hook_wait_close(i, g, m) /* a sketch's wait, when its source has one */
__attribute__((unused)) static int hook_wait_close(efs_ino_t ino, uint64_t seen, unsigned max_ms);
''' + '#define dcache_stop_refuses(e) 0 /* K508: no stop here */\n' + function('dcache_flush_keep') + block('struct flush_pipe {') + '\n' + r'''
/* No PUT pool here: the pipe sends whole batches through put_pool_run (K257's rolling path: test_k257_rolling_flush.py). */
static int put_pool_ensure(void){return -1;}
static void flush_pipe_reap(struct flush_pipe *p,int wait){(void)p;(void)wait;abort();}
#define FLUSH_REFILL (EFS_WRITE_PIPELINE / 2) /* unused without a pool */
static void flush_pipe_start(struct flush_pipe *p){(void)p;abort();}
''' + \
    function('dcache_flush_complete') + function('flush_pipe_init') + function('flush_pipe_unsent') + function('flush_pipe_retire') + function('flush_pipe_drain') + \
    function('flush_pipe_add') + 'static int dcache_truncate_skips(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; } /* K490: not a truncate */\n' + function('dcache_flush_ino_pass') + \
    (function('dcache_flush_needed_pass') if 'dcache_flush_needed_pass(' in write else '') + \
    (function('dcache_flush_ino_devel') if 'dcache_flush_ino_devel(' in write else '') + \
    (CAPTURE + own_pass() + function('dcache_flush_ci') if STEP1 else '') + \
    own_hooked(function('efs_dcache_flush_ino', static=False)) + r'''
#undef put_win_wait
#undef put_win_wait_close
#undef put_win_wait_ci
static int hook_wait(efs_ino_t ino, unsigned max_ms)
{
    if (!pthread_equal(pthread_self(), flush_thread))
        return put_win_wait(ino, max_ms); /* a second flush (t) */
    ++waits;
    if (on_wait) on_wait(waits);
    last_wait = put_win_wait(ino, max_ms);
    if (!waits_done) first_wait = last_wait;
    waits_done++;
    st(&waits_done_pub, (uint64_t)waits_done);
    if (on_waited) on_waited(waits_done);
    return last_wait;
}
#ifdef SKETCH_WAIT_CLOSE
int put_win_wait_close(efs_ino_t ino, uint64_t seen, unsigned max_ms);
#endif
#ifdef PW_OWN
static int own_waits; /* K171 rule B: the flush thread's waits for another flusher's upload in this call */
static int hook_wait_own(efs_ino_t ino, uint32_t ci, uint64_t w)
{
    if (!pthread_equal(pthread_self(), flush_thread))
        return put_win_wait_marked(ino, ci, w);
    own_waits++;
    if (on_wait) on_wait(++waits);
    last_wait = put_win_wait_marked(ino, ci, w);
    if (!waits_done) first_wait = last_wait;
    waits_done++;
    st(&waits_done_pub, (uint64_t)waits_done);
    if (on_waited) on_waited(waits_done);
    return last_wait;
}
static int hook_pass_end(int rc)
{
    if (rc == EFS_OK && !own_waits && on_waited && pthread_equal(pthread_self(), flush_thread)) {
        waits_done++;
        st(&waits_done_pub, (uint64_t)waits_done);
        on_waited(waits_done);
    }
    return rc;
}
#endif
/* The step-1 sketch's wait for one chunk's windows: the same hook as the window wait. */
__attribute__((unused)) static int hook_wait_ci(efs_ino_t ino, uint32_t ci, unsigned max_ms)
{
#ifdef STEP1_FAILCOUNT
    if (!pthread_equal(pthread_self(), flush_thread))
        return put_win_wait_ci(ino, ci, max_ms);
    ++waits;
    if (on_wait) on_wait(waits);
    last_wait = put_win_wait_ci(ino, ci, max_ms);
    waits_done++;
    st(&waits_done_pub, (uint64_t)waits_done);
    return last_wait;
#else
    (void)ino; (void)ci; (void)max_ms;
    abort();
#endif
}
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
enum { B_IDLE, B_STEAL, B_FAIL, B_LAND, B_FAIL_LATE, B_CHURN, B_QUIT, B_LAND_HOLD, B_PUBLISH, B_FAIL_CLOSE_FIRST, B_STREAM, B_OVERTAKE, B_LAND_LATE, B_TAKER, B_CHURN_X, B_REWRITE_STEAL, B_OVERTAKE_LATE, B_LAND_MARK, B_SCOPE_IN, B_SCOPE_OUT };
static uint64_t churning, stop_churn; /* atomic (case e) */
/* Case e: rewrite Y and PUT each image; the next window opens before the last closes. Case A: the same on X, from a
 * first image already taken (first, its copy fcopy) whose landing is recorded. */
static void churn(uint32_t ci, const struct chunk_put_job *first, uint8_t *fcopy, uint32_t flen)
{
    struct chunk_put_job prev, next;
    uint8_t *pcopy = NULL, *ncopy = NULL;
    uint32_t plen = 0, nlen = 0;
    uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
    int have = 0;
    if (first) { prev = *first; pcopy = fcopy; plen = flen; have = 1; }
    while (!ld(&stop_churn)) {
        pthread_mutex_lock(&mu);
        g_ent[ci].data[0]++;                      /* a write() after the call began */
        g_ent[ci].ver++;
        g_ent[ci].dirty = 1;
        pthread_mutex_unlock(&mu);
        if (dcache_steal_dirty(INO, ci, &ncopy, &nlen, &bg, &sq, &end, &doff, &dlen, &obs, &ho) != 1)
            continue;                             /* the flush took it */
        memset(&next, 0, sizeof(next));
        next.ino = INO; next.ci = ci; next.flush_seq = sq;
        if (have) {                               /* the last image lands after the next window opened */
            prev.rc = EFS_OK;
            (void)record_landing(ci, prev.flush_seq, 1); /* overtaken by the next snapshot: no record (D1) */
            (void)dcache_flush_complete(&prev, &pcopy, plen);
        }
        prev = next; pcopy = ncopy; plen = nlen; have = 1;
        st(&churning, 1);
        for (uint64_t t = now_ms(); now_ms() - t < 2;) sched_yield();
    }
    if (have) {
        prev.rc = EFS_OK;
        (void)record_landing(ci, prev.flush_seq, 1);
        (void)dcache_flush_complete(&prev, &pcopy, plen);
    }
}
static uint64_t cmd, done;            /* main sets cmd; the thread sets done = cmd when finished */
static uint64_t waiting;              /* main is about to block in the window wait */
static uint64_t recorded, flush_returned; /* atomic (cases h, j) */
/* Case h: hold between the record and the mark until the flush returned, at most 50 ms (devel's flush waits). */
#ifdef PW_MARK_WAITERS
extern unsigned put_win_mark_waiters; /* put_window.c: read under its mutex; a plain read here only orders the case */
#endif
static uint64_t mark_landed;
/* put_window.c's waits come here (built with -Defs_wait_cond=pw_wait_cond). A wait's first efs_wait_cond does not
 * sleep (efs_wait_begin zeroes cv_gen; progress.c 688); its second, begun under put_win_mu, lists the sleeper before
 * releasing it. Case H counts the mark wait's passes and marks only once the second has begun. */
static uint64_t mark_wait_passes;
int pw_wait_cond(struct efs_wait *w, struct efs_cv *c, pthread_mutex_t *mu, const struct efs_progress *source, uint64_t wake_ms);
int pw_wait_cond(struct efs_wait *w, struct efs_cv *c, pthread_mutex_t *mu, const struct efs_progress *source, uint64_t wake_ms)
{
#ifdef PW_MARK_WAITERS
    if (__atomic_load_n(&put_win_mark_waiters, __ATOMIC_RELAXED)) /* only the mark wait counts itself: case H's one waiter */
        __atomic_add_fetch(&mark_wait_passes, 1, __ATOMIC_RELEASE);
#endif
    return efs_wait_cond(w, c, mu, source, wake_ms);
}
static void record_then_await_mark_waiter(void)
{
    st(&recorded, 1);
    /* The mark (which takes put_win_mu) then lands while the waiter sleeps: only its broadcast can end that sleep. */
    for (uint64_t t = now_ms(); ld(&mark_wait_passes) < 2 && now_ms() - t < 1000;) sched_yield();
}
static void hold_after_record(void)
{
    st(&recorded, 1);
    for (uint64_t t = now_ms(); !ld(&flush_returned) && now_ms() - t < 50;) sched_yield();
}
/* The step-1 sketch counts a failed PUT that leaves its chunk to retry; devel counts nothing. */
static void failure_note(uint32_t ci)
{
#ifdef STEP1_FAILCOUNT
    put_win_failed(INO, ci);
#else
    (void)ci;
#endif
}
#define Z 3 /* p, q: a chunk first written after the call began */
static uint64_t failz; /* atomic: p, q: from the flush's first take on, each step also writes Z and fails its PUT */
/* A take and a failed PUT through the real dcache_flush_complete (keep exit), by a flusher other than the flush; the
 * PUT fails after hold_us. */
static void take_and_fail_after(uint32_t ci, unsigned hold_us)
{
    uint8_t *c = NULL; uint32_t n = 0;
    uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
    if (dcache_steal_dirty(INO, ci, &c, &n, &bg, &sq, &end, &doff, &dlen, &obs, &ho) != 1)
        return;
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    do clock_gettime(CLOCK_MONOTONIC, &t1);
    while ((uint64_t)(t1.tv_sec - t0.tv_sec) * 1000000u + (uint64_t)(t1.tv_nsec - t0.tv_nsec) / 1000u < hold_us);
    struct chunk_put_job j;
    memset(&j, 0, sizeof(j));
    j.ino = INO; j.ci = ci; j.flush_seq = sq; j.rc = EFS_ERR_BUSY;
    (void)dcache_flush_complete(&j, &c, n);
    __atomic_add_fetch(&bg_fails, 1, __ATOMIC_RELAXED);
}
/* Case u: a taker that fails fast, in a loop, taking X again at once: the flush finds X in its window at almost every
 * take. Its PUT fails 20 us after the take (the allocation exits under buffer pressure, write.c 8927, 9326, fail with
 * no PUT at all: re-mark, unlock, close, all under the shard mutex; this taker's window is open across a fail). */
static unsigned taker_hold_us = 20; /* E: 2000, so the flush finds X in the taker's window when it looks */
static void taker(void)
{
    while (!ld(&stop_churn)) {
        take_and_fail_after(X, taker_hold_us);
        st(&churning, 1);
    }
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
        for (uint64_t t = now_ms(); now_ms() - t < 1;) { /* the writer's gap */
            uint32_t f = ld(&failz) ? Z : NCH; /* p, q: a taker that fails fast, as u */
            if (f == NCH) { sched_yield(); continue; }
            pthread_mutex_lock(&mu);
            g_ent[f].data[0]++; g_ent[f].ver++; g_ent[f].dirty = 1;
            pthread_mutex_unlock(&mu);
            take_and_fail_after(f, 20);
        }
    }
}
static void *background(void *arg)
{
    (void)arg;
    struct chunk_put_job job;
    uint8_t *copy = NULL;
    uint32_t len = 0;
    uint64_t seen = 0;
    struct efs_wait_scope bgscope; /* case J: the storing flusher's operation */
    for (;;) {
        uint64_t c;
        while ((c = ld(&cmd)) == seen) sched_yield();
        seen = c;
        uint64_t op = c & 0xff;
        if (op == B_QUIT) { st(&done, c); break; }
        if (op == B_SCOPE_IN) {
            efs_wait_scope_enter(&bgscope, 0);
        } else if (op == B_SCOPE_OUT) {
            efs_wait_scope_leave(&bgscope);
        } else if (op == B_CHURN) {
            churn(Y, NULL, NULL, 0);
        } else if (op == B_CHURN_X) {             /* case A: X's taken image lands recorded, then X is rewritten nonstop */
            (void)record_landing(X, job.flush_seq, 1);
            st(&recorded, 1);
            churn(X, &job, copy, len);
            copy = NULL;
        } else if (op == B_REWRITE_STEAL) {       /* case B: a write() after the call, X taken again */
            uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
            pthread_mutex_lock(&mu);
            g_ent[X].data[0]++; g_ent[X].ver++; g_ent[X].dirty = 1;
            pthread_mutex_unlock(&mu);
            assert(dcache_steal_dirty(INO, X, &copy, &len, &bg, &sq, &end, &doff, &dlen, &obs, &ho) == 1);
            memset(&job, 0, sizeof(job));
            job.ino = INO; job.ci = X; job.flush_seq = sq;
        } else if (op == B_STREAM) {
            stream();
        } else if (op == B_TAKER) {
            taker();
        } else if (op == B_LAND_MARK) {           /* case H: record, then mark once the flush sleeps in the mark wait */
            job.rc = EFS_OK;
            on_record = record_then_await_mark_waiter;
            (void)record_landing(X, job.flush_seq, 1);
            on_record = NULL;
            spin_until(&flush_returned, 1); /* its window stays open past the call: only the mark can wake the flush */
            (void)dcache_flush_complete(&job, &copy, len);
            st(&mark_landed, 1);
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
        } else if (op == B_OVERTAKE || op == B_OVERTAKE_LATE) { /* k: a write after the call, X taken again (W2), W1 lands overtaken */
            if (op == B_OVERTAKE_LATE) { /* D: once the flush blocks in its wait; W3 lands 20 ms later */
                spin_until(&waiting, 1);
                for (uint64_t t = now_ms(); now_ms() - t < 30;) sched_yield();
            }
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
            if (op == B_OVERTAKE_LATE) {
                for (uint64_t t = now_ms(); now_ms() - t < 20;) sched_yield();
                job.rc = EFS_OK;
                (void)record_landing(X, job.flush_seq, 1);
                (void)dcache_flush_complete(&job, &copy, len);
            }
        } else if (op == B_PUBLISH) {             /* case i: a publication commits X; dirty cleared, no PUT (7671-7679) */
            pthread_mutex_lock(&mu);
            g_ent[X].committed_ver = g_ent[X].ver;
            g_ent[X].dirty = 0;
            pthread_mutex_unlock(&mu);
        } else if (op == B_FAIL_CLOSE_FIRST) {    /* case j: the slot flush, dcache_flush_slot_inner_budgeted, write.c 9388-9470 */
            pthread_mutex_lock(&mu);              /* io + mu held from 9388 to past the re-dirty */
            __atomic_sub_fetch(&inflight[X], 1, __ATOMIC_ACQ_REL);
            failure_note(X);                      /* step 1: counted before the close, with mu held to the re-dirty */
            put_win_close(INO, X);                /* 9398: the window closes first */
            for (uint64_t t = now_ms(); !ld(&waits_done_pub) && now_ms() - t < 50;) sched_yield();
            g_ent[X].dirty = 1;                   /* 9466-9470: then the failed PUT re-dirties */
            pthread_mutex_unlock(&mu);
            free(copy);
            copy = NULL;
        } else if (op == B_STEAL) {
            uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
            uint32_t ci = snatch_ci;               /* X; W0 in w, written again first */
            if (ci != X) {
                pthread_mutex_lock(&mu);
                g_ent[ci].data[0]++; g_ent[ci].ver++; g_ent[ci].dirty = 1;
                pthread_mutex_unlock(&mu);
            }
            assert(dcache_steal_dirty(INO, ci, &copy, &len, &bg, &sq, &end, &doff, &dlen, &obs, &ho) == 1);
            memset(&job, 0, sizeof(job));
            job.ino = INO; job.ci = ci; job.flush_seq = sq;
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
static void expire_in_pass2(void) { if (waits_done) st(&g_deadline, now_ms()); } /* z: the deadline passes during pass 2's upload */
static void publish_now(void) { bg_do(B_PUBLISH); }
/* k: at the first wait W1 is overtaken (no record) and W2 opens; W2 lands while the flush waits (a thread, so a
 * flush that does not wait returns with W2 open). */
static void overtake_then_land(int n) { if (n == 1) { bg_do(B_OVERTAKE); bg_start(B_LAND_LATE); } }
/* n, o: the background flusher takes X just before the flush does, and fails it just before the flush's wait looks. */
static uint64_t snatch_until;
static int snatched;
/* (own mode forces a copy while the background holds X, so it may still hold one here: that one fails first) */
static void snatch_x(void) { if (now_ms() < snatch_until) { if (snatched) bg_do(B_FAIL); bg_do(B_STEAL); snatched = 1; } }
static void fail_snatched(int n) { (void)n; if (snatched) { snatched = 0; bg_do(B_FAIL); } }
static void start_failz(void) { st(&failz, 1); }
#define W0 0 /* w: a chunk written before the call, stored by the flush's first round */
/* w: after the first round, W0 is written again and its PUT fails; then each time the flush goes to take W0, the
 * background flusher takes it first and fails it before the flush's wait looks (as n). */
static void w0_fail_then_snatch(int n)
{
    if (n != 1) return;
    snatch_ci = W0;
    bg_do(B_STEAL);
    bg_do(B_FAIL);
    snatch_until = now_ms() + 1500; snatched = 0; on_steal_x = snatch_x; on_wait = fail_snatched;
}
/* y: as w, on Z, first written after the call began (clean and landed at entry) */
static void z_fail_then_snatch(int n)
{
    if (n != 1) return;
    snatch_ci = Z;
    bg_do(B_STEAL);
    bg_do(B_FAIL);
    snatch_until = now_ms() + 1500; snatched = 0; on_steal_x = snatch_x; on_wait = fail_snatched;
}
static void steal_now(void) { bg_do(B_STEAL); }
/* x: after the first round, X is taken again and its PUT recorded but not yet marked (as h) */
static void resteal_land_hold(int n) { if (n == 1) { bg_do(B_STEAL); bg_start(B_LAND_HOLD); spin_until(&recorded, 1); } }
/* p, q: Z's PUTs fail while the flush waits in its first round */
static void await_zfails(int n) { if (n == 1) for (uint64_t t = now_ms(); ld(&bg_fails) < 5 && now_ms() - t < 1000;) sched_yield(); }
static uint64_t t2_done, t2_started; static int t2_rc, t2_carried;
static int carried(uint32_t ci);
/* t: the second flush, started inside the first's round; what the REPORT would carry is read at its own return. */
static void *second_flush(void *arg)
{
    (void)arg;
    st(&t2_started, 1);
    own_enter();
    t2_rc = efs_dcache_flush_ino(INO);
    int n = 0;
    for (uint32_t ci = 0; ci < NCH; ci++) n += carried(ci);
    t2_carried = n;
    st(&t2_done, 1);
    return NULL;
}
static pthread_t t2;
/* t: at the first flush's first wait, start the second flush (it captures X in the background window), then fail X */
static void second_then_fail(int n)
{
    if (n != 1) return;
    assert(!pthread_create(&t2, NULL, second_flush, NULL));
    spin_until(&t2_started, 1);
    for (uint64_t t = now_ms(); now_ms() - t < 2;) sched_yield(); /* let it capture */
    fail_now();
}
/* A: X fails at the first wait; after round 1 another flusher takes X again; when the flush waits for that window,
 * the image lands recorded and X is rewritten and taken nonstop, the next window opening before the last closes. */
static void a_fail_then_churn(int n) { if (n == 1) fail_now(); if (n == 2) { bg_start(B_CHURN_X); spin_until(&recorded, 1); } }
static void a_resteal(int n) { if (n == 1) bg_do(B_STEAL); }
/* B: after pass 2 stored X, X is written again and taken by another flusher, whose PUT lands 20 ms later. */
static void b_rewrite_after_pass2(void) { if (waits_done && !fired++) { bg_do(B_REWRITE_STEAL); bg_start(B_LAND_LATE); } }
/* C, D: X fails at the first wait and is taken again (W2) after it, so round 1's second pass finds it clean. */
static void cd_resteal(int n) { if (n == 1) bg_do(B_STEAL); }
/* C: in a further round, just before the flush takes X: W2 lands recorded, X is written again, the flush's PUT fails */
static void c_land_rewrite(void)
{
    if (!waits_done || fired++) return;
    bg_do(B_LAND);
    pthread_mutex_lock(&mu); g_ent[X].data[0]++; g_ent[X].ver++; g_ent[X].dirty = 1; pthread_mutex_unlock(&mu);
    own_fail = 1;
}
/* E: after the first wait another flusher takes and stores X; X is written again and failed nonstop by a taker */
static void e_store_then_taker(int n)
{
    if (n != 1) return;
    bg_do(B_STEAL);
    bg_do(B_LAND);
    pthread_mutex_lock(&mu); g_ent[X].data[0]++; g_ent[X].ver++; g_ent[X].dirty = 1; pthread_mutex_unlock(&mu);
    bg_start(B_TAKER);
    spin_until(&churning, 1);
}
/* D: the further round's wait for W2 (the flush's second wait): W2 overtaken while it blocks, W3 lands later */
static void d_wait(int n) { if (n == 1) fail_now(); if (n == 2) { bg_start(B_OVERTAKE_LATE); st(&waiting, 1); } }
/* F (i): after round 1 stored every chunk, each fails at another flusher (put on the list) and is taken again by a
 * later taker whose window stays open past the call (never marked). G (ii): X stored by another flusher whose PUT
 * returned (record and mark) while its window stays open past the call (a pipe still waiting for others). */
static uint8_t *held_copy[NCH];
static uint32_t held_n;
static void hold_take(uint32_t ci, int land)
{
    uint32_t n = 0; uint64_t bg, sq; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
    pthread_mutex_lock(&mu); g_ent[ci].data[0]++; g_ent[ci].ver++; g_ent[ci].dirty = 1; pthread_mutex_unlock(&mu);
    assert(dcache_steal_dirty(INO, ci, &held_copy[ci], &n, &bg, &sq, &end, &doff, &dlen, &obs, &ho) == 1);
    if (land) (void)record_landing(ci, sq, 1);
    held_n |= 1u << ci;
}
static void fg_fail_then_hold(int n)
{
    if (n != 1) return;
    for (uint32_t ci = 0; ci < NCH; ci++) {
        if (fired == 'G' && ci != X) continue;
        pthread_mutex_lock(&mu); g_ent[ci].data[0]++; g_ent[ci].ver++; g_ent[ci].dirty = 1; pthread_mutex_unlock(&mu);
        take_and_fail_after(ci, 0);
        hold_take(ci, fired == 'G');
    }
}
static void h_fail_then_land_marked(int n)
{
    if (n != 1) return;
    pthread_mutex_lock(&mu); g_ent[X].data[0]++; g_ent[X].ver++; g_ent[X].dirty = 1; pthread_mutex_unlock(&mu);
    take_and_fail_after(X, 0);         /* X on the flush's list */
    bg_do(B_STEAL);                    /* a third flusher takes X */
    bg_start(B_LAND_MARK);
    spin_until(&recorded, 1);          /* stored (object_seq), not yet marked */
}
static void j_scoped_fail_then_land_marked(int n)
{
    if (n == 1) bg_do(B_SCOPE_IN);     /* before the third flusher's take: its window carries the record */
    h_fail_then_land_marked(n);
}
static void release_held(void)
{
    for (uint32_t ci = 0; ci < NCH; ci++)
        if (held_n & (1u << ci)) {
            put_win_close(INO, ci);
            dcache_snapshot_done(INO, ci);
            free(held_copy[ci]);
            held_copy[ci] = NULL;
        }
    held_n = 0;
}
/* L, M: uploads the main thread took before the call and holds; they land, or are overtaken, at the flush's first wait. */
static uint64_t held_seq[NCH];
static void land_held(uint32_t ci)
{
    struct chunk_put_job j;
    memset(&j, 0, sizeof(j));
    j.ino = INO; j.ci = ci; j.flush_seq = held_seq[ci]; j.rc = EFS_OK;
    (void)record_landing(ci, held_seq[ci], 1);
    uint32_t n = LEN;
    (void)dcache_flush_complete(&j, &held_copy[ci], n);
    held_n &= ~(1u << ci);
}
static void take_held(uint32_t ci)
{
    uint32_t n = 0; uint64_t bg; uint32_t end, doff, dlen; int ho; struct efs_chunk_entry obs;
    assert(dcache_steal_dirty(INO, ci, &held_copy[ci], &n, &bg, &held_seq[ci], &end, &doff, &dlen, &obs, &ho) == 1);
    held_n |= 1u << ci;
}
static void l_land_all(int n) { (void)n; for (uint32_t ci = 0; ci < NCH; ci++) if (held_n & (1u << ci)) land_held(ci); }
static uint8_t *m_second;
static void m_overtake(int n)
{
    if (n != 1) return;
    pthread_mutex_lock(&mu); g_ent[X].data[0]++; g_ent[X].ver++; g_ent[X].dirty = 1; pthread_mutex_unlock(&mu);
    uint8_t *first = held_copy[X];
    uint64_t first_seq = held_seq[X];
    take_held(X);                                 /* W2, never ends during the call */
    own_takes--;                                  /* the stream's, not the flush's */
    m_second = held_copy[X];
    held_copy[X] = first;
    uint64_t second_seq = held_seq[X];
    held_seq[X] = first_seq;
    land_held(X);                                 /* W1: overtaken, no record */
    held_copy[X] = m_second; held_seq[X] = second_seq; held_n |= 1u << X;
}
static void fail_close_first_at_first_wait(int n) { if (n == 1) { bg_start(B_FAIL_CLOSE_FIRST); for (uint64_t t = now_ms(); put_win_busy(INO) && now_ms() - t < 1000;) sched_yield(); } }

static void reset(void)
{
    for (uint32_t ci = 0; ci < NCH; ci++) {
        if (!g_ent[ci].data) g_ent[ci].data = calloc(1, LEN);
        pthread_mutex_lock(&mu);
        g_ent[ci].ino = INO; g_ent[ci].ci = ci; g_ent[ci].dirty = 1; /* written before the call */
        g_ent[ci].ver = 1; g_ent[ci].obj_ver = 0; g_ent[ci].committed_ver = 0;
        g_ent[ci].object_seq = 0; g_ent[ci].snap_seq = 0; g_ent[ci].table_seq = 0; g_ent[ci].pin_held = 1; g_ent[ci].len = LEN;
        pthread_mutex_unlock(&mu);
        st(&landed[ci], 0); st(&inflight[ci], 0);
    }
    st(&g_seq, 0);
    on_put = NULL; on_wait = NULL; on_steal = NULL; on_first_take = NULL; on_steal_x = NULL; on_capture = NULL; on_waited = NULL; on_landed = NULL; own_fail = 0; taker_hold_us = 20; flush_rounds_ms = 8000; lists = 0; fired = 0; last_wait = -99; first_wait = -99;
    x_takes = 0; st(&bg_fails, 0); st(&failz, 0); snatch_ci = X; st(&t2_done, 0); st(&t2_started, 0); t2_rc = -99; t2_carried = -1;
    st(&recorded, 0); st(&flush_returned, 0); st(&waits_done_pub, 0);
    waits = waits_done = steal_fired = 0;
#ifdef PW_OWN
    own_waits = 0;
#endif
    st(&waiting, 0); st(&churning, 0); st(&stop_churn, 0); st(&g_deadline, 0);
}
/* Returns 1 when the call is honest: an error, or 0 with every chunk carried by the REPORT. */
static int run_case(char k)
{
    for (int attempt = 0; attempt < 20; attempt++) {
        reset();
        if (k == 'f' || k == 'g' || k == 'h' || k == 'j' || k == 'k' || k == 'n' || k == 'o' || k == 's' || k == 'u' || k == 'v' || k == 'x' || k == 'A' || k == 'C' || k == 'D' || k == 'E' || k == 'G') /* X the only chunk not landed */
            for (uint32_t ci = 0; ci < NCH; ci++)
                if (ci != X) {
                    pthread_mutex_lock(&mu); g_ent[ci].dirty = 0; g_ent[ci].obj_ver = 1; pthread_mutex_unlock(&mu);
                    st(&landed[ci], 1);
                }
        if (k == 'p' || k == 'q' || k == 'y') { /* Z: clean and landed at the call's entry; written again only after it began */
            pthread_mutex_lock(&mu); g_ent[Z].dirty = 0; g_ent[Z].obj_ver = 1; pthread_mutex_unlock(&mu);
            st(&landed[Z], 1);
        }
        for (uint32_t ci = 0; ci < NCH; ci++) entry_ver[ci] = 1;
        if (k == 'w' || k == 'y') {
            on_waited = k == 'w' ? w0_fail_then_snatch : z_fail_then_snatch;
            st(&g_deadline, now_ms() + 300);
        } else if (k == 'e' || k == 'm' || k == 'p' || k == 'q') {
            bg_start(k == 'e' ? B_CHURN : B_STREAM);
            spin_until(&churning, 1);
            if (k != 'q') st(&g_deadline, now_ms() + (k == 'e' ? 300 : 3000));
            if (k == 'p' || k == 'q') { on_first_take = start_failz; on_wait = await_zfails; }
        } else if (k == 'u') {
            bg_start(B_TAKER);
            spin_until(&churning, 1);
            st(&g_deadline, now_ms() + 300);
        } else if (k == 'v') {
            on_capture = steal_now; on_wait = fail_at_first_wait; /* X taken while the flush captures */
        } else if (k == 'L') {
            for (uint32_t ci = 0; ci < NCH; ci++) take_held(ci);
            on_wait = l_land_all; st(&g_deadline, now_ms() + 2000);
        } else if (k == 'M') {
            for (uint32_t ci = 0; ci < NCH; ci++)
                if (ci != X) {
                    pthread_mutex_lock(&mu); g_ent[ci].dirty = 0; g_ent[ci].obj_ver = 1; pthread_mutex_unlock(&mu);
                    st(&landed[ci], 1);
                }
            take_held(X); on_wait = m_overtake; st(&g_deadline, now_ms() + 2000);
        } else if (k != 'i' && k != 'n' && k != 'o' && k != 'r' && k != 'F' && k != 'G' && k != 'H' && k != 'I' && k != 'J')
            bg_do(B_STEAL);                               /* X: clean, in the background flusher's window */
        if (k == 'h') { bg_start(B_LAND_HOLD); spin_until(&recorded, 1); } /* X recorded, not yet marked */
        if (k == 'x') { on_wait = fail_at_first_wait; on_waited = resteal_land_hold; }
        if (k == 'A') { on_wait = a_fail_then_churn; on_waited = a_resteal; st(&g_deadline, now_ms() + 300); }
        if (k == 'C') { on_wait = fail_at_first_wait; on_waited = cd_resteal; on_steal_x = c_land_rewrite; }
        if (k == 'D') { on_wait = d_wait; on_waited = cd_resteal; }
        if (k == 'F' || k == 'G') { fired = k; on_waited = fg_fail_then_hold; st(&g_deadline, now_ms() + 2000); }
        if (k == 'H' || k == 'I' || k == 'J') { st(&mark_landed, 0); st(&mark_wait_passes, 0); on_waited = k == 'J' ? j_scoped_fail_then_land_marked : h_fail_then_land_marked; st(&g_deadline, k == 'H' ? now_ms() + 2000 : 0); }
        if (k == 'E') { taker_hold_us = 2000; on_wait = fail_at_first_wait; on_waited = e_store_then_taker; st(&g_deadline, now_ms() + 300); }
        if (k == 'i') on_first_take = publish_now;
        if (k == 'j') on_wait = fail_close_first_at_first_wait;
        if (k == 'k') on_wait = overtake_then_land;
        if (k == 'n' || k == 'o') { snatch_until = now_ms() + 1500; snatched = 0; on_steal_x = snatch_x; on_wait = fail_snatched; }
        if (k == 'n') st(&g_deadline, now_ms() + 300);
        struct efs_wait_scope scope;
        if (k == 'o' || k == 'q' || k == 's' || k == 'I' || k == 'J') efs_wait_scope_enter(&scope, 0);
        if (k == 's' || k == 'I' || k == 'J') { /* the operation stalled 250 ms (> B) before the call, nothing advanced since (progress.c 507-510) */
            struct efs_wait w0;
            efs_wait_begin(&w0);
            for (uint64_t t = now_ms(); now_ms() - t < 250;) sched_yield();
            efs_wait_operation_stalled(&w0);
            efs_wait_end(&w0, NULL);
            if (k == 's') on_wait = fail_at_first_wait;
        }
#ifdef STEP1_FAILCOUNT
        if (k == 'r') put_win_test_nomem = 1; /* the record's first allocation fails */
#endif
        if (k == 't') on_wait = second_then_fail;
        uint64_t t_call = now_ms();
        if (k == 'a') on_wait = fail_at_first_wait;
        if (k == 'b') on_put = put_once_fail;
        if (k == 'c') { on_wait = wait_then_fail; on_steal = resteal; bg_start(B_FAIL_LATE); }
        if (k == 'z') { on_wait = wait_then_fail; on_put = expire_in_pass2; bg_start(B_FAIL_LATE); } /* X fails while the wait blocks; pass 2 stores it as the deadline passes */
        if (k == 'B') { on_wait = wait_then_fail; on_landed = b_rewrite_after_pass2; flush_rounds_ms = 1; bg_start(B_FAIL_LATE); } /* as z, no scope, no deadline, the further rounds' time spent */
        if (k == 'd') on_put = put_once_land;
        if (k == 'f') on_wait = land_at_first_wait;
        if (k == 'g') on_wait = fail_at_first_wait;
        own_enter();
        own_takes = 0;
        int rc = efs_dcache_flush_ino(INO);
        uint64_t takes = own_takes;
#ifdef PW_OWN
        (void)put_win_own_scope(0);
#endif
        uint64_t call_ms = now_ms() - t_call;
        if (k == 'o' || k == 'q' || k == 's' || k == 'I' || k == 'J') efs_wait_scope_leave(&scope);
        if (k == 't') { if (ld(&t2_started)) assert(!pthread_join(t2, NULL)); }
        int carried_n = 0;
        for (uint32_t ci = 0; ci < NCH; ci++) carried_n += carried(ci); /* at the call's return */
        st(&flush_returned, 1);
        if (k == 'F' || k == 'G' || k == 'L' || k == 'M') { release_held(); st(&g_deadline, 0); }
        if (k == 'H' || k == 'I' || k == 'J') { spin_until(&mark_landed, 1); st(&g_deadline, 0); }
        if (k == 'J') bg_do(B_SCOPE_OUT);
        if (k == 'c' || k == 'z' || k == 'B') { st(&waiting, 1); bg_join(); } /* a flush that never waited still lets the thread finish */
        if (k == 'e' || k == 'm' || k == 'p' || k == 'q' || k == 'u' || k == 'A' || k == 'E') { st(&stop_churn, 1); bg_join(); st(&g_deadline, 0); }
        if (k == 'w' || k == 'y' || k == 'z') st(&g_deadline, 0);
        if (k == 'h' || k == 'j' || k == 'k' || k == 'x' || k == 'C' || k == 'D') bg_join();
        on_steal_x = NULL;
        if (snatched) { snatched = 0; bg_do(B_FAIL); } /* clean up: X back to dirty, its window closed */
        if (k == 'n') st(&g_deadline, 0);
        int carried = carried_n;
        int x_dirty, x_window = put_win_busy(INO);
        pthread_mutex_lock(&mu); x_dirty = g_ent[X].dirty; pthread_mutex_unlock(&mu);
        if (k == 'c' && !steal_fired)
            continue;
        if ((k == 'z' || k == 'B') && first_wait != 1)
            continue; /* the failure came before the wait saw X's window */                                     /* the failure came before the wait looked: try again */
        if (x_window) bg_do(B_LAND);                     /* clean up (c): the re-stolen PUT */
        if (!put_win_busy(INO) && put_win_wait(INO, 0) != 0) abort();
        /* e: no false 0 only. Its writer's PUTs are each overtaken by the next snapshot (write.c 6916), so none is
         * recorded while it runs and an error is honest; whether a mounted writer's PUTs are is not modelled. */
        int must0 = (own_mode && k == 'e') || k == 'L' || k == 'M' || k == 'd' || k == 'f' || k == 'h' || k == 'i' || k == 'k' || k == 'm' || k == 'w' || k == 'y' || k == 'z' ||
                    k == 'A' || k == 'B' || k == 'C' || k == 'D' || k == 'E' || k == 'F' || k == 'G' || k == 'H' || k == 'I' || k == 'J';
        int honest = must0 ? rc == EFS_OK && carried == NCH : rc != EFS_OK || carried == NCH;
        if (k == 'L' || k == 'M') {
            printf("case %c own uploads of the call=%llu call_ms=%llu\n", k, (unsigned long long)takes, (unsigned long long)call_ms);
            honest = honest && takes == (k == 'M') && call_ms < 1000;
        }
        if (k == 't') honest = honest && ld(&t2_started) && (t2_rc != EFS_OK || t2_carried == NCH);
        if (k == 'p' || k == 'q') honest = carried == NCH && (rc == EFS_OK || rc == EFS_ERR_BUSY); /* results devel gives: its wait can hold in shape 3 (K171) */
#ifdef STEP1_FAILCOUNT
        if (lists > 2) { /* devel's first round lists twice at most; a further round takes one chunk under one shard mutex */
            printf("case %c rc=%d passes=%d FAIL: a further round ran the listing over all shards\n", k, rc, lists);
            return 0;
        }
#endif
#ifdef STEP1_FAILCOUNT
        if (k == 'r') honest = rc == EFS_ERR_NOMEM && !lists; /* fails closed: no silent return to devel's one round, and round 1 does not run */
#else
        if (k == 'r') { printf("case r rc=%d n/a on devel (no allocation at the pin) PASS\n", rc); return 1; }
#endif
        if (k == 'n' || k == 'o' || k == 'u' || k == 'p' || k == 'q' || k == 's' || k == 'w' || k == 'y')
            printf("case %c rounds: flush takes of X=%d window waits=%d background failures=%llu call_ms=%llu\n", k, x_takes, waits,
                   (unsigned long long)ld(&bg_fails), (unsigned long long)call_ms);
        if (k == 't') printf("case t second flush rc=%d carried_at_its_return=%d/%d\n", t2_rc, t2_carried, NCH);
        if ((k == 'n' && call_ms > 1000) || (k == 'o' && call_ms > 700) || (k == 'u' && call_ms > 1000) || (k == 'E' && call_ms > 1000) || (k == 'A' && call_ms > 200) || ((k == 'F' || k == 'G' || k == 'H' || k == 'I' || k == 'J') && call_ms > 1000) ||
            (k == 'q' && call_ms > 3000)) {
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
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "own")) { own_mode = 1; continue; }
        bad += !run_case(argv[i][0]);
    }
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
        (['-DSTEP1_FAILCOUNT'] if 'void put_win_failed(' in pwt else []) + \
        (['-DPW_SEQ'] if 'void put_win_marked(' in pwt else []) + \
        (['-DPW_MARK_WAITERS'] if 'unsigned put_win_mark_waiters;' in pwt else []) + \
        (['-DPW_OWN'] if 'int put_win_own_scope(int on)' in pwt else [])
    flags = sanitize_env.cflags() + sketch + ['-DEFS_WAIT_B_MS=200', '-DEFS_FLUSH_ROUNDS_MS=flush_rounds_ms', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-g',
                    '-Wno-unused-function', '-I' + str(Path(put_window).parent), '-I' + str(root / 'include'), '-I' + str(root / 'src/client')]
    pw_o = str(Path(d) / 'put_window.o') # its waits through pw_wait_cond (case H)
    subprocess.run(['cc'] + flags + ['-Defs_wait_cond=pw_wait_cond', '-c', put_window, '-o', pw_o], check=True)
    subprocess.run(['cc'] + flags + [pw_o, str(root / 'src/client/progress.c'), str(p), '-o', str(exe)], check=True)
    r = subprocess.run(sanitize_env.wrap() + [str(exe)] + ['own'] * OWN + CASES, capture_output=True, text=True,
                       timeout=sanitize_env.timeout(60))
sys.stdout.write(r.stdout)
tsan = r.stderr.count('WARNING: ThreadSanitizer')
print('program rc=%d tsan_warnings=%d' % (r.returncode, tsan))
assert not tsan and r.returncode in (0, 1), r.stderr[-4000:]
lines = {m.group(1): m.group(2) for m in re.finditer(r'^case (\w) .* (PASS|FAIL)', r.stdout, re.M)}
assert set(lines) == set(CASES), r.stdout
failed = sorted(k for k, v in lines.items() if v != 'PASS')
assert not failed, 'false 0, false error (d f h i k m w y z), a result devel does not give (p q), not NOMEM (r), a further round listing (step 1) or past the bound (n o q u) from the flush of fsync()/close(): cases %s' % failed
print('flush beside other flushers: no false 0 after a failed background PUT, no false error beside a writer that never stops PASS')
