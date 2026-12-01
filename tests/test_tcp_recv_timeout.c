/* K115: a TCP receive honours the tighter of the socket receive timeout
 * (efs_conn_set_recv_timeout) and the RPC deadline, as the RDMA wait does.
 * The timeout is an idle bound per wait, like SO_RCVTIMEO: bytes that keep
 * arriving restart it. Real efs_recv_all over a socketpair. */
#include "efs/network.h"
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <sys/socket.h>

#define CHECK(c) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d: %s\n", \
    __FILE__, __LINE__, #c); exit(1); } } while (0)

static uint64_t now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

struct feed { int fd; unsigned first_ms, gap_ms, n; };

static void *feeder(void *arg)
{
    struct feed *f = arg;
    for (unsigned i = 0; i < f->n; i++) {
        struct timespec ts = {0, (long)(i ? f->gap_ms : f->first_ms) * 1000000L};
        nanosleep(&ts, NULL);
        CHECK(write(f->fd, "x", 1) == 1);
    }
    return NULL;
}

/* Receive `want` bytes with an idle bound of timeout_ms (0 = none) and an RPC
 * deadline of deadline_ms (0 = none); the sender delivers n bytes. Returns rc,
 * stores errno and elapsed ms. */
static int run(int timeout_ms, unsigned deadline_ms, size_t want,
               struct feed fd_feed, int *err, uint64_t *elapsed)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0);
    struct efs_conn *c = efs_conn_wrap_tcp(sv[0], 0);
    CHECK(c);
    if (timeout_ms)
        efs_conn_set_recv_timeout(c, timeout_ms);
    else
        CHECK(efs_set_recv_timeout(sv[0], 0) == 0);
    fd_feed.fd = sv[1];
    pthread_t t;
    if (fd_feed.n)
        CHECK(pthread_create(&t, NULL, feeder, &fd_feed) == 0);
    char buf[8];
    uint64_t start = now_ms();
    efs_net_set_deadline_ms(deadline_ms ? start + deadline_ms : 0);
    errno = 0;
    int rc = efs_recv_all(sv[0], buf, want);
    *err = errno;
    *elapsed = now_ms() - start;
    efs_net_set_deadline_ms(0);
    if (fd_feed.n)
        pthread_join(t, NULL);
    close(sv[1]);
    efs_conn_destroy(c);
    return rc;
}

/* K223: a signal, or a stop of the process, ends a receive with EINTR; waiting again must not start the receive
 * timeout over. Signals arrive 100 ms apart until the receive has returned or all SIGNALS (4 s) are sent. */
#define SIGNALS 40

struct pest { pthread_t target; unsigned sent; int done; };

static void on_signal(int sig) { (void)sig; }

static void *pester(void *arg)
{
    struct pest *p = arg;
    while (!__atomic_load_n(&p->done, __ATOMIC_ACQUIRE) && p->sent < SIGNALS) {
        struct timespec ts = {0, 100 * 1000000L};
        nanosleep(&ts, NULL);
        CHECK(pthread_kill(p->target, SIGUSR1) == 0);
        p->sent++;
    }
    return NULL;
}

/* run() while the signals arrive; *sent is how many did. */
static int pestered(int timeout_ms, unsigned deadline_ms, struct feed f, int *err, uint64_t *ms, unsigned *sent)
{
    struct pest p = {.target = pthread_self()};
    pthread_t t;

    CHECK(pthread_create(&t, NULL, pester, &p) == 0);
    int rc = run(timeout_ms, deadline_ms, 1, f, err, ms);
    __atomic_store_n(&p.done, 1, __ATOMIC_RELEASE);
    CHECK(pthread_join(t, NULL) == 0);
    *sent = p.sent;
    return rc;
}

/* One signal late in the wait: the receive ends when its timeout does, not one timeout after the signal. */
static void *once(void *arg)
{
    pthread_t target = *(pthread_t *)arg;
    struct timespec ts = {0, 700 * 1000000L};
    nanosleep(&ts, NULL);
    CHECK(pthread_kill(target, SIGUSR1) == 0);
    return NULL;
}

static void interrupted(void)
{
    struct sigaction sa = {.sa_handler = on_signal};
    struct feed none = {0, 0, 0, 0}, late = {0, 400, 0, 1};
    pthread_t t, self = pthread_self();
    unsigned sent;
    int err;
    uint64_t ms;

    CHECK(sigaction(SIGUSR1, &sa, NULL) == 0);

    /* Interrupted every 100 ms, the receive still ends at its 1 s timeout: a blocking one with EAGAIN, one under a
     * longer RPC deadline with ETIMEDOUT. */
    CHECK(pestered(1000, 0, none, &err, &ms, &sent) == -1);
    CHECK(err == EAGAIN && sent > 0);
    CHECK(ms >= 950 && ms < 1500);
    CHECK(pestered(1000, 30000, none, &err, &ms, &sent) == -1);
    CHECK(err == ETIMEDOUT && sent > 0);
    CHECK(ms >= 950 && ms < 1500);

    /* Bytes that arrive after interruptions, inside the timeout, are returned, with and without a deadline. */
    CHECK(pestered(2000, 0, late, &err, &ms, &sent) == 0 && sent > 0);
    CHECK(pestered(2000, 3000, late, &err, &ms, &sent) == 0 && sent > 0);

    CHECK(pthread_create(&t, NULL, once, &self) == 0);
    CHECK(run(1000, 0, 1, none, &err, &ms) == -1);
    CHECK(pthread_join(t, NULL) == 0);
    CHECK(err == EAGAIN);
    CHECK(ms >= 950 && ms < 1500);
}

int main(void)
{
    struct feed none = {0, 0, 0, 0};
    int err;
    uint64_t ms;

    /* The receive timeout is tighter than the deadline: it ends the receive. */
    CHECK(run(300, 3000, 1, none, &err, &ms) == -1);
    CHECK(err == ETIMEDOUT);
    CHECK(ms >= 250 && ms < 1500);

    /* The deadline is tighter than the receive timeout: it still ends it. */
    CHECK(run(30000, 300, 1, none, &err, &ms) == -1);
    CHECK(err == ETIMEDOUT);
    CHECK(ms >= 250 && ms < 1500);

    /* No socket timeout: the deadline alone bounds the receive. */
    CHECK(run(0, 300, 1, none, &err, &ms) == -1);
    CHECK(err == ETIMEDOUT);
    CHECK(ms >= 250 && ms < 1500);

    /* A reply inside both bounds is received. */
    struct feed quick = {0, 100, 0, 1};
    CHECK(run(1000, 3000, 1, quick, &err, &ms) == 0);

    /* The timeout is idle time, not total time: four bytes 200 ms apart
     * take 800 ms against a 500 ms timeout and a 5 s deadline. */
    struct feed trickle = {0, 200, 200, 4};
    CHECK(run(500, 5000, 4, trickle, &err, &ms) == 0);
    CHECK(ms >= 700);

    /* Without a deadline the socket timeout is unchanged (blocking recv). */
    CHECK(run(300, 0, 1, none, &err, &ms) == -1);
    CHECK(err == EAGAIN); /* blocking recv: EAGAIN, not ETIMEDOUT (as before K115) */
    CHECK(ms >= 250 && ms < 1500);

    interrupted();

    puts("test_tcp_recv_timeout: OK");
    return 0;
}
