#!/usr/bin/env python3
"""K168 unit: the real host_rpc_submit, host_remote_cmd_impl, host_peer_believed_down and host_hint_peer.

 - every way a forward fails (no address, no connection, send, receive, bad argument) leaves rep.leader_hint == -1,
   never the zeroed 0 that a client reads as node 1;
 - host_remote_cmd_impl starts the reply with hint -1 although the submit stub never touches it;
 - a member is believed down by the heartbeat mark alone, and by the peer-pool cooldown alone (the input a
   live test cannot time), and a hint skips it; with every candidate down the hint is -1.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control (must fail)."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
def fn(sig):
    a = s.index(sig)
    return s[a:s.index('\n}', a) + 2]
code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/wire.h"
#include "efs/network.h"
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define HOST_SUBMIT_FORWARDED 0x80u
#define HOST_CMD_MAX 512
#define HOST_TICK_US 5000
#define HOST_READ_TRIES 80
#define HOST_NGROUPS 2
static int g_fwd_leader[HOST_NGROUPS] = {-1, -1};
struct efs_server { pthread_mutex_t lock; uint32_t node_count; struct efs_node nodes[4]; };
struct group_views { int unused; };
struct efs_raft_host { int probe_next[HOST_NGROUPS]; int raft_id; int n; struct efs_server *s; struct group_views gv; };
static int addr_fail, conn_null, send_fail, recv_fail, pool_down_port, fwd_leader = -1;
static uint64_t now_us;
static int peer_addr(struct efs_raft_host *h, int rid, char *host, size_t n, uint16_t *port)
{ (void)h; if (addr_fail) return -1; snprintf(host, n, "h%d", rid); *port = (uint16_t)(7000 + rid); return 0; }
static int host_submit_read_only(const uint8_t *c, uint32_t n) { (void)c; (void)n; return 0; }
static struct efs_conn conn;
static struct efs_conn *server_peer_read_conn_get(const char *h, uint16_t p) { (void)h; (void)p; return conn_null ? NULL : &conn; }
static struct efs_conn *server_peer_status_conn_get(const char *h, uint16_t p) { return server_peer_read_conn_get(h, p); }
static struct efs_conn *server_peer_conn_get(const char *h, uint16_t p) { return server_peer_read_conn_get(h, p); }
static void server_peer_conn_release(const char *h, uint16_t p, struct efs_conn *c) { (void)h; (void)p; (void)c; }
static void server_peer_conn_drop(const char *h, uint16_t p, struct efs_conn *c) { (void)h; (void)p; (void)c; }
''' + csrc.forward_decls() + r'''
/* K205: no forward here is armed (host_submit_fwd stays NULL). */
static void host_peers_get(const struct group_views *gv, uint32_t *a, uint32_t *b) { (void)gv; *a = *b = 0; }
static uint64_t efs_iostats_now_us(void) { assert(0); return 0; }
static int host_leader_wait_arm(int fd, void *w) { (void)fd; (void)w; assert(0); return 0; }
static void host_leader_wait_disarm(void *w) { (void)w; assert(0); }
static struct efs_conn *server_peer_conn_get_armed(const char *h, uint16_t p, const struct server_peer_arm *ar)
{ (void)h; (void)p; (void)ar; assert(0); return NULL; }
int efs_net_remaining_ms(int cap) { return cap; }
void efs_conn_set_recv_timeout(struct efs_conn *c, int ms) { c->recv_timeout_ms = ms; }
int efs_set_send_timeout(int fd, int ms) { (void)fd; (void)ms; return 0; }
int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *b, uint32_t n) { (void)c; (void)t; (void)b; (void)n; return send_fail ? -1 : 0; }
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **b, uint32_t *n) { (void)c; (void)t; *b = NULL; *n = 0; return recv_fail ? -1 : 0; }
static int server_peer_is_down(const char *host, uint16_t port) { (void)host; return port == pool_down_port; }
static void host_deadline_us(struct timespec *ts, long us)
{ uint64_t t = now_us + (uint64_t)us; ts->tv_sec = (time_t)(t / 1000000); ts->tv_nsec = (long)(t % 1000000) * 1000; }
static int host_past_deadline(const struct timespec *e)
{ return now_us >= (uint64_t)e->tv_sec * 1000000 + (uint64_t)e->tv_nsec / 1000; }
static int usleep(unsigned us) { now_us += us; return 0; }
static int host_local_leader(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return -1; }
static int host_local_view(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
struct efs_raft; static int real_hosted;
static struct efs_raft *host_slot_raft(void *g) { (void)g; return NULL; }
static void *group_slot(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return NULL; }
static int host_group_retired(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return real_hosted; }
static uint32_t efs_raft_voters(struct efs_raft *r) { (void)r; return 0xF; }
static uint32_t group_voters(uint8_t g, int n) { (void)g; (void)n; return 0xF; }
static int hosts_group(int rid, uint32_t voters) { return (int)((voters >> rid) & 1); }
#define host_fwd_leader_pick real_fwd_leader_pick
''' + fn('static int host_fwd_leader_pick(') + r'''
#undef host_fwd_leader_pick

static void host_fwd_leader_note(uint8_t g, int rid) { (void)g; (void)rid; }
static int host_fwd_leader_pick(struct efs_raft_host *h, uint8_t g, int skip) { (void)h; (void)skip; return fwd_leader >= 0 ? fwd_leader : g_fwd_leader[g >> 1]; }
static int host_peer_hosts(struct efs_raft_host *h, int rid, const uint8_t *g, int ng) { (void)h; (void)rid; (void)g; (void)ng; return 1; }
static int host_submit_stopped;
/* K268: the reply is there at once; tests/test_k268_stop_forward.py runs the real wait. */
static int host_reply_wait(struct efs_conn *c, const char *host, uint16_t port, int ms)
{ (void)c; (void)host; (void)port; (void)ms; return 0; }
''' + fn('static int host_rpc_submit(') + r'''
#define host_rpc_submit host_rpc_submit_remote
static int host_rpc_submit_remote(struct efs_raft_host *h, int rid, uint8_t group, const uint8_t *cmd, uint32_t clen,
                                  struct efs_msg_raft_mkfs_reply *rep, int io_ms)
{ (void)h; (void)rid; (void)group; (void)cmd; (void)clen; (void)rep; (void)io_ms; return EFS_ERR_IO; }
''' + (fn('static int host_pick_peer_from(') if 'static int host_pick_peer_from(' in s else '') + fn('static int host_pick_peer(') + (fn('static int host_pick_probe(') if 'static int host_pick_probe(' in s else 'static int host_pick_probe(struct efs_raft_host *h, uint8_t group, int skip) { return host_pick_peer(h, &group, 1, skip); }') + fn('static int host_remote_cmd_impl(') + fn('static int host_peer_believed_down(') + fn('static int host_hint_peer(') + fn('static int host_hint_leader(') + r'''
#undef host_rpc_submit
static void garbage(struct efs_msg_raft_mkfs_reply *r) { memset(r, 0xAB, sizeof(*r)); r->leader_hint = 7; }
static struct efs_server srv; static struct efs_raft_host H = { .raft_id = 0, .n = 4, .s = &srv };
int main(void)
{
    struct efs_msg_raft_mkfs_reply rep; uint8_t cmd[4] = {1, 2, 3, 4};
    pthread_mutex_init(&srv.lock, NULL);
    srv.node_count = 4;
    for (int i = 0; i < 4; i++) { srv.nodes[i].id = (efs_node_id_t)(i + 1); snprintf(srv.nodes[i].addr, sizeof(srv.nodes[i].addr), "h%d", i); srv.nodes[i].port = (uint16_t)(7000 + i); }
    /* 1. every failed forward carries hint -1 */
    int cases[4][4] = { {1,0,0,0}, {0,1,0,0}, {0,0,1,0}, {0,0,0,1} };
    for (int c = 0; c < 4; c++) {
        addr_fail = cases[c][0]; conn_null = cases[c][1]; send_fail = cases[c][2]; recv_fail = cases[c][3];
        garbage(&rep);
        int rc = host_rpc_submit(&H, 1, 0, cmd, 4, &rep, 0);
        assert(rc != EFS_OK && rep.leader_hint == -1 && rep.rc == 0);
    }
    addr_fail = conn_null = send_fail = recv_fail = 0;
    garbage(&rep); assert(host_rpc_submit(&H, 0, 0, cmd, 4, &rep, 0) == EFS_ERR_INVAL && rep.leader_hint == -1); /* self */
    garbage(&rep); assert(host_rpc_submit(&H, -1, 0, cmd, 4, &rep, 0) == EFS_ERR_INVAL && rep.leader_hint == -1);
    /* 2. the retry loop starts the reply with -1 */
    garbage(&rep); now_us = 0;
    { int rc = host_remote_cmd_impl(&H, 0, cmd, 4, &rep, -1); assert(rc != EFS_OK && rep.leader_hint == -1); }
    /* 3. liveness inputs */
    assert(!host_peer_believed_down(&H, 1) && !host_peer_believed_down(&H, 9));
    srv.nodes[1].down_until_ms = 1; assert(host_peer_believed_down(&H, 1));          /* heartbeat mark alone */
    srv.nodes[1].down_until_ms = 0; pool_down_port = 7001; assert(host_peer_believed_down(&H, 1)); /* pool cooldown alone */
    assert(!host_peer_believed_down(&H, 2));
    uint8_t g[2] = {0, 2};
    pool_down_port = 0; assert(host_hint_peer(&H, g, 2) == 1);                       /* lowest hosting, not self */
    pool_down_port = 7001; assert(host_hint_peer(&H, g, 2) == 2);                    /* cooled-down member skipped */
    srv.nodes[2].down_until_ms = 1; assert(host_hint_peer(&H, g, 2) == 3);           /* heartbeat-marked skipped */
    srv.nodes[3].down_until_ms = 1; assert(host_hint_peer(&H, g, 2) == -1);          /* nobody: no hint */
    fwd_leader = 1; pool_down_port = 7001; srv.nodes[3].down_until_ms = 0; srv.nodes[2].down_until_ms = 0;
    assert(host_hint_peer(&H, g, 1) == 2);                                           /* remembered leader down: next member */
    pool_down_port = 0; assert(host_hint_peer(&H, g, 1) == 1);                       /* remembered leader up: it */
    /* the remembered forward leader is a hint only while it is believed up; a dead one is forgotten */
    fwd_leader = -1; g_fwd_leader[1] = 2; pool_down_port = 0;
    assert(host_hint_leader(&H, 2) == 2 && g_fwd_leader[1] == 2);
    srv.nodes[2].down_until_ms = 1;
    assert(host_hint_leader(&H, 2) == -1 && g_fwd_leader[1] == -1);
    srv.nodes[2].down_until_ms = 0; pool_down_port = 7002; g_fwd_leader[0] = 2;
    assert(host_hint_leader(&H, 0) == -1 && g_fwd_leader[0] == -1);
    /* the real pick never names this member: self as the remembered leader is -1, another member is named (K168 round 4) */
    g_fwd_leader[0] = 0; assert(real_fwd_leader_pick(&H, 0, -1) == -1);               /* self (raft_id 0) */
    g_fwd_leader[0] = 2; assert(real_fwd_leader_pick(&H, 0, -1) == 2);
    assert(real_fwd_leader_pick(&H, 0, 2) == -1);                                     /* skip */
    g_fwd_leader[0] = 9; assert(real_fwd_leader_pick(&H, 0, -1) == -1);               /* beyond the member count */
    assert(host_pick_peer(&H, (uint8_t[]){2}, 1, -1) == 1);
    assert(host_pick_probe(&H, 2, -1) == 1);
    assert(host_pick_probe(&H, 2, -1) == 2);
    assert(host_pick_probe(&H, 2, -1) == 3);
    puts("K168 unit: failed forwards carry hint -1; heartbeat mark and pool cooldown each hide a member from a hint PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k168-unit-', dir=os.environ.get('TMPDIR')) as d:
    p = Path(d); (p / 't.c').write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-I' + str(root / 'include'), str(p / 't.c'), '-o', str(p / 't')], check=True)
    subprocess.run([str(p / 't')], check=True)
