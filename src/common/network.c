#include "efs/network.h"
#include "efs/common.h"
#include "efs/rdma.h"
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <netdb.h>
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <stdio.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <pthread.h>
#include <stdlib.h>
#include <execinfo.h>
#include <sys/stat.h>
#include <time.h>
#include <limits.h>

static __thread uint64_t net_deadline_ms;

void efs_net_set_deadline_ms(uint64_t deadline)
{
    net_deadline_ms = deadline;
}

uint64_t efs_net_deadline_ms(void)
{
    return net_deadline_ms;
}

int efs_net_remaining_ms(int cap_ms)
{
    if (!net_deadline_ms)
        return cap_ms;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t now = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
    if (now >= net_deadline_ms)
        return 0;
    uint64_t remaining = net_deadline_ms - now;
    if (cap_ms >= 0 && remaining > (uint64_t)cap_ms)
        return cap_ms;
    return remaining > INT_MAX ? INT_MAX : (int)remaining;
}

static void efs_ignore_sigpipe_once(void)
{
    /* Writing to a peer that has gone away must return EPIPE to the caller,
     * not kill the process. Network servers and FUSE clients both need this. */
    signal(SIGPIPE, SIG_IGN);
}

static void efs_net_init(void)
{
    static pthread_once_t once = PTHREAD_ONCE_INIT;
    pthread_once(&once, efs_ignore_sigpipe_once);
}

static int connect_sockaddr(const struct sockaddr *addr, socklen_t addrlen)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t end = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000 +
                   EFS_CONNECT_TIMEOUT_SEC * 1000;
    if (efs_net_deadline_ms() && efs_net_deadline_ms() < end)
        end = efs_net_deadline_ms();
    if (!efs_net_remaining_ms(INT_MAX)) {
        errno = ETIMEDOUT;
        return -1;
    }
    int fd = socket(addr->sa_family, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -1;

    int yes = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes));
    efs_tcp_keepalive(fd);
    int buf = 4 * 1024 * 1024;
    setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &buf, sizeof(buf));
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &buf, sizeof(buf));

    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0)
        goto failed;
    int rc = connect(fd, addr, addrlen);
    if (rc < 0 && errno != EINPROGRESS)
        goto failed;
    if (rc < 0) {
        /* poll supports descriptors above FD_SETSIZE. One deadline spans
         * interrupted waits, and is capped by the enclosing RPC. */
        struct pollfd pfd = {.fd = fd, .events = POLLOUT};
        for (;;) {
            clock_gettime(CLOCK_MONOTONIC, &ts);
            uint64_t now = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
            if (now >= end) { errno = ETIMEDOUT; goto failed; }
            rc = poll(&pfd, 1, (int)(end - now));
            if (rc < 0 && errno == EINTR)
                continue;
            if (rc <= 0) {
                if (!rc) errno = ETIMEDOUT;
                goto failed;
            }
            int so_error = 0;
            socklen_t len = sizeof(so_error);
            if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &so_error, &len) < 0)
                goto failed;
            if (so_error) { errno = so_error; goto failed; }
            break;
        }
    }
    clock_gettime(CLOCK_MONOTONIC, &ts);
    if ((uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000 >= end) {
        errno = ETIMEDOUT;
        goto failed;
    }
    if (fcntl(fd, F_SETFL, flags) < 0)
        goto failed;
    return fd;
failed:;
    int saved = errno;
    close(fd);
    errno = saved;
    return -1;
}

/* NSS resolution can outlive a write's entire deadline. Detached work owns
 * its buffers and notification pipe until both worker and caller release it.
 * At most eight jobs (including timed-out NSS calls) may exist; never cancel
 * inside libc or retain a pointer to a caller's stack. NSS stays serialized. */
#define EFS_RESOLVER_JOBS 8u
struct resolver_job {
    unsigned refs;
    int done, have;
    int pipefd[2];
    uint64_t end_ms;
    char host[256], service[8];
    struct sockaddr_in address;
};
static unsigned resolver_jobs;
static pthread_mutex_t resolver_nss_mu = PTHREAD_MUTEX_INITIALIZER;

static uint64_t resolver_now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void resolver_release(struct resolver_job *job)
{
    if (__atomic_sub_fetch(&job->refs, 1, __ATOMIC_ACQ_REL)) return;
    close(job->pipefd[0]); close(job->pipefd[1]);
    free(job);
    __atomic_sub_fetch(&resolver_jobs, 1, __ATOMIC_RELEASE);
}

static void *resolver_worker(void *arg)
{
    struct resolver_job *job = arg;
    struct addrinfo hints = {0}, *res = NULL;
    hints.ai_family = AF_INET; hints.ai_socktype = SOCK_STREAM;
    pthread_mutex_lock(&resolver_nss_mu);
    /* Queued work whose caller already expired need not enter NSS at all. */
    if (resolver_now_ms() < job->end_ms &&
        !getaddrinfo(job->host, job->service, &hints, &res) &&
        res && res->ai_addr && res->ai_addrlen >= sizeof(job->address) &&
        res->ai_addr->sa_family == AF_INET) {
        memcpy(&job->address, res->ai_addr, sizeof(job->address));
        job->have = 1;
    }
    if (res) freeaddrinfo(res);
    pthread_mutex_unlock(&resolver_nss_mu);
    __atomic_store_n(&job->done, 1, __ATOMIC_RELEASE);
    const char ready = 1;
    ssize_t sent;
    do { sent = write(job->pipefd[1], &ready, 1); } while (sent < 0 && errno == EINTR);
    resolver_release(job);
    return NULL;
}

static int resolve_ipv4_deadline(const char *host, uint16_t port,
                                  struct sockaddr_in *out)
{
    uint64_t end = resolver_now_ms() + EFS_CONNECT_TIMEOUT_SEC * 1000;
    if (net_deadline_ms && net_deadline_ms < end) end = net_deadline_ms;
    if (resolver_now_ms() >= end) { errno = ETIMEDOUT; return -1; }
    if (strlen(host) >= sizeof(((struct resolver_job *)0)->host)) {
        errno = ENAMETOOLONG; return -1;
    }
    unsigned live = __atomic_load_n(&resolver_jobs, __ATOMIC_ACQUIRE);
    for (;;) {
        if (live >= EFS_RESOLVER_JOBS) { errno = EAGAIN; return -1; }
        if (__atomic_compare_exchange_n(&resolver_jobs, &live, live + 1, 1,
                                        __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) break;
    }
    struct resolver_job *job = calloc(1, sizeof(*job));
    if (!job) {
        __atomic_sub_fetch(&resolver_jobs, 1, __ATOMIC_RELEASE);
        return -1;
    }
    if (pipe2(job->pipefd, O_NONBLOCK | O_CLOEXEC)) {
        int saved = errno; free(job);
        __atomic_sub_fetch(&resolver_jobs, 1, __ATOMIC_RELEASE);
        errno = saved; return -1;
    }
    job->refs = 2; job->end_ms = end;
    strcpy(job->host, host);
    snprintf(job->service, sizeof(job->service), "%u", port);
    pthread_t thread;
    pthread_attr_t attr;
    int rc = pthread_attr_init(&attr);
    if (!rc) {
        rc = pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
        if (!rc) rc = pthread_attr_setstacksize(&attr, 1024 * 1024);
        if (!rc) rc = pthread_create(&thread, &attr, resolver_worker, job);
        pthread_attr_destroy(&attr);
    }
    if (rc) {
        resolver_release(job); resolver_release(job);
        errno = rc; return -1;
    }
    struct pollfd pfd = {.fd = job->pipefd[0], .events = POLLIN};
    int failure = ETIMEDOUT, have = 0;
    for (;;) {
        uint64_t now = resolver_now_ms();
        if (now >= end) break;
        if (__atomic_load_n(&job->done, __ATOMIC_ACQUIRE)) {
            have = job->have;
            if (have) *out = job->address;
            else failure = EHOSTUNREACH;
            break;
        }
        rc = poll(&pfd, 1, (int)(end - now));
        if (rc < 0 && errno == EINTR) continue;
        if (rc < 0) { failure = errno; break; }
        if (!rc) break;
    }
    resolver_release(job);
    if (!have) { errno = failure; return -1; }
    return 0;
}

int efs_connect_tcp(const char *host, uint16_t port)
{
    efs_net_init();
    if (!host || !*host)
        return -1;

    /* Numeric IPv4 only on the hot path. Engaging's NSS corrupts under
     * concurrent getaddrinfo (heartbeat SEGV in freeaddrinfo / ai_next).
     * Cluster membership should advertise IPs; rare hostnames use bounded,
     * serialized NSS work below without blocking the caller past its budget. */
    struct in_addr addr4;
    if (inet_pton(AF_INET, host, &addr4) == 1) {
        struct sockaddr_in sa;
        memset(&sa, 0, sizeof(sa));
        sa.sin_family = AF_INET;
        sa.sin_port = htons(port);
        sa.sin_addr = addr4;
        return connect_sockaddr((struct sockaddr *)&sa, sizeof(sa));
    }

    struct sockaddr_in sa;
    if (resolve_ipv4_deadline(host, port, &sa)) return -1;
    return connect_sockaddr((struct sockaddr *)&sa, sizeof(sa));
}

int efs_listen_tcp(const char *host, uint16_t port, int backlog)
{
    efs_net_init();

    struct sockaddr_in sa;
    memset(&sa, 0, sizeof(sa));
    sa.sin_family = AF_INET;
    sa.sin_port = htons(port);
    if (!host || !*host || strcmp(host, "0.0.0.0") == 0) {
        sa.sin_addr.s_addr = htonl(INADDR_ANY);
    } else if (inet_pton(AF_INET, host, &sa.sin_addr) != 1) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "efs_listen_tcp: need numeric IPv4 addr, got '%s'\n",
                host ? host : "(null)");
        return -1;
    }

    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -1;

    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes));
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes));
    int buf = 4 * 1024 * 1024;
    setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &buf, sizeof(buf));
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &buf, sizeof(buf));

    if (bind(fd, (struct sockaddr *)&sa, sizeof(sa)) != 0) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "bind failed for %s:%u: %s\n", host ? host : "*", port,
                strerror(errno));
        close(fd);
        return -1;
    }
    if (listen(fd, backlog) != 0) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "listen failed for %s:%u: %s\n", host ? host : "*", port,
                strerror(errno));
        close(fd);
        return -1;
    }
    return fd;
}

static int set_timeout(int fd, int ms, int opt)
{
    struct timeval tv;
    tv.tv_sec = ms / 1000;
    tv.tv_usec = (ms % 1000) * 1000;
    return setsockopt(fd, SOL_SOCKET, opt, &tv, sizeof(tv));
}

int efs_set_recv_timeout(int fd, int ms)
{
    return set_timeout(fd, ms, SO_RCVTIMEO);
}

int efs_set_send_timeout(int fd, int ms)
{
    return set_timeout(fd, ms, SO_SNDTIMEO);
}

int efs_tcp_keepalive(int fd)
{
    int yes = 1;
    if (setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &yes, sizeof(yes)) != 0)
        return -1;
#ifdef TCP_KEEPIDLE
    int idle = 30;
    int intvl = 10;
    int cnt = 3;
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof(idle));
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPINTVL, &intvl, sizeof(intvl));
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPCNT, &cnt, sizeof(cnt));
#endif
    return 0;
}

/* SO_RCVTIMEO in ms; 0 means none (or unreadable). */
static int recv_timeout_ms(int fd)
{
    struct timeval tv;
    socklen_t tl = sizeof(tv);
    if (getsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, &tl) != 0)
        return 0;
    int64_t ms = (int64_t)tv.tv_sec * 1000 + tv.tv_usec / 1000;
    if (!ms && tv.tv_usec)
        ms = 1;
    return ms > INT_MAX ? INT_MAX : (int)ms;
}

static uint64_t recv_clock_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
}

/* What SO_RCVTIMEO leaves of the wait that began at since_ms, at most cap_ms (cap_ms without a timeout). K223: a
 * signal, or a stop of the process, ends recv() and poll() with EINTR, and waiting again must not start it over. */
static int recv_idle_left(int fd, uint64_t since_ms, int cap_ms)
{
    int idle = recv_timeout_ms(fd);
    if (!idle)
        return cap_ms;
    uint64_t waited = recv_clock_ms() - since_ms;
    int left = waited < (uint64_t)idle ? idle - (int)waited : 0;
    return left < cap_ms ? left : cap_ms;
}

/* The rest of an interrupted blocking recv(): 0 once fd is readable or has no timeout; -1 with EAGAIN, as the
 * blocking recv() reports its timeout, once the timeout has passed. */
static int recv_wait_rest(int fd, uint64_t since_ms)
{
    if (!recv_timeout_ms(fd))
        return 0;
    for (;;) {
        struct pollfd pfd = {.fd = fd, .events = POLLIN};
        int ready = poll(&pfd, 1, recv_idle_left(fd, since_ms, INT_MAX));
        if (ready > 0)
            return 0;
        if (!ready) {
            errno = EAGAIN;
            return -1;
        }
        if (errno != EINTR)
            return -1;
    }
}

/* Under an RPC deadline each wait ends at the tighter of the deadline and
 * SO_RCVTIMEO (K115), as the RDMA wait does. */
int efs_recv_all(int fd, void *buf, size_t len)
{
    uint8_t *p = buf;
    size_t got = 0;
    uint64_t since = 0; /* start of the wait that no byte has ended yet; 0: none */
    while (got < len) {
        int bounded = net_deadline_ms != 0;
        int remaining = bounded ? efs_net_remaining_ms(INT_MAX) : -1;
        if (bounded && !remaining) {
            errno = ETIMEDOUT;
            return -1;
        }
        /* Reply type/body bytes commonly follow an already received length.
         * Try queued bytes first; poll only when the nonblocking receive
         * actually needs readiness. Never change shared descriptor flags. */
        if (!since)
            since = recv_clock_ms();
        ssize_t n = recv(fd, p + got, len - got, bounded ? MSG_DONTWAIT : 0);
        if (n < 0 && bounded && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            remaining = efs_net_remaining_ms(INT_MAX);
            if (!remaining) {
                errno = ETIMEDOUT;
                return -1;
            }
            remaining = recv_idle_left(fd, since, remaining);
            struct pollfd pfd = {.fd = fd, .events = POLLIN};
            int ready = poll(&pfd, 1, remaining);
            if (ready < 0 && errno == EINTR)
                continue;
            if (ready <= 0) {
                if (!ready) errno = ETIMEDOUT;
                return -1;
            }
            continue;
        }
        if (n <= 0) {
            if (n < 0 && errno == EINTR) {
                if (!bounded && recv_wait_rest(fd, since))
                    return -1;
                continue;
            }
            if (n == 0)
                errno = ECONNRESET;
            return -1;
        }
        got += (size_t)n;
        since = 0;
    }
    return 0;
}

static void conn_capture_fd(struct efs_conn *c)
{
    c->fd_id_ok = 0;
    c->fd_dev = 0;
    c->fd_ino = 0;
    if (!c || c->fd < 0)
        return;
    int fl = fcntl(c->fd, F_GETFD, 0);
    if (fl >= 0)
        (void)fcntl(c->fd, F_SETFD, fl | FD_CLOEXEC);
    struct stat st;
    if (fstat(c->fd, &st) != 0)
        return;
    c->fd_dev = (uint64_t)st.st_dev;
    c->fd_ino = (uint64_t)st.st_ino;
    c->fd_id_ok = 1;
}

int efs_conn_fd_matches(const struct efs_conn *c)
{
    if (!c || c->fd < 0)
        return 0;
    if (c->use_gen) {
        uint64_t cur;

        if (!c->gen_live)
            return 0;
        cur = __atomic_load_n(c->gen_live, __ATOMIC_RELAXED);
        return cur == c->gen_seen;
    }
    if (!c->fd_id_ok)
        return 0;
    struct stat st;
    if (fstat(c->fd, &st) != 0)
        return 0;
    return (uint64_t)st.st_dev == c->fd_dev &&
           (uint64_t)st.st_ino == c->fd_ino;
}

void efs_conn_bind_gen(struct efs_conn *c, uint64_t *slot)
{
    uint64_t g;

    if (!c || !slot)
        return;
    g = __atomic_load_n(slot, __ATOMIC_RELAXED);
    if (g == 0) {
        __atomic_store_n(slot, 1, __ATOMIC_RELAXED);
        g = 1;
    }
    c->use_gen = 1;
    c->gen_live = slot;
    c->gen_seen = g;
}

/* Pool slots can sit in CLOSE-WAIT after the peer FINs (EMFILE, restart,
 * idle timeout). Reusing them looks like a live checkout, then every PUT
 * gets POLLHUP / recv 0 and we report no quorum while the servers are up.
 * 1 is evidence, 0 is not: it reports only what this kernel has seen on c->fd by now. A late or lost FIN (peer gone,
 * link down) reads as open, and the answer can be old by the next instruction: it is not atomic with anything the
 * caller does then, a Raft proposal included (K204). */
int efs_conn_peer_closed(const struct efs_conn *c)
{
    if (!c || c->fd < 0)
        return 1;
    /* Recycled fd number: the new socket can be ESTABLISHED. */
    if (!efs_conn_fd_matches(c))
        return 1;
    int fd = c->fd;
#ifdef TCP_INFO
    {
        struct tcp_info ti;
        socklen_t il = sizeof(ti);
        if (getsockopt(fd, IPPROTO_TCP, TCP_INFO, &ti, &il) == 0 &&
            ti.tcpi_state != TCP_ESTABLISHED)
            return 1;
    }
#endif
    struct pollfd p = { .fd = fd, .events = POLLIN };
    int pr = poll(&p, 1, 0);
    if (pr < 0)
        return 1;
    if (p.revents & (POLLERR | POLLHUP | POLLNVAL))
        return 1;
    /* Always peek: IPoIB CLOSE-WAIT sometimes reports no POLLIN/HUP. */
    {
        char b;
        ssize_t n = recv(fd, &b, 1, MSG_PEEK | MSG_DONTWAIT);
        if (n == 0)
            return 1;
        if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK)
            return 1;
    }
    int err = 0;
    socklen_t el = sizeof(err);
    if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &err, &el) == 0 && err != 0)
        return 1;
    return 0;
}

void efs_conn_note_ok(struct efs_conn *c)
{
    struct timespec ts;

    if (!c)
        return;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    c->last_ok_ms = (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

struct efs_conn *efs_conn_wrap_tcp(int fd, int is_server)
{
    struct efs_conn *c = calloc(1, sizeof(*c));
    if (!c)
        return NULL;
    c->kind = EFS_CONN_TCP;
    c->is_server = is_server;
    c->fd = fd;
    c->recv_chan = EFS_CONN_TCP;
    c->rc = NULL;
    conn_capture_fd(c);
    return c;
}

void efs_conn_set_recv_timeout(struct efs_conn *c, int ms)
{
    if (!c)
        return;
    c->recv_timeout_ms = ms > 0 ? ms : 0;
    if (c->fd >= 0)
        (void)efs_set_recv_timeout(c->fd, ms > 0 ? ms : EFS_IO_TIMEOUT_MS);
}

void efs_conn_destroy(struct efs_conn *c)
{
    if (!c)
        return;
    if (c->rc && efs_rdma_trace_on()) {
        /* Closing the fd makes the peer tear down its QP, after which any
         * send still riding this conn is dropped with no error on either
         * side. Name the caller so a destroy that races an in-flight RPC is
         * attributable. */
        void *bt[8];
        int nb = backtrace(bt, 8);
        /* sync: test-only fault or debug hook */
        fprintf(stderr, "rdma-trace: conn destroy fd=%d qpn=%u match=%d\n",
                c->fd, efs_rdma_qpn(c->rc), efs_conn_fd_matches(c));
        /* fd 2, not fileno(stderr): the daemons' stderr is a cookie
         * stream (log_ts.c) whose fileno is -1. */
        fflush(stderr);
        backtrace_symbols_fd(bt, nb, 2);
    }
    int own = efs_conn_fd_matches(c);

    if (c->use_gen && c->gen_live)
        __atomic_fetch_add(c->gen_live, 1, __ATOMIC_RELAXED);
    if (c->rc)
        efs_rdma_conn_destroy(c->rc);
    /* Only close if this handle still owned the descriptor at entry.
     * The generation bump above makes a recycled number fail fd_matches
     * for anyone still holding the old pointer. */
    if (c->fd >= 0 && own)
        close(c->fd);
    c->fd = -1;
    free(c);
}
