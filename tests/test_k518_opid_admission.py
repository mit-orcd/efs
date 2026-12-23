#!/usr/bin/env python3
"""K518: a caller without an RPC deadline waits for an operation number as its request does, not for a private 1 s.

Real: opid_begin and the operation-number state (inode_rpc.c, sliced by anchor), and progress.c (wait scopes, the request
end), compiled into one unit. Stepped clock: clock_gettime and pthread_cond_timedwait are mapped to a fake clock that
only the test moves; a waiter re-reads it at each 1 ms real wake-up. Stubbed: the RPC deadline (a thread-local here).
The caller runs in the request shape LL_REQUEST makes: a request end (30 s) and a follow-only scope; every FUSE call does.
Cases (fake time):
  A. Sixteen numbers in use. The oldest ends at 7 s; the seventeenth caller, with no RPC deadline, gets a number then.
  B. Sixteen in use, nothing ends: BUSY at the request's 30 s without progress, not at 1 s.
  C. A killed caller (interrupted at 300 ms) ends within 10 ms of the kill.
Red on 545f57fe9: A and B return BUSY at 1 s, C returns at 1 s.
Usage: test_k518_opid_admission.py
"""
import os, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = (root / 'src/client/inode_rpc.c').read_text().splitlines()
start = next(i for i, l in enumerate(src) if l.startswith('static pthread_mutex_t opid_mu'))
end = next(i for i, l in enumerate(src) if l.startswith('static void collect_idle_edge(void);'))
OPID = '\n'.join(src[start:end]) + '\n'

HEAD = r'''
#include "client_internal.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__ /* the stepped clock sets the deadlines; this one only orders the waits */
#define pthread_condattr_setclock(a, c) 0
#endif

/* The stepped clock: the test moves fake_ms; a wait wakes for real every 1 ms and re-reads it. */
static uint64_t fake_ms;
static int fake_clock_gettime(clockid_t id, struct timespec *ts)
{
    (void)id;
    ts->tv_sec = (time_t)(__atomic_load_n(&fake_ms, __ATOMIC_ACQUIRE) / 1000);
    ts->tv_nsec = (long)(__atomic_load_n(&fake_ms, __ATOMIC_ACQUIRE) % 1000) * 1000000L;
    return 0;
}
static int fake_cond_timedwait(pthread_cond_t *cv, pthread_mutex_t *mu, const struct timespec *abs)
{
    (void)abs;
    struct timespec real;
    clock_gettime(CLOCK_REALTIME, &real);
    real.tv_nsec += 1000000L;
    if (real.tv_nsec >= 1000000000L) { real.tv_sec++; real.tv_nsec -= 1000000000L; }
    return pthread_cond_timedwait(cv, mu, &real);
}
#define clock_gettime fake_clock_gettime
#define pthread_cond_timedwait fake_cond_timedwait
#include "PROGRESS_C"

struct efs_client g_client;
static __thread uint64_t dl; /* the RPC deadline the caller set */
uint64_t efs_net_deadline_ms(void) { return dl; }
uint64_t efs_client_rpc_deadline_ms(void) { return dl; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { dl = d; }
int efs_client_rpc_past_deadline(void) { return dl && efs_wait_now_ms() >= dl; }
'''

TAIL = r'''
static uint64_t filled_seq; /* the oldest number in use */
static void fill_window(void)
{
    for (unsigned i = 0; i < EFS_OPID_REPLY_CACHE; i++) {
        struct efs_opid_req q;
        int s = opid_begin(&q);
        assert(s >= 0);
        if (i == 0) filled_seq = q.id.seq;
    }
}
static void end_op(uint64_t seq)
{
    pthread_mutex_lock(&opid_mu);
    for (unsigned i = 0; i < EFS_OPID_INFLIGHT; i++)
        if (g_client.opid_inflight[i] == seq) g_client.opid_inflight[i] = 0;
    g_client.opid_changes++;
    pthread_cond_broadcast(&opid_cv);
    pthread_mutex_unlock(&opid_mu);
}
struct caller { int rc; uint64_t t0, t1; struct efs_progress *rec; int done; };
static struct efs_progress *published;
static void *call_in_request(void *arg)
{
    struct caller *c = arg;
    struct efs_request_end end;
    efs_request_end_enter(&end); /* LL_REQUEST: the request's 30 s from now */
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    scope.follow_only = 1;
    efs_wait_killable(1);
    c->rec = efs_wait_record();
    __atomic_store_n(&published, c->rec, __ATOMIC_RELEASE);
    struct efs_opid_req q;
    c->t0 = efs_wait_now_ms();
    c->rc = opid_begin(&q);
    c->t1 = efs_wait_now_ms();
    __atomic_store_n(&c->done, 1, __ATOMIC_RELEASE);
    efs_wait_scope_leave(&scope);
    efs_request_end_leave(&end);
    return NULL;
}
/* Step the clock to `to` in 10 ms steps, letting the waiters look at each. */
static void step_to(uint64_t to)
{
    while (fake_ms < to) {
        __atomic_add_fetch(&fake_ms, 10, __ATOMIC_ACQ_REL);
        pthread_mutex_lock(&opid_mu);
        pthread_cond_broadcast(&opid_cv);
        pthread_mutex_unlock(&opid_mu);
        usleep(2000);
    }
}
static void reset(void)
{
    memset(&g_client, 0, sizeof(g_client));
    dl = 0;
    published = NULL;
    fake_ms = 1000000; /* any start */
    filled_seq = 0;
    fill_window();
}

int main(void)
{
    struct caller c;
    pthread_t t;
    int a_ok, b_ok, c_ok;
    uint64_t base;
    /* A: the oldest number ends at 7 s; the 17th caller, no deadline, gets a number then */
    reset();
    base = fake_ms;
    memset(&c, 0, sizeof c);
    pthread_create(&t, NULL, call_in_request, &c);
    while (!__atomic_load_n(&published, __ATOMIC_ACQUIRE)) usleep(1000);
    step_to(base + 7000);
    end_op(filled_seq);
    pthread_join(t, NULL);
    printf("A: rc=%d, admitted %llu ms after the caller began (oldest ended at 7000)\n",
           c.rc, (unsigned long long)(c.t1 - c.t0));
    a_ok = c.rc >= 0 && c.t1 - c.t0 >= 7000 && c.t1 - c.t0 <= 7050;
    /* B: nothing ends: BUSY at the request's 30 s without progress, not at 1 s */
    reset();
    base = fake_ms;
    memset(&c, 0, sizeof c);
    pthread_create(&t, NULL, call_in_request, &c);
    while (!__atomic_load_n(&published, __ATOMIC_ACQUIRE)) usleep(1000);
    step_to(base + 29990);
    usleep(20000);
    int early = c.t1 == 0;
    step_to(base + 30000);
    pthread_join(t, NULL);
    printf("B: rc=%d at %llu ms (nothing ended; BUSY expected at 30000)\n",
           c.rc, (unsigned long long)(c.t1 - base));
    b_ok = early && c.rc == -1 && c.t1 - base >= 30000 && c.t1 - base <= 30050;
    /* C: a killed caller ends within 10 ms of its kill */
    reset();
    base = fake_ms;
    memset(&c, 0, sizeof c);
    pthread_create(&t, NULL, call_in_request, &c);
    while (!__atomic_load_n(&published, __ATOMIC_ACQUIRE)) usleep(1000);
    step_to(base + 300);
    efs_wait_interrupt(published);
    uint64_t killed = fake_ms;
    while (!__atomic_load_n(&c.done, __ATOMIC_ACQUIRE) && fake_ms < killed + 2000) {
        step_to(fake_ms + 10); /* the clock keeps moving, so a caller that ignores the kill still returns */
    }
    pthread_join(t, NULL);
    uint64_t lag = c.t1 - killed;
    printf("C: rc=%d, ended %llu ms after the kill\n", c.rc, (unsigned long long)lag);
    c_ok = lag <= 10;
    if (!(a_ok && b_ok && c_ok)) {
        printf("RED K518: admission waits a private 1 s (A %s, B %s, C %s)\n",
               a_ok ? "ok" : "fails", b_ok ? "ok" : "fails", c_ok ? "ok" : "ignores the kill");
        return 1;
    }
    printf("K518 opid admission: the wait for room ends as the request does, a kill ends it at once PASS\n");
    return 0;
}
'''


def main():
    d = Path(tempfile.mkdtemp(prefix='efs-k518-'))
    progress = str(root / 'src/client/progress.c')
    head = HEAD.replace('PROGRESS_C', progress)
    t = d / 'test.c'
    t.write_text(head + '\n' + OPID + TAIL)
    exe = d / 'test'
    cc = os.environ.get('CC', 'cc').split()
    subprocess.run(cc + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                         '-I' + str(root / 'src/client'), '-I' + str(root / 'include'), str(t),
                         '-lpthread', '-o', str(exe)], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    print(r.stdout, r.stderr[-600:], end='')
    return r.returncode


if __name__ == '__main__':
    sys.exit(main())
