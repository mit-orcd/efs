/* K408: a timeout a caller can see is measured on a clock that a step of the wall clock does not
 * move. A condition variable made here is waited on with a deadline from efs_cond_deadline_us only.
 * macOS has no pthread_condattr_setclock: there both stay on CLOCK_REALTIME. */
#ifndef EFS_CONDCLOCK_H
#define EFS_CONDCLOCK_H
#include <pthread.h>
#include <stdint.h>
#include <time.h>

static inline int efs_cond_init(pthread_cond_t *cv)
{
#ifdef __APPLE__
    return pthread_cond_init(cv, NULL);
#else
    pthread_condattr_t a;
    int rc = pthread_condattr_init(&a);
    if (rc)
        return rc;
    rc = pthread_condattr_setclock(&a, CLOCK_MONOTONIC);
    if (!rc)
        rc = pthread_cond_init(cv, &a);
    pthread_condattr_destroy(&a);
    return rc;
#endif
}

static inline void efs_cond_deadline_us(struct timespec *t, uint64_t us)
{
#ifdef __APPLE__
    clock_gettime(CLOCK_REALTIME, t);
#else
    clock_gettime(CLOCK_MONOTONIC, t);
#endif
    t->tv_sec += us / 1000000u;
    t->tv_nsec += (long)(us % 1000000u) * 1000;
    if (t->tv_nsec >= 1000000000L) {
        t->tv_sec++;
        t->tv_nsec -= 1000000000L;
    }
}
#endif
