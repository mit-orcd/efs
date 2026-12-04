#!/usr/bin/env python3
"""DATA_COMMIT barrier over several roots: every active root is asked for its
barrier before the first wait, so N roots cost the slowest sync, not the sum.

Slices server_put_sync_commit and its put_sync_commit_* helpers from
src/server/store.c and runs them against stub roots whose syncer threads stand
in for put_sync_thread. Root 0's stub syncer makes its barrier durable only
after every other active root has been asked (want_now seen). If the call
waits on root 0 before asking the others, that wait cannot end: the harness
detects it with a test-side bound and fails, printing how many roots were
asked. It also checks the contract that must not change: each root's wait
covers every fragment acknowledged before the call, the EFS_ERR_IO rule
(failed barrier, error, stop, recovery_uncertain) and the roots count, and
that inactive roots are neither asked nor counted.

EFS_PUT_SYNC_COMMIT_SOURCE replaces store.c (mutants, the devel negative control).
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap, timeout

root = Path(__file__).resolve().parents[1]
text = Path(os.environ.get('EFS_PUT_SYNC_COMMIT_SOURCE', root / 'src/server/store.c')).read_text()

def functions(pattern):
    out = ''
    for m in re.finditer(pattern, text, re.M):
        out += text[m.start():text.index('\n}\n', m.end()) + 3] + '\n'
    return out

helpers = functions(r'^static [^\n;]*\bput_sync_commit_\w+\([^;{]*?\)\n\{')
commit = functions(r'^int server_put_sync_commit\(struct efsd_server \*s, uint32_t \*roots\)\n\{')
assert 'put_sync_commit_root' in helpers and commit.count('server_put_sync_commit') == 1, 'slice not found'

code = r'''
#include "efs/common.h"
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define LOAD(x) __atomic_load_n(&(x), __ATOMIC_ACQUIRE)
#define STORE(x, v) __atomic_store_n(&(x), (v), __ATOMIC_RELEASE)
struct efsd_server { int unused; };
struct put_sync_root { /* the fields the sliced functions use */
    pthread_mutex_t mu;
    pthread_cond_t cv;
    uint64_t seq, durable_seq, cur_frags, inflight_frags;
    int want_now, stop, error, recovery_uncertain;
};
static struct put_sync_root put_sync_roots[EFS_MAX_STORAGE_PATHS];
static int put_sync_state[EFS_MAX_STORAGE_PATHS];
static pthread_mutex_t put_sync_mu = PTHREAD_MUTEX_INITIALIZER;
''' + helpers + commit + r'''
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_cv = PTHREAD_COND_INITIALIZER;
static int asked[EFS_MAX_STORAGE_PATHS], fail[EFS_MAX_STORAGE_PATHS]; /* under g_mu / set before start */
static int active[EFS_MAX_STORAGE_PATHS], quit, done, seen_by_first, call_rc;
static uint32_t call_roots;
static int quiet; /* print the count in the first round only */
#ifndef BOUND_MS
#define BOUND_MS 2000
#endif

static int all_asked(void) {
    int n = 0;
    for (int j = 0; j < EFS_MAX_STORAGE_PATHS; j++) n += active[j] && asked[j];
    return n;
}
static int active_n(void) {
    int n = 0;
    for (int j = 0; j < EFS_MAX_STORAGE_PATHS; j++) n += active[j];
    return n;
}
static void deadline(struct timespec *t) {
    clock_gettime(CLOCK_REALTIME, t);
    t->tv_sec += BOUND_MS / 1000;
    t->tv_nsec += (long)(BOUND_MS % 1000) * 1000000L;
    if (t->tv_nsec >= 1000000000L) { t->tv_sec++; t->tv_nsec -= 1000000000L; }
}

/* Stands in for put_sync_thread: one barrier per want_now. */
static void *syncer(void *arg) {
    int i = (int)(intptr_t)arg;
    struct put_sync_root *r = &put_sync_roots[i];
    pthread_mutex_lock(&r->mu);
    for (;;) {
        while (!r->want_now && !LOAD(quit)) pthread_cond_wait(&r->cv, &r->mu);
        if (LOAD(quit)) break;
        pthread_mutex_lock(&g_mu);
        asked[i] = 1;
        pthread_cond_broadcast(&g_cv);
        if (i == 0) { /* durable only once every active root was asked */
            pthread_mutex_unlock(&r->mu);
            struct timespec t; deadline(&t);
            while (all_asked() < active_n() && !LOAD(quit))
                if (pthread_cond_timedwait(&g_cv, &g_mu, &t)) break;
            STORE(seen_by_first, all_asked());
            int ok = all_asked() == active_n();
            pthread_mutex_unlock(&g_mu);
            pthread_mutex_lock(&r->mu);
            if (!ok) { /* never durable: wait for the harness to give up */
                while (!LOAD(quit)) pthread_cond_wait(&r->cv, &r->mu);
                break;
            }
        } else
            pthread_mutex_unlock(&g_mu);
        if (fail[i]) r->error = 1; /* the barrier failed: nothing named durable */
        else if (r->stop) ; /* a stopped root stays short of want: the call must say EIO */
        else { r->durable_seq = r->seq; r->cur_frags = r->inflight_frags = 0; }
        r->seq++;
        r->want_now = 0;
        pthread_cond_broadcast(&r->cv);
    }
    pthread_mutex_unlock(&r->mu);
    return NULL;
}

static void *caller(void *arg) {
    (void)arg;
    uint32_t n = 99;
    int rc = server_put_sync_commit(NULL, &n);
    pthread_mutex_lock(&g_mu);
    call_rc = rc; call_roots = n; done = 1;
    pthread_cond_broadcast(&g_cv);
    pthread_mutex_unlock(&g_mu);
    return NULL;
}

/* Roots 0..n-1 active with fragments acknowledged before the call (in the
 * open epoch 5 and in flight in epoch 4); slot n not attached, slot n+1 not
 * async: neither may be asked or counted. */
static void run(int n, int failing, int uncertain, int stopped, int expect_rc) {
    pthread_t th[EFS_MAX_STORAGE_PATHS], c;
    memset(asked, 0, sizeof(asked)); memset(fail, 0, sizeof(fail)); memset(active, 0, sizeof(active));
    STORE(quit, 0); done = 0; STORE(seen_by_first, 0);
    for (int i = 0; i < n + 2; i++) {
        struct put_sync_root *r = &put_sync_roots[i];
        pthread_mutex_init(&r->mu, NULL); pthread_cond_init(&r->cv, NULL);
        r->seq = 5; r->durable_seq = 3; r->cur_frags = 2; r->inflight_frags = 1;
        r->want_now = r->stop = r->error = r->recovery_uncertain = 0;
        put_sync_state[i] = i < n ? 1 : i == n ? 0 : -1;
        active[i] = i < n;
    }
    if (failing >= 0) fail[failing] = 1;
    if (uncertain >= 0) put_sync_roots[uncertain].recovery_uncertain = 1;
    if (stopped >= 0) put_sync_roots[stopped].stop = 1;
    for (int i = 0; i < n; i++) pthread_create(&th[i], NULL, syncer, (void *)(intptr_t)i);
    pthread_create(&c, NULL, caller, NULL);
    struct timespec t; deadline(&t); t.tv_sec += 1; /* past root 0's own bound */
    pthread_mutex_lock(&g_mu);
    while (!done) if (pthread_cond_timedwait(&g_cv, &g_mu, &t)) break;
    int ended = done;
    pthread_mutex_unlock(&g_mu);
    if (!ended) {
        printf("FAIL roots=%d: roots asked before root 0 became durable: %d of %d; "
               "the call waits on one root before asking the next\n", n, LOAD(seen_by_first), n);
        fflush(stdout);
        _exit(1);
    }
    pthread_join(c, NULL);
    STORE(quit, 1);
    for (int i = 0; i < n; i++) {
        pthread_mutex_lock(&put_sync_roots[i].mu);
        pthread_cond_broadcast(&put_sync_roots[i].cv);
        pthread_mutex_unlock(&put_sync_roots[i].mu);
        pthread_mutex_lock(&g_mu); pthread_cond_broadcast(&g_cv); pthread_mutex_unlock(&g_mu);
        pthread_join(th[i], NULL);
    }
    int bad = 0;
    if (call_rc != expect_rc || call_roots != (uint32_t)n) {
        printf("FAIL roots=%d: rc=%d roots=%u, want rc=%d roots=%d\n", n, call_rc, call_roots, expect_rc, n);
        bad = 1;
    }
    for (int i = 0; i < n && failing < 0 && stopped < 0; i++)
        if (put_sync_roots[i].durable_seq < 5) { /* epoch 5 holds what was acknowledged */
            printf("FAIL roots=%d: root %d returned with durable_seq %llu < 5\n", n, i,
                   (unsigned long long)put_sync_roots[i].durable_seq);
            bad = 1;
        }
    for (int i = n; i < n + 2; i++)
        if (put_sync_roots[i].want_now) { printf("FAIL roots=%d: slot %d not active but asked\n", n, i); bad = 1; }
    if (bad) { fflush(stdout); _exit(1); }
    if (failing < 0 && uncertain < 0 && stopped < 0 && !quiet)
        printf("roots=%d: asked before root 0 became durable: %d of %d\n", n, LOAD(seen_by_first), n);
}

int main(int argc, char **argv) {
    int rounds = argc > 1 ? atoi(argv[1]) : 1;
    for (int k = 0; k < rounds; k++) {
        run(2, -1, -1, -1, EFS_OK);
        run(3, -1, -1, -1, EFS_OK);
        run(3, 1, -1, -1, EFS_ERR_IO);  /* failed barrier on root 1 */
        run(3, -1, 2, -1, EFS_ERR_IO);  /* root 2 recovery uncertain */
        run(3, -1, -1, 0, EFS_ERR_IO);  /* root 0 stopped */
        quiet = 1;
    }
    /* Nothing to sync: no root is asked and the call returns at once. */
    for (int i = 0; i < 3; i++) {
        put_sync_roots[i].cur_frags = put_sync_roots[i].inflight_frags = 0;
        put_sync_roots[i].durable_seq = 4; put_sync_roots[i].want_now = 0;
        put_sync_roots[i].error = put_sync_roots[i].stop = put_sync_roots[i].recovery_uncertain = 0;
        put_sync_state[i] = 1;
    }
    uint32_t n = 0;
    if (server_put_sync_commit(NULL, &n) != EFS_OK || n != 3 || put_sync_roots[0].want_now) {
        printf("FAIL idle roots: rc or count or want_now\n");
        return 1;
    }
    printf("put_sync_commit_roots ok\n");
    return 0;
}
'''

cc = shlex.split(os.environ.get('CC', 'cc'))
with tempfile.TemporaryDirectory() as d:
    src, exe = Path(d) / 'h.c', Path(d) / 'h'
    src.write_text(code)
    bound = timeout(2) * 1000
    subprocess.run(cc + ['-std=gnu11', '-O2', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread',
                         '-DBOUND_MS=%d' % bound, '-I' + str(root / 'include')] + cflags() +
                   [str(src), '-o', str(exe)], check=True)
    rounds = os.environ.get('EFS_PUT_SYNC_COMMIT_ROUNDS', '20')
    out = subprocess.run(wrap() + [str(exe), rounds], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         universal_newlines=True, timeout=timeout(30))
    print(out.stdout, end='')
    assert out.returncode == 0, 'harness failed rc=%d' % out.returncode
