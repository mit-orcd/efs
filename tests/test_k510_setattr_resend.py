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
#define B EFS_WAIT_B_MS
static uint64_t now_ms = 5000, deadline;
uint64_t efs_wait_now_ms(void) { return now_ms; }
int efs_wait_sleep(pthread_cond_t *c, pthread_mutex_t *m, uint64_t until)
{ (void)c; (void)m; (void)until; abort(); }
uint64_t efs_net_deadline_ms(void) { return deadline; }
int efs_client_rpc_past_deadline(void) { return deadline && now_ms >= deadline; }
static unsigned sends, naps, nap_us[16];
static uint64_t sent_at[16];
static uint64_t sent_seq[16];
static int nap(unsigned us) { assert(naps < 16); nap_us[naps++] = us; return 0; }
#define usleep(us) nap(us)
/* silent_left leading sends stay silent: their wait ends with its own bound and
 * the send answers BUSY; after them the member answers (ok_at) or never does. */
static struct { unsigned silent_left; unsigned ok_at; } m;
static int rpc_send_recv_admitted(uint32_t shard, const struct efs_opid *id, uint8_t type,
    const void *req, uint32_t req_len, uint8_t expect, void *reply, uint32_t reply_len,
    uint32_t cap, uint32_t *copied)
{
    (void)shard; (void)type; (void)req; (void)req_len; (void)expect; (void)cap; (void)copied;
    struct efs_msg_inode_reply *r = reply;
    memset(r, 0, reply_len);
    assert(sends < 16);
    sent_at[sends] = now_ms;
    sent_seq[sends] = id->seq;
    sends++;
    if (m.silent_left) {
        m.silent_left--;
        struct efs_wait w __attribute__((cleanup(efs_wait_done)));
        efs_wait_begin(&w);
        while (!efs_wait_over(&w))
            now_ms += 10;
        return EFS_ERR_BUSY;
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
    /* Arm 1: the member keeps the reply but never answers; the thread deadline
     * is 8 s out and no caller scope. Each silent send is cut after B and sent
     * again under the same id until the deadline. */
    memset(&m, 0, sizeof(m)); m.silent_left = 1000;
    deadline = now_ms + 8 * B;
    int rc = truncate_once();
    printf("arm1 silent: rc=%d sends=%u ms=%llu first_cut=%llu\n", rc, sends,
           (unsigned long long)TOOK, (unsigned long long)(sends > 1 ? sent_at[1] - sent_at[0] : 0));
    assert(sends >= 2 && rc == EFS_ERR_IO);
    for (unsigned i = 1; i < sends; i++)
        assert(sent_seq[i] == sent_seq[0]);
    assert(sent_at[1] - sent_at[0] == B);
    assert(TOOK >= 8 * B && TOOK <= 8 * B + B);
    deadline = 0;

    /* Arm 2: the first copy stays silent (its reply lost); the resend under the
     * same id is answered by another member and the call succeeds. */
    memset(&m, 0, sizeof(m)); m.silent_left = 1; m.ok_at = 2;
    deadline = now_ms + 8 * B;
    rc = truncate_once();
    printf("arm2 resend: rc=%d sends=%u ids=%llu/%llu\n", rc, sends,
           (unsigned long long)sent_seq[0], (unsigned long long)sent_seq[1]);
    assert(rc == EFS_OK && sends == 2 && sent_seq[0] == sent_seq[1]);
    deadline = 0;
    puts("K510 setattr: silent truncate cut at B and resent under its id; resend answered PASS");
    return 0;
}
'''
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
         '-I' + str(root / 'src/client'), '-DEFS_WAIT_B_MS=1000u', '-DEFS_WAIT_HOOKS',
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
