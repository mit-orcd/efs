#!/usr/bin/env python3
"""K129: the idle publication pass (append_publish_idle) on the real source.

Rows come from stubs of efs_open_append_idle_take/begin (the idle bound itself is
tested in test_open_interface.c). The pass must publish a due row once, take the
stripe with trylock BEFORE the row is claimed (a held stripe leaves the row
unclaimed and untouched), claim and publish a row at most once per pass, skip the
flush when nothing is unpublished, report a failed flush, re-arm a row with bytes
left, run until the one-second deadline (no row cap) and keep the caller's
deadline; and the lease retry worker must call it each pass.
"""
from pathlib import Path
import re, subprocess, tempfile
import csrc
s = csrc.module('efs_fuse')
def fn(name):
    m = re.search(r'^(?:static )?(?:int|void|uint64_t) ' + name + r'\([^;]+?\)\n\{', s, re.M)
    return s[m.start():s.index('\n}', m.end()) + 2]
worker = s[s.index('static void *efs_open_retry_worker'):]
assert 'append_publish_idle();' in worker.split('\n}')[0], 'the retry worker must run the idle publication'
assert 'efs_open_retry_pass(' in worker.split('\n}')[0] and 'append_abandon_pass();' in fn('efs_open_retry_pass'), \
    'the retry pass, which the worker runs, must restart an owed abandon whose sender failed to start'
code = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define EFS_OK 0
#define EFS_ERR_BUSY -1
#define EFS_ERR_IO -2
typedef uint64_t efs_ino_t;
/* The append lock and the wait scope, which progress.c owns: the lock is taken
 * and let go inside the pass's own scope, so queued writers follow it. */
struct efs_qlock { int held; };
struct efs_wait_scope { uint64_t end; };
struct efs_watch { int x; };
static struct efs_watch *claimed; /* the watch that names the publication */
static struct efs_qlock stripe;
static unsigned scopes;
static struct efs_qlock *append_mu(efs_ino_t ino) { (void)ino; return &stripe; }
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ((void)(w),efs_qlock_trylock(append_mu(i),i,op))
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static int efs_qlock_trylock(struct efs_qlock *l, uint64_t ino, const char *op) {
    assert(scopes == 1 && ino && !strcmp(op, "idle"));
    if (l->held) return EFS_ERR_BUSY;
    l->held = 1; return EFS_OK;
}
static void efs_buf_pressure_unlock(struct efs_qlock *l) { assert(l->held && scopes == 1); l->held = 0; }
static __attribute__((unused)) void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t end) { assert(end == 6000 && !scopes); s->end = end; scopes++; }
static void efs_wait_scope_leave(struct efs_wait_scope *s) { assert(s->end == 6000 && scopes == 1 && stripe.held != 1); scopes--; }
static uint64_t now = 5000, deadline = 77;
static uint64_t stats_now_ms(void) { return now; }
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
static void efs_client_rpc_set_deadline_ms(uint64_t ms) { deadline = ms; }
static int efs_client_rpc_past_deadline(void) { return deadline && now >= deadline; }
static unsigned due, takes, begins, flushes, dones, unpublished, flush_rc, done_left, done_rc, begin_ok = 1, tick_ms;
static uint64_t last_pass;
static efs_ino_t last_flushed, last_done;
static int efs_open_append_idle_take(uint64_t t, uint64_t pass, efs_ino_t *ino) {
    assert(t == 5000);
    if (pass != last_pass) { last_pass = pass; takes = 0; }
    if (!due) return 0;
    due--; takes++; *ino = 40 + takes; now += tick_ms; return 1;
}
static int efs_open_append_idle_begin(efs_ino_t ino, uint64_t t, struct efs_watch *pub) {
    assert(t == 5000 && stripe.held == 1); /* the stripe is held first */
    assert(scopes == 1 && pub && !pub->x); claimed = pub;
    (void)ino; begins++; return (int)begin_ok;
}
static void efs_open_append_idle_done(efs_ino_t ino, int rc, int left, uint64_t ms, struct efs_watch *pub) {
    assert(scopes == 1 && pub == claimed); /* ended inside its wait scope */
    dones++; last_done = ino; done_rc = (unsigned)rc; done_left = (unsigned)left; (void)ms;
}
static unsigned wb_queued;
static int efs_wb_pending(efs_ino_t ino) { (void)ino; return wb_queued; }
static int efs_ino_has_unpublished(efs_ino_t ino) { (void)ino; return unpublished; }
static int pressure_flush_locked(efs_ino_t ino) {
    assert(stripe.held == 1); /* : the pass holds the stripe */
    flushes++; last_flushed = ino; return (int)flush_rc;
}
'''
code += fn('append_publish_idle') + r'''
static void reset(void) { assert(!scopes && !stripe.held); due = takes = begins = flushes = dones = unpublished = flush_rc = done_left = done_rc = tick_ms = wb_queued = 0; begin_ok = 1; now = 5000; deadline = 77; }
int main(void) {
    reset(); append_publish_idle();
    assert(!takes && !flushes && !dones && deadline == 77);            /* nothing due */
    reset(); due = 1; unpublished = 1; append_publish_idle();
    assert(begins == 1 && flushes == 1 && last_flushed == 41 && dones == 1 && last_done == 41 && !done_rc && deadline == 77);
    reset(); due = 1; unpublished = 0; append_publish_idle();
    assert(begins == 1 && !flushes && dones == 1 && !done_rc && !done_left); /* nothing unpublished: no flush */
    reset(); due = 1; unpublished = 1; stripe.held = 2; append_publish_idle(); stripe.held = 0; /* 2: a writer's */
    assert(!begins && !flushes && !dones);                             /* a write holds the stripe: row not claimed */
    reset(); due = 1; unpublished = 1; begin_ok = 0; append_publish_idle();
    assert(begins == 1 && !flushes && !dones);                         /* a write landed since the take */
    reset(); due = 1; unpublished = 1; flush_rc = (unsigned)EFS_ERR_IO; append_publish_idle();
    assert(flushes == 1 && dones == 1 && (int)done_rc == EFS_ERR_IO);
    reset(); due = 1; unpublished = 1; append_publish_idle();
    assert(done_left == 0);                                            /* pinned PUT windows alone do not re-arm */
    reset(); due = 1; unpublished = 1; wb_queued = 1; append_publish_idle();
    assert(done_left == 1);                                            /* queued write-back jobs: re-arm */
    reset(); due = 3; unpublished = 1; deadline = 5000; append_publish_idle();
    assert(flushes == 3 && deadline == 5000);                          /* caller's deadline restored */
    reset(); due = 100; tick_ms = 10; unpublished = 1; append_publish_idle();
    assert(flushes == 100 && takes == 100);                            /* no row cap below the deadline: 100 rows in 1 s */
    reset(); due = 200; tick_ms = 11; unpublished = 1; append_publish_idle();
    assert(flushes == 91 && due == 109);                               /* the one-second deadline ends the pass */
    assert(!scopes && !stripe.held);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-idle-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=5)
print('append idle publication: due row published once, nothing-unpublished and busy-stripe rows left, failure reported, stripe tried before the claim, deadline-bounded pass, worker wired PASS')
