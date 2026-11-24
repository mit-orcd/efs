#!/usr/bin/env python3
"""K150: the client's receipt collector thread (B2, B3), compiled from src/client/inode_rpc.c with a scripted
sweep. Checks: no sweep before an idle edge; one sweep after the quiet window with ack = next-1 of both spaces;
a sweep the servers answered (skipped shards, an apply-level refusal) is never repeated until the ack moves;
a transport failure repeats on the bounded timer only; nothing runs while an op is in flight; stop joins
promptly even while a retry is pending; the open-retry worker never calls the sweep."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
src = (root/'src/client/inode_rpc.c').read_text()
a = src.index('static pthread_mutex_t col_mu')
b = src.index('void efs_client_receipt_collector_stop(void)')
b = src.index('\n}\n', b) + 3
sl = src[a:b]
# the real timers are seconds; the harness runs them in tens of milliseconds
sl = sl.replace('#define COLLECT_RETRY_MIN_MS 5000u', '#define COLLECT_RETRY_MIN_MS 200u')
sl = sl.replace('#define COLLECT_RETRY_MAX_MS 60000u', '#define COLLECT_RETRY_MAX_MS 800u')
assert 'COLLECT_RETRY_MIN_MS 200u' in sl and 'COLLECT_RETRY_MAX_MS 800u' in sl
# the worker of open.c never sweeps and never waits on the collector
w = (root/'src/client/efs_fuse/open.c').read_text()
wa = w.index('static void *efs_open_retry_worker(')
assert 'collect' not in w[wa:w.index('\n}\n', wa)]
# the idle edge is signalled from opid_end only when both spaces are empty
oe = src[src.index('static void opid_end(int slot)'):]
oe = oe[:oe.index('\n}\n')]
assert 'collect_idle_edge()' in oe and 'idle=!g_client.opid_inflight[i] && !g_client.wait_inflight[i]' in oe

code = r'''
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
static pthread_mutex_t opid_mu = PTHREAD_MUTEX_INITIALIZER;
static int sweeps, next_rc;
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
    __atomic_add_fetch(&sweeps, 1, __ATOMIC_SEQ_CST);
    last_op = ack_op; last_wait = ack_wait;
    if (res) { memset(res, 0, sizeof(*res)); res->skipped = next_skipped; }
    return next_rc;
}
''' + sl + r'''
static void edge(void) { collect_idle_edge(); }
static void sleep_ms(unsigned ms) { usleep(ms * 1000u); }
static int n(void) { return __atomic_load_n(&sweeps, __ATOMIC_SEQ_CST); }
int main(void) {
    g_client.session_started = 1;
    g_client.opid_next = 11; g_client.wait_next = 4; g_client.opid_epoch = 2;
    efs_client_receipt_collector_start();
    sleep_ms(250);
    assert(n() == 0);                       /* no edge, no sweep, no polling */
    edge(); sleep_ms(30);
    assert(n() == 0);                       /* inside the quiet window */
    sleep_ms(250);
    assert(n() == 1 && last_op == 10 && last_wait == 3);
    edge(); sleep_ms(400);
    assert(n() == 1);                       /* the ack did not move: nothing to do */
    /* a skip answers the sweep: done follows the ack, no timer */
    next_skipped = 3; g_client.opid_next = 21;
    edge(); sleep_ms(300);
    assert(n() == 2 && last_op == 20 && last_wait == 0);
    sleep_ms(1200);
    assert(n() == 2);
    edge(); sleep_ms(300);
    assert(n() == 2);
    /* an apply-level refusal is the same */
    next_skipped = 0; next_rc = EFS_ERR_PROTO; g_client.opid_next = 31;
    edge(); sleep_ms(300);
    assert(n() == 3);
    sleep_ms(1200);
    assert(n() == 3);
    /* a transport failure repeats on the doubling timer (200, 400, 800, 800 ms in this harness) */
    next_rc = EFS_ERR_NOT_PRIMARY; g_client.opid_next = 41;
    edge(); sleep_ms(250);
    assert(n() == 4);
    sleep_ms(250);                          /* ~500 ms: the 200 ms retry has run */
    assert(n() == 5);
    sleep_ms(500);                          /* ~1000 ms: the 400 ms retry has run, the next is due at 1400 */
    assert(n() == 6);
    next_rc = EFS_OK;                       /* the leader is back: the next retry answers and ends the series */
    sleep_ms(1000);
    int after = n();
    assert(after >= 7 && after <= 8);
    sleep_ms(1500);
    assert(n() == after);
    /* an op in flight: the op space has no ack, the wait space (unchanged) none either, so nothing runs */
    g_client.opid_next = 51; g_client.opid_inflight[1] = 50;
    edge(); sleep_ms(300);
    assert(n() == after);
    g_client.opid_inflight[1] = 0;          /* it ends: the idle edge sweeps ack 50 */
    edge(); sleep_ms(300);
    assert(n() == after + 1 && last_op == 50);
    /* stop joins while a retry is pending */
    next_rc = EFS_ERR_NOT_PRIMARY; g_client.opid_next = 61;
    edge(); sleep_ms(300);
    uint64_t t0 = collect_mono_ms();
    efs_client_receipt_collector_stop();
    assert(collect_mono_ms() - t0 < 150);
    puts("k150 collector: edge, quiet window, answered sweeps never repeat, transport retries bounded, stop prompt PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k150-col-') as td:
    path = Path(td)/'t.c'; path.write_text(code)
    binary = path.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                   ['-std=gnu11', '-Wall', '-Wextra', '-Wno-unused-function', '-Werror', '-I' + str(root/'include'),
                    '-I' + str(root/'src/client'), str(path), '-o', str(binary), '-lpthread'], check=True)
    subprocess.run([str(binary)], check=True, timeout=60)
