#!/usr/bin/env python3
"""K510 (1.0.1 prep): an identified truncate whose member keeps the reply but
stays silent is cut after one no-progress budget B and sent again with the same
operation id, not left to the thread deadline (8 s, one attempt).

The real efs_client_rpc_setattr of inode_rpc.c over the real progress.c with a
stepped clock; the send is a stub. A silent send waits as the real one does:
it ends when its own wait does. No daemon or mount.

Arm 1: the member never answers (probe answered, reply withheld): the sends
  under the one id are cut at B, B, ... up to the thread deadline, not one send.
Arm 2: the first copy is silent, the member that answers the resend returns OK
  from its receipt: one id, two sends, the call succeeds.
Arm d: ten silent sends, each cut and followed by progress that renews the end: the
  call goes on (no count of sends ends it), the eleventh copy is answered, rc 0, past 30 s.
Arm e: silent with no progress: the sends end at the request's 30 s with EBUSY.
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('EFS_K510_SETATTR_SOURCE', root / 'src/client/inode_rpc.c')).read_text()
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
static uint64_t now_ms = 5000, deadline;
uint64_t efs_wait_now_ms(void) { return now_ms; }
int efs_wait_sleep(pthread_cond_t *c, pthread_mutex_t *m, uint64_t until)
{ (void)c; (void)m; (void)until; abort(); }
uint64_t efs_net_deadline_ms(void) { return deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t mono_ms) { deadline = mono_ms; }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
int efs_client_rpc_past_deadline(void) { return deadline && now_ms >= deadline; }
static unsigned sends, naps, nap_us[4096];
static uint64_t sent_at[4096];
static uint64_t sent_seq[4096];
static int nap(unsigned us) { assert(naps < 4096); nap_us[naps++] = us; return 0; }
#define usleep(us) nap(us)
/* silent_left leading sends stay silent: their wait ends with its own bound and
 * the send answers BUSY; after them the member answers (ok_at) or never does. */
static struct { unsigned silent_left; unsigned ok_at; int renew; uint64_t hold_ms; uint64_t refuse_until; } m;
static uint64_t hold_until;
static int rpc_send_recv_admitted(uint32_t shard, const struct efs_opid *id, uint8_t type,
    const void *req, uint32_t req_len, uint8_t expect, void *reply, uint32_t reply_len,
    uint32_t cap, uint32_t *copied)
{
    (void)shard; (void)type; (void)req; (void)req_len; (void)expect; (void)cap; (void)copied;
    struct efs_msg_inode_reply *r = reply;
    memset(r, 0, reply_len);
    assert(sends < 4096);
    sent_at[sends] = now_ms;
    sent_seq[sends] = id->seq;
    sends++;
    if (m.refuse_until) {
        /* members restarting: each send is refused at once until refuse_until, then answered OK */
        if (now_ms < m.refuse_until) {
            now_ms += 1;
            return EFS_ERR_NET;
        }
        r->status = EFS_INODE_RPC_OK;
        return EFS_OK;
    }
    if (m.silent_left) {
        m.silent_left--;
        /* The real receive honours only the thread deadline (network.c efs_recv_all), not a wait scope.
         * hold_ms: a live member keeps the reply for that long, with no thread deadline (the transport's wait). */
        hold_until = m.hold_ms ? now_ms + m.hold_ms : 0;
        uint64_t stop = hold_until; /* the receive ends at the earlier of the thread deadline and the hold */
        if (deadline && (!stop || deadline < stop))
            stop = deadline;
        while (stop && now_ms < stop)
            now_ms += 10;
        /* Progress elsewhere (D64) renews the request's end after this send was cut. */
        if (m.renew)
            deadline = now_ms + EFS_WAIT_B_MS;
        return EFS_ERR_BUSY; /* the retry-stop at the deadline gives BUSY */
    }
    if (m.ok_at && sends >= m.ok_at) {
        r->status = EFS_INODE_RPC_OK;
        return EFS_OK;
    }
    now_ms += 10;
    return EFS_ERR_BUSY;
}
static int efs_client_rpc_getattr_permissions(efs_export_id_t e, efs_ino_t i, struct efs_inode *o)
{ (void)e; (void)i; (void)o; return EFS_ERR_NET; }
static void vic_mut(efs_ino_t i) { (void)i; }
static void vic_note(const struct efs_inode *i) { (void)i; }
static __thread int rpc_tl_busy_to_caller;
struct rpc_busy_skip { efs_node_id_t nid; int n; };
static __thread struct { unsigned run; efs_node_id_t nid; struct rpc_busy_skip gone; } rpc_busy_call;
static int rpc_writer_retry_pause(unsigned attempt) { (void)attempt; return EFS_OK; }
static int opid_begin(struct efs_opid_req *q) { memset(q, 0, sizeof(*q)); q->id.seq = 7; return 0; }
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
static int truncate_once(void)
{
    sends = naps = 0;
    began = now_ms;
    return efs_client_rpc_setattr(1, 42, EFS_SETATTR_SIZE, 0, 0, 0, 4096, 0, 0, 0, 0, NULL, NULL);
}
#define TOOK (now_ms - began)
int main(void)
{
    /* (f) FUSE's SIZE call (ll_run.c: LL_REQUEST, a follow_only scope, no thread deadline): one live member holds the
     * reply for 120 s. The call must cut each send at 8 s and resend under the same id; the second copy answers. */
    const uint64_t HOLD = 120000u;
    /* The end a truncate's caller sets (lookup.c, namespace.c): the product's
     * thirty-second no-progress budget, with the product's constants. */
    const uint64_t END = EFS_WAIT_B_MS;
    /* (a) base: the first copy is silent for ever; the base sends once and
     * waits out the end. Red on e94194048dd9. */
    memset(&m, 0, sizeof(m)); m.silent_left = 1000;
    deadline = now_ms + END;
    int rc = truncate_once();
    printf("a silent for ever: rc=%d sends=%u ms=%llu\n", rc, sends, (unsigned long long)TOOK);
    assert(sends >= 2);
    /* (c) silent for ever: cut each 8 s, the same id each time, EIO at the end. */
    assert(rc == EFS_ERR_BUSY && TOOK == END && sends == 4);
    for (unsigned i = 0; i < sends; i++)
        assert(sent_seq[i] == sent_seq[0] && sent_at[i] - sent_at[0] == i * 8000u);
    deadline = 0;
    /* (f) first, the FUSE shape: no thread deadline, one copy held for 120 s, the second copy answers. */
    memset(&m, 0, sizeof(m)); m.silent_left = 1; m.ok_at = 2; m.hold_ms = HOLD;
    deadline = 0;
    rc = truncate_once();
    printf("f held reply, no deadline: rc=%d sends=%u ms=%llu gap=%llu\n", rc, sends,
           (unsigned long long)TOOK, (unsigned long long)(sent_at[1] - sent_at[0]));
    assert(rc == EFS_OK && sends == 2 && sent_seq[0] == sent_seq[1] && sent_at[1] - sent_at[0] == 8000u);
    assert(TOOK < END);
    /* (b) silent for 8 s, the member answering the second copy: one id, success. */
    memset(&m, 0, sizeof(m)); m.silent_left = 1; m.ok_at = 2;
    deadline = now_ms + END;
    rc = truncate_once();
    printf("b silent 8 s then answered: rc=%d sends=%u ids=%llu/%llu gap=%llu\n", rc, sends,
           (unsigned long long)sent_seq[0], (unsigned long long)sent_seq[1],
           (unsigned long long)(sent_at[1] - sent_at[0]));
    assert(rc == EFS_OK && sends == 2 && sent_seq[0] == sent_seq[1] && sent_at[1] - sent_at[0] == 8000u);
    deadline = 0;
    /* (d) more than eight silent sends, the end renewed by progress after each cut: no count ends the call; the
     * member answers the eleventh copy and the call returns 0 past 30 s. Red while the loop counts eight sends. */
    memset(&m, 0, sizeof(m)); m.silent_left = 10; m.ok_at = 11; m.renew = 1;
    deadline = now_ms + END;
    rc = truncate_once();
    printf("d ten silent sends, end renewed by progress: rc=%d sends=%u ms=%llu\n", rc, sends,
           (unsigned long long)TOOK);
    assert(rc == EFS_OK && sends == 11 && TOOK > END);
    deadline = 0; m.renew = 0;
    /* (e) no progress: the same ten silent sends with no renewal end at the request's 30 s with EBUSY. */
    memset(&m, 0, sizeof(m)); m.silent_left = 1000;
    deadline = now_ms + END;
    rc = truncate_once();
    printf("e silent, no progress: rc=%d sends=%u ms=%llu\n", rc, sends, (unsigned long long)TOOK);
    assert(rc == EFS_ERR_BUSY && TOOK == END);
    deadline = 0;
    /* (g) unbounded SIZE call, every send refused at once for 3 s (members restarting), then OK: the call returns 0 and
     * the eight refusals do not end it within 200 ms. */
    memset(&m, 0, sizeof(m)); m.refuse_until = now_ms + 3000u;
    deadline = 0;
    rc = truncate_once();
    printf("g refused 3 s then OK, no deadline: rc=%d sends=%u ms=%llu\n", rc, sends, (unsigned long long)TOOK);
    assert(rc == EFS_OK && TOOK >= 3000u && TOOK < END && sends > 8);
    /* (h) unbounded SIZE call, silent for ever, no progress: the K410 end, 30 s, EIO (not BUSY or NET), four copies under one id. */
    memset(&m, 0, sizeof(m)); m.silent_left = 1000;
    deadline = 0;
    rc = truncate_once();
    printf("h silent for ever, no deadline: rc=%d sends=%u ms=%llu\n", rc, sends, (unsigned long long)TOOK);
    assert(rc == EFS_ERR_IO && TOOK == END && sends == 4);
    for (unsigned i = 0; i < sends; i++)
        assert(sent_seq[i] == sent_seq[0]);
    puts("K510 setattr: silent truncate cut at 8 s and resent under its id; progress renews the end past 30 s; no progress ends at 30 s PASS");
    return 0;
}
'''
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
         '-I' + str(root / 'src/client'), '-DEFS_WAIT_HOOKS',
         '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k510-setattr-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'test')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags +
                   [str(p), str(root / 'src/client/progress.c'), gc, '-pthread', '-o', exe],
                   check=True)
    subprocess.run(wrap() + [exe], check=True, timeout=10)
