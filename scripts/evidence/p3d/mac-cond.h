/* Test-only Darwin adapter: preserve monotonic absolute wait semantics. */
#ifdef __APPLE__
#include <pthread.h>
#include <time.h>
#include <errno.h>
static int p3d_setclock(pthread_condattr_t *a, clockid_t c)
{ (void)a; return c == CLOCK_MONOTONIC ? 0 : EINVAL; }
static int p3d_wait(pthread_cond_t *c, pthread_mutex_t *m, const struct timespec *end)
{
    struct timespec now, rel;
    clock_gettime(CLOCK_MONOTONIC, &now);
    rel.tv_sec=end->tv_sec-now.tv_sec; rel.tv_nsec=end->tv_nsec-now.tv_nsec;
    if(rel.tv_nsec<0) { rel.tv_sec--; rel.tv_nsec+=1000000000L; }
    if(rel.tv_sec<0) return ETIMEDOUT;
    return pthread_cond_timedwait_relative_np(c,m,&rel);
}
#define pthread_condattr_setclock p3d_setclock
#define pthread_cond_timedwait p3d_wait
#endif
