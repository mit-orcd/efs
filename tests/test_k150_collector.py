#!/usr/bin/env python3
"""K150: the client's receipt collector thread (B2, B3), compiled from src/client/inode_rpc.c with a scripted
sweep. Checks: no sweep before an idle edge; one sweep after the quiet window with ack = next-1 of both spaces;
a sweep the servers answered (skipped shards, an apply-level refusal) is never repeated until the ack moves;
a transport failure repeats on the bounded timer only, an idle edge never shortens a pending retry, the
delay never passes its maximum; nothing runs while an op is in flight; stop joins; the open-retry worker never
calls the sweep. Event driven: each positive check waits on the stub sweep's condition variable, the negative
windows are a few quiet windows long, so a loaded host can only make a negative check weaker, never fail it.
TSan goes red with col_mu taken out of collect_idle_edge() or opid_mu out of collect_once() (ASan does not)."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import sanitize_env
root = Path(__file__).resolve().parents[1]
src = (root/'src/client/inode_rpc.c').read_text()
a = src.index('static pthread_mutex_t col_mu')
b = src.index('void efs_client_receipt_collector_stop(void)')
b = src.index('\n}\n', b) + 3
sl = src[a:b]
sl_real = sl
rv = (root/'src/common/session_revoke.c').read_text()
ra = rv.index('int efs_session_rc_transient(int rc)')
transient = rv[ra:rv.index('\n}\n', ra) + 3]       # the real list, not a copy
# the real timers are seconds; the harness runs them in tens of milliseconds
sl = sl.replace('#define COLLECT_RETRY_MIN_MS 5000u', '#define COLLECT_RETRY_MIN_MS 50u')
sl = sl.replace('#define COLLECT_RETRY_MAX_MS 60000u', '#define COLLECT_RETRY_MAX_MS 120u')
sl = sl.replace('#define COLLECT_QUIET_MS 100u', '#define COLLECT_QUIET_MS 10u')
assert 'MIN_MS 50u' in sl and 'MAX_MS 120u' in sl and 'QUIET_MS 10u' in sl
# the worker of open.c never sweeps and never waits on the collector
w = (root/'src/client/efs_fuse/open.c').read_text()
wa = w.index('static void *efs_open_retry_worker(')
assert 'collect' not in w[wa:w.index('\n}\n', wa)]
# the idle edge is signalled from opid_end when the space of the identity that ended is empty
oe = src[src.index('static void opid_end(int slot)'):]
oe = oe[:oe.index('\n}\n')]
assert 'collect_idle_edge()' in oe and 'idle=!space[i]' in oe and 'slot >= EFS_OPID_INFLIGHT ? g_client.wait_inflight : g_client.opid_inflight' in oe

head = r'''
#define _GNU_SOURCE
#include "client_internal.h"
#include "efs/session_revoke.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
struct efs_client g_client;
static uint64_t collect_mono_ms(void);
static pthread_mutex_t opid_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t smu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t scv = PTHREAD_COND_INITIALIZER;
static int sweeps, next_rc;
static uint64_t at[64];
static uint32_t next_skipped;
static uint64_t last_op, last_wait;
static uint64_t deadline;
int efs_client_session_fenced(void) { return 0; }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
static int session_revoke_submit(void *c, const uint8_t *p, uint32_t l, struct efs_msg_raft_mkfs_reply *o) { (void)c;(void)p;(void)l;(void)o; return EFS_OK; }
int efs_session_collect_sweep(const struct efs_session_rpc *r, const uint8_t u[EFS_OPID_UUID_LEN], uint32_t epoch,
                              uint64_t ack_op, uint64_t ack_wait, struct efs_session_collect_result *res) {
    (void)r;(void)u;(void)epoch;
    pthread_mutex_lock(&smu);
    at[sweeps % 64] = collect_mono_ms();
    last_op = ack_op; last_wait = ack_wait;
    if (res) { memset(res, 0, sizeof(*res)); res->skipped = next_skipped; }
    int rc = next_rc;
    sweeps++;
    pthread_cond_broadcast(&scv);
    pthread_mutex_unlock(&smu);
    return rc;
}
'''
main_c = r'''
static void edge(void) { collect_idle_edge(); }
static int n(void) { pthread_mutex_lock(&smu); int v = sweeps; pthread_mutex_unlock(&smu); return v; }
/* returns when the stub has seen at least `want` sweeps; a stuck collector fails after 10 s */
static void wait_n(int want) {
    struct timespec t; clock_gettime(CLOCK_REALTIME, &t); t.tv_sec += 10;
    pthread_mutex_lock(&smu);
    while (sweeps < want) assert(pthread_cond_timedwait(&scv, &smu, &t) == 0);
    pthread_mutex_unlock(&smu);
}
/* "nothing more happens": a few quiet windows (10 ms each) and a retry minimum (50 ms) long */
static void settle(void) { usleep(120 * 1000); }
/* later writes take the lock their reader holds */
#define SET(mu, x, v) do { pthread_mutex_lock(&mu); (x) = (v); pthread_mutex_unlock(&mu); } while (0)
int main(void) {
    assert(collect_next_delay(50) == 100 && collect_next_delay(100) == 120 && collect_next_delay(120) == 120); /* 200 would overshoot */
    g_client.session_started = 1;
    g_client.opid_next = 11; g_client.wait_next = 4; g_client.opid_epoch = 2;
    efs_client_receipt_collector_start();
    settle();
    assert(n() == 0);                       /* no edge, no sweep, no polling */
    uint64_t te = collect_mono_ms();
    edge(); wait_n(1);
    assert(last_op == 10 && last_wait == 3);
    assert(at[0] - te >= 10);               /* the quiet window (10 ms here) ran first */
    edge(); settle();
    assert(n() == 1);                       /* the ack did not move: nothing to do */
    /* a skip answers the sweep: done follows the ack, no timer */
    SET(smu, next_skipped, 3); SET(opid_mu, g_client.opid_next, 21);
    edge(); wait_n(2);
    assert(last_op == 20 && last_wait == 0);
    settle(); assert(n() == 2);
    edge(); settle(); assert(n() == 2);
    /* an apply-level refusal is the same */
    SET(smu, next_skipped, 0); SET(smu, next_rc, EFS_ERR_PROTO); SET(opid_mu, g_client.opid_next, 31);
    edge(); wait_n(3);
    settle(); assert(n() == 3);
    /* a transport failure repeats on the doubling timer; every gap is at least the delay */
    SET(smu, next_rc, EFS_ERR_NOT_PRIMARY); SET(opid_mu, g_client.opid_next, 41);
    edge(); wait_n(4);
    uint64_t t4 = at[3];
    /* an idle edge in the middle of the pending retry must not bring it forward */
    usleep(20 * 1000);                      /* the worker is now inside the 50 ms wait */
    edge();
    wait_n(5);
    assert(at[4] - t4 >= 50);               /* 50 ms retry, not the 10 ms quiet window */
    wait_n(6); assert(at[5] - at[4] >= 100);
    wait_n(7); assert(at[6] - at[5] >= 120); /* 120 ms cap: the doubling (200) is clamped */
    SET(smu, next_rc, EFS_OK);                       /* the leader is back: the next retry answers and ends the series */
    wait_n(8);
    int after = n();
    settle(); assert(n() == after);
    /* an op in flight: the op space has no ack, the wait space (unchanged) none either, so nothing runs */
    SET(opid_mu, g_client.opid_next, 51); SET(opid_mu, g_client.opid_inflight[1], 50);
    edge(); settle();
    assert(n() == after);
    SET(opid_mu, g_client.opid_inflight[1], 0);          /* it ends: the idle edge sweeps ack 50 */
    edge(); wait_n(after + 1);
    assert(last_op == 50);
    efs_client_receipt_collector_stop();
    puts("k150 collector: edge, quiet window, answered sweeps never repeat, transport retries bounded, edge never shortens a retry, stop PASS");
    return 0;
}
'''
# stop joins promptly while a retry is pending: built with the real 5 s retry timer, so a stop that waited for the
# timer instead of being woken would take 5 s; the bound is half of it
stop_main = r'''
int main(void) {
    g_client.session_started = 1;
    g_client.opid_next = 11; g_client.wait_next = 4; g_client.opid_epoch = 2;
    next_rc = EFS_ERR_NOT_PRIMARY;
    efs_client_receipt_collector_start();
    edge(); wait_n(1);                      /* the sweep failed: a retry is pending for 5 s */
    uint64_t t0 = collect_mono_ms();
    efs_client_receipt_collector_stop();
    assert(collect_mono_ms() - t0 < 2500);
    assert(n() == 1);
    puts("k150 collector: stop wakes a pending retry PASS");
    return 0;
}
'''
helpers = r'''
static void edge(void) { collect_idle_edge(); }
static int n(void) { pthread_mutex_lock(&smu); int v = sweeps; pthread_mutex_unlock(&smu); return v; }
static void wait_n(int want) {
    struct timespec t; clock_gettime(CLOCK_REALTIME, &t); t.tv_sec += 10;
    pthread_mutex_lock(&smu);
    while (sweeps < want) assert(pthread_cond_timedwait(&scv, &smu, &t) == 0);
    pthread_mutex_unlock(&smu);
}
'''
# the collector start fails closed when the condition variable clock cannot be set: one stderr line, no thread,
# an idle edge still harmless, stop a no-op
fail_pre = '#undef pthread_condattr_setclock\n#define pthread_condattr_setclock(a, c) (EPERM)\n'
fail_main = r'''
int main(void) {
    char buf[256] = {0};
    FILE *f = freopen("stderr.txt", "w+", stderr);
    assert(f);
    g_client.session_started = 1;
    g_client.opid_next = 11; g_client.opid_epoch = 2;
    efs_client_receipt_collector_start();
    assert(!col_started);
    collect_idle_edge();
    efs_client_receipt_collector_stop();
    fflush(stderr); rewind(stderr);
    assert(fread(buf, 1, sizeof(buf) - 1, stderr) > 0 && strstr(buf, "receipt collector unavailable"));
    assert(sweeps == 0);
    puts("k150 collector: a failing clock leaves the collector off, one stderr line PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k150-col-') as td:
    for name, code in (('t', head + transient + sl + main_c), ('s', head + transient + sl_real + helpers + stop_main), ('f', head + transient + fail_pre + sl_real + fail_main)):
        path = Path(td)/(name + '.c'); path.write_text(code)
        binary = path.with_suffix('')
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                       ['-std=gnu11', *sanitize_env.cflags(), '-include', str(root/'src/client/progress.h'), '-include', str(root/'tests/k171_wait_stubs.h'), '-Wall', '-Wextra', '-Wno-unused-function', '-Werror', '-I' + str(root/'include'),
                        '-I' + str(root/'src/client'), str(path), '-o', str(binary), '-lpthread'], check=True)
        subprocess.run([*sanitize_env.wrap(), str(binary)], check=True, timeout=sanitize_env.timeout(60), cwd=td)
