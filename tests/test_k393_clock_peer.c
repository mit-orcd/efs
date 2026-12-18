/* K393 clock piece, peer pool: peer_conn_get's bounded wait must be an elapsed wait. The fake
 * condition-variable wait converts the deadline it is given into the wait it would be, on the clock
 * the variable was initialized with, and the wall clock is stepped after the product has sampled
 * its deadline. A deadline built from CLOCK_REALTIME on a REALTIME variable lasts about the size of
 * the step; a monotonic variable and deadline do not move. Linux only: the fix needs
 * pthread_condattr_setclock (NOTRUN on macOS, never a pass). */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <time.h>
#include <pthread.h>
#include <unistd.h>
#include <stdint.h>
#include <string.h>
#ifdef __APPLE__
int main(void){puts("NOTRUN: Linux only (pthread_condattr_setclock)");return 77;}
#else
static long long rt_step_ms;            /* wall-clock step applied to CLOCK_REALTIME only */
static int step_after_sample, sampled;  /* step once, right after the first REALTIME sample */
static long long step_to_apply_ms;
static int k_clock_gettime(clockid_t id, struct timespec *ts)
{
    int rc = clock_gettime(id, ts);
    if (id == CLOCK_REALTIME) {
        ts->tv_sec += rt_step_ms / 1000;
        if (step_after_sample && !sampled) { sampled = 1; rt_step_ms += step_to_apply_ms; }
    }
    return rc;
}
/* clock of each condition variable, learned from its init attribute */
static struct { pthread_cond_t *cv; clockid_t id; } conds[2048]; static int nconds;
static struct { pthread_condattr_t *a; clockid_t id; } attrs[8]; static int nattrs;
__attribute__((unused)) static int k_setclock(pthread_condattr_t *a, clockid_t id)
{ attrs[nattrs].a = a; attrs[nattrs].id = id; nattrs++; return pthread_condattr_setclock(a, id); }
static int k_cond_init(pthread_cond_t *cv, const pthread_condattr_t *a)
{
    clockid_t id = CLOCK_REALTIME;
    for (int i = nattrs - 1; a && i >= 0; i--) if (attrs[i].a == a) { id = attrs[i].id; break; }
    conds[nconds].cv = cv; conds[nconds].id = id; nconds++;
    return pthread_cond_init(cv, a);
}
static long long last_wait_ms = -1; static int waits;
static int k_timedwait(pthread_cond_t *cv, pthread_mutex_t *mu, const struct timespec *abs)
{
    clockid_t id = CLOCK_REALTIME;
    for (int i = nconds - 1; i >= 0; i--) if (conds[i].cv == cv) { id = conds[i].id; break; }
    struct timespec now; k_clock_gettime(id, &now);
    last_wait_ms = ((long long)abs->tv_sec - now.tv_sec) * 1000 + (abs->tv_nsec - now.tv_nsec) / 1000000;
    waits++; (void)mu; return ETIMEDOUT;
}
#define clock_gettime k_clock_gettime
#define pthread_cond_timedwait k_timedwait
#define pthread_cond_init k_cond_init
#define pthread_condattr_setclock k_setclock
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/telemetry.h"
#include <stdarg.h>
#include <sys/socket.h>
void efs_telemetry_log(int critical, const char *format, ...) {(void)critical;va_list ap;va_start(ap,format);va_end(ap);}
static int remaining_ms = -1;
int efs_net_remaining_ms(int cap){return remaining_ms<0?cap:remaining_ms<cap?remaining_ms:cap;}
uint64_t efs_net_deadline_ms(void){return 0;}
void efs_net_set_deadline_ms(uint64_t d){(void)d;}
#include "../src/server/peer_pool.c"
#undef clock_gettime
#undef pthread_cond_timedwait
#undef pthread_cond_init
#undef pthread_condattr_setclock
int efs_connect_tcp(const char *h,uint16_t p){(void)h;(void)p;return -1;}
int efs_set_recv_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
int efs_set_send_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
struct efs_conn *efs_conn_wrap_tcp(int fd,int server){(void)fd;(void)server;return NULL;}
void efs_conn_destroy(struct efs_conn *c){(void)c;}
int efs_conn_peer_closed(const struct efs_conn *c){(void)c;return 0;}
int efs_conn_fd_matches(const struct efs_conn *c){(void)c;return 1;}
int efs_rdma_available(void){return 0;}
int efs_rdma_client_upgrade(struct efs_conn *c){(void)c;return -1;}
int efs_conn_declare_server(struct efs_conn *c){(void)c;return -1;}
int efs_rdma_transport(void){return EFS_TRANSPORT_AUTO;}

/* one pooled checkout with every data slot of the peer busy; returns the wait the fake computed */
static long long checkout_wait_ms(long long step_ms)
{
    struct peer_slot *p = peer_slot_for("127.0.0.1", 17432);
    assert(p);
    static struct efs_conn owners[EFS_PEER_CONNS_PER_NODE];
    for (int i = 0; i < EFS_PEER_CONNS_PER_NODE; i++) { p->conn[i] = &owners[i]; p->busy[i] = 1; }
    p->down_until_ms = 0; p->fail_streak = 0;
    rt_step_ms = 0; sampled = 0; step_after_sample = step_ms != 0; step_to_apply_ms = step_ms;
    waits = 0; last_wait_ms = -1; remaining_ms = -1;
    assert(!server_peer_conn_get("127.0.0.1", 17432) && waits == 1);
    return last_wait_ms;
}
int main(void)
{
    server_peer_pool_init();
    long long plain = checkout_wait_ms(0);
    fprintf(stderr, "K393 clock (peer pool): wait without a step %lld ms\n", plain);
    assert(plain > 4900 && plain <= 5000);
    long long back = checkout_wait_ms(-600 * 1000LL);
    fprintf(stderr, "K393 clock (peer pool): wait after the wall clock stepped back 600 s %lld ms\n", back);
    assert(back > 4900 && back <= 5000 && "a backward wall-clock step lengthened the pool wait");
    long long fwd = checkout_wait_ms(600 * 1000LL);
    fprintf(stderr, "K393 clock (peer pool): wait after the wall clock stepped forward 600 s %lld ms\n", fwd);
    assert(fwd > 4900 && fwd <= 5000 && "a forward wall-clock step ended the pool wait at once");
    puts("K393 clock (peer pool): the pool's bounded wait does not move with the wall clock PASS");
    return 0;
}
#endif
