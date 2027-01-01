#include "efs/protocol.h"
#include "efs/compact_inode.h"
#include "efs/telemetry.h"
#include "efs/wire.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include <arpa/inet.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <errno.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <unistd.h>
#include <limits.h>
#include <stddef.h>
#include <fcntl.h>

static int send_iov_run(int fd, struct iovec *iov, int niov)
{
    int i = 0;
    while (i < niov) {
        int bounded = efs_net_deadline_ms() != 0;
        if (bounded && !efs_net_remaining_ms(INT_MAX)) {
            errno = ETIMEDOUT;
            return EFS_ERR_NET;
        }
        ssize_t n;
        if (bounded) {
            struct msghdr msg;
            memset(&msg, 0, sizeof(msg));
            msg.msg_iov = &iov[i];
            msg.msg_iovlen = niov - i;
            n = sendmsg(fd, &msg, MSG_DONTWAIT);
        } else {
            n = writev(fd, &iov[i], niov - i);
        }
        if (n < 0) {
            if (errno == EINTR)
                continue;
            if (bounded && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                int remaining = efs_net_remaining_ms(INT_MAX);
                if (!remaining) {
                    errno = ETIMEDOUT;
                    return EFS_ERR_NET;
                }
                struct pollfd pfd = {.fd = fd, .events = POLLOUT};
                int ready = poll(&pfd, 1, remaining);
                if (ready > 0 || (ready < 0 && errno == EINTR))
                    continue;
                if (!ready) errno = ETIMEDOUT;
            }
            return EFS_ERR_NET;
        }
        if (n == 0)
            return EFS_ERR_NET;
        size_t left = (size_t)n;
        while (i < niov && left >= iov[i].iov_len) {
            left -= iov[i].iov_len;
            i++;
        }
        if (i < niov && left > 0) {
            iov[i].iov_base = (uint8_t *)iov[i].iov_base + left;
            iov[i].iov_len -= left;
        }
    }
    return EFS_OK;
}

static int send_iov(int fd, struct iovec *iov, int niov)
{
#ifdef __APPLE__
    /* Darwin may wait inside sendmsg despite MSG_DONTWAIT. The checked-out
     * connection is exclusive; restore its flags before returning ownership. */
    int flags = -1;
    if (efs_net_deadline_ms()) {
        flags = fcntl(fd, F_GETFL);
        if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0)
            return EFS_ERR_NET;
    }
    int rc = send_iov_run(fd, iov, niov);
    int saved = errno;
    if (flags >= 0 && fcntl(fd, F_SETFL, flags) < 0)
        return EFS_ERR_NET;
    errno = saved;
    return rc;
#else
    return send_iov_run(fd, iov, niov);
#endif
}

int efs_send_msg_parts(int fd, uint8_t type,
                       const void *part1, uint32_t part1_len,
                       const void *part2, uint32_t part2_len)
{
    uint32_t n1 = (part1_len > 0 && part1) ? part1_len : 0;
    uint32_t n2 = (part2_len > 0 && part2) ? part2_len : 0;
    uint8_t hdr[5];
    struct iovec iov[3];
    int niov = 1;
    int rc;
    if (n1 > UINT32_MAX - n2)
        return EFS_ERR_PROTO;
    rc = efs_wire_frame_header(type, n1 + n2, hdr);
    if (rc != EFS_OK)
        return rc;
    iov[0].iov_base = hdr;
    iov[0].iov_len = 5;
    if (n1) {
        iov[niov].iov_base = (void *)part1;
        iov[niov].iov_len = n1;
        niov++;
    }
    if (n2) {
        iov[niov].iov_base = (void *)part2;
        iov[niov].iov_len = n2;
        niov++;
    }
    return send_iov(fd, iov, niov);
}

/* Keep the maximum-size CREATE scratch off the stack of ordinary RPCs. */
static __attribute__((noinline)) int send_inode_msg(int fd, uint8_t type,
                                                    const void *payload, uint32_t payload_len)
{
    uint8_t wire[EFS_INODE_WIRE_MAX];
    if (efs_inode_pack(type, payload, payload_len, wire, &payload_len) != EFS_OK)
        return EFS_ERR_PROTO;
    return efs_send_msg_parts(fd, type, wire, payload_len, NULL, 0);
}

int efs_send_msg(int fd, uint8_t type, const void *payload, uint32_t payload_len)
{
    if (efs_inode_body_size(type))
        return send_inode_msg(fd, type, payload, payload_len);
    return efs_send_msg_parts(fd, type, payload, payload_len, NULL, 0);
}

int efs_recv_u8_reply(int fd, uint8_t *type, uint8_t *status)
{
    uint32_t be;
    uint32_t nlen;
    if (efs_recv_all(fd, &be, sizeof(be)) != 0)
        return EFS_ERR_NET;
    nlen = ntohl(be);
    /* nlen 2 is [type][status]. nlen 3 is a PUT reply with a path byte,
     * which a status-only reader ignores. */
    if (efs_wire_frame_check_nlen(nlen) != EFS_OK || (nlen < 2 || (nlen > 4 && nlen != 1 + EFS_PUT_REPLY_LEN)))
        return EFS_ERR_PROTO;
    uint8_t raw[1 + EFS_PUT_REPLY_LEN];
    if (efs_recv_all(fd, raw, nlen) != 0)
        return EFS_ERR_NET;
    if (type)
        *type = raw[0];
    if (status)
        *status = raw[1];
    return EFS_OK;
}

_Static_assert(sizeof(((struct efs_conn *)0)->put_reply) == 4 + 1 + EFS_PUT_REPLY_LEN,
               "put_reply buffer holds one PUT reply frame");

int efs_recv_put_reply(int fd, uint8_t *type, uint8_t *status, uint8_t *path, uint64_t *epoch,
                       uint64_t *ack, struct efs_put_full *full)
{
    uint32_t be;
    uint32_t nlen;
    if (path)
        *path = 0xff;
    if (efs_recv_all(fd, &be, sizeof(be)) != 0)
        return EFS_ERR_NET;
    nlen = ntohl(be);
    if (efs_wire_frame_check_nlen(nlen) != EFS_OK || nlen != 1 + EFS_PUT_REPLY_LEN)
        return EFS_ERR_PROTO;
    uint8_t raw[1 + EFS_PUT_REPLY_LEN];
    if (efs_recv_all(fd, raw, nlen) != 0)
        return EFS_ERR_NET;
    if (efs_put_reply_full(raw + 1, full) != EFS_OK)
        return EFS_ERR_PROTO;
    if (type)
        *type = raw[0];
    if (status)
        *status = raw[1];
    if (path)
        *path = raw[2];
    if (epoch) *epoch = efs_put_epoch_read(raw + 3);
    if (ack) *ack = efs_put_epoch_read(raw + 11);
    return EFS_OK;
}

static int recv_inode_body(uint8_t type, const void *wire, uint32_t len, void **payload, uint32_t *payload_len)
{
    uint32_t full = efs_inode_body_size(type);
    if (payload) *payload = NULL;
    if (payload_len) *payload_len = 0;
    void *body = payload ? malloc(full) : NULL;
    if (payload && !body)
        return EFS_ERR_NOMEM;
    int rc = efs_inode_unpack(type, wire, len, body, &full);
    if (rc == EFS_OK && payload_len)
        *payload_len = full;
    if (rc == EFS_OK && payload)
        *payload = body;
    else
        free(body);
    return rc;
}

static int recv_drain(int fd, uint32_t n) __attribute__((noinline));

static __attribute__((noinline)) int recv_large_inode(int fd, uint8_t type, uint32_t len,
                                                      void **payload, uint32_t *payload_len)
{
    uint8_t wire[EFS_INODE_WIRE_MAX];
    if (efs_recv_all(fd, wire, len) != 0)
        return EFS_ERR_NET;
    return recv_inode_body(type, wire, len, payload, payload_len);
}

int efs_recv_msg(int fd, uint8_t *type, void **payload, uint32_t *payload_len)
{
    uint32_t be;
    uint32_t nlen;
    uint8_t t;
    uint32_t plen;
    if (type) *type = 0;
    if (payload) *payload = NULL;
    if (payload_len) *payload_len = 0;
    if (efs_recv_all(fd, &be, sizeof(be)) != 0)
        return EFS_ERR_NET;
    nlen = ntohl(be);
    if (efs_wire_frame_check_nlen(nlen) != EFS_OK)
        return EFS_ERR_PROTO;

    /* Metadata and Raft control frames are small. Read type and payload
     * together instead of a separate one-byte socket receive. Validate the
     * length first, and keep bulk payloads landing directly at malloc base. */
    if (nlen <= 2048) {
        uint8_t raw[2048];
        if (efs_recv_all(fd, raw, nlen) != 0)
            return EFS_ERR_NET;
        t = raw[0];
        plen = nlen - 1;
        if (efs_inode_body_size(t)) {
            int rc = recv_inode_body(t, raw + 1, plen, payload, payload_len);
            if (rc != EFS_OK)
                return rc;
        } else {
            if (payload && plen) {
                *payload = malloc(plen);
                if (!*payload)
                    return EFS_ERR_NOMEM;
                memcpy(*payload, raw + 1, plen);
            }
            if (payload_len) *payload_len = plen;
        }
        if (type) *type = t;
        return EFS_OK;
    }

    if (efs_recv_all(fd, &t, 1) != 0)
        return EFS_ERR_NET;
    plen = nlen - 1;
    if (efs_inode_body_size(t)) {
        if (plen > EFS_INODE_WIRE_MAX) {
            int rc = recv_drain(fd, plen);
            return rc == EFS_OK ? EFS_ERR_PROTO : rc;
        }
        int rc = recv_large_inode(fd, t, plen, payload, payload_len);
        if (rc == EFS_OK && type) *type = t;
        return rc;
    }

    if (!payload) {
        if (recv_drain(fd, plen) != EFS_OK)
            return EFS_ERR_NET;
    } else {
        /* Payload lands at malloc base — no 64 KiB memmove to strip the type. */
        uint8_t *buf = malloc(plen);
        if (!buf)
            return EFS_ERR_NOMEM;
        if (efs_recv_all(fd, buf, plen) != 0) {
            free(buf);
            return EFS_ERR_NET;
        }
        *payload = buf;
    }
    if (type) *type = t;
    if (payload_len) *payload_len = plen;
    return EFS_OK;
}

int efs_recv_msg_into(int fd, uint8_t *type, uint8_t *status,
                      void *hdr, uint32_t hdr_len, void *body, uint32_t body_len)
{
    uint32_t be;
    uint32_t nlen;
    uint8_t t;
    uint32_t plen;
    if (efs_recv_all(fd, &be, sizeof(be)) != 0)
        return EFS_ERR_NET;
    nlen = ntohl(be);
    if (efs_wire_frame_check_nlen(nlen) != EFS_OK)
        return EFS_ERR_PROTO;

    if (efs_recv_all(fd, &t, 1) != 0)
        return EFS_ERR_NET;
    *type = t;

    plen = nlen - 1;
    /* Read the status byte first. A status-only (error) reply is plen==1;
     * a full reply is plen == 1 + hdr_len + body_len. Anything else is a
     * protocol error. */
    if (hdr_len>UINT32_MAX-1 || body_len>UINT32_MAX-1-hdr_len ||
        (plen != 1 && plen != 1 + hdr_len + body_len)) {
        uint8_t sink[4096];
        uint32_t left = plen;
        while (left) {
            uint32_t n = left > sizeof(sink) ? (uint32_t)sizeof(sink) : left;
            if (efs_recv_all(fd, sink, n) != 0)
                return EFS_ERR_NET;
            left -= n;
        }
        return EFS_ERR_PROTO;
    }
    if (efs_recv_all(fd, status, 1) != 0)
        return EFS_ERR_NET;
    if (plen == 1)
        return EFS_OK;  /* status-only reply: hdr/body left untouched */
    if (hdr_len > 0 && efs_recv_all(fd, hdr, hdr_len) != 0)
        return EFS_ERR_NET;
    if (body_len > 0 && efs_recv_all(fd, body, body_len) != 0)
        return EFS_ERR_NET;
    return EFS_OK;
}

/* ---------------- struct efs_conn dispatchers (TCP / RDMA) ---------------- */

/* Upgraded connections have one application channel regardless of size.
 * auto may fall back only before successful setup. */
static int conn_pick_send_chan(struct efs_conn *c,uint32_t frame_len)
{ (void)frame_len;return c->rc?EFS_CONN_RDMA:EFS_CONN_TCP; }

/* True when the TCP fd has a real byte (or peer close). Spurious POLLIN
 * after RDMA upgrade used to send us into efs_recv_all with SO_RCVTIMEO=0,
 * which blocked forever while the CREATE sat on the RDMA ring. */
static int tcp_has_request(int fd)
{
    char peek;
    ssize_t n = recv(fd, &peek, 1, MSG_PEEK | MSG_DONTWAIT);
    if (n > 0)
        return 1;
    /* EOF and a socket error both tear the conn (and its QP) down, but they
     * have completely different causes: distinguish them. */
    if (n == 0) {
        if (efs_rdma_trace_on())
            efs_telemetry_log(0, "rdma-trace: tcp EOF (peer FIN) fd=%d\n", fd);
        return -1;
    }
    if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)
        return 0;
    if (efs_rdma_trace_on())
        efs_telemetry_log(0, "rdma-trace: tcp recv error fd=%d errno=%d (%s)\n", fd,
                errno, strerror(errno));
    return -1;
}

/* Name why a conn is being torn down. Destroying the conn also destroys its
 * QP, and a peer still holding that QP gets NO error of any kind -- its
 * packets land on a QPN that no longer exists and are silently dropped, so
 * it retries until its own QP errors out with no completion. Without this
 * log the teardown is invisible from both ends. */
static int wait_teardown(struct efs_conn *c, const char *why)
{
    if (efs_rdma_trace_on())
        efs_telemetry_log(0, "rdma-trace: conn teardown fd=%d qpn=%u reason=%s\n",
                c->fd, c->rc ? efs_rdma_qpn(c->rc) : 0, why);
    return -1;
}

int efs_conn_wait_request(struct efs_conn *c)
{
    if (!c->rc)
        return EFS_CONN_TCP;
    struct efs_rdma_conn *rc = c->rc;
    for (;;) {
        /* Quick check only: a server conn thread has nothing to gain from
         * spin-polling the ring — with dozens of live conns the aggregate
         * spin was ~13 cores/server under a 9-client write load. It blocks
         * on the eventfd below; the wakeup costs ~2us, nothing next to the
         * per-request work. The client's latency-critical reply path keeps
         * the adaptive spin. */
        int r = efs_rdma_message_ready(rc);
        if (r < 0)
            return wait_teardown(c, "rdma conn broken (quick check)");
        if (r > 0)
            return EFS_CONN_RDMA;
        struct pollfd p = { .fd = c->fd, .events = POLLIN };
        if (poll(&p, 1, 0) < 0)
            return wait_teardown(c, "poll(0) failed");
        if (p.revents & (POLLERR | POLLHUP | POLLNVAL))
            return wait_teardown(c, "tcp POLLERR/HUP (non-blocking check)");
        if (p.revents & POLLIN) {
            int t = tcp_has_request(c->fd);
            if (t < 0)
                return wait_teardown(c, "tcp_has_request failed (quick)");
            if (t > 0) {
                efs_rdma_tcp_violation(c->rc);
                return wait_teardown(c,"unexpected TCP application byte after upgrade");
            }
        }
        /* Neither channel ready: block on the TCP fd + the CQ eventfd. */
        struct pollfd pf[2] = {
            { .fd = c->fd, .events = POLLIN },
            { .fd = efs_rdma_reply_fd(rc), .events = POLLIN },
        };
        int br = poll(pf, 2, efs_rdma_message_poll_ms(rc));
        if (br < 0) {
            if (errno == EINTR)
                continue;
            return wait_teardown(c, "poll(-1) failed");
        }
        if (pf[0].revents & (POLLERR | POLLHUP | POLLNVAL))
            return wait_teardown(c, "tcp POLLERR/HUP (blocking poll)");
        /* RDMA first when both are ready: preferring TCP here blocked
         * recv_all forever. */
        if (pf[1].revents & POLLIN) {
            /* efd is level-triggered leftovers after a consumed RDMA
             * frame or a send-side wake. Only take RDMA when a recv is
             * actually queued — otherwise recv_wait(-1) blocks forever
             * and treats a later TCP request as peer death. */
            int r2 = efs_rdma_message_ready(rc);
            if (r2 < 0)
                return wait_teardown(c, "rdma conn broken (after efd wake)");
            if (r2 > 0)
                return EFS_CONN_RDMA;
            uint64_t tmp;
            if (read(efs_rdma_reply_fd(rc), &tmp, sizeof(tmp)) < 0 &&
                errno != EAGAIN)
                return wait_teardown(c, "efd read failed");
        }
        if (pf[0].revents & POLLIN) {
            int t = tcp_has_request(c->fd);
            if (t < 0)
                return wait_teardown(c, "tcp_has_request failed (blocking)");
            if (t > 0) {
                efs_rdma_tcp_violation(c->rc);
                return wait_teardown(c,"unexpected TCP application byte after upgrade");
            }
        }
    }
}

static int conn_send_parts(struct efs_conn *c, uint8_t type,
                           const void *part1, uint32_t part1_len,
                           const void *part2, uint32_t part2_len, int held)
{
    uint32_t n1 = (part1_len > 0 && part1) ? part1_len : 0;
    uint32_t n2 = (part2_len > 0 && part2) ? part2_len : 0;
    uint32_t frame_len;
    if (n1 > UINT32_MAX - n2)
        return EFS_ERR_PROTO;
    if (efs_wire_frame_size(n1 + n2, &frame_len) != EFS_OK)
        return EFS_ERR_PROTO;
    if (conn_pick_send_chan(c, frame_len) == EFS_CONN_RDMA) {
        /* Recycled fd: this object still has dest_qpn for a QP the peer
         * already destroyed when the old TCP got FIN. */
        if (!efs_conn_fd_matches(c))
            return EFS_ERR_NET;
        /* No silent TCP fallback on send error: the QP is broken; the pool
         * drops and reconnects the conn. */
        if ((held ? efs_rdma_send_held : efs_rdma_send_frame)(c->rc, type, part1, n1,
                                                              part2, n2) != 0)
            return EFS_ERR_NET;
        c->recv_chan = EFS_CONN_RDMA;
        efs_conn_note_ok(c);
        return EFS_OK;
    }
    c->recv_chan = EFS_CONN_TCP;
    if (efs_send_msg_parts(c->fd, type, part1, part1_len,
                           part2, part2_len) != 0)
        return EFS_ERR_NET;
    efs_conn_note_ok(c);
    return EFS_OK;
}

int efs_conn_send_msg_parts(struct efs_conn *c, uint8_t type,
                            const void *part1, uint32_t part1_len,
                            const void *part2, uint32_t part2_len)
{
    return conn_send_parts(c, type, part1, part1_len, part2, part2_len, 0);
}

/* Over RDMA part2 may go out without a copy: it stays unchanged until a reply is taken from c, or c is destroyed. */
int efs_conn_send_msg_held(struct efs_conn *c, uint8_t type,
                           const void *part1, uint32_t part1_len,
                           const void *part2, uint32_t part2_len)
{
    return conn_send_parts(c, type, part1, part1_len, part2, part2_len, 1);
}

static __attribute__((noinline)) int conn_send_inode_msg(struct efs_conn *c, uint8_t type,
                                                         const void *payload, uint32_t payload_len)
{
    uint8_t wire[EFS_INODE_WIRE_MAX];
    if (efs_inode_pack(type, payload, payload_len, wire, &payload_len) != EFS_OK)
        return EFS_ERR_PROTO;
    return efs_conn_send_msg_parts(c, type, wire, payload_len, NULL, 0);
}

int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *payload,
                      uint32_t payload_len)
{
    if (efs_inode_body_size(type))
        return conn_send_inode_msg(c, type, payload, payload_len);
    return efs_conn_send_msg_parts(c, type, payload, payload_len, NULL, 0);
}

/* Wait for one RDMA frame, validate the header, and return the payload
 * pointer into the recv pool buffer (valid until efs_rdma_message_release). */
static int conn_rdma_frame(struct efs_conn *c, uint8_t *type,
                           const uint8_t **payload, uint32_t *payload_len)
{
    int timeout = efs_net_remaining_ms(c->recv_timeout_ms > 0
                                      ? c->recv_timeout_ms : EFS_IO_TIMEOUT_MS);
    if (!timeout)
        return EFS_ERR_BUSY;
    int wr = efs_rdma_message_wait(c->rc, timeout);
    if (!efs_net_remaining_ms(INT_MAX)) {
        /* A successful wait owns a pool frame even if the budget expired
         * concurrently. Return that ownership before dropping the reply. */
        if (wr == EFS_OK)
            efs_rdma_message_release(c->rc);
        return EFS_ERR_BUSY;
    }
    if (wr != 0)
        return EFS_ERR_NET;
    /* K594: the caller may reuse a held send's source once it has the reply, so its completion comes first. */
    if (efs_rdma_send_open(c->rc) && efs_rdma_send_quiesce(c->rc) != 0) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_NET;
    }
    uint32_t flen = 0;
    void *data = NULL;
    uint8_t *frame = efs_rdma_message_frame(c->rc, &flen, &data);
    if (!frame || flen < 5) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_PROTO;
    }
    int rc = efs_wire_frame_decode(frame, flen, type, NULL, payload_len);
    *payload = flen > 5 ? data : NULL;
    if (rc != EFS_OK) {
        efs_rdma_message_release(c->rc);
        return rc;
    }
    return EFS_OK;
}

int efs_conn_recv_msg(struct efs_conn *c, uint8_t *type, void **payload,
                      uint32_t *payload_len)
{
    if (!c->rc) {
        int rc = efs_recv_msg(c->fd, type, payload, payload_len);
        c->last_recv_chan = EFS_CONN_TCP;
        if (rc == 0)
            efs_conn_note_ok(c);
        return rc;
    }

    const uint8_t *pl = NULL;
    uint32_t plen = 0;
    int rc = conn_rdma_frame(c, type, &pl, &plen);

    if (rc != EFS_OK)
        return rc;
    c->last_recv_chan = EFS_CONN_RDMA;
    if (efs_inode_body_size(*type)) {
        rc = recv_inode_body(*type, pl, plen, payload, payload_len);
        efs_rdma_message_release(c->rc);
        if (rc == EFS_OK)
            efs_conn_note_ok(c);
        return rc;
    }
    if (payload_len)
        *payload_len = plen;
    if (plen == 0 || !payload) {
        if (payload)
            *payload = NULL;
        efs_rdma_message_release(c->rc);
        efs_conn_note_ok(c);
        return EFS_OK;
    }
    *payload = efs_rdma_message_take(c->rc);
    if (!*payload) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_NOMEM;
    }
    efs_conn_note_ok(c);
    return EFS_OK;
}

void efs_conn_expect_reply(struct efs_conn *c, uint32_t hdr_len,
                           void *body, uint32_t body_len)
{
    if (c->rc)
        efs_rdma_message_place(c->rc, hdr_len, body, body_len);
}

int efs_conn_recv_msg_into(struct efs_conn *c, uint8_t *type, uint8_t *status,
                           void *hdr, uint32_t hdr_len,
                           void *body, uint32_t body_len)
{
    if (!c->rc) {
        c->last_recv_chan = EFS_CONN_TCP;
        return efs_recv_msg_into(c->fd, type, status, hdr, hdr_len,
                                 body, body_len);
    }

    const uint8_t *pl = NULL;
    uint32_t plen = 0;
    efs_conn_expect_reply(c, hdr_len, body, body_len);
    int rc = conn_rdma_frame(c, type, &pl, &plen);
    efs_conn_expect_reply(c, 0, NULL, 0); /* the loan ends with this call */

    if (rc != EFS_OK)
        return rc;
    c->last_recv_chan = EFS_CONN_RDMA;
    uint32_t placed_len = 0;
    const void *placed = efs_rdma_message_placed(c->rc, &placed_len);
    /* A direct reply is only good for the destination that was named. */
    if (placed && (placed != body || placed_len != body_len ||
                   plen != 1 + hdr_len + body_len)) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_PROTO;
    }
    if (hdr_len>UINT32_MAX-1 || body_len>UINT32_MAX-1-hdr_len ||
        (plen != 1 && plen != 1 + hdr_len + body_len)) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_PROTO;
    }
    *status = pl[0];
    if (plen > 1) {
        if (hdr_len > 0)
            memcpy(hdr, pl + 1, hdr_len);
        if (body_len > 0 && !placed)
            memcpy(body, pl + 1 + hdr_len, body_len);
    }
    efs_rdma_message_release(c->rc);
    return EFS_OK;
}

/* Drain n already-declared payload bytes so a refused frame leaves the conn
 * clean for reuse. */
static int recv_drain(int fd, uint32_t n)
{
    uint8_t sink[4096];
    while (n) {
        uint32_t chunk = n < (uint32_t)sizeof(sink) ? n : (uint32_t)sizeof(sink);
        if (efs_recv_all(fd, sink, chunk) != 0)
            return EFS_ERR_NET;
        n -= chunk;
    }
    return EFS_OK;
}

static uint32_t seg_reply_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

/* Refuse a GET_SEGMENT reply header. EFS_OK: a success body of body_cap
 * bytes follows. A negative server status: error reply, nothing follows.
 * EFS_ERR_PROTO: shape violation (caller drains what remains). */
static int seg_reply_hdr_check(const uint8_t hdr[EFS_SEGMENT_GET_REPLY],
                               uint32_t plen, uint32_t body_cap)
{
    uint32_t status = seg_reply_be32(hdr);
    uint32_t bytes = seg_reply_be32(hdr + 4);
    if (status) {
        if (bytes || plen != EFS_SEGMENT_GET_REPLY)
            return EFS_ERR_PROTO;
        return (int32_t)status;
    }
    if (bytes != body_cap || plen != EFS_SEGMENT_GET_REPLY + bytes)
        return EFS_ERR_PROTO;
    return EFS_OK;
}

static int seg_reply_recv_tcp(int fd, uint8_t hdr[EFS_SEGMENT_GET_REPLY],
                              uint8_t *body, uint32_t body_cap)
{
    uint32_t be;
    if (efs_recv_all(fd, &be, sizeof(be)) != 0)
        return EFS_ERR_NET;
    uint32_t nlen = ntohl(be);
    /* An insane frame length leaves the conn unsynchronized: report NET so
     * the caller drops it instead of releasing it for reuse. */
    if (efs_wire_frame_check_nlen(nlen) != EFS_OK)
        return EFS_ERR_NET;
    uint8_t t;
    if (efs_recv_all(fd, &t, 1) != 0)
        return EFS_ERR_NET;
    uint32_t plen = nlen - 1;
    if (t != EFS_MSG_GET_SEGMENT_REPLY || plen < EFS_SEGMENT_GET_REPLY) {
        int rc = recv_drain(fd, plen);
        return rc ? rc : EFS_ERR_PROTO;
    }
    if (efs_recv_all(fd, hdr, EFS_SEGMENT_GET_REPLY) != 0)
        return EFS_ERR_NET;
    int rc = seg_reply_hdr_check(hdr, plen, body_cap);
    if (rc == EFS_ERR_PROTO) {
        int drc = recv_drain(fd, plen - EFS_SEGMENT_GET_REPLY);
        return drc ? drc : EFS_ERR_PROTO;
    }
    if (rc != EFS_OK)
        return rc; /* server status: the whole frame was the header */
    return efs_recv_all(fd, body, body_cap) ? EFS_ERR_NET : EFS_OK;
}

int efs_conn_recv_segment_reply(struct efs_conn *c,
                                uint8_t hdr[EFS_SEGMENT_GET_REPLY],
                                uint8_t *body, uint32_t body_cap,
                                uint8_t **owned)
{
    *owned = NULL;
    if (!c->rc) {
        c->last_recv_chan = EFS_CONN_TCP;
        int rc = seg_reply_recv_tcp(c->fd, hdr, body, body_cap);
        if (rc != EFS_ERR_NET)
            efs_conn_note_ok(c);
        return rc;
    }

    uint8_t type = 0;
    const uint8_t *pl = NULL;
    uint32_t plen = 0;
    int rc = conn_rdma_frame(c, &type, &pl, &plen);
    if (rc != EFS_OK)
        return rc;
    c->last_recv_chan = EFS_CONN_RDMA;
    efs_conn_note_ok(c); /* a full frame arrived, whatever its verdict */
    if (type != EFS_MSG_GET_SEGMENT_REPLY || plen < EFS_SEGMENT_GET_REPLY) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_PROTO;
    }
    memcpy(hdr, pl, EFS_SEGMENT_GET_REPLY);
    rc = seg_reply_hdr_check(hdr, plen, body_cap);
    if (rc != EFS_OK) {
        efs_rdma_message_release(c->rc);
        return rc;
    }
    /* Ownership transfer: the fragment stays where the NIC assembled it;
     * the caller hashes it there and frees the buffer. */
    *owned = efs_rdma_message_take(c->rc);
    if (!*owned) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_NOMEM;
    }
    efs_conn_note_ok(c);
    return EFS_OK;
}

int efs_conn_recv_u8_reply(struct efs_conn *c, uint8_t *type, uint8_t *status)
{
    if (!c->rc)
        return efs_recv_u8_reply(c->fd, type, status);

    const uint8_t *pl = NULL;
    uint32_t plen = 0;
    int rc = conn_rdma_frame(c, type, &pl, &plen);

    if (rc != EFS_OK)
        return rc;
    /* plen 1 is status. plen 2 is a PUT reply (status, path); a status-only
     * reader keeps the first byte. */
    if (plen < 1 || (plen > 4 && plen != EFS_PUT_REPLY_LEN)) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_PROTO;
    }
    if (status)
        *status = pl[0];
    efs_rdma_message_release(c->rc);
    return EFS_OK;
}

int efs_conn_recv_put_reply(struct efs_conn *c, uint8_t *type, uint8_t *status,
                            uint8_t *path, uint64_t *epoch, uint64_t *ack,
                            struct efs_put_full *full)
{
    if (path)
        *path = 0xff;
    if (!c->rc) {
        if (c->put_reply_used) {
            if (c->put_reply_used < 4)
                return EFS_ERR_PROTO;
            uint32_t be;
            memcpy(&be, c->put_reply, sizeof(be));
            uint32_t nlen = ntohl(be);
            if (nlen != 1 + EFS_PUT_REPLY_LEN || c->put_reply_used != 4 + nlen ||
                efs_put_reply_full(c->put_reply + 5, full) != EFS_OK)
                return EFS_ERR_PROTO;
            if (type)
                *type = c->put_reply[4];
            if (status)
                *status = c->put_reply[5];
            if (path)
                *path = c->put_reply[6];
            if (epoch) *epoch = efs_put_epoch_read(c->put_reply + 7);
            if (ack) *ack = efs_put_epoch_read(c->put_reply + 15);
            c->put_reply_used = 0;
            efs_conn_note_ok(c);
            return EFS_OK;
        }
        return efs_recv_put_reply(c->fd, type, status, path, epoch, ack, full);
    }

    const uint8_t *pl = NULL;
    uint32_t plen = 0;
    int rc = conn_rdma_frame(c, type, &pl, &plen);

    if (rc != EFS_OK)
        return rc;
    if (plen != EFS_PUT_REPLY_LEN || efs_put_reply_full(pl, full) != EFS_OK) {
        efs_rdma_message_release(c->rc);
        return EFS_ERR_PROTO;
    }
    if (status)
        *status = pl[0];
    if (path)
        *path = pl[1];
    if (epoch) *epoch = efs_put_epoch_read(pl + 2);
    if (ack) *ack = efs_put_epoch_read(pl + 10);
    efs_rdma_message_release(c->rc);
    return EFS_OK;
}

int efs_conn_reply_watch(struct efs_conn *c)
{
    if (!c->rc) {
        struct pollfd p = { .fd = c->fd, .events = POLLIN };
        if (poll(&p, 1, 0) > 0 && (p.revents & (POLLIN | POLLERR | POLLHUP)))
            return EFS_CONN_REPLY_READY;
        return c->fd;
    }
    int r = efs_rdma_message_ready(c->rc);
    if (r > 0)
        return EFS_CONN_REPLY_READY;
    if (r < 0)
        return -1;
    return efs_rdma_reply_fd(c->rc);
}

int efs_conn_reply_watch_quick(struct efs_conn *c)
{
    if (!c->rc)
        return efs_conn_reply_watch(c); /* TCP poll(0) is already spin-free */
    int r = efs_rdma_message_ready(c->rc);
    if (r > 0)
        return EFS_CONN_REPLY_READY;
    if (r < 0)
        return -1;
    return efs_rdma_reply_fd(c->rc);
}

int efs_conn_reply_watch_us(struct efs_conn *c, int budget_us)
{
    (void)budget_us;
    if (!c->rc)
        return efs_conn_reply_watch(c); /* TCP poll(0) is already spin-free */
    int r = efs_rdma_message_ready(c->rc);
    if (r > 0)
        return EFS_CONN_REPLY_READY;
    if (r < 0)
        return -1;
    return efs_rdma_reply_fd(c->rc);
}

/* Only the checked-out PUT owns this buffer. The fixed reply size lets us
 * read the length and body together without consuming the next reply. Check
 * the length as soon as it arrives. A bad length retires the connection.
 * Keep partial TCP delivery nonblocking so other peers can make progress. */
int efs_conn_put_reply_watch(struct efs_conn *c, int budget_us)
{
    if (c->rc)
        return budget_us > 0 ? efs_conn_reply_watch_us(c, budget_us) :
                               efs_conn_reply_watch_quick(c);
    const size_t target = sizeof(c->put_reply);
    for (;;) {
        if (c->put_reply_used >= 4) {
            uint32_t be;
            memcpy(&be, c->put_reply, sizeof(be));
            if (ntohl(be) != 1 + EFS_PUT_REPLY_LEN)
                return -1;
        }
        if (c->put_reply_used == target)
            return EFS_CONN_REPLY_READY;
        if (c->put_reply_used > target)
            return -1;
        ssize_t got = recv(c->fd, c->put_reply + c->put_reply_used,
                            target - c->put_reply_used, MSG_DONTWAIT);
        if (got > 0) {
            c->put_reply_used += (uint8_t)got;
            continue;
        }
        if (!got)
            return -1;
        if (errno == EINTR)
            continue;
        if (errno == EAGAIN || errno == EWOULDBLOCK)
            return c->fd;
        return -1;
    }
}

static uint64_t mounted_cluster, member_cluster; /* K398; atomic */

void efs_declare_mounted(uint64_t cluster)
{
    __atomic_store_n(&mounted_cluster, cluster, __ATOMIC_RELEASE);
}

void efs_declare_member(uint64_t cluster)
{
    __atomic_store_n(&member_cluster, cluster, __ATOMIC_RELEASE);
}

static uint64_t declare_features; /* of efs_fd_declare: 0 in a mount */

static uint64_t mounted(void) { return __atomic_load_n(&mounted_cluster, __ATOMIC_ACQUIRE); }

/* "ADDR:PORT" of the other end of fd, for a refusal's line. */
static const char *peer_name(int fd, char buf[64])
{
    struct sockaddr_in a;
    socklen_t n = sizeof(a);
    char ip[INET_ADDRSTRLEN];
    if (getpeername(fd, (struct sockaddr *)&a, &n) || a.sin_family != AF_INET || !inet_ntop(AF_INET, &a.sin_addr, ip, sizeof(ip)))
        return "an unknown address";
    snprintf(buf, 64, "%s:%u", ip, ntohs(a.sin_port));
    return buf;
}

static _Thread_local uint32_t refused_version; /* of this thread's last declaration refused for its protocol */

uint32_t efs_declare_refused_version(void) { return refused_version; }

static int declare_check(int fd, uint64_t features, uint8_t type, const void *reply, uint32_t len)
{
    const struct efs_msg_client_hello_reply *r = reply;
    static uint64_t logged;
    if (type != EFS_MSG_CLIENT_HELLO_REPLY) return EFS_ERR_PROTO;
    uint32_t version = 0; /* the version is at the same place in every reply */
    refused_version = 0;
    if (len >= offsetof(struct efs_msg_client_hello_reply, version) + sizeof(version))
        memcpy(&version, (const uint8_t *)reply + offsetof(struct efs_msg_client_hello_reply, version),
               sizeof(version));
    if (len != sizeof(*r) || version != EFS_PROTOCOL_VERSION) {
        char who[64];
        refused_version = version;
        if (__atomic_add_fetch(&logged, 1, __ATOMIC_RELAXED) <= 10)
            efs_telemetry_log(0, "declaration: refused the server at %s: it speaks protocol %u, this binary %u: %s\n",
                              peer_name(fd, who), version, EFS_PROTOCOL_VERSION,
                              version < EFS_PROTOCOL_VERSION ? "upgrade the servers"
                              : features & EFS_HELLO_F_SERVER ? "upgrade this server" : "upgrade this client");
        return EFS_ERR_PROTO;
    }
    uint64_t mine = mounted();
    /* a daemon's own cluster is its member cluster: a reply naming another cluster is refused by it too */
    uint64_t own = mine ? mine : __atomic_load_n(&member_cluster, __ATOMIC_ACQUIRE);
    if (own && r->cluster && r->cluster != own) { /* before r->rc: a member that refuses us says who it is */
        if (__atomic_add_fetch(&logged, 1, __ATOMIC_RELAXED) <= 10)
            efs_telemetry_log(0, "declaration: refused a member of cluster %016llx; our cluster %016llx\n",
                              (unsigned long long)r->cluster, (unsigned long long)own);
        return EFS_ERR_FOREIGN;
    }
    if (mine && !r->cluster && r->rc == EFS_OK) return EFS_ERR_UNFORMED;
    return r->rc; /* one supported protocol: another version was refused above, even from a server that took us */
}
static int conn_declare(struct efs_conn *c, uint64_t features, uint64_t cluster)
{
    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION, features, cluster};
    uint8_t type = 0;
    void *reply = NULL;
    uint32_t len = 0;
    if (!c) return EFS_ERR_INVAL;
    if (efs_conn_send_msg(c, EFS_MSG_CLIENT_HELLO, &h, sizeof(h)) ||
        efs_conn_recv_msg(c, &type, &reply, &len)) {
        free(reply);
        return EFS_ERR_NET;
    }
    int rc = declare_check(c->fd, features, type, reply, len);
    free(reply);
    return rc;
}
void efs_declare_admin(void) { __atomic_store_n(&declare_features, EFS_HELLO_F_ADMIN, __ATOMIC_RELEASE); }

int efs_conn_declare(struct efs_conn *c) { return conn_declare(c, __atomic_load_n(&declare_features, __ATOMIC_ACQUIRE), mounted()); }
int efs_conn_declare_server(struct efs_conn *c) { return conn_declare(c, EFS_HELLO_F_SERVER, __atomic_load_n(&member_cluster, __ATOMIC_ACQUIRE)); }
int efs_fd_declare(int fd)
{
    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION, 0, mounted()};
    h.features = __atomic_load_n(&declare_features, __ATOMIC_ACQUIRE);
    uint8_t type = 0;
    void *reply = NULL;
    uint32_t len = 0;
    if (efs_send_msg(fd, EFS_MSG_CLIENT_HELLO, &h, sizeof(h)) ||
        efs_recv_msg(fd, &type, &reply, &len)) {
        free(reply);
        return EFS_ERR_NET;
    }
    int rc = declare_check(fd, h.features, type, reply, len);
    free(reply);
    return rc;
}

int efs_connect_declared(const char *host, uint16_t port)
{
    int fd = efs_connect_tcp(host, port);
    if (fd < 0)
        return -1;
    efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);
    efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
    int rc = efs_fd_declare(fd);
    if (rc != EFS_OK) {
        efs_telemetry_log(0, "efs: %s:%u refused or did not answer the protocol %u "
                        "declaration (rc=%d)\n", host, port, EFS_PROTOCOL_VERSION, rc);
        close(fd);
        return -1;
    }
    efs_set_recv_timeout(fd, 0);
    efs_set_send_timeout(fd, 0);
    return fd;
}

/* W133 server-side gate. */
int efs_declaration_required(uint8_t type)
{
    return type != EFS_MSG_CLIENT_HELLO && type != EFS_MSG_HEARTBEAT;
}

int efs_client_hello_check(const void *payload, uint32_t len)
{
    struct efs_msg_client_hello h;
    if (!payload || len != sizeof(h))
        return EFS_ERR_PROTO;
    memcpy(&h, payload, sizeof(h));
    if (memcmp(h.magic, "EFSP", 4) != 0)
        return EFS_ERR_PROTO;
    return h.version == EFS_PROTOCOL_VERSION ? EFS_OK : EFS_ERR_PROTO;
}

/* One audible line per refused connection, bounded under a flood: the
 * first 10 and then every 1000th. */
static void gate_refuse_log(int fd, const char *what, unsigned detail)
{
    static uint64_t refused;
    uint64_t n = __atomic_add_fetch(&refused, 1, __ATOMIC_RELAXED);
    char who[64];
    if (n <= 10 || !(n % 1000))
        efs_telemetry_log(0, "handler: refused %s %u from %s; this daemon serves only after a "
                        "protocol %u declaration; closing (%llu so far)%s\n",
                what, detail, peer_name(fd, who), EFS_PROTOCOL_VERSION, (unsigned long long)n,
                detail == EFS_PROTOCOL_VERSION ? "" : ": install the same build on both ends");
}

#if EFS_FAULTS
/* K414 (test only): EFS_FAULT_HOLD_DECLARE_FILE names a file holding "<n> <fifo path>". Counting starts when the
 * file is seen: the n-th client declaration this daemon reads from then on is held before its reply is sent, until
 * the test opens the fifo for writing (a blocking open and read: no timer). Fires once (the file is unlinked when
 * it holds). The test writes "1 <fifo>" after the mount has started, so the held declaration is the start-up loop's,
 * not discovery's or the protocol check's. */
static unsigned g_declare_seen;

static void efs_fault_hold_declare(void)
{
    const char *gate = getenv("EFS_FAULT_HOLD_DECLARE_FILE");
    FILE *gf = gate ? fopen(gate, "r") : NULL;
    if (!gf)
        return;
    unsigned n = 0;
    char fifo[512];
    int ok = fscanf(gf, "%u %511s", &n, fifo) == 2;
    fclose(gf);
    if (!ok || __atomic_add_fetch(&g_declare_seen, 1, __ATOMIC_RELAXED) != n || unlink(gate) != 0)
        return;
    char b;
    int fd;
    /* sync: test-only fault hook */
    fprintf(stderr, "protocol: EFS_FAULT_HOLD_DECLARE_FILE holds declaration %u\n", n);
    while ((fd = open(fifo, O_RDONLY)) < 0 && errno == EINTR) {}
    if (fd >= 0) {
        while (read(fd, &b, 1) < 0 && errno == EINTR) {}
        close(fd);
    }
    fprintf(stderr, "protocol: EFS_FAULT_HOLD_DECLARE_FILE released declaration %u\n", n);
}
#endif

int efs_decl_gate_frame(struct efs_decl_gate *g, struct efs_conn *c, uint8_t type,
                        const void *payload, uint32_t len)
{
    if (type == EFS_MSG_CLIENT_HELLO) {
#if EFS_FAULTS
        efs_fault_hold_declare();
#endif
        /* Always answered, so a mismatched client learns the served version;
         * a refused declaration still closes the connection. */
        uint64_t member = __atomic_load_n(&member_cluster, __ATOMIC_ACQUIRE);
        struct efs_msg_client_hello_reply rep = {EFS_ERR_PROTO, EFS_PROTOCOL_VERSION, g->zero_reply ? 0 : member};
        int ok = efs_client_hello_check(payload, len) == EFS_OK, foreign = 0;
        if (ok) {
            struct efs_msg_client_hello h;
            memcpy(&h, payload, sizeof(h));
            foreign = h.cluster && member && h.cluster != member;
            ok = !foreign;
        }
        if (ok) {
            struct efs_msg_client_hello h;
            memcpy(&h, payload, sizeof(h));
            rep.rc = EFS_OK;
            g->declared = 1;
            g->cluster = h.cluster;
            g->server = (h.features & EFS_HELLO_F_SERVER) != 0;
            g->limited = !h.cluster && !(h.features & (EFS_HELLO_F_SERVER | EFS_HELLO_F_ADMIN)); /* checked per request: formation later limits it too */
        }
        efs_conn_send_msg(c, EFS_MSG_CLIENT_HELLO_REPLY, &rep, sizeof(rep));
        if (ok)
            return EFS_GATE_ANSWERED;
        uint32_t version = 0;
        if (payload && len >= offsetof(struct efs_msg_client_hello, version) + sizeof(version))
            memcpy(&version, (const uint8_t *)payload + offsetof(struct efs_msg_client_hello, version), sizeof(version));
        gate_refuse_log(c->fd, foreign ? "declaration of another cluster, protocol" : "declaration of protocol", version);
        return EFS_GATE_REFUSE;
    }
    uint64_t member = __atomic_load_n(&member_cluster, __ATOMIC_ACQUIRE);
    if (!member) {
        /* K398: a server without an identity (a joiner) cannot tell whose request this is: six kinds only. A
         * dialer that asks for RDMA is told no and goes on over TCP. */
        if (type == EFS_MSG_RDMA_SETUP && g->declared) {
            uint8_t no = EFS_RDMA_STATUS_UNSUPPORTED;
            g->tcp_only = 1;
            efs_conn_send_msg(c, EFS_MSG_RDMA_SETUP_REPLY, &no, 1);
            return EFS_GATE_ANSWERED;
        }
        if (type != EFS_MSG_HEARTBEAT && type != EFS_MSG_HELLO && type != EFS_MSG_STATUS &&
            type != EFS_MSG_VERSION && type != EFS_MSG_RAFT_STATUS && type != EFS_MSG_MEMBERSHIP_READ) {
            gate_refuse_log(c->fd, "message to a server without an identity:", type);
            return EFS_GATE_REFUSE;
        }
    } else if ((g->cluster && g->cluster != member) || g->tcp_only) {
        /* K398: accepted before we joined: another cluster's, or one to be dialled again, now with RDMA. */
        gate_refuse_log(c->fd, "message on a connection from before the join:", type);
        return EFS_GATE_REFUSE;
    }
    if (g->limited && __atomic_load_n(&member_cluster, __ATOMIC_ACQUIRE) && type != EFS_MSG_HEARTBEAT && type != EFS_MSG_LIST_NODES && type != EFS_MSG_MEMBERSHIP_READ &&
        type != EFS_MSG_RAFT_STATUS) {
        gate_refuse_log(c->fd, "message from a connection that named no cluster:", type);
        return EFS_GATE_REFUSE;
    }
    if (!g->declared && efs_declaration_required(type)) {
        gate_refuse_log(c->fd, "message", type);
        return EFS_GATE_REFUSE;
    }
    return EFS_GATE_DISPATCH;
}

void efs_readdir_trace(const char *who, uint32_t peer, uint64_t parent,
                       uint32_t max_ents, uint32_t after_src,
                       const char *after_name, int rc,
                       const struct efs_msg_inode_readdir_reply *r)
{
    static int on = -1;
    int cur = __atomic_load_n(&on, __ATOMIC_ACQUIRE);
    if (cur < 0) {
        cur = getenv("EFS_TRACE_READDIR") != NULL;
        __atomic_store_n(&on, cur, __ATOMIC_RELEASE);
    }
    if (!cur)
        return;
    /* Names are comma-joined into one buffer so a page is one atomic line. */
    char *names = NULL;
    size_t cap = 0, len = 0;
    if (r && rc == 0)
        for (uint32_t i = 0; i < r->count && i < EFS_READDIR_MAX; i++) {
            size_t n = strnlen(r->ents[i].name, EFS_MAX_NAME);
            if (len + n + 2 > cap) {
                cap = (len + n + 2) * 2;
                char *g = realloc(names, cap);
                if (!g) {
                    free(names);
                    names = NULL;
                    break;
                }
                names = g;
            }
            if (len)
                names[len++] = ',';
            memcpy(names + len, r->ents[i].name, n);
            len += n;
            names[len] = 0;
        }
    efs_telemetry_log(0,
            "readdir-trace %s peer=%u parent=%llu max=%u after=%u/%s rc=%d "
            "status=%d count=%u next=%u/%s done=%u names=%s\n",
            who, peer, (unsigned long long)parent, max_ents, after_src,
            after_name ? after_name : "", rc, r ? (int)r->status : -1,
            r ? r->count : 0, r ? r->next_src : 0, r ? r->next_name : "",
            r ? r->next_done : 0, names ? names : "");
    free(names);
}
