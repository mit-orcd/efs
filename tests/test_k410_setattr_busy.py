#!/usr/bin/env python3
"""K410: a utimens()/chmod() SETATTR whose PREPARE is refused every time ends
one no-progress budget (D64) after the last progress, with EIO.

The real efs_client_rpc_setattr, rpc_send_recv_admitted and
rpc_send_recv_shard_once of inode_rpc.c, the real progress.c and the real
efs_rc_to_errno of namespace.c, with a fake clock. Only the wire is stubbed:
every reply is BUSY, which is what the member answers for a refused PREPARE
(STALE once inside host_regular_mtime, then BUSY). No daemon or mount.
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
rpc = Path(os.environ.get('EFS_INODE_RPC_SOURCE', root / 'src/client/inode_rpc.c')).read_text()
namespace = (root / 'src/client/efs_fuse/namespace.c').read_text()


def fn(src, prefix, last=False):
    a = src.rindex(prefix) if last else src.index(prefix)
    return src[a:src.index('\n}', a) + 2] + '\n'


parts = [fn(rpc, 'static int rpc_writer_retry_pause(', True)]
parts += [fn(rpc, p) for p in (
    'static void rpc_forget_leader(', 'static void rpc_retry_peer(')]
parts += ['static __thread uint64_t rpc_tl_busy_end;\n']
parts += [fn(rpc, p) for p in (
    'static void rpc_busy_answered(', 'static int rpc_type_mutates(',
    'static int rpc_identified(', 'static const char *rpc_req_ident(',
    'static uint64_t rpc_resolve_ms(', 'static int rpc_send_recv_shard_once(',
    'static int rpc_resolve_identified(', 'static int rpc_send_recv_shard(',
    'static int rpc_send_recv_admitted(', '\nint efs_client_rpc_setattr(')]
parts += [fn(namespace, '\nint efs_rc_to_errno(')]

code = r'''
#include "efs/busy_pace.h"
#include "efs/metrics.h"
#include "efs/opid.h"
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "metadata_read_route.h"
#include "progress.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
static __attribute__((unused)) void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }
static uint64_t now = 5000, deadline;
static unsigned exchanges, ok_after;
uint64_t efs_wait_now_ms(void) { return now; }
int efs_wait_sleep(pthread_cond_t *c, pthread_mutex_t *m, uint64_t until)
{ (void)c; (void)m; (void)until; abort(); }
uint64_t efs_net_deadline_ms(void) { return deadline; }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
int efs_client_rpc_past_deadline(void) { return deadline && now >= deadline; }
static void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
static int fake_clock(int id, struct timespec *t)
{ (void)id; t->tv_sec = now / 1000; t->tv_nsec = (now % 1000) * 1000000; return 0; }
static int fake_sleep(unsigned us) { now += us / 1000; return 0; }
#define clock_gettime fake_clock
#define usleep fake_sleep
struct efs_conn { unsigned node; };
static struct efs_conn connection = { 1 };
__thread uint64_t efs_client_metadata_seq;
static unsigned g_group_leader[2];
static struct { unsigned node_count; } g_client = { 3 };
static struct efs_meta_read_routes g_read_routes = { .mu = PTHREAD_MUTEX_INITIALIZER };
static int efs_client_node_is_down(efs_node_id_t n) { (void)n; return 0; }
static struct efs_conn *efs_client_conn_get(efs_node_id_t n) { connection.node = n; return &connection; }
static struct efs_conn *raft_voter_conn_skip(uint32_t s, efs_node_id_t *n, efs_node_id_t skip)
{ (void)s; (void)skip; *n = 1; return &connection; }
#define raft_voter_conn_avoid(sh, nid, skip, dead) raft_voter_conn_skip((sh), (nid), (skip))
static void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; }
static void efs_client_conn_release(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; }
static void efs_client_conn_await_reply(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; }
static void efs_client_node_note_ok(efs_node_id_t n) { (void)n; }
static __attribute__((unused)) void efs_client_node_note_fail(efs_node_id_t n) { (void)n; }
static void rpc_learn_leader(const struct efs_msg_inode_reply *r) { (void)r; }
static int rpc_reply_wait_cut(uint8_t t, const void *r, uint32_t l) { (void)t; (void)r; (void)l; return 0; }
static int rpc_prof_enabled(void) { return 0; }
static unsigned long long rpc_prof_now_us(void) { return now * 1000; }
static void rpc_prof_add(int t, unsigned long long a, unsigned long long b, unsigned long long c,
                         unsigned long long d) { (void)t; (void)a; (void)b; (void)c; (void)d; }
static void rpc_note_slow_ok(uint8_t t, int a, int b, uint8_t st, unsigned long long n)
{ (void)t; (void)a; (void)b; (void)st; (void)n; }
static int stale_retryable(uint8_t t) { (void)t; return 0; } /* false for SETATTR */
static int stale_to_caller(uint8_t t) { (void)t; return 0; }
static int stale_names_other(efs_node_id_t h, efs_node_id_t n) { (void)h; (void)n; return 0; }
static unsigned efs_raft_shard_group(uint32_t s) { (void)s; return 0; }
static void efs_conn_set_recv_timeout(struct efs_conn *c, int n) { (void)c; (void)n; }
int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *p, uint32_t n)
{ (void)c; (void)t; (void)p; (void)n; return 0; }
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *n)
{
    (void)c;
    struct efs_msg_inode_reply *r = calloc(1, sizeof(*r));
    assert(r);
    exchanges++;
    r->status = ok_after && exchanges > ok_after ? EFS_INODE_RPC_OK : EFS_INODE_RPC_BUSY;
    *p = r;
    *n = sizeof(*r);
    *t = EFS_MSG_INODE_SETATTR_REPLY;
    return 0;
}
static void opid_retry_ack(void *p, uint32_t n) { (void)p; (void)n; }
static int efs_client_session_check(void) { return EFS_OK; }
static int efs_client_session_admit(uint32_t s, const struct efs_opid *id) { (void)s; (void)id; return EFS_OK; }
static void efs_client_session_forget(uint32_t s) { (void)s; }
static int opid_begin(struct efs_opid_req *q) { memset(q, 0, sizeof(*q)); return 0; }
static void opid_refresh_ack(struct efs_opid_req *q) { (void)q; }
static uint32_t opid_suffix(uint8_t *b, uint32_t n, const struct efs_opid_req *q)
{ (void)b; (void)q; return n + EFS_OPID_WIRE_LEN; }
static void opid_end(int s) { (void)s; }
uint32_t efs_kv_inode_shard(efs_ino_t i) { (void)i; return 0; }
static void vic_mut(efs_ino_t i) { (void)i; }
static void vic_note(const struct efs_inode *i) { (void)i; }
void efs_client_epoch_note(efs_ino_t i, uint64_t e) { (void)i; (void)e; }
void efs_client_published_cut(efs_ino_t i, uint64_t s) { (void)i; (void)s; }
static int rpc_status_to_efs(uint8_t s) { return s == EFS_INODE_RPC_OK ? EFS_OK : EFS_ERR_IO; }
static __thread uint64_t rpc_tl_sent;
static __thread uint32_t rpc_tl_answer_nid, rpc_tl_answer_status;
static __thread unsigned rpc_tl_lost;
static int rpc_send_recv_dual_once(uint8_t t, const void *q, uint32_t n, uint8_t e, void *r, uint32_t l, int ms)
{ (void)t; (void)q; (void)n; (void)e; (void)r; (void)l; (void)ms; abort(); }
''' + ''.join(parts) + r'''
static uint64_t took;
static int utimens_once(unsigned ok)
{
    exchanges = 0;
    ok_after = ok;
    uint64_t began = now;
    int rc = efs_client_rpc_setattr(1, 42, EFS_SETATTR_MTIME, 0, 0, 0, 0, 1500000000, 0, 0, 0, NULL, NULL);
    took = now - began;
    return rc;
}
int main(void)
{
    /* A refusal that clears: success, the normal case. */
    assert(utimens_once(3) == EFS_OK && exchanges == 4 && took < 1000);
    /* A refusal that never clears and no change of the file: B, then EIO. */
    int rc = utimens_once(0), err = efs_rc_to_errno(rc);
    printf("refused every time: exchanges=%u ms=%llu errno=%s\n", exchanges, (unsigned long long)took,
           err == -EBUSY ? "EBUSY" : err == -EIO ? "EIO" : "other");
    fflush(stdout);
    assert(took >= EFS_WAIT_B_MS && took <= EFS_WAIT_B_MS + 1000);
    assert(err == -EIO);
    puts("K410 SETATTR refused every time ends B after the last progress with EIO PASS");
    return 0;
}
'''
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
         '-I' + str(root / 'src/client'), '-DEFS_WAIT_HOOKS', '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k410-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'test')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags +
                   [str(p), str(root / 'src/client/progress.c'), str(root / 'src/common/metrics.c'),
                    gc, '-pthread', '-o', exe], check=True)
    subprocess.run(wrap() + [exe], check=True, timeout=20)
