#!/usr/bin/env python3
"""K465: a metadata read (lookup, getattr, getxattr, listxattr, GETCHUNKS) that the metadata group only answers BUSY
ends one no-progress budget (D64) after it began, not after 16 tries. open() and stat() have no bound of their own here: no thread deadline, no wait scope.
Callers that have one keep their behaviour.

The real efs_client_rpc_lookup_parent, efs_client_rpc_getattr, efs_client_rpc_getchunks_fileid and
rpc_send_recv_shard_once of inode_rpc.c with the real
progress.c and a fake clock. Only the wire is stubbed. No daemon or mount.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
append = (root / 'src/client/efs_fuse/append.c').read_text()
rpc = Path(os.environ.get('EFS_INODE_RPC_SOURCE', root / 'src/client/inode_rpc.c')).read_text()


def fn(src, prefix, last=False):
    a = src.rindex(prefix) if last else src.index(prefix)
    return src[a:src.index('\n}', a) + 2] + '\n'


flush_part = r'''
static int flush_carries, flush_rc;
struct efs_buf_pressure_waiter { int x; };
__attribute__((unused)) static int efs_ino_has_unpublished(efs_ino_t ino) { (void)ino; return flush_carries; }
static int append_flush_room_run(const char *c, efs_ino_t ino, uint64_t prev, struct efs_buf_pressure_waiter *w)
{ (void)c; (void)ino; (void)prev; (void)w; return flush_rc; }
static uint64_t efs_client_put_refused(void) { return 0; }
static int efs_client_session_fenced(void) { return 0; }
static int efs_client_put_cluster_full(void) { return 0; }
static int efs_client_put_full_since(uint64_t n) { (void)n; return 0; }
static int put_win_own_scope(int own) { return own; }
static void put_win_own_restore(void *p) { (void)p; }
static void efs_buf_pressure_end(void *p) { (void)p; }
''' + fn(append, 'int efs_append_flush_report(')

parts = [fn(rpc, 'static int rpc_writer_retry_pause(', True)]
parts += [fn(rpc, p) for p in (
    'static void rpc_forget_leader(', 'static void rpc_retry_peer(')]
# The send loop's per-thread BUSY settings, as the source declares them.
parts += re.findall(r'^static __thread \w+ rpc_tl_busy\w*;.*\n', rpc, re.M)
parts += [fn(rpc, p) for p in (
    'static void rpc_busy_answered(', 'static int rpc_type_mutates(',
    'static int rpc_identified(', 'static const char *rpc_req_ident(',
    'static uint64_t rpc_resolve_ms(', 'static void rpc_unbind_request_end(', 'static int rpc_send_recv_shard_once(',
    'static int rpc_resolve_identified(', 'static int rpc_send_recv_shard(',
    'static int rpc_send_recv_owner(', 'static int getattr_exhausted(',
    'int efs_client_rpc_getattr(', '\nint efs_client_rpc_lookup_parent(', 'int efs_client_rpc_getchunks_fileid(')]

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
/* What the wire does: BUSY until answer_at (0: never). */
static struct { uint64_t answer_at; int down, ping_pong, refused; unsigned send_ms; } w;
static unsigned sends;

static uint8_t last_type;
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
__thread int efs_client_row_uncached;
static unsigned g_group_leader[2];
static struct { unsigned node_count; } g_client = { 3 };
static struct efs_meta_read_routes g_read_routes = { .mu = PTHREAD_MUTEX_INITIALIZER };
static int efs_client_node_is_down(efs_node_id_t n) { (void)n; return 0; }
static uint64_t checkout_deadline; /* what a connection checkout inside the loop was bounded by */
static struct efs_conn *efs_client_conn_get(efs_node_id_t n) { connection.node = n; checkout_deadline = deadline; sends += w.refused; return w.refused ? NULL : &connection; }
static efs_node_id_t getattr_route(efs_export_id_t e, efs_ino_t i) { (void)e; (void)i; return 0; }
static struct efs_conn *raft_voter_conn_skip(uint32_t s, efs_node_id_t *n, efs_node_id_t skip)
{ (void)s; *n = skip == 1 ? 2 : 1; connection.node = *n; checkout_deadline = deadline; sends += w.refused; return w.refused ? NULL : &connection; }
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
{ (void)c; (void)p; (void)n; last_type = t; sends++; now += w.send_ms; return w.down ? -1 : 0; }
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *n)
{
    (void)c;
    int ok = w.answer_at && now >= w.answer_at;
    if (w.ping_pong && last_type == EFS_MSG_INODE_GETATTR) {
        struct efs_msg_inode_reply *r = calloc(1, sizeof(*r));
        assert(r);
        r->status = EFS_INODE_RPC_NOT_PRIMARY;
        r->primary_id = connection.node == 1 ? 2 : 1;
        *t = EFS_MSG_INODE_GETATTR_REPLY;
        *p = r;
        *n = sizeof(*r);
    } else if (last_type == EFS_MSG_INODE_GETCHUNKS) {
        struct efs_msg_inode_getchunks_reply *r = calloc(1, sizeof(*r));
        assert(r);
        r->ino = 42;
        r->generation = 3;
        r->status = ok ? EFS_INODE_RPC_OK : EFS_INODE_RPC_BUSY;
        *t = EFS_MSG_INODE_GETCHUNKS_REPLY;
        *p = r;
        *n = efs_getchunks_reply_len(0);
    } else if (last_type == EFS_MSG_XATTR) {
        struct efs_msg_xattr_reply *r = calloc(1, sizeof(*r));
        assert(r);
        r->status = ok ? EFS_INODE_RPC_OK : EFS_INODE_RPC_BUSY;
        *t = EFS_MSG_XATTR_REPLY;
        *p = r;
        *n = offsetof(struct efs_msg_xattr_reply, data);
    } else if (last_type == EFS_MSG_INODE_LOOKUP) {
        struct efs_msg_inode_lookup_reply *r = calloc(1, sizeof(*r));
        assert(r);
        r->rpc.status = ok ? EFS_INODE_RPC_OK : EFS_INODE_RPC_BUSY;
        if (ok) {
            r->parent_state = EFS_LOOKUP_PARENT_PRESENT;
            r->parent.ino = 7;
            r->rpc.inode.ino = 42;
            r->rpc.inode.parent = 7;
            strcpy(r->rpc.inode.name, "f");
        }
        *t = EFS_MSG_INODE_LOOKUP_REPLY;
        *p = r;
        *n = sizeof(*r);
    } else {
        struct efs_msg_inode_reply *r = calloc(1, sizeof(*r));
        assert(r);
        r->status = ok ? EFS_INODE_RPC_OK : EFS_INODE_RPC_BUSY;
        r->inode.ino = 42;
        *t = EFS_MSG_INODE_GETATTR_REPLY;
        *p = r;
        *n = sizeof(*r);
    }
    return 0;
}
static void opid_retry_ack(void *p, uint32_t n) { (void)p; (void)n; }
static int efs_client_session_check(void) { return EFS_OK; }
uint32_t efs_export_shard_of(efs_ino_t i, uint32_t bits) { (void)i; (void)bits; return 0; }
static void vic_note(const struct efs_inode *i) { (void)i; }
int efs_chunk_size_valid(uint32_t cs) { return cs == EFS_MIN_CHUNK_SIZE; }
void efs_client_epoch_note(efs_ino_t i, uint64_t e) { (void)i; (void)e; }
void efs_client_published_cut(efs_ino_t i, uint64_t s) { (void)i; (void)s; }
static int rpc_status_to_efs(uint8_t s) { return s == EFS_INODE_RPC_OK ? EFS_OK : EFS_ERR_IO; }
static __thread uint64_t rpc_tl_sent;
static __thread uint32_t rpc_tl_answer_nid, rpc_tl_answer_status;
static __thread unsigned rpc_tl_lost;
static int rpc_send_recv_dual_once(uint8_t t, const void *q, uint32_t n, uint8_t e, void *r, uint32_t l, int ms)
{ (void)t; (void)q; (void)n; (void)e; (void)r; (void)l; (void)ms; abort(); }
''' + ''.join(parts) + r'''
static int failed;
static int lookup_call(void)
{
    struct efs_inode out, parent;
    return efs_client_rpc_lookup_parent(1, 7, "f", &out, &parent);
}
static int getattr_call(void)
{
    struct efs_inode out;
    return efs_client_rpc_getattr(1, 42, &out);
}
static int chunks_call(void)
{
    struct efs_chunk_rec rec[1];
    uint32_t n = 1;
    uint64_t gen = 0;
    return efs_client_rpc_getchunks_fileid(1, 42, 3, 0, rec, &n, &gen);
}
/* The send of getxattr(2)/listxattr(2); SET and REMOVE go the admitted way and keep their 16 tries. */
static int xattr_call(uint8_t op)
{
    struct efs_msg_xattr q = { .export_id = 1, .ino = 42, .op = op };
    struct efs_msg_xattr_reply r;
    uint32_t got = 0, hdr = offsetof(struct efs_msg_xattr_reply, data);
    int rc = rpc_send_recv_shard(0, EFS_MSG_XATTR, &q, sizeof(q), EFS_MSG_XATTR_REPLY, &r, hdr, sizeof(r), &got);
    return rc ? rc : r.status == EFS_INODE_RPC_OK ? EFS_OK : EFS_ERR_BUSY;
}
static int getxattr_call(void) { return xattr_call(EFS_XATTR_GET); }
static int listxattr_call(void) { return xattr_call(EFS_XATTR_LIST); }
/* want_ok: the answer comes; else the call gives up with rc_given. */
static void expect(const char *name, int (*call)(void), int want, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    int rc = call();
    uint64_t took = now - began;
    int ok = rc == want && took >= min_ms && took <= max_ms;
    failed += !ok;
    printf("%s %s: rc=%d ms=%llu sends=%u\n", ok ? "ok  " : "FAIL", name, rc, (unsigned long long)took, sends);
    fflush(stdout);
}
#define B ((uint64_t)EFS_WAIT_B_MS)
static void reset(uint64_t answer_after) { w.down = w.ping_pong = w.refused = w.send_ms = 0; checkout_deadline = 0; w.answer_at = answer_after ? now + answer_after : 0; sends = 0; }
''' + flush_part + r'''
int main(void)
{
    static const struct { const char *name; int (*call)(void); int gave_up; } k[] = {
        { "lookup", lookup_call, EFS_ERR_BUSY }, { "getattr", getattr_call, EFS_ERR_NO_QUORUM },
        { "getxattr", getxattr_call, EFS_ERR_BUSY }, { "listxattr", listxattr_call, EFS_ERR_BUSY },
        { "getchunks", chunks_call, EFS_ERR_BUSY } };
    for (int i = 0; i < 5; i++) {
        char name[64];
        reset(20000);
        snprintf(name, sizeof(name), "%s: BUSY for 20 s, then answered", k[i].name);
        expect(name, k[i].call, EFS_OK, 20000, 20800);
        reset(0);
        snprintf(name, sizeof(name), "%s: BUSY for ever", k[i].name);
        expect(name, k[i].call, k[i].gave_up, B, B + 800);
        /* The new end is the call's alone: the connection checkout inside it sees no deadline. */
        if (checkout_deadline) { failed++; puts("FAIL checkout saw a deadline"); }
        /* Bounded callers: as on devel. */
        reset(0); deadline = now + 8000;
        snprintf(name, sizeof(name), "%s: thread deadline 8 s", k[i].name);
        expect(name, k[i].call, k[i].gave_up, 8000, 8000);
        deadline = 0;
        struct efs_wait_scope scope;
        efs_wait_scope_enter(&scope, 0);
        reset(0);
        snprintf(name, sizeof(name), "%s: in a wait scope", k[i].name);
        expect(name, k[i].call, k[i].gave_up, B, B + 800);
        efs_wait_scope_leave(&scope);
    }
    /* Nobody reachable: the same code the 16 tries gave, at the budget. */
    reset(0); w.down = 1;
    expect("lookup: cluster down", lookup_call, EFS_ERR_NET, B, B + 800);
    reset(0); w.down = 1;
    expect("getchunks: cluster down", chunks_call, EFS_ERR_NET, B, B + 800);
    reset(0); w.down = 1;
    expect("getattr: cluster down", getattr_call, EFS_ERR_NET, B, B + 800);
    /* A silent member costs seconds a try: the try that crosses the end gives the same code. */
    reset(0); w.down = 1; w.send_ms = 4000;
    expect("lookup: cluster silent", lookup_call, EFS_ERR_NET, B, B + 4800);
    reset(0); w.down = 1; w.send_ms = 4000;
    expect("getchunks: cluster silent", chunks_call, EFS_ERR_NET, B, B + 4800);
    /* The three states a caller can meet, each call: all refused (no connection; "sends" counts the refusals), all
     * silent (above and here), all busy (the "BUSY for ever" cases). */
    reset(0); w.refused = 1;
    expect("lookup: all refused", lookup_call, EFS_ERR_NET, B, B + 800);
    reset(0); w.refused = 1;
    expect("getattr: all refused", getattr_call, EFS_ERR_NET, B, B + 800);
    reset(0); w.refused = 1;
    expect("getxattr: all refused", getxattr_call, EFS_ERR_NET, B, B + 800);
    reset(0); w.refused = 1;
    expect("getchunks: all refused", chunks_call, EFS_ERR_NET, B, B + 800);
    reset(0); w.down = 1; w.send_ms = 4000;
    expect("getattr: all silent", getattr_call, EFS_ERR_NET, B, B + 4800);
    /* Two members naming each other: 15 hints followed at once, then a pause before each (K421). */
    reset(0); w.ping_pong = 1;
    expect("getattr: two members naming each other", getattr_call, EFS_ERR_NO_QUORUM, B, B + 800);
    if (sends > 100) { failed++; printf("FAIL %u sends between two members naming each other\n", sends); }
    /* One request whose calls succeed: each completed call renews the request's end (D64). */
    struct efs_request_end q;
    efs_request_end_enter(&q);
    reset(20000);
    expect("request: first call answered after 20 s", lookup_call, EFS_OK, 20000, 20800);
    reset(20000);
    expect("request: second call answered after 20 s more", getattr_call, EFS_OK, 20000, 20800);
    reset(0);
    expect("request: then BUSY for ever ends one budget after the last completed call", getattr_call,
           EFS_ERR_NO_QUORUM, B, B + 800);
    efs_request_end_leave(&q);
    /* A flush inside the request: one that stored data and succeeded is progress, a failed one is not (open(O_TRUNC)). */
    efs_request_end_enter(&q);
    flush_carries = 1; flush_rc = EFS_OK; now += 40000;
    efs_append_flush_report("truncate", 1);
    reset(1000);
    expect("flush: 40 s of data stored, then a call answered after 1 s", getattr_call, EFS_OK, 1000, 1800);
    efs_request_end_leave(&q);
    efs_request_end_enter(&q);
    flush_rc = EFS_ERR_IO; now += 40000;
    efs_append_flush_report("truncate", 1);
    reset(1000);
    expect("flush: failed after 40 s, the request's end stands", getattr_call, EFS_ERR_NO_QUORUM, 0, 0);
    efs_request_end_leave(&q);
    efs_request_end_enter(&q);
    flush_carries = 0; flush_rc = EFS_OK; now += 40000;
    efs_append_flush_report("truncate", 1);
    reset(1000);
    expect("flush: nothing to store, the request's end stands", getattr_call, EFS_ERR_NO_QUORUM, 0, 0);
    efs_request_end_leave(&q);
    if (failed) {
        printf("K465 metadata read BUSY: %d FAILED\n", failed);
        return 1;
    }
    puts("K465 a metadata read ends by the no-progress budget, not by a count of BUSY answers PASS");
    return 0;
}
'''
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
         '-I' + str(root / 'src/client'), '-DEFS_WAIT_HOOKS', '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k465-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'test')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags +
                   [str(p), str(root / 'src/client/progress.c'), str(root / 'src/common/metrics.c'),
                    gc, '-pthread', '-o', exe], check=True)
    sys.exit(subprocess.run(wrap() + [exe], timeout=20).returncode)
