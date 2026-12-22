#!/usr/bin/env python3
"""K410: a utimens()/chmod() SETATTR that is refused, or gets no answer, ends
one no-progress budget (D64) after the file last moved, with EIO; while the file
moves it goes on. Callers with their own bound (truncate, fallocate: a thread
deadline; write()'s set-ID removal: a wait scope) keep their behaviour.

The real efs_client_rpc_setattr, rpc_send_recv_admitted and
rpc_send_recv_shard_once of inode_rpc.c, its GETATTR for permissions (the
probe that asks whether the file moved), the real progress.c and the real
efs_rc_to_errno of namespace.c, with a fake clock. Only the wire is stubbed. A
refused PREPARE reaches the client as BUSY (STALE once inside
host_regular_mtime, then BUSY). No daemon or mount.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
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
# The send loop's per-thread BUSY settings, as the source declares them.
parts += re.findall(r'^static __thread \w+ rpc_tl_busy\w*;.*\n', rpc, re.M)
parts += [fn(rpc, p) for p in (
    'static void rpc_busy_answered(', 'static int rpc_type_mutates(',
    'static int rpc_identified(', 'static const char *rpc_req_ident(',
    'static uint64_t rpc_resolve_ms(', 'static int rpc_send_recv_shard_once(',
    'static int rpc_resolve_identified(', 'static int rpc_send_recv_shard(',
    'static int rpc_send_recv_owner(', 'static int getattr_exhausted(',
    'int efs_client_rpc_getattr_permissions(',
    'static int rpc_send_recv_admitted(', '\nint efs_client_rpc_setattr(')]
parts += [fn(namespace, '\nint efs_rc_to_errno(')]

code = r'''
#include "efs/busy_pace.h"
#include "efs/metrics.h"
#include "efs/opid.h"
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/metadata.h"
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
/* What the wire does. SETATTR: BUSY until accept_at (0: never) or after ok_after sends; lost: no reply at all.
 * GETATTR: probe_fail answers BUSY, else a row whose size follows the clock while moving. */
static struct { uint64_t accept_at; unsigned ok_after, lose_first; int lost, moving, probe_fail; } w;
static unsigned sends, probes, packets_differ;
static uint8_t last_type, first_packet[1024];
static uint32_t first_len;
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
{
    (void)c;
    last_type = t;
    if (t == EFS_MSG_INODE_SETATTR) {
        /* A resend is the same request under the same opid: a member that applied it answers from its receipt. */
        assert(n <= sizeof(first_packet));
        if (!sends++) { memcpy(first_packet, p, n); first_len = n; }
        else if (n != first_len || memcmp(first_packet, p, n)) packets_differ++;
    } else
        probes++;
    return 0;
}
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *n)
{
    (void)c;
    if (w.lost || (last_type == EFS_MSG_INODE_SETATTR && sends <= w.lose_first))
        return -1;
    struct efs_msg_inode_reply *r = calloc(1, sizeof(*r));
    assert(r);
    if (last_type == EFS_MSG_INODE_SETATTR) {
        int ok = (w.ok_after && sends > w.ok_after) || (w.accept_at && now >= w.accept_at);
        r->status = ok ? EFS_INODE_RPC_OK : EFS_INODE_RPC_BUSY;
        *t = EFS_MSG_INODE_SETATTR_REPLY;
    } else {
        r->status = w.probe_fail ? EFS_INODE_RPC_BUSY : EFS_INODE_RPC_OK;
        r->inode.ino = 42;
        r->inode.size = w.moving ? now : 7;
        *t = EFS_MSG_INODE_GETATTR_REPLY;
    }
    *p = r;
    *n = sizeof(*r);
    return 0;
}
static void opid_retry_ack(void *p, uint32_t n) { (void)p; (void)n; }
static int efs_client_session_check(void) { return EFS_OK; }
static int efs_client_session_admit(uint32_t s, const struct efs_opid *id) { (void)s; (void)id; return EFS_OK; }
static void efs_client_session_forget(uint32_t s) { (void)s; }
static int opid_begin(struct efs_opid_req *q) { memset(q, 0, sizeof(*q)); return 0; }
static void opid_refresh_ack(struct efs_opid_req *q) { (void)q; }
static uint32_t opid_suffix(uint8_t *b, uint32_t n, const struct efs_opid_req *q)
{ (void)q; memset(b + n, 0xa5, EFS_OPID_WIRE_LEN); return n + EFS_OPID_WIRE_LEN; }
static void opid_end(int s) { (void)s; }
uint32_t efs_export_shard_of(efs_ino_t i, uint32_t bits) { (void)i; (void)bits; return 0; }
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
static int failed;
static void reset(void)
{
    memset(&w, 0, sizeof(w));
    sends = probes = packets_differ = 0;
}
/* One utimens() as the FUSE entry makes it; prints what the caller sees and checks it against the case. */
static void expect(const char *name, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    int rc = efs_client_rpc_setattr(1, 42, EFS_SETATTR_MTIME, 0, 0, 0, 0, 1500000000, 0, 0, 0, NULL, NULL);
    int err = rc == EFS_OK ? 0 : efs_rc_to_errno(rc);
    took = now - began;
    int ok = err == want_errno && took >= min_ms && took <= max_ms && !packets_differ;
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu sends=%u probes=%u\n", ok ? "ok  " : "FAIL", name,
           !err ? "0" : err == -EBUSY ? "EBUSY" : err == -EIO ? "EIO" : "other",
           (unsigned long long)took, sends, probes);
    fflush(stdout);
}
#define B ((uint64_t)EFS_WAIT_B_MS)
int main(void)
{
    reset(); w.ok_after = 3;
    expect("refusals that clear", 0, 0, 1000);
    reset(); w.lose_first = 1; w.ok_after = 1;
    expect("one lost reply, then answered", 0, 0, 1000);
    reset();
    expect("refused for ever, file still", -EIO, B, B + 1000);
    reset(); w.moving = 1; w.accept_at = now + 3 * B;
    expect("file moves for 90 s, then accepted", 0, 3 * B, 3 * B + 1000);
    reset(); w.probe_fail = 1;
    expect("refused, GETATTR refused too", -EIO, B, B + 1000);
    reset(); w.lost = 1;
    expect("no reply at all", -EIO, B, B + 1000);
    /* Bounded callers: as on devel. */
    reset(); deadline = now + 8000;
    expect("thread deadline 8 s (truncate, fallocate)", -EBUSY, 8000, 8000);
    failed += probes != 0;
    deadline = 0;
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    reset(); w.moving = 1;
    expect("wait scope (write's set-ID removal)", -EBUSY, B, B + 1000);
    failed += probes != 0;
    efs_wait_scope_leave(&scope);
    if (failed) {
        printf("K410 SETATTR wait: %d FAILED\n", failed);
        return 1;
    }
    puts("K410 SETATTR wait ends B after the file last moved, with EIO; bounded callers unchanged PASS");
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
    sys.exit(subprocess.run(wrap() + [exe], timeout=20).returncode)
