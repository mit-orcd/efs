/* Investigation only: production network.c over a private socketpair.
 * Linux: cc -O0 -g -D_GNU_SOURCE -ffunction-sections -fdata-sections
 * -Iinclude -I. FILE -Wl,--gc-sections -pthread -o OUT; timeout 65 OUT
 * Unused network/verbs sections are discarded; no server or product edits.
 */
#include "../../../src/common/network.c"
#include <assert.h>

static uint64_t now_ms(void)
{
    struct timespec ts; assert(!clock_gettime(CLOCK_MONOTONIC, &ts));
    return (uint64_t)ts.tv_sec*1000 + ts.tv_nsec/1000000;
}
struct reply { int fd; unsigned delay_ms; };
static void *reply_later(void *arg)
{
    struct reply *r = arg;
    struct timespec ts = {.tv_sec=r->delay_ms/1000,
                          .tv_nsec=(long)(r->delay_ms%1000)*1000000};
    while (nanosleep(&ts, &ts) && errno==EINTR) {}
    assert(write(r->fd, "x", 1)==1);
    return NULL;
}
static void receive_case(const char *name, unsigned socket_ms, unsigned budget_ms,
                         unsigned reply_ms, int want_success)
{
    int fds[2]; assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, fds));
    struct timeval tv = {.tv_sec=socket_ms/1000, .tv_usec=(socket_ms%1000)*1000};
    assert(!setsockopt(fds[0], SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv)));
    struct reply r = {.fd=fds[1], .delay_ms=reply_ms};
    pthread_t thread;
    if (want_success) assert(!pthread_create(&thread, NULL, reply_later, &r));
    uint64_t start=now_ms();
    efs_net_set_deadline_ms(budget_ms ? start+budget_ms : 0);
    printf("START case=%s mono_ms=%llu socket_timeout_ms=%u caller_budget_ms=%u reply_after_ms=%u\n",
           name, (unsigned long long)start, socket_ms, budget_ms, reply_ms); fflush(stdout);
    char c=0; int rc=efs_recv_all(fds[0], &c, 1); int error=errno;
    uint64_t elapsed=now_ms()-start;
    printf("END case=%s elapsed_ms=%llu rc=%d errno=%d byte=%d\n",
           name, (unsigned long long)elapsed, rc, rc ? error : 0, c); fflush(stdout);
    assert(want_success ? rc==0 && c=='x' && elapsed>=reply_ms : rc==-1);
    efs_net_set_deadline_ms(0);
    if (want_success) assert(!pthread_join(thread, NULL));
    close(fds[0]); close(fds[1]);
}
int main(void)
{
    alarm(65);
    receive_case("socket-bound-control", 300, 0, 0, 0);
    receive_case("parent-expiry-control", 30000, 300, 0, 0);
    receive_case("60s-parent-40s-reply", 30000, 60000, 40000, 1);
    puts("PASS: production receive uses enclosing deadline beyond SO_RCVTIMEO; live cluster attribution NOTRUN");
    return 0;
}
