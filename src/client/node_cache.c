#include "efs/settings.h"
#include "../common/parse_host_port.h"
#include "client_internal.h"
#include "efs/placement.h"
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/busy_pace.h"
#include "efs/rdma.h"
#include "efs/member_view.h"
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
#include <errno.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <pthread.h>
#include <poll.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>

/* Mark a peer down after this many consecutive failures. */
#define EFS_NODE_DOWN_FAILS 4
/* Skip connect attempts for this long (ms) while marked down.
 * When the timer expires, conn_get clears the streak and re-probes so a
 * restarted peer is picked up again without a client restart.
 * Keep this longer than a typical blackhole connect timeout so small-file
 * meta flushes are not stalled every few seconds by re-probes. */
#define EFS_NODE_DOWN_MS    30000
/* While a peer is in that cooldown, one detached thread per peer retries a
 * real exchange (connect and an answered protocol declaration) at most this
 * often and ends the cooldown when it succeeds. Callers never wait on it, so a blackholed peer still costs no
 * foreground connect timeout, but a restarted peer is used again within
 * about a second instead of after the rest of the 30 s (a create's fsync
 * returned EIO for that remainder whenever placement included the peer). */
#define EFS_NODE_PROBE_MS   1000
/* Bound of one checkout's connect + protocol declaration; a probe's real
 * exchange gets the same. */
#define EFS_NODE_ADMISSION_MS 5000

static int64_t monotonic_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + (int64_t)ts.tv_nsec / 1000000;
}

static int parse_host_port(const char *str, char *host, size_t host_len, uint16_t *port)
{
    return efs_parse_host_port(str, host, host_len, port);
}

static bool resolve_local(const char *host)
{
    char hostname[256];
    if (gethostname(hostname, sizeof(hostname)) != 0)
        hostname[0] = '\0';
    hostname[sizeof(hostname) - 1] = '\0';

    if (strcmp(host, "localhost") == 0 || strcmp(host, "127.0.0.1") == 0 ||
        strcmp(host, "::1") == 0 || strcmp(host, hostname) == 0)
        return true;

    struct hostent *he = gethostbyname(host);
    if (he) {
        struct in_addr **addr_list = (struct in_addr **)he->h_addr_list;
        for (int i = 0; addr_list[i] != NULL; i++) {
            char ip[INET_ADDRSTRLEN];
            inet_ntop(AF_INET, addr_list[i], ip, sizeof(ip));
            if (strcmp(ip, "127.0.0.1") == 0)
                return true;
        }
    }
    return false;
}

static int conn_pool_inited;

static int pool_size(void)
{
    int n = g_client.conn_pool_size;
    if (n < 1)
        n = EFS_CLIENT_CONNS_PER_NODE;
    if (n > EFS_CLIENT_CONNS_PER_NODE)
        n = EFS_CLIENT_CONNS_PER_NODE;
    return n;
}

/* The timed waits of this file's conditions are on the monotonic clock: on the
 * wall clock a step back stretches one. */
static void cv_init_monotonic(pthread_cond_t *cv)
{
    pthread_condattr_t attr; /* on a realtime condition the deadline would read as past: fail closed */
    if (pthread_condattr_init(&attr) || pthread_condattr_setclock(&attr, CLOCK_MONOTONIC) ||
        pthread_cond_init(cv, &attr))
        abort();
    pthread_condattr_destroy(&attr);
}

void efs_client_conn_init(void)
{
    /* 64, built in (A8; was EFS_CLIENT_CONNS_PER_NODE): a test that needs
     * another pool sets g_client.conn_pool_size after this call. It was 16 when EFS_SERVER_MAX_CONNS was 512 (9 clients
     * × 256 × 4 nodes overflowed accept()); the server cap is 4096 now,
     * and 13 clients × 64 is 832 conns per server. Every checkout holds
     * one conn for the whole RPC, a PUT holds three, so 400 ecopy
     * threads on 16 conns queued metadata RPCs behind chunk PUTs for the
     * full 5 s checkout timeout (Sep 30 2026). Slots connect lazily; one
     * RDMA conn pins 4 × 88 KiB + 32 × 84 KiB ≈ 3.0 MB on each end. */
    g_client.conn_pool_size = 64;

    for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
        for (int s = 0; s < EFS_CLIENT_CONNS_PER_NODE; s++) {
            /* A checkout owns this slot. Destroying it here frees the
             * object while the owner still sends, then a new wrap can
             * recycle the same fd number under a live dest_qpn. */
            if (conn_pool_inited && g_client.conn_busy[i][s])
                continue;
            g_client.conn_wait[i][s] = 0;
            /* First init: BSS zeros are NULL — do not destroy. */
            if (conn_pool_inited && g_client.conn[i][s])
                efs_conn_destroy(g_client.conn[i][s]);
            g_client.conn[i][s] = NULL;
            g_client.conn_busy[i][s] = 0;
        }
        g_client.node_fail_streak[i] = 0;
        g_client.node_down_until_ms[i] = 0;
        g_client.node_noaccept[i] = 0;
        g_client.node_reply_ms[i] = 0;
        g_client.node_probe_fd[i] = -1;
        g_client.node_exch_busy[i] = 0;
        g_client.node_exch_end_ms[i] = 0;
        if (!conn_pool_inited) {
            pthread_mutex_init(&g_client.conn_lock[i], NULL);
            cv_init_monotonic(&g_client.conn_cv[i]);
        }
    }
    __atomic_store_n(&g_client.node_probe_stop, 0, __ATOMIC_SEQ_CST);
    conn_pool_inited = 1;
}

/* F1: a pool never shrank, so one stall kept every connection it opened,
 * and each holds a server connection thread with its stack and request
 * buffers (efsd RSS stepped up with them and stayed). An idle connection
 * has no owner and last_ok_ms is its last completed send or receive:
 * close it after EFS_CLIENT_CONN_IDLE_MS, scanning at most once a second
 * per node. Checkout takes the lowest free slot, so the slots a burst
 * added go idle first. The last conn of a member stays. conn_lock[idx] held. */
#define EFS_CLIENT_CONN_IDLE_MS 30000

static int64_t conn_reaped_ms[EFS_MAX_NODES];

static void conn_reap_idle_locked(int idx, int64_t now)
{
    if (now - conn_reaped_ms[idx] < 1000)
        return;
    conn_reaped_ms[idx] = now;
    int n = pool_size(), held = 0;
    for (int s = 0; s < n; s++)
        held += g_client.conn[idx][s] != NULL;
    /* K387 (K502): a member that refused a dial gets back what this mount is not using: idle after one probe's pace. */
    int64_t idle = g_client.node_noaccept[idx] == NOACCEPT_FULL ? EFS_NODE_PROBE_MS : EFS_CLIENT_CONN_IDLE_MS;
    for (int s = 0; s < n; s++) {
        struct efs_conn *c = g_client.conn[idx][s];
        if (!c || g_client.conn_busy[idx][s] || !c->last_ok_ms ||
            now - c->last_ok_ms <= idle)
            continue;
        if (held == 1)
            break; /* K387: the last one stays: a member may be at its limit before this mount knows it */
        held--;
        efs_conn_destroy(c);
        g_client.conn[idx][s] = NULL;
    }
}

static int slot_for_conn(uint32_t idx, struct efs_conn *conn)
{
    int n = pool_size();
    for (int s = 0; s < n; s++) {
        if (g_client.conn[idx][s] == conn)
            return s;
    }
    return -1;
}

/* Map placement / protocol node id → index in g_client.nodes[]. */
static int node_index_for_id(efs_node_id_t node_id)
{
    if (node_id == 0)
        return -1;
    /* K33: the live view appends rows and then publishes the count with
     * release order (efs_member_view_publish); rows below it never change. */
    uint32_t n = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    for (uint32_t i = 0; i < n; i++) {
        if (g_client.nodes[i].id == node_id)
            return (int)i;
    }
    return -1;
}

/* K33 live client view (efs/member_view.h): the mount installs the committed
 * record it mounted with; one thread asks a member for its record every
 * EFS_VIEW_POLL_MS (rotating over the members) and installs a later
 * revision. A request for a node id the table lacks (a chunk another client
 * wrote on an added member) wakes it and waits up to EFS_VIEW_AWAIT_MS for
 * a round that asks every member. Peer connections to added members then
 * open on demand through the ordinary pool (TCP, RDMA upgrade). */
#define EFS_VIEW_POLL_MS   1000 /* built in (A8); test hook below */
/* Test hook (A8): tests/test_member_view.c polls every 100 ms. */
unsigned efs_client_view_poll_ms = EFS_VIEW_POLL_MS;
#define EFS_VIEW_AWAIT_MS  2000
#define EFS_VIEW_MISS_MS   1000
#define EFS_VIEW_REFUSE_LOG_MS 30000

static struct {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    struct efs_membership cur; /* the installed record */
    int have, running, stop, kick;
    uint64_t rounds;           /* completed poll rounds */
    uint32_t next;             /* rotating member index */
    int poll_ms;
    int64_t miss_until[EFS_MAX_NODES + 1];
    int last_refusal;
    efs_node_id_t last_refusal_node;
    int64_t last_refusal_ms;
    uint64_t installs, refusals;
    pthread_t th;
} g_view = {.mu = PTHREAD_MUTEX_INITIALIZER};
__attribute__((constructor)) static void view_cv_init(void)
{
    cv_init_monotonic(&g_view.cv);
}

/* K398: one member answering as another cluster is that member's trouble (a reused address): its connection is
 * refused and it counts as unreachable. Answers so from so many that the rest cannot make a majority (six to three:
 * three) are a re-format: the mount is fenced. */
static void member_declared(int idx, int rc) /* idx: the node table's slot */
{
    static uint8_t foreign[EFS_MAX_NODES];
    if (idx < 0 || idx >= EFS_MAX_NODES || (rc != EFS_OK && rc != EFS_ERR_FOREIGN))
        return;
    __atomic_store_n(&foreign[idx], rc == EFS_ERR_FOREIGN, __ATOMIC_RELEASE);
    if (rc == EFS_OK)
        return;
    uint32_t count = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE), n = 0;
    for (uint32_t i = 0; i < count; i++)
        n += __atomic_load_n(&foreign[i], __ATOMIC_ACQUIRE);
    if (n > (count - 1) / 2) /* the others cannot be a majority of the view: the old cluster cannot commit */
        efs_client_cluster_replaced(n, count);
}

static __thread int view_thread_self;

static int view_reply(int fd, struct efs_conn *c, struct efs_membership *out)
{
    uint8_t type = 0;
    void *payload = NULL;
    uint32_t len = 0;
    int rc;
    if (c)
        rc = efs_conn_send_msg(c, EFS_MSG_MEMBERSHIP_READ, NULL, 0) == 0 &&
             efs_conn_recv_msg(c, &type, &payload, &len) == 0;
    else
        rc = efs_send_msg(fd, EFS_MSG_MEMBERSHIP_READ, NULL, 0) == 0 &&
             efs_recv_msg(fd, &type, &payload, &len) == 0;
    if (!rc) {
        free(payload);
        return EFS_ERR_NET;
    }
    rc = type == EFS_MSG_MEMBERSHIP_READ_REPLY ? efs_member_view_parse_reply(payload, len, out)
                                               : EFS_ERR_PROTO;
    free(payload);
    return rc;
}

static void view_note_local(uint32_t from, uint32_t to)
{
    if (g_client.local_node_id)
        return;
    for (uint32_t i = from; i < to; i++)
        if (resolve_local(g_client.nodes[i].addr)) {
            g_client.local_node_id = g_client.nodes[i].id;
            return;
        }
}

uint32_t efs_client_view_revision(void)
{
    pthread_mutex_lock(&g_view.mu);
    uint32_t r = g_view.have ? efs_member_view_revision(&g_view.cur) : 0;
    pthread_mutex_unlock(&g_view.mu);
    return r;
}

void efs_client_view_counters(uint64_t *installs, uint64_t *refusals)
{
    pthread_mutex_lock(&g_view.mu);
    if (installs)
        *installs = g_view.installs;
    if (refusals)
        *refusals = g_view.refusals;
    pthread_mutex_unlock(&g_view.mu);
}

int efs_client_view_mount(void)
{
    char err[256] = "";
    int last = EFS_ERR_NET;
    for (int attempt = 0; attempt < 40; attempt++) {
        /* K414: under the boot bound, no attempt starts past it (the caller's deadline is set on the thread). */
        if (efs_net_deadline_ms() && efs_net_remaining_ms(INT_MAX) == 0)
            break;
        uint32_t n = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
        int mismatch = EFS_OK;
        for (uint32_t i = 0; i < n; i++) {
            struct efs_membership m;
            /* K449: a member marked at the protocol check is asked only if no other one gives the record. */
            if (attempt == 0 && efs_client_node_is_down(g_client.nodes[i].id))
                continue;
            int fd = efs_connect_tcp(g_client.nodes[i].addr, g_client.nodes[i].port);
            if (fd < 0)
                continue;
            /* Start-up: a member that took the connection and stays silent gets the declaration
             * wait of protocol_check (3 s), not the reply wait. */
            efs_set_recv_timeout(fd, 3000);
            efs_set_send_timeout(fd, 3000);
            int drc = efs_fd_declare(fd);
            if (drc != EFS_OK) {
                fprintf(stderr, "membership view: node %u refused or did not answer the protocol "
                        "%u declaration (rc=%d)\n", g_client.nodes[i].id, EFS_PROTOCOL_VERSION, drc);
                close(fd);
                continue;
            }
            efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);
            efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
            last = view_reply(fd, NULL, &m);
            close(fd);
            if (last != EFS_OK)
                continue;
            pthread_mutex_lock(&g_client.lock);
            uint32_t old = g_client.node_count;
            last = efs_member_view_publish(g_client.nodes, &g_client.node_count, &m, err,
                                           sizeof(err));
            uint32_t now = g_client.node_count;
            pthread_mutex_unlock(&g_client.lock);
            if (last != EFS_OK) {
                /* K398: an address of ours may now serve a re-formed cluster: ask the next member. */
                fprintf(stderr, "membership view: the node table does not match the committed record of "
                        "node %u (cluster %016llx): %s\n", g_client.nodes[i].id,
                        (unsigned long long)m.cluster, err);
                mismatch = last;
                continue;
            }
            view_note_local(old, now);
            pthread_mutex_lock(&g_view.mu);
            g_view.cur = m;
            g_view.have = 1;
            pthread_mutex_unlock(&g_view.mu);
            efs_declare_mounted(m.cluster);
            printf("membership view: revision %u, %u members, cluster %016llx (from node %u)\n",
                   efs_member_view_revision(&m), m.count, (unsigned long long)m.cluster,
                   g_client.nodes[i].id);
            return EFS_OK;
        }
        if (mismatch != EFS_OK && attempt) { /* attempt 0 passed over members marked down */
            fprintf(stderr, "membership view: refused to mount: no member's record matches the node table\n");
            return mismatch;
        }
        int pause = efs_net_deadline_ms() ? efs_net_remaining_ms(250) : 250;
        if (pause <= 0)
            break;
        usleep((useconds_t)pause * 1000);
    }
    fprintf(stderr, "membership view: no member returned the committed membership record "
            "(rc=%d)\n", last);
    return last;
}

/* g_view.mu held. Log a refusal once per (verdict, node) and then at most
 * every EFS_VIEW_REFUSE_LOG_MS. */
static void view_refused_locked(int verdict, efs_node_id_t from, const struct efs_membership *m,
                                const char *detail)
{
    int64_t now = monotonic_ms();
    g_view.refusals++;
    if (verdict == g_view.last_refusal && from == g_view.last_refusal_node &&
        now - g_view.last_refusal_ms < EFS_VIEW_REFUSE_LOG_MS)
        return;
    g_view.last_refusal = verdict;
    g_view.last_refusal_node = from;
    g_view.last_refusal_ms = now;
    fprintf(stderr, "membership view: refused the record from node %u: %s (its revision %u, "
            "%u members, cluster %016llx; installed revision %u, %u members, cluster %016llx)"
            "%s%s\n", from, efs_view_verdict_name(verdict), efs_member_view_revision(m),
            m->count, (unsigned long long)m->cluster, efs_member_view_revision(&g_view.cur),
            g_view.cur.count, (unsigned long long)g_view.cur.cluster, detail ? ": " : "",
            detail ? detail : "");
}

/* Judge one member's record and install it when it is a later revision.
 * 1 installed, 0 otherwise. Only the view thread installs after the mount,
 * so g_view.cur cannot change between the judgement and the install. The
 * table is extended without g_client.lock: rows below the old count are not
 * written and the count is published last (a FUSE thread that holds the
 * lock and waits in view_await would otherwise stall the install). */
static int view_consider(efs_node_id_t from, const struct efs_membership *m)
{
    char err[256] = "";
    pthread_mutex_lock(&g_view.mu);
    int verdict = efs_member_view_judge(&g_view.cur, m);
    uint32_t r0 = efs_member_view_revision(&g_view.cur);
    if (verdict != EFS_VIEW_ADVANCE) {
        /* An older revision is a member that has not learned yet: expected
         * for a moment after a commit, so not a refusal. */
        if (verdict != EFS_VIEW_SAME && verdict != EFS_VIEW_OLDER)
            view_refused_locked(verdict, from, m, NULL);
        pthread_mutex_unlock(&g_view.mu);
        if (verdict == EFS_VIEW_OTHER_CLUSTER)
            member_declared(node_index_for_id(from), EFS_ERR_FOREIGN);
        return 0;
    }
    pthread_mutex_unlock(&g_view.mu);
    uint32_t old = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    int rc = efs_member_view_publish(g_client.nodes, &g_client.node_count, m, err, sizeof(err));
    uint32_t now = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    pthread_mutex_lock(&g_view.mu);
    if (rc != EFS_OK) {
        view_refused_locked(EFS_VIEW_DIVERGENT, from, m, err);
        pthread_mutex_unlock(&g_view.mu);
        return 0;
    }
    g_view.cur = *m;
    g_view.installs++;
    pthread_cond_broadcast(&g_view.cv);
    pthread_mutex_unlock(&g_view.mu);
    view_note_local(old, now);
    for (uint32_t i = old; i < now; i++)
        printf("membership view: revision %u -> %u from node %u: added member %u at %s:%u "
               "(%u members, no remount)\n", r0, efs_member_view_revision(m), from,
               g_client.nodes[i].id, g_client.nodes[i].addr, g_client.nodes[i].port, now);
    fflush(stdout);
    return 1;
}

/* One round: ask the next member (all members when all is set) until one
 * gives a later revision. */
static void view_round(int all)
{
    uint32_t n = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    for (uint32_t k = 0; k < n; k++) {
        uint32_t idx;
        pthread_mutex_lock(&g_view.mu);
        idx = g_view.next++ % n;
        pthread_mutex_unlock(&g_view.mu);
        efs_node_id_t id = g_client.nodes[idx].id;
        if (efs_client_node_is_down(id))
            continue;
        struct efs_conn *c = efs_client_conn_get(id);
        if (!c)
            continue;
        struct efs_membership m;
        int rc = view_reply(-1, c, &m);
        if (rc == EFS_ERR_NET || rc == EFS_ERR_PROTO || rc == EFS_ERR_DECODE)
            efs_client_conn_drop(id, c);
        else
            efs_client_conn_release(id, c);
        if (rc == EFS_OK) {
            if (view_consider(id, &m) || !all)
                return;
        } else if (rc != EFS_ERR_UNFORMED) {
            pthread_mutex_lock(&g_view.mu);
            if (rc == EFS_ERR_DECODE || rc == EFS_ERR_UNSUPPORTED)
                view_refused_locked(EFS_VIEW_INVALID, id, &g_view.cur, "undecodable reply");
            pthread_mutex_unlock(&g_view.mu);
        }
        if (!all)
            return;
    }
}

static void *view_thread(void *arg)
{
    (void)arg;
    view_thread_self = 1;
    pthread_mutex_lock(&g_view.mu);
    while (!g_view.stop) {
        if (!g_view.kick) {
            struct timespec ts;
            clock_gettime(CLOCK_MONOTONIC, &ts);
            ts.tv_sec += g_view.poll_ms / 1000;
            ts.tv_nsec += (long)(g_view.poll_ms % 1000) * 1000000;
            ts.tv_sec += ts.tv_nsec / 1000000000;
            ts.tv_nsec %= 1000000000;
            pthread_cond_timedwait(&g_view.cv, &g_view.mu, &ts);
            if (g_view.stop)
                break;
        }
        int all = g_view.kick;
        g_view.kick = 0;
        pthread_mutex_unlock(&g_view.mu);
        view_round(all);
        pthread_mutex_lock(&g_view.mu);
        g_view.rounds++;
        pthread_cond_broadcast(&g_view.cv);
    }
    pthread_mutex_unlock(&g_view.mu);
    return NULL;
}

int efs_client_view_start(void)
{
    pthread_mutex_lock(&g_view.mu);
    if (!g_view.have || g_view.running) {
        pthread_mutex_unlock(&g_view.mu);
        return g_view.have ? EFS_OK : EFS_ERR_INVAL;
    }
    g_view.stop = 0;
    g_view.poll_ms = efs_client_view_poll_ms;
    if (pthread_create(&g_view.th, NULL, view_thread, NULL) != 0) {
        pthread_mutex_unlock(&g_view.mu);
        fprintf(stderr, "membership view: refresh thread not started; members added after "
                "this mount are used only after a remount\n");
        return EFS_ERR_NOMEM;
    }
    g_view.running = 1;
    pthread_mutex_unlock(&g_view.mu);
    return EFS_OK;
}

void efs_client_view_stop(void)
{
    pthread_mutex_lock(&g_view.mu);
    if (!g_view.running) {
        pthread_mutex_unlock(&g_view.mu);
        return;
    }
    g_view.stop = 1;
    pthread_cond_broadcast(&g_view.cv);
    pthread_mutex_unlock(&g_view.mu);
    pthread_join(g_view.th, NULL);
    pthread_mutex_lock(&g_view.mu);
    g_view.running = 0;
    pthread_cond_broadcast(&g_view.cv);
    pthread_mutex_unlock(&g_view.mu);
}

/* A node id the table lacks: wake the view thread and wait (bounded by the
 * caller's RPC deadline) for a round over every member that started after
 * this call. 1 when the id is a member now. */
static int view_await(efs_node_id_t id)
{
    if (id == 0 || id > EFS_MAX_NODES || view_thread_self)
        return 0;
    int64_t now = monotonic_ms(), end = now + EFS_VIEW_AWAIT_MS;
    uint64_t outer = efs_client_rpc_deadline_ms();
    if (outer && (int64_t)outer < end)
        end = (int64_t)outer;
    pthread_mutex_lock(&g_view.mu);
    if (!g_view.running || g_view.stop || now < g_view.miss_until[id]) {
        pthread_mutex_unlock(&g_view.mu);
        return 0;
    }
    uint64_t want = g_view.rounds + 2;
    g_view.kick = 1;
    pthread_cond_broadcast(&g_view.cv);
    int found = 0;
    while (!(found = node_index_for_id(id) >= 0) && g_view.running && !g_view.stop &&
           g_view.rounds < want && (now = monotonic_ms()) < end) {
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        int64_t w = end - now > 100 ? 100 : end - now;
        ts.tv_nsec += (long)w * 1000000;
        ts.tv_sec += ts.tv_nsec / 1000000000;
        ts.tv_nsec %= 1000000000;
        pthread_cond_timedwait(&g_view.cv, &g_view.mu, &ts);
    }
    if (!found)
        g_view.miss_until[id] = monotonic_ms() + EFS_VIEW_MISS_MS;
    pthread_mutex_unlock(&g_view.mu);
    return found;
}

static int node_index_or_await(efs_node_id_t id)
{
    int idx = node_index_for_id(id);
    if (idx < 0 && view_await(id))
        idx = node_index_for_id(id);
    return idx;
}

void efs_client_node_note_reply(efs_node_id_t node_id)
{
    int idx = node_index_for_id(node_id);
    if (idx >= 0) {
        __atomic_store_n(&g_client.node_reply_ms[idx], monotonic_ms(), __ATOMIC_RELAXED);
        __atomic_store_n(&g_client.node_noconn[idx], 0, __ATOMIC_RELAXED); /* K550: a reply ends the connect mark */
    }
}

void efs_client_node_note_ok(efs_node_id_t node_id)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0)
        return;
    efs_client_node_note_reply(node_id);
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    g_client.node_fail_streak[idx] = 0;
    g_client.node_down_until_ms[idx] = 0;
    if (g_client.node_mute[idx]) { /* K387: a reply ends the silence a waiter waits on: wake it */
        g_client.node_mute[idx] = 0;
        pthread_cond_broadcast(&g_client.conn_cv[idx]);
    }
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

static void node_probe_maybe_start(int idx, int64_t now);

/* K387, under conn_lock[idx]: a connect was refused since the member was last seen silent (it is gone, not slow);
 * probe verdicts so far. */
static int node_refused[EFS_MAX_NODES];
static uint32_t probe_verdicts[EFS_MAX_NODES];

/* K106: members whose protocol declaration stayed unanswered for the whole local bound during the
 * current PUT on this thread (a stopped process: its kernel accepts). The PUT's fragments run on the
 * one thread that calls efs_client_put_fragments_parallel (put_fragments_parallel_once creates no
 * thread), so the mark is thread-local; that function clears it on entry and on every return. Not a
 * process-wide verdict: another thread's operation never sees it. */
static __thread efs_node_id_t op_silent[EFS_NUM_FRAGMENTS + 1];
static __thread int op_silent_n;

void efs_client_op_silent_mark(efs_node_id_t node_id)
{
    if (efs_client_op_silent(node_id) || op_silent_n >= (int)(sizeof(op_silent) / sizeof(op_silent[0])))
        return;
    op_silent[op_silent_n++] = node_id;
}

int efs_client_op_silent(efs_node_id_t node_id)
{
    for (int i = 0; i < op_silent_n; i++)
        if (op_silent[i] == node_id)
            return 1;
    return 0;
}

void efs_client_op_silent_clear(void) { op_silent_n = 0; }

int efs_client_node_is_down(efs_node_id_t node_id)
{
    int idx = node_index_or_await(node_id);
    if (idx < 0)
        return 1;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int64_t now = monotonic_ms();
    int down = g_client.node_down_until_ms[idx] > now;
    /* K35: PUT placement asks here and never checks out a connection to a
     * peer in cooldown, so the reprobe must start here too, or a returned
     * peer took no fragment for the rest of the 30 s (degraded stripes). */
    if (down)
        node_probe_maybe_start(idx, now);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    return down;
}

void efs_client_nodes_force_reprobe(void)
{
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
        pthread_mutex_lock(&g_client.conn_lock[i]);
        g_client.node_fail_streak[i] = 0;
        g_client.node_down_until_ms[i] = 0;
        pthread_mutex_unlock(&g_client.conn_lock[i]);
    }
}

void efs_client_node_note_fail(efs_node_id_t node_id)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0)
        return;
    int64_t now = monotonic_ms();
    uint64_t deadline = efs_client_rpc_deadline_ms();
    if (deadline && now >= (int64_t)deadline)
        return; /* send/receive cancellation is not a peer-health verdict */
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    now = monotonic_ms();
    if (deadline && now >= (int64_t)deadline) {
        pthread_mutex_unlock(&g_client.conn_lock[idx]);
        return;
    }
    /* Already in cooldown: do not refresh. Active PUTs would otherwise
     * keep pushing down_until forward forever and never re-probe. */
    if (g_client.node_down_until_ms[idx] > now) {
        pthread_mutex_unlock(&g_client.conn_lock[idx]);
        return;
    }
    if (g_client.node_fail_streak[idx] < 1000)
        g_client.node_fail_streak[idx]++;
    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS)
        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

/* K106, conn_lock[idx] held, the member found silent: end the wait on slot s's socket. A reply already
 * queued is not cut: its owner reads it and the conn stays usable. */
static int node_cut_slot_locked(int idx, int s, int fd)
{
    struct pollfd rp = {.fd = fd, .events = POLLIN};
    if (poll(&rp, 1, 0) > 0 && (rp.revents & POLLIN))
        return 0;
    shutdown(fd, SHUT_RDWR);
    g_client.conn_wait[idx][s] = CONN_WAIT_CUT;
    return 1;
}

/* K106, conn_lock[idx] held: TCP accepted and the declaration unanswered for the whole local bound (a waiter's
 * exchange or a dial). The member is down at once, the dials still inside their declaration end (a new one would be
 * refused; *dials counts them), so do the replay-safe waits for its replies (*waits), and a probe holds the mark while
 * the member stays silent. Returns 1 when the member was not marked before. */
static int node_mark_silent_locked(int idx, int64_t now, int *dials, int *waits)
{
    int newly = g_client.node_down_until_ms[idx] <= now;
    g_client.node_fail_streak[idx] = EFS_NODE_DOWN_FAILS;
    g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
    int n = pool_size();
    for (int s = 0; s < n; s++)
        if (g_client.conn_dial_fd[idx][s])
            *dials += node_cut_slot_locked(idx, s, g_client.conn_dial_fd[idx][s] - 1);
        else if (g_client.conn_wait[idx][s] == 1 && g_client.conn[idx][s])
            *waits += node_cut_slot_locked(idx, s, g_client.conn[idx][s]->fd);
    node_probe_maybe_start(idx, now);
    return newly;
}

/* K449: the mount's protocol check gave this member a whole declaration bound on an open socket: the one silent
 * verdict every later dial uses. The probe clears it when the member answers. */
void efs_client_node_mark_mute(efs_node_id_t node_id)
{
    int idx = node_index_for_id(node_id), dials = 0, waits = 0;
    if (idx < 0)
        return;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    g_client.node_mute[idx] = 1;
    node_mark_silent_locked(idx, monotonic_ms(), &dials, &waits);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    fprintf(stderr, "node-dial-silent: node=%u marked down at mount\n", node_id);
}

enum { NODE_EX_FAILED = 0, NODE_EX_ANSWERED = 1, NODE_EX_SILENT = 2, NODE_EX_REFUSED = 3 };

/* K106: a reply already readable at the bound means the member answered and this client was late to read it (a
 * client stalled past its own bound), not that the member is silent. */
static int node_reply_queued(int fd)
{
    struct pollfd p = {.fd = fd, .events = POLLIN};
    return poll(&p, 1, 0) > 0 && (p.revents & POLLIN);
}

/* K387: the member answered, refused or went silent: it is not at its connection cap (any more) */
static void node_full_ended_locked(int idx) /* conn_lock[idx] held */
{
    if (g_client.node_noaccept[idx] != NOACCEPT_FULL)
        return;
    fprintf(stderr, "node-full-ended: node=%u\n", (unsigned)g_client.nodes[idx].id);
    g_client.node_noaccept[idx] = 0;
}

/* K387: at its connection cap AND this mount holds no conn to it: the only state in which a full member is no use.
 * Through a held conn, busy or free, it takes fragments and answers reads. conn_lock[idx] held. */
static int node_full_unheld_locked(int idx)
{
    if (g_client.node_noaccept[idx] != NOACCEPT_FULL)
        return 0;
    for (int s = 0, n = pool_size(); s < n; s++)
        if (g_client.conn[idx][s])
            return 0;
    return 1;
}

/* K387: node_full_unheld_locked for a caller outside: may the member be used at all now? */
int efs_client_node_full_unheld(efs_node_id_t node_id)
{
    int idx = node_index_or_await(node_id);
    if (idx < 0)
        return 0;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int unheld = node_full_unheld_locked(idx);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    return unheld;
}

/* One real exchange with a peer: connect and have the protocol declaration
 * answered, the proof a checkout needs. A stopped process's kernel accepts
 * TCP and answers nothing, so a bare connect proves nothing. Bounded by the
 * caller's deadline and EFS_NODE_ADMISSION_MS. bg (the probe thread) also
 * registers the descriptor so shutdown can cut the wait short. Returns
 * NODE_EX_ANSWERED; NODE_EX_SILENT when TCP was accepted and the declaration
 * stayed unanswered for the whole local bound (the only verdict that marks the
 * peer mute: the caller's own deadline, a reset, a refusal or a local failure
 * say nothing about the peer's silence). NODE_EX_REFUSED identifies this
 * probe's ECONNREFUSED. Other failures return NODE_EX_FAILED.
 * A member already marked mute stays silent also when the connect runs out its
 * own bound: a stopped process's listen backlog fills and its kernel drops the
 * SYN. */
static int node_exchange(const char *host, uint16_t port, int idx, int bg)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t end = (uint64_t)monotonic_ms() + EFS_NODE_ADMISSION_MS;
    int local_bound = !(previous && previous < end);
    if (!local_bound)
        end = previous;
    efs_client_rpc_set_deadline_ms(end);
    int ok = 0, silent = 0, unconnected = 0;
    int64_t from = monotonic_ms();
    int fd = efs_connect_tcp(host, port);
    int refused = fd < 0 && errno == ECONNREFUSED;
    if (fd < 0)
        unconnected = local_bound && errno == ETIMEDOUT &&
                      monotonic_ms() - from >= EFS_CONNECT_TIMEOUT_SEC * 1000;
    if (fd >= 0) {
        efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);
        efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
        struct efs_conn *nc = efs_conn_wrap_tcp(fd, 0);
        if (!nc) {
            close(fd);
        } else {
            int stopped = bg && __atomic_load_n(&g_client.node_probe_stop, __ATOMIC_SEQ_CST);
            if (bg && !stopped) {
                pthread_mutex_lock(&g_client.conn_lock[idx]);
                g_client.node_probe_fd[idx] = fd;
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                /* shutdown sets the flag before it walks the registrations */
                stopped = __atomic_load_n(&g_client.node_probe_stop, __ATOMIC_SEQ_CST);
            }
            if (!stopped) {
                int prc = efs_conn_declare(nc);
                member_declared(idx, prc);
                ok = prc == EFS_OK;
                silent = !ok && local_bound && efs_net_remaining_ms(INT_MAX) == 0 && !node_reply_queued(fd);
            }
            if (bg) {
                pthread_mutex_lock(&g_client.conn_lock[idx]);
                g_client.node_probe_fd[idx] = -1;
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
            }
            efs_conn_destroy(nc);
        }
    }
    efs_client_rpc_set_deadline_ms(previous);
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    if (unconnected && g_client.node_mute[idx] && g_client.node_down_until_ms[idx] > 0)
        silent = 1;
    if (ok || refused)
        __atomic_store_n(&g_client.node_noconn[idx], 0, __ATOMIC_RELAXED);
    else if (unconnected && !silent && g_client.node_noaccept[idx] != NOACCEPT_FULL &&
             !NODE_ANSWERED_SINCE(idx, monotonic_ms() - EFS_NODE_ADMISSION_MS))
        if (!__atomic_load_n(&g_client.node_noconn[idx], __ATOMIC_RELAXED)) { /* K550: each mark its own number */
            static int marks;
            __atomic_store_n(&g_client.node_noconn[idx], __atomic_add_fetch(&marks, 1, __ATOMIC_RELAXED),
                             __ATOMIC_RELAXED);
        }
    if (ok) {
        node_full_ended_locked(idx);
        g_client.node_mute[idx] = g_client.node_noaccept[idx] = 0;
    } else {
        if (silent)
            g_client.node_mute[idx] = 1;
        if (silent || refused)
            node_full_ended_locked(idx); /* gone or silent, not full */
        /* K387: a probe that connected and was closed: a state that lasts is said once a minute, whatever
         * closes the dials. A line only: no bound on the state. */
        if (bg && fd >= 0 && !silent && g_client.node_noaccept[idx] == NOACCEPT_FULL) {
            int64_t at = monotonic_ms();
            g_client.node_full_probes[idx]++;
            if (at - g_client.node_full_said_ms[idx] >= 60000) {
                g_client.node_full_said_ms[idx] = at;
                fprintf(stderr, "node-full: node=%u still after %lld s, %u probes closed or reset\n",
                        (unsigned)g_client.nodes[idx].id,
                        (long long)((at - g_client.node_full_since_ms[idx]) / 1000),
                        g_client.node_full_probes[idx]);
            }
        }
    }
    if (ok || silent)
        node_refused[idx] = 0;
    else if (refused)
        node_refused[idx] = 1;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    return ok ? NODE_EX_ANSWERED : silent ? NODE_EX_SILENT :
           refused ? NODE_EX_REFUSED : NODE_EX_FAILED;
}

/* A marked peer is probed here, by the caller, only when it was not last
 * seen mute: one that refuses or answers does so in milliseconds, and a
 * restart inside the cooldown must be used at once (K35, K39). A mute one
 * (SIGSTOP, a hung host) would cost every caller the whole declaration
 * wait, which is what the mark exists to avoid; the background probe, started
 * here, clears its mark when the declaration is answered and holds it while
 * it is not. */
int efs_client_node_reprobe(efs_node_id_t node_id)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0)
        return 0;
    char host[64] = {0};
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int64_t now = monotonic_ms();
    int down = g_client.node_down_until_ms[idx] > now;
    int mute = g_client.node_mute[idx];
    uint16_t port = g_client.nodes[idx].port;
    strncpy(host, g_client.nodes[idx].addr, sizeof(host) - 1);
    if (down && mute)
        node_probe_maybe_start(idx, now);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    if (!down)
        return 1;
    if (mute || node_exchange(host, port, idx, 0) != NODE_EX_ANSWERED)
        return 0;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    g_client.node_down_until_ms[idx] = 0;
    g_client.node_fail_streak[idx] = 0;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    return 1;
}

struct node_probe {
    int idx;
    char host[64];
    uint16_t port;
};

/* K387: see node_kept_probe. Set by the start; NULL until then. */
static int (*node_kept_hook)(int idx, int verdict);

static void *node_probe_run(void *arg)
{
    struct node_probe *p = arg;
    for (;;) {
        int verdict = node_exchange(p->host, p->port, p->idx, 1);
        pthread_mutex_lock(&g_client.conn_lock[p->idx]);
        probe_verdicts[p->idx]++;
        pthread_cond_broadcast(&g_client.conn_cv[p->idx]); /* K387: a waiter looks at each verdict */
        if (verdict == NODE_EX_ANSWERED && g_client.node_down_until_ms[p->idx] > 0) {
            /* The declaration was answered: let the next checkout make a real
             * connection. */
            g_client.node_down_until_ms[p->idx] = 0;
            g_client.node_fail_streak[p->idx] = 0;
        } else if (verdict == NODE_EX_SILENT && !__atomic_load_n(&g_client.node_probe_stop, __ATOMIC_SEQ_CST) &&
                   g_client.node_down_until_ms[p->idx] > 0) {
            /* Accepts TCP, answers nothing for the whole bound (SIGSTOP, a hung
             * host): still down, and asked again at once, so the mark cannot run
             * out while the member stays silent (K106). A silent verdict took a
             * whole connect or exchange bound, which paces this loop. Any other
             * failure (refused, a local one) is no evidence of silence and leaves
             * the mark to expire; a reply that cleared the mark ends the loop. */
            g_client.node_down_until_ms[p->idx] = monotonic_ms() + EFS_NODE_DOWN_MS;
            pthread_mutex_unlock(&g_client.conn_lock[p->idx]);
            continue;
        }
        if (node_kept_hook && node_kept_hook(p->idx, verdict))
            continue; /* unlocked */
        break; /* conn_lock held */
    }
    g_client.node_probe_inflight[p->idx] = 0;
    pthread_cond_broadcast(&g_client.conn_cv[p->idx]);
    pthread_mutex_unlock(&g_client.conn_lock[p->idx]);
    free(p);
    return NULL;
}

/* Shutdown: no probe starts again, a running one is cut short and waited
 * for, so none touches the locks destroyed after this. */
static void node_probes_stop(void)
{
    __atomic_store_n(&g_client.node_probe_stop, 1, __ATOMIC_SEQ_CST);
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
        pthread_mutex_lock(&g_client.conn_lock[i]);
        if (g_client.node_probe_fd[i] >= 0)
            shutdown(g_client.node_probe_fd[i], SHUT_RDWR);
        while (g_client.node_probe_inflight[i])
            pthread_cond_wait(&g_client.conn_cv[i], &g_client.conn_lock[i]);
        pthread_mutex_unlock(&g_client.conn_lock[i]);
    }
}

/* conn_lock[idx] held, peer in cooldown: start at most one background
 * reprobe per EFS_NODE_PROBE_MS. Best effort; a failed start just waits. */
static void node_probe_maybe_start(int idx, int64_t now)
{
    if (g_client.node_probe_inflight[idx] ||
        __atomic_load_n(&g_client.node_probe_stop, __ATOMIC_SEQ_CST) ||
        now < g_client.node_probe_after_ms[idx])
        return;
    struct node_probe *p = calloc(1, sizeof(*p));
    if (!p)
        return;
    p->idx = idx;
    p->port = g_client.nodes[idx].port;
    strncpy(p->host, g_client.nodes[idx].addr, sizeof(p->host) - 1);
    g_client.node_probe_after_ms[idx] = now + EFS_NODE_PROBE_MS;
    pthread_attr_t attr;
    pthread_t t;
    if (pthread_attr_init(&attr) != 0) {
        free(p);
        return;
    }
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    if (pthread_create(&t, &attr, node_probe_run, p) == 0)
        g_client.node_probe_inflight[idx] = 1;
    else
        free(p);
    pthread_attr_destroy(&attr);
}

struct efs_conn *efs_client_conn_get(efs_node_id_t node_id)
{
    int idx = node_index_or_await(node_id);
    if (idx < 0)
        return NULL;
    int n = pool_size();

    int64_t admission_end = monotonic_ms() + EFS_NODE_ADMISSION_MS;
    uint64_t outer = efs_client_rpc_deadline_ms();
    int caller_bound = outer && outer < (uint64_t)admission_end;
    if (caller_bound)
        admission_end = (int64_t)outer;
    int silent = 0; /* TCP accepted, declaration unanswered for the whole local bound */
    int whole = 0;  /* ... and this dial had that bound to itself: it marks the member */
    int waited = 0; /* this checkout queued for a pool slot, which spends the bound */
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int64_t now = monotonic_ms();
    if (g_client.node_down_until_ms[idx] > now) {
        node_probe_maybe_start(idx, now);
        pthread_mutex_unlock(&g_client.conn_lock[idx]);
        return NULL;
    }
    /* Cooldown expired — clear streak so a recovered peer gets a clean probe. */
    if (g_client.node_down_until_ms[idx] > 0) {
        g_client.node_down_until_ms[idx] = 0;
        g_client.node_fail_streak[idx] = 0;
    }
    conn_reap_idle_locked(idx, now);

    for (;;) {
        now = monotonic_ms();
        if (now >= admission_end) {
            pthread_mutex_unlock(&g_client.conn_lock[idx]);
            return NULL;
        }
        /* K106: while the member takes no new connection only a slot that holds one is free, unless none does */
        int noaccept = g_client.node_noaccept[idx], free_slot = -1, empty = -1, held = 0;
        for (int s = 0; s < n; s++) {
            held |= g_client.conn[idx][s] != NULL;
            if (g_client.conn_busy[idx][s])
                continue;
            if (noaccept && !g_client.conn[idx][s]) {
                if (empty < 0)
                    empty = s;
            } else if (free_slot < 0) {
                free_slot = s;
            }
        }
        if (noaccept) {
            node_probe_maybe_start(idx, now); /* its answered hello ends the state; one dial a second, for all */
            if (node_full_unheld_locked(idx)) {
                /* K387: the member takes no dial and there is nothing to queue for. Uncounted, never waited for:
                 * only a caller short of two members waits (efs_client_nodes_wait_answer). */
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                return NULL;
            }
            if (!held)
                free_slot = empty;
        }
        if (free_slot < 0) {
            waited = 1;
            /* Bounded wait: never hang a FUSE thread forever when the pool is
             * exhausted. After the deadline return a transient net error so the
             * caller backs off/retries instead of deadlocking the mount. */
            /* shortcut: 50 ms slices. They cover a lost wake: a signalled
             * waiter that is past its end returns without passing it on, and
             * node_probes_stop (shutdown) sleeps on this condition too. Both
             * need a fix before the slices can go. */
            struct timespec ts;
            clock_gettime(CLOCK_MONOTONIC, &ts);
            int64_t wait = admission_end - now;
            if (wait > 50) wait = 50;
            ts.tv_nsec += (long)wait * 1000000;
            ts.tv_sec += ts.tv_nsec / 1000000000;
            ts.tv_nsec %= 1000000000;
            int wrc = pthread_cond_timedwait(&g_client.conn_cv[idx],
                                             &g_client.conn_lock[idx], &ts);
            if ((wrc && wrc != ETIMEDOUT) || monotonic_ms() >= admission_end) {
                /* Silent until Sep 30 2026: 244 RPCs at exactly 5.0 s
                 * (and 10, 15) in one ecopy were this, not the network.
                 * Say so, rate-limited, with the pool size. */
                static int timeouts;
                int k = __sync_fetch_and_add(&timeouts, 1);

                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                if (k < 10 || (k % 100) == 0)
                    fprintf(stderr,
                            "efs: conn pool node=%u checkout deadline reached "
                            "(pool=%d per node; timeout #%d)\n",
                            (unsigned)node_id, n, k + 1);
                return NULL;
            }
            continue;
        }

        if (!g_client.conn[idx][free_slot]) {
            /* Connect outside the lock: a blackholed peer's connect timeout
             * must not stall every other checkout for this node. Reserve the
             * slot (busy, conn=NULL) so waiters block on the cond instead. */
            char host[64];
            uint16_t port = g_client.nodes[idx].port;
            strncpy(host, g_client.nodes[idx].addr, sizeof(host) - 1);
            host[sizeof(host) - 1] = '\0';
            g_client.conn_busy[idx][free_slot] = 1;
            pthread_mutex_unlock(&g_client.conn_lock[idx]);
            int passed = 0; /* this dial already redialed: the mark is older than its proof of life */

dial: ;
            /* The checkout limit includes DNS, TCP connect and optional
             * upgrade. Network helpers must not start fresh local budgets. */
            int64_t dial_from = monotonic_ms();
            uint64_t previous = efs_client_rpc_deadline_ms();
            efs_client_rpc_set_deadline_ms((uint64_t)admission_end);
            int fd = efs_connect_tcp(host, port);
            int refused_dial = fd < 0 && errno == ECONNREFUSED;
            int local_failure = fd < 0 &&
                (errno == ENOMEM || errno == ENOBUFS || errno == EAGAIN ||
                 errno == EMFILE || errno == ENFILE);
            struct efs_conn *nc = NULL;
            int closed = 0; /* K387: connected, then closed or reset before a reply byte */
            int redial = 0; /* the declaration was answered on a socket a silent mark had shut */
            if (fd >= 0) {
                efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);
                efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
                nc = efs_conn_wrap_tcp(fd, 0);
                if (!nc) {
                    local_failure = 1; /* wrapper allocation, not peer failure */
                    close(fd);
                }
                /* W125/W133: declare the protocol before anything else, the
                 * RDMA upgrade included (the server serves nothing before an
                 * accepted declaration); a server that does not accept it is
                 * never used. */
                if (nc) {
                    pthread_mutex_lock(&g_client.conn_lock[idx]);
                    /* K106: a verdict that landed during the connect refuses this dial as the gate above
                     * would (not the one redial below); one that lands during the declaration shuts the
                     * socket down. */
                    int cut = !passed && g_client.node_mute[idx] &&
                              g_client.node_down_until_ms[idx] > monotonic_ms();
                    if (!cut)
                        g_client.conn_dial_fd[idx][free_slot] = fd + 1;
                    pthread_mutex_unlock(&g_client.conn_lock[idx]);
                    int drc = cut ? EFS_ERR_NET : efs_conn_declare(nc);
                    member_declared(idx, drc);
                    pthread_mutex_lock(&g_client.conn_lock[idx]);
                    cut |= g_client.conn_wait[idx][free_slot] == CONN_WAIT_CUT;
                    g_client.conn_wait[idx][free_slot] = 0;
                    g_client.conn_dial_fd[idx][free_slot] = 0;
                    pthread_mutex_unlock(&g_client.conn_lock[idx]);
                    cut |= passed && drc != EFS_OK; /* an unanswered redial ends as cut */
                    if (drc != EFS_OK || cut) {
                        /* a verdict, or the local bound ran out (not the caller's); an answer is never silence */
                        redial = drc == EFS_OK;
                        silent = !redial && (cut || (!caller_bound && efs_net_remaining_ms(INT_MAX) == 0 &&
                                                     !node_reply_queued(fd)));
                        whole = silent && !cut && !waited;
                        closed = drc == EFS_ERR_NET && !cut && !silent && efs_fd_closed_unanswered(fd);
                        static int warned;
                        if (!cut && !closed && __sync_fetch_and_add(&warned, 1) < 5)
                            fprintf(stderr, "efs-fuse: node %u %s the protocol %u declaration (rc=%d)%s\n",
                                    node_id, drc == EFS_ERR_NET ? "did not answer" : "refused", EFS_PROTOCOL_VERSION, drc,
                                    drc == EFS_ERR_PROTO ? ": incompatible server" :
                                    drc == EFS_ERR_NET ? " (older daemon or down)" : "");
                        efs_conn_destroy(nc);
                        nc = NULL;
                    }
                }
                int urc;
                if (nc && efs_rdma_available() &&
                    (urc = efs_rdma_client_upgrade(nc)) != 0) {
                    if (urc == EFS_RDMA_UPGRADE_BROKEN ||
                        efs_rdma_transport() == EFS_TRANSPORT_RDMA) {
                        /* Strict mode, or a half-done upgrade: no TCP fallback. */
                        efs_conn_destroy(nc);
                        nc = NULL;
                    } else {
                        /* auto: this connection stays TCP; say so (bounded). */
                        static int noted;
                        if (__sync_fetch_and_add(&noted, 1) < 5)
                            fprintf(stderr, "efs-fuse: transport auto: RDMA upgrade to node %u "
                                    "failed; this connection uses tcp\n", node_id);
                    }
                }
            }
            efs_client_rpc_set_deadline_ms(previous);
            if (redial && !passed && monotonic_ms() < admission_end) {
                /* K106: that answer may be older than the mark, so the mark stands and no other
                 * checkout is let in; only the redial's own answered declaration clears it. */
                passed = 1;
                goto dial;
            }
            if (!nc) {
                pthread_mutex_lock(&g_client.conn_lock[idx]);
                g_client.conn_busy[idx][free_slot] = 0;
                now = monotonic_ms();
                /* Caller or local checkout expiry is cancellation, not a
                 * peer-health verdict. Count genuine failures within budget,
                 * and a peer that accepts TCP and leaves the declaration
                 * unanswered for the whole local bound (a stopped process:
                 * its kernel accepts) - that expiry is the peer's. */
                if (closed) { /* K387: no count, no mark */
                    if (g_client.node_noaccept[idx] != NOACCEPT_FULL) {
                        g_client.node_noaccept[idx] = NOACCEPT_FULL;
                        g_client.node_full_since_ms[idx] = g_client.node_full_said_ms[idx] = now;
                        g_client.node_full_probes[idx] = 0;
                        fprintf(stderr, "node-full: node=%u at its connection limit or restarting: a dial was closed or reset; not marked down\n",
                                (unsigned)node_id);
                    }
                    g_client.node_probe_after_ms[idx] = now + EFS_NODE_PROBE_MS;
                    pthread_cond_signal(&g_client.conn_cv[idx]);
                    continue; /* conn_lock held: a held conn to queue for, else NULL */
                }
                if ((fd < 0 && !local_failure) || silent)
                    node_full_ended_locked(idx); /* refused, no connect or silent: not a member at its cap */
                if (refused_dial)
                    node_refused[idx] = 1;
                if (silent) {
                    node_refused[idx] = 0;
                    g_client.node_mute[idx] = 1;
                    efs_client_op_silent_mark(node_id); /* K106: the rest of this PUT, even if the marks are cleared */
                }
                int newly = 0, dials = 0, waits = 0;
                if (silent && !redial && NODE_ANSWERED_SINCE(idx, dial_from)) {
                    if (!g_client.node_noaccept[idx])
                        g_client.node_noaccept[idx] = NOACCEPT_SILENT; /* K106: no mark and no count */
                } else if (whole) {
                    newly = node_mark_silent_locked(idx, now, &dials, &waits); /* K106: one is enough, as for a waiter */
                } else if (!local_failure && !redial && (now < admission_end || silent)) {
                    if (g_client.node_fail_streak[idx] < 1000)
                        g_client.node_fail_streak[idx]++;
                    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS &&
                        g_client.node_down_until_ms[idx] <= now) {
                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                        /* K106: marked by silence, the dials still waiting on the member end too: a new
                         * one would be refused, and these could only wait out their own bound. */
                        for (int s = 0; silent && s < n; s++)
                            if (g_client.conn_dial_fd[idx][s])
                                node_cut_slot_locked(idx, s, g_client.conn_dial_fd[idx][s] - 1);
                    }
                }
                pthread_cond_signal(&g_client.conn_cv[idx]);
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                if (newly || waits)
                    fprintf(stderr, "node-dial-silent: node=%u marked down, other dials ended=%d waits ended=%d\n",
                            (unsigned)node_id, dials, waits);
                return NULL;
            }

            pthread_mutex_lock(&g_client.conn_lock[idx]);
            /* We reserved this empty slot (busy=1, conn=NULL). Install
             * ours. Stealing a pointer another thread already returned
             * would double-checkout one QP (the old "keep existing" path). */
            if (monotonic_ms() >= admission_end) {
                efs_conn_destroy(nc);
                g_client.conn_busy[idx][free_slot] = 0;
                pthread_cond_signal(&g_client.conn_cv[idx]);
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                return NULL;
            }
            g_client.conn[idx][free_slot] = nc;
            g_client.conn_awaited[idx][free_slot] = 0;
            node_full_ended_locked(idx);
            node_refused[idx] = 0;
            g_client.node_mute[idx] = g_client.node_noaccept[idx] = 0;
            g_client.node_fail_streak[idx] = 0;
            g_client.node_down_until_ms[idx] = 0;
            efs_conn_bind_gen(nc, &g_client.conn_gen[idx][free_slot]);
            efs_conn_note_ok(nc);
            /* busy already set */
            pthread_mutex_unlock(&g_client.conn_lock[idx]);
            return nc;
        }

        struct efs_conn *c = g_client.conn[idx][free_slot];
        /* A conn that completed an RPC in the last second is not in
         * CLOSE-WAIT. The probe stays for one that sat idle. */
        if (c->last_ok_ms == 0 || now - c->last_ok_ms > 1000) {
            if (efs_conn_peer_closed(c)) {
                efs_conn_destroy(c);
                g_client.conn[idx][free_slot] = NULL;
                continue;
            }
            efs_conn_note_ok(c);
        }
        if (!c->use_gen)
            efs_conn_bind_gen(c, &g_client.conn_gen[idx][free_slot]);
        g_client.conn_busy[idx][free_slot] = 1;
        pthread_mutex_unlock(&g_client.conn_lock[idx]);
        return c;
    }
}

/* K497: a wait verdict shut this conn down, so its failed receive says nothing about the member's end of it. */
int efs_client_conn_was_cut(efs_node_id_t node_id, struct efs_conn *conn)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0 || !conn)
        return 0;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int s = slot_for_conn((uint32_t)idx, conn);
    int cut = s >= 0 && g_client.conn_wait[idx][s] == CONN_WAIT_CUT;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    return cut;
}

/* conn_wait: 0 no wait, 1 an owner waits for a reply, CONN_WAIT_CUT a verdict shut the conn down. */
void efs_client_conn_release(efs_node_id_t node_id, struct efs_conn *conn)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0 || !conn)
        return;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int s = slot_for_conn((uint32_t)idx, conn);
    if (s >= 0) {
        efs_conn_expect_reply(conn, 0, NULL, 0); /* K270: never pooled with a destination */
        g_client.conn_busy[idx][s] = 0;
        /* K538: every caller that waits and reads its reply ends here, so a member that answers is noted once
         * for all of them: a dial it leaves unanswered meanwhile does not mark it down. */
        if (g_client.conn_awaited[idx][s]) {
            efs_client_node_note_reply(g_client.nodes[idx].id);
            g_client.conn_awaited[idx][s] = 0;
        }
        if (g_client.conn_wait[idx][s] == CONN_WAIT_CUT) { /* shut down by a cut: never pooled again */
            efs_conn_destroy(conn);
            g_client.conn[idx][s] = NULL;
            g_client.conn_wait[idx][s] = 0;
        }
    }
    conn_reap_idle_locked(idx, monotonic_ms());
    pthread_cond_signal(&g_client.conn_cv[idx]);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

void efs_client_conn_invalidate_node(efs_node_id_t node_id)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0)
        return;
    int n = pool_size();
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    for (int s = 0; s < n && g_client.node_noaccept[idx] != NOACCEPT_FULL; s++) { /* K387: it could not be dialled again */
        if (g_client.conn_busy[idx][s])
            continue;
        if (g_client.conn[idx][s]) {
            efs_conn_destroy(g_client.conn[idx][s]);
            g_client.conn[idx][s] = NULL;
        }
    }
    pthread_cond_broadcast(&g_client.conn_cv[idx]);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

/* Destroys this conn only; the idle conns of the peer stay (K106: a PUT attempt ended early with one reply
 * unanswered says nothing about the idle conns, and a flush made the retry dial the member, up to 5 s). */
void efs_client_conn_drop_one(efs_node_id_t node_id, struct efs_conn *conn)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0 || !conn)
        return;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int s = slot_for_conn((uint32_t)idx, conn);
    if (s >= 0) {
        if (g_client.conn[idx][s])
            efs_conn_destroy(g_client.conn[idx][s]);
        g_client.conn[idx][s] = NULL;
        g_client.conn_busy[idx][s] = 0;
        g_client.conn_wait[idx][s] = 0;
    } else {
        efs_conn_destroy(conn);
    }
    pthread_cond_broadcast(&g_client.conn_cv[idx]);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

void efs_client_conn_drop(efs_node_id_t node_id, struct efs_conn *conn)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0 || !conn)
        return;
    efs_client_conn_drop_one(node_id, conn);
    int n = pool_size();
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    /* After efsd restart the whole idle pool for this peer is usually dead;
     * flush it so the next checkout opens fresh connections. */
    for (int i = 0; i < n && g_client.node_noaccept[idx] != NOACCEPT_FULL; i++) {
        if (g_client.conn_busy[idx][i])
            continue;
        if (g_client.conn[idx][i]) {
            efs_conn_destroy(g_client.conn[idx][i]);
            g_client.conn[idx][i] = NULL;
        }
    }
    pthread_cond_broadcast(&g_client.conn_cv[idx]);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

/* K106 (a): a request waiting for its reply from a member that halted (SIGSTOP,
 * a hung host) would wait the whole 30 s transport timeout. A waiter that has
 * heard nothing for EFS_NODE_PROBE_MS runs one real exchange on its own thread
 * (it is waiting anyway); one waiter per node at a time, the others keep
 * polling their own conn. An answer means the member is alive and the request
 * merely slow: keep waiting. Silence for the whole local bound marks the member
 * down and shuts down every conn whose owner waits here and every dial still in
 * its declaration, so those recv calls fail and take the callers' existing retry. The waiter's own deadline still
 * ends the wait as before. Over RDMA (K205) conn->fd is the control socket: it carries no reply, and shutting it
 * down retires the conn, so the same cut ends the owner's wait. */
/* K550: is there a member the request could go to instead? With none, a mark ends no wait. */
static int node_other_unmarked(int idx)
{
    int64_t now = monotonic_ms();
    for (uint32_t i = 0; i < g_client.node_count; i++) {
        if ((int)i == idx || __atomic_load_n(&g_client.node_noconn[i], __ATOMIC_RELAXED))
            continue;
        pthread_mutex_lock(&g_client.conn_lock[i]);
        int up = g_client.node_down_until_ms[i] <= now;
        pthread_mutex_unlock(&g_client.conn_lock[i]);
        if (up)
            return 1;
    }
    return 0;
}

/* K550: the connect mark this thread last cut for: not cut twice for one mark, so a live member that is only slow is
 * waited for; a mark set again after the member answered is a new one. */
static __thread int noconn_cut_mark;

static void conn_await(efs_node_id_t node_id, struct efs_conn *conn, int cut_noconn)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0 || !conn || conn->fd < 0)
        return;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int slot = slot_for_conn((uint32_t)idx, conn);
    if (slot >= 0)
        g_client.conn_wait[idx][slot] = 1;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    if (slot < 0)
        return;
    /* No operation deadline: the conn's recv timeout bounded this wait before
     * and bounds it still; at that bound the conn is shut down so the recv
     * fails at once instead of waiting a second time. */
    int unbounded = efs_net_deadline_ms() == 0;
    int bound = conn->recv_timeout_ms ? conn->recv_timeout_ms : EFS_IO_TIMEOUT_MS;
    int64_t start = monotonic_ms(), last = start;
    for (;;) {
        int remaining = efs_net_remaining_ms(INT_MAX);
        int64_t now = monotonic_ms();
        if (unbounded && now - start >= bound) {
            pthread_mutex_lock(&g_client.conn_lock[idx]);
            shutdown(conn->fd, SHUT_RDWR);
            g_client.conn_wait[idx][slot] = CONN_WAIT_CUT; /* a late reply must not put it back in the pool */
            pthread_mutex_unlock(&g_client.conn_lock[idx]);
            break;
        }
        if (!remaining)
            break;
        /* K550: this wait's own admission time without a reply, and the member takes no connect */
        int mark = __atomic_load_n(&g_client.node_noconn[idx], __ATOMIC_RELAXED);
        if (cut_noconn && mark && mark != noconn_cut_mark && now - start >= EFS_NODE_ADMISSION_MS &&
            node_other_unmarked(idx)) {
            pthread_mutex_lock(&g_client.conn_lock[idx]);
            node_cut_slot_locked(idx, slot, conn->fd);
            pthread_mutex_unlock(&g_client.conn_lock[idx]);
            noconn_cut_mark = mark;
            fprintf(stderr, "node-noconn-cut: node=%u no reply for %lld ms and no connect\n",
                    (unsigned)node_id, (long long)(now - start));
            break;
        }
        if (now - last >= EFS_NODE_PROBE_MS) {
            char host[64] = {0};
            uint16_t port;
            pthread_mutex_lock(&g_client.conn_lock[idx]);
            int64_t from = g_client.node_exch_end_ms[idx] > last ? g_client.node_exch_end_ms[idx] : last;
            int run = now - from >= EFS_NODE_PROBE_MS && !g_client.node_exch_busy[idx];
            port = g_client.nodes[idx].port;
            if (run) {
                g_client.node_exch_busy[idx] = 1;
                strncpy(host, g_client.nodes[idx].addr, sizeof(host) - 1);
            }
            pthread_mutex_unlock(&g_client.conn_lock[idx]);
            last = now; /* not run: another waiter's exchange is the verdict to wait for */
            if (run) {
                int64_t asked = monotonic_ms();
                int verdict = node_exchange(host, port, idx, 0);
                now = monotonic_ms();
                int cut = 0, dials = 0;
                pthread_mutex_lock(&g_client.conn_lock[idx]);
                g_client.node_exch_busy[idx] = 0;
                g_client.node_exch_end_ms[idx] = now;
                if (verdict == NODE_EX_SILENT && NODE_ANSWERED_SINCE(idx, asked)) {
                    if (!g_client.node_noaccept[idx])
                        g_client.node_noaccept[idx] = NOACCEPT_SILENT;
                } else if (verdict == NODE_EX_SILENT) {
                    (void)node_mark_silent_locked(idx, now, &dials, &cut);
                }
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                if (cut || dials)
                    fprintf(stderr, "node-waiter-cut: node=%u conns=%d dials=%d silent for the whole exchange bound\n",
                            (unsigned)node_id, cut, dials);
                /* K683: a fresh refusal during an idempotent COMMIT lets
                 * this waiter retry. Leave other slots and peer health alone.
                 * Check RDMA completions before the locked TCP queue check. */
                if (!cut_noconn && verdict == NODE_EX_REFUSED) {
                    if (!conn->rc || efs_conn_reply_watch(conn) >= 0) {
                        pthread_mutex_lock(&g_client.conn_lock[idx]);
                        node_cut_slot_locked(idx, slot, conn->fd);
                        pthread_mutex_unlock(&g_client.conn_lock[idx]);
                    }
                    break;
                }
                last = now;
            }
            remaining = efs_net_remaining_ms(INT_MAX);
            if (!remaining)
                break;
        }
        int64_t wait = last + EFS_NODE_PROBE_MS - monotonic_ms();
        if (wait < 1)
            wait = 1;
        if (wait > remaining)
            wait = remaining;
        if (unbounded && wait > start + bound - now)
            wait = start + bound - now;
        if (wait < 1)
            wait = 1;
        struct pollfd pfd[2] = {{.fd = conn->fd, .events = POLLIN}, {.fd = -1, .events = POLLIN}};
        if (conn->rc) {
            /* Leave only on a whole reply or a retired conn: the completion fd also wakes for credits and parts
             * of a frame, and in recv no verdict is looked for. */
            pfd[1].fd = efs_conn_reply_watch(conn);
            if (pfd[1].fd < 0)
                break;
            int step = efs_rdma_message_poll_ms(conn->rc); /* credit repost, frame assembly */
            if (step >= 0 && step < wait)
                wait = step;
        }
        int ready = poll(pfd, 2, (int)wait);
        if ((ready > 0 && !conn->rc) || (ready < 0 && errno != EINTR))
            break;
    }
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    if (g_client.conn_wait[idx][slot] == 1) {
        g_client.conn_wait[idx][slot] = 0; /* a cut mark stays for release */
        g_client.conn_awaited[idx][slot] = 1;
    }
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

void efs_client_conn_await_reply(efs_node_id_t node_id, struct efs_conn *conn)
{
    conn_await(node_id, conn, 1);
}

void efs_client_conn_await_commit(efs_node_id_t node_id, struct efs_conn *conn)
{
    /* K683: only the COMMIT reply proves progress. Bound the receive
     * and any retry together. commit_one restores the calling deadline. */
    uint64_t parent = efs_client_rpc_deadline_ms();
    uint64_t end = (uint64_t)monotonic_ms() + EFS_WAIT_B_MS;
    if (!parent || end < parent)
        efs_client_rpc_set_deadline_ms(end);
    conn_await(node_id, conn, 0);
}

static char g_shutdown_reason[384]; /* K453: holds the 320-byte session end reason with the operator's fence command */

static void op_silent_drop(efs_node_id_t node_id)
{
    for (int i = 0; i < op_silent_n; i++)
        if (op_silent[i] == node_id)
            op_silent[i--] = op_silent[--op_silent_n];
}

/* K387: wait for a named member that is silent (TCP accepted and unanswered, or no connect since) or at its
 * connection cap to answer. One
 * that refused since is gone and is not waited for; a connect that times out is not a refusal (a full listen queue
 * looks the same). w: the caller's wait, which ends this one; NULL (a read): a silent member's next probe verdict
 * only, a full one until the call's deadline.
 * 1: one answered, its marks cleared; 0: none left to wait for, or the time is up; EFS_ERR_BUSY: the caller was
 * cancelled. Holds one conn_lock at a time, released while it waits; the probe needs no lock of the caller. */
int efs_client_nodes_wait_answer(const efs_node_id_t *nodes, int n, struct efs_wait *w)
{
    int idx[EFS_NUM_FRAGMENTS];
    uint32_t seen[EFS_NUM_FRAGMENTS];
    int waited_for[EFS_NUM_FRAGMENTS] = {0};
    if (n > EFS_NUM_FRAGMENTS)
        n = EFS_NUM_FRAGMENTS;
    for (int i = 0; i < n; i++) {
        idx[i] = nodes[i] ? node_index_for_id(nodes[i]) : -1;
        if (idx[i] < 0)
            continue;
        pthread_mutex_lock(&g_client.conn_lock[idx[i]]);
        seen[i] = probe_verdicts[idx[i]];
        /* not silent: nothing to wait for, unless this PUT still skips it for a silence that has since ended */
        if (!g_client.node_mute[idx[i]] && g_client.node_noaccept[idx[i]] != NOACCEPT_FULL &&
            !efs_client_op_silent(nodes[i])) {
            pthread_mutex_unlock(&g_client.conn_lock[idx[i]]);
            idx[i] = -1;
            continue;
        }
        pthread_mutex_unlock(&g_client.conn_lock[idx[i]]);
    }
    /* A call with no deadline of its own gets one I/O bound; a caller in a wait scope ends by w. */
    uint64_t end = efs_client_rpc_deadline_ms() || (w && efs_wait_current()) ? 0 :
                   (uint64_t)monotonic_ms() + EFS_IO_TIMEOUT_MS;
    for (;;) {
        int first = -1;
        for (int i = 0; i < n; i++) {
            int k = idx[i];
            if (k < 0)
                continue;
            pthread_mutex_lock(&g_client.conn_lock[k]);
            /* a full member is waited for only while no conn to it is held: looked at again in each round */
            int full = g_client.node_noaccept[k] == NOACCEPT_FULL, unheld = node_full_unheld_locked(k);
            if (full && !unheld && !waited_for[i] && !g_client.node_mute[k]) {
                pthread_mutex_unlock(&g_client.conn_lock[k]);
                continue; /* usable through its held conn: nothing to wait for */
            }
            if (!node_refused[k] && !g_client.node_mute[k] && !unheld) {
                g_client.node_down_until_ms[k] = 0;
                g_client.node_fail_streak[k] = 0;
                pthread_mutex_unlock(&g_client.conn_lock[k]);
                op_silent_drop(nodes[i]);
                return 1;
            }
            if (node_refused[k] ||
                (!w && g_client.node_noaccept[k] != NOACCEPT_FULL && probe_verdicts[k] != seen[i])) {
                idx[i] = -1;
            } else {
                waited_for[i] = 1;
                node_probe_maybe_start(k, monotonic_ms());
                if (first < 0)
                    first = k;
            }
            pthread_mutex_unlock(&g_client.conn_lock[k]);
        }
        if (first < 0)
            return 0;
        if (efs_wait_cancelled())
            return EFS_ERR_BUSY;
        if (efs_client_rpc_past_deadline() || (end && (uint64_t)monotonic_ms() >= end) ||
            __atomic_load_n(&g_client.node_probe_stop, __ATOMIC_SEQ_CST))
            return 0;
        if (w && efs_wait_current()) {
            uint64_t until = efs_wait_until(w, NULL);
            if (until && efs_wait_now_ms() >= until)
                return 0;
        }
        /* the checkout's 50 ms slice: it covers the other members' verdicts and a signal this wait takes */
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        ts.tv_nsec += 50 * 1000000L;
        ts.tv_sec += ts.tv_nsec / 1000000000;
        ts.tv_nsec %= 1000000000;
        pthread_mutex_lock(&g_client.conn_lock[first]);
        pthread_cond_timedwait(&g_client.conn_cv[first], &g_client.conn_lock[first], &ts);
        pthread_mutex_unlock(&g_client.conn_lock[first]);
    }
}

const char *efs_client_shutdown_reason(void)
{
    return g_shutdown_reason;
}

int efs_client_shutdown(void)
{
    static int done, result;
    if (done)
        return result;
    done = 1;

    /* Quiesce the reclaim pool first: its in-flight GET/PUT would otherwise
     * race the connection teardown below. */
    efs_dcache_reclaim_stop();
    /* Persist any write-combined chunks before tearing down connections. */
    int flush_rc = efs_dcache_flush_all();

    /* Stop the flush thread before freeing state it might be using; join
     * blocks until any in-flight flush completes. */
    efs_client_stop_meta_flush();
    /* Settle what this mount can, then revoke its session (D31, always:
     * D42): the leaders drain and collect what is left. Needs the
     * connections. A failure is reported, never a clean completion. */
    efs_client_stop_phase("settling", 0, 0);
    int settle_rc = efs_client_put_settle();
    efs_client_stop_phase("revoking", 0, 0);
    int revoke_rc = efs_client_session_end();
    if (flush_rc != EFS_OK || settle_rc != EFS_OK || revoke_rc != EFS_OK) {
        fprintf(stderr, "efs: unmount not clean: flush rc=%d settle rc=%d revoke rc=%d\n",
                flush_rc, settle_rc, revoke_rc);
        result = flush_rc != EFS_OK ? flush_rc : settle_rc != EFS_OK ? settle_rc : revoke_rc;
        if (flush_rc != EFS_OK)
            snprintf(g_shutdown_reason, sizeof(g_shutdown_reason), "data flush rc=%d", flush_rc);
        else if (settle_rc != EFS_OK)
            snprintf(g_shutdown_reason, sizeof(g_shutdown_reason), "put settle rc=%d", settle_rc);
        else
            snprintf(g_shutdown_reason, sizeof(g_shutdown_reason), "%s",
                     efs_client_session_end_reason());
    }

    /* Stop the staging-table evictor (it takes the table locks; must be
     * gone before the export is freed). */
    efs_client_stage_evict_stop();

    /* Join the read pools after the flush: a flush can read (merge-base
     * GET), and worker exit is what frees the per-thread decode scratch. */
    efs_client_read_pools_stop();

    if (conn_pool_inited) {
        node_probes_stop();
        for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
            pthread_mutex_lock(&g_client.conn_lock[i]);
            for (int s = 0; s < EFS_CLIENT_CONNS_PER_NODE; s++) {
                if (g_client.conn[i][s]) {
                    efs_conn_destroy(g_client.conn[i][s]);
                    g_client.conn[i][s] = NULL;
                }
                g_client.conn_busy[i][s] = 0;
            }
            pthread_mutex_unlock(&g_client.conn_lock[i]);
            pthread_cond_destroy(&g_client.conn_cv[i]);
            pthread_mutex_destroy(&g_client.conn_lock[i]);
        }
        conn_pool_inited = 0;
    }

    efs_client_dirty_sets_free();
    efs_export_free(&g_client.export);
    pthread_mutex_destroy(&g_client.lock);
    if (g_client.dir_locks_ready) {
        for (int i = 0; i < EFS_DIR_LOCKS; i++)
            pthread_mutex_destroy(&g_client.dir_lock[i]);
        pthread_mutex_destroy(&g_client.dirty_mu);
        pthread_mutex_destroy(&g_client.idx_mu);
        g_client.dir_locks_ready = 0;
    }
    return result;
}

void efs_client_init_nodes(struct efs_client *c, const char *node_list[EFS_MAX_NODES],
                           uint32_t node_count)
{
    c->node_count = node_count;
    c->local_node_id = 0;

    for (uint32_t i = 0; i < node_count; i++) {
        char host[64];
        uint16_t port = 0;
        if (parse_host_port(node_list[i], host, sizeof(host), &port) != 0) {
            fprintf(stderr, "Invalid node address: %s\n", node_list[i]);
            continue;
        }

        c->nodes[i].id = i + 1;
        strncpy(c->nodes[i].addr, host, sizeof(c->nodes[i].addr) - 1);
        c->nodes[i].addr[sizeof(c->nodes[i].addr) - 1] = '\0';
        c->nodes[i].port = port;

        if (resolve_local(host)) {
            c->local_node_id = i + 1;
        }
    }
    efs_client_conn_init();
}

static int discover_nodes(struct efs_client *c, const char *host, uint16_t port, int mounting)
{
    int fd = efs_connect_tcp(host, port);
    if (fd < 0)
        return -1;

    /* A silent member gets the declaration wait of protocol_check (3 s), so that the next
     * bootstrap address is tried soon; the reply keeps the I/O wait. */
    efs_set_recv_timeout(fd, 3000);
    efs_set_send_timeout(fd, 3000);
    /* W133: LIST_NODES is served only on a declared connection. */
    if (efs_fd_declare(fd) != EFS_OK) {
        int rc = efs_fd_closed_unanswered(fd) ? -2 : -1; /* K484: -2 is a member at its connection limit */
        close(fd);
        return rc;
    }
    efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);
    efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);

    uint8_t type;
    void *payload = NULL;
    uint32_t payload_len = 0;
    if (efs_send_msg(fd, EFS_MSG_LIST_NODES, NULL, 0) != 0 ||
        efs_recv_msg(fd, &type, &payload, &payload_len) != 0 ||
        type != EFS_MSG_LIST_NODES_REPLY ||
        payload_len != sizeof(struct efs_msg_list_nodes_reply)) {
        int rc = efs_fd_closed_unanswered(fd) ? -2 : -1;
        free(payload);
        close(fd);
        return rc;
    }

    struct efs_msg_list_nodes_reply *reply = payload;
    int mode = efs_list_nodes_mode_check(reply);
    if (mode == EFS_ERR_PROTO || (mounting && mode == EFS_ERR_METADATA_ONLY)) {
        free(payload);
        close(fd);
        return mode;
    }
    uint32_t count = reply->node_count;
    if (count == 0 || count > EFS_MAX_NODES) {
        free(payload);
        close(fd);
        return -1;
    }

    c->node_count = count;
    c->local_node_id = 0;
    for (uint32_t i = 0; i < count; i++) {
        c->nodes[i] = reply->nodes[i];
        c->nodes[i].addr[sizeof(c->nodes[i].addr) - 1] = '\0';
        if (resolve_local(c->nodes[i].addr))
            c->local_node_id = c->nodes[i].id;
    }

    free(payload);
    close(fd);
    efs_client_conn_init();
    return 0;
}



int efs_client_discover_nodes(struct efs_client *c, const char *host, uint16_t port)
{
    return discover_nodes(c, host, port, 0);
}

int efs_client_discover_mount_nodes(struct efs_client *c, const char *host, uint16_t port)
{
    return discover_nodes(c, host, port, 1);
}
/* K387: members the start left without a conn. */
static int node_want_kept[EFS_MAX_NODES];

/* The probe thread's last look, conn_lock[idx] held: for such a member it goes on, at the probe's pace, until a conn
 * is made, so the conn does not wait for the first call that needs it. Returns 1 with the lock dropped to probe again,
 * 0 with it held to end. Shutdown waits for the probe as before. */
static int node_kept_probe(int idx, int verdict)
{
    if (!node_want_kept[idx] || __atomic_load_n(&g_client.node_probe_stop, __ATOMIC_SEQ_CST))
        return 0;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    efs_node_id_t id = g_client.nodes[idx].id;
    struct efs_conn *conn = verdict == NODE_EX_ANSWERED ? efs_client_conn_get(id) : NULL;
    if (conn) {
        efs_client_conn_release(id, conn); /* the idle reap keeps it */
        pthread_mutex_lock(&g_client.conn_lock[idx]);
        node_want_kept[idx] = 0;
        return 0;
    }
    usleep(EFS_NODE_PROBE_MS * 1000u);
    return 1;
}

static void node_keep_after_mark(efs_node_id_t id)
{
    int idx = node_index_for_id(id);
    if (idx < 0)
        return;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    node_want_kept[idx] = 1;
    node_kept_hook = node_kept_probe;
    g_client.node_probe_after_ms[idx] = 0;
    node_probe_maybe_start(idx, monotonic_ms());
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

/* K387: the start's rule. One conn is held to every member that is not down, and the idle reap keeps it: a member
 * that later reaches its connection limit still serves this mount. end_ms is on CLOCK_MONOTONIC. Returns 0, or the
 * id of the first member that gave none by then. */
efs_node_id_t efs_client_hold_members(uint64_t end_ms)
{
    uint32_t n = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    for (uint32_t i = 0; i < n; i++) {
        efs_node_id_t id = g_client.nodes[i].id;
        for (unsigned attempt = 0; !efs_client_node_is_down(id); attempt++) {
            struct efs_conn *conn = efs_client_conn_get(id);
            if (conn) {
                efs_client_conn_release(id, conn);
                break;
            }
            uint64_t now = (uint64_t)monotonic_ms(), pace = EFS_BUSY_PACE_MS(attempt);
            if (now >= end_ms)
                return id;
            usleep((useconds_t)((pace < end_ms - now ? pace : end_ms - now) * 1000u));
        }
        if (efs_client_node_is_down(id))
            node_keep_after_mark(id);
    }
    return 0;
}

/* K387: parked delegation polls per member, under conn_lock[idx]. Indexed as g_client.nodes: rows are only appended
 * while mounted (efs_member_view_publish() refuses a record that drops or changes one), so a take and its give find
 * the same index. */
static int node_parked[EFS_MAX_NODES];

/* 1: the caller may send a parking poll on the conn it holds to nid, and owes efs_client_conn_park_give(). A place
 * stays for other callers: a conn or, while the member takes dials, room to open one. No dials means any
 * node_noaccept state: a full member, and a silent one (K106) too. */
int efs_client_conn_park_take(efs_node_id_t nid)
{
    int idx = node_index_for_id(nid), held = 0, ok;
    if (idx < 0)
        return 0;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    for (int s = 0; s < pool_size(); s++)
        held += g_client.conn[idx][s] && g_client.conn_wait[idx][s] != CONN_WAIT_CUT;
    ok = node_parked[idx] + 1 < (g_client.node_noaccept[idx] ? held : pool_size());
    node_parked[idx] += ok;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    return ok;
}

void efs_client_conn_park_give(efs_node_id_t nid)
{
    int idx = node_index_for_id(nid);
    if (idx < 0)
        return;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    node_parked[idx]--;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}

int efs_client_node_noconn(efs_node_id_t node_id)
{
    int idx = node_index_for_id(node_id);
    if (idx < 0 || !__atomic_load_n(&g_client.node_noconn[idx], __ATOMIC_RELAXED))
        return 0;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    node_probe_maybe_start(idx, monotonic_ms());
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    return 1;
}

int efs_client_node_avoid(efs_node_id_t node_id)
{
    return efs_client_node_is_down(node_id) || efs_client_node_noconn(node_id);
}

int efs_client_put_give_up(const efs_node_id_t *nodes, const int *pending, int n, int i, int acks, uint64_t waited_ms)
{
    int idx = node_index_for_id(nodes[i]);
    if (idx < 0 || (int64_t)waited_ms < EFS_NODE_PROBE_MS)
        return 0;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    node_probe_maybe_start(idx, monotonic_ms());
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    if ((int64_t)waited_ms < EFS_NODE_ADMISSION_MS || !__atomic_load_n(&g_client.node_noconn[idx], __ATOMIC_RELAXED))
        return 0;
    for (int j = 0; j < n; j++)
        acks += j != i && pending[j] && !efs_client_node_avoid(nodes[j]);
    if (acks < 2) /* two copies must still be able to come */
        return 0;
    efs_client_op_silent_mark(nodes[i]);
    return 1;
}
