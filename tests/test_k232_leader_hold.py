#!/usr/bin/env python3
"""K232 part 2: the real leader hold, its wake, the stop wake and the 900 ms bound, with real threads.

Cuts host_delegation_step, the hold (host_leader_known/_wake/_hold) and host_delegation_wake out of
src/server/raft_host.c. The view, the routing and the submit are atomic stubs. Each case turns red with its
fix removed (see "Mutants" in docs/status/2026-12/k232-leader-wait-20261207.md). Under EFS_TEST_TSAN=1 the
whole run is a thread-sanitizer run (EFS_SAN_ONLY=test_k232_leader_hold).
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc, sanitize_env
s = csrc.module('raft_host')
def fn(sig):
    a = s.index(sig); return s[a:s.index('\n}', a) + 2]
assert 'host_leader_wake();' in fn('static void host_publish_hosted_and_wake('), 'the pump publisher must wake holders'
park = s[s.index('#define HOST_DELEGATION_PARK_MS'):].split('\n', 1)[0]
hold = s[s.index('static int host_leader_waiters;'):s.index('static int host_remote_cmd_impl(')]
code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
''' + park + r'''
#define EFS_OK 0
#define EFS_MD_DELEG_MIRROR_LEN 8
#define EFS_RAFT_LEADER 2
struct efs_msg_raft_mkfs_reply {int rc;};
struct group_views {int unused;};
struct efs_raft_host {int raft_id; struct group_views gv;};
struct host_view {int has, role, leader;};
static atomic_int lead_seen, lead_id = -1, accepting = 1, hosted = 1, routed;
static pthread_mutex_t deleg_park_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t deleg_park_cv = PTHREAD_COND_INITIALIZER;
static uint64_t deleg_park_published;
static uint64_t deleg_refusals; /* K675 */
static __thread int host_serving_forward;
static uint64_t efs_delegation_changes(void) { return 0; }
static void host_view_get(struct group_views *gv, uint8_t g, struct host_view *v)
{ (void)gv; (void)g; v->has = atomic_load(&lead_seen); v->role = 0; v->leader = atomic_load(&lead_id); }
static int host_accepting(struct efs_raft_host *h) { (void)h; return atomic_load(&accepting); }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return atomic_load(&hosted); }
static int host_local_leader(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return atomic_load(&lead_id); }
static int host_remote_cmd(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n, struct efs_msg_raft_mkfs_reply *r, int hint)
{ (void)h; (void)g; (void)c; (void)n; r->rc = 0; atomic_store(&routed, hint + 100); return EFS_OK; }
static void server_raft_host_submit(const uint8_t *p, uint32_t n, struct efs_msg_raft_mkfs_reply *r) { (void)p; (void)n; r->rc = 0; }
'''
code += r'''
static void host_deadline_us(struct timespec *ts, long us)
{
    clock_gettime(CLOCK_REALTIME, ts);
    ts->tv_sec += us / 1000000; ts->tv_nsec += (us % 1000000) * 1000;
    if (ts->tv_nsec >= 1000000000L) { ts->tv_sec++; ts->tv_nsec -= 1000000000L; }
}
''' + fn('static void host_delegation_wake(') + hold + fn('static int host_delegation_step(') + r'''
static struct efs_raft_host H = {.raft_id = 0};
static atomic_int done, forward_arg;
static double ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }
static void *step(void *a)
{
    uint8_t cmd[EFS_MD_DELEG_MIRROR_LEN] = {0};
    host_serving_forward = atomic_load(&forward_arg);
    (void)a; assert(host_delegation_step(&H, 2, cmd) == EFS_OK); atomic_store(&done, 1); return NULL;
}
static void reset(void)
{ atomic_store(&lead_seen, 0); atomic_store(&lead_id, -1); atomic_store(&accepting, 1); atomic_store(&hosted, 1);
  atomic_store(&done, 0); atomic_store(&routed, 0); atomic_store(&forward_arg, 0); }
static double run(void (*act)(void), double *held_ms)
{   /* start the step with no leader; act after 150 ms; return when it ended */
    pthread_t t; double t0 = ms();
    reset(); assert(!pthread_create(&t, NULL, step, NULL));
    usleep(150000);
    *held_ms = atomic_load(&done) ? 0 : 1;      /* 1: still held at 150 ms */
    if (act) act();
    assert(!pthread_join(t, NULL)); return ms() - t0;
}
static void publish(void) { atomic_store(&lead_id, 1); atomic_store(&lead_seen, 1); host_leader_wake(); }
static void stop(void) { atomic_store(&accepting, 0); host_delegation_wake(1); }
int main(void)
{
    double held, t;
    t = run(publish, &held);   /* hold, then the publisher wakes it */
    assert(held == 1 && "no leader: the step is held"); assert(t < 400 && "leader published: woken at once, not at the bound");
    assert(atomic_load(&routed) == 101 && "then routed to the leader that was published");
    t = run(stop, &held);      /* the stop wakes it */
    assert(held == 1); assert(t < 400 && "stop: woken at once");
    t = run(NULL, &held);      /* nobody wakes it: the bound, 900 ms */
    assert(held == 1); assert(t > HOST_DELEGATION_PARK_MS - 50 && t < HOST_DELEGATION_PARK_MS + 400 && "the fixed 900 ms bound");
    /* a forwarded request is never held; a known leader is not waited for */
    { pthread_t th; reset(); atomic_store(&forward_arg, 1); t = ms(); assert(!pthread_create(&th, NULL, step, NULL)); assert(!pthread_join(th, NULL));
      assert(ms() - t < 100 && "forwarded: not held"); }
    { pthread_t th; reset(); atomic_store(&lead_id, 1); atomic_store(&lead_seen, 1); t = ms(); assert(!pthread_create(&th, NULL, step, NULL)); assert(!pthread_join(th, NULL));
      assert(ms() - t < 100 && "leader known: not held"); }
    /* a group this member does not host is routed, never held */
    { pthread_t th; reset(); atomic_store(&hosted, 0); t = ms(); assert(!pthread_create(&th, NULL, step, NULL)); assert(!pthread_join(th, NULL));
      assert(ms() - t < 100 && "not hosted: not held"); }
    assert(!__atomic_load_n(&host_leader_waiters, __ATOMIC_SEQ_CST) && "no waiter left counted");
    puts("K232 leader hold: held without a leader, woken by the publisher and by the stop, fixed 900 ms bound, forwarded/known/unhosted never held PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k232-hold-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread'] + sanitize_env.cflags()
                   + [str(p), '-o', str(p.with_suffix(''))], check=True)
    env = dict(os.environ, TSAN_OPTIONS='detect_deadlocks=0')
    subprocess.run(sanitize_env.wrap() + [str(p.with_suffix(''))], check=True, timeout=sanitize_env.timeout(30), env=env)
