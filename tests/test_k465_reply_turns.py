#!/usr/bin/env python3
"""K465: while a call has a SIGKILL watch, efs_client_conn_await_reply() waits in turns of at most 1 s, so a kill ends
the wait for a silent member. A turn without a reply is nothing against the member: no extra exchange, no mark, the
connection stays. Production body over a virtual clock; poll() moves it."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/node_cache.c').read_text()
a = s.index('void efs_client_conn_await_reply(')
body = s[a:s.index('\n}', a) + 2] + '\n'

source = r'''
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#define EFS_NODE_PROBE_MS 5000
#define EFS_IO_TIMEOUT_MS 120000
#define CONN_WAIT_CUT 2
#define NODE_EX_SILENT 1
#define NODE_ANSWERED_SINCE(idx, t) ((t) < 0)
typedef uint32_t efs_node_id_t;
struct efs_conn { int fd; void *rc; int recv_timeout_ms; };
static struct { pthread_mutex_t conn_lock[1]; int conn_wait[1][1], node_exch_busy[1], node_noaccept[1];
                int64_t node_exch_end_ms[1]; struct { char addr[64]; uint16_t port; } nodes[1]; } g_client;
static int64_t now, reply_at, kill_at;
static int watched, exchanges, shutdowns, marks, longest;
static int node_index_for_id(efs_node_id_t id) { (void)id; return 0; }
static int slot_for_conn(uint32_t idx, struct efs_conn *c) { (void)idx; (void)c; return 0; }
static int64_t monotonic_ms(void) { return now; }
static uint64_t efs_net_deadline_ms(void) { return 0; }
static int efs_net_remaining_ms(int cap) { return cap; }
static int node_exchange(const char *h, uint16_t p, int idx, int x) { (void)h; (void)p; (void)idx; (void)x; exchanges++; return 0; }
static void node_mark_silent_locked(int idx, int64_t t, int *d, int *c) { (void)idx; (void)t; (void)d; (void)c; marks++; }
static int fake_shutdown(int fd, int how) { (void)fd; (void)how; shutdowns++; return 0; }
#define EFS_CONN_REPLY_READY (-2) /* the look at a kill: tests/test_node_waiter_cut.py kill_ready */
static int efs_conn_reply_watch(struct efs_conn *c) { (void)c; return now >= reply_at ? -1 : 7; }
static int efs_rdma_message_poll_ms(void *rc) { (void)rc; return -1; }
static int fake_poll(struct pollfd *p, unsigned n, int ms)
{
    (void)p; (void)n;
    if (ms > longest) longest = ms;
    if (now + ms >= reply_at) { now = reply_at; return 1; }
    now += ms;
    return 0;
}
static __attribute__((unused)) int efs_wait_watched(void) { return watched; }
static __attribute__((unused)) int efs_wait_cancelled(void) { return watched && kill_at && now >= kill_at; }
#define shutdown fake_shutdown
#define poll fake_poll
''' + body + r'''
static int failed;
static int run(const char *name, void *rc, int watch, int64_t kill, int64_t end_min, int64_t end_max, int cut,
               int want_exchanges)
{
    static char marker;
    struct efs_conn conn = {.fd = 3, .rc = rc ? &marker : NULL};
    now = 1000; reply_at = now + 25000; kill_at = kill ? now + kill : 0;
    watched = watch; exchanges = shutdowns = marks = longest = 0;
    memset(&g_client, 0, sizeof g_client);
    efs_client_conn_await_reply(1, &conn);
    int64_t took = now - 1000;
    int ok = took >= end_min && took <= end_max && shutdowns == cut && !marks &&
             (g_client.conn_wait[0][0] == CONN_WAIT_CUT) == cut && (want_exchanges < 0 || exchanges == want_exchanges) &&
             (!watch || longest <= 1000);
    failed += !ok;
    printf("%s %s%s: ms=%lld cut=%d exchanges=%d longest-poll=%d\n", ok ? "ok  " : "FAIL", name, rc ? " (rdma)" : "",
           (long long)took, shutdowns, exchanges, longest);
    return exchanges;
}

int main(void)
{
    for (int rdma = 0; rdma < 2; rdma++) {
        void *rc = rdma ? (void *)&failed : NULL;
        int plain = run("no watch: one reply wait, a kill is not looked for", rc, 0, 5000, 25000, 25000, 0, -1);
        run("watched, a slow member: the reply is read, turns add no exchange and no cut", rc, 1, 0, 25000, 25000, 0, plain);
        run("watched, SIGKILL after 5 s: the wait ends within 2 s, only this connection is given up", rc, 1, 5200,
            5200, 7200, 1, -1);
    }
    if (failed) { printf("K465 reply turns: %d FAILED\n", failed); return 1; }
    puts("K465 a watched reply wait ends on SIGKILL, and costs the member nothing PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k465-turns-') as d:
    p = Path(d) / 't.c'
    p.write_text(source)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', *cflags(),
                   str(p), '-pthread', '-o', str(p.with_suffix(''))], check=True)
    sys.exit(subprocess.run(wrap() + [str(p.with_suffix(''))]).returncode)
