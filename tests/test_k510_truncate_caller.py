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
parts += [rpc[rpc.index('#define RPC_BUSY_MOVE_N'):rpc.index('\n}', rpc.index('static void rpc_note_ok('))+3]]  # K395 client rule
parts += [fn(rpc, p) for p in (
    'static int rpc_type_mutates(',
    'static int rpc_identified(', 'static const char *rpc_req_ident(',
    'static uint64_t rpc_resolve_ms(', 'static void rpc_unbind_request_end(', 'static int rpc_past_deadline(', 'static int rpc_send_recv_shard_once(',
    'static int rpc_resolve_identified(', 'static int rpc_cut_end(', 'static int rpc_send_recv_shard(',
    'static int rpc_send_recv_owner(', 'static int getattr_exhausted(',
    'int efs_client_rpc_getattr_permissions(', '\nint efs_client_rpc_getattr(',
    'static int rpc_send_recv_admitted(', '\nint efs_client_rpc_setattr(')]
parts += [fn(namespace, '\nint efs_rc_to_errno(')]
write_c = (root / 'src/client/efs_fuse/write.c').read_text()
lookup_c = (root / 'src/client/efs_fuse/lookup.c').read_text()
# The FUSE side of chmod/chown/utimens: the real kill watch and the real handler, over a stubbed apply.
handler = [fn(write_c, p) for p in ('static void fuse_call_interrupted(', 'static void fuse_interrupt_watch(',
                                    '\nint fuse_interrupt_end(')]
handler += [fn(write_c, p) for p in ('static void fuse_call_killed(', '\nvoid fuse_kill_watch(') if p in write_c]
# The wait of the report that utimensat() and fsync() flush through (K208).
handler += [fn((root / 'src/client/write.c').read_text(), 'static void report_waits_on_epoch(')]
handler += [fn(lookup_c, 'static int size_applied_reply(')]
handler += [fn(lookup_c, 'static int fuse_setattr_held(')]
# K510: truncate's own step, where devel's fixed 8 s sits.
handler += [fn(lookup_c, 'int efs_fuse_setattr_ino(')]
# K398: the handlers' first line; this harness's cluster is never replaced.
handler += ['#define LL_REPLACED(req, ino) do { } while (0)\n']
# K465: stat()'s handler over the real metadata read.
ll_run = (root / 'src/client/efs_fuse/ll_run.c').read_text()
handler += [ll_run[ll_run.index("/* K465: one request's metadata calls"):ll_run.index('void ll_lookup(')]]
handler += [fn(ll_run, 'void ll_getattr(')]
# K541: a growing fallocate(), the callback itself.
handler += [fn((root / 'src/client/efs_fuse/support.c').read_text(), '\nint fuse_stat_errno('), fn(ll_run, 'void ll_fallocate_run(')]
# K517: the errno the caller gets is the reply path's (ll_reply_err, verbatim): EBUSY reaches the program as EIO.
import k510_site as K  # noqa: E402  (this file lives in tests/)
# (k538_primitive_red.py inserts the same mapping before this point: then it is already defined.)
handler += ['#ifndef EFS_ERRNO_FIND_LIMIT\n', K.REFUSAL_TAKE_STUB, K.reply_c(ll_run), '#endif\n',
            'static int caller_of(int err) { ll_reply_err(NULL, -err, "setattr", 0); return -replied; }\n']
# K465: what the retry loops above the RPC layer and the handlers' own EINTR look at.
handler += ['#define efs_client_rpc_past_deadline real_past_deadline\n', fn(rpc, 'int efs_client_rpc_past_deadline('),
            '#undef efs_client_rpc_past_deadline\n',
            fn((root / 'src/client/efs_fuse/delegation.c').read_text(), 'int efs_metadata_interrupted(')]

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
#include <signal.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
static __attribute__((unused)) void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }
static uint64_t now = 5000, deadline;
/* What the wire does. SETATTR: BUSY until accept_at (0: never) or after ok_after sends; lost: no reply at all.
 * GETATTR: probe_fail answers BUSY, else a row whose size follows the clock while moving. */
static struct { uint64_t accept_at; unsigned ok_after, lose_first; int lost, moving, probe_fail;
    /* K465, stat(): GETATTR answers BUSY until answer_at, then OK; from silent_at it gets no answer for a socket's 30 s,
     * cut at the thread deadline as network.c cuts it. two: the handler's work is two calls, the second BUSY for ever. */
    uint64_t answer_at, silent_at; int two; } w;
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
static void signals(void);
static int fake_sleep(unsigned us) { now += us / 1000; signals(); return 0; }
#define clock_gettime fake_clock
#define usleep fake_sleep
struct efs_conn { unsigned node; };
static struct efs_conn connection = { 1 };
__thread uint64_t efs_client_metadata_seq;
static __thread int efs_client_row_uncached;
static unsigned g_group_leader[2];
static struct { unsigned node_count; uint64_t export_id; } g_client = { 3, 1 };
static struct efs_meta_read_routes g_read_routes = { .mu = PTHREAD_MUTEX_INITIALIZER };
static int efs_client_node_is_down(efs_node_id_t n) { (void)n; return 0; }
#define efs_client_node_avoid efs_client_node_is_down
static uint32_t raft_group_voters(uint8_t g, int n) { (void)g; (void)n; return 7; }
static struct efs_conn *efs_client_conn_get(efs_node_id_t n) { connection.node = n; return &connection; }
static struct efs_conn *raft_voter_conn_skip(uint32_t s, efs_node_id_t *n, efs_node_id_t skip)
{ (void)s; (void)skip; *n = 1; return &connection; }
#define raft_voter_conn_avoid(sh, nid, skip, dead) raft_voter_conn_skip((sh), (nid), (skip))
static unsigned pool_drops, cut_recv;
static void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; pool_drops++; }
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
    signals();
    if (cut_recv) { now += 5500; signals(); return -1; } /* K106 cut the reply wait */
    if (w.silent_at && now >= w.silent_at && last_type == EFS_MSG_INODE_GETATTR) {
        now += deadline && deadline < now + 30000 ? (deadline > now ? deadline - now : 0) : 30000;
        return -1;
    }
    if (w.lost || (last_type == EFS_MSG_INODE_SETATTR && sends <= w.lose_first))
        return -1;
    struct efs_msg_inode_reply *r = calloc(1, sizeof(*r));
    assert(r);
    if (last_type == EFS_MSG_INODE_SETATTR) {
        int ok = (w.ok_after && sends > w.ok_after) || (w.accept_at && now >= w.accept_at);
        r->status = ok ? EFS_INODE_RPC_OK : EFS_INODE_RPC_BUSY;
        *t = EFS_MSG_INODE_SETATTR_REPLY;
    } else {
        r->status = w.probe_fail || now < w.answer_at ? EFS_INODE_RPC_BUSY : EFS_INODE_RPC_OK;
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
static __thread unsigned rpc_tl_lost;static __thread __attribute__((unused)) int rpc_tl_expired;static __thread __attribute__((unused)) unsigned rpc_tl_cut; /* K589 */
static int rpc_send_recv_dual_once(uint8_t t, const void *q, uint32_t n, uint8_t e, void *r, uint32_t l, int ms)
{ (void)t; (void)q; (void)n; (void)e; (void)r; (void)l; (void)ms; abort(); }
''' + ''.join(parts) + r'''
typedef struct fake_req *fuse_req_t;
struct fake_req { int unused; };
struct fuse_ctx { int pid; };
struct fuse_file_info { int unused; unsigned long long fh; };
struct stat_stub { int unused; long st_size; };
static int efs_client_stat_local(efs_ino_t i, struct efs_inode *o) { (void)i; (void)o; return EFS_ERR_NOT_FOUND; } /* no cached row: the getattr answers */
static void fill_stat_from_inode(struct stat_stub *s, const struct efs_inode *r) { (void)s; (void)r; }
#define FUSE_SET_ATTR_MODE 1
#define FUSE_SET_ATTR_UID 2
#define FUSE_SET_ATTR_GID 4
#define FUSE_SET_ATTR_SIZE 8
#define FUSE_SET_ATTR_ATIME 16
#define FUSE_SET_ATTR_MTIME 32
#define FUSE_SET_ATTR_ATIME_NOW 128
#define FUSE_SET_ATTR_MTIME_NOW 256
typedef uint64_t fuse_ino_t;
struct efs_metadata_barrier { struct efs_opid id; };
static struct fake_req one_req;
static __thread fuse_req_t t_req;
static void (*on_interrupt)(fuse_req_t, void *);
static void *interrupt_data;
/* A signal arrives at intr_at; sigkill says which. */
static uint64_t intr_at;
static int sigkill, delivered;
static unsigned sends_at_signal, ends, ends_under_scope;
static void fuse_req_interrupt_func(fuse_req_t r, void (*f)(fuse_req_t, void *), void *d)
{ (void)r; on_interrupt = f; interrupt_data = d; }
static const struct fuse_ctx *fuse_req_ctx(fuse_req_t r) { static struct fuse_ctx c = { 1 }; (void)r; return &c; }
static int sigkill_pending(int tid) { (void)tid; return sigkill && delivered; }
static int fuse_req_interrupted(fuse_req_t r) { (void)r; return delivered; }
static __attribute__((unused)) int fuse_req_killed(fuse_req_t r) { return fuse_req_interrupted(r) && sigkill_pending(0); }
static void signals(void)
{
    if (!intr_at || delivered || now < intr_at || !on_interrupt)
        return;
    delivered = 1;
    sends_at_signal = sends;
    on_interrupt(&one_req, interrupt_data);
}
static int virt_kind(fuse_ino_t i) { (void)i; return 0; }
static int efs_client_stat_refresh(efs_ino_t i, struct efs_inode *r)
{ (void)i; memset(r, 0, sizeof(*r)); r->mode = S_IFREG; return EFS_OK; }
static int setattr_gone_by_path(int rc, struct fuse_file_info *fi) { (void)fi; return rc; }
static int efs_metadata_begin(struct efs_metadata_barrier *b, struct efs_inode *r, int x)
{ (void)r; (void)x; b->id.seq = 9; return EFS_OK; }
static int efs_metadata_end(struct efs_metadata_barrier *b)
{ (void)b; ends++; ends_under_scope += efs_wait_current() != NULL; return EFS_OK; }
static void report_waits_on_epoch(struct efs_wait *applied, efs_ino_t ino);
/* A flush whose report finds the epoch raised on every round, until published_at, in its own scope as
 * efs_append_flush_report takes one. */
static uint64_t published_at;
static int flush_dirty(void)
{
    struct efs_wait applied;
    int rc = EFS_OK;
    struct efs_wait_scope own;
    efs_wait_scope_enter(&own, efs_client_rpc_deadline_ms());
    efs_wait_begin(&applied);
    while (now < published_at) {
        if (efs_wait_over(&applied)) { rc = EFS_ERR_BUSY; break; }
        report_waits_on_epoch(&applied, 42);
        fake_sleep(100000);
    }
    efs_wait_done(&applied);
    efs_wait_scope_leave(&own);
    return rc;
}
static int fuse_setattr_apply(fuse_ino_t ino, struct stat_stub *attr, int to_set, struct fuse_file_info *fi)
{
    (void)attr; (void)fi;
    if (to_set & FUSE_SET_ATTR_MTIME) {
        int rc = flush_dirty();
        if (rc)
            return efs_rc_to_errno(rc);
    }
    return efs_rc_to_errno(efs_client_rpc_setattr(1, ino, EFS_SETATTR_MODE, 0600, 0, 0, 0, 0, 0, 0, 0, NULL, NULL));
}
static int efs_fuse_getattr_paused(const struct efs_metadata_barrier *b, struct stat_stub *s)
{ (void)b; (void)s; return 0; }
static int efs_fuse_getattr_ino(fuse_ino_t i, struct stat_stub *s, struct fuse_file_info *fi)
{
    (void)s; (void)fi;
    struct efs_inode row;
    int rc = efs_client_rpc_getattr(1, i, &row);
    if (!rc && w.two) {
        w.probe_fail = 1;
        rc = efs_client_rpc_getattr(1, i, &row);
    }
    return efs_rc_to_errno(rc);
}
struct deep_callback_sample { int unused; };
struct attr_call { fuse_req_t req; fuse_ino_t ino; };
static uint64_t ll_t0;
static int replied;
static uint64_t stats_now_ms(void) { return now; }
static struct deep_callback_sample deep_callback_begin(fuse_req_t r, const char *n)
{ (void)r; (void)n; return (struct deep_callback_sample){0}; }
static void deep_callback_reply_begin(struct deep_callback_sample *s) { (void)s; }
static void deep_callback_end(struct deep_callback_sample s, const char *n, fuse_ino_t i, int rc)
{ (void)s; (void)n; (void)i; (void)rc; }
static void efs_attr_call_begin(struct attr_call *c) { (void)c; }
static int efs_attr_call_parked(struct attr_call *c) { (void)c; return 0; }
static void fuse_reply_err(fuse_req_t r, int e) { (void)r; replied = e; }
static void fuse_reply_attr(fuse_req_t r, const struct stat_stub *s, double t) { (void)r; (void)s; (void)t; replied = 0; }
/* ll_fallocate_run()'s callees; the extend is one SETATTR on the real send loop. */
#define FALLOC_FL_KEEP_SIZE 1
static int efs_append_flush_report(const char *c, efs_ino_t i) { (void)c; (void)i; return EFS_OK; }
static int fuse_kill_privileges(fuse_ino_t i) { (void)i; return 0; }
static int efs_client_extend(efs_ino_t i, uint64_t size)
{ (void)size; return efs_client_rpc_setattr(1, i, EFS_SETATTR_MODE, 0600, 0, 0, 0, 0, 0, 0, 0, NULL, NULL); }
#define stat stat_stub
''' + ''.join(handler) + r'''
#undef stat
static uint64_t took;
static int failed;
static void reset(void)
{
    memset(&w, 0, sizeof(w));
    sends = probes = packets_differ = 0;
    intr_at = 0;
    sigkill = delivered = 0;
    published_at = 0;
}
/* One stat() through the FUSE handler: a signal 5 s into the wait, the members answering BUSY for ever. */
static void stat_call(int kill, const char *name, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    reset(); w.probe_fail = 1; intr_at = now + 5000; sigkill = kill; replied = -1;
    uint64_t began = now;
    ll_getattr(&one_req, 42, NULL);
    took = now - began;
    int ok = replied == want_errno && took >= min_ms && took <= max_ms && !efs_wait_current() && !on_interrupt;
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu sends=%u\n", ok ? "ok  " : "FAIL", name,
           !replied ? "0" : replied == EINTR ? "EINTR" : replied == EIO ? "EIO" : replied == EBUSY ? "EBUSY" : "other",
           (unsigned long long)took, probes);
}
/* K465: stat() with no signal; `caller` is a deadline already on the thread. Nothing of the request may stay behind. */
static void stat_end(const char *name, uint64_t caller, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    deadline = caller ? began + caller : 0;
    const uint64_t had = deadline;
    replied = -1;
    ll_getattr(&one_req, 42, NULL);
    took = now - began;
    int ok = replied == want_errno && took >= min_ms && took <= max_ms && deadline == had && !efs_wait_current();
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu deadline_kept=%d\n", ok ? "ok  " : "FAIL", name,
           !replied ? "0" : replied == EINTR ? "EINTR" : replied == EIO ? "EIO" : replied == EBUSY ? "EBUSY" : "other",
           (unsigned long long)took, deadline == had);
    deadline = 0;
}
/* K465: killed while it waits for a silent member: after K106 ends that wait nobody else is asked. */
static void stat_cut(void)
{
    reset(); intr_at = now + 5000; sigkill = 1; cut_recv = 1; pool_drops = 0; replied = -1;
    ll_getattr(&one_req, 42, NULL);
    cut_recv = 0;
    int ok = pool_drops == 1 && probes == 1;
    failed += !ok;
    printf("%s SIGKILL during a reply wait K106 ends: drops=%u sends=%u\n", ok ? "ok  " : "FAIL",
           pool_drops, probes);
}
/* K465: inside a request's work, after a signal: only a kill is "past the deadline" and "interrupted". */
static void killed_checks(int kill)
{
    reset(); intr_at = now; sigkill = kill; t_req = &one_req;
    int past, intr;
    {
        LL_REQUEST(q);
        signals();
        past = real_past_deadline();
        intr = efs_metadata_interrupted();
    }
    t_req = NULL;
    int ok = past == kill && intr == kill;
    failed += !ok;
    printf("%s %s: past=%d interrupted=%d\n", ok ? "ok  " : "FAIL",
           kill ? "after a kill the retry loops and EINTR see it" : "after a handled signal neither does", past, intr);
}
/* fsync()'s shape: its scope, the watch, the flush. */
static void fsync_call(const char *name, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    struct efs_wait_scope scope;
    t_req = &one_req;
    efs_wait_scope_enter(&scope, 0);
    fuse_interrupt_watch();
    int err = fuse_interrupt_end(efs_rc_to_errno(flush_dirty()));
    efs_wait_scope_leave(&scope);
    t_req = NULL;
    took = now - began;
    int ok = err == want_errno && took >= min_ms && took <= max_ms;
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu\n", ok ? "ok  " : "FAIL", name, err == -EINTR ? "EINTR" : !err ? "0" : "other",
           (unsigned long long)took);
}
/* One chmod() or utimensat() through the FUSE handler. */
static void attr_call(int to_set, const char *name, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    struct stat_stub attr, reply;
    ends = ends_under_scope = 0;
    t_req = &one_req;
    int err = fuse_setattr_held(42, &attr, to_set, NULL, &reply);
    t_req = NULL;
    took = now - began;
    int ok = err == want_errno && took >= min_ms && took <= max_ms && !packets_differ &&
             ends == 1 && !ends_under_scope && !efs_wait_current() && (!sigkill || sends == sends_at_signal);
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu sends=%u probes=%u\n", ok ? "ok  " : "FAIL", name,
           !err ? "0" : err == -EINTR ? "EINTR" : err == -EIO ? "EIO" : err == -EBUSY ? "EBUSY" : "other",
           (unsigned long long)took, sends, probes);
    fflush(stdout);
}

static void attr_call_caller(int to_set, const char *name, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    struct stat_stub attr, reply;
    ends = ends_under_scope = 0;
    t_req = &one_req;
    int err = caller_of(fuse_setattr_held(42, &attr, to_set, NULL, &reply));
    t_req = NULL;
    took = now - began;
    int ok = err == want_errno && took >= min_ms && took <= max_ms && !packets_differ &&
             ends == 1 && !ends_under_scope && !efs_wait_current() && (!sigkill || sends == sends_at_signal);
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu sends=%u probes=%u\n", ok ? "ok  " : "FAIL", name,
           !err ? "0" : err == -EINTR ? "EINTR" : err == -EIO ? "EIO" : err == -EBUSY ? "EBUSY" : "other",
           (unsigned long long)took, sends, probes);
    fflush(stdout);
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

static void expect_caller(const char *name, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    int rc = efs_client_rpc_setattr(1, 42, EFS_SETATTR_MTIME, 0, 0, 0, 0, 1500000000, 0, 0, 0, NULL, NULL);
    int err = rc == EFS_OK ? 0 : caller_of(efs_rc_to_errno(rc));
    took = now - began;
    int ok = err == want_errno && took >= min_ms && took <= max_ms && !packets_differ;
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu sends=%u probes=%u\n", ok ? "ok  " : "FAIL", name,
           !err ? "0" : err == -EBUSY ? "EBUSY" : err == -EIO ? "EIO" : "other",
           (unsigned long long)took, sends, probes);
    fflush(stdout);
}
/* ftruncate() is the same SETATTR size with the open file's handle (fi set); truncate() passes none. */
static struct fuse_file_info k510_fi, *k510_fi_arg;
static void trunc_caller(const char *name, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    struct stat_stub attr, reply;
    ends = ends_under_scope = 0;
    t_req = &one_req;
    int err = caller_of(efs_fuse_setattr_ino(42, &attr, FUSE_SET_ATTR_SIZE, k510_fi_arg, &reply));
    t_req = NULL;
    took = now - began;
    int ok = err == want_errno && took >= min_ms && took <= max_ms && !packets_differ && !efs_wait_current();
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu sends=%u probes=%u\n", ok ? "ok  " : "FAIL", name,
           !err ? "0" : err == -EIO ? "EIO" : err == -EBUSY ? "EBUSY" : "other",
           (unsigned long long)took, sends, probes);
    fflush(stdout);
}
/* K541: a growing fallocate() ends by the same rule as truncate(), not after a fixed 8 s. */
static void falloc_call(const char *name, int want_errno, uint64_t min_ms, uint64_t max_ms)
{
    uint64_t began = now;
    replied = -1;
    ll_fallocate_run(&one_req, 42, 0, 0, 200, NULL);
    took = now - began;
    int ok = replied == want_errno && took >= min_ms && took <= max_ms && !deadline && !efs_wait_current();
    failed += !ok;
    printf("%s %s: errno=%s ms=%llu\n", ok ? "ok  " : "FAIL", name,
           !replied ? "0" : replied == EIO ? "EIO" : replied == EBUSY ? "EBUSY" : "other", (unsigned long long)took);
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
    expect_caller("refused for ever, file still", -EIO, B, B + 1000);
    reset(); w.moving = 1; w.accept_at = now + 3 * B;
    expect("file moves for 90 s, then accepted", 0, 3 * B, 3 * B + 1000);
    reset(); w.probe_fail = 1;
    expect_caller("refused, GETATTR refused too", -EIO, B, B + 1000);
    reset(); w.lost = 1;
    expect_caller("no reply at all", -EIO, B, B + 1000);
    /* K510: truncate() through efs_fuse_setattr_ino (the step the fixed 8 s bound sat on). */
    reset(); w.accept_at = now + 10000;
    trunc_caller("truncate(): refused 10 s, then accepted", 0, 10000, 11000);
    reset(); w.lost = 1;
    trunc_caller("truncate(): no reply at all", -EIO, B, B + 1000);
    reset();
    trunc_caller("truncate(): refused for ever, file still", -EIO, B, B + 1000);
    /* K510: ftruncate() with the handle: refused 10 s, then accepted; no reply; refused for ever. */
    k510_fi.fh = 1; k510_fi_arg = &k510_fi;
    reset(); w.accept_at = now + 10000;
    trunc_caller("ftruncate(): refused 10 s, then accepted", 0, 10000, 11000);
    reset(); w.lost = 1;
    trunc_caller("ftruncate(): no reply at all", -EIO, B, B + 1000);
    reset();
    trunc_caller("ftruncate(): refused for ever, file still", -EIO, B, B + 1000);
    k510_fi_arg = NULL;
    reset(); w.accept_at = now + 10000;
    falloc_call("fallocate() growing: refused 10 s, then accepted", 0, 10000, 11000);
    reset(); w.lost = 1;
    falloc_call("fallocate() growing: no reply at all", EIO, B, B + 1000);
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
    reset();
    attr_call_caller(FUSE_SET_ATTR_MODE, "chmod(): refused for ever, file still", -EIO, B, B + 1000);
    failed += !probes;
    reset(); w.moving = 1; w.accept_at = now + 3 * B;
    attr_call(FUSE_SET_ATTR_MODE, "chmod(): file moves for 90 s, then accepted", 0, 3 * B, 3 * B + 1000);
    reset(); w.moving = 1; intr_at = now + 10000; sigkill = 1;
    attr_call(FUSE_SET_ATTR_MODE, "SIGKILL while the file moves for ever", -EINTR, 10000, 10000 + 800);
    reset(); w.moving = 1; w.accept_at = now + 3 * B; intr_at = now + 10000;
    attr_call(FUSE_SET_ATTR_MODE, "another signal while the file moves", 0, 3 * B, 3 * B + 1000);
    reset(); intr_at = now + 10000;
    attr_call_caller(FUSE_SET_ATTR_MODE, "another signal, refused for ever", -EIO, B, B + 1000);
    reset(); published_at = now + 40000; intr_at = now + 10000; w.ok_after = 0; w.accept_at = now;
    attr_call(FUSE_SET_ATTR_MTIME, "utimensat(): another signal during its flush", 0, 40000, 41000);
    reset(); published_at = now + 40000; intr_at = now + 10000; sigkill = 1;
    attr_call(FUSE_SET_ATTR_MTIME, "utimensat(): SIGKILL during its flush", -EINTR, 10000, 10800);
    failed += sends != 0;
    reset(); published_at = now + 40000; intr_at = now + 10000;
    fsync_call("fsync(): another signal in the same wait", -EINTR, 10000, 10800);
    stat_call(0, "stat(): a handled signal 5 s into the wait changes nothing", EIO, B, B + 1000);
    stat_call(1, "stat(): SIGKILL 5 s into the wait ends it within 2 s", EIO, 5000, 7000); /* never seen: the caller dies */
    stat_cut();
    killed_checks(0);
    killed_checks(1);
    reset(); w.answer_at = now + 20000; w.two = 1;
    stat_end("one request, two calls: the silent one ends B after the answered one", 0, EIO, 20000 + B, 20000 + B + 1000);
    reset(); w.answer_at = ~0ull; w.silent_at = now + 29000;
    stat_end("a member silent from 29 s: the request still ends at B", 0, EIO, B, B + 1000);
    reset(); w.probe_fail = 1;
    stat_end("a caller with an earlier deadline keeps it", 8000, EIO, 8000, 8000);
    reset(); w.answer_at = now + 45000;
    stat_end("a recall's deadline on the thread (parked stat replayed)", 60000, 0, 45000, 46000);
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
