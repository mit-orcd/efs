#!/usr/bin/env python3
"""K171: the resends of one SETATTR share one wait. In a wait scope (the
set-ID removal a write() makes) they end for lack of progress; under a thread
deadline alone (truncate) they stay as before. A caller with neither (chmod,
chown, utimens) resends while the file moves: test_k410_setattr_busy.py.

The real efs_client_rpc_setattr of inode_rpc.c over the real progress.c with a
stepped clock; the send is a stub that, like the real one, begins a wait of its
own. No daemon or mount.
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('EFS_K171_SETATTR_SOURCE', root / 'src/client/inode_rpc.c')).read_text()
a = src.index('\nint efs_client_rpc_setattr(')
setattr_fn = src[a:src.index('\n}', a) + 2]
code = r'''
#include "efs/common.h"
#include "efs/opid.h"
#include "efs/protocol.h"
#include "progress.h"
__thread uint64_t efs_client_metadata_seq;
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define B EFS_WAIT_B_MS
static uint64_t now_ms = 5000, deadline;
uint64_t efs_wait_now_ms(void) { return now_ms; }
int efs_wait_sleep(pthread_cond_t *c, pthread_mutex_t *m, uint64_t until)
{ (void)c; (void)m; (void)until; abort(); }
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t mono_ms) { deadline = mono_ms; }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
int efs_client_rpc_past_deadline(void) { return deadline && now_ms >= deadline; }
static unsigned sends, naps, nap_us[16];
static int nap(unsigned us) { assert(naps < 16); nap_us[naps++] = us; return 0; }
#define usleep(us) nap(us)
/* One send: silent (ends where its own wait does, as the real retry loop), or
 * a fixed time, a progress event or none, and an answer. */
static struct { int silent, event, rc, status; uint64_t cost; unsigned ok_at; } m;
static int rpc_send_recv_admitted(uint32_t shard, const struct efs_opid *id, uint8_t type,
    const void *req, uint32_t req_len, uint8_t expect, void *reply, uint32_t reply_len,
    uint32_t cap, uint32_t *copied)
{
    (void)shard; (void)id; (void)type; (void)req; (void)req_len; (void)expect; (void)cap; (void)copied;
    struct efs_msg_inode_reply *r = reply;
    memset(r, 0, reply_len);
    assert(++sends <= 8);
    if (m.silent) {
        struct efs_wait w __attribute__((cleanup(efs_wait_done)));
        efs_wait_begin(&w);
        while (!efs_wait_over(&w))
            now_ms += 10;
        return EFS_ERR_BUSY;
    }
    now_ms += m.cost;
    if (m.event)
        efs_wait_event();
    if (m.ok_at && sends >= m.ok_at) {
        r->status = EFS_INODE_RPC_OK;
        return EFS_OK;
    }
    r->status = (uint8_t)m.status;
    return m.rc;
}
static void vic_mut(efs_ino_t i) { (void)i; }
static __thread int rpc_tl_busy_to_caller;
static __thread __attribute__((unused)) struct { unsigned run; efs_node_id_t nid, skip; } rpc_busy_call;
static int efs_client_rpc_getattr_permissions(efs_export_id_t e, efs_ino_t i, struct efs_inode *o)
{ (void)e; (void)i; (void)o; abort(); } /* K410's probe: no caller here is unbounded */
static int rpc_writer_retry_pause(unsigned attempt) { (void)attempt; abort(); }
static void vic_note(const struct efs_inode *i) { (void)i; }
static int opid_begin(struct efs_opid_req *q) { memset(q, 0, sizeof(*q)); return 0; }
static void opid_refresh_ack(struct efs_opid_req *q) { (void)q; }
static uint32_t opid_suffix(uint8_t *b, uint32_t n, const struct efs_opid_req *q)
{ (void)b; (void)q; return n + EFS_OPID_WIRE_LEN; }
static void opid_end(int s) { (void)s; }
uint32_t efs_kv_inode_shard(efs_ino_t i) { (void)i; return 0; }
static int rpc_status_to_efs(uint8_t s) { return s == EFS_INODE_RPC_OK ? EFS_OK : EFS_ERR_IO; }
void efs_client_epoch_note(efs_ino_t i, uint64_t e) { (void)i; (void)e; }
void efs_client_published_cut(efs_ino_t i, uint64_t s) { (void)i; (void)s; }
''' + setattr_fn + r'''
static uint64_t began;
static int chmod_once(void)
{
    sends = naps = 0;
    began = now_ms;
    return efs_client_rpc_setattr(1, 42, EFS_SETATTR_MODE, 0644, 0, 0, 0, 0, 0, 0, 0, NULL, NULL);
}
#define TOOK (now_ms - began)
/* Eight sends, the same pauses, the last answer: under a far thread deadline and
 * no scope nothing here ends the loop early, however long the sends take. */
static void eight_as_before(void)
{
    static const unsigned want[7] = { 4000, 8000, 16000, 32000, 32000, 32000, 32000 };
    const int rcs[] = { EFS_ERR_NET, EFS_ERR_NO_QUORUM, EFS_ERR_BUSY };
    for (unsigned i = 0; i < 3; i++) {
        memset(&m, 0, sizeof(m)); m.cost = 30 * B; m.rc = rcs[i];
        assert(chmod_once() == rcs[i] && sends == 8 && naps == 7);
        assert(!memcmp(nap_us, want, sizeof(want)));
    }
    memset(&m, 0, sizeof(m)); m.cost = 30 * B; m.rc = EFS_OK; m.status = EFS_INODE_RPC_BUSY;
    assert(chmod_once() == EFS_ERR_BUSY && sends == 8);
}
int main(void)
{
    deadline = UINT64_MAX;
    eight_as_before();
    /* A thread deadline (ftruncate) still ends it, at the same point. */
    memset(&m, 0, sizeof(m)); m.cost = 3 * B / 10; m.rc = EFS_ERR_NET;
    deadline = now_ms + B;
    assert(chmod_once() == EFS_ERR_NET && sends == 4);
    struct efs_wait_scope scope;
    deadline = UINT64_MAX;
    efs_wait_scope_enter(&scope, 0);
    scope.follow_only = 1;
    eight_as_before();
    efs_wait_scope_leave(&scope);
    deadline = 0;
    puts("K171 setattr: eight sends as before under a thread deadline without a scope PASS");
    fflush(stdout);
    /* A silent member: one B, not eight. */
    efs_wait_scope_enter(&scope, 0);
    memset(&m, 0, sizeof(m)); m.silent = 1;
    assert(chmod_once() == EFS_ERR_BUSY);
    printf("silent: sends=%u ms=%llu\n", sends, (unsigned long long)TOOK);
    assert(sends == 1 && TOOK == B);
    efs_wait_scope_leave(&scope);
    /* Progress between busy answers renews it: success after 1.8 B. */
    efs_wait_scope_enter(&scope, 0);
    memset(&m, 0, sizeof(m)); m.cost = 6 * B / 10; m.event = 1; m.rc = EFS_ERR_BUSY; m.ok_at = 3;
    assert(chmod_once() == EFS_OK && sends == 3 && TOOK == 18 * B / 10);
    efs_wait_scope_leave(&scope);
    /* A busy answer alone is no progress: no send starts after B. */
    efs_wait_scope_enter(&scope, 0);
    memset(&m, 0, sizeof(m)); m.cost = 6 * B / 10; m.rc = EFS_ERR_BUSY; m.ok_at = 3;
    assert(chmod_once() == EFS_ERR_BUSY && sends == 2 && TOOK == 12 * B / 10);
    efs_wait_scope_leave(&scope);
    /* The caller's own end clips it, as before. */
    efs_wait_scope_enter(&scope, now_ms + B / 2);
    memset(&m, 0, sizeof(m)); m.cost = 3 * B / 10; m.event = 1; m.rc = EFS_ERR_BUSY;
    assert(chmod_once() == EFS_ERR_BUSY && sends == 2);
    efs_wait_scope_leave(&scope);
    puts("K171 setattr: in a scope the resends end B after the last progress, and progress renews them PASS");
    return 0;
}
'''
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
         '-I' + str(root / 'src/client'), '-DEFS_WAIT_B_MS=1000u', '-DEFS_WAIT_HOOKS',
         '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k171-setattr-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'test')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags +
                   [str(p), str(root / 'src/client/progress.c'), gc, '-pthread', '-o', exe],
                   check=True)
    subprocess.run(wrap() + [exe], check=True, timeout=10)
