#!/usr/bin/env python3
"""clientflush piece 4: fsync()/close() must not return 0 while a chunk written before the call is
carried by no REPORT, after another flusher's PUT of it failed.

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
Required for each: rc != 0, or the REPORT carries all 4 chunks. On devel a, b and c fail
(rc 0 with X carried by no REPORT); d passes. Not wired (red on devel, NOT_WIRED).
Usage: test_flush_foreign_put_fail.py [case ...]   (default: a b c d)
Sanitizers: EFS_TEST_TSAN=1 / EFS_TEST_SANITIZE=1. Source: WRITER_TEST_SOURCE.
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
CASES = sys.argv[1:] or ['a', 'b', 'c', 'd']
assert all(c in 'abcd' and len(c) == 1 for c in CASES), __doc__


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
#define INO 7
#define LEN 64
void efs_buf_pressure_progress(void) {}
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
int efs_client_rpc_past_deadline(void) { return 0; }
uint64_t efs_net_deadline_ms(void) { return 0; } /* progress.c */
static uint64_t g_puts_done;
static uint64_t ld(uint64_t *p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
static void st(uint64_t *p, uint64_t v) { __atomic_store_n(p, v, __ATOMIC_RELEASE); }
static void spin_until(uint64_t *p, uint64_t v) { while (ld(p) != v) sched_yield(); }
static uint64_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}
''' + block('struct chunk_put_job {') + r'''
/* The cache: one entry per chunk of INO. */
struct dcache_ent { efs_ino_t ino; uint32_t ci; uint8_t *data; int dirty; uint64_t snap_seq; };
static struct dcache_ent g_ent[NCH];
static uint64_t landed[NCH];         /* atomic: the chunk is in the set the REPORT carries */
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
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
static void dcache_snapshot_done(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; }
static int dcache_snapshot_committed_after(efs_ino_t ino, uint32_t ci, uint64_t seq) { (void)ino; (void)ci; (void)seq; return 0; }
static int dcache_retire_gone(efs_ino_t ino, uint32_t ci, int rc) { (void)ino; (void)ci; (void)rc; return 0; }
static void report_idle_ask(efs_ino_t ino) { (void)ino; }
static void dcache_ensure(void) {}
void efs_buf_free(void *p, uint32_t n) { (void)n; free(p); }
/* hooks the cases use (main thread only) */
static void (*on_list)(int call);     /* before dcache_dirty_cis_of lists */
static void (*on_put)(void);          /* before the flush's PUT batch runs */
static void (*on_wait)(void);         /* before put_win_wait looks */
static int lists, last_wait;
static int dcache_dirty_cis_of(efs_ino_t ino, uint32_t **out)
{
    ++lists;
    if (on_list) on_list(lists);
    uint32_t *cis = malloc(NCH * sizeof(*cis)), n = 0;
    assert(cis);
    pthread_mutex_lock(&mu);
    for (uint32_t ci = 0; ci < NCH; ci++)
        if (g_ent[ci].ino == ino && g_ent[ci].dirty)
            cis[n++] = ci;
    pthread_mutex_unlock(&mu);
    *out = cis;
    return (int)n;
}
/* As dcache_steal_dirty_budgeted: a dirty entry is copied, its window opened, then it is clean. */
static int dcache_steal_dirty(efs_ino_t ino, uint32_t ci, uint8_t **copy, uint32_t *len, uint64_t *bg,
                              uint64_t *seq, uint32_t *end, uint32_t *doff, uint32_t *dlen,
                              struct efs_chunk_entry *obs, int *have_obs)
{
    (void)obs;
    *copy = NULL; *bg = 0; *end = LEN; *doff = 0; *dlen = 0; *have_obs = 0;
    pthread_mutex_lock(&mu);
    struct dcache_ent *e = dcache_find(0, ino, ci);
    if (!e || !e->dirty) { pthread_mutex_unlock(&mu); return 0; }
    *copy = malloc(LEN);
    assert(*copy);
    assert(put_win_open(ino, ci) == EFS_OK);
    memcpy(*copy, e->data, LEN);
    *len = LEN;
    *seq = ++e->snap_seq;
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
        st(&landed[jobs[i].ci], 1);
    }
    return EFS_OK;
}
#define put_win_wait(i, m) hook_wait(i, m)
static int hook_wait(efs_ino_t ino, unsigned max_ms);
''' + function('dcache_flush_keep') + block('struct flush_pipe {') + '\n' + \
    function('dcache_flush_complete') + function('flush_pipe_init') + function('flush_pipe_drain') + \
    function('flush_pipe_add') + function('dcache_flush_ino_pass') + \
    function('efs_dcache_flush_ino', static=False) + r'''
#undef put_win_wait
static int hook_wait(efs_ino_t ino, unsigned max_ms)
{
    if (on_wait) on_wait();
    last_wait = put_win_wait(ino, max_ms);
    return last_wait;
}

/* The background flusher (the reclaim thread). Commands, atomic: */
enum { B_IDLE, B_STEAL, B_FAIL, B_LAND, B_FAIL_LATE, B_QUIT };
static uint64_t cmd, done;            /* main sets cmd; the thread sets done = cmd when finished */
static uint64_t waiting;              /* main is about to block in the window wait */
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
        if (op == B_STEAL) {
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
            if (op == B_LAND) st(&landed[X], 1);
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
static void wait_then_fail(void) { st(&waiting, 1); }
static void resteal_before_pass2(int call) { if (call == 2) bg_do(B_STEAL); }

static void reset(void)
{
    for (uint32_t ci = 0; ci < NCH; ci++) {
        if (!g_ent[ci].data) g_ent[ci].data = calloc(1, LEN);
        g_ent[ci].ino = INO; g_ent[ci].ci = ci; g_ent[ci].dirty = 1; /* written before the call */
        st(&landed[ci], 0);
    }
    on_list = NULL; on_put = NULL; on_wait = NULL; lists = 0; fired = 0; last_wait = -99;
    st(&waiting, 0);
}
/* Returns 1 when the call is honest: an error, or 0 with every chunk carried by the REPORT. */
static int run_case(char k)
{
    for (int attempt = 0; attempt < 20; attempt++) {
        reset();
        bg_do(B_STEAL);                                   /* X: clean, in the background flusher's window */
        if (k == 'a') on_wait = fail_now;
        if (k == 'b') on_put = put_once_fail;
        if (k == 'c') { on_wait = wait_then_fail; on_list = resteal_before_pass2; bg_start(B_FAIL_LATE); }
        if (k == 'd') on_put = put_once_land;
        int rc = efs_dcache_flush_ino(INO);
        if (k == 'c') bg_join();
        int carried = 0;
        for (uint32_t ci = 0; ci < NCH; ci++) carried += (int)ld(&landed[ci]);
        int x_dirty, x_window = put_win_busy(INO);
        pthread_mutex_lock(&mu); x_dirty = g_ent[X].dirty; pthread_mutex_unlock(&mu);
        if (k == 'c' && (last_wait != 1 || lists != 2))
            continue;                                     /* the failure came before the wait looked: try again */
        if (x_window) bg_do(B_LAND);                     /* clean up (c): the re-stolen PUT */
        if (!put_win_busy(INO) && put_win_wait(INO, 0) != 0) abort();
        int honest = rc != EFS_OK || carried == NCH;
        printf("case %c rc=%d report_carries=%d/%d x_carried=%d x_dirty_after=%d x_in_window_after=%d wait=%d passes=%d attempt=%d %s\n",
               k, rc, carried, NCH, carried == NCH, x_dirty, x_window, last_wait, lists, attempt,
               honest ? "PASS" : "FAIL: the call returns 0 and the REPORT does not carry chunk X, written before it");
        return honest;
    }
    printf("case %c: the window wait never saw the background PUT open (20 attempts)\n", k);
    return 0;
}
int main(int argc, char **argv)
{
    pthread_t t;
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
    subprocess.run(['cc'] + sanitize_env.cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-g',
                    '-Wno-unused-function', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(root / 'src/client/put_window.c'), str(root / 'src/client/progress.c'), str(p), '-o', str(exe)],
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
assert not failed, 'fsync()/close() returns 0 while the REPORT does not carry a chunk written before it: cases %s' % failed
print('flush beside a failed background PUT: every case either fails the call or reports every chunk written before it PASS')
