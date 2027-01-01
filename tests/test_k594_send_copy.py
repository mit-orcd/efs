#!/usr/bin/env python3
"""K594: an outgoing RDMA payload is not copied into the send slot, and its source is not touched before the send ends.

The real send functions of rdma.c and the real reply intake of protocol.c run over a fake NIC. The fake reads each
scatter entry on its own thread, only when the completion is due, as DMA may; the only order it has with the caller
is post -> read -> completion. A chain may post a prefix, and only its signaled tail reports success.
Built and run under ASan+UBSan and under TSan."""
from pathlib import Path
import re, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
rdma = (root / 'src/common/rdma.c').read_text()
proto = (root / 'src/common/protocol.c').read_text()


def function(src, name):
    a = src.index(name)
    return src[a:src.index('\n}', a) + 2]


def span(a, b):
    i = rdma.index(a)
    return rdma[i:rdma.index(b, i)]


def define(name):
    return re.search(r'^#define %s\b(?:.*\\\n)*.*$' % name, rdma, re.M).group(0)


held = 'int efs_rdma_send_held(' in rdma
# The abandoned-send arm models destroy as "the card reads nothing afterwards"; that holds because the QP goes first.
upload = (root / 'src/server/put_upload.c').read_text()
a = upload.index('    uint8_t checksum[EFS_SUM_SIZE];')
b = upload.index('return EFS_ERR_PROTO;', a) + len('return EFS_ERR_PROTO;')
member = upload[a:b]
destroy = function(rdma, 'void efs_rdma_conn_destroy(')
assert 'int e = ibv_destroy_qp(rc->qp);' in rdma and destroy.index('qp_destroy(rc)') < destroy.index('pthread_mutex_lock'), 'destroy no longer ends the QP first'
code = r'''
#include "efs/protocol.h"
#include "efs/checksum.h"
#include "efs/put_upload.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/rdma_message.h"
#include "efs/wire.h"
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* ---- fake verbs ---- */
enum { IBV_WC_SUCCESS, IBV_WC_ERR };
enum { IBV_WR_SEND, IBV_SEND_SIGNALED = 2, IBV_SEND_INLINE = 8, IBV_ACCESS_LOCAL_WRITE = 1 };
struct ibv_pd { int x; }; struct ibv_cq { int x; }; struct ibv_qp { unsigned qp_num; };
struct ibv_mr { uint32_t lkey; char *addr; size_t len; };
struct ibv_sge { uint64_t addr; uint32_t length, lkey; };
struct ibv_send_wr { uint64_t wr_id; struct ibv_send_wr *next; struct ibv_sge *sg_list; int num_sge, opcode, send_flags; };
struct ibv_wc { uint64_t wr_id; int status; };
struct efs_rdma_dev { char name[8]; struct ibv_pd *pd; };
static struct efs_rdma_dev g_devs[4];

static pthread_t sender;
static int reg_in_sender, reg_refuse, reg_refused;
static struct ibv_mr *ibv_reg_mr(struct ibv_pd *pd, void *a, size_t n, int f)
{ if (pthread_equal(pthread_self(), sender)) reg_in_sender = 1;
  (void)pd; (void)f; if (__atomic_load_n(&reg_refuse, __ATOMIC_RELAXED)) { __atomic_add_fetch(&reg_refused, 1, __ATOMIC_RELEASE); return NULL; }
  struct ibv_mr *m = calloc(1, sizeof *m); m->lkey = 1; m->addr = a; m->len = n; return m; }
static const char *ibv_wc_status_str(int s) { (void)s; return "fake"; }

#define SRC_BYTES 65536u
static uint8_t *slab;                     /* a registered source region, heap so that a late read of it is caught */
static struct { uint64_t id; struct ibv_sge sge[2]; int n, signaled; } wr[64];
static struct ibv_wc wc[64];
static unsigned posted, done;             /* post -> NIC (release/acquire); NIC -> poll (release/acquire) */
static unsigned nic_limit, calls, completions;
static int reject_tail, qp_dead, nic_fails, changed;
static uint8_t wire[200000]; static size_t wire_n;
static uint64_t referenced;               /* payload bytes a posted scatter entry reads straight from the source */

static int ibv_post_send(struct ibv_qp *q, struct ibv_send_wr *w, struct ibv_send_wr **bad)
{
    (void)q;
    ++calls;
    for (; w; w = w->next) {
        unsigned k = __atomic_load_n(&posted, __ATOMIC_RELAXED);
        if (reject_tail && k == 1) { *bad = w; return ENOMEM; }
        assert(k < 64 && w->num_sge <= 2);
        wr[k].id = w->wr_id; wr[k].n = w->num_sge;
        wr[k].signaled = !!(w->send_flags & IBV_SEND_SIGNALED);
        for (int i = 0; i < w->num_sge; i++) {
            wr[k].sge[i] = w->sg_list[i];
            uintptr_t a = w->sg_list[i].addr;
            if (a >= (uintptr_t)slab && a < (uintptr_t)slab + 4 * SRC_BYTES) referenced += w->sg_list[i].length;
        }
        __atomic_store_n(&posted, k + 1, __ATOMIC_RELEASE);
    }
    return 0;
}
static void *nic(void *arg)
{
    (void)arg;
    for (;;) {
        /* relaxed: the go signal must not order the caller's later writes before the read */
        if (done >= __atomic_load_n(&nic_limit, __ATOMIC_RELAXED) || __atomic_load_n(&posted, __ATOMIC_ACQUIRE) == done) {
            usleep(50); continue; }
        unsigned k = done;
        (void)__atomic_load_n(&changed, __ATOMIC_ACQUIRE); /* orders the "changed" arm's deliberate write */
        int dead = nic_fails || __atomic_load_n(&qp_dead, __ATOMIC_ACQUIRE); /* a dead QP reads nothing */
        for (int i = 0; !dead && i < wr[k].n; i++) {
            assert(wr[k].sge[i].length <= sizeof(wire) - wire_n);
            memcpy(wire + wire_n, (void *)(uintptr_t)wr[k].sge[i].addr, wr[k].sge[i].length);
            wire_n += wr[k].sge[i].length;
        }
        wc[k].wr_id = wr[k].id; wc[k].status = dead ? IBV_WC_ERR : IBV_WC_SUCCESS;
        __atomic_store_n(&done, k + 1, __ATOMIC_RELEASE);
    }
    return NULL;
}
static void nic_start(void) { __atomic_store_n(&nic_limit, UINT_MAX, __ATOMIC_RELAXED); }
static void nic_until(unsigned count)
{
    assert(count <= __atomic_load_n(&posted, __ATOMIC_ACQUIRE));
    __atomic_store_n(&nic_limit, count, __ATOMIC_RELAXED);
    while (__atomic_load_n(&done, __ATOMIC_ACQUIRE) < count) usleep(50);
}
static int ibv_poll_cq(struct ibv_cq *q, int n, struct ibv_wc *out)
{
    static unsigned polled;
    (void)q; unsigned d = __atomic_load_n(&done, __ATOMIC_ACQUIRE); int k = 0;
    while (k < n && polled < d) {
        if (wr[polled].signaled || wc[polled].status != IBV_WC_SUCCESS) out[k++] = wc[polled];
        ++polled;
    }
    completions += k;
    return k;
}
static void nic_drain(void)               /* let every posted WR finish */
{
    nic_start();
    while (__atomic_load_n(&done, __ATOMIC_ACQUIRE) != __atomic_load_n(&posted, __ATOMIC_ACQUIRE)) usleep(50);
}
static int qp_fail;
static int ibv_destroy_qp(struct ibv_qp *q)
{ (void)q; if (qp_fail) return EBUSY; __atomic_store_n(&qp_dead, 1, __ATOMIC_RELEASE); return 0; }

#include <sys/mman.h>
#define EFS_RDMA_SMALL_SEND 512u
#define EFS_RDMA_NSEND EFS_WRITE_PIPELINE
''' + define('EFS_RDMA_SEND_WAIT_US') + '\n' + define('SEND_WRID_POOL') + '\n#define EFS_RDMA_PEND_RING 128\n' + \
    function(rdma, 'struct efs_rdma_conn {') + ';\n' + r'''
#define OWNER_ADD(f, n) ((f) += (uint64_t)(n))
static int logged;
#define efs_telemetry_log(...) (__atomic_add_fetch(&logged, 1, __ATOMIC_RELAXED))
int efs_net_remaining_ms(int cap) { return cap; }
static int64_t now_us(void) { static int64_t t; return ++t; }
static void rdma_memcheck_send(const void *b, uint32_t n) { (void)b; (void)n; }
static void send_fail_dump(struct efs_rdma_conn *rc, uint8_t t, const char *why) { (void)rc; (void)t; (void)why; }
''' + span('#define ZC_MAX_REGIONS', '/* Conn registry:') + function(rdma, 'static void qp_destroy(') + function(rdma, 'static int reap_sends(') + \
    function(rdma, 'static int send_buf_prepare(') + function(rdma, 'static int send_buf_pick(') + \
    function(rdma, 'static int post_send(') + r'''
static int message_progress(struct efs_rdma_conn *rc, unsigned frames) { (void)frames; return rc->broken ? -1 : reap_sends(rc); }
/* The completion arrives only while the sender waits. */
static int message_pause(struct efs_rdma_conn *rc, int64_t end) { (void)rc; (void)end; nic_start(); usleep(100); return 0; }
''' + span('int efs_rdma_send_quiesce(', '/* ---------------- recv path') + r'''
/* ---- reply intake ---- */
static uint8_t reply_frame[6];
int efs_rdma_message_wait(struct efs_rdma_conn *c, int ms) { (void)c; (void)ms; return EFS_OK; }
void *efs_rdma_message_frame(struct efs_rdma_conn *c, uint32_t *n, void **p) { (void)c; *p=reply_frame+5; *n = 6; return reply_frame; }
void efs_rdma_message_release(struct efs_rdma_conn *c) { (void)c; }
''' + function(proto, 'static int conn_rdma_frame(') + r'''

static int member_check(const uint8_t *body, struct efs_put_ticket ticket, uint32_t fi)
{
''' + member.replace('body+EFS_PUT_UPLOAD_HEADER_LEN', 'body') + r'''
    return EFS_OK;
}

static struct efs_rdma_conn rc;
static struct ibv_qp qp; static struct ibv_cq cq; static struct ibv_pd pd;
static uint8_t slots[EFS_RDMA_NSEND][86016];
static uint8_t *slot_ptr[EFS_RDMA_NSEND];
static void setup(void)
{
    memset(&rc, 0, sizeof rc);
    g_devs[0].pd = &pd; rc.dev = &g_devs[0]; rc.qp = &qp; rc.send_cq = &cq;
    for (int i = 0; i < EFS_RDMA_NSEND; i++) slot_ptr[i] = slots[i];
    static struct ibv_mr small = {.lkey=1}; rc.mr=&small;
    rc.send_bufs = slot_ptr; rc.bufsz = rc.max_frame = sizeof slots[0]; rc.nrecv = 6;
    rc.max_inline = 256; rc.messages.logical_cap = 1u << 20; rc.reserved = -1; rc.zc_ok = 1;
    assert(!efs_rmsg_credit_init(&rc.credits, 6, 6));
    assert(!efs_rdma_zc_region_add(slab, 4 * SRC_BYTES));
    sender = pthread_self(); /* registration pins 32 MiB: never on a thread that sends */
    while (!zc_mr(rc.dev, slab, 1)) usleep(50);
    if (reg_in_sender) { fprintf(stderr, "registration ran on the sending thread\n"); exit(1); }
}
static uint8_t hdr[168];
static int put_send(const uint8_t *src)
{
    for (unsigned i = 0; i < sizeof hdr; i++) hdr[i] = (uint8_t)(i + 1);
''' + ('    return efs_rdma_send_held(&rc, 7, hdr, sizeof hdr, src, SRC_BYTES);' if held else
       '    return efs_rdma_send_frame(&rc, 7, hdr, sizeof hdr, src, SRC_BYTES);') + r'''
}
static void check_chain(const char *arm, const uint8_t *orig)
{
    /* The large-slot allocator prefers mapped buffers, which need not be adjacent. */
    enum { A = 2, B = EFS_RDMA_NSEND - 2 };
    static struct ibv_mr mr = {.lkey=1};
    rc.send_mrs[A] = rc.send_mrs[B] = &mr;
    rc.reposted_data = 1;
    reject_tail = !strcmp(arm, "partial-chain");
    nic_fails = !strcmp(arm, "prefix-error");
    memcpy(slab + SRC_BYTES, orig, SRC_BYTES);
    int result = efs_rdma_send_held(&rc, 7, NULL, 0, slab, 2 * SRC_BYTES);
    assert(calls == 1 && !referenced && !efs_rdma_send_open(&rc));
    assert(!wr[0].signaled && !wr[0].id && rc.send_busy[A]);
    if (reject_tail) {
        /* The NIC owns the prefix but can never report a successful tail. */
        assert(result != EFS_OK && rc.broken && posted == 1);
        assert(efs_rdma_send_frame(&rc, 7, NULL, 0, NULL, 0) != EFS_OK && calls == 1);
        assert(rc.send_busy[A]);
        qp_destroy(&rc);
        nic_drain();
        assert(!wire_n);
        return;
    }
    assert(result == EFS_OK && posted == 2 && rc.n_posted == 2);
    assert(rc.post_calls == 1 && rc.multi_posts == 1 && rc.multi_wr == 2);
    assert(rc.send_busy[B] && wr[1].signaled && wr[1].id == ((UINT64_C(1) << A) | (UINT64_C(1) << B)));
    memset(slab, 0xee, 2 * SRC_BYTES); /* segmented fallback already copied the source */
    nic_until(1);
    if (nic_fails) {
        assert(reap_sends(&rc) != EFS_OK && rc.broken && completions == 1 && !rc.n_reaped);
        qp_destroy(&rc);
        nic_drain();
        return;
    }
    assert(!reap_sends(&rc) && !completions && !rc.n_reaped && rc.send_busy[A] && rc.send_busy[B]);
    /* A held singleton after this chain still needs its own completion. */
    assert(!put_send(slab) && posted == 3 && wr[2].signaled && efs_rdma_send_open(&rc));
    nic_until(2);
    assert(!reap_sends(&rc) && completions == 1 && rc.n_reaped == 2 && efs_rdma_send_open(&rc));
    assert(!rc.send_busy[A] && !rc.send_busy[B]);
    nic_drain();

    struct efs_rmsg_rx rx;
    struct efs_rmsg_budget budget = {.limit = 1u << 20};
    assert(!efs_rmsg_rx_init(&rx, &budget, budget.limit, rc.max_frame, rc.messages.logical_cap, 1));
    size_t off = 0;
    for (int i = 0; i < 2; ++i) {
        struct efs_rmsg_header h;
        unsigned len = wr[i].sge[0].length;
        assert(wr[i].n == 1 && off + len <= wire_n);
        assert(!efs_rmsg_decode(&h, wire + off, len));
        assert(!!(h.flags & EFS_RMSG_RETURN) == (i == 0) && h.returned_low == (i == 0));
        assert(efs_rmsg_rx_feed(&rx, wire + off, len) == i);
        off += len;
    }
    const struct efs_rmsg_view *v = efs_rmsg_rx_peek(&rx);
    assert(off + EFS_RMSG_ENVELOPE + 5 + sizeof(hdr) + SRC_BYTES == wire_n);
    assert(v && v->len == 5 + 2 * SRC_BYTES && v->frame[4] == 7);
    assert(!memcmp(v->payload, orig, SRC_BYTES) && !memcmp(v->payload + SRC_BYTES, orig, SRC_BYTES));
    efs_rmsg_rx_destroy(&rx);
    assert(!efs_rdma_send_quiesce(&rc) && !efs_rdma_send_open(&rc));
    assert(completions == 2 && rc.n_reaped == 3 && rc.n_posted == 3);
}
int main(int argc, char **argv)
{
    (void)argc;
    slab = malloc(4 * SRC_BYTES); assert(slab); setup();
    static uint8_t orig[SRC_BYTES];
    for (unsigned i = 0; i < SRC_BYTES; i++) orig[i] = slab[i] = (uint8_t)(i * 131u + 3);
    pthread_t t; assert(!pthread_create(&t, NULL, nic, NULL));
    struct efs_conn c = {0}; c.rc = &rc; c.recv_timeout_ms = 100;
    uint8_t type = 0; const uint8_t *p = NULL; uint32_t n = 0;
    assert(!efs_wire_frame_header(8, 1, reply_frame));

    if (!strcmp(argv[1], "put-copies")) {
        assert(!put_send(slab));
        unsigned long long copied = SRC_BYTES - (unsigned long long)referenced;
        if (copied) { fprintf(stderr, "PUT fragment: %llu payload bytes copied into the send slot, want 0\n", copied); return 1; }
    } else if (!strcmp(argv[1], "get-copies")) {
        uint32_t need = 1 + 32 + SRC_BYTES;
        assert(!efs_rdma_send_buf(&rc, rc.max_frame)); /* more than one segment: no slot */
        uint8_t *b = efs_rdma_send_buf(&rc, need);
        if (!b) { fprintf(stderr, "GET reply: no send slot to fill, so the reply is assembled elsewhere and copied\n"); return 1; }
        memset(b, 0, 33); memcpy(b + 33, orig, SRC_BYTES);
        assert(!efs_rdma_send_commit(&rc, b, 9, need));
        assert(posted == 1 && (uint8_t *)(uintptr_t)wr[0].sge[0].addr + EFS_RMSG_ENVELOPE + 5 == b);
        nic_drain();
        assert(wire_n == EFS_RMSG_ENVELOPE + 5 + need && !memcmp(wire + wire_n - SRC_BYTES, orig, SRC_BYTES));
        assert(!efs_rdma_send_quiesce(&rc) && !rc.broken);
    } else if (!strcmp(argv[1], "lifetime")) {
        /* The reply is offered before our completion; the caller changes and frees its buffer once it has it. */
        assert(!put_send(slab));
        assert(!conn_rdma_frame(&c, &type, &p, &n));
        memset(slab, 0xee, SRC_BYTES); free(slab);
        nic_drain();
        if (wire_n < SRC_BYTES || memcmp(wire + wire_n - SRC_BYTES, orig, SRC_BYTES)) {
            fprintf(stderr, "lifetime: the receiver got bytes written after the reply was handed over\n"); return 1; }
    } else if (!strcmp(argv[1], "abandon")) {
        /* No reply: the connection is given up (deadline, cut, broken), then the buffer is reused. */
        assert(!put_send(slab));
        ibv_destroy_qp(&qp);
        memset(slab, 0xee, SRC_BYTES); free(slab);
        nic_drain();
    } else if (!strcmp(argv[1], "changed")) {
        /* Bytes changed under an open send: the member's checksum check refuses them. */
        struct efs_put_ticket ticket = {0}; ticket.fragment_len = SRC_BYTES;
        efs_sum(orig, SRC_BYTES, ticket.checksums[0]);
        assert(!put_send(slab) && referenced == SRC_BYTES);
        memset(slab, 0xee, SRC_BYTES);
        __atomic_store_n(&changed, 1, __ATOMIC_RELEASE);
        nic_drain();
        assert(member_check(orig, ticket, 0) == EFS_OK);
        assert(member_check(wire + wire_n - SRC_BYTES, ticket, 0) == EFS_ERR_PROTO);
    } else if (!strcmp(argv[1], "destroy-fails")) {
        qp_fail = 1;
        qp_destroy(&rc);
        assert(!put_send(slab));
        if (referenced) { fprintf(stderr, "destroy failed, yet the next send still reads the source\n"); return 1; }
        assert(__atomic_load_n(&logged, __ATOMIC_ACQUIRE) == 1);
        qp_destroy(&rc);
        assert(__atomic_load_n(&logged, __ATOMIC_ACQUIRE) == 1);
    } else if (!strcmp(argv[1], "refused")) {
        static uint8_t two[2][SRC_BYTES];
        __atomic_store_n(&reg_refuse, 1, __ATOMIC_RELAXED);
        for (int i = 0; i < 2; i++) {
            assert(!efs_rdma_zc_region_add(two[i], SRC_BYTES));
            assert(!zc_mr(rc.dev, two[i], 1));
            while (__atomic_load_n(&reg_refused, __ATOMIC_ACQUIRE) <= i) usleep(50);
        }
        usleep(20000); /* the second thread's line, if any, follows its refusal */
        int lines = __atomic_load_n(&logged, __ATOMIC_ACQUIRE);
        if (lines != 1) { fprintf(stderr, "registration refused for two slabs: %d log lines, want 1\n", lines); return 1; }
    } else if (!strcmp(argv[1], "segmented") || !strcmp(argv[1], "partial-chain") || !strcmp(argv[1], "prefix-error")) {
        check_chain(argv[1], orig);
    } else { /* A send that ends in error hands over no reply. */
        nic_fails = 1;
        assert(!put_send(slab));
        nic_drain();
        assert(wc[done - 1].status == IBV_WC_ERR); /* the failed completion did arrive */
''' + (r'''        if (!conn_rdma_frame(&c, &type, &p, &n)) {
            fprintf(stderr, "failed-send: a reply was handed over although the send failed\n"); return 1; }
''' if held else '') + r'''    }
    return 0;
}
'''

failed, missing = [], []
with tempfile.TemporaryDirectory(prefix='efs-k594-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    probe = Path(d) / 'probe.c'
    probe.write_text('int main(void){return 0;}\n')
    for san in ('address,undefined', 'thread'):
        r = subprocess.run(['cc', '-fsanitize=' + san, str(probe), '-o', str(probe) + 'x'], capture_output=True, text=True)
        if r.returncode == 0:
            r = subprocess.run([str(probe) + 'x'], capture_output=True, text=True, timeout=30)
        if r.returncode:
            missing.append('-fsanitize=%s does not work here (%s)' % (san, (r.stderr.strip().splitlines() or ['rc %d' % r.returncode])[-1]))
            continue
        exe = str(p.with_suffix('')) + '-' + san[0]
        subprocess.run(['cc', '-std=gnu11', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                        '-fsanitize=' + san, '-I' + str(root / 'include'), str(p), str(root / 'src/wire/wire.c'),
                        str(root / 'src/common/rdma_message.c'), *[str(root / f) for f in (
                            'src/common/checksum.c', 'deps/blake3/blake3.c', 'deps/blake3/blake3_dispatch.c',
                            'deps/blake3/blake3_portable.c')], '-I' + str(root / 'deps/blake3'), '-DBLAKE3_NO_SSE2',
                        '-DBLAKE3_NO_SSE41', '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512', '-DBLAKE3_USE_NEON=0',
                        '-pthread', '-o', exe], check=True)
        failed += [san + ':' + m for m in ('put-copies', 'get-copies', 'lifetime', 'abandon', 'segmented',
                                            'partial-chain', 'prefix-error', 'failed-send', 'changed', 'destroy-fails', 'refused')
                   if subprocess.run([exe, m], timeout=20).returncode]
if failed:
    sys.exit('K594 FAIL: ' + ', '.join(failed))
if missing:
    print('NOTRUN: ' + '; '.join(missing))
    sys.exit(0)
print('K594: PUT and GET source lifetime, chained sends, tail completions and partial failures (ASan, TSan) PASS')
