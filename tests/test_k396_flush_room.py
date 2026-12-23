#!/usr/bin/env python3
"""K396 unit (D64 clock), append.c's flush room wait.

The real append_flush_room_run (append.c) over the real bufpool.c and
progress.c, with a stepped clock. Cases, each must hold:
  room       the scratch buffer comes 20 s in, the upload answered 15 s later is waited for
  control    woken with no room, no answer: ends 30 s after the flush began
  refused    room freed every 5 s for ever, every upload refused: ends within two bounds
  once       two grants with no publish between: only the first counts (ends 30 s after it)
  admission  a write()'s admission waiter granted and allocating gets no stamp: ends 30 s after its wait began
  published  the same with a publish between, from a PUT pool thread: the second counts too
Exit 0: all hold. 1: one fails. 2: harness error. No mount, no daemon.
Stubbed: the publish pass itself (alloc, then one upload wait as put_window.c's
ends: EFS_ERR_BUSY), the clock, the sleep, trims and the session."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
import csrc
import sanitize_env

root = Path(__file__).resolve().parents[1]
s = csrc.module('efs_fuse')
m = re.search(r'^static int append_flush_room_run\([^;]+?\)\n\{', s, re.M)
assert m, 'append_flush_room_run'
run_fn = s[m.start():s.index('\n}', m.end()) + 2]

code = r'''
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include "src/client/progress.c"
#include "src/client/bufpool.c"

static uint64_t fake_ms;
uint64_t efs_wait_now_ms(void) { return fake_ms; }
static uint64_t stats_now_ms(void) { return fake_ms; }
uint64_t efs_net_deadline_ms(void) { return 0; }
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
int efs_client_rpc_past_deadline(void) { return 0; }
int efs_client_session_fenced(void) { return 0; }
void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }
int efs_rdma_zc_region_add(void *p, size_t n) { (void)p; (void)n; return 0; }
void efs_rdcache_trim(void) {}
void efs_dcache_trim_metadata(void) {}
uint64_t efs_dcache_puts_done(void) { return 0; }
int efs_dcache_trace_on(void) { return 0; }

struct ev { uint64_t at; void (*fn)(void); };
static struct ev script[128];
static int refused_mode, passes;
static int twice_mode, publish_between;
static int nev, next_ev;
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until)
{
    (void)cv;
    if (next_ev < nev && (!until || script[next_ev].at <= until)) {
        struct ev e = script[next_ev++];
        if (e.at > fake_ms) fake_ms = e.at;
        pthread_mutex_unlock(mu);
        e.fn();
        pthread_mutex_lock(mu);
        return ETIMEDOUT;
    }
    if (until > fake_ms) fake_ms = until;
    return ETIMEDOUT;
}

/* Another thread frees the drain scratch: its own waiter pointer is not ours. */
static void free_scratch(void)
{
    struct efs_buf_pressure_waiter *mine = t_pressure_waiter;
    pthread_mutex_lock(&g_bp_mu);
    t_pressure_waiter = NULL;
    g_live = 0;
    pressure_changed_locked(0);
    t_pressure_waiter = mine;
    pthread_mutex_unlock(&g_bp_mu);
}
/* Woken, and the pool still full. */
static void wake_no_room(void) { efs_buf_pressure_progress(); }

static int answered;
/* The head's turn: room there, no shortfall change, so nothing but a stamp of the grant could renew. */
static void head_turn(void)
{
    pthread_mutex_lock(&g_bp_mu);
    g_live = 0;
    t_pressure_waiter->changed = 1;
    pthread_mutex_unlock(&g_bp_mu);
}
static void put_answer(void) { answered = 1; efs_wait_event(); }

/* The first PUT ack as on a mount: a pool thread, joined to the call's record, no waiter of its own. */
static void *pool_ack(void *rec)
{
    struct efs_wait_scope joined;
    efs_wait_scope_join(&joined, rec, 0);
    efs_buf_pressure_renew();
    efs_wait_scope_leave(&joined);
    return NULL;
}

static uint64_t got_buffer_ms;
static struct efs_cv put_cv;
static pthread_mutex_t put_mu = PTHREAD_MUTEX_INITIALIZER;

static int efs_append_flush_report_run(void *fi, efs_ino_t ino, uint64_t inherited, uint64_t started)
{
    (void)fi; (void)ino; (void)inherited; (void)started;
    int rc;
    void *body = efs_buf_alloc_result(EFS_CHUNK_SIZE, &rc);
    if (!body)
        return rc; /* EFS_ERR_DRAIN_BUDGET */
    if (refused_mode) { /* the upload is refused, nothing is published; others take the room back */
        fake_ms += 4000;
        efs_buf_free(body, EFS_CHUNK_SIZE);
        g_live = g_hard;
        return ++passes < 100 ? EFS_ERR_DRAIN_BUDGET : EFS_ERR_IO; /* IO: it never ended */
    }
    got_buffer_ms = fake_ms;
    if (twice_mode && !passes++) { /* refused, others take the room back; a second grant follows */
        fake_ms += 1000;
        efs_buf_free(body, EFS_CHUNK_SIZE);
        g_live = g_hard;
        if (publish_between) {
            pthread_t t;
            pthread_create(&t, NULL, pool_ack, efs_wait_record());
            pthread_join(t, NULL);
        }
        return EFS_ERR_DRAIN_BUDGET;
    }
    if (!twice_mode) script[nev++] = (struct ev){ fake_ms + 15000, put_answer };
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&put_mu);
    rc = EFS_OK;
    while (!answered && rc == EFS_OK)
        rc = efs_wait_cond(&w, &put_cv, &put_mu, NULL, 0);
    pthread_mutex_unlock(&put_mu);
    efs_buf_free(body, EFS_CHUNK_SIZE);
    return rc;
}
''' + run_fn + r'''

int main(int argc, char **argv)
{
    int control = argc == 2 && !strcmp(argv[1], "control");
    refused_mode = argc == 2 && !strcmp(argv[1], "refused");
    struct efs_wait_scope scope;
    publish_between = argc == 2 && !strcmp(argv[1], "published");
    twice_mode = publish_between || (argc == 2 && !strcmp(argv[1], "once"));
    efs_wait_scope_enter(&scope, 0);
    fake_ms = 1000; /* 0 would read as 'no stall' */
    efs_cv_init(&put_cv);
    pthread_once(&g_bp_once, buf_init);
    g_live = g_hard;
    if (argc == 2 && !strcmp(argv[1], "admission")) {
        struct efs_buf_pressure_waiter w = { 0 };
        efs_buf_pressure_begin(&w);
        efs_buf_pressure_need(EFS_CHUNK_SIZE, 0);
        efs_buf_pressure_alloc_scope(1);
        script[nev++] = (struct ev){ 21000, head_turn };
        efs_buf_pressure_reset();
        if (efs_buf_pressure_wait(0) != EFS_OK)
            return 2;
        int rc = efs_append_flush_report_run(NULL, 42, 0, 0); /* allocate, then wait for the upload */
        efs_buf_pressure_end(&w);
        efs_wait_scope_leave(&scope);
        printf("K396 admission: buffer at %llu ms, ended %llu ms rc=%d\n", (unsigned long long)got_buffer_ms,
               (unsigned long long)fake_ms, rc);
        if (got_buffer_ms != 21000)
            return 2;
        return rc == EFS_ERR_BUSY && fake_ms == 31000 ? 0 : 1;
    }
    if (control)
        for (int i = 0; i < 12; i++) script[nev++] = (struct ev){ 6000 + 5000 * i, wake_no_room };
    else if (refused_mode)
        for (int i = 0; i < 100; i++) script[nev++] = (struct ev){ 6000 + 5000 * i, free_scratch };
    else if (twice_mode) {
        script[nev++] = (struct ev){ 11000, free_scratch };
        script[nev++] = (struct ev){ 21000, free_scratch };
    } else
        script[nev++] = (struct ev){ 21000, free_scratch };
    struct efs_buf_pressure_waiter waiter = { 0 };
    int rc = append_flush_room_run("fsync", 42, 0, &waiter);
    efs_buf_pressure_end(&waiter);
    efs_wait_scope_leave(&scope);
    if (!twice_mode)
        printf("K396 %s: flush began 1000 ms, buffer at %llu ms, ended %llu ms rc=%d\n",
           control ? "control" : refused_mode ? "refused" : "room", (unsigned long long)got_buffer_ms,
           (unsigned long long)fake_ms, rc);
    if (twice_mode) {
        printf("K396 %s: second buffer at %llu ms, ended %llu ms rc=%d\n", argv[1],
               (unsigned long long)got_buffer_ms, (unsigned long long)fake_ms, rc);
        if (got_buffer_ms != 21000)
            return 2;
        return rc == EFS_ERR_BUSY && fake_ms == (publish_between ? 51000 : 41000) ? 0 : 1;
    }
    if (refused_mode) {
        printf("K396 refused: %d passes got room\n", passes);
        return rc != EFS_OK && rc != EFS_ERR_IO && passes && fake_ms <= 61000 ? 0 : 1;
    }
    if (control)
        return rc == EFS_ERR_AGAIN && fake_ms == 31000 && !got_buffer_ms ? 0 : 1;
    if (got_buffer_ms != 21000)
        return 2;
    return rc == EFS_OK && fake_ms == 36000 ? 0 : 1;
}
'''

work = Path(tempfile.mkdtemp(prefix='k396-room-'))
(work / 'room.c').write_text(code)
exe = work / 'room'
build = subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-DEFS_WAIT_HOOKS',
                        '-DEFS_WAIT_B_MS=30000u', '-I.', '-Iinclude', '-Isrc/client', '-pthread', *sanitize_env.cflags(),
                        '-o', str(exe), str(work / 'room.c')], cwd=root, capture_output=True, text=True)
if build.returncode:
    print(build.stdout, build.stderr)
    sys.exit(2)
rc = 0
for case in ('room', 'control', 'refused', 'once', 'published', 'admission'):
    run = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=sanitize_env.timeout(60))
    sys.stdout.write(run.stdout)
    if run.returncode not in (0, 1):
        print('K396 %s: harness error rc=%d %s' % (case, run.returncode, run.stderr))
        sys.exit(2)
    print('K396 %s: %s' % (case, 'FAIL' if run.returncode else 'ok'))
    rc = max(rc, run.returncode)
sys.exit(rc)
