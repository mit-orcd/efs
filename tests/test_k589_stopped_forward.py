#!/usr/bin/env python3
"""K589: a stopping follower forwards a PUT ticket command; the leader is silent and refuses a new dial.

K268 cuts that wait after 100 ms. The outcome is unknown, not a storage failure, and a repeated ADMIT of the same
ticket is harmless, so the mount must get NOT_PRIMARY without a hint (it asks another member), never EFS_ERR_IO.
The real host_reply_wait, host_rpc_submit, host_remote_cmd_impl and the ticket routing of the submit path are
compiled; only the connection, the replica view and the clock helpers are scripted. A storage failure the leader
answers stays EFS_ERR_IO at once, on a stopping member too.
"""
from pathlib import Path
import subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')


def function(name):
    a = s.index('static int %s(' % name)
    return s[a:s.index('\n}', a) + 2] + '\n'


a = s.index('if(clen && (cmd[0]==EFS_MD_CMD_PUT_TICKET_ADMIT || cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS ||')
route = s[a:s.index('        if(!host_hosts(h,group)) {', a)] + '\n    }\n'
m = s.index('    if(clen && cmd[0]==EFS_MD_CMD_DEGRADED_MARK) {')
mark_route = s[m:s.index('    if(clen && cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS_BATCH)', m)]

code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define HOST_TICK_US 5000
#define HOST_READ_TRIES 80
#define HOST_CMD_MAX 512
#define HOST_SUBMIT_FORWARDED 0x80
#define HOST_CUT_MARK 2
#define EFS_CONN_REPLY_READY (-2)
#define EFS_PUT_TICKET_SETTLE_MAX 4
#define EFS_META_LANES 64
#define EFS_RAFT_LEADER 2
#define EFS_WIRE_RAFT_MAX_CMD 65536
/* protocol.h declares the real transport: the script stands in under other names. */
#define efs_conn_reply_watch t_reply_watch
#define efs_conn_send_msg t_send_msg
#define efs_conn_recv_msg t_recv_msg
#define efs_conn_destroy t_destroy
#define efs_conn_set_recv_timeout t_set_recv_timeout
#define efs_set_send_timeout t_set_send_timeout
static int cut_lines;
#define efs_telemetry_log(...) (cut_lines++)
struct efs_put_ticket { uint64_t ino; uint32_t ci; };
struct host_view { int has, role, leader; };
struct efs_raft_host { int raft_id; int gv; };
struct efs_conn { int fd, recv_timeout_ms; };
struct host_fwd { uint64_t end_us; struct { int cut, target; } lw; int replied, lost, cut; };
struct server_peer_arm { int (*arm)(int, void *); void (*disarm)(void *); void *arg; int *cut; };
static __thread struct host_fwd *host_submit_fwd;
static __thread int host_submit_stopped, host_request_cut;
static __thread int host_serving_forward;

/* The script: is this member stopping, and does the leader answer (with leader_rc)? */
static int stopping, answers, leader_rc, sends, silent[2];
static struct efs_conn conn;

static uint64_t efs_iostats_now_us(void)
{ struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (uint64_t)t.tv_sec * 1000000u + (uint64_t)t.tv_nsec / 1000u; }
static int server_stop_requested(void) { return stopping; }
static uint64_t efs_net_deadline_ms(void) { return 0; }
static int efs_net_remaining_ms(int cap) { return cap; }
static struct efs_conn *server_peer_conn_get(const char *h, uint16_t p) { (void)h; (void)p; conn.fd = silent[0]; return &conn; }
#define server_peer_read_conn_get server_peer_conn_get
#define server_peer_status_conn_get server_peer_conn_get
static struct efs_conn *server_peer_conn_get_armed(const char *h, uint16_t p, const struct server_peer_arm *ar)
{ (void)ar; return server_peer_conn_get(h, p); }
static struct efs_conn *server_peer_conn_new(const char *h, uint16_t p) { (void)h; (void)p; return NULL; } /* refused */
static void server_peer_conn_drop(const char *h, uint16_t p, struct efs_conn *c) { (void)h; (void)p; (void)c; }
static void server_peer_conn_release(const char *h, uint16_t p, struct efs_conn *c) { (void)h; (void)p; (void)c; }
static void efs_conn_destroy(struct efs_conn *c) { (void)c; }
static int efs_conn_reply_watch(struct efs_conn *c) { return answers ? EFS_CONN_REPLY_READY : c->fd; }
static void efs_conn_set_recv_timeout(struct efs_conn *c, int ms) { c->recv_timeout_ms = ms; }
static void efs_set_send_timeout(int fd, int ms) { (void)fd; (void)ms; }
static int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *p, uint32_t n)
{ (void)c; (void)t; (void)p; (void)n; sends++; return 0; }
static int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *n)
{
    struct efs_msg_raft_mkfs_reply *r = calloc(1, sizeof(*r));
    (void)c;
    r->rc = leader_rc; r->leader_hint = 0;
    *t = EFS_MSG_RAFT_MKFS_REPLY; *p = r; *n = sizeof(*r);
    return 0;
}
static int host_leader_wait_arm(int fd, void *w) { (void)fd; (void)w; return 0; }
static void host_leader_wait_disarm(void *w) { (void)w; }
static int peer_addr(struct efs_raft_host *h, int rid, char *host, size_t n, uint16_t *port)
{ (void)h; (void)rid; snprintf(host, n, "leader"); *port = 1; return 0; }
static void host_deadline_us(struct timespec *ts, long us)
{ uint64_t t = efs_iostats_now_us() + (uint64_t)us; ts->tv_sec = (time_t)(t / 1000000u); ts->tv_nsec = (long)(t % 1000000u) * 1000; }
static int host_past_deadline(const struct timespec *e)
{ return efs_iostats_now_us() >= (uint64_t)e->tv_sec * 1000000u + (uint64_t)e->tv_nsec / 1000u; }
static int host_submit_read_only(const uint8_t *c, uint32_t n) { (void)n; return c[0] == EFS_MD_REQ_PUT_TICKET_STATUS; }
static void host_peers_get(const int *gv, uint32_t *missed, uint32_t *marked) { (void)gv; *missed = *marked = 0; }
/* This member follows; member 0 leads. */
static void host_view_get(const int *gv, uint8_t g, struct host_view *v) { (void)gv; (void)g; v->has = 1; v->role = 0; v->leader = 0; }
static int host_local_leader(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int host_local_view(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_pick_probe(struct efs_raft_host *h, uint8_t g, int skip) { (void)h; (void)g; (void)skip; return -1; }
static void host_fwd_leader_note(uint8_t g, int rid) { (void)g; (void)rid; }
static int hosted = 1;
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return hosted; }
static int host_group_retired(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int host_unpack_settle(const uint8_t *c, uint32_t n, struct efs_put_ticket *t, uint32_t *count)
{ (void)c; (void)n; memset(t, 0, sizeof(*t)); *count = 1; return EFS_OK; }
static int efs_put_ticket_decode(const uint8_t *p, uint32_t n, struct efs_put_ticket *t)
{ (void)p; (void)n; memset(t, 0, sizeof(*t)); return EFS_OK; }
static uint32_t efs_kv_lane_shard(uint64_t ino, uint32_t lane) { (void)ino; (void)lane; return 0; }
static uint8_t efs_raft_shard_group(uint32_t shard) { (void)shard; return 2; }
''' + function('host_reply_wait') + function('host_rpc_submit') + function('host_remote_cmd_impl') + r'''
#define host_remote_cmd host_remote_cmd_impl   /* a ticket command is neither resendable nor, but STATUS, read-only */
static void submit(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen,
                   struct efs_msg_raft_mkfs_reply *out)
{
    int rc = EFS_OK, hint = -1;
    ''' + route + r'''
    (void)hint; (void)rc;
}

/* The degraded mark's own branch: not hosted it forwards itself, hosted its proposal forwards when this member follows. */
static uint8_t degraded_mark_cmd_group(const uint8_t *cmd) { (void)cmd; return 2; }
static int host_propose_wait_idx(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen, int *hint,
                                 uint64_t *idx)
{
    struct efs_msg_raft_mkfs_reply rep;
    int rc = host_remote_cmd(h, group, cmd, clen, &rep, -1);
    *hint = 0; *idx = 0;
    return rc != EFS_OK ? rc : rep.rc;
}
static void mark(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen,
                 struct efs_msg_raft_mkfs_reply *out)
{
    int rc = EFS_OK, hint = -1; uint64_t idx = 0;
    ''' + mark_route + r'''
    (void)hint; (void)rc; (void)idx;
}

static int failed;
static void arm_mark(const char *name, int here, int stop, int answer, int lrc, int want)
{
    struct efs_raft_host h = { .raft_id = 1 };
    struct efs_msg_raft_mkfs_reply out;
    uint8_t cmd[EFS_MD_DEGRADED_MARK_LEN] = { EFS_MD_CMD_DEGRADED_MARK };
    memset(&out, 0, sizeof(out));
    out.leader_hint = -1;
    hosted = here; stopping = stop; answers = answer; leader_rc = lrc; sends = 0; host_request_cut = 0;
    mark(&h, 2, cmd, sizeof(cmd), &out);
    int ok = out.rc == want && sends == 1 && (want != EFS_ERR_NOT_PRIMARY || out.leader_hint == -1);
    printf("%s: rc=%d hint=%d (wanted rc=%d) %s\n", name, out.rc, out.leader_hint, want, ok ? "PASS" : "RED");
    failed += !ok;
}
static void arm(const char *name, uint8_t kind, int stop, int answer, int lrc, int want)
{
    struct efs_raft_host h = { .raft_id = 1 };
    struct efs_msg_raft_mkfs_reply out;
    uint8_t cmd[64] = { kind };
    memset(&out, 0, sizeof(out));
    out.leader_hint = -1;
    stopping = stop; answers = answer; leader_rc = lrc; sends = 0; cut_lines = 0;
    uint64_t t0 = efs_iostats_now_us();
    submit(&h, 2, cmd, sizeof(cmd), &out);
    unsigned ms = (unsigned)((efs_iostats_now_us() - t0) / 1000u);
    int ok = out.rc == want && cut_lines == (want == EFS_ERR_NOT_PRIMARY) && sends == 1 && ms < 1000 && (want != EFS_ERR_NOT_PRIMARY || out.leader_hint == -1);
    printf("%s: rc=%d hint=%d sends=%d %u ms (wanted rc=%d) %s\n", name, out.rc, out.leader_hint, sends, ms, want,
           ok ? "PASS" : "RED");
    failed += !ok;
}

int main(void)
{
    if (pipe(silent) != 0) return 2;
    arm("ADMIT, stopping, leader silent", EFS_MD_CMD_PUT_TICKET_ADMIT, 1, 0, 0, EFS_ERR_NOT_PRIMARY);
    arm("SETTLE, stopping, leader silent", EFS_MD_CMD_PUT_TICKET_SETTLE, 1, 0, 0, EFS_ERR_NOT_PRIMARY);
    /* after the cuts, on the same handler thread */
    arm("control: stopping, leader answers IO", EFS_MD_CMD_PUT_TICKET_ADMIT, 1, 1, EFS_ERR_IO, EFS_ERR_IO);
    arm("control: serving, leader answers IO", EFS_MD_CMD_PUT_TICKET_ADMIT, 0, 1, EFS_ERR_IO, EFS_ERR_IO);
    for (int here = 0; here < 2; here++) {
        arm_mark("mark, stopping, leader silent", here, 1, 0, 0, EFS_ERR_NOT_PRIMARY);
        arm_mark("mark control: stopping, leader answers IO", here, 1, 1, EFS_ERR_IO, EFS_ERR_IO);
    }
    return failed != 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k589-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    r = subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                        '-I' + str(root / 'include'), str(c), '-o', str(c.with_suffix(''))], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([str(c.with_suffix(''))], capture_output=True, text=True, timeout=60)
    print(r.stdout, end='')
    assert r.returncode == 0, 'K589: a stopping member answered a cut ticket forward with the wrong code FAIL'
print('K589: a cut ticket forward of a stopping member is NOT_PRIMARY; a real storage failure stays IO PASS')
