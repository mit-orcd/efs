#!/usr/bin/env python3
"""K510 (1.0.1): a truncate whose member keeps the reply but stays silent is
cut at 8 s and sent again under the same operation id, over a real socket.

Unlike test_k510_setattr_resend.py (a stepped clock and a stub send), this unit
links the real network.c, protocol.c, progress.c and wire.c. The sliced
efs_client_rpc_setattr of inode_rpc.c calls rpc_send_recv_admitted; here that
stub is a real TCP exchange on loopback: a connection per copy, the request
framed with efs_conn_send_msg, the answer read with efs_conn_recv_msg, which
honours the thread deadline set through the real efs_net_set_deadline_ms. A
cut connection is destroyed (the peer sees EOF), as the pool drops it.

The peer: connection 0 reads the request and stays silent until the client
drops it; later connections answer OK. The RDMA symbols that protocol.c
references are stubs here (the conn has no RDMA channel, so they are not
reached); the telemetry and trace hooks are stubs too.

Arm b: the first copy is silent, the second is answered: one id, two sends,
  success, the second send starts at the first cut (8 s).
Arm c: every copy is silent: four sends under one id at 0, 8, 16, 24 s, the
  call ends at the 30 s end with EBUSY and one "outcome unknown" line.

Takes about 40 s; Linux only (network.c uses SOCK_CLOEXEC). Exit 77 elsewhere.
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
if not sys.platform.startswith('linux'):
    print('NOTRUN: K510 truncate wire: Linux only (network.c uses SOCK_CLOEXEC)')
    sys.exit(0)
src = Path(os.environ.get('EFS_K510_SETATTR_SOURCE', root / 'src/client/inode_rpc.c')).read_text()
a = src.index('\nint efs_client_rpc_setattr(')
setattr_fn = src[a:src.index('\n}', a) + 2]
code = r'''
#include "efs/common.h"
#include "efs/network.h"
#include "efs/opid.h"
#include "efs/protocol.h"
#include "efs/rdma.h"
#include "efs/telemetry.h"
#include "efs/wire.h"
#include "progress.h"
__thread uint64_t efs_client_metadata_seq;
#include <arpa/inet.h>
#include <assert.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

/* Not reached over TCP: the conn has no RDMA channel. */
void efs_rdma_conn_destroy(struct efs_rdma_conn *rc) { (void)rc; abort(); }
int efs_rdma_send_frame(struct efs_rdma_conn *rc, uint8_t t, const void *p1, uint32_t l1,
                        const void *p2, uint32_t l2) { (void)rc; (void)t; (void)p1; (void)l1; (void)p2; (void)l2; abort(); }
int efs_rdma_reply_fd(struct efs_rdma_conn *rc) { (void)rc; abort(); }
void efs_rdma_tcp_violation(struct efs_rdma_conn *rc) { (void)rc; abort(); }
int efs_rdma_message_ready(struct efs_rdma_conn *rc) { (void)rc; abort(); }
int efs_rdma_message_wait(struct efs_rdma_conn *rc, int timeout_ms) { (void)rc; (void)timeout_ms; abort(); }
void *efs_rdma_message_frame(struct efs_rdma_conn *rc, uint32_t *len, void **p) { (void)p; (void)rc; (void)len; abort(); }
void efs_rdma_message_release(struct efs_rdma_conn *rc) { (void)rc; abort(); }
/* K594: protocol.c calls these three too; no RDMA channel here. */
int efs_rdma_send_quiesce(struct efs_rdma_conn *rc) { (void)rc; abort(); }
int efs_rdma_send_open(const struct efs_rdma_conn *rc) { (void)rc; abort(); }
int efs_rdma_send_held(struct efs_rdma_conn *rc, uint8_t type, const void *p1, uint32_t l1, const void *p2, uint32_t l2) { (void)rc; (void)type; (void)p1; (void)l1; (void)p2; (void)l2; abort(); }
void efs_rdma_message_place(struct efs_rdma_conn *rc, uint32_t h, void *b, uint32_t n) { (void)rc; (void)h; (void)b; (void)n; abort(); }
const void *efs_rdma_message_placed(struct efs_rdma_conn *rc, uint32_t *n) { (void)rc; (void)n; abort(); }
void *efs_rdma_message_take(struct efs_rdma_conn *rc) { (void)rc; abort(); }
int efs_rdma_message_poll_ms(struct efs_rdma_conn *rc) { (void)rc; abort(); }
uint32_t efs_rdma_qpn(struct efs_rdma_conn *rc) { (void)rc; abort(); }
int efs_rdma_trace_on(void) { return 0; }
void efs_telemetry_log(int critical, const char *fmt, ...) { (void)critical; (void)fmt; }

/* The product deadline (thread) and its clock, as inode_rpc.c has them. */
void efs_client_rpc_set_deadline_ms(uint64_t mono_ms) { efs_net_set_deadline_ms(mono_ms); }
uint64_t efs_client_rpc_deadline_ms(void) { return efs_net_deadline_ms(); }
int efs_client_rpc_past_deadline(void)
{
    uint64_t d = efs_net_deadline_ms();
    return d && efs_wait_now_ms() >= d;
}

/* The peer: connection k reads one request; k below silent_n stays silent
 * until the client drops it, the others answer OK. */
static int lfd;
static uint16_t port;
static unsigned silent_n;
struct conn_arg { int fd; unsigned idx; };
static void *peer(void *p)
{
    struct conn_arg *a = p;
    uint8_t t = 0;
    void *pl = NULL;
    uint32_t pn = 0;
    if (efs_recv_msg(a->fd, &t, &pl, &pn) == 0)
        free(pl);
    if (a->idx < silent_n) {
        char b;
        while (read(a->fd, &b, 1) > 0)
            ;
    } else {
        struct efs_msg_inode_reply rep;
        memset(&rep, 0, sizeof rep);
        rep.status = EFS_INODE_RPC_OK;
        assert(efs_send_msg(a->fd, EFS_MSG_INODE_SETATTR_REPLY, &rep, sizeof rep) == 0);
    }
    close(a->fd);
    free(a);
    return NULL;
}
static void *listener(void *p)
{
    (void)p;
    unsigned idx = 0;
    for (;;) {
        int fd = accept(lfd, NULL, NULL);
        if (fd < 0)
            return NULL;
        struct conn_arg *a = malloc(sizeof *a);
        a->fd = fd;
        a->idx = idx++;
        pthread_t t;
        assert(pthread_create(&t, NULL, peer, a) == 0);
        pthread_detach(t);
    }
}

/* The sliced send: one TCP connection per copy, dropped (destroyed) on any
 * failure, as the pool does. */
static unsigned sends;
static uint64_t sent_at[8], sent_seq[8];
static int rpc_send_recv_admitted(uint32_t shard, const struct efs_opid *id, uint8_t type,
    const void *req, uint32_t req_len, uint8_t expect, void *reply, uint32_t reply_len,
    uint32_t cap, uint32_t *copied)
{
    (void)shard; (void)expect; (void)cap; (void)copied;
    assert(sends < 8);
    sent_at[sends] = efs_wait_now_ms();
    sent_seq[sends] = id->seq;
    sends++;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons(port);
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (fd < 0 || connect(fd, (struct sockaddr *)&a, sizeof a) != 0) {
        if (fd >= 0)
            close(fd);
        return EFS_ERR_NET;
    }
    struct efs_conn *c = efs_conn_wrap_tcp(fd, 0);
    if (!c) {
        close(fd);
        return EFS_ERR_NET;
    }
    int rc = efs_conn_send_msg(c, type, req, req_len);
    uint8_t rt = 0;
    void *pl = NULL;
    uint32_t pn = 0;
    if (rc == 0)
        rc = efs_conn_recv_msg(c, &rt, &pl, &pn);
    if (rc != 0) {
        efs_conn_destroy(c);
        /* As the retry-stop of the product: a receive that ended at the deadline is BUSY. */
        return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_ERR_NET;
    }
    memcpy(reply, pl, pn < reply_len ? pn : reply_len);
    free(pl);
    efs_conn_destroy(c);
    return EFS_OK;
}
''' + r'''
static int efs_client_rpc_getattr_permissions(efs_export_id_t e, efs_ino_t i, struct efs_inode *o)
{ (void)e; (void)i; (void)o; return EFS_ERR_NET; }
static void vic_mut(efs_ino_t i) { (void)i; }
static void vic_note(const struct efs_inode *i) { (void)i; }
static __thread int rpc_tl_busy_to_caller;
struct rpc_busy_skip { efs_node_id_t nid; uint64_t refused; };
static __thread struct { unsigned run; efs_node_id_t nid; struct rpc_busy_skip gone; } rpc_busy_call; /* K395 */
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
    sends = 0;
    began = efs_wait_now_ms();
    efs_client_rpc_set_deadline_ms(began + EFS_WAIT_B_MS);
    return efs_client_rpc_setattr(1, 42, EFS_SETATTR_SIZE, 0, 0, 0, 4096, 0, 0, 0, 0, NULL, NULL);
}
int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0); /* the arm lines survive an assertion abort */
    lfd = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    assert(lfd >= 0 && bind(lfd, (struct sockaddr *)&a, sizeof a) == 0 && listen(lfd, 16) == 0);
    socklen_t al = sizeof a;
    assert(getsockname(lfd, (struct sockaddr *)&a, &al) == 0);
    port = ntohs(a.sin_port);
    pthread_t lt;
    assert(pthread_create(&lt, NULL, listener, NULL) == 0);

    /* Arm b: first copy silent, second answered: one id, two sends, success. */
    silent_n = 1;
    int rc = truncate_once();
    uint64_t took = efs_wait_now_ms() - began;
    printf("b silent 8 s then answered: rc=%d sends=%u ids=%llu/%llu gap=%llu\n", rc, sends,
           (unsigned long long)sent_seq[0], (unsigned long long)sent_seq[sends > 1],
           (unsigned long long)(sends > 1 ? sent_at[1] - sent_at[0] : 0));
    assert(rc == EFS_OK && sends == 2 && sent_seq[0] == sent_seq[1]);
    assert(sent_at[1] - sent_at[0] >= 7500 && sent_at[1] - sent_at[0] <= 9000);
    assert(took < 10000);

    /* Arm c: every copy silent: four sends under one id, the end at 30 s. */
    silent_n = 1000;
    rc = truncate_once();
    took = efs_wait_now_ms() - began;
    printf("c silent for ever: rc=%d sends=%u ms=%llu\n", rc, sends, (unsigned long long)took);
    assert(rc == EFS_ERR_BUSY && sends == 4);
    for (unsigned i = 0; i < sends; i++) {
        assert(sent_seq[i] == sent_seq[0]);
        int64_t d = (int64_t)(sent_at[i] - sent_at[0]) - (int64_t)(8000u * i);
        assert(d > -500 && d < 500);
    }
    assert(took >= 29500 && took <= 31000);
    puts("K510 truncate wire: silent copy cut at 8 s and resent under its id over a socket; end at 30 s with EBUSY PASS");
    return 0;
}
'''
flags = ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
         '-I' + str(root / 'include'), '-I' + str(root / 'src/common'),
         '-I' + str(root / 'src/client'),
         '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
objs = ['src/common/network.c', 'src/common/protocol.c', 'src/client/progress.c', 'src/wire/wire.c']
with tempfile.TemporaryDirectory(prefix='efs-k510-wire-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'test')
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run(cc + cflags() + flags + [str(p)] + [str(root / o) for o in objs] +
                   [gc, '-pthread', '-lm', '-o', exe], check=True)
    r = subprocess.run(wrap() + [exe], timeout=120, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    sys.stdout.write(r.stdout)
    assert r.returncode == 0, 'the unit failed (see above)'
    # One outcome line: the silent-for-ever truncate. The answered copy prints none.
    assert r.stdout.count('outcome unknown') == 1, r.stdout
