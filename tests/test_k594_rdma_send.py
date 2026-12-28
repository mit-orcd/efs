#!/usr/bin/env python3
"""K594: an outgoing RDMA payload is not copied into the send slot, and its source is not touched before the send ends.

The real send functions of rdma.c and the real reply intake of protocol.c run over a fake NIC. The fake reads each
scatter entry only when the completion is delivered, as DMA may."""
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
code = r'''
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/rdma_message.h"
#include "efs/wire.h"
#include <assert.h>
#include <limits.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

static struct ibv_mr *ibv_reg_mr(struct ibv_pd *pd, void *a, size_t n, int f)
{ (void)pd; (void)f; struct ibv_mr *m = calloc(1, sizeof *m); m->lkey = 1; m->addr = a; m->len = n; return m; }
static const char *ibv_wc_status_str(int s) { (void)s; return "fake"; }

#define SRC_BYTES 65536u
static uint8_t slab[4 * SRC_BYTES];
static struct { uint64_t id; struct ibv_sge sge[2]; int n; } wr[64];
static struct ibv_wc wc[64];
static int nwr, ncq, nic_fails, completions;
static uint8_t wire[200000]; static size_t wire_n;
static uint64_t referenced;              /* payload bytes a posted scatter entry reads straight from the source */

static int ibv_post_send(struct ibv_qp *q, struct ibv_send_wr *w, struct ibv_send_wr **bad)
{
    (void)q; (void)bad; assert(nwr < 64 && w->num_sge <= 2);
    wr[nwr].id = w->wr_id; wr[nwr].n = w->num_sge;
    for (int i = 0; i < w->num_sge; i++) {
        wr[nwr].sge[i] = w->sg_list[i];
        uint8_t *a = (uint8_t *)(uintptr_t)w->sg_list[i].addr;
        if (a >= slab && a < slab + sizeof slab) referenced += w->sg_list[i].length;
    }
    nwr++; return 0;
}
static void nic_complete(void)
{
    for (int k = 0; k < nwr; k++) {
        if (!nic_fails)
            for (int i = 0; i < wr[k].n; i++) {
                memcpy(wire + wire_n, (void *)(uintptr_t)wr[k].sge[i].addr, wr[k].sge[i].length);
                wire_n += wr[k].sge[i].length;
            }
        wc[ncq].wr_id = wr[k].id; wc[ncq].status = nic_fails ? IBV_WC_ERR : IBV_WC_SUCCESS; ncq++; completions++;
    }
    nwr = 0;
}
static int ibv_poll_cq(struct ibv_cq *q, int n, struct ibv_wc *out)
{ (void)q; int k = ncq < n ? ncq : n; memcpy(out, wc, (size_t)k * sizeof *out); ncq -= k; memmove(wc, wc + k, (size_t)ncq * sizeof *wc); return k; }

#define EFS_RDMA_NSEND EFS_WRITE_PIPELINE
''' + define('EFS_RDMA_SEND_WAIT_US') + '\n' + define('SEND_WRID_POOL') + '\n#define EFS_RDMA_PEND_RING 128\n' + \
    function(rdma, 'struct efs_rdma_conn {') + ';\n' + r'''
#define OWNER_ADD(f, n) ((f) += (uint64_t)(n))
#define efs_telemetry_log(...) ((void)0)
int efs_net_remaining_ms(int cap) { return cap; }
static int64_t now_us(void) { static int64_t t; return ++t; }
static void rdma_memcheck_send(const void *b, uint32_t n) { (void)b; (void)n; }
static void send_fail_dump(struct efs_rdma_conn *rc, uint8_t t, const char *why) { (void)rc; (void)t; (void)why; }
''' + span('#define ZC_MAX_REGIONS', '/* Conn registry:') + function(rdma, 'static int reap_sends(') + \
    function(rdma, 'static int send_buf_prepare(') + function(rdma, 'static int send_buf_pick(') + \
    function(rdma, 'static int post_send(') + r'''
static int message_progress(struct efs_rdma_conn *rc, unsigned frames) { (void)frames; return rc->broken ? -1 : reap_sends(rc); }
/* The completion arrives only while the sender waits. */
static int message_pause(struct efs_rdma_conn *rc, int64_t end) { (void)rc; (void)end; nic_complete(); return 0; }
''' + span('int efs_rdma_send_quiesce(', '/* ---------------- recv path') + r'''
/* ---- reply intake ---- */
static uint8_t reply_frame[6];
int efs_rdma_message_wait(struct efs_rdma_conn *c, int ms) { (void)c; (void)ms; return EFS_OK; }
void *efs_rdma_message_frame(struct efs_rdma_conn *c, uint32_t *n) { (void)c; *n = 6; return reply_frame; }
void efs_rdma_message_release(struct efs_rdma_conn *c) { (void)c; }
''' + function(proto, 'static int conn_rdma_frame(') + r'''

static struct efs_rdma_conn rc;
static struct ibv_qp qp; static struct ibv_cq cq; static struct ibv_pd pd;
static uint8_t slots[EFS_RDMA_NSEND][86016];
static uint8_t *slot_ptr[EFS_RDMA_NSEND];
static void setup(void)
{
    memset(&rc, 0, sizeof rc);
    g_devs[0].pd = &pd; rc.dev = &g_devs[0]; rc.qp = &qp; rc.send_cq = &cq;
    for (int i = 0; i < EFS_RDMA_NSEND; i++) slot_ptr[i] = slots[i];
    rc.send_bufs = slot_ptr; rc.bufsz = rc.max_frame = sizeof slots[0]; rc.nrecv = 6;
    rc.max_inline = 256; rc.messages.logical_cap = 1u << 20;
    assert(!efs_rmsg_credit_init(&rc.credits, 6, 6));
    assert(!efs_rdma_zc_region_add(slab, sizeof slab));
}
static uint8_t hdr[168];
static int put_send(const uint8_t *src)
{
    for (unsigned i = 0; i < sizeof hdr; i++) hdr[i] = (uint8_t)(i + 1);
''' + ('    return efs_rdma_send_held(&rc, 7, hdr, sizeof hdr, src, SRC_BYTES);' if held else
       '    return efs_rdma_send_frame(&rc, 7, hdr, sizeof hdr, src, SRC_BYTES);') + r'''
}
int main(int argc, char **argv)
{
    (void)argc; setup();
    static uint8_t orig[SRC_BYTES];
    for (unsigned i = 0; i < SRC_BYTES; i++) orig[i] = slab[i] = (uint8_t)(i * 131u + 3);

    if (!strcmp(argv[1], "put-copies")) {
        assert(!put_send(slab));
        unsigned long long copied = SRC_BYTES - (unsigned long long)referenced;
        if (copied) { fprintf(stderr, "PUT fragment: %llu payload bytes copied into the send slot, want 0\n", copied); return 1; }
    } else if (!strcmp(argv[1], "get-copies")) {
        uint32_t need = 1 + 32 + SRC_BYTES;
        uint8_t *b = efs_rdma_send_buf(&rc, need);
        if (!b) { fprintf(stderr, "GET reply: no send slot to fill, so the reply is assembled elsewhere and copied\n"); return 1; }
        memset(b, 0, 33); memcpy(b + 33, orig, SRC_BYTES);
        assert(!efs_rdma_send_commit(&rc, b, 9, need));
        assert(nwr == 1 && (uint8_t *)(uintptr_t)wr[0].sge[0].addr + EFS_RMSG_ENVELOPE + 5 == b);
        nic_complete();
        assert(wire_n == EFS_RMSG_ENVELOPE + 5 + need && !memcmp(wire + wire_n - SRC_BYTES, orig, SRC_BYTES));
        assert(!efs_rdma_send_quiesce(&rc) && !rc.broken);
    } else { /* lifetime: the reply is offered before our completion; the caller reuses its buffer once it has it */
        struct efs_conn c = {0}; c.rc = &rc; c.recv_timeout_ms = 100;
        uint8_t type = 0; const uint8_t *p = NULL; uint32_t n = 0;
        assert(!efs_wire_frame_header(8, 1, reply_frame));
        assert(!put_send(slab));
        assert(!conn_rdma_frame(&c, &type, &p, &n));
        memset(slab, 0xee, SRC_BYTES);
        nic_complete();
        if (wire_n < SRC_BYTES || memcmp(wire + wire_n - SRC_BYTES, orig, SRC_BYTES)) {
            fprintf(stderr, "lifetime: the receiver got bytes written after the reply was handed over\n"); return 1; }
        /* A send that ends in error hands over no reply. */
        setup(); nic_fails = 1;
        assert(!put_send(slab + SRC_BYTES));
        if (completions && ''' + ('1' if held else '0') + r''' && !conn_rdma_frame(&c, &type, &p, &n)) {
            fprintf(stderr, "lifetime: a reply was handed over although the send failed\n"); return 1; }
    }
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k594-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    '-fsanitize=address,undefined', '-I' + str(root / 'include'), str(p),
                    str(root / 'src/wire/wire.c'), str(root / 'src/common/rdma_message.c'), '-pthread',
                    '-o', str(p.with_suffix(''))], check=True)
    failed = [m for m in ('put-copies', 'get-copies', 'lifetime')
              if subprocess.run([str(p.with_suffix('')), m], timeout=20).returncode]
if failed:
    sys.exit('K594 FAIL: ' + ', '.join(failed))
print('K594: a PUT fragment and a GET reply leave without a send-side copy; no reply is taken before its send ended PASS')
