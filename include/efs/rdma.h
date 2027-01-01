#ifndef EFS_RDMA_H
#define EFS_RDMA_H

#include <stdint.h>
#include <stddef.h>

/* Two-sided RDMA (RC QP, SEND/RECV) transport for efs, bootstrapped over the
 * existing TCP connection. Identical wire framing (len + type + payload);
 * all upgraded application messages use bounded segmentation. */

struct efs_conn;         /* network.h */
struct efs_rdma_conn;    /* opaque, rdma.c */

/* EFS_TRANSPORT=auto|rdma|tcp (default auto: try RDMA, fall back to TCP).
 * "rdma" is strict: no start without a usable device, and a connection
 * whose upgrade fails is closed, never kept as TCP. */
#define EFS_TRANSPORT_AUTO 0
#define EFS_TRANSPORT_RDMA 1
#define EFS_TRANSPORT_TCP  2

/* Physical registered frame capacity; DATA usable bytes subtract the
 * segmentation envelope. Logical messages are negotiated separately. */
#define EFS_RDMA_BUFSZ (84 * 1024)

/* Frames up to this size are sent IBV_SEND_INLINE (no pool buffer). */
#define EFS_RDMA_INLINE_MAX 256

int efs_rdma_transport(void);       /* EFS_TRANSPORT_* */
int efs_rdma_available(void);       /* transport != tcp and a usable IB dev */
/* Test hook (A8): posted receives per QP for the next connections, 2..64;
 * 0 keeps the built-in 6. Set only by tests/test_rdma_segmented.c and the
 * xprt bench. */
extern int efs_rdma_test_nrecv;
/* Startup check and report (efsd, efs-fuse): EFS_OK, or a refusal already
 * printed (unknown value; rdma without a usable device). */
int efs_transport_startup(const char *prog);

/* NUMA node of the HCA on the route to host:port (EFS_RDMA_DEV wins),
 * -1 when unknown or TCP. devname (optional) receives the HCA name. */
int efs_rdma_numa_node_for_host(const char *host, uint16_t port,
                                char *devname, size_t devlen);

/* Client: upgrade a fresh TCP conn to RDMA (SETUP handshake over TCP).
 * Returns 0 with conn->rc live, -1 when the request was never sent or the
 * peer refused it (conn stays usable as TCP), or EFS_RDMA_UPGRADE_BROKEN
 * when it failed after the send: the peer may be on RDMA, destroy conn. */
#define EFS_RDMA_UPGRADE_BROKEN (-2)
int efs_rdma_client_upgrade(struct efs_conn *c);

/* Server: handle an EFS_MSG_RDMA_SETUP payload received on conn. Fills
 * reply/reply_len (caller sends it over TCP). On success conn->rc is live
 * and recv buffers are posted before the reply goes out. */
int efs_rdma_server_accept(struct efs_conn *c, const void *setup_payload,
                           uint32_t payload_len, void *reply,
                           uint32_t *reply_len);

void efs_rdma_conn_destroy(struct efs_rdma_conn *rc);

/* ---- data path (used by the protocol.c dispatchers and handler.c) ---- */

/* Send one logical frame as copied segments, preserving the original I/O
 * budget through credit/send-slot waits. Source parts may be reused on return.
 * Failure poisons the connection; there is no application TCP fallback. */
int efs_rdma_send_frame(struct efs_rdma_conn *rc, uint8_t type,
                        const void *p1, uint32_t l1,
                        const void *p2, uint32_t l2);

#define EFS_RDMA_ZC_MIN 4096u

/* Retained client-slab registration API; segmented sends currently copy. */
int efs_rdma_zc_region_add(void *base, size_t len);

/* Wait (bounded by the send deadline) until every send posted on rc has
 * completed. Returns 0, or -1 when the conn is broken. */
int efs_rdma_send_quiesce(struct efs_rdma_conn *rc);

/* Process-wide message counters since start: closed connections plus a
 * snapshot of the live ones (io-stats). */
struct efs_rdma_totals {
    uint64_t live_conns;
    uint64_t data_frames_tx, data_bytes_tx, data_frames_rx, data_bytes_rx;
    uint64_t credit_stalls;
};
void efs_rdma_totals(struct efs_rdma_totals *out);

/* A one-segment message filled in place in the connection's send slot: write at most payload_len bytes into the
 * returned address, then commit. NULL: build it elsewhere and use efs_conn_send_msg (too large, or broken). No other
 * send on rc between the two. */
void *efs_rdma_send_buf(struct efs_rdma_conn *rc, uint32_t payload_len);
int efs_rdma_send_held(struct efs_rdma_conn *rc, uint8_t type,
                       const void *p1, uint32_t l1, const void *p2, uint32_t l2);
int efs_rdma_send_open(const struct efs_rdma_conn *rc);
int efs_rdma_send_commit(struct efs_rdma_conn *rc, void *buf, uint8_t type,
                         uint32_t payload_len);

/* Repost the receive buffer the message path consumed. */
int efs_rdma_recv_repost(struct efs_rdma_conn *rc);
/* Arm the CQ event fd and return it for poll(); a frame pended before the
 * arm self-signals, so the poll does not sleep on a non-empty ring. */
int efs_rdma_reply_fd(struct efs_rdma_conn *rc);

struct efs_rdma_message_stats {
    uint64_t data_frames_tx, data_bytes_tx, data_frames_rx, data_bytes_rx;
    uint64_t app_tx, app_rx, logical_bytes_tx, logical_bytes_rx;
    uint64_t controls_tx, controls_rx, credit_stalls, tcp_app_rx;
    uint64_t assembly_bytes, global_assembly_bytes;
    uint64_t post_calls, multi_posts, multi_wr;
};
void efs_rdma_message_stats(struct efs_rdma_conn *rc,struct efs_rdma_message_stats *out);
uint64_t efs_rdma_assembly_bytes(void);
void efs_rdma_tcp_violation(struct efs_rdma_conn *rc);

/* Complete application messages; borrowed frame until release or take.
 * One checked-out owner must serialize every send/progress/receive/teardown. */
int efs_rdma_message_ready(struct efs_rdma_conn *rc);
int efs_rdma_message_wait(struct efs_rdma_conn *rc,int timeout_ms);
/* The header and payload need not be adjacent. len includes the five-byte header. */
void *efs_rdma_message_frame(struct efs_rdma_conn *rc,uint32_t *len,void **payload);
void efs_rdma_message_release(struct efs_rdma_conn *rc);
/* efs_rmsg_rx_place on this connection; body NULL forgets it. */
void efs_rdma_message_place(struct efs_rdma_conn *rc, uint32_t hdr_len,
                            void *body, uint32_t body_len);
/* Body of the head message if it was received directly, else NULL. */
const void *efs_rdma_message_placed(struct efs_rdma_conn *rc, uint32_t *body_len);
void *efs_rdma_message_take(struct efs_rdma_conn *rc);
unsigned efs_rdma_message_capacity(struct efs_rdma_conn *rc);
int efs_rdma_message_poll_ms(struct efs_rdma_conn *rc);

/* Negotiated maximum logical frame, including five-byte application header. */
uint32_t efs_rdma_max_frame(struct efs_rdma_conn *rc);

/* Local QP number, for diagnostics: a peer that keeps sending to a QP this
 * side already destroyed gets no error anywhere, so teardown logs must name
 * the QP to be correlatable with the sender's dest_qpn. */
uint32_t efs_rdma_qpn(struct efs_rdma_conn *rc);

/* Number of live RDMA conns in this process (tests/validation). */
int efs_rdma_live_conns(void);

#endif
