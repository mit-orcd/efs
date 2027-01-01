#!/usr/bin/env python3
"""K683 COMMIT wait regression. One COMMIT has been sent. An independent probe
is refused, never connects, or succeeds ahead of a slow COMMIT. No daemon or sockets.
Only the transport and clock are simulated. No claim of an fsync result.
"""
import re
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
cache = (root / 'src/client/node_cache.c').read_text()
commit = (root / 'src/client/data_commit.c').read_text()


def body(name):
    a = re.search(r'^(?:static )?(?:int|void) ' + name + r'\([^;{]+\)[^\n]*\n\{', cache, re.M)
    assert a, name
    return cache[a.start():cache.index('\n}', a.end()) + 2] + '\n'


source = r'''
#include "client_internal.h"
#include "efs/protocol.h"
#include "efs/rdma.h"
#include "progress.h"
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

struct efs_client g_client;
static struct efs_conn held;
static int64_t now;
static uint64_t deadline;
static int timeout, queued, cuts, probes, checkouts, replies;
static int node_refused[EFS_MAX_NODES];
static __thread int noconn_cut_mark;
''' + re.search(r'enum \{ NODE_EX_FAILED[^;]+;', cache).group() + r'''
#define EFS_NODE_PROBE_MS 1000
#define EFS_NODE_ADMISSION_MS 5000
#define member_declared(i,r) assert(queued == 3 && (r) == EFS_OK)
#define node_index_for_id(id) ((void)(id), 0)
#define slot_for_conn(i,c) 0
#define node_other_unmarked(i) 1
#define node_mark_silent_locked(i,n,d,w) abort()
#define efs_rdma_message_poll_ms(r) (-1)
#define efs_conn_reply_watch(c) (queued == 2 && probes >= 2 ? EFS_CONN_REPLY_READY : 9)
static int64_t monotonic_ms(void) { return now; }
uint64_t efs_net_deadline_ms(void) { return deadline; }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
int efs_net_remaining_ms(int cap) {
    int64_t n = (int64_t)deadline - now;
    return n < 1 ? 0 : n < cap ? (int)n : cap;
}
static int step(struct pollfd *p, int n, int ms) {
    if (queued == 4 && now + ms >= 101500) {
        now = 101500;
        p[0].revents = POLLIN;
        return 1;
    }
    if (queued == 3 && now + ms >= 140000) {
        now = 140000;
        p[0].revents = POLLIN;
        return 1;
    }
    if ((queued == 1 && probes) || cuts) {
        p[0].revents = cuts ? POLLHUP : POLLIN;
        return 1;
    }
    now += ms;
    return 0;
}
#define poll step
#define shutdown(fd,how) (++cuts)
int efs_connect_tcp(const char *host, uint16_t port) {
    probes++;
    if (queued == 3) return 11;
    if (timeout)
        now += efs_net_remaining_ms(EFS_CONNECT_TIMEOUT_SEC * 1000);
    errno = timeout ? ETIMEDOUT : ECONNREFUSED;
    return -1;
}
static struct efs_conn probe;
#define efs_set_recv_timeout(fd,ms) assert((fd) == 11)
#define efs_set_send_timeout(fd,ms) assert((fd) == 11)
#define efs_conn_wrap_tcp(fd,server) (&probe)
#define efs_conn_declare(c) EFS_OK
#define efs_conn_destroy(c) assert((c) == &probe)
''' + ''.join(body(name) for name in (
    'node_reply_queued', 'node_full_ended_locked', 'node_cut_slot_locked',
    'node_exchange', 'conn_await', 'efs_client_conn_await_reply', 'efs_client_conn_await_commit')) + r'''
struct efs_conn *efs_client_conn_get(efs_node_id_t n) { return checkouts++ ? NULL : &held; }
int efs_client_node_reprobe(efs_node_id_t n) { return 0; }
int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *p, uint32_t n) {
    assert(t == EFS_MSG_DATA_COMMIT);
    return 0;
}
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *n) {
    if (cuts || !queued || (queued == 3 && now < 140000))
        return -1;
    struct efs_msg_data_commit_reply *r = calloc(1, sizeof(*r));
    r->boot_epoch = 4;
    *t = EFS_MSG_DATA_COMMIT_REPLY;
    *p = r;
    *n = sizeof(*r);
    replies++;
    return 0;
}
void efs_client_node_note_reply(efs_node_id_t n) {}
void efs_client_conn_release(efs_node_id_t n, struct efs_conn *c) {}
void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c) {}
''' + commit[commit.index('struct commit_group {'):commit.index('/* K171: wait for the COMMITs')] + r'''
static int run(int silent, int reply, int budget)
{
    now = 100000;
    timeout = silent; queued = reply;
    cuts = probes = checkouts = replies = node_refused[0] = 0;
    g_client.node_exch_end_ms[0] = 0;
    g_client.node_noconn[0] = 0;
    g_client.conn_wait[0][0] = 0;
    held.fd = 7;
    held.rc = reply == 2 ? (void *)&held : NULL; /* completion queued on RDMA only */
    g_client.conn[0][0] = &held;
    struct commit_group g = {.mu=PTHREAD_MUTEX_INITIALIZER, .cv=EFS_CV_INIT};
    struct commit_job j = {.node=1, .deadline=now+budget, .group=&g};
    commit_one(&j);
    int ms = now - 100000;
    printf("%s queued=%d parent=%d ms probes=%d refused=%d noconn=%d wait=%d cuts=%d rc=%d proofs=%d\n",
           reply == 3 ? "slow" : silent ? "unanswered" : "refusal", reply, budget, probes, node_refused[0],
           g_client.node_noconn[0] != 0, ms, cuts, j.rc, replies);
    assert(probes && j.done && !deadline && !g_client.node_down_until_ms[0]);
    assert(!g_client.node_mute[0] && node_refused[0] == (!silent && reply != 3));
    assert(reply ? !cuts && j.rc == EFS_OK && j.epoch == 4 && replies == 1 :
                   j.rc == EFS_ERR_NET && !j.epoch && !replies && checkouts == 2);
    if (reply)
        return (reply == 3 && ms != 40000) || (reply == 4 && (ms != 1500 || probes != 1));
    if (silent)
        return cuts || ms != budget;
    return cuts != 1 || probes != 2 || ms != 2 * EFS_NODE_PROBE_MS;
}
int main(void)
{
    pthread_mutex_init(&g_client.conn_lock[0], NULL);
    int bad = run(0, 0, 60000);
    bad |= run(1, 0, 60000);
    bad |= run(1, 0, 9500);
    bad |= run(0, 1, 60000);
    bad |= run(0, 2, 60000);
    bad |= run(0, 3, 60000); /* healthy probes, slow COMMIT */
    bad |= run(0, 4, 60000); /* listener closed, handler still answering */
    puts(bad ? "FAIL unexpected COMMIT wait" : "PASS");
    return bad;
}
'''
with tempfile.TemporaryDirectory() as d:
    p = Path(d, 'wait.c')
    p.write_text(source)
    exe = p.with_suffix('')
    subprocess.run(['cc', '-std=gnu11', '-pthread', '-O2', '-Iinclude', '-Isrc/client',
                    p, 'src/client/progress.c', '-o', exe], cwd=root, check=True)
    raise SystemExit(subprocess.call([exe], timeout=10))
