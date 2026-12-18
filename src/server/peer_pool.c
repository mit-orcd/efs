#include "server_internal.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <time.h>
#include <arpa/inet.h>
#include "efs/telemetry.h"

/* Persistent server→server pool. Same idea as the client conn pool:
 * connect once per peer, upgrade to RDMA when the HCA is usable, reuse
 * across meta rebuild/flush/migrate. Drop on protocol/net errors so the
 * next checkout reconnects. */

/* Callers BLOCK on the condvar below once every connection to a peer is busy,
 * so this is the hard ceiling on server->server concurrency. At 4 it capped the
 * parallel metadata flush at 4-way no matter how many shard tables were fanned
 * out, which is most of why flushing 62 tables still took ~65 ms. */
#define EFS_PEER_DATA_CONNS 32
/* At most one coalesced remote proof per hosted metadata group. Do not let
 * forwarded mutations consume the connections needed to finish those reads.
 * Leaf proofs only (an empty ReadIndex the leader answers locally). */
#define EFS_PEER_READ_CONNS 2
/* Forwarded ticket STATUS (W166: off the mutation pool). Its own class, not
 * the proof slots: the lane leader serving it needs a session proof from the
 * other group's leader, so STATUS forwards holding the proof slots in both
 * directions deadlocked every PUT until the clients' 30 s budget ran out (DQ). */
#define EFS_PEER_STATUS_CONNS 2
#define EFS_PEER_CONNS_PER_NODE (EFS_PEER_DATA_CONNS + EFS_PEER_READ_CONNS + \
                                 EFS_PEER_STATUS_CONNS)
enum { PEER_DATA, PEER_READ, PEER_STATUS, PEER_CLASSES };
/* After this many consecutive connect failures, stop reconnecting for the
 * cooldown window so a dead peer does not stall every caller on connect(). */
#define EFS_PEER_DOWN_FAILS 3
#define EFS_PEER_DOWN_MS    10000

struct peer_slot {
    char host[64];
    uint16_t port;
    int in_use; /* host/port assigned */
    struct efs_conn *conn[EFS_PEER_CONNS_PER_NODE];
    int busy[EFS_PEER_CONNS_PER_NODE];
    uint64_t down_until_ms; /* skip reconnect until this monotonic deadline */
    uint64_t reaped_ms;     /* last idle scan (peer_reap_idle_locked) */
    uint32_t fail_streak;
    pthread_mutex_t lock;
    pthread_cond_t cv[PEER_CLASSES];
};

static int peer_class_of(int s)
{
    return s < EFS_PEER_DATA_CONNS ? PEER_DATA :
           s < EFS_PEER_DATA_CONNS + EFS_PEER_READ_CONNS ? PEER_READ : PEER_STATUS;
}

static uint64_t peer_now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
}

static struct peer_slot g_peers[EFS_MAX_NODES];
static pthread_mutex_t g_peers_mu = PTHREAD_MUTEX_INITIALIZER;
/* Read without g_peers_mu by peer_slot_for and server_peer_note_up, written
 * under it: atomic (TSan, F1 gate). */
static int g_peers_inited;

/* K223: what the daemon's stop ends. A member that accepts and answers nothing (stopped, hung) keeps a hello or a
 * reply waiting out the socket's receive bound, and the stop joins the thread that waits. */
struct peer_dial {
    int fd;
    struct peer_dial *next;
};
static pthread_mutex_t g_dials_mu = PTHREAD_MUTEX_INITIALIZER;
static struct peer_dial *g_dials; /* sockets whose handshake runs, under g_dials_mu; listed means open */
static int g_stopping;            /* atomic: no handshake or checkout starts; server_peer_pool_init clears it */

/* Nonzero: the daemon is stopping and the handshake must not start. */
static int peer_dial_begin(struct peer_dial *d)
{
    pthread_mutex_lock(&g_dials_mu);
    int stop = __atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE);
    if (!stop) {
        d->next = g_dials;
        g_dials = d;
    }
    pthread_mutex_unlock(&g_dials_mu);
    return stop;
}

/* Unlists the dial, then disarms its caller's watch: before the socket is closed or the connection handed back. */
static void peer_dial_end(struct peer_dial *d, const struct server_peer_arm *ar)
{
    pthread_mutex_lock(&g_dials_mu);
    struct peer_dial **p = &g_dials;
    while (*p != d)
        p = &(*p)->next;
    *p = d->next;
    pthread_mutex_unlock(&g_dials_mu);
    if (ar)
        ar->disarm(ar->ctx);
}

/* The daemon is stopping: shut every socket in a handshake and every checked-out pooled connection and wake every
 * waiter for a busy slot, so their waits end now, and refuse what would start afterwards. The owners drop the
 * connections as after any network error. */
void server_peer_pool_stop(void)
{
    pthread_mutex_lock(&g_dials_mu);
    __atomic_store_n(&g_stopping, 1, __ATOMIC_RELEASE);
    for (struct peer_dial *d = g_dials; d; d = d->next)
        shutdown(d->fd, SHUT_RDWR);
    pthread_mutex_unlock(&g_dials_mu);
    pthread_mutex_lock(&g_peers_mu);
    for (uint32_t i = 0; i < EFS_MAX_NODES && __atomic_load_n(&g_peers_inited, __ATOMIC_ACQUIRE); i++) {
        struct peer_slot *p = &g_peers[i];
        pthread_mutex_lock(&p->lock);
        for (int s = 0; s < EFS_PEER_CONNS_PER_NODE; s++) {
            /* fd_matches, as efs_conn_destroy: never shut a number that is no longer this connection's socket. */
            if (p->busy[s] && p->conn[s] && efs_conn_fd_matches(p->conn[s]))
                shutdown(p->conn[s]->fd, SHUT_RDWR);
        }
        for (int k = 0; k < PEER_CLASSES; k++)
            pthread_cond_broadcast(&p->cv[k]);
        pthread_mutex_unlock(&p->lock);
    }
    pthread_mutex_unlock(&g_peers_mu);
}

void server_peer_pool_init(void)
{
    pthread_mutex_lock(&g_peers_mu);
    if (__atomic_load_n(&g_peers_inited, __ATOMIC_ACQUIRE)) {
        pthread_mutex_unlock(&g_peers_mu);
        return;
    }
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
        memset(&g_peers[i], 0, sizeof(g_peers[i]));
        pthread_mutex_init(&g_peers[i].lock, NULL);
        for (int k = 0; k < PEER_CLASSES; k++) {
            pthread_condattr_t ca;
            pthread_condattr_init(&ca);
            pthread_condattr_setclock(&ca, CLOCK_MONOTONIC);
            pthread_cond_init(&g_peers[i].cv[k], &ca);
            pthread_condattr_destroy(&ca);
        }
    }
    __atomic_store_n(&g_stopping, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g_peers_inited, 1, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&g_peers_mu);
}

void server_peer_pool_shutdown(void)
{
    pthread_mutex_lock(&g_peers_mu);
    if (!__atomic_load_n(&g_peers_inited, __ATOMIC_ACQUIRE)) {
        pthread_mutex_unlock(&g_peers_mu);
        return;
    }
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
        struct peer_slot *p = &g_peers[i];
        pthread_mutex_lock(&p->lock);
        for (int s = 0; s < EFS_PEER_CONNS_PER_NODE; s++) {
            if (p->conn[s]) {
                efs_conn_destroy(p->conn[s]);
                p->conn[s] = NULL;
            }
            p->busy[s] = 0;
        }
        p->in_use = 0;
        p->host[0] = '\0';
        p->port = 0;
        pthread_mutex_unlock(&p->lock);
    }
    __atomic_store_n(&g_peers_inited, 0, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&g_peers_mu);
}

static struct peer_slot *peer_slot_for(const char *host, uint16_t port)
{
    if (!host || !*host || port == 0)
        return NULL;
    if (!__atomic_load_n(&g_peers_inited, __ATOMIC_ACQUIRE))
        server_peer_pool_init();

    pthread_mutex_lock(&g_peers_mu);
    struct peer_slot *free_slot = NULL;
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
        struct peer_slot *p = &g_peers[i];
        if (p->in_use && p->port == port && strcmp(p->host, host) == 0) {
            pthread_mutex_unlock(&g_peers_mu);
            return p;
        }
        if (!p->in_use && !free_slot)
            free_slot = p;
    }
    if (!free_slot) {
        pthread_mutex_unlock(&g_peers_mu);
        return NULL;
    }
    strncpy(free_slot->host, host, sizeof(free_slot->host) - 1);
    free_slot->host[sizeof(free_slot->host) - 1] = '\0';
    free_slot->port = port;
    free_slot->in_use = 1;
    pthread_mutex_unlock(&g_peers_mu);
    return free_slot;
}

/* The heartbeat reached host:port. End a connect cooldown early: the
 * 10 s skip exists for peers that keep failing, and a restarted peer that
 * answers heartbeats was otherwise refused for the rest of it (a client
 * fsync after a member restart returned EIO). A stale pooled connection
 * (CLOSE-WAIT after the restart) is found at checkout. Never creates a slot. */
void server_peer_note_up(const char *host, uint16_t port)
{
    struct peer_slot *p = NULL;

    if (!host || !*host || port == 0 || !__atomic_load_n(&g_peers_inited, __ATOMIC_ACQUIRE))
        return;
    pthread_mutex_lock(&g_peers_mu);
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
        if (g_peers[i].in_use && g_peers[i].port == port &&
            strcmp(g_peers[i].host, host) == 0) {
            p = &g_peers[i];
            break;
        }
    }
    pthread_mutex_unlock(&g_peers_mu);
    if (!p)
        return;
    pthread_mutex_lock(&p->lock);
    p->fail_streak = 0;
    p->down_until_ms = 0;
    pthread_mutex_unlock(&p->lock);
}

/* K41: 1 while the pool's connect cooldown refuses host:port (repeated
 * connect failures, not yet ended by an answered heartbeat). Never creates
 * a slot. */
int server_peer_is_down(const char *host, uint16_t port)
{
    int down = 0;
    if (!host || !*host || port == 0 || !__atomic_load_n(&g_peers_inited, __ATOMIC_ACQUIRE))
        return 0;
    pthread_mutex_lock(&g_peers_mu);
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++) {
        struct peer_slot *p = &g_peers[i];
        if (p->in_use && p->port == port && strcmp(p->host, host) == 0) {
            pthread_mutex_lock(&p->lock);
            down = p->down_until_ms > peer_now_ms();
            pthread_mutex_unlock(&p->lock);
            break;
        }
    }
    pthread_mutex_unlock(&g_peers_mu);
    return down;
}

/* F1: the pool grew to its busiest moment and never shrank; every
 * connection holds a connection thread on the peer (stack, request
 * buffers). Close one that has been idle EFS_PEER_CONN_IDLE_MS: it has no
 * owner, and last_ok_ms is its last completed send or receive. At most
 * one scan a second per peer. Checkout takes the lowest free slot, so a
 * burst's extra slots go idle first. p->lock held. */
#define EFS_PEER_CONN_IDLE_MS 30000

static void peer_reap_idle_locked(struct peer_slot *p, uint64_t now)
{
    if (now - p->reaped_ms < 1000)
        return;
    p->reaped_ms = now;
    for (int s = 0; s < EFS_PEER_CONNS_PER_NODE; s++) {
        struct efs_conn *c = p->conn[s];
        if (!c || p->busy[s] || c->last_ok_ms <= 0 ||
            now - (uint64_t)c->last_ok_ms <= EFS_PEER_CONN_IDLE_MS)
            continue;
        efs_conn_destroy(c);
        p->conn[s] = NULL;
    }
}

/* AR (optional): arm(fd) is called once the socket is connected, before the
 * handshake, and disarm() before the socket is closed or the connection is
 * handed back, so the caller can wake a handshake that waits on a stalled
 * peer. A nonzero arm() abandons the connection. */
static struct efs_conn *peer_setup(const char *host, uint16_t port, const struct server_peer_arm *ar)
{
    /* No connect() once the stop began: an unreachable host holds it for its whole bound. */
    if (__atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE))
        return NULL;
    int fd = efs_connect_tcp(host, port);
    if (fd < 0)
        return NULL;
    struct peer_dial d = {.fd = fd};
    if (peer_dial_begin(&d)) {
        close(fd);
        return NULL;
    }
    if (ar && ar->arm(fd, ar->ctx)) {
        peer_dial_end(&d, NULL);
        close(fd);
        return NULL;
    }
    efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);
    efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
    struct efs_conn *nc = efs_conn_wrap_tcp(fd, 0);
    if (!nc) {
        peer_dial_end(&d, ar);
        close(fd);
        return NULL;
    }
    /* W125/W133: every daemon-to-daemon connection (HELLO join, Raft,
     * forwards, segments) declares the protocol like any client, before
     * the RDMA upgrade; the peer's HELLO/build-id gate follows. */
    if (efs_conn_declare_server(nc) != EFS_OK) {
        peer_dial_end(&d, ar);
        efs_conn_destroy(nc);
        return NULL;
    }
    int urc;
    if (efs_rdma_available() && (urc = efs_rdma_client_upgrade(nc)) != 0) {
        if (urc == EFS_RDMA_UPGRADE_BROKEN || efs_rdma_transport() == EFS_TRANSPORT_RDMA) {
            peer_dial_end(&d, ar);
            efs_conn_destroy(nc);
            return NULL;
        }
        /* auto: this connection stays TCP; say so (bounded). */
        static int noted;
        if (__sync_fetch_and_add(&noted, 1) < 5)
            efs_telemetry_log(0, "efsd: transport auto: RDMA upgrade to %s:%u failed; "
                    "this peer connection uses tcp\n", host, port);
    }
    peer_dial_end(&d, ar);
    return nc;
}

/* K106: a hello is part of connecting, not a request in progress. A dial whose caller set no deadline ends its
 * whole setup at the connect bound; a member out of descriptors completes TCP and never answers the hello. */
static struct efs_conn *peer_connect(const char *host, uint16_t port, const struct server_peer_arm *ar)
{
    uint64_t caller_dl = efs_net_deadline_ms();
    if (!caller_dl)
        efs_net_set_deadline_ms(peer_now_ms() + EFS_CONNECT_TIMEOUT_SEC * 1000);
    struct efs_conn *nc = peer_setup(host, port, ar);
    efs_net_set_deadline_ms(caller_dl);
    return nc;
}

/* A private connection outside the pool for a long-lived owner thread
 * (the per-peer Raft sender). Raft AppendEntries/votes used to check a
 * pool conn out per message; when forwarded client commands filled all
 * EFS_PEER_CONNS_PER_NODE slots, the senders and the cluster heartbeat
 * queued behind them in server_peer_conn_get, heartbeats stopped, the
 * group lost its leader, the forwards then waited for a leader and the
 * pool never drained (group 0 term 911 -> 1783 in 15 min, Sep 21).
 * Consensus traffic must not share a bounded pool with client work. */
struct efs_conn *server_peer_conn_new_armed(const char *host, uint16_t port, const struct server_peer_arm *ar)
{
    struct in_addr a;
    if (!host || inet_pton(AF_INET, host, &a) != 1 || port == 0)
        return NULL;
    return peer_connect(host, port, ar);
}

struct efs_conn *server_peer_conn_new(const char *host, uint16_t port)
{
    return server_peer_conn_new_armed(host, port, NULL);
}

static struct efs_conn *peer_conn_get(const char *host, uint16_t port, int cls,
                                      const struct server_peer_arm *ar)
{
    struct peer_slot *p = peer_slot_for(host, port);
    if (!p)
        return NULL;

    int begin = cls == PEER_DATA ? 0 : cls == PEER_READ ? EFS_PEER_DATA_CONNS :
                EFS_PEER_DATA_CONNS + EFS_PEER_READ_CONNS;
    int end = cls == PEER_DATA ? EFS_PEER_DATA_CONNS :
              cls == PEER_READ ? EFS_PEER_DATA_CONNS + EFS_PEER_READ_CONNS :
              EFS_PEER_CONNS_PER_NODE;
    pthread_cond_t *cv = &p->cv[cls];
    pthread_mutex_lock(&p->lock);
    /* A release while we waited can advance both reaped_ms and last_ok_ms.
     * Sample under the lock so unsigned elapsed times cannot underflow. */
    uint64_t now = peer_now_ms();
    peer_reap_idle_locked(p, now);
    for (;;) {
        if(__atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE) || !efs_net_remaining_ms(1)) {
            pthread_mutex_unlock(&p->lock);return NULL;
        }
        /* Down-cooldown (K420): it gates new dials only. An idle open connection is
         * used as before; a peer in cooldown with none free is refused fast, so the
         * caller treats NULL as "peer down" and skips it. */
        int cool = p->down_until_ms > peer_now_ms();
        int free_s = -1;
        for (int s = begin; s < end; s++) {
            if (!p->busy[s] && (!cool || p->conn[s])) {
                free_s = s;
                break;
            }
        }
        if (free_s < 0 && cool) {
            pthread_mutex_unlock(&p->lock);
            return NULL;
        }
        if (free_s < 0) {
            /* Bounded wait: never park a caller forever on a busy pool; after
             * the deadline let the caller fail/back off. */
            struct timespec ts;
            int wait_ms=efs_net_remaining_ms(5000);
            if(!wait_ms) { pthread_mutex_unlock(&p->lock);return NULL; }
            clock_gettime(CLOCK_MONOTONIC, &ts);
            ts.tv_sec+=wait_ms/1000;
            ts.tv_nsec+=(long)(wait_ms%1000)*1000000;
            if(ts.tv_nsec>=1000000000L) { ts.tv_sec++;ts.tv_nsec-=1000000000L; }
            int wrc = pthread_cond_timedwait(cv, &p->lock, &ts);
            if (wrc == ETIMEDOUT) {
                pthread_mutex_unlock(&p->lock);
                return NULL;
            }
            continue;
        }

        if (!p->conn[free_s]) {
            char h[64];
            uint16_t pt = p->port;
            strncpy(h, p->host, sizeof(h) - 1);
            h[sizeof(h) - 1] = '\0';
            p->busy[free_s] = 1;
            pthread_mutex_unlock(&p->lock);

            /* K94: a pooled connection outlives its first caller, so its
             * setup is bounded by the connect bound, never by what is left
             * of that caller's budget (a nearly spent read proof failed the
             * RDMA upgrade mid-handshake). A caller left spent fails on its
             * own (host_rpc_submit) and returns the connection to the pool. */
            uint64_t caller_dl = efs_net_deadline_ms();
            uint64_t setup_dl = peer_now_ms() + EFS_CONNECT_TIMEOUT_SEC * 1000;
            if (caller_dl && caller_dl < setup_dl)
                efs_net_set_deadline_ms(setup_dl);
            struct efs_conn *nc = peer_connect(h, pt, ar);
            efs_net_set_deadline_ms(caller_dl);
            if (!nc) {
                pthread_mutex_lock(&p->lock);
                p->busy[free_s] = 0;
                /* K205: a dial its own caller cut says nothing about the peer. */
                if (!(ar && ar->cut && *ar->cut)) {
                    if (p->fail_streak < 1000)
                        p->fail_streak++;
                    if (p->fail_streak >= EFS_PEER_DOWN_FAILS)
                        p->down_until_ms = peer_now_ms() + EFS_PEER_DOWN_MS;
                }
                pthread_cond_signal(cv);
                pthread_mutex_unlock(&p->lock);
                return NULL;
            }

            pthread_mutex_lock(&p->lock);
            if (__atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE)) { /* the stop passed this slot while it was empty */
                p->busy[free_s] = 0;
                pthread_cond_signal(cv);
                pthread_mutex_unlock(&p->lock);
                efs_conn_destroy(nc);
                return NULL;
            }
            if (p->conn[free_s]) {
                efs_conn_destroy(nc);
                nc = p->conn[free_s];
            } else {
                p->conn[free_s] = nc;
            }
            p->fail_streak = 0;
            p->down_until_ms = 0;
            pthread_mutex_unlock(&p->lock);
            return nc;
        }

        struct efs_conn *c = p->conn[free_s];
        /* As the client pool: an idle conn may be in CLOSE-WAIT (the peer
         * restarted). Found here, the caller's request goes on a fresh
         * connection instead of failing once and backing off. */
        uint64_t idle_now = peer_now_ms();
        if ((c->last_ok_ms <= 0 || idle_now - (uint64_t)c->last_ok_ms > 1000) &&
            efs_conn_peer_closed(c)) {
            p->conn[free_s] = NULL;
            efs_conn_destroy(c);
            continue;
        }
        p->busy[free_s] = 1;
        pthread_mutex_unlock(&p->lock);
        return c;
    }
}

struct efs_conn *server_peer_conn_get(const char *host, uint16_t port)
{
    return peer_conn_get(host, port, PEER_DATA, NULL);
}

/* As server_peer_conn_get; a connection this call dials is armed for the handshake (peer_connect). The
 * returned one is not armed. */
struct efs_conn *server_peer_conn_get_armed(const char *host, uint16_t port, const struct server_peer_arm *ar)
{
    return peer_conn_get(host, port, PEER_DATA, ar);
}

struct efs_conn *server_peer_read_conn_get(const char *host, uint16_t port)
{
    return peer_conn_get(host, port, PEER_READ, NULL);
}

struct efs_conn *server_peer_status_conn_get(const char *host, uint16_t port)
{
    return peer_conn_get(host, port, PEER_STATUS, NULL);
}

void server_peer_conn_release(const char *host, uint16_t port,
                              struct efs_conn *c)
{
    if (!c || !host)
        return;
    struct peer_slot *p = peer_slot_for(host, port);
    if (!p) {
        efs_conn_destroy(c);
        return;
    }
    pthread_mutex_lock(&p->lock);
    for (int s = 0; s < EFS_PEER_CONNS_PER_NODE; s++) {
        if (p->conn[s] == c) {
            p->busy[s] = 0;
            peer_reap_idle_locked(p, peer_now_ms());
            pthread_cond_signal(&p->cv[peer_class_of(s)]);
            pthread_mutex_unlock(&p->lock);
            return;
        }
    }
    pthread_mutex_unlock(&p->lock);
    efs_conn_destroy(c);
}

void server_peer_conn_drop(const char *host, uint16_t port, struct efs_conn *c)
{
    if (!c)
        return;
    struct peer_slot *p = peer_slot_for(host, port);
    if (!p) {
        efs_conn_destroy(c);
        return;
    }
    pthread_mutex_lock(&p->lock);
    for (int s = 0; s < EFS_PEER_CONNS_PER_NODE; s++) {
        if (p->conn[s] == c) {
            p->conn[s] = NULL;
            p->busy[s] = 0;
            pthread_cond_signal(&p->cv[peer_class_of(s)]);
            pthread_mutex_unlock(&p->lock);
            efs_conn_destroy(c);
            return;
        }
    }
    pthread_mutex_unlock(&p->lock);
    efs_conn_destroy(c);
}
