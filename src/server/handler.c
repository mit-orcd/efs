#include "efs/record_decode.h"
#include "efs/settings.h"
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/compact_inode.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/rdma_message.h"
#include "efs/checksum.h"
#include "efs/store.h"
#include "efs/put_upload.h"
#include "efs/opid.h"
#include "efs/meta_cmd.h"
#include "efs/meta_apply.h"
#include "efs/raft.h"
#include "efs/version.h"
#include "efs/storage_capacity.h"
#include "server_internal.h"
#include "storage_port.h"
#include "not_running_reply.h"
#include "metadata_only.h"
#include "dest_fault.h"
#include <stdio.h>
#include <stdlib.h>
#include <stddef.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <poll.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <time.h>
#include "efs/telemetry.h"

/* Per-connection-thread arenas. Fragment PUTs/GETs used to each cost a
 * malloc/free pair per message; with ~144 conns at ~100K msg/s that showed
 * up as arena-lock contention. TLS arenas grow once and are reused for the
 * life of the conn thread; freed by server_handler_tls_cleanup on exit.
 * Frames larger than EFS_HANDLER_TLS_MAX (rare meta blobs) still malloc. */
#define EFS_HANDLER_TLS_MAX (1024 * 1024)

static __thread uint8_t *tls_inode;
static __thread uint8_t *tls_payload;
static __thread uint32_t tls_payload_cap;
static __thread uint8_t *tls_reply;
static __thread uint32_t tls_reply_cap;
__thread const struct efs_conn *efs_tls_req_conn;
__thread struct efs_append_hint efs_tls_append;

/* Optional op-id suffix on a directory RPC (protocol.h EFS_DIROP_OPID_LEN):
 * present iff the payload is exactly struct + suffix and names a real
 * identity. Anything else = no op-id (pre-I16 client). */
static const struct efs_opid_req *dirop_opid(const void *payload, uint32_t plen,
                                             uint32_t slen,
                                             struct efs_opid_req *q)
{
    if (plen != slen + EFS_OPID_WIRE_LEN)
        return NULL;
    efs_opid_req_unpack(q, (const uint8_t *)payload + slen);
    return efs_opid_req_valid(q) && q->id.session_epoch ? q : NULL;
}

void server_handler_tls_cleanup(void)
{
    free(tls_inode);
    tls_inode = NULL;
    free(tls_payload);
    tls_payload = NULL;
    tls_payload_cap = 0;
    free(tls_reply);
    tls_reply = NULL;
    tls_reply_cap = 0;
}

/* Wait for the next request on either channel of an RDMA-capable conn.
 * See efs_conn_wait_request (protocol.c) — kept out of this file so the
 * xprt test cannot drift from the server conn thread. */

/* A retired message ID (EFS_MSG_IS_RETIRED): this build has no handler, so
 * the sender learns it by a closed connection, never by silence. */
static int retired_refuse(uint8_t type)
{
    static uint64_t refused;
    uint64_t n = __atomic_add_fetch(&refused, 1, __ATOMIC_RELAXED);
    if (n <= 10 || !(n % 1000))
        efs_telemetry_log(0, "handler: refused retired message %u; this build does not "
                        "serve it; closing (%llu so far)\n",
                type, (unsigned long long)n);
    return 1;
}

/* W153: client metadata before formation. The cluster has no committed
 * membership, so no count, no group-2 voters and no namespace: refuse it
 * like a retired message (closed connection, one bounded log line). */
static int unformed_metadata(uint8_t type)
{
    switch (type) {
    case EFS_MSG_INODE_LOOKUP: case EFS_MSG_INODE_CREATE: case EFS_MSG_INODE_GETATTR:
    case EFS_MSG_INODE_READDIR: case EFS_MSG_INODE_UNLINK: case EFS_MSG_INODE_SETATTR:
    case EFS_MSG_INODE_LINK: case EFS_MSG_REPORT_CHUNKS: case EFS_MSG_INODE_GETCHUNKS:
    case EFS_MSG_INODE_APPEND: case EFS_MSG_INODE_LOOKUP_PATH: case EFS_MSG_INODE_HOLD:
    case EFS_MSG_INODE_FLOCK: case EFS_MSG_INODE_RENAME_AT: case EFS_MSG_XATTR:
    case EFS_MSG_INODE_WRITER_VIEW: case EFS_MSG_LANE_WRITER_VIEW: case EFS_MSG_LANE_BOOTSTRAP:
    case EFS_MSG_PUBLICATION: case EFS_MSG_PUBLICATION_STATUS: case EFS_MSG_PUBLICATION_RETIRE:
    case EFS_MSG_QUERY_SNAPSHOT: case EFS_MSG_CREATE_RETAINED: case EFS_MSG_RETAINED_ABANDON:
    case EFS_MSG_INODE_READLINK:
    case EFS_MSG_INODE_APPEND_HOLDERS:
        break;
    default:
        return 0;
    }
    if (server_raft_host_formed())
        return 0;
    static uint64_t refused;
    uint64_t n = __atomic_add_fetch(&refused, 1, __ATOMIC_RELAXED);
    if (n <= 10 || !(n % 1000))
        efs_telemetry_log(0, "handler: refused metadata message %u: the cluster is not formed; "
                        "start at least three members and run efs-mgmt raft-mkfs once; "
                        "closing (%llu so far)\n", type, (unsigned long long)n);
    return 1;
}

/* K395: what members send on their connections: the daemon's own requests and the client requests it forwards (the
 * unformed_metadata() set). A type missing here is logged, not refused; a run of the suites must print none. */
static int member_request_type(uint8_t type)
{
    switch (type) {
    case EFS_MSG_HEARTBEAT: case EFS_MSG_HELLO: case EFS_MSG_RAFT: case EFS_MSG_RAFT_MKFS:
    case EFS_MSG_DATA_COMMIT: case EFS_MSG_GET_CHUNK: case EFS_MSG_REBUILD_PUT:
    case EFS_MSG_PUT_ORPHAN_DELETE: case EFS_MSG_PUT_SEGMENT: case EFS_MSG_GET_SEGMENT:
    case EFS_MSG_SEGMENT_AUDIT: case EFS_MSG_PACK_OBJECT_READ: case EFS_MSG_GC_INODE_BATCH:
    case EFS_MSG_GC_FRAG_BATCH: case EFS_MSG_GC_SEGMENT_BATCH: case EFS_MSG_RECOVERY_SCAN:
    case EFS_MSG_STORAGE_SESSION_FENCE:
    case EFS_MSG_INODE_LOOKUP: case EFS_MSG_INODE_CREATE: case EFS_MSG_INODE_GETATTR:
    case EFS_MSG_INODE_READDIR: case EFS_MSG_INODE_UNLINK: case EFS_MSG_INODE_SETATTR:
    case EFS_MSG_INODE_LINK: case EFS_MSG_REPORT_CHUNKS: case EFS_MSG_INODE_GETCHUNKS:
    case EFS_MSG_INODE_APPEND: case EFS_MSG_INODE_LOOKUP_PATH: case EFS_MSG_INODE_HOLD:
    case EFS_MSG_INODE_FLOCK: case EFS_MSG_INODE_RENAME_AT: case EFS_MSG_XATTR:
    case EFS_MSG_INODE_WRITER_VIEW: case EFS_MSG_LANE_WRITER_VIEW: case EFS_MSG_LANE_BOOTSTRAP:
    case EFS_MSG_PUBLICATION: case EFS_MSG_PUBLICATION_STATUS: case EFS_MSG_PUBLICATION_RETIRE:
    case EFS_MSG_QUERY_SNAPSHOT: case EFS_MSG_CREATE_RETAINED: case EFS_MSG_RETAINED_ABANDON:
    case EFS_MSG_INODE_READLINK: case EFS_MSG_INODE_APPEND_HOLDERS:
    case EFS_MSG_INODE_ROWS_READ: case EFS_MSG_MEMBERSHIP_READ:
        return 1;
    default:
        return 0;
    }
}

static void member_type_unlisted_log(int fd, uint8_t type)
{
    struct sockaddr_in pa;
    socklen_t pl = sizeof(pa);
    char addr[INET_ADDRSTRLEN] = "?";
    if (getpeername(fd, (struct sockaddr *)&pa, &pl) == 0 && pa.sin_family == AF_INET)
        inet_ntop(AF_INET, &pa.sin_addr, addr, sizeof(addr));
    efs_telemetry_log(0, "member-pool: unlisted request type=%u from %s\n", type, addr);
}

/* K589: this member's stop cut a forward of this request, so it has no verdict. A request that carries an identity is
 * answered from its receipt when the mount sends it again: say NOT_PRIMARY, not ERROR. APPEND, HOLD, a blocking lock
 * and anything without an identity stay as they are. */
static void stop_cut_reply(uint8_t type, int identified, uint8_t *status, efs_node_id_t *primary, uint8_t *cut)
{
    /* a report's status changes too, but its mount ends EIO by itself and reads no mark */
    if (!efs_msg_stop_cut_marked(type) && type != EFS_MSG_REPORT_CHUNKS)
        return;
    if (!identified || !server_raft_host_request_cut())
        return;
    /* a forward loop (host_inode_forward) ends NOT_PRIMARY by itself after this member's cut: it is owed the mark too */
    if (*status == EFS_INODE_RPC_ERROR) {
        *status = EFS_INODE_RPC_NOT_PRIMARY;
        *primary = 0;
    } else if (*status != EFS_INODE_RPC_NOT_PRIMARY) {
        return;
    }
    if (cut)
        *cut = 1; /* the mount ends EIO, not EBUSY, if nothing later settles it */
    efs_telemetry_log(0, "handler: forward-cut type=%u why=stop\n", type);
}

/* K664: a read served while an image import was writing this member's store, or before its view was published, can
 * show zeros or an earlier state. Its reply is replaced by the one a member without a host sends: NOT_PRIMARY, no data.
 * -1: it cannot be replaced, so nothing is sent. */
static int stamped_send(struct efs_conn *conn, uint8_t type, const void *payload, uint32_t plen, uint64_t stamp,
                        uint8_t reply_type, const void *reply, uint32_t len)
{
    const int made = type != EFS_MSG_XATTR && efs_msg_stop_cut_marked(type) &&
        ((const struct efs_msg_inode_reply *)reply)->status == EFS_INODE_RPC_OK;
    int stable = server_raft_host_read_stable(stamp);
#if EFS_FAULTS
    /* test-only: take back one committed reply (a FIFO, held until written) or every one (a plain file) */
    if (made && stable) {
        const char *gate = getenv("EFS_FAULT_STALE_REPLY_FILE");
        struct stat st;
        if (gate && stat(gate, &st) == 0) {
            int fd = -1;
            if (S_ISFIFO(st.st_mode)) {
                char taken[4096];
                snprintf(taken, sizeof(taken), "%s.taken", gate);
                if (rename(gate, taken) == 0) {
                    fprintf(stderr, "handler: EFS_FAULT_STALE_REPLY_FILE held type=%u\n", type);
                    while ((fd = open(taken, O_RDONLY)) < 0 && errno == EINTR) {}
                    if (fd >= 0)
                        close(fd);
                    stable = 0;
                }
            } else {
                fprintf(stderr, "handler: EFS_FAULT_STALE_REPLY_FILE every type=%u\n", type);
                stable = 0;
            }
        }
    }
#endif
    if (stable) {
        efs_conn_send_msg(conn, reply_type, reply, len);
        return 0;
    }
    uint8_t other = 0;
    uint32_t n = 0;
    uint8_t *r = server_not_running_reply(type, payload, plen, &other, &n);
    if (!r)
        return -1;
    /* A success that is taken back was committed: the mount must not report it as never tried (K589's mark). Every
     * marked reply starts with struct efs_msg_inode_reply. */
    if (made)
        ((struct efs_msg_inode_reply *)r)->uncached = 1;
    efs_conn_send_msg(conn, other, r, n);
    free(r);
    return 0;
}

/* K664: whether a mutation's reply is looked at. A success was committed: it is taken back only where it carries what was
 * read from the store and the mount's resend is answered from the receipt. A refusal is final only if the request
 * proposed something; one read from a half-written store proposed nothing. */
static int import_replaces(int ok, int resendable)
{
    return ok ? resendable : !server_raft_host_request_proposed();
}

/* K590: a resend can need less than its first copy did, and be served by a member outside the group that decides the
 * first copy's transaction: the receipt cannot be read here and the answer is ERROR. A member of both groups reads it. */
static void unhosted_reply(uint8_t type, int identified, const void *req, uint32_t len, uint8_t reply_type,
                           struct efs_msg_inode_reply *r)
{
    switch (type) {
    case EFS_MSG_INODE_CREATE: case EFS_MSG_INODE_UNLINK: case EFS_MSG_INODE_LINK: case EFS_MSG_INODE_RENAME_AT:
    case EFS_MSG_INODE_SETATTR:
        break;
    default:
        return;
    }
    if (!identified || r->status != EFS_INODE_RPC_ERROR || !server_raft_host_request_unhosted())
        return;
    efs_telemetry_log(0, "handler: unhosted-coordinator type=%u forwarded to a member of both groups\n", type);
    server_raft_host_forward_dual(type, req, len, reply_type, r);
}

/* K1/W145 part 4: after a stop request a handler finishes the request in
 * hand, then closes its connection instead of reading the next one. Pooled
 * RDMA clients kept one handler alive for minutes by retrying a group read
 * that could no longer get a quorum (the TCP SHUT_RD wake never reaches the
 * RDMA channel). */
static int g_handlers_stopping;
static uint64_t g_handler_stop_closes;

void server_handlers_begin_stop(void)
{
    __atomic_store_n(&g_handlers_stopping, 1, __ATOMIC_RELEASE);
    /* An unmount handler waits for its fence workers, which wait on a stalled
     * member for up to the receive bound; the drain below waits for the handler. */
    server_raft_host_fence_wake();
}

int server_handlers_stopping(void)
{
    return __atomic_load_n(&g_handlers_stopping, __ATOMIC_ACQUIRE);
}

#if EFS_FAULTS
/* K146 (test only): EFS_FAULT_FLOCK_UN_FAIL_FILE names a file; the first unlock request that finds it deletes it
 * and is answered with an error, unexecuted (the lock stays held, the caller has no proof). Fires once. */
static int flock_un_fault(uint32_t op)
{
    const char *gate = getenv("EFS_FAULT_FLOCK_UN_FAIL_FILE");

    if (!gate || !(op & EFS_FLOCK_UN) || unlink(gate) != 0)
        return 0;
    /* sync: test-only fault or debug hook */
    fprintf(stderr, "handler: EFS_FAULT_FLOCK_UN_FAIL_FILE refused an unlock\n");
    return 1;
}
#endif

static int handler_stop_gate(void)
{
    if (!__atomic_load_n(&g_handlers_stopping, __ATOMIC_ACQUIRE))
        return 0;
    uint64_t n = __atomic_add_fetch(&g_handler_stop_closes, 1, __ATOMIC_RELAXED);
    if (n == 1 || !(n % 256))
        efs_telemetry_log(0, "handler: shutdown: closing connection before the next request "
                "(closed=%llu)\n", (unsigned long long)n);
    return 1;
}

#if EFS_FAULTS
/* Test only (tests/test_k401_remote.py, any transport). EFS_FAULT_GET_LOG gets "PORT INO CHUNK" per fragment GET,
 * PORT being the client's. While EFS_FAULT_GET_HOLD_FILE (line 1 ports, line 2 chunks, space on both sides of
 * each; "*" among the ports is every client, tests/test_k559_mounted.py) names both, the reply, already read from the drive, is not sent: LOG.hold gets "held CHUNK SECONDS 0"
 * and, after the send, "back CHUNK SECONDS BYTES". */
static void get_fault_line(const char *path, const char *line)
{
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd < 0 || write(fd, line, strlen(line)) != (ssize_t)strlen(line))
        abort();
    close(fd);
}

static void get_fault_mark(const char *what, uint32_t chunk, uint32_t bytes)
{
    char path[4096], line[96];
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    snprintf(path, sizeof(path), "%s.hold", getenv("EFS_FAULT_GET_LOG"));
    snprintf(line, sizeof(line), "%s %u %lld.%09ld %u\n", what, chunk, (long long)ts.tv_sec, ts.tv_nsec, bytes);
    get_fault_line(path, line);
}

/* 1 when this reply was held */
static int get_fault_hold(int sock, const struct efs_msg_get_chunk *req)
{
    const char *log = getenv("EFS_FAULT_GET_LOG"), *hold = getenv("EFS_FAULT_GET_HOLD_FILE");
    struct sockaddr_in peer;
    socklen_t len = sizeof(peer);
    char line[96], ports[2048], chunks[4096], port[16], chunk[16];
    int held = 0;
    if (!log || getpeername(sock, (struct sockaddr *)&peer, &len) != 0)
        return 0;
    snprintf(port, sizeof(port), " %u ", ntohs(peer.sin_port));
    snprintf(chunk, sizeof(chunk), " %u ", req->chunk_index);
    snprintf(line, sizeof(line), "%u %llu %u\n", ntohs(peer.sin_port), (unsigned long long)req->ino, req->chunk_index);
    get_fault_line(log, line);
    for (FILE *f; hold && (f = fopen(hold, "r")); usleep(2000)) { /* sync: test-only hold */
        int named = fgets(ports, sizeof(ports), f) && fgets(chunks, sizeof(chunks), f) &&
                    (strstr(ports, port) || strstr(ports, " * ")) && strstr(chunks, chunk);
        fclose(f);
        if (!named)
            break;
        if (!held)
            get_fault_mark("held", req->chunk_index, 0);
        held = 1;
    }
    return held;
}
#endif

void (*server_member_declared_hook)(void);
__thread int efs_tls_conn_member;

void server_handle_conn(struct efs_conn *conn)
{
    int member_first = 0; /* K395: the first request of a member-allowance connection is in */
    int fd = conn->fd;
    struct efs_decl_gate decl = {0}; /* W133: one declaration per connection */
#if EFS_FAULTS
    int answered_zero = 0;
#endif
    int close_conn = 0;
    while (!close_conn) {
        uint8_t type = 0;
        void *payload = NULL;
        uint32_t payload_len = 0;
        void *to_free = NULL;
        int rdma_frame = 0;
        int rc = 0;

        if (handler_stop_gate())
            break;
        int chan = efs_conn_wait_request(conn);
        if (chan < 0)
            break;
        conn->recv_chan = chan;
        if (efs_rdma_trace_on()) {
            static int nwait;
            int n = __sync_fetch_and_add(&nwait, 1);
            if (n < 8)
                efs_telemetry_log(0, "rdma-trace: wait_request chan=%s rc=%p\n",
                        chan == EFS_CONN_RDMA ? "RDMA" : "TCP",
                        (void *)conn->rc);
        }

        if (chan == EFS_CONN_RDMA) {
            /* Complete assembled request remains owned until the synchronous
             * switch finishes; physical segment buffers are already reposted. */
            int wr = efs_rdma_message_wait(conn->rc, -1);
            if (wr == EFS_ERR_AGAIN)
                continue; /* TCP side-channel has a request */
            if (wr != 0)
                break;
            uint32_t flen = 0;
            uint8_t *frame = efs_rdma_message_frame(conn->rc, &flen, &payload);
            if (!frame || flen < 5) {
                efs_rdma_message_release(conn->rc);
                break;
            }
            uint32_t nlen;
            memcpy(&nlen, frame, 4);
            nlen = ntohl(nlen);
            if (nlen == 0 || nlen > efs_rdma_max_frame(conn->rc)-4 || flen != 4 + nlen) {
                efs_rdma_message_release(conn->rc);
                break;
            }
            type = frame[4];
            payload_len = nlen - 1;
            /* Assembly placed typed payloads at their aligned base and
             * PUT data at the O_DIRECT boundary. Borrow until dispatch ends. */
            rdma_frame = 1;
        } else {
            uint32_t len = 0;
            if (efs_recv_all(fd, &len, sizeof(len)) != 0) {
                /* Idle SO_RCVTIMEO must not kill a pooled client fd. */
                if ((errno == EAGAIN || errno == EWOULDBLOCK) && efs_tls_conn_member && !member_first)
                    break; /* K395: a member connection that never asks anything gives its place back */
                if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)
                    continue;
                break;
            }
            len = ntohl(len);
            if (len == 0 || len > EFS_MSG_MAX_LEN)
                break;
            payload_len = len - 1;
            /* Reuse an aligned payload with the type in the byte before it.
             * Keep the allocation base for realloc and cleanup. On growth
             * still wait for the type before allocating from a length alone. */
            const size_t pad = __BIGGEST_ALIGNMENT__;
            if (payload_len && payload_len <= tls_payload_cap) {
                uint8_t *body = tls_payload + pad;
                if (efs_recv_all(fd, body - 1, len) != 0)
                    break;
                type = body[-1];
                payload = body;
            } else {
                if (efs_recv_all(fd, &type, 1) != 0)
                    break;
                if (payload_len) {
                    if (payload_len <= EFS_HANDLER_TLS_MAX) {
                        uint8_t *nb = realloc(tls_payload, pad + payload_len);
                        if (!nb)
                            break;
                        tls_payload = nb;
                        tls_payload_cap = payload_len;
                        payload = nb + pad;
                    } else {
                        payload = malloc(payload_len);
                        if (!payload)
                            break;
                        to_free = payload;
                    }
                    if (efs_recv_all(fd, payload, payload_len) != 0) {
                        free(to_free);
                        break;
                    }
                }
            }
        }

        /* W133: nothing but the declaration itself and HEARTBEAT is served
         * before an accepted CLIENT_HELLO; the gate answers declarations
         * and refuses everything else fail-closed (no reply, connection
         * closed, one logged line). Retired IDs are refused as retired. */
#if EFS_FAULTS
        /* K398 (test only): while EFS_FAULT_DECLARE_ZERO_FILE names an existing file this member answers a
         * declaration with cluster 0, as if it could not say, and logs every client frame that follows one. */
        const char *zero = getenv("EFS_FAULT_DECLARE_ZERO_FILE");
        if (type == EFS_MSG_CLIENT_HELLO && zero && access(zero, F_OK) == 0) {
            decl.zero_reply = 1;
            struct efs_msg_client_hello h = {0}; /* a mount: names a cluster, and is no daemon or efs-mgmt */
            memcpy(&h, payload, payload_len < sizeof(h) ? payload_len : sizeof(h));
            answered_zero = h.cluster != 0 && !h.features; /* a mount declares no flag */
        } else if (answered_zero) {
            fprintf(stderr, "handler: EFS_FAULT_DECLARE_ZERO_FILE: a frame followed, type=%u\n", type);
        }
#endif
        int gate = EFS_GATE_DISPATCH;
        if (!EFS_MSG_IS_RETIRED(type))
            gate = efs_decl_gate_frame(&decl, conn, type, payload, payload_len);
        if (gate == EFS_GATE_REFUSE)
            close_conn = 1;
        if (EFS_MSG_IS_RETIRED(type))
            close_conn = retired_refuse(type);
        else if (gate == EFS_GATE_DISPATCH && unformed_metadata(type))
            close_conn = 1;
        /* A refused frame gets no reply. (Rewriting its type to 0 used to
         * dispatch it as HEARTBEAT and answer a HEARTBEAT_ACK first.) */
        if (close_conn) {
            if (rdma_frame)
                efs_rdma_message_release(conn->rc);
            free(to_free);
            break;
        }
        server_raft_host_from_member(decl.server);
        if (gate == EFS_GATE_ANSWERED) {
            /* The declaration was answered by the gate; nothing to dispatch. */
            if (decl.server && !efs_tls_conn_member && server_member_declared_hook)
                server_member_declared_hook();
            if (efs_tls_conn_member && !member_first)
                efs_set_recv_timeout(fd, EFS_HB_DOWN_MS);
            if (rdma_frame)
                efs_rdma_message_release(conn->rc);
            free(to_free);
            continue;
        }
        /* Expand only after the declaration gate. Keep the original buffer
         * charged to its transport until the synchronous dispatch completes. */
        int missing_identity = 0;
        if (type == EFS_MSG_INODE_LOOKUP || type == EFS_MSG_INODE_CREATE) {
            if (!tls_inode)
                tls_inode = malloc(EFS_INODE_WIRE_MAX);
            if (!tls_inode) {
                if (rdma_frame)
                    efs_rdma_message_release(conn->rc);
                free(to_free);
                break;
            }
            int rc = efs_inode_unpack(type, payload, payload_len, tls_inode, &payload_len);
            if (rc != EFS_OK) {
                missing_identity = rc == EFS_ERR_UNREGISTERED;
                payload_len = 0;
            }
            payload = tls_inode;
        }
        if (efs_tls_conn_member && !member_first && type != EFS_MSG_RDMA_SETUP) {
            member_first = 1;
            efs_set_recv_timeout(fd, 0);
            if (!member_request_type(type))
                member_type_unlisted_log(fd, type);
        }
#if EFS_FAULTS
        int fault_held = 0;
        /* K114 fix 1 (test only): EFS_FAULT_HOLD_REQUEST_FILE holds "<message type> <offset> <byte> <fifo
         * path>" (offset -1: any body). The first request of that type whose body has <byte> at <offset>
         * is held before it is dispatched until the test opens the fifo for writing (a blocking open and
         * read: no timer), so the test can stop this member while the request is in flight and let the
         * first copy run late. Fires once. */
        {
            const char *gate = getenv("EFS_FAULT_HOLD_REQUEST_FILE");
            FILE *gf = gate ? fopen(gate, "r") : NULL;
            unsigned ht = 0, hb = 0;
            int ho = -1;
            char fifo[512];
            if (gf) {
                int ok = fscanf(gf, "%u %d %u %511s", &ht, &ho, &hb, fifo) == 4;
                fclose(gf);
                if (ok && ht == type &&
                    (ho < 0 || ((uint32_t)ho < payload_len && ((const uint8_t *)payload)[ho] == hb)) &&
                    unlink(gate) == 0) {
                    char b;
                    int fd;
                    /* sync: test-only fault or debug hook */
                    fprintf(stderr, "handler: EFS_FAULT_HOLD_REQUEST_FILE holds type=%u\n", type);
                    while ((fd = open(fifo, O_RDONLY)) < 0 && errno == EINTR) {}
                    fault_held = 1;
                    if (fd >= 0) {
                        while (read(fd, &b, 1) < 0 && errno == EINTR) {}
                        close(fd);
                    }
                    fprintf(stderr, "handler: EFS_FAULT_HOLD_REQUEST_FILE released type=%u\n", type);
                }
            }
        }
#endif
        /* A member whose host is not running answers every host-backed request
         * NOT_PRIMARY without a hint, here and nowhere else. */
        int not_running;
        if (g_server->member_mode == EFS_MEMBER_MODE_METADATA &&
            metadata_only_rpc_refused(type, payload, payload_len)) {
            const uint8_t reply[EFS_MODE_REFUSED_LEN] = { EFS_MODE_REFUSED_CODE, type };
            not_running = efs_conn_send_msg(conn, EFS_MSG_MODE_REFUSED, reply, sizeof(reply))
                          == 0 ? 1 : -1;
        } else {
            not_running = server_answer_not_running(conn, type, payload, payload_len);
        }
        if (not_running < 0)
            close_conn = 1;
        if (!not_running) {
        uint64_t stamp = server_raft_host_read_stamp();
        server_raft_host_request_stamp(stamp);
        server_raft_host_request_begin();
        switch (type) {
        case EFS_MSG_HEARTBEAT: {
            efs_conn_send_msg(conn, EFS_MSG_HEARTBEAT_ACK, NULL, 0);
            break;
        }
        case EFS_MSG_HELLO: {
            /* Legacy (pre-build-id) HELLO is shorter than the current struct;
             * refuse it too — a node we cannot identify by build must not
             * join the placement ring. */
            if (payload_len >= sizeof(uint32_t)) {
                struct efs_msg_hello decoded = {0};
                struct efs_msg_hello *h = &decoded;
                int version_ok = efs_peer_hello_decode(payload, payload_len, h) == EFS_OK;
                /* Diagnostics never dereference a short/unaligned input or
                 * print an unterminated peer-provided field. */
                if (!version_ok && payload)
                    memcpy(h, payload, payload_len < sizeof(*h) ? payload_len : sizeof(*h));
                h->addr[sizeof(h->addr)-1] = 0;
                h->build_id[sizeof(h->build_id)-1] = 0;
                if (!version_ok) {
                    /* Heap: hello_ack embeds nodes[EFS_MAX_NODES] (~68 KiB at 16). */
                    struct efs_msg_hello_ack *rej = calloc(1, sizeof(*rej));
                    if (!rej)
                        break;
                    pthread_mutex_lock(&g_server->lock);
                    rej->epoch = g_server->epoch;
                    pthread_mutex_unlock(&g_server->lock);
                    rej->assigned_id = 0;
                    rej->mode = g_server->member_mode;
                    rej->reject_reason = EFS_HELLO_REJECT_VERSION;
                    strncpy(rej->build_id, EFS_BUILD_ID, sizeof(rej->build_id) - 1);
                    efs_telemetry_log(0,
                            "HELLO rejected: node (%s:%u) runs build '%s' "
                            "(version 0x%x); this node is build '%s' "
                            "(version 0x%x) — refusing join\n",
                            payload_len >= offsetof(struct efs_msg_hello, port) +
                                          sizeof(h->port)
                                ? h->addr : "?",
                            payload_len >= offsetof(struct efs_msg_hello, port) +
                                          sizeof(h->port)
                                ? h->port : 0,
                            payload_len >= sizeof(struct efs_msg_hello)
                                ? h->build_id : "<pre-build-id>",
                            payload_len >= sizeof(h->version) ? h->version : 0,
                            EFS_BUILD_ID, EFS_VERSION_PACK);
                    efs_conn_send_msg(conn, EFS_MSG_HELLO_ACK, rej, sizeof(*rej));
                    free(rej);
                    break;
                }
                if (!efs_hello_mode_matches(g_server->member_mode, h->mode)) {
                    efs_telemetry_log(0, "member mode mismatch: refused %s:%u (%s member; this cluster is %s)\n",
                            h->addr, h->port, member_mode_name(h->mode), member_mode_name(g_server->member_mode));
                    struct efs_msg_hello_ack *rej = calloc(1, sizeof(*rej));
                    if (!rej)
                        break;
                    rej->mode = g_server->member_mode;
                    rej->reject_reason = EFS_HELLO_REJECT_MODE;
                    strncpy(rej->build_id, EFS_BUILD_ID, sizeof(rej->build_id) - 1);
                    efs_conn_send_msg(conn, EFS_MSG_HELLO_ACK, rej, sizeof(*rej));
                    free(rej);
                    break;
                }
                /* K33 (M4', M5): a joining store (no node id) never enters
                 * the node table: it is told to wait, to promise the seed's
                 * formation proposal, or given the committed revision that
                 * names it, or refused. */
                if (h->node_id == 0) {
                    char haddr[sizeof(h->addr)];
                    memcpy(haddr, h->addr, sizeof(haddr));
                    haddr[sizeof(haddr) - 1] = '\0';
                    struct efs_msg_hello_ack *ja = calloc(1, sizeof(*ja));
                    if (!ja)
                        break;
                    strncpy(ja->build_id, EFS_BUILD_ID, sizeof(ja->build_id) - 1);
                    server_member_hello_join(haddr, h->port, h->token, ja);
                    ja->mode = g_server->member_mode;
                    efs_conn_send_msg(conn, EFS_MSG_HELLO_ACK, ja, sizeof(*ja));
                    free(ja);
                    break;
                }
                /* W153/K33 (M5): a formed cluster admits its committed members
                 * at their committed endpoint and store; anything else is
                 * refused and the sender exits. Before formation the seed's
                 * and the promised stores of its cluster form the table. */
                {
                    char haddr[sizeof(h->addr)];
                    uint32_t committed = 0;
                    memcpy(haddr, h->addr, sizeof(haddr));
                    haddr[sizeof(haddr) - 1] = '\0';
                    uint32_t why = server_member_hello(h->node_id, haddr, h->port, h->token,
                                                       h->cluster, h->flags, &committed);
                    if (why != EFS_HELLO_REJECT_NONE) {
                        struct efs_msg_hello_ack *rej = calloc(1, sizeof(*rej));
                        if (!rej)
                            break;
                        rej->mode = g_server->member_mode;
                        rej->reject_reason = why;
                        rej->node_count = committed;
                        strncpy(rej->build_id, EFS_BUILD_ID, sizeof(rej->build_id) - 1);
                        if (why == EFS_HELLO_REJECT_FORMED)
                            efs_telemetry_log(0, "HELLO refused: node %u (%s:%u, store %016llx) cannot "
                                    "be a member of this cluster (%u members): its id or "
                                    "endpoint belongs to another store, or it belongs to "
                                    "another cluster\n", h->node_id, haddr, h->port,
                                    (unsigned long long)h->token, committed);
                        efs_conn_send_msg(conn, EFS_MSG_HELLO_ACK, rej, sizeof(*rej));
                        free(rej);
                        break;
                    }
                }
                pthread_mutex_lock(&g_server->lock);

                /* Update existing entry or append a new one; never duplicate. */
                uint32_t idx = g_server->node_count;
                int changed = 0;
                int accepted = 0;
                int dup = 0;
                for (uint32_t i = 0; i < g_server->node_count; i++) {
                    if (g_server->nodes[i].id == h->node_id) {
                        idx = i;
                        break;
                    }
                }
                if (idx < g_server->node_count && g_server->nodes[idx].token &&
                    g_server->nodes[idx].token != h->token) {
                    /* K33 (M2): before formation one store per node id. */
                    efs_telemetry_log(0, "HELLO refused: node id %u is held by store %016llx at "
                            "%s:%u; %s:%u announces store %016llx\n", h->node_id,
                            (unsigned long long)g_server->nodes[idx].token,
                            g_server->nodes[idx].addr, g_server->nodes[idx].port, h->addr,
                            h->port, (unsigned long long)h->token);
                    idx = EFS_MAX_NODES + 1; /* neither refreshed nor appended */
                    dup = 1;
                } else if (idx < g_server->node_count) {
                    /* Refresh an already-known peer. */
                    struct efs_node *n = &g_server->nodes[idx];
                    if (n->port != h->port ||
                        strcmp(n->addr, h->addr) != 0 ||
                        strcmp(n->storage_path, h->storage_path) != 0 ||
                        n->quota != h->quota || n->used != h->used) {
                        changed = 1;
                    }
                    strncpy(n->addr, h->addr, sizeof(n->addr) - 1);
                    n->port = h->port;
                    strncpy(n->storage_path, h->storage_path,
                            sizeof(n->storage_path) - 1);
                    n->quota = h->quota;
                    n->used = h->used;
                    if (n->token != h->token)
                        changed = 1;
                    n->token = h->token;
                    accepted = 1;
                } else if (idx == g_server->node_count && g_server->node_count < EFS_MAX_NODES) {
                    struct efs_node *n = &g_server->nodes[g_server->node_count];
                    n->id = h->node_id;
                    strncpy(n->addr, h->addr, sizeof(n->addr) - 1);
                    n->port = h->port;
                    strncpy(n->storage_path, h->storage_path,
                            sizeof(n->storage_path) - 1);
                    n->quota = h->quota;
                    n->used = h->used;
                    n->token = h->token;
                    g_server->node_count++;
                    changed = 1;
                    accepted = 1;
                }

                server_dedupe_nodes_locked(g_server);
                server_heartbeat_apply_locked(g_server);
                /* Heap: hello_ack embeds nodes[EFS_MAX_NODES] (~68 KiB at 16). */
                struct efs_msg_hello_ack *ack = calloc(1, sizeof(*ack));
                if (!ack) {
                    pthread_mutex_unlock(&g_server->lock);
                    break;
                }
                ack->mode = g_server->member_mode;
                ack->epoch = g_server->epoch;
                /* assigned_id == 0 means reject (e.g. cluster at capacity). */
                ack->assigned_id = accepted ? h->node_id : 0;
                ack->reject_reason = accepted ? EFS_HELLO_REJECT_NONE
                                     : dup ? EFS_HELLO_REJECT_FORMED : EFS_HELLO_REJECT_FULL;
                strncpy(ack->build_id, EFS_BUILD_ID, sizeof(ack->build_id) - 1);
                ack->node_count = g_server->node_count;
                memcpy(ack->nodes, g_server->nodes, sizeof(g_server->nodes));
                /* Persist only when membership / addressing actually changed,
                 * and never under the lock (fsync would stall every handler). */
                if (changed)
                    server_nodes_mark_dirty(g_server);
                pthread_mutex_unlock(&g_server->lock);
                server_nodes_flush_dirty(g_server);
                efs_conn_send_msg(conn, EFS_MSG_HELLO_ACK, ack, sizeof(*ack));
                free(ack);
                /* Converge the placement ring: relay this membership change to
                 * every other peer (HELLO only updates the contacted node). */
                if (changed && !(h->flags & EFS_HELLO_F_RELAY))
                    server_gossip_membership(g_server, h);
            }
            break;
        }
        case EFS_MSG_GET_CHUNK: {
            if (payload_len >= sizeof(struct efs_msg_get_chunk)) {
                struct efs_msg_get_chunk *req = payload;
                uint64_t io_t0 = efs_iostats_measure_us();
                pthread_mutex_lock(&g_server->lock);
                struct efs_export *ex =
                    server_export_acquire_or_create_locked(g_server,
                                                          req->export_id);
                pthread_mutex_unlock(&g_server->lock);

                uint32_t frag_len = server_frag_len(ex, req->ino);
                /* The fragment is read into the reply buffer — no per-GET
                 * malloc. Over RDMA that buffer is the connection's
                 * registered send slot, so the reply is not copied again. */
                uint32_t need = 1 + EFS_SUM_SIZE + frag_len;
                uint8_t *reply = NULL;
                int rdma_buf = 0;
                if (chan == EFS_CONN_RDMA) {
                    reply = efs_rdma_send_buf(conn->rc, need);
                    if (reply)
                        rdma_buf = 1;
                }
                if (!reply) {
                    if (tls_reply_cap < need) {
                        uint8_t *nb = realloc(tls_reply, need);
                        if (!nb) {
                            uint8_t err = EFS_GET_CHUNK_ERROR;
                            efs_conn_send_msg(conn, EFS_MSG_GET_CHUNK_REPLY, &err, 1);
                            efs_iostats_add(EFS_IOSTAT_GET, 0,
                                            efs_iostats_measure_us() - io_t0, 1);
                            server_export_put(g_server, ex);
                            break;
                        }
                        tls_reply = nb;
                        tls_reply_cap = need;
                    }
                    reply = tls_reply;
                }
                uint32_t out_len = 1;
                if (!ex || server_test_dest_fault("get")) {
                    reply[0] = EFS_GET_CHUNK_ERROR;
                } else {
                    uint32_t data_len = 0;
                    uint8_t *dptr = reply + 1 + EFS_SUM_SIZE;
                    int sum_ok = 0;
                    struct efs_store st;
                    struct efs_nvme_store nctx;
                    struct efs_frag_id fid = {
                        .export_id = ex->id,
                        .ino = req->ino,
                        .chunk_index = req->chunk_index,
                        .fragment_index = req->fragment_index,
                        .chunk_generation = req->chunk_generation,
                    };
                    data_len = server_frag_len(ex, req->ino);
                    efs_store_nvme_bind(&st, &nctx, g_server, ex);
                    rc = efs_store_get(&st, &fid, dptr, &data_len,
                                       reply + 1, &sum_ok);
                    /* I25: the store verified the fragment record (format,
                     * identity = this request's export/ino/ci/fi/generation,
                     * length) and, for data fragments, the payload hash
                     * before returning OK; reply+1 is the payload digest.
                     * A refused fragment is reported as INTEGRITY, never
                     * served; repair is a control-plane job (W74). */
                    if (rc == EFS_OK && sum_ok) {
                        reply[0] = EFS_GET_CHUNK_OK;
                        out_len = 1 + EFS_SUM_SIZE + data_len;
                    } else if (rc == EFS_ERR_FRAG_FORMAT ||
                               rc == EFS_ERR_FRAG_IDENTITY ||
                               rc == EFS_ERR_CHECKSUM) {
                        reply[0] = EFS_GET_CHUNK_INTEGRITY;
                    } else {
                        reply[0] = EFS_GET_CHUNK_NOT_FOUND;
                    }
                }

#if EFS_FAULTS
                int get_held = get_fault_hold(conn->fd, req);
#endif
                if (rdma_buf)
                    efs_rdma_send_commit(conn->rc, reply,
                                         EFS_MSG_GET_CHUNK_REPLY, out_len);
                else
                    efs_conn_send_msg(conn, EFS_MSG_GET_CHUNK_REPLY, reply,
                                      out_len);
#if EFS_FAULTS
                if (get_held)
                    get_fault_mark("back", req->chunk_index, out_len);
#endif
                efs_iostats_add(EFS_IOSTAT_GET,
                                reply[0] == EFS_GET_CHUNK_OK
                                    ? out_len - 1 - EFS_SUM_SIZE
                                    : 0,
                                efs_iostats_measure_us() - io_t0,
                                reply[0] != EFS_GET_CHUNK_OK);
                server_export_put(g_server, ex);
            }
            break;
        }
        case EFS_MSG_PUT_CHUNK: {
            /* K13: the one data PUT. The header names an ADMITTED ticket;
             * server_put_upload validates it, the session storage fence and
             * the exact fragment bytes before storing. Nothing else stores. */
            uint64_t start=efs_iostats_measure_us();
            uint8_t reply[EFS_PUT_REPLY_LEN],path=0xff;
            int result=server_put_upload(g_server,payload,payload_len,&path);
            struct efs_put_full full;
            result=server_full_answer(g_server,result,&full);
            /* Read after the store: the open epoch is never earlier than the
             * fragment's own, so the position can only over-state it. */
            efs_put_reply_encode(result,path,g_server->put_boot_epoch,
                                 result==EFS_OK?server_put_sync_position(g_server,path):0,&full,reply);
            efs_conn_send_msg(conn,EFS_MSG_PUT_CHUNK_REPLY,reply,sizeof(reply));
            efs_iostats_add(EFS_IOSTAT_PUT,result==EFS_OK?payload_len-EFS_PUT_UPLOAD_HEADER_LEN:0,
                efs_iostats_measure_us()-start,result!=EFS_OK);
            if(result==EFS_OK)server_fault_crash_point("put-acked");
            break;
        }
        case EFS_MSG_REBUILD_PUT: {
            /* W154 rebuild of a published object's missing fragment: the
             * durable degraded mark, not a ticket, authorizes it (K13). */
            uint8_t reply[EFS_PUT_REPLY_LEN],path=0xff;
            int result=server_test_dest_fault("rebuild");
            if(result==EFS_OK)result=server_rebuild_put(g_server,payload,payload_len,&path);
            struct efs_put_full full;
            result=server_full_answer(g_server,result,&full);
            efs_put_reply_encode(result,path,g_server->put_boot_epoch,0,&full,reply);
            efs_conn_send_msg(conn,EFS_MSG_REBUILD_PUT_REPLY,reply,sizeof(reply));
            break;
        }
        case EFS_MSG_PUT_ORPHAN_DELETE: {
            /* D31 + K133: a pass's abandoned fragments, each deleted only
             * behind this member's durable stream floor. */
            struct efs_msg_put_orphan_delete_reply reply;
            server_put_orphan_delete(g_server, payload, payload_len, &reply);
            efs_conn_send_msg(conn, EFS_MSG_PUT_ORPHAN_DELETE_REPLY, &reply, sizeof(reply));
            break;
        }
        case EFS_MSG_GC_INODE_BATCH: {
            /* W124: journal-first acceptance of a reaped-inode batch. Each
             * rc is OK only once the record is fsynced and its fence set. */
            uint64_t start = efs_iostats_measure_us();
            const struct efs_msg_gc_inode_batch *req=payload;
            uint32_t cnt = payload_len >= sizeof(*req) ? req->count : 0;
            int ok = payload_len >= sizeof(*req) && cnt && cnt <= EFS_GC_INODE_BATCH_MAX &&
                     payload_len == sizeof(*req) + (size_t)cnt * 16u;
            size_t rlen = sizeof(struct efs_msg_gc_inode_batch_reply) + (size_t)(ok ? cnt : 0) * 4u;
            struct efs_msg_gc_inode_batch_reply *rep = calloc(1, rlen);
            struct efs_reclaim_item *items = ok ? calloc(cnt, sizeof(*items)) : NULL;
            if (!rep || (ok && !items)) {
                free(rep); free(items);
                struct efs_msg_gc_inode_batch_reply e={0};
                efs_conn_send_msg(conn,EFS_MSG_GC_INODE_BATCH_REPLY,&e,sizeof(e));
                break;
            }
            if (ok) {
                rep->count = cnt;
                for (uint32_t i = 0; i < cnt; i++) {
                    items[i] = (struct efs_reclaim_item){.export_id=req->export_id,
                        .ino=req->items[i].ino,.generation=req->items[i].generation};
                    rep->rc[i] = EFS_ERR_BUSY;
                }
                (void)server_reclaim_accept(g_server, items, cnt, rep->rc);
            }
            efs_iostats_add(EFS_IOSTAT_GC_DELETE, 0, efs_iostats_measure_us() - start, !ok);
            efs_conn_send_msg(conn,EFS_MSG_GC_INODE_BATCH_REPLY,rep,(uint32_t)rlen);
            free(items);
            free(rep);
            break;
        }
        case EFS_MSG_PUT_SEGMENT: {
            /* W125: one packed segment fragment from the group's packer. */
            struct efs_msg_segment_put_reply rep = {.rc = server_segment_put(g_server, payload, payload_len)};
            efs_conn_send_msg(conn, EFS_MSG_PUT_SEGMENT_REPLY, &rep, sizeof(rep));
            break;
        }
        case EFS_MSG_SEGMENT_AUDIT: {
            /* K37: verify the named segment fragments placed on this node. */
            uint8_t *reply = NULL;
            uint32_t rlen = 0;
            server_segment_audit(g_server, payload, payload_len, &reply, &rlen);
            if (!reply) { close_conn = 1; break; }
            efs_conn_send_msg(conn, EFS_MSG_SEGMENT_AUDIT_REPLY, reply, rlen);
            free(reply);
            break;
        }
        case EFS_MSG_GET_SEGMENT: {
            uint8_t *reply = NULL;
            uint32_t rlen = 0;
            if (server_segment_get(g_server, payload, payload_len, &reply, &rlen) != EFS_OK || !reply) {
                uint8_t e[EFS_SEGMENT_GET_REPLY] = {0};
                uint32_t v = (uint32_t)EFS_ERR_INVAL;
                e[0] = (uint8_t)(v >> 24); e[1] = (uint8_t)(v >> 16); e[2] = (uint8_t)(v >> 8); e[3] = (uint8_t)v;
                efs_conn_send_msg(conn, EFS_MSG_GET_SEGMENT_REPLY, e, sizeof(e));
                free(reply);
                break;
            }
            efs_conn_send_msg(conn, EFS_MSG_GET_SEGMENT_REPLY, reply, rlen);
            free(reply);
            break;
        }
        case EFS_MSG_GC_SEGMENT_BATCH: {
            /* W125: journal-first acceptance of retired segments. Each rc is
             * OK only once the record is fsynced and the fence installed. */
            const uint8_t *q = payload;
            uint32_t cnt = payload_len >= 8 ? ((uint32_t)q[4] << 24 | (uint32_t)q[5] << 16 |
                                               (uint32_t)q[6] << 8 | q[7]) : 0;
            int ok = payload_len >= 8 && cnt && cnt <= EFS_GC_SEGMENT_BATCH_MAX &&
                     payload_len == 8u + (size_t)cnt * 16u;
            size_t rlen = sizeof(struct efs_msg_gc_inode_batch_reply) + (size_t)(ok ? cnt : 0) * 4u;
            struct efs_msg_gc_inode_batch_reply *rep = calloc(1, rlen);
            struct efs_reclaim_item *items = ok ? calloc(cnt, sizeof(*items)) : NULL;
            if (!rep || (ok && !items)) {
                free(rep); free(items);
                struct efs_msg_gc_inode_batch_reply e = {0};
                efs_conn_send_msg(conn, EFS_MSG_GC_SEGMENT_BATCH_REPLY, &e, sizeof(e));
                break;
            }
            if (ok) {
                rep->count = cnt;
                for (uint32_t i = 0; i < cnt; i++) {
                    uint64_t id = 0, gen = 0;
                    for (int b = 0; b < 8; b++) {
                        id = id << 8 | q[8 + 16 * i + b];
                        gen = gen << 8 | q[16 + 16 * i + b];
                    }
                    items[i] = (struct efs_reclaim_item){.export_id = EFS_RECLAIM_SEGMENT_EID(q[0]),
                        .ino = id, .generation = gen, .kind = EFS_RECLAIM_SEGMENT};
                    rep->rc[i] = EFS_ERR_BUSY;
                }
                (void)server_reclaim_accept(g_server, items, cnt, rep->rc);
            }
            efs_conn_send_msg(conn, EFS_MSG_GC_SEGMENT_BATCH_REPLY, rep, (uint32_t)rlen);
            free(items);
            free(rep);
            break;
        }
        case EFS_MSG_GC_FRAG_BATCH: {
            /* W125: journal-first acceptance of superseded fragments; rc OK
             * once fsynced in the journal (deletion follows, checksum-guarded). */
            const uint8_t *q = payload;
            uint32_t eid = 0, cnt = 0;
            if (payload_len >= 8) {
                for (int b = 0; b < 4; b++) { eid = eid << 8 | q[b]; cnt = cnt << 8 | q[4 + b]; }
            }
            int ok = payload_len >= 8 && eid && cnt && cnt <= EFS_GC_FRAG_BATCH_MAX &&
                     payload_len == 8u + (size_t)cnt * EFS_GC_FRAG_ITEM_BYTES;
            size_t rlen = sizeof(struct efs_msg_gc_inode_batch_reply) + (size_t)(ok ? cnt : 0) * 4u;
            struct efs_msg_gc_inode_batch_reply *rep = calloc(1, rlen);
            struct efs_reclaim_item *items = ok ? calloc(cnt, sizeof(*items)) : NULL;
            if (!rep || (ok && !items)) {
                free(rep); free(items);
                struct efs_msg_gc_inode_batch_reply e = {0};
                efs_conn_send_msg(conn, EFS_MSG_GC_FRAG_BATCH_REPLY, &e, sizeof(e));
                break;
            }
            if (ok) {
                rep->count = cnt;
                for (uint32_t i = 0; i < cnt; i++) {
                    const uint8_t *m = q + 8 + (size_t)i * EFS_GC_FRAG_ITEM_BYTES;
                    uint64_t ino = 0, gen = 0;
                    uint32_t ci = 0;
                    for (int b = 0; b < 8; b++) { ino = ino << 8 | m[b]; gen = gen << 8 | m[8 + b]; }
                    for (int b = 0; b < 4; b++) ci = ci << 8 | m[16 + b];
                    items[i] = (struct efs_reclaim_item){.export_id = eid, .ino = ino, .generation = gen,
                        .kind = EFS_RECLAIM_SUPERSEDED, .chunk = ci, .fragment = m[20]};
                    memcpy(items[i].sum, m + 24, EFS_SUM_SIZE);
                    rep->rc[i] = EFS_ERR_BUSY;
                }
                (void)server_reclaim_accept(g_server, items, cnt, rep->rc);
            }
            efs_conn_send_msg(conn, EFS_MSG_GC_FRAG_BATCH_REPLY, rep, (uint32_t)rlen);
            free(items);
            free(rep);
            break;
        }
        case EFS_MSG_STORAGE_SESSION_FENCE: {
            struct efs_msg_storage_session_fence_reply reply={.rc=EFS_ERR_INVAL};
            if(payload_len==sizeof(struct efs_msg_storage_session_fence))
                server_raft_host_storage_session_fence(payload,&reply);
            efs_conn_send_msg(conn,EFS_MSG_STORAGE_SESSION_FENCE_REPLY,&reply,sizeof(reply));
            break;
        }
        case EFS_MSG_INODE_ROWS_READ: {
            const struct efs_msg_inode_rows_read *q = payload;
            struct efs_msg_inode_rows_read_reply *rep = calloc(1, sizeof(*rep));
            if (!rep) { close_conn = 1; break; }
            rep->rc = EFS_ERR_INVAL;
            size_t head = offsetof(struct efs_msg_inode_rows_read, ino);
            if (payload_len >= head && q->count <= EFS_INODE_ROWS_MAX &&
                payload_len == head + q->count * sizeof(q->ino[0]))
                server_raft_host_inode_rows_serve(q, rep);
            if (!server_raft_host_read_stable(stamp)) {
                memset(rep, 0, sizeof(*rep));
                rep->rc = EFS_ERR_NOT_PRIMARY;
            }
            efs_conn_send_msg(conn, EFS_MSG_INODE_ROWS_READ_REPLY, rep, sizeof(*rep));
            free(rep);
            break;
        }
        case EFS_MSG_PACK_OBJECT_READ: {
            struct efs_msg_pack_object_read_reply *rep = calloc(1, sizeof(*rep));
            if (!rep) { close_conn = 1; break; }
            rep->rc = EFS_ERR_INVAL;
            if (payload_len == sizeof(struct efs_msg_pack_object_read))
                server_raft_host_pack_object_serve(payload, rep);
            if (!server_raft_host_read_stable(stamp)) {
                memset(rep, 0, sizeof(*rep));
                rep->rc = EFS_ERR_NOT_PRIMARY;
            }
            efs_conn_send_msg(conn, EFS_MSG_PACK_OBJECT_READ_REPLY, rep, sizeof(*rep));
            free(rep);
            break;
        }
        case EFS_MSG_RECOVERY_SCAN: {
            /* K36: a recovering member's inventory page of a group it does
             * not host; answered only by a hosting member, never forwarded. */
            uint8_t *rep = NULL;
            uint32_t rlen = 0;
            server_raft_host_recovery_scan_serve(payload, payload_len, &rep, &rlen);
            if (!rep) { close_conn = 1; break; }
            if (rlen >= sizeof(struct efs_msg_recovery_scan_reply) && !server_raft_host_read_stable(stamp)) {
                struct efs_msg_recovery_scan_reply moved;
                memcpy(&moved, rep, sizeof(moved));
                moved.rc = EFS_ERR_NOT_PRIMARY;
                moved.n = 0; /* next stays where the request asked */
                memcpy(rep, &moved, sizeof(moved));
                rlen = sizeof(moved);
            }
            efs_conn_send_msg(conn, EFS_MSG_RECOVERY_SCAN_REPLY, rep, rlen);
            free(rep);
            break;
        }
        case EFS_MSG_PACK_COMPACT: {
            struct efs_msg_pack_compact_reply rep = {.rc = EFS_ERR_INVAL};
            if (payload_len == sizeof(struct efs_msg_pack_compact))
                server_packer_compact_request(payload, &rep);
            efs_conn_send_msg(conn, EFS_MSG_PACK_COMPACT_REPLY, &rep, sizeof(rep));
            break;
        }
        case EFS_MSG_GC_STATUS: {
            struct efs_msg_gc_status_reply rep;
            server_gc_status(g_server, &rep);
            efs_conn_send_msg(conn, EFS_MSG_GC_STATUS_REPLY, &rep, sizeof(rep));
            break;
        }
        case EFS_MSG_XATTR: {
            struct efs_msg_xattr_reply rep;
            uint32_t rlen = (uint32_t)offsetof(struct efs_msg_xattr_reply, data);
            struct efs_msg_xattr *req;
            const uint8_t *name, *val;
            uint32_t body;

            memset(&rep, 0, rlen);
            rep.status = EFS_INODE_RPC_INVAL;
            if (payload_len >= sizeof(struct efs_msg_xattr)) {
                req = payload;
                body = (uint32_t)req->nlen + req->vlen;
                /* SET/REMOVE require the full request identity; no legacy suffix. */
                uint32_t sess = (req->op == EFS_XATTR_SET ||
                                 req->op == EFS_XATTR_REMOVE) ? EFS_OPID_WIRE_LEN : 0;
                if (req->nlen <= EFS_XATTR_NAME_MAX &&
                    req->vlen <= EFS_XATTR_VALUE_MAX &&
                    payload_len == sizeof(*req) + body + sess) {
                    struct efs_opid_req q = {0};
                    const struct efs_opid_req *request = NULL;
                    name = (const uint8_t *)payload + sizeof(*req);
                    val = name + req->nlen;
                    if (sess) {
                        efs_opid_req_unpack(&q, val + req->vlen);
                        request = &q;
                    }
                    server_raft_host_xattr(req->ino, req->op, req->flags, name,
                                           req->nlen, val, req->vlen, request,
                                           &rep, &rlen);
                    stop_cut_reply(type, request != NULL, &rep.status, &rep.primary_id,
                                   (uint8_t *)&rep + offsetof(struct efs_msg_inode_reply, uncached));
                } else if (sess && req->nlen <= EFS_XATTR_NAME_MAX &&
                           req->vlen <= EFS_XATTR_VALUE_MAX &&
                           payload_len == sizeof(*req) + body) {
                    rep.status = EFS_INODE_RPC_UNREGISTERED;
                }
            }
            const struct efs_msg_xattr *op = payload;
            if (payload_len >= sizeof(*op) && (op->op == EFS_XATTR_GET || op->op == EFS_XATTR_LIST)) {
                if (stamped_send(conn, EFS_MSG_XATTR, payload, payload_len, stamp, EFS_MSG_XATTR_REPLY, &rep, rlen) < 0)
                    close_conn = 1;
            } else if (import_replaces(rep.status == EFS_INODE_RPC_OK, 0)) {
                if (stamped_send(conn, EFS_MSG_XATTR, payload, payload_len, stamp, EFS_MSG_XATTR_REPLY, &rep, rlen) < 0)
                    close_conn = 1;
            } else {
                efs_conn_send_msg(conn, EFS_MSG_XATTR_REPLY, &rep, rlen);
            }
            break;
        }
        case EFS_MSG_BENCH_PUT: {
            /* Network bench: accept mount-shaped PUT payload, ACK, discard. */
            uint8_t reply = EFS_BENCH_PUT_ERROR;
            if (payload_len >= sizeof(struct efs_msg_bench_put)) {
                struct efs_msg_bench_put *req = payload;
                if (payload_len >= sizeof(*req) + req->data_len)
                    reply = EFS_BENCH_PUT_OK;
            }
            efs_conn_send_msg(conn, EFS_MSG_BENCH_PUT_REPLY, &reply, 1);
            break;
        }
        case EFS_MSG_LIST_NODES: {
            /* Local snapshot only. Do not RPC peers here: after a bounce,
             * meta-rebuild owns the peer pool and a 30s STATUS-per-peer
             * made LIST_NODES miss the client timeout (fuse could not mount).
             * efs-mgmt probes each advertised node itself. */
            struct efs_msg_list_nodes_reply *reply = calloc(1, sizeof(*reply));
            if (!reply)
                break;
            pthread_mutex_lock(&g_server->lock);
            server_dedupe_nodes_locked(g_server);
            uint32_t node_count = g_server->node_count;
            if (node_count > EFS_MAX_NODES)
                node_count = EFS_MAX_NODES;
            memcpy(reply->nodes, g_server->nodes, sizeof(g_server->nodes));
            pthread_mutex_unlock(&g_server->lock);
            /* W153: clients place data over the committed members only. */
            reply->node_count = server_member_filter(reply->nodes, node_count);
            reply->mode = g_server->member_mode;
            efs_conn_send_msg(conn, EFS_MSG_LIST_NODES_REPLY, reply, sizeof(*reply));
            free(reply);
            break;
        }
        case EFS_MSG_MEMBERSHIP_READ: {
            /* K33 live client view: the committed record this node holds
             * (never the HELLO table). The client judges and installs it. */
            struct efs_msg_membership_reply *mr = calloc(1, sizeof(*mr));
            struct efs_membership mb;
            size_t mlen = 0;
            if (!mr)
                break;
            if (!server_membership_get(&mb))
                mr->rc = EFS_ERR_UNFORMED;
            else if (efs_membership_encode(&mb, mr->record, sizeof(mr->record), &mlen) != EFS_OK)
                mr->rc = EFS_ERR_INVAL;
            else
                mr->len = (uint32_t)mlen;
            if (!server_raft_host_read_stable(stamp)) {
                mr->rc = EFS_ERR_NOT_PRIMARY;
                mr->len = 0;
            }
            efs_conn_send_msg(conn, EFS_MSG_MEMBERSHIP_READ_REPLY, mr,
                              EFS_MEMBERSHIP_REPLY_HDR + mr->len);
            free(mr);
            break;
        }
        case EFS_MSG_STATUS: {
            pthread_mutex_lock(&g_server->lock);
            struct efs_msg_status_reply reply;
            memset(&reply, 0, sizeof(reply));
            reply.quota = g_server->quota;
            reply.striped_roots = g_server->striped_roots;
            struct efs_node *local = server_local_node(g_server);
            reply.used = local ? local->used : 0;
            /* No drain/leave state machine; always ACTIVE. */
            reply.state = 0;
            pthread_mutex_unlock(&g_server->lock);
            reply.capacity_valid = g_server->member_mode != EFS_MEMBER_MODE_METADATA && efs_storage_capacity(
                g_server->storage_paths, g_server->storage_path_count,
                reply.quota, reply.used, &reply.capacity_bytes,
                &reply.available_bytes) == 0;
            reply.rebuilt_fragments =
                __atomic_load_n(&g_server->rebuilt_fragments, __ATOMIC_RELAXED);
            reply.rebuild_failures =
                __atomic_load_n(&g_server->rebuild_failures, __ATOMIC_RELAXED);
            reply.rebuild_retired =
                __atomic_load_n(&g_server->rebuild_retired, __ATOMIC_RELAXED);
            for (int g = 0; g_server->member_mode != EFS_MEMBER_MODE_METADATA && g < 2; g++) {
                int64_t live = server_raft_host_ledger_count((unsigned)g, 1);
                reply.put_orphan_pending[g] = live >= 0 ? (uint64_t)live :
                    __atomic_load_n(&g_server->put_orphan_pending[g], __ATOMIC_RELAXED);
            }
            reply.put_orphan_sampled =
                __atomic_load_n(&g_server->put_orphan_sampled_mask, __ATOMIC_RELAXED);
            reply.put_orphan_collected =
                __atomic_load_n(&g_server->put_orphan_collected, __ATOMIC_RELAXED);
            reply.put_orphan_deleted =
                __atomic_load_n(&g_server->put_orphan_deleted, __ATOMIC_RELAXED);
            reply.put_orphan_failures =
                __atomic_load_n(&g_server->put_orphan_failures, __ATOMIC_RELAXED);
            /* K38/DJ: for each group this node leads, the degraded counts
             * come from the local replica after a ReadIndex at this reply,
             * not from a rebuild pass: a mark committed after the pass
             * sampled read "Protection: full" for up to a pass (K38,
             * test_k33_payload.py step 5 read EIO), and a leader whose
             * first pass had not run yet read "Protection: unknown" on a
             * healthy cluster (DJ, test_put_quota_reclaim.py under load).
             * The chunk count is the apply-kept one (W154; it may
             * overshoot, never undershoot); segments are counted now. */
            for (int g = 0; g_server->member_mode != EFS_MEMBER_MODE_METADATA && g < 2; g++) {
                uint8_t group = g ? EFS_RAFT_GROUP_SHARD2 : EFS_RAFT_GROUP_SHARD;
                uint64_t chunks = 0, total = 0, lost = 0;
                if (server_raft_host_degraded_now(group, &chunks) != EFS_OK)
                    continue;
                reply.degraded_chunks[g] = chunks;
                reply.degraded_sampled |= 1u << g;
                if (server_segment_degraded_now(group, &total, &lost) == EFS_OK) {
                    reply.degraded_segments[g] = total;
                    reply.unrecoverable_segments[g] = lost;
                    reply.segment_sampled |= 1u << g;
                }
            }
            reply.segments_rebuilt =
                __atomic_load_n(&g_server->segments_rebuilt, __ATOMIC_RELAXED);
            reply.segment_rebuild_failures =
                __atomic_load_n(&g_server->segment_rebuild_failures, __ATOMIC_RELAXED);
            reply.segment_marks_retired =
                __atomic_load_n(&g_server->segment_marks_retired, __ATOMIC_RELAXED);
            reply.segment_audit_marked =
                __atomic_load_n(&g_server->segment_audit_marked, __ATOMIC_RELAXED);
            reply.segment_audit_checked =
                __atomic_load_n(&g_server->segment_audit_checked, __ATOMIC_RELAXED);
            efs_conn_send_msg(conn, EFS_MSG_STATUS_REPLY, &reply, sizeof(reply));
            break;
        }
        case EFS_MSG_DATA_COMMIT: {
            /* NFS COMMIT: everything this server acknowledged before the
             * request is durable when the reply is OK. */
            struct {
                struct efs_msg_data_commit_reply head;
                struct efs_data_commit_history hist[EFS_DATA_COMMIT_HISTORY_MAX];
            } reply;
            memset(&reply.head, 0, sizeof(reply.head));
            /* K35 test hook: a member that dies during a client's COMMIT. */
            server_test_member_exit("data-commit");
            reply.head.rc = server_test_dest_fault("commit");
            if (reply.head.rc == EFS_OK)
                reply.head.rc = server_put_sync_commit(g_server, &reply.head.roots);
            reply.head.boot_epoch = g_server->put_boot_epoch;
            /* K490: read after the barrier; the client proves again what this member acknowledged when it moves. */
            reply.head.reserved = (uint32_t)__atomic_load_n(&g_server->put_lost_finds, __ATOMIC_ACQUIRE);
            /* K110: what an earlier incarnation's last barrier covered. */
            if (reply.head.rc == EFS_OK)
                reply.head.history = server_put_sync_history(reply.hist);
            efs_conn_send_msg(conn, EFS_MSG_DATA_COMMIT_REPLY, &reply,
                              (uint32_t)(sizeof(reply.head) +
                                         reply.head.history * sizeof(reply.hist[0])));
            break;
        }
        case EFS_MSG_DATA_PROVE: {
            /* K344: prove named fragments of an earlier incarnation (verify, one barrier). */
            struct {
                struct efs_msg_data_prove_reply head;
                uint32_t verdict[EFS_DATA_PROVE_MAX];
            } reply;
            memset(&reply, 0, sizeof(reply));
            uint32_t count = 0;
            reply.head.rc = server_data_prove(g_server, payload, payload_len, reply.verdict, &count);
            reply.head.count = count;
            if (reply.head.rc != EFS_OK)
                memset(reply.verdict, 0, sizeof(reply.verdict)); /* a whole answer not proven */
            efs_conn_send_msg(conn, EFS_MSG_DATA_PROVE_REPLY, &reply,
                              (uint32_t)(sizeof(reply.head) + count * sizeof(uint32_t)));
            break;
        }
        case EFS_MSG_SYNC_STATS: {
            struct efs_msg_sync_stats_reply *reply = calloc(1, sizeof(*reply));
            if (!reply)
                break;
            server_put_sync_stats(g_server, reply);
            server_recovery_stats(&reply->recovery);
            efs_conn_send_msg(conn, EFS_MSG_SYNC_STATS_REPLY, reply, sizeof(*reply));
            free(reply);
            break;
        }
        case EFS_MSG_IO_STATS: {
            struct efs_msg_io_stats_reply reply;
            efs_iostats_snapshot(&reply);
            efs_conn_send_msg(conn, EFS_MSG_IO_STATS_REPLY, &reply,
                              sizeof(reply));
            break;
        }
        case EFS_MSG_SETTINGS: {
            struct efs_msg_settings_reply *rep = calloc(1, sizeof(*rep));
            if (!rep) { close_conn = 1; break; }
            int rows, cut;
            rep->rc = payload_len ? EFS_ERR_INVAL : EFS_OK;
            if (!rep->rc) {
                rep->len = (uint32_t)efs_settings_render(rep->text, sizeof(rep->text), &rows, &cut);
                rep->rows = (uint32_t)rows;
                rep->truncated = (uint32_t)cut;
                /* The durability window is a recorded policy of this node. */
                struct efs_msg_sync_stats_reply *ss = g_server->member_mode == EFS_MEMBER_MODE_METADATA
                    ? NULL : calloc(1, sizeof(*ss));
                if (ss) {
                    server_put_sync_stats(g_server, ss);
                    int n = snprintf(rep->text + rep->len, sizeof(rep->text) - rep->len,
                                     "durability-window\t%u ms / %llu MiB\t200 ms / 256 MiB\tpolicy\tpolicy\n",
                                     ss->sync_window_ms, (unsigned long long)(ss->sync_window_bytes >> 20));
                    if (n > 0 && (size_t)n < sizeof(rep->text) - rep->len) { rep->len += (uint32_t)n; rep->rows++; }
                    else rep->truncated = 1;
                    free(ss);
                }
            }
            efs_conn_send_msg(conn, EFS_MSG_SETTINGS_REPLY, rep, sizeof(*rep));
            free(rep);
            break;
        }
        case EFS_MSG_VERSION: {
            struct efs_msg_version_reply reply;
            char ver[256];
            memset(&reply, 0, sizeof(reply));
            snprintf(reply.version, sizeof(reply.version), "%s",
                     efs_version_string("efsd", ver, sizeof(ver)));
            efs_conn_send_msg(conn, EFS_MSG_VERSION_REPLY, &reply,
                              sizeof(reply));
            break;
        }
        case EFS_MSG_SHRINK_QUOTA: {
            uint8_t reply = EFS_SHRINK_QUOTA_ERROR;
            if (payload_len >= sizeof(struct efs_msg_shrink_quota)) {
                struct efs_msg_shrink_quota *req = payload;
                pthread_mutex_lock(&g_server->lock);
                if (g_server->quota > 0 && g_server->quota > req->amount) {
                    uint64_t new_quota = g_server->quota - req->amount;
                    struct efs_node *local = server_local_node(g_server);
                    uint64_t used = local ? local->used : 0;
                    /* Nothing drains usage down to a new quota, so a
                     * shrink below current usage is refused outright. */
                    if (used > new_quota) {
                        pthread_mutex_unlock(&g_server->lock);
                        efs_conn_send_msg(conn, EFS_MSG_SHRINK_QUOTA_REPLY,
                                          &reply, 1);
                        break;
                    }
                    g_server->quota = new_quota;
                    if (local)
                        local->quota = new_quota;
                    reply = EFS_SHRINK_QUOTA_IN_PROGRESS;
                }
                pthread_mutex_unlock(&g_server->lock);
            }
            efs_conn_send_msg(conn, EFS_MSG_SHRINK_QUOTA_REPLY, &reply, 1);
            break;
        }
        case EFS_MSG_INODE_READLINK: {
            struct efs_msg_inode_readlink_reply reply;
            memset(&reply, 0, sizeof(reply));
            reply.rpc.status = EFS_INODE_RPC_INVAL;
            if (payload_len == sizeof(struct efs_msg_inode_getattr)) {
                const struct efs_msg_inode_getattr *req = payload;
                server_raft_host_readlink(req->ino, &reply);
            }
            if (stamped_send(conn, EFS_MSG_INODE_READLINK, payload, payload_len, stamp, EFS_MSG_INODE_READLINK_REPLY,
                             &reply, sizeof(reply)) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_INODE_APPEND_HOLDERS: {
            struct efs_msg_append_holders_reply reply;
            memset(&reply, 0, sizeof(reply));
            reply.rpc.status = EFS_INODE_RPC_INVAL;
            if (payload_len == sizeof(struct efs_msg_inode_getattr)) {
                const struct efs_msg_inode_getattr *req = payload;
                server_raft_host_append_holders(req->ino, &reply);
            }
            if (stamped_send(conn, EFS_MSG_INODE_APPEND_HOLDERS, payload, payload_len, stamp, EFS_MSG_INODE_APPEND_HOLDERS_REPLY,
                             &reply, sizeof(reply)) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_CREATE_RETAINED: {
            struct efs_msg_create_retained_reply reply;
            memset(&reply,0,sizeof(reply));reply.rpc.status=EFS_INODE_RPC_INVAL;
            if(payload_len==sizeof(struct efs_msg_create_retained))
                server_raft_host_create_retained(payload,&reply);
            /* it always carries an identity; a refused one is INVAL, which this leaves alone */
            stop_cut_reply(type,1,&reply.rpc.status,&reply.rpc.primary_id,&reply.rpc.uncached);
            if ((import_replaces(reply.rpc.status == EFS_INODE_RPC_OK, 1) ?
                    stamped_send(conn, EFS_MSG_CREATE_RETAINED, payload, payload_len, stamp,
                                 EFS_MSG_CREATE_RETAINED_REPLY, &reply, sizeof(reply)) :
                    efs_conn_send_msg(conn, EFS_MSG_CREATE_RETAINED_REPLY, &reply, sizeof(reply))) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_RETAINED_ABANDON: {
            struct efs_msg_retained_abandon_reply reply;
            memset(&reply,0,sizeof(reply));reply.rpc.status=EFS_INODE_RPC_INVAL;
            if(payload_len==sizeof(struct efs_msg_retained_abandon))
                server_raft_host_retained_abandon(payload,&reply);
            if ((import_replaces(reply.rpc.status == EFS_INODE_RPC_OK, 0) ?
                    stamped_send(conn, EFS_MSG_RETAINED_ABANDON, payload, payload_len, stamp,
                                 EFS_MSG_RETAINED_ABANDON_REPLY, &reply, sizeof(reply)) :
                    efs_conn_send_msg(conn, EFS_MSG_RETAINED_ABANDON_REPLY, &reply, sizeof(reply))) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_INODE_LOOKUP: {
            struct efs_msg_inode_lookup_reply r;
            memset(&r,0,sizeof(r));r.rpc.status=EFS_INODE_RPC_INVAL;
            if(payload_len==sizeof(struct efs_msg_inode_lookup)) {
                const struct efs_msg_inode_lookup *req=payload;
                if(req->parent && efs_inode_component(req->name))
                    server_raft_host_lookup(req->parent,req->name,&r);
            }
            if (stamped_send(conn, EFS_MSG_INODE_LOOKUP, payload, payload_len, stamp, EFS_MSG_INODE_LOOKUP_REPLY,
                             &r, sizeof(r)) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_INODE_CREATE:
        case EFS_MSG_INODE_GETATTR:
        case EFS_MSG_INODE_UNLINK:
        case EFS_MSG_INODE_RENAME_AT:
        case EFS_MSG_INODE_SETATTR:
        case EFS_MSG_INODE_APPEND:
        case EFS_MSG_INODE_LINK:
        case EFS_MSG_INODE_HOLD:
        case EFS_MSG_INODE_FLOCK: {
            {
                struct efs_msg_inode_reply r;
                uint8_t rtype;
                int blocking = 0; /* K589: a lock that may wait is not sent again after a stop's cut */
                memset(&r, 0, sizeof(r));
                r.status = EFS_INODE_RPC_ERROR;
                /* K5: namespace mutations and SETATTR name the mount session
                 * with a full op-id suffix. Without one the request is
                 * refused before any host work; there is no unidentified
                 * mutation. HOLD, FLOCK and APPEND are refused by the host
                 * gate when their session suffix is absent. */
                size_t base = type == EFS_MSG_INODE_CREATE ? sizeof(struct efs_msg_inode_create) :
                              type == EFS_MSG_INODE_UNLINK ? sizeof(struct efs_msg_inode_unlink) :
                              type == EFS_MSG_INODE_LINK ? sizeof(struct efs_msg_inode_link) :
                              type == EFS_MSG_INODE_RENAME_AT ? sizeof(struct efs_msg_inode_rename_at) :
                              type == EFS_MSG_INODE_SETATTR ? sizeof(struct efs_msg_inode_setattr) : 0;
                struct efs_opid_req required;
                if (missing_identity || (base && payload_len >= base &&
                    !dirop_opid(payload, payload_len, (uint32_t)base, &required))) {
                    r.status = EFS_INODE_RPC_UNREGISTERED;
                    rtype = type == EFS_MSG_INODE_CREATE ? EFS_MSG_INODE_CREATE_REPLY :
                            type == EFS_MSG_INODE_UNLINK ? EFS_MSG_INODE_UNLINK_REPLY :
                            type == EFS_MSG_INODE_LINK ? EFS_MSG_INODE_LINK_REPLY :
                            type == EFS_MSG_INODE_RENAME_AT ? EFS_MSG_INODE_RENAME_AT_REPLY :
                                                              EFS_MSG_INODE_SETATTR_REPLY;
                    efs_conn_send_msg(conn, rtype, &r, sizeof(r));
                    break;
                }
                if (type == EFS_MSG_INODE_GETATTR &&
                           payload_len >= sizeof(struct efs_msg_inode_getattr)) {
                    struct efs_msg_inode_getattr *req = payload;
                    server_raft_host_getattr(req->ino, &r);
                    rtype = EFS_MSG_INODE_GETATTR_REPLY;
                } else if (type == EFS_MSG_INODE_CREATE &&
                           payload_len >= sizeof(struct efs_msg_inode_create)) {
                    struct efs_msg_inode_create *req = payload;
                    struct efs_opid_req q;

                    if (!efs_inode_component(req->name))
                        r.status = EFS_INODE_RPC_INVAL;
                    else
                        server_raft_host_create(req->parent, req->name, req->mode,
                                            req->uid, req->gid, req->flags,
                                            req->owner,
                                            dirop_opid(payload, payload_len,
                                                       sizeof(*req), &q),
                                            req->target, req->target_len, &r);
                    rtype = EFS_MSG_INODE_CREATE_REPLY;
                } else if (type == EFS_MSG_INODE_UNLINK &&
                           payload_len >= sizeof(struct efs_msg_inode_unlink)) {
                    struct efs_msg_inode_unlink *req = payload;
                    struct efs_opid_req q;

                    server_raft_host_unlink(req->parent, req->name, req->is_dir,
                                            dirop_opid(payload, payload_len,
                                                       sizeof(*req), &q),
                                            &req->victim, &r);
                    rtype = EFS_MSG_INODE_UNLINK_REPLY;
                } else if (type == EFS_MSG_INODE_SETATTR &&
                           payload_len >= sizeof(struct efs_msg_inode_setattr)) {
                    struct efs_msg_inode_setattr *req = payload;
                    struct efs_opid_req q;
                    struct efs_meta_trunc_expect ex = {req->expect_revision,
                                                       req->expect_epoch,
                                                       req->expect_size, req->barrier_seq};
                    efs_tls_req_conn = conn; /* K204: a truncate asks whether its caller still waits */
                    server_raft_host_setattr(req->ino, req->mask, req->mode,
                                              req->uid, req->gid, req->size,
                                              req->mtime, req->mtime_nsec,
                                              req->atime, req->atime_nsec, &ex,
                                              dirop_opid(payload, payload_len,
                                                         sizeof(*req), &q),
                                              &r);
                    efs_tls_req_conn = NULL;
                    rtype = EFS_MSG_INODE_SETATTR_REPLY;
                } else if (type == EFS_MSG_INODE_APPEND &&
                           payload_len >= sizeof(struct efs_msg_inode_append)) {
                    struct efs_msg_inode_append *req = payload;
                    const uint8_t *su = NULL;
                    uint32_t se = 0;

                    rtype = EFS_MSG_INODE_APPEND_REPLY;
                    if (payload_len == sizeof(*req) + EFS_APPEND_ACK_LEN ||
                        payload_len == sizeof(*req) + EFS_APPEND_OPID_LEN ||
                        payload_len == sizeof(*req) + EFS_SESS_WIRE_LEN) {
                        uint64_t seq = 0, ack = 0;
                        const uint64_t *ap = NULL;

                        su = (const uint8_t *)req + sizeof(*req);
                        memcpy(&se, su + 16, 4);
                        if (payload_len >= sizeof(*req) + EFS_APPEND_OPID_LEN)
                            memcpy(&seq, su + EFS_SESS_WIRE_LEN, 8);
                        if (payload_len == sizeof(*req) + EFS_APPEND_ACK_LEN) {
                            memcpy(&ack, su + EFS_APPEND_OPID_LEN, 8); ap = &ack;
                        }
                        efs_tls_append = (struct efs_append_hint){req->remaining_ms, req->flags, decl.server};
                        server_raft_host_append(req->ino, req->len, su, se, seq, ap,
                                                &r);
                        efs_tls_append = (struct efs_append_hint){0, 0, 0};
                    } else if (payload_len == sizeof(*req)) {
                        server_raft_host_append(req->ino, req->len, NULL, 0, 0, NULL,
                                                &r);
                    } else {
                        r.status = EFS_INODE_RPC_INVAL;
                    }
                } else if (type == EFS_MSG_INODE_LINK &&
                           payload_len >= sizeof(struct efs_msg_inode_link)) {
                    struct efs_msg_inode_link *req = payload;
                    struct efs_opid_req q;

                    server_raft_host_link(req->src_ino, req->new_parent,
                                          req->new_name,
                                          dirop_opid(payload, payload_len,
                                                     sizeof(*req), &q),
                                          &r);
                    rtype = EFS_MSG_INODE_LINK_REPLY;
                } else if (type == EFS_MSG_INODE_RENAME_AT &&
                           payload_len >= sizeof(struct efs_msg_inode_rename_at)) {
                    struct efs_msg_inode_rename_at *req = payload;
                    struct efs_opid_req q;

                    server_raft_host_rename_at(req->old_parent, req->old_name,
                                               req->new_parent, req->new_name,
                                               dirop_opid(payload, payload_len,
                                                          sizeof(*req), &q),
                                               &req->victim, &r);
                    rtype = EFS_MSG_INODE_RENAME_AT_REPLY;
                } else if (type == EFS_MSG_INODE_HOLD &&
                           payload_len >= sizeof(struct efs_msg_inode_hold)) {
                    struct efs_msg_inode_hold *req = payload;
                    struct efs_opid_req q={0};

                    rtype = EFS_MSG_INODE_HOLD_REPLY;
                    if (payload_len == sizeof(*req) + EFS_OPID_WIRE_LEN) {
                        efs_opid_req_unpack(&q,(const uint8_t *)req+sizeof(*req));
                        server_raft_host_hold(req->ino, req->flags, req->owner,&q,&r);
                    } else {
                        r.status = EFS_INODE_RPC_INVAL;
                    }
                } else if (type == EFS_MSG_INODE_FLOCK &&
                           payload_len >= sizeof(struct efs_msg_inode_flock)) {
                    struct efs_msg_inode_flock *req = payload;
                    uint64_t lstart=0,lend=0;
                    struct efs_opid_req q={0};const struct efs_opid_req *identified=NULL;
                    const uint8_t *su=NULL;uint32_t se=0;
                    uint32_t suffix=(req->op&EFS_FLOCK_GETLK)?EFS_SESS_WIRE_LEN:EFS_OPID_WIRE_LEN;
                    uint32_t extra=(req->op&EFS_FLOCK_RETAINED)?EFS_FLOCK_WAIT_EXTRA_LEN:0;
                    uint32_t olen=(req->op&EFS_FLOCK_GETLK)?0:EFS_FLOCK_ORDER_LEN;
                    struct efs_lock_order ord;
                    rtype=EFS_MSG_INODE_FLOCK_REPLY;
#if EFS_FAULTS
                    if(flock_un_fault(req->op))r.status=EFS_INODE_RPC_ERROR; else
#endif
                    if(payload_len==sizeof(*req)+EFS_FLOCK_RANGE_LEN+olen+suffix+extra) {
                        const uint8_t *body=(const uint8_t*)req+sizeof(*req);
                        memcpy(&lstart,body,8);memcpy(&lend,body+8,8);
                        memset(&ord,0,sizeof(ord));
                        if(olen)memcpy(&ord,body+EFS_FLOCK_RANGE_LEN,sizeof(ord));
                        su=body+EFS_FLOCK_RANGE_LEN+olen;
                        memcpy(&se,su+16,4);
                        if(suffix==EFS_OPID_WIRE_LEN){efs_opid_req_unpack(&q,su);identified=&q;}
                        blocking = extra || !identified;
                        if(extra) {
                            uint64_t generation;memcpy(&generation,su+suffix,8);
                            server_raft_host_wait(req->ino,req->op&~EFS_FLOCK_RETAINED,req->owner,lstart,lend,
                                generation,su[suffix+8],identified,olen?&ord:NULL,&r);
                        } else server_raft_host_flock(req->ino,req->op,req->owner,lstart,lend,
                                                       su,se,identified,olen?&ord:NULL,&r);
                    } else r.status=EFS_INODE_RPC_INVAL;
                } else {
                    r.status = EFS_INODE_RPC_INVAL;
                    rtype = (type == EFS_MSG_INODE_GETATTR)
                                      ? EFS_MSG_INODE_GETATTR_REPLY
                                      : (type == EFS_MSG_INODE_UNLINK)
                                            ? EFS_MSG_INODE_UNLINK_REPLY
                                            : (type == EFS_MSG_INODE_SETATTR)
                                                  ? EFS_MSG_INODE_SETATTR_REPLY
                                                  : (type == EFS_MSG_INODE_APPEND)
                                                        ? EFS_MSG_INODE_APPEND_REPLY
                                                        : (type == EFS_MSG_INODE_LINK)
                                                              ? EFS_MSG_INODE_LINK_REPLY
                                                              : EFS_MSG_INODE_CREATE_REPLY;
                }
                unhosted_reply(type, !blocking, payload, payload_len, rtype, &r);
                stop_cut_reply(type, !blocking, &r.status, &r.primary_id, &r.uncached);
                const int getlk = type == EFS_MSG_INODE_FLOCK && payload_len >= sizeof(struct efs_msg_inode_flock) &&
                    (((const struct efs_msg_inode_flock *)payload)->op & EFS_FLOCK_GETLK);
                const int resendable = !blocking && (type == EFS_MSG_INODE_CREATE || type == EFS_MSG_INODE_UNLINK ||
                    type == EFS_MSG_INODE_RENAME_AT || type == EFS_MSG_INODE_SETATTR || type == EFS_MSG_INODE_LINK);
                if ((type == EFS_MSG_INODE_GETATTR || getlk ||
                     import_replaces(r.status == EFS_INODE_RPC_OK, resendable) ?
                        stamped_send(conn, type, payload, payload_len, stamp, rtype, &r, sizeof(r)) :
                        efs_conn_send_msg(conn, rtype, &r, sizeof(r))) < 0)
                    close_conn = 1;
                break;
            }
            /* Raft host is mandatory: server_raft_host_start fails loud at
             * startup, so a request can only land here if the host died —
             * drop it (the client retries and the operator sees the host
             * down) rather than guess a reply type. */
            break;
        }
        case EFS_MSG_INODE_LOOKUP_PATH: {
            struct efs_msg_inode_lookup_path_reply r;
            memset(&r, 0, sizeof(r));
            r.status = EFS_INODE_RPC_ERROR;
            if (payload_len < sizeof(struct efs_msg_inode_lookup_path)) {
                efs_conn_send_msg(conn, EFS_MSG_INODE_LOOKUP_PATH_REPLY, &r,
                                  sizeof(r));
                break;
            }
            {
                struct efs_msg_inode_lookup_path *req = payload;
                req->path[sizeof(req->path) - 1] = '\0';
                server_raft_host_lookup_path(req->start, req->path, &r);
            }
            if (stamped_send(conn, EFS_MSG_INODE_LOOKUP_PATH, payload, payload_len, stamp,
                             EFS_MSG_INODE_LOOKUP_PATH_REPLY, &r, sizeof(r)) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_REPORT_CHUNKS: {
            /* Phase 3b Commutative: size grow-only, mtime newer-only.
             * Chunk recs route by chunk_shard_of(ino, index); inode size
             * recs stay on shard_of(ino). */
            struct efs_msg_inode_reply r;
            memset(&r, 0, sizeof(r));
            r.status = EFS_INODE_RPC_ERROR;
            int bad = 0;
            struct efs_opid session, *identity = NULL;
            struct efs_report_pubid pubid, *publication = NULL;
            uint32_t flags = 0;
            uint32_t count = 0;
            uint32_t ino_count = 0;
            struct efs_chunk_rec *recs = NULL;
            const struct efs_ino_size_rec *irecs = NULL;
            if (payload_len >= sizeof(struct efs_msg_report_chunks)) {
                struct efs_msg_report_chunks *req = payload;
                const uint8_t *raw = (const uint8_t *)payload + sizeof(*req);
                size_t avail = payload_len - sizeof(*req);
                flags = req->sync;
                if (flags & ~(EFS_REPORT_F_SYNC | EFS_REPORT_F_SESSION |
                              EFS_REPORT_F_PUBID | EFS_REPORT_F_RECEIPT)) bad = 1;
                if (flags & EFS_REPORT_F_SESSION) {
                    if (avail < EFS_REPORT_SESSION_LEN) bad = 1;
                    else {
                        avail -= EFS_REPORT_SESSION_LEN;
                        if (!efs_report_session_unpack(&session, raw + avail)) bad = 1;
                        else identity = &session;
                    }
                }
                if (!bad && (flags & EFS_REPORT_F_PUBID)) {
                    if (avail < EFS_REPORT_PUBID_LEN) bad = 1;
                    else {
                        avail -= EFS_REPORT_PUBID_LEN;
                        if (!efs_report_pubid_unpack(&pubid, raw + avail)) bad = 1;
                        else publication = &pubid;
                    }
                }
                size_t used = 0;
                ino_count = req->ino_count;
                count = req->count;
                if (bad || count > avail / offsetof(struct efs_chunk_rec, deltas))
                    bad = 1;
                else if (count > 0)
                    recs = calloc(count, sizeof(*recs));
                if (count && !recs)
                    bad = 1;
                else if (efs_chunk_recs_unpack(raw, avail, count, recs,
                                               &used) != 0)
                    bad = 1;
                else if (ino_count >
                         (avail - used) / sizeof(struct efs_ino_size_rec))
                    bad = 1;
                else if (avail - used != (size_t)ino_count * sizeof(*irecs))
                    bad = 1;
                else if (ino_count)
                    irecs = (const struct efs_ino_size_rec *)(raw + used);
            } else {
                bad = 1;
            }
            if (!bad && (flags & EFS_REPORT_F_RECEIPT)) {
                /* W155 receipt query: an identity and nothing to run. */
                struct efs_msg_report_receipt_reply rr;
                memset(&rr, 0, sizeof(rr));
                rr.rpc.status = EFS_INODE_RPC_ERROR;
                if (count || ino_count || !identity || !publication ||
                    (flags & ~(EFS_REPORT_F_SESSION | EFS_REPORT_F_PUBID |
                               EFS_REPORT_F_RECEIPT)))
                    rr.rpc.status = EFS_INODE_RPC_INVAL;
                else
                    server_raft_host_report_receipt(identity, publication, &rr);
                efs_conn_send_msg(conn, EFS_MSG_REPORT_CHUNKS_REPLY, &rr, sizeof(rr));
                free(recs);
                break;
            }
            {
                if (bad)
                    r.status = EFS_INODE_RPC_INVAL;
                else
                    server_raft_host_report_receipted(recs, count, irecs, ino_count, flags,
                                                      identity, publication, &r);
                stop_cut_reply(type, publication != NULL, &r.status, &r.primary_id, NULL); /* REPORT: fsync ends EIO by itself */
            }
            efs_conn_send_msg(conn, EFS_MSG_REPORT_CHUNKS_REPLY, &r,
                              sizeof(r));
            free(recs);
            break;
        }
        case EFS_MSG_INODE_READDIR: {
            struct efs_msg_inode_readdir_reply r;
            memset(&r, 0, sizeof(r));
            r.format = EFS_READDIR_FORMAT;
            r.status = EFS_INODE_RPC_INVAL;
            if (payload_len == sizeof(struct efs_msg_inode_readdir)) {
                const struct efs_msg_inode_readdir *req = payload;
                if (req->format == EFS_READDIR_FORMAT && !req->reserved &&
                    req->max_ents && req->max_ents <= EFS_READDIR_MAX &&
                    req->after_src < EFS_META_LANES &&
                    memchr(req->after_name, 0, sizeof(req->after_name))) {
                    server_raft_host_readdir(req->parent, req->max_ents,
                                             req->after_src, req->after_name, &r);
                    efs_readdir_trace("server", 0, req->parent, req->max_ents,
                                      req->after_src, req->after_name,
                                      r.status == EFS_INODE_RPC_OK ? 0 : -1, &r);
                }
            }
            if (stamped_send(conn, EFS_MSG_INODE_READDIR, payload, payload_len, stamp,
                             EFS_MSG_INODE_READDIR_REPLY, &r, efs_readdir_reply_len(&r)) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_PUBLICATION:
        case EFS_MSG_PUBLICATION_STATUS:
        case EFS_MSG_PUBLICATION_RETIRE: {
            struct efs_msg_publication_reply r = {0};
            r.rpc.status = EFS_INODE_RPC_INVAL;
            if (payload_len == sizeof(struct efs_msg_publication))
                server_raft_host_publication(payload, type == EFS_MSG_PUBLICATION_RETIRE ? 2 : type == EFS_MSG_PUBLICATION_STATUS, &r);
            if ((type == EFS_MSG_PUBLICATION_STATUS ? stamped_send(conn, type, payload, payload_len, stamp,
                    EFS_MSG_PUBLICATION_STATUS_REPLY, &r, sizeof(r)) :
                 import_replaces(r.rpc.status == EFS_INODE_RPC_OK, 0) ? stamped_send(conn, type, payload, payload_len,
                    stamp, type == EFS_MSG_PUBLICATION_RETIRE ? EFS_MSG_PUBLICATION_RETIRE_REPLY :
                    EFS_MSG_PUBLICATION_REPLY, &r, sizeof(r)) : efs_conn_send_msg(conn,
                    type == EFS_MSG_PUBLICATION_RETIRE ? EFS_MSG_PUBLICATION_RETIRE_REPLY : EFS_MSG_PUBLICATION_REPLY,
                    &r, sizeof(r))) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_LANE_BOOTSTRAP: {
            struct efs_msg_lane_writer_view_reply r = {0};
            r.view.status = EFS_INODE_RPC_INVAL;
            if (payload_len == sizeof(struct efs_msg_lane_bootstrap))
                server_raft_host_lane_bootstrap_rpc(payload, &r);
            if ((import_replaces(r.view.status == EFS_INODE_RPC_OK, 1) ?
                    stamped_send(conn, EFS_MSG_LANE_BOOTSTRAP, payload, payload_len, stamp,
                                 EFS_MSG_LANE_BOOTSTRAP_REPLY, &r, sizeof(r)) :
                    efs_conn_send_msg(conn, EFS_MSG_LANE_BOOTSTRAP_REPLY, &r, sizeof(r))) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_LANE_WRITER_VIEW: {
            struct efs_msg_lane_writer_view_reply r = {0};
            r.view.status = EFS_INODE_RPC_INVAL;
            if (payload_len == sizeof(struct efs_msg_lane_writer_view))
                server_raft_host_lane_writer_view(payload, &r);
            if (stamped_send(conn, EFS_MSG_LANE_WRITER_VIEW, payload, payload_len, stamp, EFS_MSG_LANE_WRITER_VIEW_REPLY,
                             &r, sizeof(r)) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_INODE_WRITER_VIEW: {
            struct efs_msg_inode_writer_view_reply r;
            memset(&r, 0, sizeof(r));
            r.status = EFS_INODE_RPC_INVAL;
            if (payload_len == sizeof(struct efs_msg_inode_writer_view))
                server_raft_host_writer_view(payload, &r);
            if (stamped_send(conn, EFS_MSG_INODE_WRITER_VIEW, payload, payload_len, stamp, EFS_MSG_INODE_WRITER_VIEW_REPLY,
                             &r, sizeof(r)) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_INODE_GETCHUNKS: {
            struct efs_msg_inode_getchunks_reply r;
            memset(&r, 0, sizeof(r));
            r.status = EFS_INODE_RPC_ERROR;
            if (payload_len >= sizeof(struct efs_msg_inode_getchunks)) {
                struct efs_msg_inode_getchunks *req = payload;
                server_raft_host_getchunks(req->export_id, req->ino, req->start, req->max, req->generation, &r);
            }
            if (r.count > EFS_GETCHUNKS_MAX) {
                r.status = EFS_INODE_RPC_ERROR; r.count = 0;
            }
            /* Header + count records, not the 98 KiB fixed struct: a
             * one-chunk lookup used to ship 63 empty records. */
            if (stamped_send(conn, EFS_MSG_INODE_GETCHUNKS, payload, payload_len, stamp,
                             EFS_MSG_INODE_GETCHUNKS_REPLY, &r, efs_getchunks_reply_len(r.count)) < 0)
                close_conn = 1;
            break;
        }
        case EFS_MSG_RDMA_SETUP: {
            /* Bootstrap is valid only on a not-yet-upgraded TCP connection.
             * An application envelope cannot reopen setup or emit raw TCP. */
            if (chan != EFS_CONN_TCP || conn->rc) {
                if (rdma_frame) efs_rdma_message_release(conn->rc);
                free(to_free);
                return;
            }
            /* Arrived over TCP (the QP does not exist yet); the reply goes
             * back over TCP because recv_chan is TCP for this frame. */
            uint8_t rep[EFS_RMSG_SETUP_BYTES];
            uint32_t rlen = sizeof(rep);
            efs_rdma_server_accept(conn, payload, payload_len, &rep, &rlen);
            if (efs_send_msg(conn->fd, EFS_MSG_RDMA_SETUP_REPLY, rep, rlen)) {
                free(to_free); return;
            }
            if (efs_rdma_trace_on()) {
                /* Tag the peer's port: a QP and the TCP socket that carried
                 * its handshake must belong to the same connection, and that
                 * is exactly what a crossed SETUP reply would break. */
                struct sockaddr_in pa;
                socklen_t pl = sizeof(pa);
                unsigned pport = 0;
                if (getpeername(conn->fd, (struct sockaddr *)&pa, &pl) == 0)
                    pport = ntohs(pa.sin_port);
                efs_telemetry_log(0,
                        "rdma-trace: SETUP done qpn=%u status=%u peer_port=%u "
                        "fd=%d, back to wait\n",
                        efs_rdma_qpn(conn->rc), conn->rc ? 0u : 1u, pport, conn->fd);
            }
            break;
        }
        case EFS_MSG_RAFT:
            /* The empty reply is transport only, never a consensus ACK. */
            (void)server_raft_host_inbox(payload, payload_len);
            efs_conn_send_msg(conn, EFS_MSG_RAFT_REPLY, NULL, 0);
            break;
        case EFS_MSG_RAFT_MKFS: {
            struct efs_msg_raft_mkfs_reply r;
            const uint8_t *tx = payload_len ?
                server_raft_host_prepare_txid((const uint8_t *)payload + 1, payload_len - 1) : NULL;
            /* K205: a sender that closed reads no answer, and the PREPARE it sent again elsewhere may have
             * committed since: this copy would leave a record only recovery removes. It narrows only: a close
             * can be lost, or arrive after this look. */
            if (tx && efs_conn_peer_closed(conn)) {
                efs_telemetry_log(0, "handler: forwarded PREPARE refused, sender closed group=%u "
                        "tx=%016llx%016llx\n", ((const uint8_t *)payload)[0] & 0x7fu,
                        (unsigned long long)efs_load_be64(tx), (unsigned long long)efs_load_be64(tx + 8));
                close_conn = 1;
                break;
            }
            if (payload_len >= 1)
                server_raft_host_submit(payload, payload_len, &r);
            else
                server_raft_host_mkfs(&r);
#if EFS_FAULTS
            if (tx && r.rc == EFS_OK)
                server_fault_hold_prepare("EFS_FAULT_PREPARE_HOLD_REPLY_FILE", tx);
#endif
            efs_conn_send_msg(conn, EFS_MSG_RAFT_MKFS_REPLY, &r, sizeof(r));
            break;
        }
        case EFS_MSG_RAFT_STATUS: {
            struct efs_msg_raft_status_reply r;
            server_raft_host_status(&r);
            efs_conn_send_msg(conn, EFS_MSG_RAFT_STATUS_REPLY, &r, sizeof(r));
            break;
        }
        case EFS_MSG_KV_DIGEST: {
            struct efs_msg_kv_digest_reply *r = calloc(1, sizeof(*r));
            if (!r)
                break;
            r->rc = EFS_ERR_INVAL;
            if (payload_len == sizeof(struct efs_msg_kv_digest))
                server_raft_host_kv_digest(payload, r);
            efs_conn_send_msg(conn, EFS_MSG_KV_DIGEST_REPLY, r, sizeof(*r));
            free(r);
            break;
        }
        case EFS_MSG_RAFT_RESYNC: {
            struct efs_msg_raft_resync_reply r = {.rc = EFS_ERR_INVAL};
            if (payload_len == sizeof(struct efs_msg_raft_resync))
                server_raft_host_resync(payload, &r);
            efs_conn_send_msg(conn, EFS_MSG_RAFT_RESYNC_REPLY, &r, sizeof(r));
            break;
        }
        case EFS_MSG_RAFT_STEP_DOWN: {
            struct efs_msg_raft_step_down_reply r = {.rc = EFS_ERR_INVAL, .raft_id = -1};
            if (payload_len == sizeof(struct efs_msg_raft_step_down))
                server_raft_host_step_down(payload, &r);
            efs_conn_send_msg(conn, EFS_MSG_RAFT_STEP_DOWN_REPLY, &r, sizeof(r));
            break;
        }
        /* --- Retired control plane. These opcodes carry no state any
         * more, but they MUST still REPLY: silence costs the sender a full
         * recv timeout (the client GET_FEATURES poll is 2 s x node_count,
         * which wedged every .stats/.find stat for ~16 s). */
        case EFS_MSG_GET_FEATURES: {
            /* Server startup policy applies to this metadata namespace. */
            struct efs_msg_features_reply r;
            memset(&r, 0, sizeof(r));
            uint32_t mask = 0;
            int rc = server_raft_host_query_features_checked(&mask);
            r.features = rc == EFS_OK ? mask : 0;
            /* A transient policy failure must not advertise feature disablement.
             * Clients ignore unavailable discovery and keep their advisory cache;
             * every query still checks fresh authoritative policy. */
            r.status = rc == EFS_OK ? EFS_FEATURES_OK : EFS_FEATURES_UNAVAILABLE;
            efs_conn_send_msg(conn, EFS_MSG_GET_FEATURES_REPLY, &r,
                              sizeof(r));
            break;
        }
        case EFS_MSG_QUERY_SNAPSHOT: {
            void *reply=NULL;uint32_t reply_len=0;
            uint32_t version=0;
            if (payload_len>=sizeof(version)) memcpy(&version,payload,sizeof(version));
            int paged=version==EFS_QUERY_PAGE_VERSION && payload_len==sizeof(struct efs_msg_query_snapshot_v4);
            /* Unpaged requests carry only the .stats aggregate (version 1). */
            int stats=version==EFS_QUERY_VERSION && payload_len==sizeof(struct efs_msg_query_snapshot);
            int rc=paged ? server_raft_host_query_page(payload,&reply,&reply_len) : stats ?
                server_raft_host_query_snapshot(payload,&reply,&reply_len) : EFS_ERR_INVAL;
            if (!server_raft_host_read_stable(stamp))
                rc = EFS_ERR_NOT_PRIMARY;
            if (rc) {
                struct efs_msg_query_snapshot_reply failure;
                memset(&failure,0,sizeof(failure));failure.version=EFS_QUERY_VERSION;failure.status=rc;
                if (version==EFS_QUERY_PAGE_VERSION)
                    failure.version=version;
            efs_conn_send_msg(conn,EFS_MSG_QUERY_SNAPSHOT_REPLY,&failure,sizeof(failure));
            } else efs_conn_send_msg(conn,EFS_MSG_QUERY_SNAPSHOT_REPLY,reply,reply_len);
            server_raft_host_query_reply_free(reply);
            break;
        }
        case EFS_MSG_QUERY_STATS: {
            uint8_t status = EFS_QUERY_STATS_UNSUPPORTED;
            efs_conn_send_msg(conn, EFS_MSG_QUERY_STATS_REPLY, &status, 1);
            break;
        }
        default: {
            static uint64_t unknown;
            uint64_t n=__atomic_add_fetch(&unknown,1,__ATOMIC_RELAXED);
            if(n<=10 || !(n%1000))
                efs_telemetry_log(0,"handler: refused unknown message %u; closing (%llu so far)\n",
                        (unsigned)type,(unsigned long long)n);
            close_conn=1;
            break;
        }
        }
        }

#if EFS_FAULTS
        if (fault_held)
            /* sync: test-only fault or debug hook */
            fprintf(stderr, "handler: EFS_FAULT_HOLD_REQUEST_FILE dispatched type=%u\n", type);
#endif
        if (rdma_frame)
            efs_rdma_message_release(conn->rc);
        free(to_free);
    }
}
