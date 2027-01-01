#include "efs/metrics.h"
#include "client_internal.h"
#include "put_window.h"
#include "progress.h"
#include "read_peer_order.h"
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/erasure.h"
#include "efs/checksum.h"
#include "efs/placement.h"
#include "efs/write_extent.h"
#include "efs/packed_reader.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>
#include <unistd.h>
#include <limits.h>
#include <pthread.h>
#include <time.h>
#include <poll.h>
#include <errno.h>


/* Named test seams delegate to the shared client geometry rules. */
static uint32_t data_chunk_size(void)
{
    return efs_client_chunk_size();
}
static uint32_t data_frag_size(void)
{
    return efs_client_frag_size();
}
static void frag_ptrs(uint8_t *buf, uint32_t frag_len, uint8_t *frags[EFS_NUM_FRAGMENTS])
{
    efs_client_frag_ptrs(buf,frag_len,frags);
}

static void *demand_read_alloc(uint32_t len);


static int read_retry_pause(unsigned delay_us)
{
    int delay_ms = (int)((delay_us + 999u) / 1000u);
    int remaining = efs_net_remaining_ms(delay_ms);
    if (!remaining)
        return EFS_ERR_BUSY;
    usleep((unsigned)remaining * 1000u);
    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_OK;
}


static int overlay_chunk_deltas_ce(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                                   uint32_t chunk_len,
                                   const struct efs_chunk_entry *cep);

/* K559: the last chunk this thread could not reach: good fragments, and each holder with its result. */
struct read_miss { int good; efs_node_id_t node[EFS_NUM_FRAGMENTS]; int rc[EFS_NUM_FRAGMENTS]; };
static __thread struct read_miss t_miss;
static __thread int t_pool_job; /* a pool job never waits (get_job_run) */
__thread int (*efs_client_read_killed)(void); /* the FUSE read handler's look for its caller's SIGKILL */
__thread uint64_t efs_client_read_began;

/* K684: a size request that ran out of the read's time is a server not reached, as a silent fragment is (K559). An
 * answer, however late, ends the RPC by itself and is never turned into NET. */
static int read_size_rc(int rc)
{
    return rc != EFS_OK && efs_client_rpc_ended_by_time() ? EFS_ERR_NET : rc;
}

struct frag_get_job {
    efs_node_id_t node;
    efs_ino_t ino;
    uint32_t chunk_index;
    int fi;
    uint32_t frag_len;
    uint8_t *out;
    uint32_t len;
    int rc;
    uint64_t chunk_generation;
    const uint8_t *expected_sum; /* digest from the captured metadata view */
};

static void get_two_parallel(struct frag_get_job *jobs);

static void *frag_get_thread(void *arg)
{
    struct frag_get_job *j = arg;
    uint8_t sum[EFS_SUM_SIZE];
    j->rc = efs_client_get_fragment(j->node, j->ino, j->chunk_index, j->fi,
                                    j->frag_len, j->out, &j->len, sum,
                                    j->chunk_generation);
    if (j->rc == EFS_OK && j->expected_sum &&
        memcmp(sum, j->expected_sum, EFS_SUM_SIZE) != 0) {
        j->rc = EFS_ERR_CHECKSUM;
        j->len = 0;
    }
    return NULL;
}

/* The two preferred fragment GETs run on the chunk worker
 * (get_two_parallel): one send of both, one poll. A 128-thread frag
 * pool was a condvar hop per fragment (Oct 1, ~400 futex per MiB). */

/* Reuse the fragment scratch across decodes on the same worker thread.
 * The buffer is heap + thread-local, so without a destructor it leaks
 * (~3 fragments per decoding thread) when the thread exits. A pthread
 * key frees it at thread exit for pool workers and libfuse threads
 * alike; pool workers only exit via efs_client_read_pools_stop(). */
#include "reply_buffers.h"
static uint8_t *decode_frag_scratch(uint32_t need)
{
    return (uint8_t *)reply_buffer_get(0, need);
}

static pthread_once_t read_frag_prof_once = PTHREAD_ONCE_INIT;
static int read_frag_prof;
/* A span/parity fragment attempt, including cold connection declaration and
 * retries, waits at most read_frag_timeout_ms before the next fragment is
 * tried, so a frozen or partitioned peer costs one bounded wait, not the
 * whole operation budget (2 s, built in since A6). */
static const int read_frag_timeout_ms = 2000;

static void read_frag_prof_init(void)
{
    const char *value = getenv("EFS_READ_FRAG_PROF");
    read_frag_prof = value && *value && strcmp(value, "0") != 0;
}

/* Every chunk fragment reply is hashed on receive, zero payloads too,
 * before any byte of it is decoded or returned (READ_VERIFY audit,
 * Oct 24). The node verified its record and payload before sending, but
 * that does not cover the wire or this client's receive buffers: the TCP
 * checksum is 16 bits and offloaded, RDMA's ICRC ends at the HCA. Packed
 * segment reads, W154 rebuild and the packer already re-hash. */
static int fragment_reply_verified(const uint8_t *data, uint32_t len,
                                   const uint8_t sum[EFS_SUM_SIZE])
{
    uint8_t actual[EFS_SUM_SIZE];
    efs_sum(data, len, actual);
    return memcmp(actual, sum, EFS_SUM_SIZE) == 0;
}

/* Issue two fragment GETs and wait for both on this thread. */
static int get_one_reply(struct efs_conn *conn, struct frag_get_job *j)
{
    uint8_t reply_type = 0;
    uint8_t status = 0;
    uint8_t sum[EFS_SUM_SIZE];

    if (efs_conn_recv_msg_into(conn, &reply_type, &status, sum, EFS_SUM_SIZE,
                               j->out, j->frag_len) != 0 ||
        reply_type != EFS_MSG_GET_CHUNK_REPLY) {
        j->rc = EFS_ERR_NET;
        return -1;
    }
    if (status == EFS_GET_CHUNK_INTEGRITY) {
        /* I25: the node refused its stored copy (format, identity or
         * corruption). Unavailable; the caller decodes from verified
         * siblings or fails. Bounded log: first 64 refusals. */
        static unsigned refused;
        if (__atomic_add_fetch(&refused, 1, __ATOMIC_RELAXED) <= 64)
            fprintf(stderr, "read: I25 node refused fragment ino=%llu ci=%u fi=%u; "
                    "using the other fragments\n", (unsigned long long)j->ino,
                    j->chunk_index, (unsigned)j->fi);
        j->rc = EFS_ERR_CHECKSUM;
        return 0;
    }
    if (status != EFS_GET_CHUNK_OK) {
        j->rc = EFS_ERR_NOT_FOUND;
        return 0;
    }
    if ((j->expected_sum && memcmp(sum, j->expected_sum, EFS_SUM_SIZE) != 0) ||
        !fragment_reply_verified(j->out, j->frag_len, sum)) {
        j->rc = EFS_ERR_CHECKSUM;
        return 0; /* Reply consumed; the connection remains usable. */
    }
    j->len = j->frag_len;
    j->rc = EFS_OK;
    return 0;
}

/* Both preferred peers share the original pair deadline. Reserve admission
 * time for the second peer and any already-sent reply: a cold blackholed
 * checkout in either position must not consume the entire pair budget. */
static int get_pair_start(struct frag_get_job *job, struct efs_conn **conn,
                          const struct efs_msg_get_chunk *req, int reserve)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (reserve && previous) {
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        uint64_t now = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
        if (previous > now + 1)
            efs_client_rpc_set_deadline_ms(now + (previous - now) / 2);
    }
    *conn = efs_client_conn_get(job->node);
    if (*conn && efs_conn_send_msg(*conn, EFS_MSG_GET_CHUNK, req,
                                  sizeof(*req)) != EFS_OK) {
        efs_client_conn_drop(job->node, *conn);
        efs_client_node_note_fail(job->node);
        *conn = NULL;
    }
    /* K270: the readiness poll receives the reply before get_one_reply runs. */
    if (*conn)
        efs_conn_expect_reply(*conn, EFS_SUM_SIZE, job->out, job->frag_len);
    efs_client_rpc_set_deadline_ms(previous);
    return *conn != NULL;
}

static void get_two_parallel_run(struct frag_get_job *jobs)
{
    struct efs_conn *conns[2] = {NULL, NULL};
    int pending[2] = {0, 0};
    int i;

    for (i = 0; i < 2; i++) {
        struct efs_msg_get_chunk req;
        jobs[i].rc = EFS_ERR_NET;
        jobs[i].len = 0;
        if (efs_client_rpc_past_deadline()) {
            jobs[i].rc = EFS_ERR_BUSY;
            continue;
        }
        if (jobs[i].node == 0 || efs_client_node_is_down(jobs[i].node))
            continue;
        memset(&req, 0, sizeof(req));
        req.export_id = g_client.export_id;
        req.ino = jobs[i].ino;
        req.chunk_index = jobs[i].chunk_index;
        req.fragment_index = (uint32_t)jobs[i].fi;
        if (jobs[i].chunk_generation &&
            jobs[i].chunk_generation != EFS_CHUNK_BASE_UNCOND)
            req.chunk_generation = jobs[i].chunk_generation;
        int reserve = pending[0] || (i == 0 && jobs[1].node != 0 &&
                                     !efs_client_node_is_down(jobs[1].node));
        if (!get_pair_start(&jobs[i], &conns[i], &req, reserve))
            continue;
        pending[i] = 1;
    }

    {
        struct timespec ts;
        int64_t deadline;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        deadline = (int64_t)ts.tv_sec * 1000 + (int64_t)ts.tv_nsec / 1000000 +
                   5000;
        uint64_t parent = efs_client_rpc_deadline_ms();
        if (parent && parent < (uint64_t)deadline)
            deadline = (int64_t)parent;
        while (pending[0] || pending[1]) {
            struct pollfd pfds[4];
            int np = 0;
            int64_t now, left;
            int pr;

            for (i = 0; i < 2; i++) {
                int w;
                if (!pending[i] || !conns[i])
                    continue;
                w = efs_conn_reply_watch_quick(conns[i]);
                if (w == EFS_CONN_REPLY_READY) {
                    if (get_one_reply(conns[i], &jobs[i]) != 0) {
                        efs_client_conn_drop(jobs[i].node, conns[i]);
                        efs_client_node_note_fail(jobs[i].node);
                    } else {
                        efs_client_conn_release(jobs[i].node, conns[i]);
                        if (jobs[i].rc == EFS_OK)
                            efs_client_node_note_ok(jobs[i].node);
                    }
                    conns[i] = NULL;
                    pending[i] = 0;
                    continue;
                }
                if (w < 0) {
                    efs_client_conn_drop(jobs[i].node, conns[i]);
                    efs_client_node_note_fail(jobs[i].node);
                    conns[i] = NULL;
                    pending[i] = 0;
                    continue;
                }
                pfds[np++] = (struct pollfd){ .fd = w, .events = POLLIN };
                /* An RDMA peer's exit closes only its TCP socket (Task DZ). */
                if (conns[i]->rc && conns[i]->fd >= 0 && conns[i]->fd != w)
                    pfds[np++] = (struct pollfd){ .fd = conns[i]->fd, .events = POLLIN };
            }
            if (!pending[0] && !pending[1])
                break;
            if (np == 0)
                break;
            clock_gettime(CLOCK_MONOTONIC, &ts);
            now = (int64_t)ts.tv_sec * 1000 + (int64_t)ts.tv_nsec / 1000000;
            left = deadline - now;
            if (left <= 0) {
                for (i = 0; i < 2; i++) {
                    if (!pending[i] || !conns[i])
                        continue;
                    efs_client_conn_drop(jobs[i].node, conns[i]);
                    efs_client_node_note_fail(jobs[i].node);
                    conns[i] = NULL;
                    pending[i] = 0;
                }
                break;
            }
            pr = poll(pfds, (nfds_t)np, left > 2000 ? 2000 : (int)left);
            if (pr <= 0)
                continue;
            /* A physical/CREDIT event is not a complete logical reply.
             * Recheck both owners at the top before entering blocking receive;
             * otherwise a control wake on a stalled peer hides a healthy reply. */

        }
    }
}

/* A partial TCP frame can turn readiness into a blocking receive. Keep the
 * pair's existing five-second bound active during checkout, sends and receive,
 * not only the poll after sends. Restore the enclosing merge/read budget. */
static void get_two_parallel(struct frag_get_job *jobs)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000 + 5000;
    if (previous && previous < deadline)
        deadline = previous;
    efs_client_rpc_set_deadline_ms(deadline);
    get_two_parallel_run(jobs);
    if (efs_client_rpc_past_deadline()) {
        for (int i = 0; i < 2; i++)
            if (jobs[i].rc == EFS_ERR_NET)
                jobs[i].rc = EFS_ERR_BUSY;
    }
    efs_client_rpc_set_deadline_ms(previous);
}

static struct efs_read_peer_order read_peer_order;

static uint64_t read_peer_now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* W125: one fragment of a packed segment (GET_SEGMENT). The group rides
 * in the reference. AK: the reply is received without a staging copy (TCP
 * reads the fragment straight into the caller's scratch slot; RDMA hands
 * over its message buffer), and the fragment is hashed once, checked by
 * efs_packed_fragment_verify against both the reply digest and the
 * mapping's committed digest. */
struct packed_fetch_ctx { uint32_t group; int rc[EFS_NUM_FRAGMENTS], tried[EFS_NUM_FRAGMENTS]; };
static int packed_fetch_run(void *context, efs_node_id_t node, uint64_t id, uint64_t generation,
                            uint32_t fi, uint32_t geometry, uint8_t *out, uint32_t capacity,
                            const uint8_t *expected_sum, const uint8_t **fragp, uint8_t **ownedp)
{
    const struct packed_fetch_ctx *pc = context;
    *fragp = NULL;
    *ownedp = NULL;
    if (efs_client_rpc_past_deadline()) return EFS_ERR_BUSY;
    if (efs_client_node_is_down(node)) return EFS_ERR_NET;
    struct efs_conn *conn = efs_client_conn_get(node);
    if (!conn) return EFS_ERR_NET;
    uint8_t req[EFS_SEGMENT_GET_HEADER];
    memset(req, 0, sizeof(req));
    req[0] = (uint8_t)pc->group; req[1] = (uint8_t)fi;
    for (int i = 0; i < 4; i++) req[4 + i] = (uint8_t)(geometry >> (24 - 8 * i));
    for (int i = 0; i < 8; i++) {
        req[8 + i] = (uint8_t)(id >> (56 - 8 * i));
        req[16 + i] = (uint8_t)(generation >> (56 - 8 * i));
    }
    if (efs_conn_send_msg(conn, EFS_MSG_GET_SEGMENT, req, sizeof(req))) {
        efs_client_conn_drop(node, conn);
        efs_client_node_note_fail(node);
        return EFS_ERR_NET;
    }
    uint8_t hdr[EFS_SEGMENT_GET_REPLY];
    uint8_t *owned = NULL;
    int rc = efs_conn_recv_segment_reply(conn, hdr, out, capacity, &owned);
    if (rc == EFS_ERR_NET) {
        efs_client_conn_drop(node, conn);
        efs_client_node_note_fail(node);
        return EFS_ERR_NET;
    }
    efs_client_conn_release(node, conn);
    const uint8_t *frag = owned ? owned + EFS_SEGMENT_GET_REPLY : out;
    uint32_t bytes = ((uint32_t)hdr[4] << 24) | ((uint32_t)hdr[5] << 16) |
                     ((uint32_t)hdr[6] << 8) | hdr[7];
    if (!rc && bytes != geometry / 2)
        rc = EFS_ERR_PROTO;
    if (!rc) {
        int which = 0;
        rc = efs_packed_fragment_verify(frag, bytes, hdr + 8, expected_sum, &which);
        if (rc)
            fprintf(stderr, "efs: packed read segment id=%016llx gen=%llx fi=%u node=%u: "
                    "%s digest mismatch\n", (unsigned long long)id,
                    (unsigned long long)generation, fi, (unsigned)node,
                    which == 1 ? "reply" : "mapping");
    }
    if (efs_client_rpc_past_deadline()) { free(owned); return EFS_ERR_BUSY; }
    if (rc) { free(owned); return rc; }
    efs_client_node_note_ok(node);
    *fragp = frag;
    *ownedp = owned;
    return EFS_OK;
}

/* B6: one segment fragment waits at most read_frag_timeout_ms, as a chunk
 * fragment does (efs_client_get_fragment). The reader asks the fragments in
 * order and stops at BUSY to keep the caller's deadline, so an unbounded
 * fetch from a slow member spent the whole read budget and the read failed
 * EBUSY while the other two fragments were available. A fetch that runs out
 * of its own bound, not the read's, is that member failing (NET): the
 * reader goes on to the next fragment. Never extends an inherited deadline. */
static int packed_fetch(void *context, efs_node_id_t node, uint64_t id, uint64_t generation,
                        uint32_t fi, uint32_t geometry, uint8_t *out, uint32_t capacity,
                        const uint8_t *expected_sum, const uint8_t **fragp, uint8_t **ownedp)
{
    if (efs_client_rpc_past_deadline()) return EFS_ERR_BUSY;
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = read_peer_now_ms() + (uint64_t)read_frag_timeout_ms;
    if (previous && previous < deadline)
        deadline = previous;
    efs_client_rpc_set_deadline_ms(deadline);
    int rc = packed_fetch_run(context, node, id, generation, fi, geometry, out, capacity,
                              expected_sum, fragp, ownedp);
    efs_client_rpc_set_deadline_ms(previous);
    if (rc == EFS_ERR_BUSY && !efs_client_rpc_past_deadline())
        rc = EFS_ERR_NET;
    struct packed_fetch_ctx *pc = context;
    if (fi < EFS_NUM_FRAGMENTS) {
        pc->rc[fi] = rc;
        pc->tried[fi] = 1;
    }
    return rc;
}

/* K41: a packed read that reached a member holding a fragment but could not
 * gather two is lost or unprotected data, not a network error to retry:
 * EIO, with the segment and every fragment's outcome logged (at most once
 * per segment every 10 s). Found by the wave-9 gate: a segment written
 * degraded lost its second holder and the read logged only
 * `fetch published ... rc=-6`. All three unreachable stays NET. */
static int packed_short(efs_ino_t ino, const struct efs_chunk_entry *ce,
                        const struct packed_fetch_ctx *pc, int prc)
{
    static uint64_t said_id, said_ms;
    int answered = 0, good = 0;
    /* Integrity refusals (CHECKSUM), a decode or record verdict (DECODE,
     * STALE) keep their own code; only missing fragments are short. */
    if (prc != EFS_ERR_NET && prc != EFS_ERR_NOT_FOUND)
        return prc;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        answered += pc->tried[i] && pc->rc[i] != EFS_ERR_NET;
        good += pc->tried[i] && pc->rc[i] == EFS_OK;
    }
    if (!answered && prc == EFS_ERR_NET)
        return prc;
    uint64_t now = read_peer_now_ms(), id = ce->packed.segment_id;
    if (__atomic_load_n(&said_id, __ATOMIC_RELAXED) != id ||
        now >= __atomic_load_n(&said_ms, __ATOMIC_RELAXED) + 10000) {
        __atomic_store_n(&said_id, id, __ATOMIC_RELAXED);
        __atomic_store_n(&said_ms, now, __ATOMIC_RELAXED);
        char what[3][24];
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            snprintf(what[i], sizeof(what[i]), pc->tried[i] ? "%d" : "untried", pc->rc[i]);
        fprintf(stderr, "efs: packed read ino=%llu segment g%u id=%016llx gen=%llx: %d of 3 "
                "fragments read (node %u rc=%s, node %u rc=%s, node %u rc=%s; need 2)\n",
                (unsigned long long)ino, (unsigned)ce->packed.publication_group,
                (unsigned long long)id, (unsigned long long)ce->packed.segment_generation, good,
                ce->fragment_nodes[0], what[0], ce->fragment_nodes[1], what[1],
                ce->fragment_nodes[2], what[2]);
    }
    return EFS_ERR_IO;
}

/* K34: a read that found fewer than two fragments may have skipped a member
 * only by this client's down-mark (a 30 s cooldown from an earlier stop),
 * although the member is back. Reprobe each down-marked placement member: a
 * member not last seen mute is probed here with one real exchange (an answered
 * protocol declaration clears the mark); a mute one is waited for until its
 * background probe's next verdict (K449). 1 when one came back, so the caller
 * reads again instead of failing on a single live fragment. */
static int read_reprobe_down(const efs_node_id_t nodes[EFS_NUM_FRAGMENTS])
{
    int back = 0;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
        if (nodes[i] && efs_client_node_is_down(nodes[i]) && efs_client_node_reprobe(nodes[i]))
            back = 1;
    if (!back && !efs_client_rpc_past_deadline() &&
        efs_client_nodes_wait_answer(nodes, EFS_NUM_FRAGMENTS, NULL) > 0)
        back = 1;
    return back;
}

/* Reconstruct one logical chunk from any 2 of 3 fragments. The three GETs run
 * concurrently so one slow/dead peer overlaps the others instead of adding a
 * full RTT; decode only needs any two, so we don't serialize on a straggler. */
static int efs_client_decode_placed_chunk_attempts(efs_ino_t ino, uint32_t chunk_index,
                                                   uint8_t *chunk_out, uint32_t chunk_size,
                                                   uint32_t frag_len, int max_attempts,
                                                   int treat_zero_cksum_as_hole,
                                                   const struct efs_chunk_entry *cep)
{
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t *frag_buf;
    uint8_t *frags[EFS_NUM_FRAGMENTS];
    struct efs_chunk_entry ce;
    int have_ce;

    memset(nodes, 0, sizeof(nodes));
    if (max_attempts < 1)
        max_attempts = 1;

    memset(&ce, 0, sizeof(ce));
    if (cep) {
        /* The caller's row: the same one its span overlay and its
         * publish observation use (fetch_published_once). */
        ce = *cep;
        have_ce = 1;
    } else {
        pthread_mutex_lock(&g_client.idx_mu);
        have_ce = (efs_export_get_chunk(&g_client.export, ino, chunk_index,
                                        &ce) == 0);
        pthread_mutex_unlock(&g_client.idx_mu);
    }
    /* W125: a packed base is decoded from its segment and verified against
     * the record reference; spans are overlaid by the caller as usual. */
    if (have_ce && ce.packed.segment_id) {
        if (chunk_index || ce.packed.ino != ino || ce.packed.record_generation != ce.generation)
            return EFS_ERR_PROTO;
        size_t needed = efs_packed_read_scratch_size(&ce.packed);
        if (!needed || needed > UINT32_MAX) return EFS_ERR_PROTO;
        if (efs_client_rpc_past_deadline()) return EFS_ERR_BUSY;
        void *scratch = demand_read_alloc((uint32_t)needed);
        if (!scratch) return EFS_ERR_BUSY; /* deadline passed */
        struct packed_fetch_ctx pctx = {.group = ce.packed.publication_group};
        int prc = efs_packed_read_base_scratch(&ce.packed, ce.fragment_nodes,
            (const uint8_t (*)[EFS_SUM_SIZE])ce.checksums, packed_fetch, &pctx,
            chunk_out, chunk_size, scratch, needed);
        /* A missing last fragment can hide an earlier holder skipped by
         * its stale down-mark. Re-probe recorded holders once for either
         * short-read status, under the same caller deadline (K36). */
        int recovered=0;
        efs_node_id_t short_of[EFS_NUM_FRAGMENTS] = {0};
        if ((prc == EFS_ERR_NET || prc == EFS_ERR_NOT_FOUND) &&
            !efs_client_rpc_past_deadline()) {
            for (unsigned i=0;i<EFS_NUM_FRAGMENTS && !efs_client_rpc_past_deadline();i++) {
                if (!pctx.tried[i] || pctx.rc[i]!=EFS_ERR_NET)continue;
                /* Its asynchronous health probe may already have cleared
                 * the down-mark since fetch skipped it. That is also a
                 * reason to retry, not proof that the first read tried it. */
                efs_node_id_t node=ce.fragment_nodes[i];
                short_of[i]=node;
                if (node && (!efs_client_node_is_down(node) || efs_client_node_reprobe(node)))
                    recovered=1;
            }
        }
        /* K449: a holder that is only silent: its probe's next verdict first */
        if (!recovered && efs_client_nodes_wait_answer(short_of, EFS_NUM_FRAGMENTS, NULL) > 0)
            recovered=1;
        if (recovered) {
            pctx = (struct packed_fetch_ctx){.group = ce.packed.publication_group};
            prc = efs_packed_read_base_scratch(&ce.packed, ce.fragment_nodes,
                (const uint8_t (*)[EFS_SUM_SIZE])ce.checksums, packed_fetch, &pctx,
                chunk_out, chunk_size, scratch, needed);
        }
        efs_buf_free(scratch, (uint32_t)needed);
        /* K37: a segment fragment its node does not have is lost data, not
         * a missing file: fewer than two fragments read is EIO, never
         * ENOENT on an open file. K41, K559: NET only while a silent holder
         * could still make two; EIO once fewer than two are possible. */
        int src = packed_short(ino, &ce, &pctx, prc);
        if (src != EFS_OK && (prc == EFS_ERR_NET || prc == EFS_ERR_NOT_FOUND)) { /* K559: as for a plain chunk */
            int could = 0;
            t_miss.good = 0;
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
                int frc = pctx.tried[i] ? pctx.rc[i] : EFS_ERR_NET;
                could += frc == EFS_OK || frc == EFS_ERR_NET || frc == EFS_ERR_BUSY;
                t_miss.good += frc == EFS_OK;
                t_miss.node[i] = ce.fragment_nodes[i];
                t_miss.rc[i] = frc;
            }
            if (could >= 2)
                return EFS_ERR_NET;
        }
        return src;
    }
    if (have_ce) {
        uint8_t zck[EFS_SUM_SIZE];
        efs_hash_zero_fragment_len(frag_len, zck);
        if (treat_zero_cksum_as_hole &&
            memcmp(ce.checksums[0], zck, EFS_SUM_SIZE) == 0 &&
            memcmp(ce.checksums[1], zck, EFS_SUM_SIZE) == 0 &&
            memcmp(ce.checksums[2], zck, EFS_SUM_SIZE) == 0) {
            memset(chunk_out, 0, chunk_size);
            return EFS_OK;
        }
    }
    /* B1: the chunk row is the only source of fragment nodes (writes may
     * have steered a fragment onto a spare, and membership changes move
     * placement). A missing row or one without a valid D1/D2/P stripe is
     * refused, never decoded from placement recomputed now. */
    if (!have_ce || !efs_fragment_nodes_valid(ce.fragment_nodes))
        return EFS_ERR_PROTO;
    memcpy(nodes, ce.fragment_nodes, sizeof(nodes));

    /* Heap / TLS: three fragments on a FUSE/main stack overflows easily and
     * SIGSEGV handlers without an alt stack cannot even log. Acquired only
     * for the ordinary path (a packed base uses its own scratch) and sized
     * for it: the two data fragments are received straight into the chunk's
     * halves, so only parity needs scratch (efs_decode_chunk skips the copy
     * of a fragment that is already in place, Oct 1 read review). Other
     * geometries receive all three into scratch. */
    int in_place = (size_t)frag_len * 2 == chunk_size;
    frag_buf = decode_frag_scratch(in_place ? frag_len
                                            : EFS_NUM_FRAGMENTS * frag_len);
    if (!frag_buf)
        return EFS_ERR_NOMEM;
    if (in_place) {
        frags[0] = chunk_out;
        frags[1] = chunk_out + frag_len;
        frags[2] = frag_buf;
    } else {
        frag_ptrs(frag_buf, frag_len, frags);
    }

    int order[EFS_NUM_FRAGMENTS] = {0, 1, 2};
    if (g_client.local_node_id != 0) {
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (nodes[i] == g_client.local_node_id) {
                int tmp = order[0];
                order[0] = order[i];
                order[i] = tmp;
                break;
            }
        }
    }

    int rc = EFS_ERR_DECODE;
    int integrity = 0; /* a fragment was refused: report that, not DECODE */
    int reprobed = 0;
    int could = 0; /* K559: fragments good or not reached in the last pass; two can still make the chunk */
    for (int attempt = 0; attempt < max_attempts; attempt++) {
        if (efs_client_rpc_past_deadline())
            return EFS_ERR_BUSY;
        could = 0;
        efs_read_peer_prefer(&read_peer_order, nodes, order, read_peer_now_ms());
        int have[EFS_NUM_FRAGMENTS] = {0, 0, 0};
        int good = 0;

        /* Fetch the two preferred fragments in parallel; pull the third
         * (parity) only if one of the first two fails. 2+1 reconstruction
         * needs any two fragments, and the all-up common case is served by the
         * two data fragments — saving a third GET, a third verify-hash, and a
         * third thread per chunk. A down node is skipped inside
         * efs_client_get_fragment (down-mark) and fails fast into the parity
         * fallback. */
        struct frag_get_job jobs[EFS_NUM_FRAGMENTS];

        /* Stage 1: the two preferred fragments in parallel. */
        for (int i = 0; i < 2; i++) {
            int fi = order[i];
            memset(&jobs[i], 0, sizeof(jobs[i]));
            jobs[i].node = nodes[fi];
            jobs[i].ino = ino;
            jobs[i].chunk_index = chunk_index;
            jobs[i].fi = fi;
            jobs[i].frag_len = frag_len;
            jobs[i].out = frags[fi];
            jobs[i].len = 0;
            jobs[i].rc = EFS_ERR_NET;
            jobs[i].chunk_generation = have_ce ? ce.generation : 0;
            jobs[i].expected_sum = have_ce ? ce.checksums[fi] : NULL;
        }
        /* Both GETs from this worker: send, one poll, recv. The frag
         * pool's condvar hop was ~16 futex per chunk (Oct 1). */
        get_two_parallel(jobs);
        for (int i = 0; i < 2; i++) {
            if (jobs[i].rc == EFS_ERR_CHECKSUM)
                integrity = 1;
            if (jobs[i].rc == EFS_ERR_NET || jobs[i].rc == EFS_ERR_BUSY)
                efs_read_peer_defer(&read_peer_order, jobs[i].node,
                    read_peer_now_ms(), efs_client_rpc_deadline_ms());
            if (jobs[i].rc == 0 && jobs[i].len == frag_len && !have[jobs[i].fi]) {
                efs_read_peer_succeeded(&read_peer_order, jobs[i].node);
                have[jobs[i].fi] = 1;
                good++;
            }
        }

        /* Stage 2: parity fallback only when a preferred fragment failed. */
        if (good < 2) {
            int fi = order[2];
            jobs[2].node = nodes[fi];
            jobs[2].ino = ino;
            jobs[2].chunk_index = chunk_index;
            jobs[2].fi = fi;
            jobs[2].frag_len = frag_len;
            jobs[2].out = frags[fi];
            jobs[2].len = 0;
            jobs[2].rc = EFS_ERR_NET;
            jobs[2].chunk_generation = have_ce ? ce.generation : 0;
            jobs[2].expected_sum = have_ce ? ce.checksums[fi] : NULL;
            frag_get_thread(&jobs[2]); /* single fetch: run inline */
            if (jobs[2].rc == EFS_ERR_CHECKSUM)
                integrity = 1;
            if (jobs[2].rc == 0 && jobs[2].len == frag_len && !have[fi]) {
                efs_read_peer_succeeded(&read_peer_order, jobs[2].node);
                have[fi] = 1;
                good++;
            }
        }

        pthread_once(&read_frag_prof_once, read_frag_prof_init);
        if (good < 2 && read_frag_prof) {
            static unsigned failures;
            if (__atomic_fetch_add(&failures, 1, __ATOMIC_RELAXED) < 64)
                fprintf(stderr, "read-fragments: ino=%llu ci=%u attempt=%d "
                        "nodes=%u/%u/%u fi=%d/%d/%d rc=%d/%d/%d "
                        "len=%u/%u/%u expected=%u deadline=%llu\n",
                        (unsigned long long)ino, chunk_index, attempt,
                        jobs[0].node, jobs[1].node, jobs[2].node,
                        jobs[0].fi, jobs[1].fi, jobs[2].fi,
                        jobs[0].rc, jobs[1].rc, jobs[2].rc,
                        jobs[0].len, jobs[1].len, jobs[2].len, frag_len,
                        (unsigned long long)efs_client_rpc_deadline_ms());
        }

        int missing = -1, a = -1, b = -1;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (!have[i]) {
                if (missing < 0)
                    missing = i;
            } else if (a < 0) {
                a = i;
            } else if (b < 0) {
                b = i;
            }
        }
        if (missing < 0) {
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
                if (i != a && i != b) {
                    missing = i;
                    break;
                }
            }
        }
        if (a < 0 || b < 0 || missing < 0) {
            /* K559: BUSY here is the pair's own time running out (get_two_parallel), so silence, never an answer. */
            could = good;
            t_miss.good = good;
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
                could += jobs[i].rc == EFS_ERR_NET || jobs[i].rc == EFS_ERR_BUSY;
                t_miss.node[i] = jobs[i].node;
                t_miss.rc[i] = jobs[i].rc;
            }
            /* Task DH: every fragment that failed answered NOT_FOUND. The
             * nodes say this generation is gone (a fold or CAS superseded
             * the map, the reaper removed it): the same map never succeeds,
             * so return now (rc unchanged) for the caller's row pull, not
             * after a 100 ms sleep per stale chunk (seconds per cold read
             * of a shared file, K38 test). Stage 2 ran: good < 2 here. */
            int gone = 0;
            for (int i = 0; i < EFS_NUM_FRAGMENTS && gone >= 0; i++)
                gone = jobs[i].rc == EFS_ERR_NOT_FOUND ? 1
                     : jobs[i].rc == EFS_OK ? gone : -1;
            if (gone > 0)
                break; /* rc stays DECODE, as after the last attempt */
            /* Fewer than 2 good fragments: a member skipped by a stale
             * down-mark is read at once if it answers (K34); otherwise a
             * brief backoff before refetch. */
            if (!reprobed && read_reprobe_down(nodes)) {
                reprobed = 1;
                if (attempt + 1 == max_attempts)
                    max_attempts++;
                continue;
            }
            if (attempt + 1 < max_attempts &&
                read_retry_pause(100000u * (unsigned)(attempt + 1)) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        if (efs_decode_chunk(frags, chunk_size, a, b, missing, chunk_out,
                             chunk_size) == 0) {
            rc = EFS_OK;
            break;
        }
    }
    if (rc != EFS_OK && could >= 2)
        return EFS_ERR_NET; /* K559: not reached, not lost: the caller waits (read_unreached) */
    return rc != EFS_OK && integrity ? EFS_ERR_CHECKSUM : rc;
}

static int fetch_mapping(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len,
                         const struct efs_chunk_entry *ce, int published);
static int fetch_published_once(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                                uint32_t len, struct efs_chunk_entry *obs,
                                int *have_obs);
/* Set around a read()'s own fetch. A flusher's merge base runs with its own window of the chunk open. */
static __thread int t_reader_fetch;
/* K473: since when this read() loses fetches of chunk t_lost_ci with its mapping unmoved; 0 none. */
static __thread uint64_t t_lost_since;
static __thread uint32_t t_lost_ci;

/* One read() call: a line and a count when it took more than 8 s in all (K473: its rounds have no total limit). */
struct read_timing {
    efs_ino_t ino;
    uint64_t began_ms;
    unsigned rounds;
};

static void read_timing_end(struct read_timing *t)
{
    static uint64_t slow;
    static unsigned most = 4; /* a line for each new maximum past the old limit, so the lines stay few */
    const uint64_t ms = efs_wait_now_ms() - t->began_ms;
    unsigned seen = __atomic_load_n(&most, __ATOMIC_RELAXED);

    if (t->rounds > seen &&
        __atomic_compare_exchange_n(&most, &seen, t->rounds, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED))
        fprintf(stderr, "efs: read rounds ino=%llu rounds=%u ms=%llu\n", (unsigned long long)t->ino, t->rounds,
                (unsigned long long)ms);
    if (ms <= 8000u)
        return;
    fprintf(stderr, "efs: read slow ino=%llu ms=%llu rounds=%u slow_reads=%llu\n", (unsigned long long)t->ino,
            (unsigned long long)ms, t->rounds, (unsigned long long)__atomic_add_fetch(&slow, 1, __ATOMIC_RELAXED));
}

#define READ_TIMED(ino) \
    struct read_timing timing __attribute__((cleanup(read_timing_end))) = {(ino), efs_wait_now_ms(), 0}

/* A fold or a CAS supersedes the chunk's base and every span it observed,
 * and the reaper deletes those objects within a second of the apply (L7,
 * no grace). A fetch against the map this client pulled before that fold
 * then gets NOT_FOUND on a fragment that is legitimately gone. That is a
 * stale map, not a lost chunk: pull the chunk's current row once and read
 * against it. A second failure is the caller's error (never zero-fill). */
int efs_client_fetch_published_chunk(efs_ino_t ino, uint32_t ci,
                                     uint8_t *buf, uint32_t len)
{
    return efs_client_fetch_published_chunk_obs(ino, ci, buf, len, NULL,
                                                NULL);
}

/* obs/have_obs: the chunk row (base generation, span list, newest seq)
 * this image was built from. A fold's publish must name THAT row, not a
 * later read of the table — a GETCHUNKS window pulled for a neighbouring
 * chunk (D2 lanes) can refresh this row between the fetch and the PUT,
 * and a fold that names the refreshed list while holding the old image
 * passes the server's FOLD_LIST check and drops the newer peer span
 * (IOR hard 36-rank cold verify: 7 of 288000 records wrong, Sep 30). */
/* K559 (D64): a chunk not reached is read again until 30 s pass without progress. Progress is only more good
 * fragments than any earlier pass of this call saw; a chunk has at most one while it fails, so the end moves once and a
 * read() ends after about 60 s at the latest. `cap` is a deadline the caller already runs under (the merge base of a
 * write or flush): the wait ends there and adds nothing. Sleeps on the caller's thread with nothing held. */
struct read_wait { uint64_t began, end, cap, prev; unsigned pass; int best; };

static void read_wait_done(struct read_wait *w)
{
    /* An end set before is not put back: ll_read_body() asks efs_client_rpc_past_deadline() after the read, so
     * ll_read()'s 16 s end would turn bytes got at 20 s into EIO. ll_read()'s own cleanup restores it. */
    if (w->pass && !w->prev)
        efs_client_rpc_set_deadline_ms(0);
}

static int read_wait_ended(void)
{
    return efs_wait_cancelled() || efs_client_session_fenced() ||
           (efs_client_read_killed && efs_client_read_killed());
}

/* 1: read again. 0: *rc stands. */
static int read_unreached(struct read_wait *w, int *rc)
{
    if ((*rc != EFS_ERR_NET && *rc != EFS_ERR_BUSY) || read_wait_ended())
        return 0;
    const uint64_t now = efs_wait_now_ms();
    if (!w->pass) {
        w->prev = efs_client_rpc_deadline_ms();
        w->end = w->began + EFS_IO_TIMEOUT_MS;
        w->best = t_miss.good;
    } else if (t_miss.good > w->best) {
        w->best = t_miss.good;
        w->end = now + EFS_IO_TIMEOUT_MS;
    }
    if (w->cap && w->cap < w->end)
        w->end = w->cap;
    if (now >= w->end) {
        if (w->pass)
            *rc = EFS_ERR_NET; /* the last pass ran out of the wait's own time: not reached, never EBUSY */
        static uint64_t said;
        if (now >= __atomic_load_n(&said, __ATOMIC_RELAXED) + 1000) {
            __atomic_store_n(&said, now, __ATOMIC_RELAXED);
            fprintf(stderr, "efs: read not reached (NET) after %llu ms, %u passes, no progress: nodes=%u/%u/%u "
                    "rc=%d/%d/%d good=%d (ends after 30 s without progress, about 60 s at most)\n",
                    (unsigned long long)(now - w->began), w->pass, t_miss.node[0], t_miss.node[1], t_miss.node[2],
                    t_miss.rc[0], t_miss.rc[1], t_miss.rc[2], t_miss.good);
        }
        return 0;
    }
    efs_client_rpc_set_deadline_ms(w->end);
    uint64_t pause = 100u << (w->pass < 4 ? w->pass : 4);
    if (pause > 1000)
        pause = 1000;
    if (pause > w->end - now)
        pause = w->end - now;
    w->pass++;
    usleep((useconds_t)pause * 1000);
    return !read_wait_ended();
}

int efs_client_fetch_published_chunk_obs(efs_ino_t ino, uint32_t ci,
                                         uint8_t *buf, uint32_t len,
                                         struct efs_chunk_entry *obs,
                                         int *have_obs)
{
    struct read_wait wait __attribute__((cleanup(read_wait_done))) = {0};
    struct efs_chunk_entry mine;
    /* A read()'s pool job returns to its caller; a merge base waits here, within the deadline it already has. */
    if (!t_pool_job) {
        wait.began = efs_wait_now_ms();
        wait.cap = efs_client_rpc_deadline_ms();
        if (!wait.cap)
            wait.cap = wait.began + EFS_IO_TIMEOUT_MS;
        t_miss.good = 0;
    }
again:;
    int row = buf && len && len == data_chunk_size() ? efs_client_row_refresh(ino, ci, &mine) : 0;
    if (row < 0)
        return row; /* K485: never the row from before this mount's commit */
    if (row) {
        if (obs) {
            memset(obs, 0, sizeof(*obs));
            if (row == 1) *obs = mine;
        }
        if (have_obs) *have_obs = row == 1;
        if (row == 1) {
            int frc = fetch_mapping(ino, ci, buf, len, &mine, 1);
            if (!t_pool_job && read_unreached(&wait, &frc))
                goto again;
            return frc;
        }
        memset(buf, 0, len);
        return EFS_OK;
    }
    int rc = fetch_published_once(ino, ci, buf, len, obs, have_obs);

    if (rc == EFS_OK || rc == EFS_ERR_INVAL || rc == EFS_ERR_NOMEM)
        return rc;
    {
        struct efs_chunk_entry b, a;
        int hb, ha, prc, rc2;
        uint8_t absent = 0;
        static uint64_t last_log_us;
        struct timespec ts;
        uint64_t now;

        memset(&b, 0, sizeof(b));
        memset(&a, 0, sizeof(a));
        pthread_mutex_lock(&g_client.idx_mu);
        hb = (efs_export_get_chunk(&g_client.export, ino, ci, &b) == 0);
        pthread_mutex_unlock(&g_client.idx_mu);
        /* Asked first: a PUT that lands during the pull has closed its window by the time the reply is read. */
        const int putting = t_reader_fetch && put_win_open_in(ino, ci, ci);
        prc = efs_client_pull_chunks_range_absent(ino, ci, ci + 1, &absent);
        if (prc != EFS_OK)
            return prc;
        if (absent & 1u) {
            /* K473: no row yet, and this mount's PUT of the chunk is in flight: not a hole, the reader tries again. */
            if (putting || (t_reader_fetch && put_win_open_in(ino, ci, ci)))
                return EFS_ERR_NOT_FOUND;
            /* A peer truncate can delete the published row while the local
             * table retains its old base/spans (or an unreported PUT).
             * Successful GETCHUNKS absence is authority for this image;
             * neither a failed RPC nor a failed object GET is a hole.
             * Leave staging intact for its owner, but don't retry its map. */
            memset(buf, 0, len);
            if (obs) memset(obs, 0, sizeof(*obs));
            if (have_obs) *have_obs = 0;
            return EFS_OK;
        }
        rc2 = fetch_published_once(ino, ci, buf, len, obs, have_obs);
        if (rc2 == EFS_OK)
            return EFS_OK;
        pthread_mutex_lock(&g_client.idx_mu);
        ha = (efs_export_get_chunk(&g_client.export, ino, ci, &a) == 0);
        pthread_mutex_unlock(&g_client.idx_mu);
        clock_gettime(CLOCK_MONOTONIC, &ts);
        now = (uint64_t)ts.tv_sec * 1000000ull + (uint64_t)ts.tv_nsec / 1000;
        if (now - last_log_us > 1000000ull) {
            last_log_us = now;
            fprintf(stderr,
                    "efs: fetch published ino=%llu ci=%u rc=%d then pull rc=%d "
                    "rc=%d map before gen=%llx nd=%u seq=%llx (%d) after "
                    "gen=%llx nd=%u seq=%llx (%d)\n",
                    (unsigned long long)ino, ci, rc, prc, rc2,
                    (unsigned long long)b.generation, b.ndelta,
                    (unsigned long long)b.delta_seq, hb,
                    (unsigned long long)a.generation, a.ndelta,
                    (unsigned long long)a.delta_seq, ha);
        }
        if (!t_pool_job && read_unreached(&wait, &rc2))
            goto again;
        return rc2;
    }
}

/* Decode the exact mapping the caller observed. A shared reader obtains
 * this image from its own GETCHUNKS reply, independently of local staging. */
static int fetch_mapping(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len,
                         const struct efs_chunk_entry *ce, int published)
{
    uint32_t frag_len = data_frag_size();
    uint8_t zck[EFS_SUM_SIZE];
    int stub = 0;
    /* Hole, not a GET. Reasons a GET here is DECODE:
     *  - truncate stubs (zero digest / all-zero checksums, no objects)
     *  - size grown with no chunk map (ftruncate)
     *  - recycled ino leftover `{ci}.{fi}` (store keys ignore inode gen)
     * A published non-stub mapping is a real object; fail loud. */
    if (published) {
        efs_hash_zero_fragment_len(frag_len, zck);
        if ((memcmp(ce->checksums[0], zck, EFS_SUM_SIZE) == 0 &&
             memcmp(ce->checksums[1], zck, EFS_SUM_SIZE) == 0 &&
             memcmp(ce->checksums[2], zck, EFS_SUM_SIZE) == 0) ||
            (efs_bytes_are_zero(ce->checksums[0], EFS_SUM_SIZE) &&
             efs_bytes_are_zero(ce->checksums[1], EFS_SUM_SIZE) &&
             efs_bytes_are_zero(ce->checksums[2], EFS_SUM_SIZE)))
            stub = 1;
        else {
            efs_hash_zero_fragment(zck);
            if (memcmp(ce->checksums[0], zck, EFS_SUM_SIZE) == 0 &&
                memcmp(ce->checksums[1], zck, EFS_SUM_SIZE) == 0 &&
                memcmp(ce->checksums[2], zck, EFS_SUM_SIZE) == 0)
                stub = 1;
        }
    }
    if (stub || !published ||
        (ce->read_view.count && ce->read_view.parts[0].len == 0))
        memset(buf, 0, len);
    else {
        int rc = efs_client_decode_placed_chunk_attempts(ino, ci, buf, len,
                                                         frag_len, 2, 0, ce);
        if (rc != EFS_OK)
            return rc;
    }
    if (!published)
        return EFS_OK;
    if (ce->read_view.count) {
        if (ce->read_view.chunk_size != len ||
            ce->read_view.count != ce->ndelta + 1 ||
            ce->read_view.parts[0].off || ce->read_view.parts[0].len > len)
            return EFS_ERR_PROTO;
        memset(buf + ce->read_view.parts[0].len, 0,
               len - ce->read_view.parts[0].len);
    }
    return overlay_chunk_deltas_ce(ino, ci, buf, len, ce);
}

static int fetch_published_once(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                                uint32_t len, struct efs_chunk_entry *obs,
                                int *have_obs)
{
    uint32_t cs = data_chunk_size();
    if (!buf || !cs || len != cs)
        return EFS_ERR_INVAL;
    int published = 0;
    struct efs_chunk_entry ce;

    memset(&ce, 0, sizeof(ce));
    pthread_mutex_lock(&g_client.idx_mu);
    published = (efs_export_get_chunk(&g_client.export, ino, ci, &ce) == 0);
    pthread_mutex_unlock(&g_client.idx_mu);
    /* One read of the row serves the base decode, the span overlay and
     * the caller's observation. */
    if (obs)
        *obs = ce;
    if (have_obs)
        *have_obs = published;
    if (obs && !published) {
        /* A flush merging onto "no row" builds its image on zeros. With
         * the local table a cache (D2 windows, the evictor) this can be
         * a dropped row, not a first write. Count it. */
        static uint64_t n, last_us;
        struct timespec ts;
        uint64_t now;

        clock_gettime(CLOCK_MONOTONIC, &ts);
        now = (uint64_t)ts.tv_sec * 1000000ull + (uint64_t)ts.tv_nsec / 1000;
        __sync_fetch_and_add(&n, 1);
        if (now - last_us > 1000000ull) {
            last_us = now;
            fprintf(stderr, "efs: merge base norow ino=%llu ci=%u n=%llu\n",
                    (unsigned long long)ino, ci, (unsigned long long)n);
        }
    }
    return fetch_mapping(ino, ci, buf, len, &ce, published);
}


static int get_fragment_run(efs_node_id_t node_id, efs_ino_t ino, uint32_t chunk_index,
                            uint32_t fragment_index, uint32_t expected_frag_len,
                            uint8_t *data, uint32_t *data_len,
                            uint8_t checksum[EFS_SUM_SIZE],
                            uint64_t chunk_generation)
{
    if (node_id == 0 || expected_frag_len == 0)
        return EFS_ERR_INVAL;

    /* Skip nodes already marked down: a dead pooled fd would otherwise cost a
     * full SO_RCVTIMEO (30s) per attempt before we even try the next peer. */
    if (efs_client_node_is_down(node_id))
        return EFS_ERR_NET;

    for (int attempt = 1; attempt <= 3; attempt++) {
        if (efs_client_rpc_past_deadline())
            return EFS_ERR_BUSY;
        struct efs_conn *conn = efs_client_conn_get(node_id);
        if (!conn) {
            /* Not a node failure: conn_get counts connect failures
             * itself, and a pool checkout timeout is load, not death
             * (see put_fragments). */
            if (attempt < 3) {
                if (read_retry_pause(50000u * (unsigned)attempt) != EFS_OK)
                    return EFS_ERR_BUSY;
                continue;
            }
            return EFS_ERR_NET;
        }

        struct efs_msg_get_chunk req;
        memset(&req, 0, sizeof(req));
        req.export_id = g_client.export_id;
        req.ino = ino;
        req.chunk_index = chunk_index;
        req.fragment_index = fragment_index;
        if (chunk_generation && chunk_generation != EFS_CHUNK_BASE_UNCOND)
            req.chunk_generation = chunk_generation;
        else {
            struct efs_chunk_entry ce;
            pthread_mutex_lock(&g_client.idx_mu);
            if (efs_export_get_chunk(&g_client.export, ino, chunk_index,
                                     &ce) == 0 &&
                ce.generation != EFS_CHUNK_BASE_UNCOND)
                req.chunk_generation = ce.generation;
            pthread_mutex_unlock(&g_client.idx_mu);
        }

        /* Zero-copy receive: status + checksum + fragment land directly in the
         * caller's buffers — no malloc + 64 KiB memcpy per GET. */
        uint8_t reply_type = 0;
        uint8_t status = 0;
        if (efs_conn_send_msg(conn, EFS_MSG_GET_CHUNK, &req, sizeof(req)) != 0 ||
            efs_conn_recv_msg_into(conn, &reply_type, &status,
                                   checksum, EFS_SUM_SIZE,
                                   data, expected_frag_len) != 0 ||
            reply_type != EFS_MSG_GET_CHUNK_REPLY) {
            efs_client_conn_drop(node_id, conn);
            efs_client_node_note_fail(node_id);
            if (attempt < 3) {
                if (read_retry_pause(50000u * (unsigned)attempt) != EFS_OK)
                    return EFS_ERR_BUSY;
                continue;
            }
            return EFS_ERR_NET;
        }

        if (status != EFS_GET_CHUNK_OK) {
            efs_client_conn_release(node_id, conn);
            if (status == EFS_GET_CHUNK_INTEGRITY) {
                fprintf(stderr, "read: I25 node %u refused fragment ino=%llu ci=%u fi=%u\n",
                        (unsigned)node_id, (unsigned long long)ino, chunk_index,
                        fragment_index);
                return EFS_ERR_CHECKSUM;
            }
            return EFS_ERR_NOT_FOUND;
        }
        *data_len = expected_frag_len;

        /* Match the ordinary parallel GET path, including zero payloads. */
        int sum_ok = fragment_reply_verified(data, expected_frag_len, checksum);
        if (!sum_ok) {
            efs_client_conn_release(node_id, conn);
            return EFS_ERR_CHECKSUM;
        }

        efs_client_conn_release(node_id, conn);
        efs_client_node_note_ok(node_id);
        return EFS_OK;
    }
    return EFS_ERR_NET;
}

/* Span overlays and parity fallback use this path too. Bound the entire
 * fragment attempt, including cold connection declaration and retries, so a
 * silent peer cannot consume the enclosing read budget before reconstruction
 * tries its other fragments. Never extend an inherited deadline. */
int efs_client_get_fragment(efs_node_id_t node_id, efs_ino_t ino,
                            uint32_t chunk_index, uint32_t fragment_index,
                            uint32_t expected_frag_len, uint8_t *data,
                            uint32_t *data_len, uint8_t checksum[EFS_SUM_SIZE],
                            uint64_t chunk_generation)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = read_peer_now_ms() + (uint64_t)read_frag_timeout_ms;
    if (previous && previous < deadline)
        deadline = previous;
    efs_client_rpc_set_deadline_ms(deadline);
    int rc = get_fragment_run(node_id, ino, chunk_index, fragment_index,
                              expected_frag_len, data, data_len, checksum,
                              chunk_generation);
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}


struct get_batch {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int remaining;
};

/* 4096 x 2 x 128 KiB = 1 GiB. Part D bypasses the kernel page cache
 * (FOPEN_DIRECT_IO); this is the client read cache for demand + prefetch.
 * Writes invalidate per-ci after PUT. */
#define RDCACHE_SLOTS  4096
#define RDCACHE_WAYS   2
#define RDCACHE_STRIPES 64
struct rdcache_ent {
    efs_ino_t ino;
    uint32_t ci;
    uint8_t *data;
    uint32_t len;
    uint32_t tick;
    uint64_t gen; /* chunk-map generation these bytes were decoded from */
    int published; /* K212: the base and every span of gen, no own unpublished byte: a hit has nothing to repaint */
    int pending;  /* a fetch of this key is in flight; data may be stale */
    uint64_t pending_key; /* read key that fetch is for; 0 = unknown */
    int pins;     /* readers replying straight out of data (efs_client_read_refs):
                   * never a victim, never overwritten while > 0 */
    int was_read; /* K265: copied out or pinned since the store (under the stripe mutex) */
    uint32_t stored_at; /* K265: steal cursor at the store */
};
static struct {
    pthread_mutex_t mu[RDCACHE_STRIPES];
    pthread_cond_t cv[RDCACHE_STRIPES];
    int mu_ready;
    struct rdcache_ent e[RDCACHE_SLOTS][RDCACHE_WAYS];
    uint32_t tick;
} g_rdcache;

static pthread_mutex_t g_rdcache_init_mu = PTHREAD_MUTEX_INITIALIZER;

static void rdcache_ensure(void)
{
    if (__atomic_load_n(&g_rdcache.mu_ready, __ATOMIC_ACQUIRE))
        return;
    pthread_mutex_lock(&g_rdcache_init_mu);
    if (!g_rdcache.mu_ready) {
        for (int i = 0; i < RDCACHE_STRIPES; i++) {
            pthread_mutex_init(&g_rdcache.mu[i], NULL);
            pthread_cond_init(&g_rdcache.cv[i], NULL);
        }
        __atomic_store_n(&g_rdcache.mu_ready, 1, __ATOMIC_RELEASE);
    }
    pthread_mutex_unlock(&g_rdcache_init_mu);
}

static uint32_t rdcache_slot(efs_ino_t ino, uint32_t ci)
{
    /* Allocations in one metadata shard differ by 4096: masking a
     * product sent all of their chunk-0 reads to one two-way bucket.
     * Mix the allocation counter, then retain the chunk-index permutation
     * so one file's sequential chunks do not collide within a cache lap.
     * K264: the permutation repeats every 4096 chunks (512 MiB), so each
     * such block starts at its own golden-ratio offset, or readers of
     * aligned ranges share every bucket. */
    uint64_t h = efs_ino_lock_slot(ino, RDCACHE_SLOTS);
    uint64_t at = ci + ((ci / RDCACHE_SLOTS * UINT64_C(0x9E3779B97F4A7C15)) >> 52); /* 52: 64 - log2(SLOTS) */
    h ^= at * UINT64_C(0xBF58476D1CE4E5B9);
    return (uint32_t)(h & (RDCACHE_SLOTS - 1));
}

static pthread_mutex_t *rdcache_mu(uint32_t slot)
{
    rdcache_ensure();
    return &g_rdcache.mu[slot & (RDCACHE_STRIPES - 1)];
}

/* Pressure can discard only reproducible, unpinned clean read bodies.
 * Pending fetches and zero-copy reply pins retain their owner. */
void efs_rdcache_trim(void)
{
    rdcache_ensure();
    for (uint32_t sh = 0; sh < RDCACHE_STRIPES; sh++) {
        pthread_mutex_lock(&g_rdcache.mu[sh]);
        for (uint32_t s = sh; s < RDCACHE_SLOTS; s += RDCACHE_STRIPES)
            for (uint32_t w = 0; w < RDCACHE_WAYS; w++) {
                struct rdcache_ent *e = &g_rdcache.e[s][w];
                if (e->data && !e->pending && !e->pins) {
                    efs_buf_free(e->data, e->len);
                    memset(e, 0, sizeof(*e));
                }
            }
        pthread_mutex_unlock(&g_rdcache.mu[sh]);
    }
}

/* Called only while constructing demand jobs, before taking index/cache
 * locks or submitting the batch. Reclaim reproducible bodies first, then
 * allow in-flight owners a bounded opportunity to release capacity. */
/* A demand read waits for a buffer within its RPC deadline (read buffers
 * are transient and have their own headroom); it gave up after 20 ms
 * before and the read failed ENOMEM while writers held the budget. */
static void *demand_read_alloc(uint32_t len)
{
    if (efs_client_rpc_past_deadline())
        return NULL;
    void *p = efs_buf_alloc_read(len);
    if (p) return p;
    efs_rdcache_trim();
    struct timespec t0;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    for (unsigned attempt = 0; ; attempt++) {
        struct timespec t1;
        clock_gettime(CLOCK_MONOTONIC, &t1);
        /* No caller deadline: still bounded (30 s), then ENOMEM. */
        if (efs_client_rpc_past_deadline() ||
            (!efs_client_rpc_deadline_ms() && t1.tv_sec - t0.tv_sec > 30))
            return NULL;
        p = efs_buf_alloc_read(len);
        if (p) return p;
        struct timespec delay = { .tv_sec = 0, .tv_nsec = attempt < 100 ? 1000000 : 10000000 };
        nanosleep(&delay, NULL);
    }
}

static struct rdcache_ent *rdcache_find(uint32_t s, efs_ino_t ino, uint32_t ci)
{
    for (int w = 0; w < RDCACHE_WAYS; w++) {
        struct rdcache_ent *e = &g_rdcache.e[s][w];
        if (e->data && e->ino == ino && e->ci == ci)
            return e;
    }
    return NULL;
}

/* Cached bodies are speculative allocations, admitted only below half the
 * buffer budget. Once the cache itself holds that much, every refused
 * allocation dropped the store, so new chunks were never cached and each
 * 32 KiB read refetched its whole chunk (Oct 15 Intel: 2 fragment GETs per
 * read once ~160 MiB was cached, 1 per chunk on a fresh client).
 *
 * Take the body of a clean way instead: unpinned, not pending, exactly
 * `len` bytes (its charge moves with it, no free or alloc). K265: the
 * least recently used body a reader has read goes first; read-ahead still
 * waiting for its reader looks older and was dropped and fetched twice.
 * Scans 64-slot windows from a rotating cursor, up to 8 for a read body,
 * on past those only until any candidate, at most one pass. Holds one
 * stripe at a time and re-checks the way before detaching it, so it must
 * be called with no stripe held. */
#define RDCACHE_STEAL_WINDOW 64
/* With no read body in reach a steal still has to give one up, or new chunks
 * are not cached: the oldest, whose reader is the likeliest to be gone. */
#define RDCACHE_STEAL_WINDOWS 8
/* A reader that went away leaves its read-ahead unread for good, so the wait
 * is bounded. 1,024 is the measured value: the cache held about 1,000 bodies
 * (K265), and with half the readers leaving their read-ahead it was reached
 * and reads were still faster than without the order. */
#define RDCACHE_UNREAD_STEALS 1024
static uint32_t g_rdcache_steal_cursor;

static uint8_t *rdcache_steal_body(uint32_t len)
{
    uint32_t start = __atomic_fetch_add(&g_rdcache_steal_cursor,
                                        RDCACHE_STEAL_WINDOW, __ATOMIC_RELAXED);
    uint32_t best_s = 0, best_tick = 0, best_ci = 0;
    efs_ino_t best_ino = 0;
    int best_w = -1, best_waits = 1;
    uint8_t *body = NULL;

    rdcache_ensure();
    for (uint32_t i = 0; i < RDCACHE_SLOTS; i++) {
        uint32_t s = (start + i) & (RDCACHE_SLOTS - 1);
        pthread_mutex_t *mu = &g_rdcache.mu[s & (RDCACHE_STRIPES - 1)];

        if (best_w >= 0 && i % RDCACHE_STEAL_WINDOW == 0 &&
            (!best_waits || i >= RDCACHE_STEAL_WINDOWS * RDCACHE_STEAL_WINDOW))
            break;
        pthread_mutex_lock(mu);
        for (int w = 0; w < RDCACHE_WAYS; w++) {
            struct rdcache_ent *e = &g_rdcache.e[s][w];
            if (!e->data || e->pending || e->pins > 0 || e->len != len)
                continue;
            /* The cursor moves one window per steal. */
            int waits = !e->was_read &&
                __atomic_load_n(&g_rdcache_steal_cursor, __ATOMIC_RELAXED) - e->stored_at <
                    RDCACHE_UNREAD_STEALS * RDCACHE_STEAL_WINDOW;
            if (best_w < 0 || waits < best_waits ||
                (waits == best_waits && (int32_t)(e->tick - best_tick) < 0)) {
                best_waits = waits;
                best_s = s;
                best_w = w;
                best_tick = e->tick;
                best_ino = e->ino;
                best_ci = e->ci;
            }
        }
        pthread_mutex_unlock(mu);
    }
    if (best_w < 0)
        return NULL;
    pthread_mutex_t *mu = &g_rdcache.mu[best_s & (RDCACHE_STRIPES - 1)];
    pthread_mutex_lock(mu);
    struct rdcache_ent *e = &g_rdcache.e[best_s][best_w];
    if (e->data && !e->pending && e->pins == 0 && e->len == len &&
        e->ino == best_ino && e->ci == best_ci && e->tick == best_tick) {
        body = e->data;
        memset(e, 0, sizeof(*e));
    }
    pthread_mutex_unlock(mu);
    return body;
}

/* Generation the local chunk map names. 0 = no row. Taken without the
 * rdcache lock: idx_mu must not be acquired under an rdcache stripe. */
static uint64_t rdcache_map_gen(efs_ino_t ino, uint32_t ci)
{
    struct efs_chunk_entry ce;
    int ok;
    uint64_t g;

    pthread_mutex_lock(&g_client.idx_mu);
    ok = efs_export_get_chunk(&g_client.export, ino, ci, &ce) == 0;
    pthread_mutex_unlock(&g_client.idx_mu);
    if (!ok)
        return 0;
    g = efs_chunk_read_key(&ce);
    return g;
}

/* Fetch one span object and paint [off, len) onto the base image.
 * The object is a full chunk generation (export fragment size, so
 * O_DIRECT stores it). Only the published range is copied; the rest
 * of that generation is not the base. A failure fails the read:
 * dropping the span would return a hole where a writer committed. */
/* *transient (may be NULL): a fragment GET failed with NET/BUSY, so a
 * DECODE result says nothing about whether the object exists. */
static int overlay_one_delta_ex(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                                uint32_t chunk_len, const struct efs_chunk_delta *d,
                                int *transient)
{
    uint32_t frag_len, i, ngood;
    uint8_t *frags[EFS_NUM_FRAGMENTS];
    int have[EFS_NUM_FRAGMENTS];
    int a = -1, b = -1, missing = -1, integrity = 0, reprobed = 0;

    if (!d || d->len == 0 || (uint64_t)d->off + d->len > chunk_len ||
        (chunk_len % 2u) != 0)
        return EFS_ERR_INVAL;
    frag_len = chunk_len / 2;
    /* The two data fragments already form the decoded image. As for a
     * base GET, receive into its halves and reconstruct in place. Never
     * paint the caller's bytes until both fragments have been verified.
     * Keep only ordinary small scratch for the lifetime of a worker. */
    uint8_t *owned = NULL, *decoded;
    if (chunk_len <= EFS_MIN_CHUNK_SIZE)
        decoded = decode_frag_scratch(EFS_NUM_FRAGMENTS * frag_len);
    else
        decoded = owned = malloc((size_t)EFS_NUM_FRAGMENTS * frag_len);
    if (!decoded)
        return EFS_ERR_NOMEM;
    for (i = 0; i < EFS_NUM_FRAGMENTS; i++)
        frags[i] = decoded + (size_t)i * frag_len;
retry_fragments:
    a = b = missing = -1;
    memset(have, 0, sizeof(have));
    ngood = 0;
    /* A read knows the immutable span generation. Use the same paired
     * GET and receive/mapping digest checks as a base. The writer's
     * replay (transient) and an implicit generation keep the serial path. */
    int pair = !transient && d->generation && d->generation != EFS_CHUNK_BASE_UNCOND;
    uint64_t retry_until = 0;
    struct frag_get_job jobs[2];
    if (pair) {
        for (i = 0; i < 2; i++)
            jobs[i] = (struct frag_get_job){
                .node = d->nodes[i], .ino = ino, .chunk_index = ci, .fi = (int)i,
                .frag_len = frag_len, .out = frags[i], .chunk_generation = d->generation,
                .expected_sum = d->checksums[i], .rc = EFS_ERR_NET};
        uint64_t previous = efs_client_rpc_deadline_ms();
        uint64_t until = read_peer_now_ms() + read_frag_timeout_ms;
        efs_client_rpc_set_deadline_ms(previous && previous < until ? previous : until);
        get_two_parallel(jobs);
        retry_until = until + read_frag_timeout_ms;
        efs_client_rpc_set_deadline_ms(previous);
    }
    for (i = 0; i < EFS_NUM_FRAGMENTS && ngood < 2; i++) {
        int grc;
        if (pair && i < 2) {
            grc = jobs[i].rc;
            if (grc == EFS_OK && jobs[i].len != frag_len)
                grc = EFS_ERR_CHECKSUM;
        } else {
            uint32_t got = 0;
            uint8_t sum[EFS_SUM_SIZE];
            grc = efs_client_get_fragment(d->nodes[i], ino, ci, i, frag_len,
                                          frags[i], &got, sum, d->generation);
            if (grc == EFS_OK && (got != frag_len || memcmp(sum, d->checksums[i], EFS_SUM_SIZE)))
                grc = EFS_ERR_CHECKSUM;
        }
        if (grc == EFS_OK) {
            have[i] = 1;
            ngood++;
        } else if (grc == EFS_ERR_CHECKSUM) {
            integrity = 1;
        } else if (transient && (grc == EFS_ERR_NET || grc == EFS_ERR_BUSY)) {
            *transient = 1;
        }
    }
    /* Ask parity before retrying a stalled peer. With one verified
     * data fragment, parity can finish the read in the time left.
     * Only retry transport failures while still short of two, within
     * the original two data-attempt budgets. */
    if (pair && ngood < 2) {
        uint64_t previous = efs_client_rpc_deadline_ms();
        if (!previous || previous > retry_until)
            efs_client_rpc_set_deadline_ms(retry_until);
        for (i = 0; i < 2 && ngood < 2 && !efs_client_rpc_past_deadline(); i++) {
            struct frag_get_job *j = &jobs[i];
            if ((j->rc != EFS_ERR_NET && j->rc != EFS_ERR_BUSY) ||
                !j->node || efs_client_node_is_down(j->node))
                continue;
            frag_get_thread(j);
            if (j->rc == EFS_OK && j->len == frag_len) {
                have[i] = 1;
                ngood++;
            } else if (j->rc == EFS_ERR_CHECKSUM || j->rc == EFS_OK) {
                integrity = 1;
            }
        }
        efs_client_rpc_set_deadline_ms(previous);
    }
    /* Like a base stripe, a published span may have skipped a recovered
     * member solely because of this client's earlier cooldown. Before
     * declaring it undecodable, re-probe its recorded nodes once and retry
     * only if one actually answers. No placement change, new deadline or
     * integrity bypass: every fragment still needs the same identity/hash. */
    if (ngood < 2 && !reprobed && !efs_client_rpc_past_deadline() &&
        read_reprobe_down(d->nodes)) {
        reprobed = 1;
        goto retry_fragments;
    }
    for (i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        if (!have[i]) {
            if (missing < 0)
                missing = (int)i;
        } else if (a < 0) {
            a = (int)i;
        } else if (b < 0) {
            b = (int)i;
        }
    }
    if (a < 0 || b < 0 || missing < 0 ||
        efs_decode_chunk(frags, chunk_len, a, b, missing, decoded,
                         chunk_len) != 0) {
        free(owned);
        return integrity ? EFS_ERR_CHECKSUM : EFS_ERR_DECODE;
    }
    memcpy(buf + d->off, decoded + d->off, d->len);
    free(owned);
    return EFS_OK;
}

static int overlay_one_delta(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                             uint32_t chunk_len, const struct efs_chunk_delta *d)
{
    return overlay_one_delta_ex(ino, ci, buf, chunk_len, d, NULL);
}

/* K38: paint span d from its own object (this client's landed PUT) onto
 * buf. EFS_ERR_NET when a fragment could not be reached; DECODE,
 * CHECKSUM and INVAL mean the object is not readable as named. */
int efs_client_overlay_span(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                            uint32_t len, const struct efs_chunk_delta *d)
{
    int transient = 0;
    int rc = overlay_one_delta_ex(ino, ci, buf, len, d, &transient);

    return rc == EFS_ERR_DECODE && transient ? EFS_ERR_NET : rc;
}

static int overlay_chunk_deltas_ce(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                                   uint32_t chunk_len,
                                   const struct efs_chunk_entry *cep)
{
    struct efs_chunk_entry ce = *cep;
    uint32_t i;
    int rc = EFS_OK;

    for (i = 0; i < ce.ndelta && rc == EFS_OK; i++) {
        /* A fold leaves a len-0 tombstone in the trailer (the apply keeps
         * and skips it, meta_apply.c). It carries no bytes; painting it
         * was EFS_ERR_INVAL, and every read of a once-folded chunk failed
         * with EIO (posix basic_overwrite_middle, Sep 29). */
        if (ce.deltas[i].len == 0)
            continue;
        struct efs_chunk_delta d = ce.deltas[i];
        if (ce.read_view.count) {
            const struct efs_fence_part *p;
            if (ce.read_view.chunk_size != chunk_len ||
                ce.read_view.count != ce.ndelta + 1)
                return EFS_ERR_PROTO;
            p = &ce.read_view.parts[i + 1];
            if (p->off != d.off || p->len > d.len)
                return EFS_ERR_PROTO;
            d.len = p->len;
            if (!d.len)
                continue;
        }
        rc = overlay_one_delta(ino, ci, buf, chunk_len, &d);
    }
    return rc;
}


int efs_rdcache_get(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len)
{
    uint64_t tg;

    /* Dirty write-combined chunks are newer than anything on the servers. */
    if (efs_dcache_get(ino, ci, dst, len) == 0)
        return 0;
    if (!dst || !len)
        return -1;
    tg = rdcache_map_gen(ino, ci);
    if (!tg)
        return -1;
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    pthread_mutex_lock(mu);
    struct rdcache_ent *e = rdcache_find(s, ino, ci);
    if (e && e->gen == tg && e->len >= len) {
        memcpy(dst, e->data, len);
        e->was_read = 1;
        e->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED); /* one clock, many stripe locks */
        pthread_mutex_unlock(mu);
        return 0;
    }
    pthread_mutex_unlock(mu);
    return -1;
}

/* A reply bypasses the worker that paints peer spans. Inspect the
 * span count, the late-row flag and the complete read key together.
 * K212: with spans, only the exact published image already includes
 * them all. A writer's own image still goes through the worker. */
static uint64_t rdcache_reply_key(efs_ino_t ino, uint32_t ci, int *spans)
{
    struct efs_chunk_entry ce;
    pthread_mutex_lock(&g_client.idx_mu);
    int rc = efs_export_get_chunk(&g_client.export, ino, ci, &ce);
    pthread_mutex_unlock(&g_client.idx_mu);
    if (rc != EFS_OK || ce.pull_first)
        return 0;
    *spans = ce.ndelta != 0;
    return efs_chunk_read_key(&ce);
}

int efs_rdcache_copy(efs_ino_t ino, uint32_t ci, uint32_t off,
                     uint8_t *dst, uint32_t len)
{
    int spans;

    if (!dst || !len)
        return -1;
    uint64_t tg = rdcache_reply_key(ino, ci, &spans);
    if (!tg)
        return -1;
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    pthread_mutex_lock(mu);
    struct rdcache_ent *e = rdcache_find(s, ino, ci);
    if (e && !e->pending && e->gen == tg && (!spans || e->published) &&
        (uint64_t)off + len <= e->len) {
        memcpy(dst, e->data + off, len);
        e->was_read = 1;
        e->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED); /* one clock, many stripe locks */
        pthread_mutex_unlock(mu);
        return 0;
    }
    pthread_mutex_unlock(mu);
    return -1;
}

/* owned: src is a pool buffer the caller gives up; it becomes the way's
 * body (no memcpy) and the way's old body goes back to the pool. Returns
 * 1 when ownership was taken, 0 when the caller still owns src (a copy
 * was made, or nothing was stored). */
static int rdcache_put_inner(efs_ino_t ino, uint32_t ci, const uint8_t *src,
                             uint32_t len, int owned, uint64_t observed, int published)
{
    uint64_t tg;

    if (!src || !len)
        return 0;
    tg = rdcache_map_gen(ino, ci);
    if (observed)
        tg = observed; /* never label captured bytes with a later map */
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    uint8_t *spare = NULL; /* body taken by rdcache_steal_body */
    int stole = 0;
retry:
    pthread_mutex_lock(mu);
    /* The way rdcache_acquire marked pending for this key first: it may
     * have no data yet (a fresh way), and rdcache_find skips those. A put
     * that lands in another way leaves that mark behind and the next
     * reader of the chunk waits on it forever (Oct 1 07:25Z, posix
     * basic_pread_pwrite D-state on a fresh mount). */
    struct rdcache_ent *e = NULL;
    for (int w = 0; w < RDCACHE_WAYS; w++) {
        struct rdcache_ent *c = &g_rdcache.e[s][w];
        if (c->ino == ino && c->ci == ci && (c->pending || c->data)) {
            e = c;
            if (c->pending)
                break;
        }
    }
    if (e && e->pins > 0 && e->data && !e->pending) {
        /* A reader is replying out of these bytes: leave them. The
         * entry is current for its gen; a newer gen of the same chunk
         * is fetched again by the next reader (the gen check fails). */
        pthread_mutex_unlock(mu);
        if (spare)
            efs_buf_free(spare, len);
        return 0;
    }
    if (!e) {
        /* Victim: a free way, else the LRU way; never a way pending for
         * another key (its waiters would be stranded) or pinned. */
        for (int w = 0; w < RDCACHE_WAYS; w++) {
            struct rdcache_ent *c = &g_rdcache.e[s][w];
            if (c->pending || c->pins > 0)
                continue;
            if (!c->data) {
                e = c;
                break;
            }
            if (!e || c->tick < e->tick)
                e = c;
        }
        /* K665: prefer a body already read to read-ahead still waiting for its reader, as rdcache_steal_body() does.
         * An unread body is protected for 1,024 updates of the cache clock; if every body waits, the oldest is taken. */
        if (e && e->data && !e->was_read &&
            (uint32_t)(__atomic_load_n(&g_rdcache.tick, __ATOMIC_RELAXED) - e->tick) < 1024u) {
            struct rdcache_ent *used_way = NULL;
            for (int w = 0; w < RDCACHE_WAYS; w++) {
                struct rdcache_ent *c = &g_rdcache.e[s][w];
                if (c->pending || c->pins > 0 || !c->data || !c->was_read)
                    continue;
                if (!used_way || c->tick < used_way->tick)
                    used_way = c;
            }
            if (used_way)
                e = used_way;
        }
        if (!e) {
            pthread_mutex_unlock(mu);
            if (spare)
                efs_buf_free(spare, len);
            return 0;
        }
    }
    int took = 0;
    if (owned) {
        /* Prefetch hand-off (Oct 1 read review): the worker's buffer
         * becomes the way; the 128 KiB memcpy per prefetched chunk is
         * gone. The old body goes back to the pool. */
        if (e->data)
            efs_buf_free(e->data, e->len);
        e->data = (uint8_t *)(uintptr_t)src;
        took = 1;
    } else {
        if (e->data && e->len < len) {
            /* Oversized-chunk export: the pooled buffer can't grow. */
            efs_buf_free(e->data, e->len);
            e->data = NULL;
        }
        if (!e->data) {
            /* Pool buffers are EFS_CHUNK_SIZE-capacity; allocate once per way. */
            e->data = efs_buf_alloc_prefetch(len);
            if (!e->data && spare) {
                e->data = spare;
                spare = NULL;
            }
            if (!e->data && !stole) {
                /* Speculative budget exhausted, often by this cache's own
                 * bodies: reuse an LRU body and choose the victim again
                 * (state may change while unlocked). A pending mark here
                 * is still ours; its waiters keep waiting. */
                pthread_mutex_unlock(mu);
                spare = rdcache_steal_body(len);
                stole = 1;
                goto retry;
            }
            if (!e->data) {
                /* Release the mark or its waiters never wake. */
                if (e->pending) {
                    e->pending = 0;
                    e->ino = 0;
                    pthread_cond_broadcast(
                        &g_rdcache.cv[s & (RDCACHE_STRIPES - 1)]);
                }
                pthread_mutex_unlock(mu);
                return 0;
            }
        }
        memcpy(e->data, src, len);
    }
    e->len = len;
    e->ino = ino;
    e->ci = ci;
    e->gen = tg;
    e->published = published;
    e->pending = 0;
    /* A demand fetch's reader has it already (from its own buffer); read-ahead and a writer's image wait.
     * Left unread, a cache of cold random reads made every steal search all RDCACHE_STEAL_WINDOWS. */
    e->was_read = !owned;
    e->stored_at = __atomic_load_n(&g_rdcache_steal_cursor, __ATOMIC_RELAXED);
    efs_buf_pressure_progress();
    e->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED); /* one clock, many stripe locks */
    pthread_cond_broadcast(&g_rdcache.cv[s & (RDCACHE_STRIPES - 1)]);
    pthread_mutex_unlock(mu);
    if (spare)
        efs_buf_free(spare, len);
    return took;
}

/* Store a pool buffer by ownership transfer. 1 = the cache owns buf now;
 * 0 = the caller still does. */
int efs_rdcache_put_owned(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                          uint32_t len)
{
    /* K185: buf is the writer's own image. A row installed by the server
     * since then (it carries a view) may name another version: do not give
     * these bytes its key. */
    struct efs_chunk_entry ce;
    uint64_t key = 0;
    pthread_mutex_lock(&g_client.idx_mu);
    if (efs_export_get_chunk(&g_client.export, ino, ci, &ce) == 0 && !ce.read_view.count)
        key = efs_chunk_read_key(&ce);
    pthread_mutex_unlock(&g_client.idx_mu);
    return key ? rdcache_put_inner(ino, ci, buf, len, 1, key, 0) : 0;
}

/* Pin the current image of (ino, ci) for a zero-copy reply. Returns the
 * entry handle (opaque) and its bytes, or NULL when there is no current,
 * complete, non-pending image. The entry is neither replaced nor
 * overwritten until efs_rdcache_unpin. */
void *efs_rdcache_pin(efs_ino_t ino, uint32_t ci, uint32_t len, int single,
                      const uint8_t **data)
{
    int spans;
    uint64_t tg = rdcache_reply_key(ino, ci, &spans);
    /* K262: collect multi-chunk reads with spans inside efs_rw_read.
     * Check the span count from the very mapping used for this pin. */
    if (!tg || !len || (spans && !single))
        return NULL;
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    pthread_mutex_lock(mu);
    struct rdcache_ent *e = rdcache_find(s, ino, ci);
    if (e && !e->pending && e->data && e->gen == tg && (!spans || e->published) && e->len >= len) {
        e->pins++;
        e->was_read = 1;
        e->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED); /* one clock, many stripe locks */
        *data = e->data;
        pthread_mutex_unlock(mu);
        return e;
    }
    pthread_mutex_unlock(mu);
    return NULL;
}

void efs_rdcache_unpin(void *handle)
{
    struct rdcache_ent *e = handle;
    if (!e)
        return;
    uint32_t s = (uint32_t)((e - &g_rdcache.e[0][0]) / RDCACHE_WAYS);
    pthread_mutex_t *mu = rdcache_mu(s);
    pthread_mutex_lock(mu);
    if (e->pins > 0 && --e->pins == 0)
        efs_buf_pressure_progress();
    pthread_mutex_unlock(mu);
}

void efs_rdcache_invalidate(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    pthread_mutex_lock(mu);
    struct rdcache_ent *e = rdcache_find(s, ino, ci);
    if (e) {
        e->ino = 0;
        if (e->pending) efs_buf_pressure_progress();
        e->pending = 0;
        pthread_cond_broadcast(&g_rdcache.cv[s & (RDCACHE_STRIPES - 1)]);
    }
    pthread_mutex_unlock(mu);
}

struct chunk_get_job {
    efs_ino_t ino;
    uint32_t ci;
    int have_ce;
    int cacheable;
    int owned; /* prefetch: get_pool_thread frees chunk + this struct */
    struct read_miss miss; /* K559 */
    int ext;   /* chunk points into the caller's read buffer: no pool
                * buffer, no copy-out, never freed here */
    uint8_t *aside; /* K485: own unpublished bytes, taken before the batch's pull */
    const struct efs_chunk_entry *mine; /* K485: the batch's reply for a chunk that got no row */
    uint32_t map_end; /* K263 (d): pull the mappings of [ci, map_end) and fetch nothing */
    int rc;
    const struct efs_chunk_entry *map; /* shared read: exactly this mapping, no local staging */
    struct efs_inode *attr; /* shared read: its closing GETATTR, beside the fetches */
    uint8_t *chunk; /* data_chunk_size() bytes, owned by caller unless owned */
    uint64_t *prefetch_mark; /* advisory, only the job that claimed it clears it */
    struct get_batch *bp;
    uint64_t deadline;
};

/* K401: one mapping job outstanding per chunk group, for the strided read-ahead and the ask one group ahead. A slot
 * holds the group asked for until its job ends or is dropped; two groups in one slot can cost a job per ask, when
 * their readers alternate. The multiplicative hash keeps eight readers a power of two of groups apart in different
 * slots; other distances, 4181 groups for one, can put all of them in one, which costs a job per ask, as with a guard
 * per file alone. The key keeps the inode's low 32 bits: of two files that differ only above them, the second waits out
 * the first's job for that group. */
static uint64_t g_map_asked[1024]; /* 8 KiB */
static uint64_t *map_asked_slot(efs_ino_t ino, uint32_t ci, uint64_t *key)
{
    uint64_t group = ci / EFS_CHUNK_GROUP_SIZE;
    *key = ((uint64_t)ino << 32 | group) + 1;
    return &g_map_asked[(*key * 0x9E3779B97F4A7C15ull) >> 54]; /* the top 10 bits */
}
static void map_asked_done(efs_ino_t ino, uint32_t ci)
{
    uint64_t key, *slot = map_asked_slot(ino, ci, &key);
    __atomic_compare_exchange_n(slot, &key, 0, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED);
}

/* A pool batch owns its jobs until every accepted worker completes. Only
 * queue admission is cancellable; never return while stack jobs are live. */
static uint64_t get_budget_deadline(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t limit = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000 + 30000;
    uint64_t parent = efs_client_rpc_deadline_ms();
    return parent && parent < limit ? parent : limit;
}

static int get_wait_budget(pthread_cond_t *cv, pthread_mutex_t *mu)
{
    if (!efs_client_rpc_deadline_ms())
        return pthread_cond_wait(cv, mu) == 0 ? EFS_OK : EFS_ERR_IO;
    int remaining = efs_net_remaining_ms(50);
    if (!remaining)
        return EFS_ERR_BUSY;
    struct timespec until;
    clock_gettime(CLOCK_REALTIME, &until);
    until.tv_nsec += (long)remaining * 1000000;
    until.tv_sec += until.tv_nsec / 1000000000;
    until.tv_nsec %= 1000000000;
    int rc = pthread_cond_timedwait(cv, mu, &until);
    if (rc && rc != ETIMEDOUT)
        return EFS_ERR_IO;
    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_OK;
}

static int rdcache_acquire(efs_ino_t ino, uint32_t ci, uint8_t *dst,
                           uint32_t len, uint64_t *published);
static void rdcache_cancel(efs_ino_t ino, uint32_t ci);

/* The published image of exactly this mapping. The key covers every object and
 * checksum, so bytes fetched before the mapping was read are still these bytes.
 * An image with a writer's own bytes (published 0) is never served. */
static int rdcache_exact(efs_ino_t ino, uint32_t ci, uint64_t key, uint8_t *dst, uint32_t len)
{
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    int rc = EFS_OK, found = 0, pending;
    pthread_mutex_lock(mu);
    do {
        pending = 0;
        for (int w = 0; w < RDCACHE_WAYS && !found; w++) {
            struct rdcache_ent *c = &g_rdcache.e[s][w];
            if (c->ino != ino || c->ci != ci)
                continue;
            pending |= c->pending && (!c->pending_key || c->pending_key == key); /* not another version's */
            if (!c->pending && c->data && c->published && c->gen == key && c->len >= len) {
                memcpy(dst, c->data, len);
                c->was_read = 1;
                c->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED);
                found = 1;
            }
        }
        if (!found && pending) /* a prefetch is fetching this chunk */
            rc = get_wait_budget(&g_rdcache.cv[s & (RDCACHE_STRIPES - 1)], mu);
    } while (!found && pending && rc == EFS_OK);
    pthread_mutex_unlock(mu);
    return rc != EFS_OK ? rc : found;
}

/* A read-ahead's mark: 1 = this caller fetches; 0 = the image is here or
 * someone is fetching it. A reader of the key waits on the mark. */
static int rdcache_claim(efs_ino_t ino, uint32_t ci, uint64_t key)
{
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    struct rdcache_ent *victim = NULL;
    pthread_mutex_lock(mu);
    for (int w = 0; w < RDCACHE_WAYS; w++) {
        struct rdcache_ent *c = &g_rdcache.e[s][w];
        if (c->ino == ino && c->ci == ci && (c->pending || (c->data && c->published && c->gen == key))) {
            pthread_mutex_unlock(mu);
            return 0;
        }
        if (c->pending || c->pins > 0)
            continue;
        if (!victim || (victim->data && (!c->data || c->tick < victim->tick)))
            victim = c;
    }
    /* K665: prefer a body already read to read-ahead still waiting for its reader, as rdcache_steal_body() does.
     * An unread body is protected for 1,024 updates of the cache clock; if every body waits, the oldest is taken. */
    if (victim && victim->data && !victim->was_read &&
        (uint32_t)(__atomic_load_n(&g_rdcache.tick, __ATOMIC_RELAXED) - victim->tick) < 1024u) {
        struct rdcache_ent *used_way = NULL;
        for (int w = 0; w < RDCACHE_WAYS; w++) {
            struct rdcache_ent *c = &g_rdcache.e[s][w];
            if (c->pending || c->pins > 0 || !c->data || !c->was_read)
                continue;
            if (!used_way || c->tick < used_way->tick)
                used_way = c;
        }
        if (used_way)
            victim = used_way;
    }
    if (victim) {
        victim->ino = ino;
        victim->ci = ci;
        victim->pending = 1;
        victim->pending_key = key;
        victim->gen = 0;
    }
    pthread_mutex_unlock(mu);
    return victim != NULL;
}

static int get_exact(struct chunk_get_job *job, uint32_t chunk_size)
{
    uint64_t key = efs_chunk_read_key(job->map);
    if (job->owned) { /* read-ahead: the buffer becomes the cache way */
        if (!key || !rdcache_claim(job->ino, job->ci, key))
            return EFS_OK;
        int rc = fetch_mapping(job->ino, job->ci, job->chunk, chunk_size, job->map, 1);
        if (rc == EFS_OK && rdcache_put_inner(job->ino, job->ci, job->chunk, chunk_size, 1, key, 1))
            job->chunk = NULL;
        rdcache_cancel(job->ino, job->ci);
        return rc;
    }
    int rc = key ? rdcache_exact(job->ino, job->ci, key, job->chunk, chunk_size) : 0;
    if (rc)
        return rc < 0 ? rc : EFS_OK;
    rc = fetch_mapping(job->ino, job->ci, job->chunk, chunk_size, job->map, 1);
    if (rc == EFS_OK && key)
        (void)rdcache_put_inner(job->ino, job->ci, job->chunk, chunk_size, 0, key, 1);
    return rc;
}

static int export_row_absent(efs_ino_t ino, uint32_t ci)
{
    pthread_mutex_lock(&g_client.idx_mu);
    int rc = efs_export_get_chunk(&g_client.export, ino, ci, NULL) != EFS_OK;
    pthread_mutex_unlock(&g_client.idx_mu);
    return rc;
}

/* K485: the set-aside bytes first, then what the entry holds now: newer bytes win. */
static int chunk_overlay(struct chunk_get_job *job, const uint8_t *aside, uint32_t chunk_size)
{
    efs_dcache_aside_paint(aside, job->chunk, chunk_size);
    return efs_dcache_overlay(job->ino, job->ci, job->chunk, chunk_size);
}

static void chunk_get_local(struct chunk_get_job *job, const uint8_t *aside, uint32_t chunk_size)
{
    int acq;
    if (job->mine && export_row_absent(job->ino, job->ci)) {
        job->rc = fetch_mapping(job->ino, job->ci, job->chunk, chunk_size, job->mine, 1);
        if (job->rc == EFS_OK)
            chunk_overlay(job, aside, chunk_size);
        return;
    }
    /* K485: after the set-aside bytes: the pull takes its number here. */
    struct efs_chunk_entry mine;
    int row = efs_client_row_refresh(job->ino, job->ci, &mine);
    if (row) {
        job->rc = row < 0 ? row : EFS_OK;
        if (row == 2)
            memset(job->chunk, 0, chunk_size);
        else if (row == 1)
            job->rc = fetch_mapping(job->ino, job->ci, job->chunk, chunk_size, &mine, 1);
        if (job->rc == EFS_OK)
            chunk_overlay(job, aside, chunk_size);
        return;
    }
    struct efs_chunk_entry cached_view = {0};
    pthread_mutex_lock(&g_client.idx_mu);
    int have_cached_view = efs_export_get_chunk(&g_client.export, job->ino,
                                               job->ci, &cached_view) == EFS_OK;
    pthread_mutex_unlock(&g_client.idx_mu);
    uint64_t cached_key = have_cached_view ? efs_chunk_read_key(&cached_view) : 0;
    uint64_t published = 0;
    acq = rdcache_acquire(job->ino, job->ci, job->chunk, chunk_size, &published);
    if (acq < 0) {
        job->rc = acq;
        return;
    }
    if (acq == 0) {
        /* An image a writer stored, or one with this mount's own bytes in
         * it, may lack spans of this map: paint them or the read hides a
         * peer (peer_overlap_pwrite_chunk_straddle). K212: a published
         * image of this key holds them all; fetching them again cost a
         * 4 KiB read() 9 requests. */
        if (!cached_key || cached_key != rdcache_map_gen(job->ino, job->ci))
            job->rc = EFS_ERR_STALE;
        else if (published == cached_key)
            job->rc = EFS_OK;
        else
            job->rc = overlay_chunk_deltas_ce(job->ino, job->ci, job->chunk,
                                              chunk_size, &cached_view);
        if (job->rc == EFS_OK) {
            /* Own unpublished bytes last, as after a fetch: a peer's span painted over them hid them. */
            chunk_overlay(job, aside, chunk_size);
            return;
        }
        /* A span this map names is gone (folded and reaped): the cached
         * base is stale too. Drop it and fetch against a fresh row. */
        efs_rdcache_invalidate(job->ino, job->ci);
        job->have_ce = 1;
    }
    /* K473: before the row is looked at, as a PUT sets the row and then closes its window. */
    const int putting = !job->have_ce && !job->owned && put_win_open_in(job->ino, job->ci, job->ci);
    if (!job->have_ce) {
        /* have_ce was snapshotted by the reader thread before this worker
         * ran. A concurrent flush commits the chunk (dcache_put_now sets the
         * local chunk mapping) and the reclaimer can then drop the dcache
         * entry, so the overlay below would find nothing and zero-fill a
         * chunk that really has data (basic_chunk_boundary read XY\0). Re-
         * check the local mapping now; if it landed, fall through to fetch. */
        pthread_mutex_lock(&g_client.idx_mu);
        if (efs_export_get_chunk(&g_client.export, job->ino, job->ci,
                                 NULL) == EFS_OK)
            job->have_ce = 1;
        pthread_mutex_unlock(&g_client.idx_mu);
    }
    if (!job->have_ce && putting) { /* no row yet: not a hole, the reader tries again */
        job->rc = EFS_ERR_NOT_FOUND;
        if (acq == 1)
            rdcache_cancel(job->ino, job->ci);
        return;
    }
    if (!job->have_ce) {
        /* A hole inside the file: no row after the batch's layout pull.
         * Legit for sparse files; on an IOR file it is a lost row.
         * Count it, one line per second (Sep 30 IO-500 easy-read 1869
         * wrong 1 MiB reads with no client error line at all). */
        static uint64_t holes, last_us; /* shared by the pool's workers: atomics only */
        struct timespec ts;
        uint64_t now, seen = __atomic_load_n(&last_us, __ATOMIC_RELAXED);

        clock_gettime(CLOCK_MONOTONIC, &ts);
        now = (uint64_t)ts.tv_sec * 1000000ull + (uint64_t)ts.tv_nsec / 1000;
        uint64_t total = __atomic_add_fetch(&holes, 1, __ATOMIC_RELAXED);
        if (now > seen + 1000000ull &&
            __atomic_compare_exchange_n(&last_us, &seen, now, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
            fprintf(stderr, "efs: read hole ino=%llu ci=%u holes=%llu\n",
                    (unsigned long long)job->ino, job->ci,
                    (unsigned long long)total);
        }
        memset(job->chunk, 0, chunk_size);
        chunk_overlay(job, aside, chunk_size);
        job->rc = EFS_OK;
        if (acq == 1)
            rdcache_cancel(job->ino, job->ci);
        return;
    }
    /* fetch covers a generation-0 base (first spans hang off an empty
     * row) and paints every span. decode_placed_chunk would fail that
     * row: its nodes are zero. */
    struct efs_chunk_entry observed;
    int have_observed = 0;
    t_reader_fetch = !job->owned; /* a read-ahead answers nobody */
    job->rc = efs_client_fetch_published_chunk_obs(
        job->ino, job->ci, job->chunk, chunk_size, &observed, &have_observed);
    t_reader_fetch = 0;
    uint64_t observed_key = have_observed ? efs_chunk_read_key(&observed) : 0;
    if (job->rc == EFS_OK) {
        uint64_t discards = efs_dcache_discards(); /* K217: read before the overlay */
        int whole = !chunk_overlay(job, aside, chunk_size) && !aside && observed_key;
        if (job->cacheable && have_observed && job->owned) {
            /* Prefetch: the buffer becomes the cache way, no copy. */
            if (rdcache_put_inner(job->ino, job->ci, job->chunk,
                                      chunk_size, 1, observed_key, whole))
                job->chunk = NULL;
        } else if (job->cacheable && have_observed) {
            (void)rdcache_put_inner(job->ino, job->ci, job->chunk, chunk_size,
                                    0, observed_key, whole);
        } else if (acq == 1) {
            rdcache_cancel(job->ino, job->ci);
        }
        /* K217: bytes were discarded since: the image just stored may hold them. */
        if (efs_dcache_discards() != discards)
            efs_rdcache_invalidate(job->ino, job->ci);
    } else if (acq == 1) {
        rdcache_cancel(job->ino, job->ci);
    }
    if (acq == 1)
        rdcache_cancel(job->ino, job->ci);
}

static void *chunk_get_worker(void *arg)
{
    struct chunk_get_job *job = arg;
    uint32_t chunk_size = data_chunk_size();
    if (job->attr) {
        job->rc = efs_client_rpc_getattr(g_client.export_id, job->ino, job->attr);
        return NULL;
    }
    if (job->map) {
        job->rc = get_exact(job, chunk_size);
        return NULL;
    }
    /* Same-mount read of a chunk this client still holds. efs_dcache_copy
     * serves a current image and refuses one the map does not name. */
    if (efs_dcache_copy(job->ino, job->ci, 0, job->chunk, chunk_size) == 0) {
        job->rc = EFS_OK;
        return NULL;
    }
    uint8_t *own = NULL;
    job->rc = job->aside ? EFS_OK : efs_dcache_own_aside(job->ino, job->ci, chunk_size, &own);
    if (job->rc == EFS_OK)
        chunk_get_local(job, job->aside ? job->aside : own, chunk_size);
    free(own);
    return NULL;
}

static void *get_job_run(void *arg)
{
    struct chunk_get_job *job = arg;
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = job->deadline ? job->deadline : get_budget_deadline();
    if (previous && previous < deadline)
        deadline = previous;
    efs_client_rpc_set_deadline_ms(deadline);
    int was_pool = t_pool_job;
    t_pool_job = 1;
    memset(&t_miss, 0, sizeof(t_miss));
    if (efs_client_rpc_past_deadline())
        job->rc = EFS_ERR_BUSY;
    else if (job->map_end)
        job->rc = efs_client_pull_chunks_range(job->ino, job->ci, job->map_end);
    else
        chunk_get_worker(job);
    t_pool_job = was_pool;
    job->miss = t_miss;
    if (job->map_end) /* however it ended: a mark left set is a group never asked for again */
        map_asked_done(job->ino, job->ci);
    if (job->prefetch_mark)
        __atomic_store_n(job->prefetch_mark, 0, __ATOMIC_RELAXED);
    efs_client_rpc_set_deadline_ms(previous);
    return NULL;
}

#define GET_POOL_QDEPTH 32
/* One synchronous chunk fetch per worker, so this is the client's
 * in-flight read cap: 32 × 128 KiB at ~0.9 ms per chunk was the 4.6 GB/s
 * four-reader ceiling on fcstor007 (Oct 1). 64 workers, 8 MiB in flight. */
#define GET_POOL_N 64
static struct {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    struct chunk_get_job *q[GET_POOL_QDEPTH];
    int head, tail, count;
} g_get_sh[GET_POOL_N];
static struct {
    pthread_t tids[GET_POOL_N];
    int nworkers;
    int ready;
    int shutdown;
    unsigned rr, map_rr;
} g_get_pool;
static pthread_mutex_t g_get_init = PTHREAD_MUTEX_INITIALIZER;

static void *get_pool_thread(void *arg)
{
    int si = (int)(intptr_t)arg;
    for (;;) {
        struct chunk_get_job *job;
        int was_full;

        pthread_mutex_lock(&g_get_sh[si].mu);
        while (g_get_sh[si].count == 0 && !__atomic_load_n(&g_get_pool.shutdown, __ATOMIC_ACQUIRE))
            pthread_cond_wait(&g_get_sh[si].cv, &g_get_sh[si].mu);
        if (__atomic_load_n(&g_get_pool.shutdown, __ATOMIC_ACQUIRE) && g_get_sh[si].count == 0) {
            pthread_mutex_unlock(&g_get_sh[si].mu);
            return NULL;
        }
        was_full = (g_get_sh[si].count == GET_POOL_QDEPTH);
        job = g_get_sh[si].q[g_get_sh[si].head];
        g_get_sh[si].head = (g_get_sh[si].head + 1) % GET_POOL_QDEPTH;
        g_get_sh[si].count--;
        if (was_full)
            pthread_cond_signal(&g_get_sh[si].cv);
        pthread_mutex_unlock(&g_get_sh[si].mu);

        get_job_run(job);

        if (job->owned) {
            uint32_t cs = data_chunk_size();
            if (job->chunk)
                efs_buf_free(job->chunk, cs);
            free(job);
            continue;
        }

        struct get_batch *bp = job->bp;
        job->bp = NULL;
        if (bp) {
            pthread_mutex_lock(&bp->mu);
            if (--bp->remaining == 0)
                pthread_cond_signal(&bp->cv);
            pthread_mutex_unlock(&bp->mu);
        }
    }
}

/* K401: a mapping job waits for the leader, and a fetch queued behind it waits with it. Mapping jobs go only to the
 * last GET_MAP_WORKERS workers and fetches never there (with two workers or three: the last one). The k-th job's
 * worker. */
#define GET_MAP_WORKERS 2u
static int get_pool_shard(int map, unsigned k)
{
    unsigned n = (unsigned)g_get_pool.nworkers;
    unsigned r = n > 2 * GET_MAP_WORKERS ? GET_MAP_WORKERS : n > 1;

    return (int)(map && r ? n - r + k % r : k % (n - r));
}

static int get_pool_ensure(void)
{
    if (__atomic_load_n(&g_get_pool.ready, __ATOMIC_ACQUIRE))
        return 0;
    pthread_mutex_lock(&g_get_init);
    if (__atomic_load_n(&g_get_pool.ready, __ATOMIC_ACQUIRE)) {
        pthread_mutex_unlock(&g_get_init);
        return 0;
    }
    unsigned initialized = 0, started = 0;
    __atomic_store_n(&g_get_pool.shutdown, 0, __ATOMIC_RELEASE);
    for (unsigned i = 0; i < GET_POOL_N; i++) {
        if (pthread_mutex_init(&g_get_sh[i].mu, NULL) != 0)
            goto failed;
        if (pthread_cond_init(&g_get_sh[i].cv, NULL) != 0) {
            pthread_mutex_destroy(&g_get_sh[i].mu);
            goto failed;
        }
        initialized++;
    }
    for (unsigned i = 0; i < GET_POOL_N; i++) {
        if (pthread_create(&g_get_pool.tids[i], NULL, get_pool_thread,
                           (void *)(intptr_t)i) != 0)
            goto failed;
        started++;
    }
    g_get_pool.nworkers = GET_POOL_N;
    __atomic_store_n(&g_get_pool.ready, 1, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&g_get_init);
    return 0;
failed:
    __atomic_store_n(&g_get_pool.shutdown, 1, __ATOMIC_RELEASE);
    for (unsigned i = 0; i < initialized; i++) {
        pthread_mutex_lock(&g_get_sh[i].mu);
        pthread_cond_broadcast(&g_get_sh[i].cv);
        pthread_mutex_unlock(&g_get_sh[i].mu);
    }
    for (unsigned i = 0; i < started; i++)
        pthread_join(g_get_pool.tids[i], NULL);
    for (unsigned i = 0; i < initialized; i++) {
        pthread_cond_destroy(&g_get_sh[i].cv);
        pthread_mutex_destroy(&g_get_sh[i].mu);
    }
    memset(g_get_sh, 0, sizeof(g_get_sh));
    g_get_pool.nworkers = 0;
    __atomic_store_n(&g_get_pool.shutdown, 0, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&g_get_init);
    return -1;
}

/* Stop the read pool and join its workers. Thread exit runs the TLS
 * destructor that frees each worker's decode scratch, so skipping the
 * join leaks ~192 KiB per worker. Call only when no reads are in flight. */
void efs_client_read_pools_stop(void)
{
    pthread_mutex_lock(&g_get_init);
    if (!__atomic_load_n(&g_get_pool.ready, __ATOMIC_ACQUIRE)) {
        pthread_mutex_unlock(&g_get_init);
        return;
    }
    __atomic_store_n(&g_get_pool.ready, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g_get_pool.shutdown, 1, __ATOMIC_RELEASE);
    for (int i = 0; i < g_get_pool.nworkers; i++) {
        pthread_mutex_lock(&g_get_sh[i].mu);
        pthread_cond_broadcast(&g_get_sh[i].cv);
        pthread_mutex_unlock(&g_get_sh[i].mu);
    }
    for (int i = 0; i < g_get_pool.nworkers; i++)
        pthread_join(g_get_pool.tids[i], NULL);
    for (int i = 0; i < g_get_pool.nworkers; i++) {
        pthread_cond_destroy(&g_get_sh[i].cv);
        pthread_mutex_destroy(&g_get_sh[i].mu);
    }
    memset(g_get_sh, 0, sizeof(g_get_sh));
    g_get_pool.nworkers = 0;
    __atomic_store_n(&g_get_pool.shutdown, 0, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&g_get_init);
}

static int get_pool_run_budgeted(struct chunk_get_job *jobs, uint32_t batch)
{
    struct get_batch bp;
    if (batch == 1 || get_pool_ensure() != 0) {
        for (uint32_t i = 0; i < batch; i++)
            get_job_run(&jobs[i]);
        return 0;
    }
    if (pthread_mutex_init(&bp.mu, NULL) != 0) {
        for (uint32_t i = 0; i < batch; i++) jobs[i].rc = EFS_ERR_IO;
        return 0;
    }
    if (pthread_cond_init(&bp.cv, NULL) != 0) {
        pthread_mutex_destroy(&bp.mu);
        for (uint32_t i = 0; i < batch; i++) jobs[i].rc = EFS_ERR_IO;
        return 0;
    }
    bp.remaining = (int)batch;
    /* K604: a batch takes `batch` consecutive workers, so the next batch starts after them. */
    unsigned base = (unsigned)__sync_fetch_and_add(&g_get_pool.rr, (int)batch);
    for (uint32_t i = 0; i < batch; i++) {
        unsigned si = (unsigned)get_pool_shard(0, base + i);
        int rc = EFS_OK;
        pthread_mutex_lock(&g_get_sh[si].mu);
        while (g_get_sh[si].count == GET_POOL_QDEPTH &&
               !__atomic_load_n(&g_get_pool.shutdown, __ATOMIC_ACQUIRE)) {
            rc = get_wait_budget(&g_get_sh[si].cv, &g_get_sh[si].mu);
            if (rc != EFS_OK) break;
        }
        if (rc == EFS_OK && __atomic_load_n(&g_get_pool.shutdown, __ATOMIC_ACQUIRE))
            rc = EFS_ERR_IO;
        if (rc == EFS_OK && efs_client_rpc_past_deadline())
            rc = EFS_ERR_BUSY;
        if (rc != EFS_OK) {
            pthread_mutex_unlock(&g_get_sh[si].mu);
            jobs[i].rc = rc;
            pthread_mutex_lock(&bp.mu);
            --bp.remaining;
            pthread_mutex_unlock(&bp.mu);
            continue;
        }
        jobs[i].bp = &bp;
        g_get_sh[si].q[g_get_sh[si].tail] = &jobs[i];
        g_get_sh[si].tail = (g_get_sh[si].tail + 1) % GET_POOL_QDEPTH;
        g_get_sh[si].count++;
        /* Wake each accepted job before a later full queue can wait on it. */
        pthread_cond_signal(&g_get_sh[si].cv);
        pthread_mutex_unlock(&g_get_sh[si].mu);
    }
    pthread_mutex_lock(&bp.mu);
    while (bp.remaining > 0)
        pthread_cond_wait(&bp.cv, &bp.mu);
    pthread_mutex_unlock(&bp.mu);
    pthread_mutex_destroy(&bp.mu);
    pthread_cond_destroy(&bp.cv);
    return 0;
}

static int get_pool_run(struct chunk_get_job *jobs, uint32_t batch)
{
    if (!batch) return 0;
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = get_budget_deadline();
    efs_client_rpc_set_deadline_ms(deadline);
    for (uint32_t i = 0; i < batch; i++) {
        jobs[i].deadline = deadline;
        jobs[i].bp = NULL;
    }
    int rc = get_pool_run_budgeted(jobs, batch);
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

/* Non-blocking submit for prefetch. Skip when that worker's queue is
 * already half full so ahead-GET cannot stall a FUSE worker. */
static int get_pool_try_submit(struct chunk_get_job *job)
{
    int si;
    if (get_pool_ensure() != 0)
        return -1;
    /* Mapping jobs have their own workers. Interleaving one data
     * submission per map must still rotate both sets independently. */
    unsigned *cursor = job->map_end ? &g_get_pool.map_rr : &g_get_pool.rr;
    si = get_pool_shard(job->map_end != 0, __atomic_fetch_add(cursor, 1, __ATOMIC_RELAXED));
    pthread_mutex_lock(&g_get_sh[si].mu);
    if (__atomic_load_n(&g_get_pool.shutdown, __ATOMIC_ACQUIRE) || g_get_sh[si].count >= GET_POOL_QDEPTH / 2) {
        pthread_mutex_unlock(&g_get_sh[si].mu);
        return -1;
    }
    job->deadline = get_budget_deadline();
    g_get_sh[si].q[g_get_sh[si].tail] = job;
    g_get_sh[si].tail = (g_get_sh[si].tail + 1) % GET_POOL_QDEPTH;
    g_get_sh[si].count++;
    pthread_cond_signal(&g_get_sh[si].cv);
    pthread_mutex_unlock(&g_get_sh[si].mu);
    return 0;
}

/* K263 (d): mappings of [ci0, ci1) asked ahead of the reader. A full queue drops the request: the read asks itself. */
static void read_ahead_group(efs_ino_t ino, uint32_t ci0, uint32_t ci1)
{
    struct chunk_get_job *job = calloc(1, sizeof(*job));
    if (!job) {
        map_asked_done(ino, ci0);
        return;
    }
    job->ino = ino;
    job->ci = ci0;
    job->map_end = ci1;
    job->owned = 1;
    if (get_pool_try_submit(job) != 0) {
        map_asked_done(ino, ci0);
        free(job);
    }
}

static int rdcache_hit(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    int hit = 0;
    int w;
    pthread_mutex_lock(mu);
    for (w = 0; w < RDCACHE_WAYS; w++) {
        struct rdcache_ent *e = &g_rdcache.e[s][w];
        if (e->ino == ino && e->ci == ci && (e->data || e->pending)) {
            hit = 1;
            break;
        }
    }
    pthread_mutex_unlock(mu);
    return hit;
}

/* Opportunity hint only: the authoritative refresh and generation-checked
 * pins still decide whether bytes can be served. Do not pay that refresh
 * twice when the ordinary read path must fetch an absent/pending image. */
static int rdcache_ready(efs_ino_t ino, uint32_t ci, uint32_t len)
{
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    pthread_mutex_lock(mu);
    struct rdcache_ent *e = rdcache_find(s, ino, ci);
    int ready = e && e->data && !e->pending && e->len >= len;
    pthread_mutex_unlock(mu);
    return ready;
}

/* 0 = dst filled from a finished entry. 1 = this caller owns the fetch
 * and must efs_rdcache_put_owned or efs_rdcache_cancel. A second caller for a
 * key that is already pending waits and then copies. */
static int rdcache_acquire(efs_ino_t ino, uint32_t ci, uint8_t *dst,
                           uint32_t len, uint64_t *published)
{
    uint64_t tg = rdcache_map_gen(ino, ci);
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    int stripe = (int)(s & (RDCACHE_STRIPES - 1));

    if (!dst || !len)
        return 1;
    for (;;) {
        struct rdcache_ent *e = NULL;
        struct rdcache_ent *pend = NULL;
        int w;

        pthread_mutex_lock(mu);
        for (w = 0; w < RDCACHE_WAYS; w++) {
            struct rdcache_ent *c = &g_rdcache.e[s][w];
            if (c->ino == ino && c->ci == ci) {
                if (c->pending)
                    pend = c;
                else if (c->data)
                    e = c;
            }
        }
        if (e && e->gen == tg && e->len >= len && tg) {
            memcpy(dst, e->data, len);
            e->was_read = 1;
            *published = e->published ? tg : 0;
            e->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED); /* one clock, many stripe locks */
            pthread_mutex_unlock(mu);
            return 0;
        }
        if (pend) {
            int rc = get_wait_budget(&g_rdcache.cv[stripe], mu);
            pthread_mutex_unlock(mu);
            if (rc != EFS_OK)
                return rc;
            continue;
        }
        /* Victim: a free way, else the LRU way that is not pending for
         * another key. Taking a pending way would strand that key's
         * waiters into a second fetch. No way at all: fetch unmarked;
         * efs_rdcache_put_owned picks its own slot. */
        e = NULL;
        for (w = 0; w < RDCACHE_WAYS; w++) {
            struct rdcache_ent *c = &g_rdcache.e[s][w];
            if (c->pending || c->pins > 0)
                continue;
            if (!c->data) {
                e = c;
                break;
            }
            if (!e || c->tick < e->tick)
                e = c;
        }
        /* K665: prefer a body already read to read-ahead still waiting for its reader, as rdcache_steal_body() does.
         * An unread body is protected for 1,024 updates of the cache clock; if every body waits, the oldest is taken. */
        if (e && e->data && !e->was_read &&
            (uint32_t)(__atomic_load_n(&g_rdcache.tick, __ATOMIC_RELAXED) - e->tick) < 1024u) {
            struct rdcache_ent *used_way = NULL;
            for (int w = 0; w < RDCACHE_WAYS; w++) {
                struct rdcache_ent *c = &g_rdcache.e[s][w];
                if (c->pending || c->pins > 0 || !c->data || !c->was_read)
                    continue;
                if (!used_way || c->tick < used_way->tick)
                    used_way = c;
            }
            if (used_way)
                e = used_way;
        }
        if (e) {
            e->ino = ino;
            e->ci = ci;
            e->pending = 1;
            e->pending_key = 0;
            e->gen = 0;
        }
        pthread_mutex_unlock(mu);
        return 1;
    }
}

static void rdcache_cancel(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = rdcache_slot(ino, ci);
    pthread_mutex_t *mu = rdcache_mu(s);
    int w;

    pthread_mutex_lock(mu);
    for (w = 0; w < RDCACHE_WAYS; w++) {
        struct rdcache_ent *e = &g_rdcache.e[s][w];
        if (e->ino == ino && e->ci == ci && e->pending) {
            e->pending = 0;
            efs_buf_pressure_progress();
            if (!e->data)
                e->ino = 0;
        }
    }
    pthread_cond_broadcast(&g_rdcache.cv[s & (RDCACHE_STRIPES - 1)]);
    pthread_mutex_unlock(mu);
}

/* Chunks ahead of the demand window: 16, built in (D42). libfuse 3.10.2
 * does not negotiate FUSE_MAX_PAGES, so DIO sequential reads arrive as
 * 128 KiB FUSE requests; this is what keeps queue depth off the kernel. */
#define EFS_READ_PREFETCH_DEPTH 16u
/* The request's stride in chunks, set by seq_note(); 0 when it reads in order or is not a stride. */
static __thread uint64_t t_seq_step, t_seq_next; /* a stride in bytes, and where its next read starts; 0: none */
static __thread uint32_t t_seq_len;             /* that read's size */
_Static_assert(EFS_READ_PREFETCH_DEPTH <= EFS_WRITE_PIPELINE, "prefetch within the pipeline");

/* The next chunks from from_ci, `step` apart. */
static void prefetch_ahead(efs_ino_t ino, uint64_t from, uint64_t file_size, uint64_t stride, uint32_t len)
{
    uint32_t cs = data_chunk_size();
    uint32_t depth = EFS_READ_PREFETCH_DEPTH;
    uint32_t max_ci, want[EFS_READ_PREFETCH_DEPTH], n = 0;
    uint32_t i;
    uint64_t asked = 0; /* a stride: mappings asked for up to here */

    if (!cs || !depth || file_size == 0)
        return;
    max_ci = (uint32_t)((file_size + cs - 1) / cs);
    /* from: the first chunk, or with a stride the offset of the next read: then the chunk or chunks each predicted
     * read covers, not the ones between. */
    if (!stride)
        for (n = 0; n < depth; n++)
            want[n] = (uint32_t)from + n;
    else
        for (; n < depth && from < file_size; from += stride)
            for (uint64_t c = from / cs; c <= (from + len - 1) / cs && n < depth; c++)
                if (!n || c > want[n - 1])
                    want[n++] = (uint32_t)c;
    for (i = 0; i < n; i++) {
        uint32_t ci = want[i];
        struct chunk_get_job *job;
        int have_ce;

        if (ci >= max_ci)
            break;
        if (rdcache_hit(ino, ci) || efs_dcache_has(ino, ci))
            continue;
        pthread_mutex_lock(&g_client.idx_mu);
        have_ce = (efs_export_get_chunk(&g_client.export, ino, ci,
                                        NULL) == EFS_OK);
        pthread_mutex_unlock(&g_client.idx_mu);
        if (!have_ce) {
            /* A stride's chunks lie past the read's own mapping pull. Ask for this one's group off the read path
             * (a full queue drops it): the read this rides on waits for nothing, a later read fetches the chunk. */
            if (stride && ci >= asked) {
                asked = ((uint64_t)ci / EFS_CHUNK_GROUP_SIZE + 1) * EFS_CHUNK_GROUP_SIZE;
                uint64_t key, *slot = map_asked_slot(ino, ci, &key);
                if (__atomic_exchange_n(slot, key, __ATOMIC_RELAXED) != key)
                    read_ahead_group(ino, ci, (uint32_t)(asked < max_ci ? asked : max_ci));
            }
            continue;
        }
        /* Overlapping windows can queue the same fetch before a worker
         * marks the cache pending. Only speculation consults this hint.
         * As for mapping jobs, an inode alias can cost a prefetch. */
        static uint64_t asked_data[4096];
        uint64_t key = (ino << 32 | ci) + 1, seen = 0;
        uint64_t *mark = &asked_data[(key * 0x9E3779B97F4A7C15ull) >> 52];
        if (!__atomic_compare_exchange_n(mark, &seen, key, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
            if (seen == key)
                continue;
            mark = NULL; /* different chunk in this slot: fetch untracked */
        }
        job = calloc(1, sizeof(*job));
        if (!job) {
            if (mark) __atomic_store_n(mark, 0, __ATOMIC_RELAXED);
            return;
        }
        job->prefetch_mark = mark;
        job->chunk = efs_buf_alloc_prefetch(cs);
        if (!job->chunk)
            job->chunk = rdcache_steal_body(cs); /* budget held by the cache */
        job->ino = ino;
        job->ci = ci;
        job->have_ce = 1;
        job->cacheable = 1;
        job->owned = 1;
        job->rc = EFS_ERR_IO;
        if (!job->chunk || get_pool_try_submit(job) != 0) {
            if (mark) __atomic_store_n(mark, 0, __ATOMIC_RELAXED);
            if (job->chunk) efs_buf_free(job->chunk, cs);
            free(job);
            return;
        }
    }
}

/* A read-only open starts its first chunks while its OPEN lease edge is
 * committing. Bytes are served only after open returns, through the
 * normal generation-checked cache pin; this only overlaps the fetch. */
void efs_client_prefetch_open(efs_ino_t ino, uint64_t size)
{
    /* Below one chunk a read fetches only the fragment range it needs;
     * a whole-chunk prefetch would add RPCs (Oct 16 smoke: 4 GET_CHUNK per
     * 61-byte file instead of 1). */
    if (size < data_chunk_size())
        return;
    prefetch_ahead(ino, 0, size, 0, 0);
}

static void maybe_prefetch(int want, efs_ino_t ino, uint64_t end_off,
                           uint64_t file_size)
{
    uint32_t cs = data_chunk_size();
    uint32_t next_ci;

    if (!want || !cs)
        return;
    next_ci = (uint32_t)((end_off + cs - 1) / cs);
    if (t_seq_step) { /* a stride: the chunks it will ask for, not the ones between */
        prefetch_ahead(ino, t_seq_next, file_size, t_seq_step, t_seq_len);
        return;
    }
    /* Map window one data window ahead of this prefetch. A miss inside
     * the file still fails the read; this only warms the map. */
    if (file_size > end_off) {
        uint32_t max_ci = (uint32_t)((file_size + cs - 1) / cs);
        uint32_t depth = EFS_READ_PREFETCH_DEPTH;
        uint32_t a0 = next_ci + depth;
        int have = 1;

        /* Only when that chunk's map is not here yet. The miss path
         * re-pulls its window every 200 ms; a sequential read with
         * the maps already local must not pay a GETCHUNKS for that. */
        if (a0 < max_ci) {
            pthread_mutex_lock(&g_client.idx_mu);
            have = efs_export_get_chunk(&g_client.export, ino, a0, NULL) ==
                   EFS_OK;
            pthread_mutex_unlock(&g_client.idx_mu);
        }
        if (a0 < max_ci && !have)
            (void)efs_client_pull_layout_miss(ino, a0, a0 + 1);
    }
    prefetch_ahead(ino, next_ci, file_size, 0, 0);
}

/* Zero-copy read: a single slice or whole chunks with complete
 * rdcache images and no dirty dcache entries can be
 * answered with pinned references to those images; libfuse writev's them
 * to the kernel and the 128 KiB copy per chunk into the FUSE buffer is
 * gone. Returns the number of refs (> 0), 0 when the caller must take
 * efs_client_read (any chunk missing: the slow path fetches, waits on the
 * prefetch, or copies), or < 0 on error. The caller unpins every ref with
 * efs_rdcache_unpin after the reply. Prefetch and the sequential-run
 * bookkeeping run here too so the pipeline stays ahead. */
static __thread struct efs_read_seq t_seq_local = { .mu = PTHREAD_MUTEX_INITIALIZER }; /* no open file */
static __thread struct efs_read_seq *t_seq_open; /* the open file of the request being served */
static __thread int t_seq_answer; /* that request's answer; -1 not asked yet */

void efs_read_seq_request(struct efs_read_seq *q)
{
    t_seq_open = q;
    t_seq_answer = -1;
    t_seq_step = 0;
}

/* K401: 1 to read ahead: the read starts the file, continues one of its cursors, or repeats a cursor's stride for
 * the second time (then t_seq_step and t_seq_next say where to read). A request that the read path repeats (rw_span.c, a moved
 * map) keeps its first answer: asked again, a random read would continue itself. */
/* K667: ends of cursors evicted from an open file's eight. Only a read that misses every cursor looks here.
 * confirmed of a cursor: 0 new, -1 one exact continuation recovered from here (still replaced as a new cursor),
 * 1 or more continued. Recovered read-ahead starts after two exact continuations, so random reads start none.
 * Fixed table for the process; its lock follows the open file's lock and takes no other. */
#define SEQ_LEFT_N 4096u
static struct {
    const struct efs_read_seq *q;
    efs_ino_t ino;
    uint64_t end, used;
    unsigned chain;
} seq_left[SEQ_LEFT_N];
static pthread_mutex_t seq_left_mu = PTHREAD_MUTEX_INITIALIZER;

static uint32_t seq_left_slot(const struct efs_read_seq *q, uint64_t end)
{
    uint64_t h = (uint64_t)(uintptr_t)q * UINT64_C(0x9E3779B97F4A7C15) ^ end * UINT64_C(0xBF58476D1CE4E5B9);
    h ^= h >> 29;
    return (uint32_t)(h & (SEQ_LEFT_N - 1));
}

/* Recovered streams: a restored stream does not start read-ahead beside many other restored streams of its file. */
static struct {
    const struct efs_read_seq *q;
    uint64_t last;
    unsigned count;
} seq_rest[1024];

static int seq_note(efs_ino_t ino, uint64_t off, size_t size)
{
    struct efs_read_seq *q = t_seq_open ? t_seq_open : &t_seq_local;
    uint64_t end = off + size, w = 8 * (uint64_t)size;
    int i, hit = -1, old = 0, fresh = -1, nfresh = 0, quiet = 0, left = 0;
    unsigned chain = 0;

    if (t_seq_open && t_seq_answer >= 0)
        return t_seq_answer;
    t_seq_step = 0;
    /* A cursor's window, both ways: 8 requests, at least the kernel's read-ahead size, at most 8 MiB. */
    if (w < (128u << 10))
        w = 128u << 10;
    if (w > (8u << 20))
        w = 8u << 20;
    pthread_mutex_lock(&q->mu);
    if (q->ino != ino) {
        q->ino = ino;
        memset(q->c, 0, sizeof(q->c));
    }
    /* A 1 MiB (max_read) read() into an unaligned buffer is two READs, the second under a page: it moves the cursor
     * and decides nothing. */
    for (i = 0; size < 4096 && i < EFS_READ_SEQ_CURSORS; i++)
        if (q->c[i].used && off == q->c[i].end && q->c[i].last > (1u << 20) - 4096) {
            q->c[i].end = end;
            q->c[i].last = (uint32_t)size;
            pthread_mutex_unlock(&q->mu);
            return t_seq_answer = 0;
        }
    for (i = 0; i < EFS_READ_SEQ_CURSORS && hit < 0; i++)
        if (q->c[i].used && off <= q->c[i].end + w && off + w >= q->c[i].end)
            hit = i;
    /* A stride: exactly the cursor's gap again, the same size. After the plain test, or streams equally spaced
     * and read in turn would take each other's cursors. Ahead only from the second time, in bytes: a step that
     * is not a whole number of chunks is a record size that does not divide them. */
    for (i = 0; i < EFS_READ_SEQ_CURSORS && hit < 0; i++)
        if (q->c[i].used && q->c[i].gap && off == q->c[i].end + q->c[i].gap && size == q->c[i].last) {
            uint32_t cs = data_chunk_size();
            uint64_t step = q->c[i].gap + size;

            hit = i;
            if (++q->c[i].seen >= 2 && cs && size <= cs) {
                t_seq_step = step;
                t_seq_next = off + step;
                t_seq_len = (uint32_t)size;
            } else
                quiet = 1;
        }
    if (hit < 0) {
        /* A free cursor (used 0 is the oldest); else the oldest never-continued one if there are two or more, so
         * random reads replace each other and two new streams still both start; else the oldest of all. */
        for (i = 0; i < EFS_READ_SEQ_CURSORS; i++) {
            if (q->c[i].used < q->c[old].used)
                old = i;
            if (q->c[i].used && q->c[i].confirmed <= 0) {
                nfresh++;
                if (fresh < 0 || q->c[i].used < q->c[fresh].used)
                    fresh = i;
            }
        }
        if (q->c[old].used && nfresh >= 2)
            old = fresh;
        /* All never continued (nine or more readers in turn, or random reads): the newest goes, so the others
         * can still be continued. A never-continued cursor that 16 reads have passed by goes before any. */
        if (nfresh == EFS_READ_SEQ_CURSORS)
            for (i = 0; i < EFS_READ_SEQ_CURSORS; i++)
                if (q->c[i].used > q->c[old].used)
                    old = i;
        for (i = 0; i < EFS_READ_SEQ_CURSORS; i++)
            if (q->c[i].used && q->c[i].confirmed <= 0 && q->tick - q->c[i].used >= 2 * EFS_READ_SEQ_CURSORS &&
                (q->tick - q->c[old].used < 2 * EFS_READ_SEQ_CURSORS || q->c[old].confirmed > 0 ||
                 q->c[i].used < q->c[old].used))
                old = i;
    }
    if (t_seq_open && hit >= 0 && off == q->c[hit].end) {
        int was = q->c[hit].confirmed;
        chain = was < 0 ? 2 : was == 0 ? 1 : (unsigned)was < 2 ? 2 : 3;
    } else if (t_seq_open && hit < 0) {
        uint32_t k = seq_left_slot(q, off);
        pthread_mutex_lock(&seq_left_mu);
        if (seq_left[k].q == q && seq_left[k].ino == ino && seq_left[k].end == off && seq_left[k].used &&
            seq_left[k].used <= q->tick) {
            chain = seq_left[k].chain + 1;
            seq_left[k].q = NULL;
        }
        pthread_mutex_unlock(&seq_left_mu);
        left = chain >= 2;
        if (left) {
            uint32_t r = seq_left_slot(q, 0) & 1023u;
            pthread_mutex_lock(&seq_left_mu);
            if (seq_rest[r].q != q)
                seq_rest[r].count = 0;
            else if (q->tick - seq_rest[r].last < 8)
                seq_rest[r].count++;
            else if (seq_rest[r].count)
                seq_rest[r].count--;
            if (seq_rest[r].count > 8) seq_rest[r].count = 8;
            seq_rest[r].q = q;
            seq_rest[r].last = q->tick;
            if (seq_rest[r].count >= 3) left = 0;
            pthread_mutex_unlock(&seq_left_mu);
        }
    }
    i = hit >= 0 ? hit : old;
    if (t_seq_open && hit < 0 && q->c[i].used) {
        int was = q->c[i].confirmed;
        uint32_t k = seq_left_slot(q, q->c[i].end);
        pthread_mutex_lock(&seq_left_mu);
        seq_left[k].q = q;
        seq_left[k].ino = ino;
        seq_left[k].end = q->c[i].end;
        seq_left[k].used = q->c[i].used;
        seq_left[k].chain = was < 0 ? 1 : was == 0 ? 0 : 2;
        pthread_mutex_unlock(&seq_left_mu);
    }
    if (hit < 0) { /* the distance from the nearest reader behind: two strided readers each meet their own */
        uint64_t near = 0;
        int j;

        for (j = 0; j < EFS_READ_SEQ_CURSORS; j++)
            if (q->c[j].used && off > q->c[j].end && q->c[j].end > near)
                near = q->c[j].end;
        q->c[i].gap = near ? off - near : 0;
        q->c[i].seen = 0;
    }
    if (hit < 0 || end > q->c[i].end)
        q->c[i].end = end;
    if ((hit >= 0 && !quiet) || left)
        q->c[i].confirmed = chain >= 2 ? 2 : 1;
    else
        q->c[i].confirmed = hit < 0 && chain == 1 ? -1 : 0;
    q->c[i].used = ++q->tick;
    q->c[i].last = (uint32_t)size;
    pthread_mutex_unlock(&q->mu);
    return t_seq_answer = !quiet && (hit >= 0 || off == 0 || left);
}

/* End of the mapping refresh for a read of chunks [ci0, ci1). A sequential
 * reader also refreshes the chunks it will read next (up to one GETCHUNKS,
 * within the file), so its following requests find their mappings fresh
 * (200 ms, ops.c) instead of paying a round trip each: with mappings
 * already local, layout prefetch does not pull them, and each 512 KiB FUSE
 * request refreshed its own 4 chunks (2 GETCHUNKS per MiB, Oct 15 Intel). */
static uint32_t refresh_end(uint32_t ci0, uint32_t ci1, int sequential,
                            uint64_t file_size)
{
    uint32_t cs = data_chunk_size();
    if (!sequential || !cs)
        return ci1;
    uint64_t file_chunks = (file_size + cs - 1) / cs;
    uint64_t end = (uint64_t)ci0 + EFS_GETCHUNKS_MAX;
    if (end > file_chunks)
        end = file_chunks;
    return end > ci1 ? (uint32_t)end : ci1;
}

/* K185: judge one read round before it returns data or end of file.
 * size_epoch is the content epoch of the size the round used, [ci0, ci1) the
 * chunks it took bytes from. The round is stale if a reply has since shown a
 * newer epoch (the size is from before a truncate: it would return zeros up to
 * the old length), or if a server-installed mapping is older than the size
 * (it may name bytes the truncate discarded). Then fence the mappings, refresh
 * an old size, and set *moved so the read runs again. A client that holds
 * unpublished data for the file keeps its own mappings and row: the next round
 * takes stat()'s size for an old one (K195). */
static int read_round_check(efs_ino_t ino, uint64_t size_epoch, uint32_t ci0,
                            uint32_t ci1, int *moved)
{
    uint64_t seen;
    int rc = efs_client_epoch_seen(ino, &seen);
    if (rc != EFS_OK)
        return rc;
    int old_size = seen > size_epoch, old_map = 0;
    if (!old_size && size_epoch) {
        pthread_mutex_lock(&g_client.idx_mu);
        for (uint32_t ci = ci0; ci < ci1 && !old_map; ci++) {
            struct efs_chunk_entry ce;
            old_map = efs_export_get_chunk(&g_client.export, ino, ci, &ce) == 0 &&
                      ce.read_view.count && ce.read_view.fence_epoch < size_epoch;
        }
        pthread_mutex_unlock(&g_client.idx_mu);
    }
    if (!old_size && !old_map)
        return EFS_OK;
    int unpublished = efs_client_ino_has_unpublished_data(ino);
    if (unpublished && !old_size)
        return EFS_OK;
    efs_client_map_opened(ino);
    if (old_size && !unpublished) {
        struct efs_inode row;
        rc = efs_client_stat_refresh(ino, &row);
        if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND)
            return rc;
    }
    *moved = 1;
    return EFS_OK;
}

/* K263: what the last view of a file proved: its size at a content epoch. A size shrinks only with an epoch move, so a
 * range inside it holds file bytes while the epoch stands, whichever of GETATTR and GETCHUNKS the servers answer
 * first. A range reaching past it does not: a size newer than the mappings would read a peer's append as zeros.
 * An open (the map fence) forgets the entry. */
#define READ_KNOWN_SLOTS 1024u
static struct read_known {
    efs_ino_t ino;
    uint64_t opened, generation, epoch, size, revision;
    uint32_t ahead; /* 1 + the chunk group last asked ahead under this view */
    int moved;      /* the last view found a new revision: send both again, or a writer makes every read serial */
} read_known[READ_KNOWN_SLOTS];
/* K263 (c): a pull's mappings share one snapshot id. They stay current while GETATTR returns the (generation, epoch,
 * revision) this client had received before it sent that pull: every publication moves revision (K121, the lane
 * seqs). The size is the one held then: an append completion moves the size and not revision. */
#define READ_TAG_SLOTS 4096u
static struct efs_map_tag read_tags[READ_TAG_SLOTS];
static pthread_mutex_t read_known_mu = PTHREAD_MUTEX_INITIALIZER;
static int read_pairs;

/* Files of one directory share the low 12 bits of their numbers: hash the whole number. */
static struct read_known *read_known_slot(efs_ino_t ino)
{
    return &read_known[(((uint64_t)ino * 0x9E3779B97F4A7C15ull) >> 32) % READ_KNOWN_SLOTS];
}

/* K668: whether a read() of [off, off + size) may take the kept view k without asking for the file's attributes; the
 * caller also needs a session proof younger than EFS_READ_KEPT_PROOF_MS. right: the read was admitted under this
 * mount's exclusive right (a second line: a shared read goes to efs_client_read() by efs_client_strict_ino and never gets
 * here). opened: the file's open fence, which every hand-back of the right moves. newest: the newest
 * truncate epoch any reply showed. held: the view's mappings cover the range. An end of file is never answered.
 * A view does not age (K675): it stays until one of these says no. */
static int read_view_kept(const struct read_known *k, efs_ino_t ino, uint64_t off, size_t size, int right,
                          uint64_t opened, int unsaved, uint64_t newest, int held)
{
    return size && right && k->ino == ino && off + size <= k->size && k->opened == opened && !unsaved &&
           newest <= k->epoch && held;
}

static void read_known_note(efs_ino_t ino, uint64_t opened, const struct efs_inode *row)
{
    pthread_mutex_lock(&read_known_mu);
    struct read_known *k = read_known_slot(ino);
    uint32_t ahead = k->ino == ino && k->opened == opened && k->generation == row->generation &&
                     k->epoch == row->content_epoch && k->revision == row->revision ? k->ahead : 0;
    *k = (struct read_known){ino, opened, row->generation, row->content_epoch, row->size, row->revision, ahead, 0};
    pthread_mutex_unlock(&read_known_mu);
}

/* Before a GETCHUNKS is sent: what its mappings will be tagged with. revision 0: no tag. */
void efs_client_read_tag(efs_ino_t ino, struct efs_map_tag *tag)
{
    memset(tag, 0, sizeof(*tag));
    pthread_mutex_lock(&read_known_mu);
    const struct read_known *k = read_known_slot(ino);
    if (k->ino == ino && k->opened == efs_client_map_open_stamp(ino))
        *tag = (struct efs_map_tag){ino, 0, k->opened, k->generation, k->epoch, k->revision, k->size};
    pthread_mutex_unlock(&read_known_mu);
}

/* After its reply was installed under snapshot id `snap`. */
void efs_client_read_tagged(const struct efs_map_tag *tag, uint64_t snap)
{
    if (!tag->revision)
        return;
    pthread_mutex_lock(&read_known_mu);
    read_tags[snap % READ_TAG_SLOTS] = *tag;
    read_tags[snap % READ_TAG_SLOTS].snap = snap;
    pthread_mutex_unlock(&read_known_mu);
}

/* 1: every row of [ci0, ci1) is from one pull sent under view k, when the file already reached byte `end`. A missing
 * row (a hole, or evicted) or one this client changed (snapshot id 0) is not held. */
static int read_held(efs_ino_t ino, uint32_t ci0, uint32_t ci1, uint64_t end, const struct read_known *k)
{
    uint64_t snap = 0;
    int ok = k->revision != 0;
    pthread_mutex_lock(&g_client.idx_mu);
    for (uint32_t ci = ci0; ok && ci < ci1; ci++) {
        struct efs_chunk_entry ce;
        ok = efs_export_get_chunk(&g_client.export, ino, ci, &ce) == 0 && ce.map_snap && !ce.pull_first &&
             (!snap || ce.map_snap == snap); /* pull_first: this mount committed it and the mapping is the older one */
        if (ok)
            snap = ce.map_snap;
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    if (!ok)
        return 0;
    pthread_mutex_lock(&read_known_mu);
    const struct efs_map_tag *t = &read_tags[snap % READ_TAG_SLOTS];
    ok = t->snap == snap && t->ino == ino && t->opened == k->opened && t->generation == k->generation &&
         t->epoch == k->epoch && t->revision == k->revision && end <= t->size;
    pthread_mutex_unlock(&read_known_mu);
    return ok;
}

/* K263 (d): a file that did not change since the last view gets the next chunk group's mappings in one request. */
static void read_ahead_map(efs_ino_t ino, uint32_t ci, const struct read_known *k, uint32_t cs)
{
    uint32_t group = ci / EFS_CHUNK_GROUP_SIZE + 1;
    uint64_t first = (uint64_t)group * EFS_CHUNK_GROUP_SIZE;
    uint64_t chunks = (k->size + cs - 1) / cs;
    if (first >= chunks || read_held(ino, (uint32_t)first, (uint32_t)first + 1, first * cs + 1, k))
        return;
    pthread_mutex_lock(&read_known_mu);
    struct read_known *slot = read_known_slot(ino);
    /* `ahead` is one per file: readers in different groups overwrite it, so the group's own slot decides. It is set
     * only for a slot taken here: a job still out may be of an older view or a shorter range. */
    uint64_t key, *asked = map_asked_slot(ino, (uint32_t)first, &key);
    int mine = slot->ino == ino && slot->ahead != group + 1 &&
               __atomic_exchange_n(asked, key, __ATOMIC_RELAXED) != key;
    if (mine)
        slot->ahead = group + 1;
    pthread_mutex_unlock(&read_known_mu);
    if (mine)
        read_ahead_group(ino, (uint32_t)first,
                         (uint32_t)(first + EFS_CHUNK_GROUP_SIZE < chunks ? first + EFS_CHUNK_GROUP_SIZE : chunks));
}

/* 1: *row and the mappings of [off, off + size) are one view: asked for at the same time, or GETATTR alone proved the
 * mappings already held (K263 (c)). 0: run the serial sequence. */
static int read_view_paired(efs_ino_t ino, uint64_t off, size_t size, struct efs_inode *row)
{
    uint32_t cs = data_chunk_size();
    pthread_mutex_lock(&read_known_mu);
    struct read_known k = *read_known_slot(ino);
    pthread_mutex_unlock(&read_known_mu);
    /* K668: under this mount's exclusive right no other mount has changed the file since the view was noted. */
    uint64_t newest;
    if (size && efs_client_read_right && efs_client_epoch_seen(ino, &newest) == EFS_OK) {
        uint32_t first = (uint32_t)(off / cs), last = (uint32_t)((off + size - 1) / cs) + 1;
        if (read_view_kept(&k, ino, off, size, efs_client_read_right, efs_client_map_open_stamp(ino),
                           efs_client_ino_has_unpublished_data(ino), newest,
                           read_held(ino, first, last, off + size, &k)) &&
            efs_client_session_usable(EFS_READ_KEPT_PROOF_MS) == EFS_OK) {
            efs_client_map_held(ino, first, last, efs_client_map_clock());
            /* The read takes its size and epoch from the row; nothing else of it. */
            *row = (struct efs_inode){.ino = ino, .generation = k.generation, .content_epoch = k.epoch,
                                      .size = k.size, .revision = k.revision};
            efs_client_read_right = 2;
            if (efs_dcache_trace_on())
                fprintf(stderr, "read kept ino=%llu off=%llu\n", (unsigned long long)ino, (unsigned long long)off);
            return 1;
        }
    }
    if (!size || k.ino != ino || off + size > k.size || k.opened != efs_client_map_open_stamp(ino) ||
        ino == efs_client_strict_ino || efs_client_ino_has_unpublished_data(ino))
        return 0;
    uint32_t ci0 = (uint32_t)(off / cs), ci1 = (uint32_t)((off + size - 1) / cs) + 1;
    if (ci0 / EFS_CHUNK_GROUP_SIZE != (ci1 - 1) / EFS_CHUNK_GROUP_SIZE)
        return 0;
    /* Each pair holds one pooled connection while it takes a second: bound them so the pool cannot wait on itself. */
    int ok = 0, same = 0;
    if (__atomic_add_fetch(&read_pairs, 1, __ATOMIC_ACQ_REL) <= g_client.conn_pool_size / 4) {
        int held = !k.moved && read_held(ino, ci0, ci1, off + size, &k);
        uint64_t asked = efs_client_map_clock();
        efs_node_id_t nid;
        struct efs_conn *conn = efs_client_rpc_getattr_send(ino, &nid);
        if (conn) {
            int map_rc = held ? EFS_OK : efs_client_pull_chunks_range(ino, ci0, ci1);
            int rc = efs_client_rpc_getattr_recv(ino, nid, conn, row);
            ok = rc == EFS_OK && row->generation == k.generation && row->content_epoch == k.epoch &&
                 off + size <= row->size;
            same = ok && row->revision == k.revision;
            if (held && ok) {
                if (same && read_held(ino, ci0, ci1, off + size, &k)) {
                    efs_client_map_held(ino, ci0, ci1, asked);
                } else { /* changed: GETATTR then GETCHUNKS, tagged with what it just said */
                    read_known_note(ino, k.opened, row);
                    map_rc = efs_client_pull_chunks_range(ino, ci0, ci1);
                }
            }
            uint64_t seen; /* the newest epoch of any reply, this GETCHUNKS included */
            ok = ok && map_rc == EFS_OK && efs_client_epoch_seen(ino, &seen) == EFS_OK && seen <= k.epoch &&
                 !efs_client_ino_has_unpublished_data(ino);
        }
    }
    __atomic_sub_fetch(&read_pairs, 1, __ATOMIC_ACQ_REL);
    if (ok) {
        read_known_note(ino, k.opened, row);
        if (same) {
            read_ahead_map(ino, ci0, &k, cs);
        } else {
            pthread_mutex_lock(&read_known_mu);
            struct read_known *slot = read_known_slot(ino);
            if (slot->ino == ino)
                slot->moved = 1;
            pthread_mutex_unlock(&read_known_mu);
        }
    }
    return ok;
}

/* Refresh just the requested committed mappings. Read bodies can still
 * come from cache when their validated mapping matches; unpublished data
 * remains governed by the existing overlay and PUT-window checks. */
static int read_open_view(efs_ino_t ino, uint64_t off, size_t size,
                          struct efs_inode *row, int *leased)
{
    *leased = 0;
    if (read_view_paired(ino, off, size, row))
        return EFS_OK;
    uint64_t opened = efs_client_map_open_stamp(ino);
    int unpublished = efs_client_ino_has_unpublished_data(ino);
    int rc = efs_client_data_view(ino, row);
    if (rc == EFS_ERR_NOT_FOUND && efs_client_stage_is_open(ino) &&
        efs_client_stat_local(ino, row) == EFS_OK && row->nlink == 0) {
        *leased = 1;
        return EFS_OK;
    }
    if (rc != EFS_OK)
        return read_size_rc(rc);
    if (!unpublished && !efs_client_ino_has_unpublished_data(ino))
        read_known_note(ino, opened, row);
    if (!size || off >= row->size)
        return EFS_OK;
    uint64_t end = row->size < off + size ? row->size : off + size;
    uint32_t cs = data_chunk_size();
    return efs_client_pull_chunks_range(ino, (uint32_t)(off / cs),
                                        (uint32_t)((end - 1) / cs) + 1);
}

int efs_client_read_refs(efs_ino_t ino, uint64_t offset, size_t size,
                         struct efs_read_ref *refs, int max_refs)
{
    uint32_t cs = data_chunk_size();

    if (!refs || max_refs <= 0)
        return EFS_ERR_INVAL;
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    if (size && efs_write_extent_valid(offset, size, cs) != EFS_OK)
        return 0;
    if (!cs || !size || efs_ino_is_meta_table(ino))
        return 0;
    /* K262: take an unaligned multi-chunk range through efs_rw_read.
     * A slice inside one chunk needs no local writer registration. */
    uint32_t ci0 = (uint32_t)(offset / cs);
    uint32_t start = (uint32_t)(offset % cs);
    int slice = size <= cs - start;
    if (!slice && (start || size % cs || size / cs > (size_t)max_refs))
        return 0;
    int n = slice ? 1 : (int)(size / cs);
    for (int i = 0; i < n; ++i)
        if (!rdcache_ready(ino, ci0 + (uint32_t)i, cs))
            return 0;
    struct efs_inode inode;
    int leased;
    int rc = read_open_view(ino, offset, size, &inode, &leased);
    if (rc != EFS_OK)
        return rc;
    if (leased || offset + size > inode.size)
        return 0;
    /* K473: beside a PUT of the range the copy path reads; this one never waits or fails for it. */
    if (put_win_open_in(ino, offset / cs, (offset + size - 1) / cs))
        return 0;
    int got = 0;
    /* W77: zero-copy refs follow the same one-snapshot rule as reads. */
    uint64_t snap_keys[EFS_PUB_UNIT_MAX];
    int snap = n >= 2 && n <= (int)EFS_PUB_UNIT_MAX;
    if (snap && efs_client_map_snapshot(ino, ci0, ci0 + (uint32_t)n, snap_keys) != EFS_OK)
        return 0;
    for (int i = 0; i < n; i++) {
        uint32_t ci = ci0 + (uint32_t)i;
        if (efs_dcache_has(ino, ci))
            break;
        refs[i].pin = efs_rdcache_pin(ino, ci, cs, n == 1, &refs[i].data);
        if (!refs[i].pin)
            break;
        /* Keep the full cache pin. Only the reply's iovec is sliced. */
        refs[i].data += start; /* zero for a multi-chunk request */
        refs[i].len = slice ? (uint32_t)size : cs;
        got++;
    }
    int stale = 0; /* K185: efs_client_read judges and retries it */
    if (got < n ||
        (snap && !efs_client_map_snapshot_same(ino, ci0, ci0 + (uint32_t)n, snap_keys)) ||
        read_round_check(ino, inode.content_epoch, ci0, ci0 + (uint32_t)n, &stale) != EFS_OK ||
        stale) {
        for (int i = 0; i < got; i++)
            efs_rdcache_unpin(refs[i].pin);
        return 0;
    }
    efs_client_stage_touch(ino);
    maybe_prefetch(seq_note(ino, offset, size), ino, offset + size, inode.size);
    return got;
}

/* K473: a chunk the writer's cache cannot serve waits for the PUT windows open at that miss, never for later ones,
 * which carry bytes written after this read began. Called with the range's mappings pulled; the caller's own cache
 * look afterwards is the second one. */
static int read_wait_misses(efs_ino_t ino, uint64_t offset, size_t size)
{
    uint32_t cs = data_chunk_size();

    for (uint64_t pos = offset, end = offset + size; pos < end; ) {
        uint32_t ci = (uint32_t)(pos / cs), off = (uint32_t)(pos % cs);
        uint32_t len = end - pos < cs - off ? (uint32_t)(end - pos) : cs - off;
        uint64_t mark;
        if (put_win_open_in(ino, ci, ci) && efs_dcache_probe_mark(ino, ci, off, len, &mark)) {
            int rc = put_win_wait_ci_mark(ino, ci, mark, 8000u);
            if (rc < 0)
                return rc;
        }
        pos += len;
    }
    return EFS_OK;
}

/* K473: a fetch that finds no object beside this mount's PUT (the map names it before it lands), or under a map that
 * moved, is not an answer. 1 read again, 0 the error stands (also after 8 s of losses with nothing moved), else the
 * wait's error. */
static int read_lost_fetch(efs_ino_t ino, uint32_t ci, int rc, uint64_t key, uint64_t mark)
{
    if (rc != EFS_ERR_NOT_FOUND && rc != EFS_ERR_DECODE && rc != EFS_ERR_CHECKSUM && rc != EFS_ERR_IO)
        return 0;
    const int moved = rdcache_map_gen(ino, ci) != key, open = put_win_open_in(ino, ci, ci);
    /* No object, and a window opened since the look: that PUT may have named it and be gone again. */
    if (!moved && !open && !(rc == EFS_ERR_NOT_FOUND && (!key || put_win_opened_since(ino, ci, mark))))
        return 0;
    const uint64_t now = efs_wait_now_ms();
    if (moved || !t_lost_since || t_lost_ci != ci) {
        t_lost_since = now;
        t_lost_ci = ci;
    }
    else if (now - t_lost_since >= 8000u)
        return 0;
    if (open) {
        int w = put_win_wait_ci_mark(ino, ci, put_win_mark(), 8000u);
        if (w < 0)
            return w;
    }
    return 1;
}

/* A round's *moved: 1 the reply was stale (READ_SNAPSHOT_ROUNDS of them end the read), READ_CHANGED the file or its
 * map really changed, which does not count (K473). */
#define READ_CHANGED 2

static int client_read_run(efs_ino_t ino, uint64_t offset, size_t size, char *buf,
                           size_t *out_len, int *moved,
                           const struct efs_inode *open_view)
{
    if (!out_len || (!buf && size))
        return EFS_ERR_INVAL;
    *out_len = 0;
    if (size && efs_write_extent_valid(offset, size, data_chunk_size()) != EFS_OK)
        return EFS_ERR_INVAL;
    if (size && efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    int want_pf;
    uint32_t chunk_size;

    if (size == 0) {
        *out_len = 0;
        return EFS_OK;
    }

    struct efs_inode inode;
    int have_row = 1;
    if (open_view) {
        inode = *open_view;
    } else {
        efs_client_lock_dir(ino);
        pthread_mutex_lock(&g_client.idx_mu);
        have_row = efs_export_get_inode(&g_client.export, ino, &inode) == 0;
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino);
    }
    if (!have_row) {
        /* Row miss on an open fd: the staging-table evictor (client-cache
         * design Part A) may have dropped a clean row — refetch from the
         * owner before concluding anything (stat_ino does the getattr RPC
         * + adopt + copy-out). A genuine unlink-open ghost fails the RPC
         * and falls through: unpublished dirty ranges only. have_base=1
         * past EOF is a shrink leftover; FOPEN_DIRECT_IO ignores i_size. */
        int stat_rc = efs_client_stat_ino(ino, &inode);
        if (stat_rc != EFS_OK) {
            if (stat_rc != EFS_ERR_NOT_FOUND)
                return stat_rc;
            uint32_t cs = data_chunk_size();
            if (cs && size > 0 &&
                (offset / cs) == ((offset + size - 1) / cs)) {
                uint32_t ci = (uint32_t)(offset / cs);
                uint32_t off = (uint32_t)(offset % cs);
            if (efs_dcache_copy_unpub(ino, ci, off, (uint8_t *)buf,
                                      (uint32_t)size) == 0 ||
                efs_dcache_copy_kept(ino, ci, off, (uint8_t *)buf,
                                     (uint32_t)size) == 0) {
                    *out_len = size;
                    return EFS_OK;
                }
            }
            *out_len = 0;
            return EFS_OK;
        }
    }
    efs_client_stage_touch(ino);
    /* K195: unpublished data makes the row refuse a peer's shrink. Once a reply has shown a newer truncate, this
     * round is bounded by the size stat() reports, with mappings pulled again.
     * shortcut: one GETATTR a read until the data is published; keep the answer if that shows in a profile. */
    uint64_t seen;
    if (efs_client_epoch_seen(ino, &seen) == EFS_OK && seen > inode.content_epoch &&
        efs_client_ino_has_unpublished_data(ino)) {
        efs_client_map_opened(ino);
        int urc = efs_client_size_unpublished(ino, &inode);
        if (urc == EFS_ERR_NOT_FOUND)
            inode.content_epoch = seen; /* removed and held open: its own row stands */
        else if (urc != EFS_OK)
            return EFS_ERR_IO; /* EIO whatever failed: EBUSY and EAGAIN are not read() results here */
    }
    uint64_t file_size = inode.size;

    if (offset >= file_size) {
        /* Size not yet reflected (dentry stub / unlink-open ghost): still
         * serve unpublished dirty ranges from this same fd. */
        uint32_t cs = data_chunk_size();
        if (cs && size > 0 &&
            (offset / cs) == ((offset + size - 1) / cs)) {
            uint32_t ci = (uint32_t)(offset / cs);
            uint32_t off = (uint32_t)(offset % cs);
            if (efs_dcache_copy_unpub(ino, ci, off, (uint8_t *)buf,
                                      (uint32_t)size) == 0) {
                *out_len = size;
                return EFS_OK;
            }
        }
        /* End of file is an answer too (*out_len is 0). */
        return read_round_check(ino, inode.content_epoch, 0, 0, moved);
    } else if (offset + size > file_size) {
        size = (size_t)(file_size - offset);
    }

    chunk_size = data_chunk_size();
    want_pf = seq_note(ino, offset, size);

    size_t total = 0;
    uint64_t end = offset + size;
    int waited = 0; /* K473: once for a read() within one chunk */
    /* Sub-chunk read: dirty dcache first (newer than rdcache), then
     * decoded cache — no malloc(128k) on the 4k path. */
    if (chunk_size && size < chunk_size &&
        (offset / chunk_size) == ((end - 1) / chunk_size)) {
        uint32_t ci = (uint32_t)(offset / chunk_size);
        uint32_t off = (uint32_t)(offset % chunk_size);
        struct efs_chunk_entry unused;
        uint64_t hits;
        int prc = efs_client_map_fresh(ino, ci, ci + 1) ? EFS_OK
                : efs_client_pull_chunks_range_mine(ino, ci, ci + 1, ci, 1, &unused, &hits);
        if (prc != EFS_OK && (ino == efs_client_strict_ino || prc != EFS_ERR_NOT_FOUND))
            return prc;
        int wrc = read_wait_misses(ino, offset, size);
        if (wrc < 0)
            return wrc;
        waited = 1;
        if (efs_dcache_copy(ino, ci, off, (uint8_t *)buf, (uint32_t)size) == 0) {
            int crc = read_round_check(ino, inode.content_epoch, ci, ci + 1, moved);
            if (crc != EFS_OK || *moved)
                return crc;
            *out_len = size;
            maybe_prefetch(want_pf, ino, end, file_size);
            return EFS_OK;
        }
        /* A partial writer overlay still takes the worker. */
        if (!efs_dcache_has(ino, ci) &&
            efs_rdcache_copy(ino, ci, off, (uint8_t *)buf, (uint32_t)size) == 0) {
            int crc = read_round_check(ino, inode.content_epoch, ci, ci + 1, moved);
            if (crc != EFS_OK || *moved)
                return crc;
            *out_len = size;
            maybe_prefetch(want_pf, ino, end, file_size);
            return EFS_OK;
        }
    }
    /* W77 (I24, observation): a read of several chunks returns one state of
     * the file. Its mappings come from one server snapshot, and a change
     * under the fetches sends the whole read round again. Larger reads are
     * above the atomicity unit (max_read) and make no such claim. */
    uint64_t snap_keys[EFS_PUB_UNIT_MAX];
    uint32_t snap_c0 = (uint32_t)(offset / chunk_size);
    uint32_t snap_c1 = (uint32_t)((end - 1) / chunk_size) + 1;
    int snap = snap_c1 - snap_c0 >= 2 && snap_c1 - snap_c0 <= EFS_PUB_UNIT_MAX;
    if (snap) {
        int src = efs_client_map_snapshot(ino, snap_c0, snap_c1, snap_keys);
        if (src == EFS_MAP_CHANGING && !efs_client_rpc_past_deadline()) {
            *moved = READ_CHANGED;
            return EFS_OK;
        }
        if (src != EFS_OK)
            return src == EFS_MAP_CHANGING ? EFS_ERR_BUSY : src;
    }
    /* A short read can straddle a chunk boundary. Keep it inside the
     * read span and the snapshot checks, but skip two whole-chunk jobs
     * when both clean slices are already here. A miss on either side
     * leaves total at zero and the ordinary batch replaces both slices. */
    if (snap && open_view && size < chunk_size && snap_c1 - snap_c0 == 2 &&
        !put_win_open_in(ino, snap_c0, snap_c1 - 1) &&
        !efs_dcache_has(ino, snap_c0) && !efs_dcache_has(ino, snap_c0 + 1) &&
        efs_client_map_fresh(ino, snap_c0, snap_c1)) {
        uint32_t off = (uint32_t)(offset % chunk_size), first = chunk_size - off;
        if (!efs_rdcache_copy(ino, snap_c0, off, (uint8_t *)buf, first) &&
            !efs_rdcache_copy(ino, snap_c0 + 1, 0, (uint8_t *)buf + first, (uint32_t)size - first)) {
            total = size;
            maybe_prefetch(want_pf, ino, end, file_size);
            goto check_snapshot;
        }
    }
    uint32_t pipe = EFS_WRITE_PIPELINE;
    if (pipe < 1)
        pipe = 1;

    for (uint64_t pos = offset; pos < end; ) {
        /* Build a batch of whole chunks covering [pos, end). */
        struct chunk_get_job jobs[EFS_WRITE_PIPELINE];
        struct efs_chunk_entry mine[EFS_WRITE_PIPELINE];
        uint32_t batch = 0;
        uint64_t batch_pos = pos;

        while (batch < pipe && batch_pos < end) {
            uint32_t ci = (uint32_t)(batch_pos / chunk_size);
            uint64_t cstart = (uint64_t)ci * chunk_size;
            memset(&jobs[batch], 0, sizeof(jobs[batch]));
            jobs[batch].ino = ino;
            jobs[batch].ci = ci;
            /* A whole chunk inside [offset, end) is fetched (or copied
             * out of the rdcache) straight into the caller's buffer: no
             * pool buffer and no 128 KiB copy-out per chunk (Oct 1 read
             * review: a prefetched chunk was copied four times between
             * the wire and the FUSE reply). */
            if (batch_pos == cstart && cstart + chunk_size <= end &&
                cstart >= offset) {
                jobs[batch].chunk = (uint8_t *)buf + (cstart - offset);
                jobs[batch].ext = 1;
            } else {
                jobs[batch].chunk = demand_read_alloc(chunk_size);
                if (!jobs[batch].chunk) {
                    for (uint32_t j = 0; j < batch; j++)
                        if (!jobs[j].ext)
                            efs_buf_free(jobs[j].chunk, chunk_size);
                    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_ERR_NOMEM;
                }
            }
            jobs[batch].rc = EFS_ERR_IO;
            jobs[batch].cacheable = 1;
            batch_pos = ((uint64_t)ci + 1) * chunk_size;
            batch++;
        }

        /* Index lookup is idx_mu, not the table lock — g_client.lock is held
         * across serialize/snapshot and would stall every multi-job read. */
        int fresh = batch && efs_client_map_fresh(ino, jobs[0].ci, jobs[batch - 1].ci + 1);
        pthread_mutex_lock(&g_client.idx_mu);
        for (uint32_t i = 0; i < batch; i++) {
            struct efs_chunk_entry ce;
            int got = efs_export_get_chunk(&g_client.export, jobs[i].ino,
                                           jobs[i].ci, &ce) == EFS_OK;
            /* A peer span does not move the base generation. A local
             * row with ndelta==0 is not proof the map is complete:
             * re-pull before painting, unless this client pulled the
             * mapping within the 200 ms freshness window. */
            jobs[i].have_ce = got && fresh;
        }
        pthread_mutex_unlock(&g_client.idx_mu);

        /* A missing row inside the file size is a cache miss until the
         * owner says otherwise: the row (and its chunk array) is evicted on
         * last close / by the Part A evictor, and refilled by GETCHUNKS at
         * adopt. Pull the missing range for EVERY batch and only then treat
         * what is still absent as a hole. A failed pull fails the read —
         * zero-filling here is how IO-500 ior-easy-read returned 38054
         * wrong 1 MiB reads in 1.36 s (see efs_client_pull_layout_miss). */
        {
            uint32_t miss0 = UINT32_MAX, miss1 = 0;
            for (uint32_t i = 0; i < batch; i++) {
                if (!jobs[i].have_ce) {
                    if (jobs[i].ci < miss0)
                        miss0 = jobs[i].ci;
                    if (jobs[i].ci > miss1)
                        miss1 = jobs[i].ci;
                }
            }
            if (miss0 != UINT32_MAX) {
                uint64_t hits = 0;
                int prc = EFS_OK;
                for (uint32_t i = 0; i < batch && prc == EFS_OK; i++)
                    if (!jobs[i].have_ce)
                        prc = efs_dcache_own_aside(ino, jobs[i].ci, chunk_size, &jobs[i].aside);
                if (prc == EFS_OK)
                    prc = efs_client_pull_chunks_range_mine(ino, miss0,
                        refresh_end(miss0, miss1 + 1, want_pf, file_size), jobs[0].ci, batch, mine, &hits);
                for (uint32_t i = 0; i < batch; i++)
                    if (i < 64 && (hits & (1ull << i)))
                        jobs[i].mine = &mine[i];
                pthread_mutex_lock(&g_client.idx_mu);
                if (prc != EFS_OK) {
                    /* Unlink drops the inode row, so GETCHUNKS fails,
                     * but an open fd still has the map from adopt.
                     * Serving that map is the last layout; zero-filling
                     * a miss that has no row is still a failed read.
                     * K185: on a file that was ever truncated any other
                     * failure fails the read: the cached map may hold
                     * the discarded bytes. */
                    int cached = ino != efs_client_strict_ino &&
                                 (prc == EFS_ERR_NOT_FOUND || !inode.content_epoch);

                    for (uint32_t i = 0; i < batch; i++) {
                        if (jobs[i].have_ce)
                            continue;
                        if (efs_export_get_chunk(&g_client.export,
                                                 jobs[i].ino, jobs[i].ci,
                                                 NULL) == EFS_OK)
                            jobs[i].have_ce = 1;
                        else
                            cached = 0;
                    }
                    pthread_mutex_unlock(&g_client.idx_mu);
                    if (!cached) {
                        fprintf(stderr,
                                "efs: read ino=%llu ci=%u..%u layout pull rc=%d, "
                                "failing read instead of zero-filling\n",
                                (unsigned long long)ino, miss0, miss1, prc);
                        for (uint32_t j = 0; j < batch; j++) {
                            free(jobs[j].aside);
                            if (!jobs[j].ext)
                                efs_buf_free(jobs[j].chunk, chunk_size);
                        }
                        return prc;
                    }
                } else {
                    for (uint32_t i = 0; i < batch; i++)
                        jobs[i].have_ce =
                            (efs_export_get_chunk(&g_client.export,
                                                  jobs[i].ino, jobs[i].ci,
                                                  NULL) == EFS_OK);
                    pthread_mutex_unlock(&g_client.idx_mu);
                }
            }
        }

        /* Prefetch the next window before this batch's wait so those
         * GETs overlap the copy-out. Demand joins an in-flight prefetch
         * through rdcache_acquire. */
        maybe_prefetch(want_pf, ino, batch_pos, file_size);
        /* Whole chunks: that is what a job asks the cache for. */
        const uint64_t mark = put_win_mark();
        int wrc = waited ? EFS_OK
                  : read_wait_misses(ino, (uint64_t)jobs[0].ci * chunk_size, (size_t)batch * chunk_size);
        uint64_t keys[EFS_WRITE_PIPELINE];
        for (uint32_t i = 0; i < batch; i++)
            keys[i] = rdcache_map_gen(ino, jobs[i].ci);
        if (wrc < 0) {
            for (uint32_t j = 0; j < batch; j++)
                if (!jobs[j].ext)
                    efs_buf_free(jobs[j].chunk, chunk_size);
            return wrc;
        }
        get_pool_run(jobs, batch);
        for (uint32_t i = 0; i < batch; i++) {
            free(jobs[i].aside);
            jobs[i].aside = NULL;
        }

        for (uint32_t i = 0; i < batch; i++) {
            if (jobs[i].rc != EFS_OK) {
                t_miss = jobs[i].miss;
                int again = read_lost_fetch(ino, jobs[i].ci, jobs[i].rc, keys[i], mark);
                for (uint32_t j = i; j < batch; j++)
                    if (!jobs[j].ext)
                        efs_buf_free(jobs[j].chunk, chunk_size);
                if (again <= 0)
                    return again ? again : jobs[i].rc;
                *moved = READ_CHANGED;
                return EFS_OK;
            }
            uint64_t chunk_start = (uint64_t)jobs[i].ci * chunk_size;
            uint32_t chunk_off = (pos > chunk_start) ? (uint32_t)(pos - chunk_start) : 0;
            size_t to_copy = end - pos;
            if (to_copy > chunk_size - chunk_off)
                to_copy = chunk_size - chunk_off;
            if (jobs[i].ext) {
                /* Already in place (chunk == buf + total, chunk_off 0). */
                total += to_copy;
                pos += to_copy;
                continue;
            }
            memcpy(buf + total, jobs[i].chunk + chunk_off, to_copy);
            total += to_copy;
            pos += to_copy;
            efs_buf_free(jobs[i].chunk, chunk_size);
            jobs[i].chunk = NULL;
        }
    }

check_snapshot:
    if (snap && !efs_client_map_snapshot_same(ino, snap_c0, snap_c1, snap_keys)) {
        *moved = READ_CHANGED;
        return EFS_OK;
    }
    int crc = read_round_check(ino, inode.content_epoch, snap_c0, snap_c1, moved);
    if (crc != EFS_OK || *moved)
        return crc;
    *out_len = total;
    return EFS_OK;
}

/* Read up to one GETCHUNKS group directly into the request's snapshot.
 * A missing record within the requested window is a hole. Never look in
 * the staging table for it; a failed shared write may have left bytes there. */
static int shared_maps(efs_ino_t ino, uint64_t gen, uint32_t first, uint32_t count,
                       struct efs_chunk_entry *maps)
{
    struct efs_chunk_rec *wire = calloc(count, sizeof(*wire));
    if (!wire)
        return EFS_ERR_NOMEM;
    uint32_t n = count;
    int rc = efs_client_rpc_getchunks_fileid(g_client.export_id, ino, gen, first, wire, &n, NULL);
    if (rc == EFS_OK)
        memset(maps, 0, count * sizeof(*maps));
    for (uint32_t i = 0; rc == EFS_OK && i < n; ++i) {
        const struct efs_chunk_rec *r = &wire[i];
        uint32_t at = r->chunk_index - first;
        if (at >= count)
            break; /* A sparse reply can include later records in the group. */
        struct efs_chunk_entry *ce = &maps[at];
        ce->ino = ino;
        ce->chunk_index = r->chunk_index;
        ce->generation = r->chunk_generation ? r->chunk_generation : r->base_gen;
        ce->read_view = r->read_view;
        ce->delta_seq = r->delta_base_seq;
        ce->ndelta = r->delta_base_n;
        memcpy(ce->fragment_nodes, r->nodes, sizeof(ce->fragment_nodes));
        memcpy(ce->checksums, r->checksums, sizeof(ce->checksums));
        memcpy(ce->deltas, r->deltas, ce->ndelta * sizeof(ce->deltas[0]));
        if (r->publish_flags & EFS_CHUNK_REC_F_PACKED)
            rc = efs_pack_ref_decode(r->packed_ref, sizeof(r->packed_ref), &ce->packed);
    }
    free(wire);
    return rc;
}

static uint32_t shared_window(uint32_t ci, uint32_t left)
{
    uint32_t room = EFS_CHUNK_GROUP_SIZE - ci % EFS_CHUNK_GROUP_SIZE;
    return left < room ? left : room;
}

/* The GETATTRs bracket all mapping reads. A shrink moves the content
 * epoch, even if a subsequent grow restores the initial EOF. For a read
 * crossing groups, compare earlier windows after reading the final one. */
/* K236 (review C2): did the file change under a shared read's round? Another mount's append moves the size on every
 * round; the bytes below both sizes are the same before and after it, so only a size that is, or was, inside the
 * range read asks for another round. A truncate moves the content epoch. */
static int shared_read_moved(const struct efs_inode *before, const struct efs_inode *after, uint64_t offset, size_t size)
{
    uint64_t end = offset + size;
    return after->generation != before->generation || after->content_epoch != before->content_epoch ||
           (after->size != before->size && (before->size < end || after->size < end));
}

static int shared_read_round(efs_ino_t ino, uint64_t offset, size_t size, char *buf,
                             size_t *out_len, int *moved)
{
    uint32_t cs = data_chunk_size();
    if (!out_len)
        return EFS_ERR_INVAL;
    *out_len = 0;
    if ((!buf && size) || efs_write_extent_valid(offset, size, cs) != EFS_OK)
        return EFS_ERR_INVAL;
    if (!size)
        return EFS_OK;
    struct efs_inode before, after;
    int rc = read_size_rc(efs_client_rpc_getattr(g_client.export_id, ino, &before));
    if (rc != EFS_OK || offset >= before.size)
        return rc;
    if (size > before.size - offset)
        size = before.size - offset;
    uint32_t first = offset / cs;
    uint64_t last = (offset + size - 1) / cs;
    uint64_t num = last - first + 1;
    if (num > SIZE_MAX / sizeof(struct efs_chunk_entry) || num > UINT32_MAX)
        return EFS_ERR_OVERFLOW;
    uint32_t count = num;
    /* A sequential read short of the end also maps the next chunks of its
     * group, up to as many as it reads, and starts fetching them. */
    uint64_t end_ci = (before.size + cs - 1) / cs;
    uint32_t ahead = 0;
    if (seq_note(ino, offset, size) && !t_seq_step && last + 1 < end_ci) {
        uint32_t room = shared_window((uint32_t)last + 1, UINT32_MAX);
        ahead = count < EFS_READ_PREFETCH_DEPTH ? count : EFS_READ_PREFETCH_DEPTH;
        if (ahead > room)
            ahead = room;
        if (ahead > end_ci - last - 1)
            ahead = end_ci - last - 1;
    }
    struct efs_chunk_entry *maps = calloc(count + ahead, sizeof(*maps));
    if (!maps)
        return EFS_ERR_NOMEM;
    uint32_t last_window = 0;
    for (uint32_t i = 0; rc == EFS_OK && i < count;) {
        uint32_t n = shared_window(first + i, count - i);
        last_window = i;
        if (i + n == count && shared_window(first + i, count - i + ahead) == n + ahead)
            n += ahead; /* same group: one request */
        else if (i + n == count)
            ahead = 0;
        rc = shared_maps(ino, before.generation, first + i, n, maps + i);
        i += n;
    }
    for (uint32_t i = 0; rc == EFS_OK && !*moved && i < last_window;) {
        uint32_t n = shared_window(first + i, count - i);
        struct efs_chunk_entry *again = calloc(n, sizeof(*again));
        if (!again) { rc = EFS_ERR_NOMEM; break; }
        rc = shared_maps(ino, before.generation, first + i, n, again);
        for (uint32_t j = 0; rc == EFS_OK && j < n; ++j)
            if (efs_chunk_read_key(&again[j]) != efs_chunk_read_key(&maps[i+j]))
                *moved = 1;
        free(again);
        i += n;
    }
    /* The closing GETATTR rides with the last fetches: it need only follow
     * the mapping reads, and those bytes are exactly the mappings'. */
    int checked = 0, attr_rc = EFS_OK;
    for (uint32_t i = 0; rc == EFS_OK && !*moved && i < count;) {
        struct chunk_get_job jobs[EFS_WRITE_PIPELINE + 1];
        uint32_t n = 0, parts = 0;
        for (; rc == EFS_OK && i < count && n < EFS_WRITE_PIPELINE; ++i) {
            uint64_t start = (uint64_t)(first + i) * cs;
            uint64_t from = start < offset ? offset : start;
            uint64_t to = start + cs < offset + size ? start + cs : offset + size;
            if (!maps[i].ino) {
                memset(buf + (from - offset), 0, to - from);
                continue;
            }
            uint8_t *dst = (uint8_t *)buf + (from - offset);
            int part = to - from != cs;
            if (part && parts++)
                break; /* never hold one buffer while waiting for the next */
            if (part)
                dst = demand_read_alloc(cs);
            if (!dst) {
                rc = efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_ERR_NOMEM;
                break;
            }
            jobs[n] = (struct chunk_get_job){.ino = ino, .ci = first + i, .ext = !part,
                                             .rc = EFS_ERR_IO, .map = &maps[i], .chunk = dst};
            n++;
        }
        int with_attr = rc == EFS_OK && i == count;
        if (with_attr)
            jobs[n] = (struct chunk_get_job){.ino = ino, .rc = EFS_ERR_IO, .attr = &after};
        if (rc == EFS_OK)
            get_pool_run(jobs, n + with_attr);
        if (with_attr)
            attr_rc = jobs[n].rc;
        for (uint32_t j = 0; j < n; ++j) {
            if (rc == EFS_OK && !*moved) {
                rc = jobs[j].rc;
                t_miss = jobs[j].miss;
            }
            if ((rc == EFS_ERR_NOT_FOUND || rc == EFS_ERR_DECODE || rc == EFS_ERR_CHECKSUM || rc == EFS_ERR_IO) &&
                jobs[j].rc == rc) {
                /* Reclamation can overtake the fragment fetch, which then
                 * reports missing or undecodable fragments. Retry only
                 * after authority proves this particular mapping changed. */
                struct efs_chunk_entry current;
                int probe = shared_maps(ino, before.generation, jobs[j].ci, 1, &current);
                if (probe != EFS_OK)
                    rc = probe;
                else if (current.ino != jobs[j].map->ino ||
                         efs_chunk_read_key(&current) != efs_chunk_read_key(jobs[j].map)) {
                    *moved = 1;
                    rc = EFS_OK;
                }
            }
            if (jobs[j].ext)
                continue;
            if (rc == EFS_OK && !*moved) {
                uint64_t start = (uint64_t)jobs[j].ci * cs;
                uint64_t from = start < offset ? offset : start;
                uint64_t to = start + cs < offset + size ? start + cs : offset + size;
                memcpy(buf + (from - offset), jobs[j].chunk + (from - start), to - from);
            }
            efs_buf_free(jobs[j].chunk, cs);
        }
        /* A data error and its probe come first: a replaced mapping retries. */
        if (with_attr && rc == EFS_OK && !*moved) {
            rc = attr_rc;
            checked = rc == EFS_OK;
        }
    }
    /* Read-ahead after this read's own fetches: a queued read-ahead stuck on a
     * silent member must not hold up the chunks the caller asked for. */
    for (uint32_t k = 0; rc == EFS_OK && !*moved && k < ahead; ++k) {
        struct chunk_get_job *job;
        if (!maps[count + k].ino || rdcache_hit(ino, first + count + k) ||
            !(job = calloc(1, sizeof(*job) + sizeof(*maps))))
            continue;
        struct efs_chunk_entry *copy = (struct efs_chunk_entry *)(job + 1);
        *copy = maps[count + k];
        *job = (struct chunk_get_job){.ino = ino, .ci = first + count + k, .owned = 1,
                                      .rc = EFS_ERR_IO, .map = copy, .chunk = efs_buf_alloc_prefetch(cs)};
        if (!job->chunk || get_pool_try_submit(job) != 0) {
            if (job->chunk)
                efs_buf_free(job->chunk, cs);
            free(job);
            break;
        }
    }
    free(maps);
    if (rc == EFS_OK && !*moved) {
        if (!checked)
            return EFS_ERR_PROTO; /* every completed round ran the check */
        *moved = shared_read_moved(&before, &after, offset, size);
        if (!*moved)
            *out_len = size;
    }
    return rc;
}

#define READ_SNAPSHOT_ROUNDS 4
int efs_client_read(efs_ino_t ino, uint64_t offset, size_t size, char *buf, size_t *out_len)
{
    EFS_METRIC_SCOPE(EM_READ);
    int asked = 0;
    int shared = ino == efs_client_strict_ino;
    READ_TIMED(ino);
    t_lost_since = 0;
    t_miss.good = 0;
    struct read_wait wait __attribute__((cleanup(read_wait_done))) =
        {.began = efs_client_read_began ? efs_client_read_began : efs_wait_now_ms()};
    for (unsigned round = 0; round < READ_SNAPSHOT_ROUNDS;) {
        timing.rounds++;
        if (efs_wait_cancelled())
            return EFS_ERR_BUSY;
        int moved = 0;
        int rc = shared ? shared_read_round(ino, offset, size, buf, out_len, &moved) :
                          client_read_run(ino, offset, size, buf, out_len, &moved, NULL);
        if (rc != EFS_OK) { /* a shared read out of its budget is EIO (D64), never EBUSY */
            if (read_unreached(&wait, &rc)) {
                *out_len = 0;
                continue;
            }
            return shared && rc == EFS_ERR_BUSY ? EFS_ERR_NO_QUORUM : rc;
        }
        if (moved) {
            *out_len = 0;
            round += moved != READ_CHANGED;
            continue;
        }
        efs_client_read_began = 0; /* an extent is read: a later one of this read() has its own 30 s */
        /* K187: a short answer ends at the cached size, which another client's write does not move. Ask once; the
         * repeat is not a round. */
        if (!shared && *out_len < size && !asked) {
            asked = 1;
            int grew = 0;
            /* A failed request keeps this answer, end of file included: no new error on a file nobody changed. */
            int size_rc = efs_client_size_catch_up(ino, offset + *out_len, &grew);
            if (size_rc != EFS_OK && ino == efs_client_strict_ino)
                return size_rc;
            if (size_rc == EFS_OK && grew) {
                *out_len = 0;
                continue;
            }
        }
        return EFS_OK;
    }
    /* Never a splice of two states: the reader retries. A shared read out of rounds is EIO as out of budget (D64):
     * EBUSY is no read() errno. */
    return shared ? EFS_ERR_NO_QUORUM : EFS_ERR_BUSY;
}

/* The FUSE descriptor path does not accept the K187 TTL's short/EOF
 * fallback. Each retry obtains its own owner view inside the same bound. */
int efs_client_read_open(efs_ino_t ino, uint64_t offset, size_t size,
                         char *buf, size_t *out_len)
{
    EFS_METRIC_SCOPE(EM_READ);
    if (!out_len || (!buf && size) ||
        (size && efs_write_extent_valid(offset, size, data_chunk_size()) != EFS_OK))
        return EFS_ERR_INVAL;
    *out_len = 0;
    if (!size)
        return EFS_OK;
    /* K236 shared mode reads the authoritative sparse windows, never a
     * retained mapping of another mount's earlier publication. */
    if (ino == efs_client_strict_ino)
        return efs_client_read(ino, offset, size, buf, out_len);
    READ_TIMED(ino);
    t_lost_since = 0;
    t_miss.good = 0;
    struct read_wait wait __attribute__((cleanup(read_wait_done))) =
        {.began = efs_client_read_began ? efs_client_read_began : efs_wait_now_ms()};
    for (unsigned round = 0; round < READ_SNAPSHOT_ROUNDS;) {
        timing.rounds++;
        if (efs_wait_cancelled()) /* K473: a round that never waits still ends; K410's watch sets it */
            return EFS_ERR_IO;
        struct efs_inode inode;
        int leased, moved = 0;
        if (efs_client_read_right)
            efs_client_read_right = 1;
        int rc = read_open_view(ino, offset, size, &inode, &leased);
        if (rc != EFS_OK) {
            if (read_unreached(&wait, &rc)) { /* K684 */
                *out_len = 0;
                continue;
            }
            return EFS_ERR_IO;
        }
        rc = client_read_run(ino, offset, size, buf, out_len, &moved,
                             leased ? NULL : &inode);
        /* K668: a kept mapping may name fragments the servers have moved since: ask once, and only then fail. Both
         * rounds run under ll_read()'s one deadline, and client_read_run() starts no round after it. */
        if ((rc == EFS_ERR_NOT_FOUND || rc == EFS_ERR_DECODE || rc == EFS_ERR_CHECKSUM || rc == EFS_ERR_IO) &&
            efs_client_read_right == 2) {
            efs_client_read_right = 0;
            efs_client_map_opened(ino); /* the held mapping is asked for again, whatever the revision says */
            *out_len = 0;
            continue;
        }
        if (rc != EFS_OK && read_unreached(&wait, &rc)) {
            efs_client_read_right = 0; /* K668: ask for the mapping: a repair may have moved the chunk */
            efs_client_map_opened(ino);
            *out_len = 0;
            continue;
        }
        if (rc != EFS_OK)
            return rc == EFS_ERR_BUSY || rc == EFS_ERR_NET ? EFS_ERR_IO : rc;
        if (!moved) {
            efs_client_read_began = 0;
            return EFS_OK;
        }
        efs_client_read_right = 0; /* K668: a retry asks; a repeat from the same kept view could not move on */
        *out_len = 0;
        round += moved != READ_CHANGED;
    }
    return EFS_ERR_IO;
}
